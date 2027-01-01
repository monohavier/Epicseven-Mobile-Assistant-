"""Local equipment advice: workbook fidelity and editable value heuristics.

The workbook contains preferences, not official game growth probabilities. The
value model below deliberately publishes its assumptions and never executes a
sale, extraction, or upgrade. Percent and fixed-value stats are separate keys.
"""
from __future__ import annotations

from copy import deepcopy
import json
import math
from pathlib import Path

from app.policies import SNAPSHOT, assessment_weights, critical_requirements, growth_model, is_speed_priority, legal_useful_pool, mainstat_fit, mana_control, meta_for, opener_speed_review, priority_source, role_requires_speed, speed_requirement, speed_role
from app.speed_budget import BASE_DATA, base_speed_for, speed_budget, speed_set_rate
from app.hero_targets import statistical_speed_target, target_metadata, target_reference
from app.contribution import COEFFICIENTS, FLAT_SUBSTAT_POLICY, critical_chance_context, effective_stat_value, hero_contribution
from app.spec_builds import clean_spec_profiles, evaluation_builds, is_core_priority, priority_role, preferred_builds_for_set
from app.hero_catalog import ADDITIONAL_HEROES, registered_hero_names
from app.upgrade_guidance import assess_upgrade, guidance_rank, overall_guidance
from app.reforge_assessment import assess_equipment_reforge, assess_reforge, reforge_evaluation_scenarios
from app.enhancement_plan import collect_enhancement_routes
from app.set_names import SET_NAMES, canonical_set_name
from app.mainstat_values import MAINSTAT_VALUE_NOTICE, mainstat_values, mainstat_value_sources
from app.meta_targets import GRADE_LABELS as RTA_GRADE_LABELS, HERO_RELEASES, judge_hero_codes, judge_hero_scope, hero_records, fribbels_set_reference, recently_released, target_gap, unlisted_combination
from app.slot_target_attainment import assess_slot_target
from app.attainment_outlook import FIRST_STAGE as OUTLOOK_FIRST_STAGE, assess_outlook, estimated_reforge, reforge_eligible
from app.baseline_filter import HIGH_SPEED_KEEP, reforged_speed


RULES = json.loads((Path(__file__).parent / "data" / "rules.json").read_text(encoding="utf-8"))
TABLE_STATS = ("공격력%", "생명력%", "방어력%", "속도", "치명확률%", "치명피해%", "효과적중%", "효과저항%")
FLAT_STATS = ("공격력", "생명력", "방어력")
STATS = TABLE_STATS + FLAT_STATS
SLOTS = tuple(RULES["allowed_mainstats"])
SETS = tuple(sorted(SET_NAMES))
GRADES = ("전설", "영웅", "희귀", "고급", "일반")
SCORE_STAGES = (0, 3, 6, 9, 12, 15)
HERO_SCORE_UNIT = 6.5
COMMUNITY_COEFFICIENTS = {**COEFFICIENTS, **dict.fromkeys(FLAT_STATS, 0)}


def _community_score(item):
    """User-provided substat convention, independent of growth references."""
    errors, missing = _validate(item)
    known = not errors and not missing
    details = []
    for stat in item["substats"]:
        coefficient = COMMUNITY_COEFFICIENTS.get(stat["stat"], 0)
        points = stat["value"] * coefficient if stat["value"] is not None else None
        details.append({**stat, "coefficient": coefficient, "points": round(points, 2) if points is not None else None})
    # Sum full precision before display rounding; never add a guessed main bonus.
    raw = sum(s["value"] * s["coefficient"] for s in details) if known else None
    return {"score": round(raw, 1) if raw is not None else None,
            "label": "공통 부옵점수", "coefficients": dict(COMMUNITY_COEFFICIENTS),
            "stat_scores": details, "partial": len(item["substats"]) == 3,
            "source": "사용자 제공 장비 판단 기준",
            "notice": "공·생·방·적·저% 1점, 치확 1.6점, 치피 1.14점, 속도 2점으로 현재 부옵만 합산합니다. 고정 수치와 주옵은 제외하며 게임 표시 점수와 다릅니다."}


def _completed_score_review(item, valid):
    """A separate advisory for known 90-level +15 game display scores."""
    level, growth_level = item.get("level"), item.get("growth_level")
    conflicting = level is not None and growth_level is not None and level != growth_level
    observed_level = growth_level if growth_level is not None else level
    slot_group = "좌측" if item["slot"] in ("무기", "투구", "갑옷") else "우측" if item["slot"] in ("목걸이", "반지", "신발") else None
    result = {"applicable": False, "status": "not_applicable", "label": "완성 점수 기준 미적용",
              "score": item["gear_score"], "slot_group": slot_group,
              "level": None if conflicting else observed_level, "stage": item["enhancement"],
              "minimum": None, "conditional": False, "source": "사용자 제공 장비 판단 기준"}
    if not valid:
        notice = "입력 정보를 확인한 뒤 완성 장비 구간을 비교합니다."
    elif conflicting or observed_level is None:
        notice = "레벨을 확실히 확인하지 못해 90레벨 완성 장비 구간을 적용하지 않습니다."
    elif observed_level != 90:
        notice = "첨부 구간은 90레벨 기준입니다. 현재 장비에 재련 후 수치를 가정하지 않습니다."
    elif item["enhancement"] != 15:
        notice = "첨부 구간은 +15 완성 장비 기준입니다. 강화 중인 장비의 중단 기준으로 적용하지 않습니다."
    elif item["gear_score"] is None:
        notice = "게임 장비점수가 미입력이라 전체 품질 참고를 생략합니다. 영웅별 부옵 달성도와 보관 판정은 계속 계산합니다."
    else:
        score = item["gear_score"]
        right = slot_group == "우측"
        if score >= 100:
            status, label, minimum, conditional = "highest", "100점 이상 · 최고급 구간", 100, False
        elif score >= 95:
            status, label, minimum, conditional = "excellent", "95점 이상 · 고득점 구간" if right else "95점 이상 · 최상위권 활용 구간", 95, False
        elif score >= 90:
            status, label, minimum, conditional = "high", "90점 이상 · 상위권 활용 구간", 90, False
        elif right and score >= 85:
            status, label, minimum, conditional = "conditional", "85점 이상 · 유효 옵션 집중 시 사용 검토", 85, True
        else:
            status, label, minimum, conditional = "below", "85점 미만 · 교체 검토 구간" if right else "90점 미만 · 특화 옵션·사용처 확인", 85 if right else 90, True
        result.update(applicable=True, status=status, label=label, minimum=minimum, conditional=conditional)
        notice = "사용자가 제공한 90레벨 완성 장비 참고 구간입니다. 영웅별 유효 옵션·핵심 수치·주옵 적합도를 함께 확인하며, 이 점수만으로 보관·처분이나 달성 랭크를 확정하지 않습니다."
    result["notice"] = notice
    result["quality_reference_minimum"] = 95 if slot_group == "좌측" else 90 if slot_group == "우측" else None
    result["quality_reference_met"] = (item["gear_score"] >= result["quality_reference_minimum"]
                                        if result["applicable"] and result["quality_reference_minimum"] is not None else None)
    result["reference_minimum"] = result["quality_reference_minimum"]
    result["meets_reference"] = result["quality_reference_met"]
    result["gap"] = (round(item["gear_score"] - result["reference_minimum"], 1)
                     if result["applicable"] and result["reference_minimum"] is not None else None)
    result["quality_reference_notice"] = "사용자 제공 평균 활용 참고선: 좌측 95점·우측 90점. 90레벨 +15의 인게임 점수에만 비교하며 영웅 기여점수의 합격선이나 자동 처분 조건이 아닙니다."
    return result


def default_settings():
    """Fresh, JSON serializable defaults; all value thresholds are heuristics."""
    return {
        "enhance_quality_min": 0.55,
        "stop_quality_below": 0.42,
        "completed_quality_min": 0.55,
        "stage_quality_min": {},
        "stop_review_from_enhancement": 6,
        "reference_values": {
            "공격력%": 6.5, "생명력%": 6.5, "방어력%": 6.5,
            "속도": 3, "치명확률%": 4.5, "치명피해%": 6,
            "효과적중%": 6.5, "효과저항%": 6.5,
            "공격력": 35, "생명력": 175, "방어력": 30,
        },
        "flat_weight_factor": 0.35,
        "flat_weights": {},
        "critical_options_required_enabled": True,
        "critical_development_enabled": True,
        "critical_minimum_units": {"0": 0.5, "3": 0.5, "6": 0.75, "9": 1.0, "12": 1.25, "15": 1.5},
        "speed_protection_enabled": True,
        # +0 and +3 match the helper's speed-only rule (speed_still_promising):
        # any speed substat is worth a try until +6 (2026-12-08).
        "speed_thresholds": {
            "전설": {"0": 2, "3": 2, "6": 8, "9": 10, "12": 12, "15": 14},
            "영웅": {"0": 2, "3": 2, "6": 8, "9": 10, "12": 10, "15": 12},
        },
        "salvage_score_review_enabled": True,
        "salvage_score_cutoff_exclusive": 27,
        "disposition_preference": "미정",
        "allow_disposition_review": False,
        "conservative_policy": True,
        "owned_heroes": [],
        "build_speed_minimums": {},
        "build_speed_budgets": {},
        "speed_average_scoring_enabled": True,
        "hero_specs": [],
        "rta_target_grade": "warlord",
    }


def _hero_codes():
    codes = {name: record.get("code") for name, record in BASE_DATA.get("heroes", {}).items()}
    codes.update((record["hero"], record.get("code")) for record in ADDITIONAL_HEROES if record.get("code"))
    codes.update((record["name"], record["code"]) for record in hero_records() if record.get("code"))
    return codes


def _recent_heroes(today=None):
    """Names of heroes released within JUDGE_RELEASE_MONTHS, newest first."""
    recent = {name: code for name, code in _hero_codes().items() if code and recently_released(code, today)}
    return sorted(recent, key=lambda name: (HERO_RELEASES[recent[name]]["rank"], name))


def _judging_builds(active, *, today=None):
    builds = evaluation_builds(RULES["builds"], active["hero_specs"], include_samples=active["_sample_first"],
                               sample_grade=active["rta_target_grade"])
    if not active["_sample_first"]:
        return builds
    # Only combinations used by 10%+ in this grade's official set statistics
    # are recommended (director, 2026-12-08); a user's own saved spec stays.
    def own_spec(build):
        source = (build.get("_user_spec") or {}).get("source")
        return source == "user" or isinstance(source, dict) and source.get("kind") == "user"
    builds = [build for build in builds
              if build.get("_sample_reference") or own_spec(build) or
              not unlisted_combination(build["hero"], build["set_combination"], active["rta_target_grade"], today)]
    eligible = judge_hero_codes(active["rta_target_grade"], today)
    codes = _hero_codes()
    return [build for build in builds if codes.get(build["hero"]) in eligible]


def get_metadata(settings=None):
    active = _settings(settings)
    from app.meta_targets import official_snapshot
    sample_snapshot = official_snapshot() if active.get("_sample_first") is True else None
    builds = _judging_builds(active)
    heroes = sorted(registered_hero_names(RULES["builds"]))
    opener_targets = {}
    requirement_builds = []
    for build in builds:
        review = opener_speed_review({}, build, active)
        requirement_builds.append({"hero": build["hero"], "source_row": build["source_row"],
                                   "build_type": build["build_type"], "sets": build["set_combination"],
                                   "default_minimum": review["target_speed"], "default_source": review["source"],
                                   "default_target_kind": review["target_kind"],
                                   "default_enforcement": review["enforcement"],
                                   "hero_target_reference": target_reference(build),
                                   "user_hero_spec": deepcopy(build.get("_user_spec")),
                                   "rta_target_grade": active["rta_target_grade"],
                                   "rta_profile_grade": (build.get("_sample_reference") or {}).get("official_grade"),
                                   "rta_grade_status": "selected_grade" if build.get("_sample_reference") else "manual_fallback",
                                   **base_speed_for(build["hero"]),
                                   "speed_set_rate": speed_set_rate(build),
                                   "role_kind": review["role_kind"]})
        if review["hard_requirement"] and review["role_kind"] == "opener":
            opener_targets.setdefault(build["hero"], {"hero": build["hero"], "target_speed": review["target_speed"],
                                                      "target_kind": review["target_kind"], "source": review["source"]})
    return {
        "rta_target_grade": active["rta_target_grade"],
        "rta_target_grade_label": RTA_GRADE_LABELS[active["rta_target_grade"]],
        "rta_target_grades": [{"value": value, "label": label} for value, label in RTA_GRADE_LABELS.items()],
        "judge_hero_scope": judge_hero_scope() if active["_sample_first"] else None,
        "rta_grade_notice": "선택한 실레나 등급의 공식 가중치와 표본 보완 목표를 적용합니다. 해당 등급 자료가 없는 조합은 직접 입력·기존 보조 기준을 사용하며 다른 등급으로 자동 대체하지 않습니다.",
        "stats": list(STATS), "table_stats": list(TABLE_STATS), "flat_stats": list(FLAT_STATS),
        "slots": list(SLOTS), "sets": list(SETS), "grades": list(GRADES),
        "allowed_mainstats": deepcopy(RULES["allowed_mainstats"]),
        "mainstat_values": mainstat_values(),
        "mainstat_value_sources": mainstat_value_sources(),
        "mainstat_value_notice": MAINSTAT_VALUE_NOTICE,
        "defaults": default_settings(), "hero_count": len(heroes),
        "build_count": len(builds),
        "heroes": heroes,
        # With the published scope (pick rank / recent release) the owned-hero
        # picker lists only heroes the judge can actually recommend.
        "judge_heroes": sorted({build["hero"] for build in builds}) if active["_sample_first"] else None,
        "additional_heroes": deepcopy(ADDITIONAL_HEROES),
        "recent_heroes": _recent_heroes(),
        "opener_speed_targets": [opener_targets[hero] for hero in sorted(opener_targets)],
        "speed_requirement_builds": requirement_builds,
        "hero_targets": target_metadata(active["rta_target_grade"]),
        "source": _source(),
        "community_score_coefficients": dict(COMMUNITY_COEFFICIENTS),
        "rta_snapshot": {k: ((sample_snapshot or SNAPSHOT)[k]) for k in ("source", "observed_at", "season", "scope")},
        "critical_option_policy": {"stats": ["공격력%", "생명력%", "방어력%", "효과적중%", "효과저항%"],
                                   "basis": "상대 가중치의 최고 옵션 또는 관리자 핵심4·최우선5 옵션을 우선 추천 조건으로 적용",
                                   "notice": "선택 주옵은 충족으로 인정하고 부위상 불가능한 부옵은 제외합니다. 최종 영웅 능력치·다른 부위 보충·옵션 변환은 가정하지 않습니다."},
        "heuristic_notice": "수치 기준과 속도 보호 기준은 수정 가능한 사용자 휴리스틱입니다. 게임 공식 상승 범위·확률이 아닙니다.",
    }


def _source():
    return {
        "file": RULES["source_file"], "sheet": "영웅 빌드",
        "period_start": RULES["source_period_start"], "period_end": RULES["source_period_end"],
        "hero_count": RULES["hero_count"], "build_count": RULES["build_count"],
        "mainstat_inferred_from_substat_weights": True,
        "excluded_sets": RULES["excluded_sets"],
        "salvage_cutoff": RULES["salvage_score_cutoff_exclusive"],
        "salvage_cutoff_notice": "첨부 표의 27점 미만 규칙은 개인 분해 검토 기준입니다. 판매 기준이 아닙니다.",
    }


def _number(value):
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        result = float(str(value).replace(",", "").replace("%", "").strip())
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _merge(base, updates):
    result = deepcopy(base)
    for key, value in updates.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = deepcopy(value)
    return result


def _settings(updates):
    settings = _merge(default_settings(), updates if isinstance(updates, dict) else {})
    defaults = default_settings()
    # Service entry points opt into current published samples. Internal source
    # comparisons remain reproducible independently of changing live snapshots.
    settings["_sample_first"] = isinstance(updates, dict) and updates.get("_sample_first") is True
    if not isinstance(settings.get("rta_target_grade"), str) or settings["rta_target_grade"] not in RTA_GRADE_LABELS:
        settings["rta_target_grade"] = defaults["rta_target_grade"]
    # Explicit lists are authoritative, including deletion of the last build.
    # Only internal calls without a profile argument use workbook comparison.
    settings["hero_specs"] = (clean_spec_profiles(settings.get("hero_specs"))
                              if isinstance(updates, dict) and "hero_specs" in updates else None)
    for key in ("enhance_quality_min", "stop_quality_below", "completed_quality_min", "flat_weight_factor"):
        value = _number(settings[key])
        settings[key] = max(0, min(3 if "quality" in key else 1, value)) if value is not None else defaults[key]
    for key in ("salvage_score_cutoff_exclusive", "stop_review_from_enhancement"):
        value = _number(settings[key])
        settings[key] = value if value is not None and value >= 0 else defaults[key]
    for key in ("reference_values", "flat_weights", "speed_thresholds", "critical_minimum_units", "stage_quality_min"):
        if not isinstance(settings[key], dict):
            settings[key] = defaults[key]
    for stat in STATS:
        value = _number(settings["reference_values"].get(stat))
        settings["reference_values"][stat] = value if value is not None and value > 0 else defaults["reference_values"][stat]
    if not isinstance(settings["owned_heroes"], list):
        settings["owned_heroes"] = []
    settings["owned_heroes"] = [hero for hero in settings["owned_heroes"] if isinstance(hero, str) and hero.strip()]
    for key in ("critical_options_required_enabled", "critical_development_enabled", "speed_average_scoring_enabled"):
        if not isinstance(settings[key], bool):
            settings[key] = defaults[key]
    for stage, fallback in defaults["critical_minimum_units"].items():
        value = _number(settings["critical_minimum_units"].get(stage))
        settings["critical_minimum_units"][stage] = min(10, value) if value is not None and value >= 0 else fallback
    settings["stage_quality_min"] = {
        str(stage): value
        for stage in SCORE_STAGES
        if (value := _number(settings["stage_quality_min"].get(str(stage)))) is not None and 0 <= value <= 3
    }
    minimums = settings.get("build_speed_minimums")
    valid_rows = {b["source_row"] for b in evaluation_builds(RULES["builds"], settings["hero_specs"], include_samples=settings["_sample_first"],
                                                          sample_grade=settings["rta_target_grade"])}
    settings["build_speed_minimums"] = {}
    if isinstance(minimums, dict):
        for row, raw in minimums.items():
            source_row, minimum = _number(row), _number(raw)
            if (source_row in valid_rows and source_row == int(source_row) and minimum is not None and
                    0 <= minimum <= 600 and minimum == int(minimum)):
                settings["build_speed_minimums"][str(int(source_row))] = int(minimum)
    budgets = settings.get("build_speed_budgets")
    settings["build_speed_budgets"] = {}
    if isinstance(budgets, dict):
        for row, config in budgets.items():
            source_row = _number(row)
            if source_row not in valid_rows or not isinstance(config, dict):
                continue
            clean = {}
            for key, low, high in (("base_speed", 1, 250), ("boots_speed", 0, 60),
                                   ("extra_speed", 0, 100), ("exclusive_equipment_speed", 0, 100),
                                   ("realistic_substat_speed", 1, 60)):
                number = _number(config.get(key))
                if number is not None and low <= number <= high and number == int(number):
                    clean[key] = int(number)
            settings["build_speed_budgets"][str(int(source_row))] = clean
    return settings


def _stage_quality_threshold(stage, settings):
    """Stage overrides share one threshold across fit, score and decisions."""
    fallback = settings["completed_quality_min"] if stage == 15 else settings["enhance_quality_min"]
    if stage is None:
        return fallback
    return settings["stage_quality_min"].get(str(int(stage) // 3 * 3), fallback)


def _expected_units(item, build, stage, excluded_stats=()):
    starting = 3 if item["grade"] == "영웅" else 4 if item["grade"] == "전설" else max(3, len(item["substats"]))
    return min(starting, len(legal_useful_pool(item, build) - set(excluded_stats))) + int(stage) // 3


def _normalize(item):
    data = deepcopy(item) if isinstance(item, dict) else {}
    for key in ("slot", "set", "grade", "mainstat"):
        value = data.get(key)
        data[key] = value.strip() if isinstance(value, str) else ""
    data["set"] = canonical_set_name(data["set"])
    raw_score = data.get("gear_score")
    data["_invalid_gear_score"] = raw_score not in (None, "") and _number(raw_score) is None
    for key in ("level", "growth_level", "enhancement", "mainstat_value", "gear_score"):
        data[key] = _number(data.get(key))
    if data["growth_level"] is not None and data["growth_level"] != int(data["growth_level"]):
        data["growth_level"] = None
    if data.get("equipment_family") not in ("normal", "otherworld"):
        data["equipment_family"] = None
    if data["grade"].startswith("이계 "):
        data["equipment_family"] = "otherworld"
        data["grade"] = data["grade"].removeprefix("이계 ")
    # Retained screenshots/history can contain these obsolete inputs. They have
    # no role in the user's current policy and must not protect a disposition.
    data.pop("locked", None)
    data.pop("equipped", None)
    data.pop("speed_rolls", None)
    context = data.get("speed_context")
    if context is not None:
        if isinstance(context, dict):
            hero = context.get("hero")
            data["speed_context"] = {"hero": hero.strip() if isinstance(hero, str) else "",
                                     "total_speed": _number(context.get("total_speed"))}
            if "source_row" in context:
                data["speed_context"]["source_row"] = _number(context["source_row"])
        else:
            data["speed_context"] = {"hero": "", "total_speed": None}
    context = data.get("contribution_context")
    if context is not None:
        if isinstance(context, dict):
            hero = context.get("hero")
            data["contribution_context"] = {"hero": hero.strip() if isinstance(hero, str) else "",
                                             "other_critical_chance": _number(context.get("other_critical_chance"))}
            if "source_row" in context:
                data["contribution_context"]["source_row"] = _number(context["source_row"])
            if "target_critical_chance" in context:
                data["contribution_context"]["target_critical_chance"] = _number(context["target_critical_chance"])
        else:
            data["contribution_context"] = {"hero": "", "other_critical_chance": None}
    normalized = []
    entries = data.get("substats")
    if not isinstance(entries, list):
        entries = []
    for entry in entries:
        # Legacy exported items sometimes supply stat names and separate values.
        if isinstance(entry, str):
            entry = {"stat": entry, "value": None}
        if not isinstance(entry, dict):
            normalized.append({"stat": "", "value": None})
            continue
        stat = entry.get("stat", "")
        sub = {"stat": stat.strip() if isinstance(stat, str) else "", "value": _number(entry.get("value"))}
        # Optional evidence must survive history/OCR/API normalization. Missing
        # flags remain unknown; absence of a recycle icon does not prove unused.
        if isinstance(entry.get("modified"), bool):
            sub["modified"] = entry["modified"]
        if "enhanced_rolls" in entry:
            sub["enhanced_rolls"] = deepcopy(entry["enhanced_rolls"])
        normalized.append(sub)
    data["substats"] = normalized
    return data


def _validate(item):
    errors, missing = [], []
    slot, main = item["slot"], item["mainstat"]
    if not slot:
        missing.append("장비 부위")
    elif slot not in SLOTS:
        errors.append("지원하지 않는 장비 부위입니다.")
    if not item["set"]:
        missing.append("세트")
    if not main:
        missing.append("주옵션 종류")
    elif slot in SLOTS and main not in RULES["allowed_mainstats"][slot]:
        errors.append(f"{slot}에는 {main} 주옵션이 없습니다.")
    for key, label in (("enhancement", "강화 단계"), ("mainstat_value", "주옵션 수치")):
        value = item[key]
        if value is None or (key != "enhancement" and value <= 0):
            missing.append(label)
        elif value < 0:
            errors.append(f"{label}은 음수일 수 없습니다.")
    if item.get("_invalid_gear_score"):
        errors.append("게임 장비점수는 유한한 숫자로 입력하거나 비워두세요.")
    elif item["gear_score"] is not None:
        if item["gear_score"] < 0:
            errors.append("게임 장비점수는 음수일 수 없습니다.")
        elif item["gear_score"] == 0:
            missing.append("게임 장비점수 0: 화면 값 확인")
    stage = item["enhancement"]
    if stage is not None and (stage > 15 or stage != int(stage)):
        errors.append("강화 단계는 0부터 15까지의 정수여야 합니다.")
    context = item.get("speed_context")
    if context is not None:
        total = context["total_speed"]
        if context["hero"] not in {b["hero"] for b in RULES["builds"]} or total is None or not 0 < total <= 600 or total != int(total):
            errors.append("선턴 세팅의 영웅과 최종 속도를 확인하세요. 속도는 1부터 600까지의 정수여야 합니다.")
        else:
            piece_speed = item["mainstat_value"] if slot == "신발" and main == "속도" else next((s["value"] for s in item["substats"] if s["stat"] == "속도"), 0)
            if piece_speed is not None and total < piece_speed:
                errors.append("현재 장비를 포함한 최종 속도가 이 장비의 속도보다 낮습니다.")
        if "source_row" in context:
            matching_build = next((b for b in RULES["builds"] if b["source_row"] == context["source_row"]), None)
            if matching_build is None or matching_build["hero"] != context["hero"]:
                errors.append("최종 속도를 입력한 영웅과 빌드가 일치하지 않습니다.")
    context = item.get("contribution_context")
    if context is not None:
        other = context.get("other_critical_chance")
        target = context.get("target_critical_chance", 100)
        if context.get("hero") not in {b["hero"] for b in RULES["builds"]}:
            errors.append("치확 세팅을 입력한 영웅을 확인하세요.")
        if other is None or not 0 <= other <= 1000:
            errors.append("해당 장비 제외 총치확은 0부터 1000까지의 유한한 숫자여야 합니다.")
        if target is None or not 0 <= target <= 100:
            errors.append("유효 치확 상한은 0부터 100까지의 유한한 숫자여야 합니다.")
        if "source_row" in context:
            matching_build = next((b for b in RULES["builds"] if b["source_row"] == context["source_row"]), None)
            if matching_build is None or matching_build["hero"] != context.get("hero"):
                errors.append("치확 세팅의 영웅과 빌드가 일치하지 않습니다.")
    stats = item["substats"]
    if len(stats) > 4:
        errors.append("부옵션은 최대 4개까지 입력할 수 있습니다.")
    elif len(stats) < 3:
        missing.append("부옵션 3개 이상")
    names = [s["stat"] for s in stats if s["stat"]]
    if len(names) != len(set(names)):
        errors.append("동일한 부옵션 종류가 중복되었습니다.")
    for index, stat in enumerate(stats, 1):
        name = stat["stat"]
        if not name:
            missing.append(f"부옵션 {index} 종류")
        elif name not in STATS:
            errors.append(f"알 수 없는 부옵션입니다: {name}")
        if name and name == main:
            errors.append(f"주옵션과 부옵션이 중복됩니다: {name}")
        if slot == "무기" and name in ("방어력", "방어력%"):
            errors.append("무기에는 방어력 고정값·% 부옵션이 없습니다.")
        if slot == "갑옷" and name in ("공격력", "공격력%"):
            errors.append("갑옷에는 공격력 고정값·% 부옵션이 없습니다.")
        if stat["value"] is None or stat["value"] <= 0:
            missing.append(f"부옵션 {index} 수치")
        elif name in STATS and name.endswith("%") and stat["value"] > 100:
            errors.append(f"부옵션 {name} 수치가 100%를 넘습니다. 화면 인식값을 확인하세요.")
        if "enhanced_rolls" in stat and (not isinstance(stat["enhanced_rolls"], int) or
                                         isinstance(stat["enhanced_rolls"], bool) or not 0 <= stat["enhanced_rolls"] <= 5):
            errors.append(f"부옵션 {index}의 추가 강화 횟수는 0~5 정수여야 합니다.")
    return list(dict.fromkeys(errors)), list(dict.fromkeys(missing))


def _main_score(item, build):
    if item["slot"] in ("무기", "투구", "갑옷"):
        return 25
    stat = item["mainstat"]
    weights = build["substat_weights"]
    if stat in FLAT_STATS:
        return 8 if weights.get(stat + "%", 0) >= 2 else 0
    return {0: 0, 1: 7, 2: 17, 3: 25}.get(weights.get(stat, 0), 0)


def _effective_weight(stat, build, settings):
    if stat in TABLE_STATS:
        return assessment_weights(build).get(stat, 0)
    override = _number(settings["flat_weights"].get(stat))
    if override is not None:
        return max(0, min(3, override))
    return assessment_weights(build).get(stat + "%", 0) * settings["flat_weight_factor"]


def _assessment_weight(stat, item, build, settings):
    if stat == "속도" and item["slot"] == "신발" and item["mainstat"] != "속도" and is_speed_priority(build):
        return 0
    return _effective_weight(stat, build, settings)


def _score_weight(stat, item, build, settings):
    # Legacy flat weights remain readable as reference data, but zero-point
    # options cannot supply core/useful counts in the new scoring convention.
    if stat == "치명확률%":
        crit = critical_chance_context(item, build)
        if crit["known"] and crit["remaining"] == 0:
            return 0
    return _assessment_weight(stat, item, build, settings) if COMMUNITY_COEFFICIENTS.get(stat, 0) > 0 else 0


def _value_quality(item, build, settings):
    stage = item["enhancement"]
    if stage is None or any(s["value"] is None or s["value"] <= 0 for s in item["substats"]):
        return {"quality": None, "primary_quality": None, "primary_quality_raw": None, "weighted_units": None, "expected_units": None, "stat_details": []}
    pool = legal_useful_pool(item, build)
    expected = _expected_units(item, build, stage)
    refs = dict(settings["reference_values"])
    official_refs = growth_model(item)["reference_values"]
    for name, value in official_refs.items():
        # An explicit user change retains precedence over the shipped defaults.
        if refs[name] == default_settings()["reference_values"][name]:
            refs[name] = value
    details = []
    weighted = 0
    primary_points = 0
    for stat in item["substats"]:
        name, value = stat["stat"], stat["value"]
        reference = refs.get(name, 1)
        weight = _assessment_weight(name, item, build, settings)
        effective_value = effective_stat_value(name, value, item, build)
        units = effective_value / reference
        contribution = units * weight / 3
        weighted += contribution
        if weight >= 2:
            primary_points += effective_value * COMMUNITY_COEFFICIENTS.get(name, 0) * weight / 3
        details.append({"stat": name, "value": value, "reference": reference,
                        "effective_value": effective_value, "wasted_value": value - effective_value,
                        "weight": round(weight, 3), "units": round(units, 3),
                        "weighted_units": round(contribution, 3),
                        "weight_source": "사용자 지정" if name in settings["flat_weights"] else "고정 부옵 보수적 추정" if name in FLAT_STATS else priority_source(build)})
    primary_units = sum(s["units"] for s in details if s["weight"] >= 2 and COMMUNITY_COEFFICIENTS.get(s["stat"], 0) > 0)
    bonus_units = sum(s["units"] for s in details if 0 < s["weight"] < 2 and COMMUNITY_COEFFICIENTS.get(s["stat"], 0) > 0)
    distribution_total = primary_units + bonus_units
    return {"quality": round(weighted / expected, 3) if expected and pool else None,
            "primary_quality": round(primary_points / (expected * HERO_SCORE_UNIT), 3) if expected and pool else None,
            "primary_quality_raw": primary_points / (expected * HERO_SCORE_UNIT) if expected and pool else None,
            "primary_weighted_units": round(primary_points / HERO_SCORE_UNIT, 3),
            "primary_points_raw": primary_points,
            "priority_distribution": {"primary_units": round(primary_units, 3), "bonus_units": round(bonus_units, 3),
                                      "primary_share": round(primary_units / distribution_total, 3) if distribution_total else None,
                                      "bonus_share": round(bonus_units / distribution_total, 3) if distribution_total else None,
                                      "notice": "현재 부옵 수치를 비교 단위로 환산한 비중입니다. 주옵·우선도 0 옵션은 제외하며 실제 강화 횟수나 강화가 붙은 비율을 역산하지 않습니다."},
            "weighted_units": round(weighted, 3), "expected_units": expected,
            "available_useful": len(pool), "stat_details": details,
            "reference_source": "이계 공식 상승 분포의 평균 비교 단위 + 사용자 설정" if official_refs else "사용자 비교 단위"}


def _critical_development(item, critical, settings, value):
    stage = item["enhancement"]
    minimum = settings["critical_minimum_units"].get(str(int(stage) // 3 * 3)) if stage is not None else None
    main_supplied = [s for s in critical["required"] if item["slot"] in ("목걸이", "반지", "신발") and item["mainstat"] == s]
    details = {s["stat"]: s for s in value["stat_details"]}
    evaluated = []
    for stat in critical["required"]:
        if stat in main_supplied or stat not in details or minimum is None:
            continue
        detail = details[stat]
        evaluated.append({"stat": stat, "value": detail["value"], "reference": detail["reference"],
                          "units": detail["value"] / detail["reference"], "minimum_units": minimum,
                          "minimum_value": round(minimum * detail["reference"], 3)})
    weak = [s for s in evaluated if s["units"] + 1e-9 < s["minimum_units"]]
    return {"applied": settings["critical_development_enabled"], "met": not weak,
            "weak_stats": weak, "evaluated_stats": evaluated, "main_supplied": main_supplied,
            "stage": stage, "minimum_units": minimum, "source": "사용자 단계별 핵심 수치 비교 기준",
            "notice": "핵심 옵션의 현재 수치를 강화 단계별 비교 기준과 대조합니다. 실제 강화 횟수·최초 수치·최종 영웅 목표 능력치를 확정하지 않습니다."}


def _use_fit(item, build, settings, value):
    critical = critical_requirements(item, build)
    critical["applied"] = settings["critical_options_required_enabled"]
    development = _critical_development(item, critical, settings, value)
    pool = legal_useful_pool(item, build)
    weights = {s["stat"]: _score_weight(s["stat"], item, build, settings) for s in item["substats"]}
    core = sum(w >= 2 and is_core_priority(build, stat, w) for stat, w in weights.items())
    useful = sum(w >= 2 for w in weights.values())
    right_main = item["slot"] in ("목걸이", "반지", "신발")
    main_weight = assessment_weights(build).get(item["mainstat"], 0) if right_main else 0
    if item["mainstat"] == "치명확률%" and effective_stat_value(item["mainstat"], item.get("mainstat_value"), item, build) == 0:
        main_weight = 0
    main_core = main_weight >= 2 and is_core_priority(build, item["mainstat"], main_weight)
    core_with_main = core + int(main_core)
    useful_with_main = useful + int(main_weight >= 2)
    required = min(3, len(pool))
    threshold = _stage_quality_threshold(item["enhancement"], settings)
    quality = value["primary_quality_raw"]
    structural = bool(pool and core_with_main and useful >= required)
    valuable_units = quality * value["expected_units"] if quality is not None else 0
    concentration = bool(pool and core_with_main and useful and quality is not None and
                         valuable_units + 1e-9 >= max(3, threshold * (value["expected_units"] or 0)))
    eligible = bool((not critical["applied"] or critical["met"]) and
                    (not development["applied"] or development["met"]) and
                    mainstat_fit(item, build)["allowed"] and (structural or concentration) and
                    quality is not None and quality + 1e-9 >= threshold)
    return {"eligible": eligible, "structural": structural, "core_with_main": core_with_main,
            "decision_quality": quality,
            "useful_with_main": useful_with_main, "core_substats": core, "useful_substats": useful,
            "required_useful": required, "available_useful": len(pool),
            "legal_useful_stats": sorted(pool), "main_core_credit": bool(main_core),
            "concentration": concentration and not structural, "quality_threshold": threshold,
            "mainstat_inferred": right_main, "target_stats_verified": False,
            "critical_requirements": critical,
            "critical_development": development,
            "notice": "주옵 종류는 핵심/유효 충족에 반영하고 주옵 수치를 부옵 성장 점수에 더하지 않습니다. 영웅 목표 능력치는 전체 세팅의 별도 참고값이며 단일 장비에서 달성 여부를 확정하지 않습니다."}


def _speed_assessment(item, build, settings, value, fit):
    """Speed chasing cannot erase independently useful stats of the same build.

    Both the card and whole-item decision use this result. A balanced exception
    says nothing about the final equipped hero's speed or future speed rolls.
    """
    stage = item["enhancement"]
    speed_stat = next((s for s in item["substats"] if s["stat"] == "속도"), None)
    current = speed_stat["value"] if speed_stat else 0
    valid_stage = stage is not None and 0 <= stage <= 15 and stage == int(stage)
    applicable = bool(item["slot"] != "신발" and is_speed_priority(build) and not speed_requirement(item, build, settings)["applicable"] and
                      item["grade"] in ("전설", "영웅") and valid_stage and current is not None)
    remaining = max(0, 5 - int(stage) // 3 - int(item["grade"] == "영웅" and stage < 12)) if applicable else None
    # An absent speed option has no future growth to assume.
    projected = current + remaining * 3 if applicable and speed_stat else 0 if applicable else None
    low = bool(applicable and projected <= 15)
    pool = legal_useful_pool(item, build) - {"속도"}
    other = [s for s in value["stat_details"] if s["stat"] != "속도" and
             _score_weight(s["stat"], item, build, settings) >= 2]
    useful = len(other)
    core = sum(is_core_priority(build, s["stat"], _score_weight(s["stat"], item, build, settings)) for s in other)
    right_main = item["slot"] in ("목걸이", "반지", "신발")
    main_weight = assessment_weights(build).get(item["mainstat"], 0)
    main_core = right_main and item["mainstat"] != "속도" and main_weight >= 2 and is_core_priority(build, item["mainstat"], main_weight)
    expected = _expected_units(item, build, stage, ("속도",)) if valid_stage and pool else None
    threshold = _stage_quality_threshold(stage, settings)
    minimum = expected * threshold * HERO_SCORE_UNIT if expected is not None else None
    raw = sum(s.get("effective_value", s["value"]) * COMMUNITY_COEFFICIENTS[s["stat"]] *
              _score_weight(s["stat"], item, build, settings) / 3 for s in other) if value["primary_quality_raw"] is not None else None
    structural = bool(pool and (core or main_core) and useful >= min(3, len(pool)))
    concentration = bool(pool and (core or main_core) and useful and raw is not None and
                         raw / HERO_SCORE_UNIT + 1e-9 >= max(3, threshold * (expected or 0)))
    errors, missing = _validate(item)
    exception = bool(low and item["set"] in build["set_combination"].split("+") and
                     not errors and not missing and len(item["substats"]) == 4 and
                     fit["eligible"] and useful >= 2 and (structural or concentration) and
                     raw is not None and minimum is not None and raw + 1e-9 >= minimum)
    return {"applicable": applicable, "low_projection": low, "blocked": low and not exception,
            "balanced_exception": exception, "current_speed": current, "projected_speed": projected,
            "remaining_opportunities": remaining if speed_stat else 0 if applicable else None,
            "cutoff": 15, "non_speed_score": round(raw, 1) if raw is not None else None,
            "non_speed_score_raw": raw, "non_speed_minimum": round(minimum, 1) if minimum is not None else None,
            "non_speed_minimum_raw": minimum, "non_speed_useful_count": useful,
            "notice": "속도 제외 유효 수치가 같은 단계의 개인 기준을 독립적으로 충족하면 같은 영웅의 사용 후보로 남깁니다. 주옵·핵심 수치 조건도 필요하며 최종 영웅 속도나 다른 부위의 보충을 충족했다고 가정하지 않습니다. 남은 기회 ×3은 개인 속도 성장 비교입니다."}


def _hero_score(item, build, settings, value, fit):
    """Expose current hero-specific substat points and future target thresholds.

    Fixed community coefficients are adjusted by hero priorities. Growth
    references only govern the separate critical-amount gate.
    """
    stage = item["enhancement"]
    invalid, missing = _validate(item)
    known = not invalid and not missing and value["primary_quality_raw"] is not None
    minimum_units = value["expected_units"]
    threshold = _stage_quality_threshold(stage, settings)
    current_minimum = minimum_units * threshold * HERO_SCORE_UNIT if minimum_units is not None else None
    stat_scores = []
    raw_score = 0
    for stat in value["stat_details"]:
        weight = _score_weight(stat["stat"], item, build, settings)
        coefficient = COMMUNITY_COEFFICIENTS.get(stat["stat"], 0)
        effective_value = stat.get("effective_value", stat["value"])
        points = effective_value * coefficient * weight / 3 if weight >= 2 else 0
        raw_score += points
        stat_scores.append({"stat": stat["stat"], "value": stat["value"], "weight": round(weight, 3),
                            "effective_value": effective_value, "wasted_value": stat["value"] - effective_value,
                            "points": round(points, 1), "coefficient": coefficient, "reference": stat["reference"],
                            "role": priority_role(build, stat["stat"], weight)})
    budget = speed_budget(item, build, settings)
    # Actual substat growth never changes when only the speed target changes.
    # The speed budget remains an independent fit check and explanatory value.
    score_met = raw_score + 1e-9 >= current_minimum if known and current_minimum is not None else None
    blockers = []
    critical = fit["critical_requirements"]
    development = fit["critical_development"]
    set_matched = item["set"] in build["set_combination"].split("+")
    if not set_matched:
        blockers.append("세트 부적합")
    if not mainstat_fit(item, build)["allowed"]:
        blockers.append("주옵션 부적합")
    if critical["applied"] and critical["missing"]:
        blockers.append("핵심 옵션 누락: " + ", ".join(critical["missing"]))
    if development["applied"] and development["weak_stats"]:
        blockers.append("핵심 수치 부족: " + ", ".join(f"{s['stat']} {s['value']:g}" for s in development["weak_stats"]))
    if not fit["structural"] and not fit["concentration"]:
        blockers.append("유효 옵션 조합 부족")
    requirement = speed_requirement(item, build, settings)
    hard_speed_requirement = requirement["hard_requirement"]
    is_opener = hard_speed_requirement and requirement["role_kind"] == "opener"
    if score_met is False:
        blockers.append("현재 단계 점수 미달")
    speed = _speed_assessment(item, build, settings, value, fit)
    opener = requirement
    # Keep target_met as an observation of the actual equipped total. When that
    # total is absent, the equal-share loadout plan supplies the independent
    # minimum-speed gate for every hard minimum, including ordinary damage builds.
    speed_check = budget["minimum_check"]
    effective_speed_met = (opener["target_met"] if opener["target_met"] is not None else
                           speed_check["met"] if speed_check["known"] else None)
    unresolved_speed = effective_speed_met is not True
    opener_pending = bool(hard_speed_requirement and unresolved_speed and known and set_matched and mainstat_fit(item, build)["allowed"] and
                          opener["target_met"] is None and
                          (fit["eligible"] or _speed_protection(item, settings)["active"]))
    opener_below = bool(hard_speed_requirement and known and opener["target_met"] is False)
    if opener_below:
        blockers.insert(0, f"{'선턴 목표' if is_opener else '빌드 최소'} 속도 {opener['target_speed']:g} 미달 · 최종 속도 {opener['total_speed']:g}")
    speed_blocked = speed["blocked"]
    if speed_blocked:
        blockers.append("속도 비교 기준 미달 · 다른 유효 수치 기준도 미달")
    cautions = [f"속도 {speed['current_speed']:g} · 착용 시 최종 영웅 속도 확인 필요"] if speed["balanced_exception"] else []
    if budget["known"] and budget["speed_delta"] < 0:
        cautions.append("필요 평균보다 속도가 낮아 다른 부위의 속도 여유가 필요합니다. 평균 차이는 장비 한 부위의 착용 불가 조건이 아닙니다.")
    if requirement["enforcement"] in ("statistical_reference", "target_reference"):
        reference_label = "저장한 목표·전후 속도" if requirement["enforcement"] == "target_reference" else "Hero Library의 통계 참고 속도"
        cautions.append(f"{reference_label}를 사용한 보정입니다. 확정 착용 하한이 아닙니다.")
        if requirement["target_met"] is False:
            cautions.append(f"입력한 전체 속도 {requirement['total_speed']:g}는 참고값 {requirement['target_speed']:g}보다 낮지만 이 비교만으로 추천에서 제외하지 않습니다.")
    crit = critical_chance_context(item, build)
    if crit["known"]:
        wasted = sum(s["value"] - effective_stat_value(s["stat"], s["value"], item, build)
                     for s in item["substats"] if s["stat"] == "치명확률%" and s["value"] is not None)
        if item["mainstat"] == "치명확률%" and item["mainstat_value"] is not None:
            wasted += item["mainstat_value"] - effective_stat_value(item["mainstat"], item["mainstat_value"], item, build)
        if wasted > 0:
            cautions.append(f"입력한 전체 세팅에서 이 장비의 치확 {wasted:g}%는 유효 상한 초과로 기여점수에서 제외합니다. 해당 장비 제외 총치확 {crit['other_critical_chance']:g}%·유효 상한 {crit['target']:g}% 기준입니다.")
    unpublished_hold = len(item["substats"]) == 3 and (
        settings["conservative_policy"] or item["grade"] != "영웅" or stage is None or stage > 9
    )
    fit_met = bool(known and set_matched and fit["eligible"] and not speed_blocked and not unpublished_hold and
                   (not hard_speed_requirement or effective_speed_met is True))
    statistical_speed_review = bool(
        requirement["enforcement"] in ("statistical_reference", "target_reference") and
        budget["known"] and budget["stage_delta"] < 0 and
        requirement["target_met"] is not True
    )
    if not known:
        action, tone, reason = "확인 필요", "hold", "입력되지 않은 옵션 수치나 강화 단계를 확인하세요."
    elif unpublished_hold:
        action, tone, reason = "확인 필요", "hold", "미공개 네 번째 부옵을 포함해 잠정 평가입니다. 시험 강화 설정을 확인하세요."
    elif opener_below:
        action, tone, reason = "선턴 목표 미달" if is_opener else "최소 속도 미달", "stop", f"최종 속도 {opener['total_speed']:g}는 {'선턴 참고 목표' if is_opener else '해당 빌드 최소 속도'} {opener['target_speed']:g}보다 {opener['shortfall']:g} 부족합니다. 다른 옵션 점수로 보상하지 않습니다."
    elif opener_pending:
        if speed_check["known"]:
            if budget["comparison_kind"] == "boots_main":
                comparison = f"속도 신발 완성 기준 {speed_check['minimum']:g} · 현재 주옵 {speed_check['current']:g}"
            else:
                comparison = f"신발 속도 {budget['boots_speed']:g} 기준 남은 {budget['contributing_slots']}부위 필요 평균 {budget['average_required']:g} · 현재 부옵 {speed_check['current']:g}"
            growth_note = "남은 강화에서 속도 상승이 필요합니다. " if speed_check["status"] == "growth_required" else ""
            action, tone, reason = "속도 보완 필요", "hold", comparison + ". " + growth_note + "다른 부위에서 보완해야 하는 조건부 사용 후보입니다. 장비 전체 처분 조건은 아닙니다."
        else:
            action, tone, reason = "선턴 목표 확인 필요" if is_opener else "최소 속도 확인 필요", "hold", "필요 평균을 계산할 기본 속도·전용장비 추가 속도·목표 속도 정보를 확인해야 합니다."
    elif item["gear_score"] is not None and item["gear_score"] < settings["salvage_score_cutoff_exclusive"]:
        action, tone, reason = "확인 필요", "hold", "게임 장비점수가 분해 검토 기준 미만입니다."
    elif fit_met:
        action, tone = ("보관 후보", "keep") if stage == 15 else ("강화 진행", "keep")
        reason = ("속도 외 핵심·유효 수치 기준 충족" if speed["balanced_exception"] else "점수와 핵심 옵션 기준 충족") if stage == 15 else f"+{min(15, int(stage) // 3 * 3 + 3)}까지 강화 후 다시 판별"
        if hard_speed_requirement and speed_check["basis"] == "slot_average" and effective_speed_met is True:
            reason = f"남은 {budget['contributing_slots']}부위 필요 평균 속도 {budget['average_required']:g} 충족 · 주옵과 유효 수치 조건 충족" if stage == 15 else reason + " · 필요 평균 속도 충족"
        elif budget["known"] and opener["target_met"] is not True:
            reason = "부옵 성장과 핵심 옵션 기준 충족 · 속도 평균 적합도는 별도 확인" if stage == 15 else reason + " · 속도 평균 적합도는 별도 확인"
        elif hard_speed_requirement:
            reason = f"해당 빌드 {'선턴 참고 목표' if is_opener else '최소'} 속도 {opener['target_speed']:g} 충족 · 주옵과 유효 수치 조건 충족" if stage == 15 else reason + f" · 현재 빌드 최소 속도 {opener['target_speed']:g} 충족"
    else:
        action, tone = ("보관 비추천", "stop") if stage == 15 else ("강화 중단", "stop")
        reason = blockers[0] if blockers else "영웅의 사용 기준 미달"
    thresholds = []
    for target in SCORE_STAGES:
        expected = _expected_units(item, build, target)
        target_quality = _stage_quality_threshold(target, settings)
        thresholds.append({"stage": target, "minimum": round(expected * target_quality * HERO_SCORE_UNIT, 1),
                           "expected_units": expected, "quality_min": target_quality,
                           "is_current": stage is not None and int(stage) // 3 * 3 == target})
    return {"score_schema_version": 2, "decision_scope": "hero_build",
            "score": round(raw_score, 1) if known else None,
            "raw_score": round(raw_score, 1) if known else None,
            "speed_adjustment": budget["point_adjustment"] if known else None,
            "speed_fit_adjustment": budget["point_adjustment"] if known else None,
            "speed_adjustment_applied": False,
            "label": "부옵 성장점수", "stage": stage,
            "minimum": round(current_minimum, 1) if current_minimum is not None else None,
            "delta": round(raw_score - current_minimum, 1) if known and current_minimum is not None else None,
            "score_met": score_met, "fit_met": fit_met, "action": action, "tone": tone, "reason": reason,
            "blockers": blockers, "cautions": cautions, "speed_assessment": speed,
            "opener_speed": opener, "conditional_speed_use": opener_pending,
            "speed_requirement": requirement,
            "speed_budget": budget,
            "effective_speed_met": effective_speed_met,
            "statistical_speed_review": statistical_speed_review,
            "hero_target_reference": target_reference(build),
            "thresholds": thresholds, "stat_scores": stat_scores,
            "notice": "부옵 성장점수는 실제 주력 부옵 수치에 공통 환산율과 영웅의 상대 우선순위를 적용합니다. 최고 유효 우선순위는 전액 반영하며 최우선5를 지정할 필요가 없습니다. 우선도1·0, 깡 부옵, 주옵 수치는 성장 합산에서 제외합니다. 선택 주옵은 추천점수에, 깡 부옵은 실제 총 기여점수의 보조 기여에 반영합니다. 입력한 전체 치확 세팅에만 초과분을 차감합니다. 속도 평균 차이와 보정값은 별도 적합도이며 성장점수에 더하거나 빼지 않습니다. 단계별 최소값은 기존 임시 개인 기준으로 유지하며 영웅별 추천 탈락은 장비 전체 처분을 뜻하지 않습니다."}


def _build_result(item, build, settings, *, compact=False, main_profile=None, check_upgrade_rolls=False, recheck_roll=None):
    value = _value_quality(item, build, settings)
    fit = _use_fit(item, build, settings, value)
    critical = fit["critical_requirements"]
    main_profile = main_profile if main_profile is not None else mainstat_fit(item, build)
    hero_score = ({"speed_budget": speed_budget(item, build, settings),
                   "speed_requirement": speed_requirement(item, build, settings)}
                  if compact else _hero_score(item, build, settings, value, fit))
    contribution = hero_contribution(item, build, assessment_weights(build), hero_score["speed_budget"]["point_adjustment_raw"])
    result = {
        "hero": build["hero"], "build_type": build["build_type"], "sets": build["set_combination"],
        "source_row": build["source_row"], "use_fit": fit, "hero_score": hero_score,
        "hero_contribution": contribution, "critical_fit": critical, "mainstat_profile": main_profile,
    }
    result["upgrade_judgment"] = assess_upgrade(item, build, result, settings, include_plan=not compact,
                                               check_upgrade_rolls=check_upgrade_rolls, recheck_roll=recheck_roll)
    if settings.get("_sample_first") is True:
        judgment = result["upgrade_judgment"]
        judgment["target_attainment"] = assess_slot_target(item, build, settings)
        # From +9 a piece that cannot reach 90% of the rank target even with
        # average remaining rolls stops for this hero (app/attainment_outlook.py).
        if judgment.get("classification") != "stop":
            # Every unfinished piece carries its "+15 예상" for the card; only
            # +9 and later non-opener pieces stop on it.
            outlook = assess_outlook(item, build, settings, first_stage=0)
            if outlook is not None:
                judgment["attainment_outlook"] = outlook
                if (not outlook["met"] and "opener" not in judgment and
                        item.get("enhancement", 0) >= OUTLOOK_FIRST_STAGE):
                    judgment.update(
                        classification="stop", action="강화 중단", tone="stop", eligible=False,
                        reason=(f"남은 강화 {outlook['remaining_rolls']}회가 모두 유효 부옵에 붙어도 "
                                f"{'재련 후 ' if outlook['reforged'] else ''}"
                                f"{outlook['grade_label'] or '목표'} 달성도 {outlook['score']:g}%로 "
                                f"기준 {outlook['minimum']}%에 미달합니다."))
        # Display only: a combination without its own official target is
        # compared with Fribbels samples of the same combination (never used
        # for verdicts; the build's own weights are kept).
        if (judgment.get("classification") != "stop" and not judgment["target_attainment"].get("known") and
                not build.get("_sample_reference")):
            fallback = fribbels_set_reference(build["hero"], build["set_combination"], settings.get("rta_target_grade"))
            if fallback is not None:
                proxy = {**build, "_sample_reference": fallback}
                reference_attainment = assess_slot_target(item, proxy, settings)
                if reference_attainment.get("known"):
                    reference_attainment.update(reference_kind="fribbels_set", sample_count=fallback["sample_count"],
                                                grade_label="같은 세트 유저")
                    judgment["reference_attainment"] = reference_attainment
                    reference_outlook = assess_outlook(item, proxy, settings, first_stage=0)
                    if reference_outlook is not None:
                        judgment["reference_outlook"] = {**reference_outlook, "grade_label": "같은 세트 유저"}
    if compact:
        return result

    source_weights = {s["stat"]: build["substat_weights"].get(s["stat"], 0) for s in item["substats"]}
    weights = {s["stat"]: _score_weight(s["stat"], item, build, settings) for s in item["substats"]}
    core = sum(v == 3 for v in source_weights.values())
    useful = sum(v >= 2 for v in source_weights.values())
    matched = item["set"] in build["set_combination"].split("+")
    main = _main_score(item, build)
    rank = build["rank"]
    rank_points = (4 - rank) * 7 if isinstance(rank, (int, float)) else 12
    compatibility = round(rank_points + main + 4.5 * sum(source_weights.values()), 1) if matched and main > 0 else 0
    # The workbook score has the original input gates, independent of heuristic settings.
    exact_eligible = len(item["substats"]) == 4 and all(s["stat"] in TABLE_STATS for s in item["substats"])
    score = compatibility if exact_eligible and item["gear_score"] is not None and item["gear_score"] >= 27 else 0
    development = fit["critical_development"]
    status = ("세트 부적합" if not matched else "주옵 부적합" if not main_profile["allowed"] else
              "핵심 옵션 부족 · 조건부" if critical["applied"] and not critical["met"] else
              "핵심 옵션 성장 부족 · 조건부" if development["applied"] and development["weak_stats"] else
              ("빌드 필요 평균 속도 보완 필요" if hero_score["speed_budget"]["minimum_check"]["basis"] == "slot_average" else
               "선턴 목표 속도 확인 필요" if hero_score["speed_requirement"]["role_kind"] == "opener" else "빌드 최소 속도 확인 필요") if hero_score["conditional_speed_use"] else
              "속도·다른 유효 수치 기준 미달" if hero_score["speed_assessment"]["blocked"] else
              "다른 유효 수치 충족 · 최종 속도 확인" if hero_score["speed_assessment"]["balanced_exception"] else
              "실사용 조건 충족" if fit["eligible"] else "세트·주옵 일치만")
    reason = (f"세트 {'일치' if matched else '불일치'} · 주옵 {'허용' if main_profile['allowed'] else '부적합'} · 주옵 참고점수 {main}점 · 주옵 포함 핵심 {fit['core_with_main']}개 · 유효 부옵 {fit['useful_substats']}/{fit['required_useful']}개")
    if item["slot"] in ("목걸이", "반지", "신발"):
        reason += " (주옵은 부옵 가중치에서 추정)"
    if critical["applied"] and critical["missing"]:
        reason += " · 권장 핵심 옵션 누락: " + ", ".join(critical["missing"]) + " — 우선 추천에서 제외; 다른 부위 보충·옵션 변환을 확인해야 하는 조건부 비교입니다."
    if development["applied"] and development["weak_stats"]:
        reason += " · 핵심 옵션 성장 부족: " + ", ".join(f"{s['stat']} {s['value']:g} < 단계별 비교 기준 {s['minimum_value']:g}" for s in development["weak_stats"]) + " — 다른 부옵·보조 옵션 수치로 부족을 상쇄하지 않습니다."
    result.update({
        "source_url": build.get("source_url"),
        "rank": rank, "usage_pct": build["usage_pct"], "notes": build.get("notes", ""),
        "score": score, "workbook_score": score, "compatibility_score": compatibility,
        "conditionally_scored": not exact_eligible or item["gear_score"] is None,
        "mainstat_score": main, "mainstat_inferred": main_profile["inferred"],
        "core_count": core, "core_or_useful_count": useful, "status": status,
        "speed_weight": assessment_weights(build).get("속도", 0),
        "weights": source_weights, "heuristic_weights": weights, "reason": reason,
        "priority_1": build.get("substat_priority_1", ""), "priority_2": build.get("substat_priority_2", ""),
        "value_evaluation": value, "speed_role": speed_role(build),
        "hero_target_reference": target_reference(build),
        "user_hero_spec": deepcopy(build.get("_user_spec")),
        "rta_target_grade": settings["rta_target_grade"],
        "rta_profile_grade": (build.get("_sample_reference") or {}).get("official_grade"),
        "rta_grade_status": "selected_grade" if build.get("_sample_reference") else "manual_fallback",
        **({} if build.get("_sample_reference") else
           {"rta_target_gap": target_gap(build["hero"], build["set_combination"], settings["rta_target_grade"])}),
        "custom_build": bool(build.get("_custom_build")),
        "priority_source": priority_source(build),
        "decision_eligible": matched and fit["eligible"] and not hero_score["speed_assessment"]["blocked"] and (not hero_score["opener_speed"]["applicable"] or hero_score["fit_met"]), "decision_driver": False,
        "meta": (meta_for(build["hero"], sample_first=True, grade=settings["rta_target_grade"])
                 if settings.get("_sample_first") is True else meta_for(build["hero"])),
        "owned": build["hero"] in settings["owned_heroes"],
    })
    result["reforge_assessment"] = assess_reforge(item, build, assessment_weights(build), result.get("hero_contribution"))
    boots = result["upgrade_judgment"].get("boots_mainstat_requirement", {})
    if boots.get("applied") and boots.get("met") is False:
        result["decision_eligible"] = False
        result["status"] = "신발 주옵 부적합"
    else:
        main_requirement = result["upgrade_judgment"].get("mainstat_requirement", {})
        if main_requirement.get("applied") and main_requirement.get("met") is not True:
            result["decision_eligible"] = False
            result["status"] = "주옵 부적합" if main_requirement.get("met") is False else "주옵 기준 확인"
    return result


def _speed_protection(item, settings, speed_rolls=None):
    speed = next((s["value"] for s in item["substats"] if s["stat"] == "속도"), None)
    final = reforged_speed({**item, "speed_rolls": speed_rolls}) if speed is not None else None
    if final is not None and final >= HIGH_SPEED_KEEP:
        # A speed substat above 19 (after the 85 +15 reforge) keeps any piece,
        # boots and flat mains included.
        return {"active": True, "speed": speed, "reforged_speed": final, "threshold": HIGH_SPEED_KEEP,
                "high_speed": True, "stage": item["enhancement"], "heuristic": True}
    if item["slot"] == "신발" or not settings["speed_protection_enabled"] or speed is None or item["enhancement"] is None or item["grade"] not in ("전설", "영웅"):
        return {"active": False, "speed": speed, "threshold": None, "heuristic": True}
    stage_key = str(int(item["enhancement"]) // 3 * 3)
    table = settings["speed_thresholds"].get(item["grade"], {})
    threshold = _number(table.get(stage_key)) if isinstance(table, dict) else None
    return {"active": threshold is not None and speed >= threshold,
            "speed": speed, "threshold": threshold, "stage": int(item["enhancement"]), "heuristic": True}


def _speed_projection(item, candidates, settings):
    """A user's +3 comparison assumption, never a game roll probability model."""
    grade, stage = item["grade"], item["enhancement"]
    speed_stat = next((s for s in item["substats"] if s["stat"] == "속도"), None)
    current = speed_stat["value"] if speed_stat is not None else 0
    def priority(row):
        return (not row["hero_score"]["opener_speed"]["applicable"] and
                role_requires_speed(row["speed_role"], row["speed_weight"]))
    speed_candidates = [r for r in candidates if priority(r)]
    threshold = _stage_quality_threshold(stage, settings)
    balanced = [r for r in candidates if r["decision_eligible"] and r["hero_score"]["speed_assessment"]["balanced_exception"]]
    other_candidates = [r for r in candidates if r["decision_eligible"] and
                        (not priority(r) or r["hero_score"]["speed_assessment"]["balanced_exception"])]
    result = {
        "grade": grade or None, "stage": stage, "current_speed": current,
        "has_speed_substat": speed_stat is not None, "assumed_gain": 3,
        "remaining_rolls": None, "remaining_upgrade_opportunities": None,
        "projected_speed": None, "cutoff": 15, "low_projection": False,
        "applicable": False, "matched": False, "applied": False,
        "speed_priority_candidates": len(speed_candidates),
        "speed_priority_heroes": sorted({r["hero"] for r in speed_candidates}),
        "other_stat_candidates": len(other_candidates),
        "other_stat_heroes": sorted({r["hero"] for r in other_candidates}),
        "balanced_heroes": sorted({r["hero"] for r in balanced}),
        "other_stat_threshold": threshold, "score_cutoff": None,
        "low_stage_score": False, "reasons": [], "matches_reason": "",
        "is_official": False,
        "scope_label": "일반 속도 빌드의 사용자 비교 기준 · 별도 최소 속도가 지정된 빌드 제외",
        "notice": "남은 속도 상승마다 +3으로 보는 사용자 가정입니다. 실제 최대 상승량·평균·강화 확률을 뜻하지 않습니다.",
    }
    if candidates and all(r["hero_score"]["opener_speed"]["applicable"] for r in candidates):
        if all(r["hero_score"]["speed_requirement"]["enforcement"] == "statistical_reference" for r in candidates):
            result["reasons"].append("영웅별 통계 참고 속도가 있는 빌드는 단일 부위의 +15 속도 15 처분 규칙 대신 평균 속도 차이를 별도 적합도로 확인합니다. 성장·추천점수에는 합산하지 않으며 통계 참고값은 확정 하한이 아닙니다.")
        else:
            result["reasons"].append("속도 목표가 있는 빌드는 단일 부위의 +15 속도 15 비교 대신 빌드별 총속도 목표 또는 통계 참고값을 함께 확인합니다.")
    elif item["slot"] == "신발":
        if item["mainstat"] == "속도":
            result["reasons"].append("속도 주옵 신발은 부옵 속도 성장 규칙에서 제외하고 주옵·다른 부옵으로 평가합니다.")
        else:
            result["reasons"].append("신발은 부옵 예상 속도 처분 규칙에서 제외하고 주옵 적합도와 유효 부옵의 종류·수치로 사용처를 평가합니다.")
    elif grade not in ("전설", "영웅"):
        result["reasons"].append("등급이 확인되지 않아 남은 속도 상승 기회를 계산하지 않았습니다. 일반 장비 추천은 계속합니다.")
    elif stage is None or not 0 <= stage <= 15 or stage != int(stage):
        result["reasons"].append("강화 단계가 확인되지 않아 예상 속도 규칙을 적용하지 않았습니다.")
    elif current is None:
        result["reasons"].append("현재 속도 수치가 확인되지 않아 예상 속도 규칙을 적용하지 않았습니다.")
    elif speed_stat is None and grade == "영웅" and len(item["substats"]) < 4:
        result["remaining_rolls"] = 0
        result["reasons"].append("현재 공개된 부옵에 속도가 없습니다. 미공개 네 번째 옵션의 속도 등장은 가정하지 않고 다른 부옵을 평가합니다.")
    else:
        used = int(stage) // 3 - (1 if grade == "영웅" and stage >= 12 else 0)
        remaining = (4 if grade == "영웅" else 5) - used
        result["remaining_upgrade_opportunities"] = remaining
        # No existing speed substat means no future speed roll to invest in.
        result["remaining_rolls"] = remaining if speed_stat is not None else 0
        result["projected_speed"] = current + result["remaining_rolls"] * 3
        result["low_projection"] = result["projected_speed"] <= 15
        result["applicable"] = True
        if grade == "전설" and stage in (6, 9, 12):
            cutoff = {6: 50, 9: 60, 12: 70}[stage]
            result["score_cutoff"] = cutoff
            result["low_stage_score"] = item["gear_score"] is not None and item["gear_score"] < cutoff
        if speed_stat is None:
            result["reasons"].append("현재 부옵에 속도가 없어 다른 부옵의 사용처를 평가합니다. 존재하지 않는 속도 부옵의 미래 상승을 가정하지 않습니다.")
        else:
            result["reasons"].append(f"현재 속도 {current:g} + 남은 기회 {result['remaining_rolls']}회 × 사용자 가정 3 = +15 매번 +3 비교값 {result['projected_speed']:g}입니다.")
        if grade == "영웅" and stage < 12:
            result["reasons"].append("영웅 장비의 +9→+12 새 부옵 공개 단계는 속도 상승 기회에서 제외했습니다.")
        if result["low_projection"] and other_candidates:
            result["matches_reason"] = ("매번 +3 비교값이 15 이하이지만 같은 영웅의 속도 제외 핵심·유효 수치가 독립 기준을 충족해 사용처를 우선합니다. 최종 영웅 속도는 별도 확인이 필요합니다."
                                        if balanced else "매번 +3 비교값이 15 이하이지만 다른 영웅의 주옵·유효 부옵·수치 기준을 충족해 사용처를 우선합니다.")
        elif result["low_projection"] and speed_candidates:
            result["matched"] = True
            result["matches_reason"] = "속도 최우선 빌드의 매번 +3 비교값이 15 이하이고, 현재 평가 범위에서 다른 주옵·유효 부옵·수치 사용 기준을 충족하는 빌드가 없어 처분 후보입니다."
        elif result["low_projection"]:
            result["matches_reason"] = "평가 범위에 속도 최우선 빌드가 없어 속도 비교값만으로 처분 후보를 만들지 않습니다."
        else:
            result["matches_reason"] = "사용자 가정의 +15 예상 속도가 15를 넘어 낮은 예상 속도 처분 규칙에 해당하지 않습니다."
        if result["low_stage_score"]:
            result["reasons"].append(f"전설 +{int(stage)} 장비점수 {item['gear_score']:g}는 사용자 보조 기준 {result['score_cutoff']}점 미만입니다. 다른 유효 부옵의 사용처가 있으면 그 예외를 우선합니다.")
    return result, other_candidates


def _decision_quality(row):
    """Bonus options cannot increase the primary-value ranking/decision."""
    value = row["value_evaluation"]
    quality = row["use_fit"].get("decision_quality")
    return quality if quality is not None else value.get("primary_quality", value.get("quality"))


def _contribution_rank(row):
    """Compare primary contribution before any qualified flat supplement."""
    contribution = row["hero_contribution"]
    supplementary = contribution.get("supplemental_substat_score_raw")
    supplementary = (supplementary if row.get("upgrade_judgment", {}).get("eligible") is True and
                      _number(supplementary) is not None else 0)
    return (contribution["recommendation_complete"],
            contribution["recommendation_score_raw"] if contribution["recommendation_complete"] else 0,
            _decision_quality(row) or 0, supplementary)


def evaluate_item(item, settings=None, *, recheck_roll=None):
    """An explicit mode selects projected stats while preserving original input."""
    if isinstance(item, dict) and item.get("evaluate_reforged") is True:
        return _evaluate_reforged_item(item, settings)
    return _evaluate_current_item(item, settings, recheck_roll=recheck_roll)


def prepare_inventory_evaluator(settings=None, *, today=None):
    """Reuse the build criteria across a read-only inventory review."""
    active = _settings(settings)
    builds = _judging_builds(active, today=today)
    matching = {}
    selected_heroes = set(active["owned_heroes"])
    hero_names = frozenset(build["hero"] for build in builds)

    def candidate(row):
        judgment = row["upgrade_judgment"]
        attainment = judgment.get("target_attainment") or {}
        return {"name": row["hero"], "build": judgment["build_type"], "action": judgment["action"],
                "sets": row["sets"], "reason": judgment["reason"],
                "attainment": attainment.get("score") if attainment.get("known") else None}

    def evaluate(source, hero=None, *, recheck=False):
        item = _normalize(source)
        level = item["growth_level"] if item["growth_level"] is not None else item["level"]
        if level is None or level < 85:
            if recheck:
                raise ValueError("85레벨 이상 장비만 다시 판별할 수 있습니다.")
            if level is None or hero:
                return None
            # 2026-12-08: gear below level 85 is no longer worth enhancing or
            # keeping; locked or equipped pieces stay protected by the callers.
            return {"category": "dispose", "action": "처분 후보", "tone": "stop", "classification": "stop",
                    "reason": f"{level:g}레벨 장비입니다. 85레벨 미만 장비는 처분 후보로 봅니다.", "heroes": []}
        # Scanner exports mark otherworld gear; its rolls follow other ranges,
        # so it must not be compared against the normal growth tables.
        item["equipment_family"] = "otherworld" if source.get("otherworld") is True else "normal"
        # The scanner's speed enhancement count refines the reforge bonus.
        if type(source.get("speed_rolls")) is int:
            item["speed_rolls"] = source["speed_rolls"]
        errors, missing = _validate(item)
        if recheck and (errors or missing):
            raise ValueError(" · ".join(errors + missing))
        if hero and not recheck and (errors or missing or item["enhancement"] >= 15):
            return None
        if errors or missing:
            guidance = overall_guidance(item, [], [], {}, errors, missing)
            return {"category": "review", "action": guidance["action"], "tone": guidance["tone"],
                    "reason": " · ".join(errors + missing), "heroes": []}

        # Normal level 85 +15 gear is judged after its reforge (2026-12-08).
        if item["enhancement"] == 15 and reforge_eligible(item):
            item = estimated_reforge(item)

        equipment_set = item["set"]
        key = (equipment_set, hero)
        if key not in matching:
            scope = builds if hero is None else [build for build in builds if build["hero"] == hero]
            matching[key] = preferred_builds_for_set(scope, equipment_set)
        rows = []
        for build in matching[key]:
            profile = mainstat_fit(item, build)
            if not profile["allowed"]:
                continue
            if "_prepared_speed_reference" not in build:
                build["_prepared_speed_reference"] = statistical_speed_target(build)
            rows.append(_build_result(item, build, active, compact=True, main_profile=profile,
                                      check_upgrade_rolls=bool(hero)))
        protection = _speed_protection(item, active, source.get("speed_rolls"))
        if not hero and matching[key] and not rows and not protection["active"]:
            # Heroes use this set, but none of them accepts this main stat.
            return {"category": "dispose", "action": "처분 후보", "tone": "stop", "classification": "stop",
                    "reason": f"이 세트를 쓰는 영웅 중 {item['mainstat']} 주옵에 맞는 빌드가 없습니다.", "heroes": []}
        if hero:
            eligible = (row for row in rows if recheck or row["upgrade_judgment"]["classification"] == "recommend")
            best = max(eligible, key=guidance_rank, default=None)
            if best is None:
                if recheck:
                    return {"category": "keep", "action": "보류", "tone": "hold", "heroes": [],
                            "reason": f"{hero}의 등록된 세팅에서 이 세트와 주옵에 맞는 사용처를 찾지 못했습니다."}
                return None
            judgment = best["upgrade_judgment"]
            return {"category": "keep", "action": judgment["action"], "tone": judgment["tone"],
                    "reason": judgment["reason"], "heroes": [candidate(best)],
                    "growth_attainment": judgment.get("score"),
                    "next_stage": judgment.get("next_stage") if judgment["classification"] == "recommend" else None}

        selected_rows = [row for row in rows if row["hero"] in selected_heroes] if selected_heroes else rows
        guidance = overall_guidance(item, selected_rows, rows, protection,
                                    allow_option_mismatch_disposal=True)
        candidates = {}
        usable = (row for row in selected_rows if row["upgrade_judgment"]["classification"] in ("recommend", "conditional"))
        for row in sorted(usable, key=guidance_rank, reverse=True):
            if row["hero"] not in candidates:
                candidates[row["hero"]] = candidate(row)
                if len(candidates) == 3:
                    break
        category = {"recommend": "keep", "conditional": "conditional"}.get(guidance["classification"], "review")
        if guidance["action"] == "처분 후보":
            category = "dispose"
        elif category == "conditional" and guidance.get("completed_current", {}).get("status") == "below_reference":
            category = "below_score"
        return {"category": category, "action": guidance["action"], "tone": guidance["tone"], "reason": guidance["reason"],
                "classification": guidance["classification"], "heroes": list(candidates.values())}

    return evaluate, hero_names


def _evaluate_reforged_item(source, settings):
    original = _normalize(source)
    errors, missing = _validate(original)
    plan, scenarios = reforge_evaluation_scenarios(original)
    basis = {"mode": "reforged", "requested": True, "applied": False,
             "source_level": 85, "evaluation_level": 90, "scenario_count": len(scenarios),
             "assumptions": plan.get("assumptions", []),
             "quality_score_basis": "source_current_only", "projected_game_score": None,
             "source_game_score": original.get("gear_score"),
             "notice": "영웅별 달성도와 보관 판정은 재련 후 예상 유효 부옵으로 평가합니다. 입력한 현재 인게임 장비점수는 원본 기록으로 보존하며 재련 후 게임 점수나 판정 기준으로 사용하지 않습니다."}
    if (not errors and not missing and not scenarios and original.get("enhancement") == 15 and
            original.get("equipment_family") == "otherworld" and reforge_eligible(original)):
        # Otherworld gear is reforged too (2026-12-08), but its initial rolls
        # have no verified table to reverse-fit histories. Estimate each line's
        # enhancement count from its value, as the inventory judge does.
        projected = estimated_reforge(original)
        result = _evaluate_current_item(projected, settings)
        basis.update(applied=True, scenario_count=1, future_points_applied=True,
                     selection="부옵별 강화 횟수를 수치로 추정한 재련 후 수치",
                     reason="이계 장비는 부옵별 강화 횟수를 수치로 추정해 재련 후 90레벨 수치로 평가했습니다.")
        original.pop("_invalid_gear_score", None)
        result.update(item=original, evaluation_item=deepcopy(projected), evaluation_basis=basis,
                      enhancement_routes=[], reforge_assessment=plan,
                      reforge_projection={"applied": True, "estimated": True})
        return result
    if errors or missing or not scenarios:
        result = _evaluate_current_item(original, settings)
        reason = ("재련 후 예상 평가는 85레벨 +15 완성 장비에만 적용할 수 있습니다."
                  if original.get("enhancement") != 15 or plan.get("level") != 85 else
                  plan.get("notice") or "재련 후 예상 수치를 계산할 수 없습니다.")
        if missing:
            reason = "재련 후 예상 평가에 필요한 장비 입력을 확인해 주세요: " + ", ".join(missing)
        if errors:
            reason = "재련 후 예상 평가 전에 입력을 확인해 주세요: " + "; ".join(errors)
        basis["reason"] = reason
        result.update(valid=False, errors=list(dict.fromkeys(errors + result["errors"] + [reason])),
                      recommendations=[], matching_builds=0, matching_heroes=0,
                      evaluation_basis=basis, evaluation_item=None, decision_build=None,
                      decision="재련 예상 확인 필요", enhancement_routes=[])
        result["upgrade_guidance"] = {"classification": "review", "action": "재련 예상 확인 필요",
                                      "tone": "hold", "known": False, "score": None,
                                      "eligible": False, "reason": reason, "source_row": None, "hero": None}
        return result
    active = _settings(settings)
    all_settings = {**active, "owned_heroes": []}
    evaluated = []
    for scenario in scenarios:
        candidate = deepcopy(scenario["item"])
        # A source 85-level game score is not an observed score for this
        # projected 90-level item. Preserve it only in the original input.
        candidate["gear_score"] = None
        evaluated.append(_evaluate_current_item(candidate, all_settings))
    priorities = {"stop": 0, "review": 1, "conditional": 2, "recommend": 3}

    def conservative(row):
        judgment = row.get("upgrade_judgment", row.get("upgrade_guidance", {}))
        target = judgment.get("target_attainment")
        score = _number(target.get("score")) if isinstance(target, dict) and target.get("known") else (
            None if isinstance(target, dict) else _number(judgment.get("score")))
        return priorities.get(judgment.get("classification"), 1), score if score is not None else -1

    base_index = min(range(len(evaluated)), key=lambda i: conservative(evaluated[i]))
    grouped = {}
    for index, evaluation in enumerate(evaluated):
        for row in evaluation["recommendations"]:
            grouped.setdefault(row["source_row"], []).append((index, row))
    all_rows = []
    for variants in grouped.values():
        index, selected = min(variants, key=lambda entry: conservative(entry[1]))
        row = deepcopy(selected)
        scores = [entry[1]["upgrade_judgment"].get("score") for entry in variants]
        scores = [score for score in scores if _number(score) is not None]
        row["reforge_projection"] = {"applied": True, "scenario_index": index,
                                     "scenario_count": len(scenarios),
                                     "score_range": {"minimum": min(scores), "maximum": max(scores)} if scores else None,
                                     "evaluation_item": deepcopy(scenarios[index]["item"]),
                                     "selection": "lowest_verdict_then_attainment"}
        target_values = [entry[1]["upgrade_judgment"].get("target_attainment", {}) for entry in variants]
        target_scores = [target["score"] for target in target_values
                         if target.get("known") is True and _number(target.get("score")) is not None]
        if any(target_values):
            row["reforge_projection"]["target_attainment_range"] = (
                {"minimum": min(target_scores), "maximum": max(target_scores)}
                if len(target_scores) == len(variants) else None)
        judgment = row["upgrade_judgment"]
        judgment["future_points_applied"] = True
        if isinstance(judgment.get("target_attainment"), dict):
            judgment["target_attainment"].update(basis="reforged_projection", future_points_applied=True)
        judgment["current_assessment"].update(basis="reforged_projection", current_only=False,
                                               future_points_applied=True)
        if judgment.get("completed_current"):
            judgment["completed_current"]["future_points_applied"] = True
        judgment["reason"] = "재련 후 예상 평가: " + judgment.get("reason", "")
        row["decision_driver"] = False
        all_rows.append(row)
    owned = set(active["owned_heroes"])
    rows = [row for row in all_rows if not owned or row["hero"] in owned]
    for row in all_rows:
        row["owned"] = row["hero"] in owned
    speed_checks = [_speed_protection(scenario["item"], active) for scenario in scenarios]
    speed = min(speed_checks, key=lambda check: (bool(check.get("active")), check.get("speed") or 0))
    guidance = overall_guidance(scenarios[base_index]["item"], rows, all_rows, speed, [], [])
    chosen = guidance.pop("driver", None)
    guidance["source_row"] = chosen["source_row"] if chosen else None
    guidance["legacy_fields_are_diagnostics"] = True
    if chosen:
        chosen["decision_driver"] = True
        rows.remove(chosen)
        rows.insert(0, chosen)
        base_index = chosen["reforge_projection"]["scenario_index"]
    result = deepcopy(evaluated[base_index])
    basis.update(applied=True, reason="재련 후 예상 90레벨 수치로 평가했습니다.",
                 selection="영웅·빌드별 가능한 재련 이력 중 판정·달성도가 낮은 실제 경로",
                 future_points_applied=True)
    original.pop("_invalid_gear_score", None)
    result.update(item=original, evaluation_item=deepcopy(scenarios[base_index]["item"]),
                  evaluation_basis=basis, recommendations=rows, upgrade_guidance=guidance,
                  matching_builds=len(rows), matching_heroes=len({row["hero"] for row in rows}),
                  selected_heroes=sorted(owned), enhancement_routes=[],
                  reforge_assessment=plan,
                  reforge_projection={"applied": True, "scenarios": scenarios},
                  decision=guidance["action"])
    result["completed_score_review"] = _completed_score_review(original, True)
    result["decision_build"] = ({key: chosen[key] for key in
                                ("hero", "build_type", "source_row", "hero_score", "hero_contribution", "upgrade_judgment")}
                               if chosen else None)
    confirmed = sorted({row["hero"] for row in all_rows if row["upgrade_judgment"].get("eligible")})
    outside = sorted({hero for hero in confirmed if owned and hero not in owned})
    result["equipment_usage_scope"].update(selected_heroes=sorted(owned),
        confirmed_heroes=confirmed, other_confirmed_heroes=outside,
        has_confirmed_use=bool(confirmed),
        disposition_blocked_by_other_use=bool(outside and not any(row["upgrade_judgment"].get("eligible") for row in rows)))
    result["other_confirmed_use_heroes"] = outside
    result["warnings"].append(basis["notice"])
    return result


def _observed_recheck_roll(item, roll):
    if not isinstance(roll, dict):
        return None
    previous, gain = _number(roll.get("previous_stage")), _number(roll.get("gain"))
    stage, stat = item["enhancement"], roll.get("stat")
    if (previous is None or previous != int(previous) or stage is None or not 0 <= previous < stage < 15
            or stage != (int(previous) // 3 + 1) * 3 or gain is None or gain != int(gain) or gain <= 0):
        return None
    if item["grade"] == "영웅" and stage == 12:
        return None  # This checkpoint reveals a substat.
    value = next((sub["value"] for sub in item["substats"] if sub["stat"] == stat), None)
    return (stat, gain) if value is not None and gain < value else None


def _evaluate_current_item(item, settings=None, *, recheck_roll=None):
    """Evaluate a single confirmed item without modifying any game client state."""
    active = _settings(settings)
    item = _normalize(item)
    errors, missing = _validate(item)
    observed_roll = None if errors or missing else _observed_recheck_roll(item, recheck_roll)
    invalid_score = item.pop("_invalid_gear_score", False)
    warnings = ["장신구 주옵 적합도는 첨부 표의 부옵 우선도에서 추정합니다.",
                "수치 평가는 사용자 휴리스틱이며 공식 강화 확률·미래 상승 보장이 아닙니다."]
    if item["gear_score"] is None and not invalid_score:
        if item["enhancement"] == 15:
            warnings.append("게임 장비점수는 선택 입력입니다. 영웅별 유효 부옵 달성도와 보관 판정은 계속 계산하며 인게임 전체 품질 참고만 생략합니다.")
        else:
            warnings.append("게임 장비점수가 미확인이라 장비표 조건 점수는 미확정입니다. 참고 적합도와 옵션 평가는 계속하되 27점 분해 기준과 전설 +6/+9/+12의 50/60/70점 보조 기준은 적용하지 않습니다.")
    protections = []
    flat_present = any(s["stat"] in FLAT_STATS for s in item["substats"])
    if flat_present:
        protections.append("첨부 표에 없는 고정 부옵 포함")
        warnings.append("고정 공격력·생명력·방어력 부옵은 영웅 기본 능력치로 환산한 보조 기여로 총 기여점수에 보존합니다. 주력 추천점수·유효옵 개수·성장 달성도·일반 강화 목표에서는 제외합니다.")
    if len(item["substats"]) == 3:
        protections.append("미공개 네 번째 부옵")
        warnings.append("부옵 3개 장비는 추천을 잠정 계산합니다. 원본 표의 4개 부옵 점수 조건을 충족하지 않습니다.")
    if item["set"] in RULES["excluded_sets"]:
        protections.append("첨부 표 제외 세트")
    elif item["set"] and item["set"] not in SETS:
        protections.append("첨부 표에 없는 세트")
    if item["grade"] not in ("전설", "영웅"):
        warnings.append("등급 미확인 시 수치 비교의 초기 부옵 수는 현재 확인된 부옵 수로 가정하고, 등급별 속도 규칙은 적용하지 않습니다.")
    if missing:
        protections.append("입력 정보 부족")
    speed = _speed_protection(item, active)
    if speed["active"]:
        protections.append("속도 단독 고점 보호")
    builds = _judging_builds(active)
    all_results = [] if errors else [_build_result(item, b, active, recheck_roll=observed_roll)
                                     for b in preferred_builds_for_set(builds, item["set"])]
    selected = set(active["owned_heroes"])
    non_speed_boots = item["slot"] == "신발" and item["mainstat"] != "속도"
    def other_role(row):
        return not role_requires_speed(row["speed_role"], row["speed_weight"])
    other_candidates = [r for r in all_results if selected and r["hero"] not in selected and r["mainstat_profile"]["allowed"]]
    results = [r for r in all_results if r["mainstat_profile"]["allowed"] and (not selected or r["hero"] in selected)]
    # Preserve fit/core gates, then compare the same recommendation points used
    # by alternative decision drivers. Fixed left mains never affect this rank.
    results.sort(key=lambda r: (r["decision_eligible"],
                               not r["critical_fit"]["applied"] or r["critical_fit"]["met"],
                               not r["use_fit"]["critical_development"]["applied"] or r["use_fit"]["critical_development"]["met"],
                               -len(r["critical_fit"]["missing"]) if r["critical_fit"]["applied"] else 0,
                               non_speed_boots and other_role(r),
                               *_contribution_rank(r)[:2],
                               round(_decision_quality(r) or 0, 1),
                               (r["meta"] or {}).get("priority", 0),
                               _decision_quality(r) or 0,
                               r["compatibility_score"], _contribution_rank(r)[3], r["source_row"]), reverse=True)
    compatible = [r for r in results if r["mainstat_profile"]["allowed"]]
    qualified = [r for r in compatible if r["decision_eligible"]]
    opener_pending = [r for r in compatible if r["hero_score"]["conditional_speed_use"]]
    opener_below = [r for r in compatible if r["hero_score"]["opener_speed"]["hard_requirement"] and r["hero_score"]["opener_speed"]["target_met"] is False]
    development_blocked = [r for r in compatible if r["use_fit"]["critical_development"]["applied"] and r["use_fit"]["critical_development"]["weak_stats"]]
    other_confirmed_uses = [r for r in other_candidates if r["decision_eligible"]]
    confirmed_all_uses = [r for r in all_results if r["mainstat_profile"]["allowed"] and r["decision_eligible"]]
    boot_usage_hold = bool(non_speed_boots and not qualified and not opener_pending and not opener_below)
    if boot_usage_hold:
        protections.append("비속도 주옵 신발의 확인된 사용처 없음")
    no_selected_use = bool(selected and not results)
    if no_selected_use:
        protections.append("선택 영웅에 확인된 사용처 없음")
    projection, other_stat_candidates = _speed_projection(item, compatible, active)
    other_use_protection = bool(selected and other_confirmed_uses and not qualified)
    if other_use_protection:
        protections.append("선택 범위 밖 영웅의 사용 후보 있음")
        if projection["matched"]:
            projection["matched"] = False
            projection["matches_reason"] = "선택 영웅의 속도 비교 기준은 미달하지만 다른 영웅의 사용 후보가 있어 전체 장비 처분을 보류합니다."
    if opener_pending and not qualified:
        projection["matched"] = False
        projection["matches_reason"] = "빌드의 최소 속도 조건이 충족되지 않은 조건부 사용 후보입니다. 개별 장비의 속도 비교값으로 장비 전체 처분을 확정하지 않습니다."
    if projection["matched"] and speed["active"]:
        speed["active"] = False
        speed["overridden_by"] = "매번 +3 비교 기준"
        protections.remove("속도 단독 고점 보호")
    other_stat_best = max(other_stat_candidates, key=_contribution_rank, default=None)
    if errors or missing:
        projection["applied"] = False
        projection["blocked_by_input"] = True
    # Growth quality still controls upgrade gates. The best usable build uses
    # the same contribution ordering as the displayed recommendation list.
    value_best = max(compatible, key=lambda r: _decision_quality(r) or 0, default=None)
    quality = _decision_quality(value_best) if value_best else None
    eligible_best = qualified[0] if qualified else None
    enhance_quality = _decision_quality(eligible_best) if eligible_best else None
    trial_eligible = (len(item["substats"]) == 3 and item["grade"] == "영웅" and
                      item["enhancement"] is not None and item["enhancement"] <= 9 and
                      eligible_best is not None)
    below_cutoff = item["gear_score"] is not None and item["gear_score"] < active["salvage_score_cutoff_exclusive"]
    salvage_flag = bool(active["salvage_score_review_enabled"] and below_cutoff)
    if salvage_flag:
        warnings.append(f"게임 장비점수가 사용자 분해 검토 기준 {active['salvage_score_cutoff_exclusive']:g}점 미만입니다. 사용처와 미확인 옵션을 함께 검토합니다.")
    reasons = []
    three_hold = len(item["substats"]) != 4 and (active["conservative_policy"] or not trial_eligible)
    scope_hold = no_selected_use or boot_usage_hold or any(p in protections for p in ("첨부 표 제외 세트", "첨부 표에 없는 세트"))
    hard_hold = bool(errors or missing or three_hold or scope_hold)
    decision = "보류"
    driver = None
    speed_trial = {"active": False, "next_stage": None, "max_stage": None,
                   "notice": "속도 성장 확인을 위한 단계별 시험이며 특정 영웅의 주력 장비 추천이 아닙니다."}
    stage = item["enhancement"]
    if errors:
        reasons.extend(errors)
    elif missing:
        reasons.append("확인되지 않은 정보: " + ", ".join(missing) + ". 입력을 확인하면 다시 판별할 수 있습니다.")
    elif scope_hold:
        reasons.append(" · ".join(protections) + ": 표의 사용처를 확인할 수 없어 처분 판단을 보류합니다.")
    elif opener_pending and not qualified and not three_hold:
        driver = max(opener_pending, key=_contribution_rank)
        requirement = driver["hero_score"]["speed_requirement"]
        goal = requirement["target_speed"]
        label = f"빌드별 속도 기준 {goal:g}" if goal is not None else "빌드별 최소 속도"
        budget = driver["hero_score"]["speed_budget"]
        if budget["known"]:
            reasons.append(f"{driver['hero']} ({driver['build_type']})의 목표 {goal:g}에 필요한 부옵 평균 속도는 {budget['average_required']:g}입니다. 현재 장비의 속도 {budget['current_speed']:g}가 비교 기준에 미달해 추천을 보류합니다. 남은 강화나 다른 부위에서 속도를 보완해야 하며 평균 미달만으로 장비 처분을 확정하지 않습니다.")
            protections.append("빌드 필요 평균 속도 미달")
        else:
            reasons.append(f"{driver['hero']} ({driver['build_type']})의 {label} 충족 여부를 확인해야 합니다. 기본 속도·전용장비 추가 속도·목표 속도 정보를 확인해주세요.")
            protections.append("빌드 최소 속도 기준 미확인")
    elif opener_below and not qualified and not three_hold:
        driver = opener_below[0]
        goal = driver["hero_score"]["opener_speed"]
        reasons.append(f"{driver['hero']} ({driver['build_type']})의 현재 장비 포함 최종 속도 {goal['total_speed']:g}는 해당 빌드 속도 기준 {goal['target_speed']:g}보다 {goal['shortfall']:g} 부족해 이 세팅용으로 추천하지 않습니다. 다른 부위 조합이나 다른 영웅 사용 가능성이 있어 총속도 미달만으로 장비 처분을 확정하지 않습니다.")
        protections.append("현재 선턴 세팅 속도 미달" if goal["role_kind"] == "opener" else "현재 빌드 최소 속도 미달")
    elif projection["applicable"] and projection["matched"]:
        decision = "처분 후보"
        projection["applied"] = True
        reasons.append(projection["matches_reason"])
    elif projection["applicable"] and projection["low_projection"] and other_stat_best:
        projection["applied"] = True
        decision = "완성 장비 보관 후보" if stage == 15 else "강화 후보" if not below_cutoff else "보류"
        driver = other_stat_best
        reasons.append(projection["matches_reason"])
        reasons.append(f"{other_stat_best['hero']} ({other_stat_best['build_type']})의 주옵 포함 핵심 {other_stat_best['use_fit']['core_with_main']}개, 유효 부옵 {other_stat_best['use_fit']['useful_substats']}개와 주요 옵션 수치 비율 {_decision_quality(other_stat_best):.2f}가 사용 기준을 충족합니다.")
    elif hard_hold:
        reasons.append(" · ".join(protections) + ": 처분 판단을 보류합니다.")
    elif speed["active"]:
        if eligible_best and (stage == 15 or not below_cutoff):
            decision = "완성 장비 보관 후보" if stage == 15 else "강화 후보"
            driver = eligible_best
            reasons.append(f"{driver['hero']} ({driver['build_type']})의 권장 핵심 옵션·주옵·유효 부옵과 수치 사용 기준을 충족합니다. 속도 {speed['speed']:g}도 +{int(stage)} 보호 기준 이상입니다.")
        elif stage == 15:
            decision = "완성 장비 보관 후보"
            reasons.append(f"속도 {speed['speed']:g}가 완성 장비 보호 기준 {speed['threshold']:g} 이상이라 보관을 검토합니다. 현재 영웅별 우선 추천 조건은 충족하지 않아 특정 영웅의 주력 장비로 추천하지 않습니다.")
        else:
            decision = "속도 시험 강화 후보"
            next_stage = min(15, int(stage) // 3 * 3 + 3)
            speed_trial.update(active=True, next_stage=next_stage, max_stage=next_stage)
            reasons.append(f"속도 {speed['speed']:g}가 +{int(stage)} 시험 기준 {speed['threshold']:g} 이상이지만 영웅 맞춤 우선 강화 조건을 충족하지 못했습니다. +{next_stage}에서 속도 증가와 다른 옵션을 확인한 뒤 다시 판별하는 선택지입니다.")
    elif stage == 15:
        if eligible_best:
            decision = "완성 장비 보관 후보"
            driver = eligible_best
            if driver["hero_score"]["speed_budget"]["known"] and driver["hero_score"]["opener_speed"]["target_met"] is not True:
                reasons.append(f"{driver['hero']} ({driver['build_type']})의 부옵 성장점수 {driver['hero_score']['score']:g}점과 주옵·핵심 수치 기준을 충족합니다. 속도 평균 차이는 별도 적합도로 확인하며 최종 착용 속도를 보장하지 않습니다.")
            elif driver["hero_score"]["opener_speed"]["hard_requirement"]:
                reasons.append(f"{driver['hero']} ({driver['build_type']})의 빌드별 속도 기준 {driver['hero_score']['opener_speed']['target_speed']:g}와 주옵·유효 수치 조건을 충족합니다.")
            else:
                reasons.append(f"{driver['hero']} ({driver['build_type']})의 주옵·핵심 옵션이 맞고 부옵 성장점수 {driver['hero_score']['score']:g}점이 +15 보관 기준 {driver['hero_score']['minimum']:g}점 이상입니다.")
        elif development_blocked and not protections:
            if other_confirmed_uses:
                names = sorted({r["hero"] for r in other_confirmed_uses})
                reasons.append("선택한 영웅의 핵심 옵션 수치가 부족해 보관 추천에서 제외했습니다. 선택하지 않은 영웅의 확인된 사용처(" + ", ".join(names) + ")가 있어 전체 장비 처분은 보류합니다.")
            else:
                decision = "처분 후보"
                reasons.append("+15 완성 장비의 핵심 옵션 수치가 부족하고 현재 장비표에서 보관 기준을 충족하는 다른 사용처도 찾지 못했습니다. 다른 부위의 보충·옵션 변환을 가정하지 않고 처분 후보로 분류합니다.")
        elif active["allow_disposition_review"] and not protections:
            decision = "처분 검토"
            reasons.append("+15 완성 장비가 현재 표와 수치 기준에서 낮게 평가되었습니다. 보유 장비·표 밖 영웅 용도를 확인한 뒤 직접 결정하세요.")
        else:
            reasons.append("+15 완성 장비입니다. 추천 영웅과 기존 장비를 비교해 보관 여부를 직접 결정하세요.")
    elif eligible_best and not below_cutoff:
        decision = "강화 후보"
        driver = eligible_best
        if driver["hero_score"]["speed_budget"]["known"] and driver["hero_score"]["opener_speed"]["target_met"] is not True:
            reasons.append(f"{driver['hero']} ({driver['build_type']})의 부옵 성장점수 {driver['hero_score']['score']:g}점과 주옵·핵심 수치 기준을 충족해 다음 강화 후 다시 판별합니다. 속도 평균 차이와 남은 속도 기회 ×3은 별도 사용자 비교값입니다.")
        elif driver["hero_score"]["opener_speed"]["hard_requirement"]:
            reasons.append(f"{driver['hero']} ({driver['build_type']})의 빌드별 속도 기준 {driver['hero_score']['opener_speed']['target_speed']:g}와 주옵·유효 수치 조건을 충족해 다음 강화 후 다시 판별합니다.")
        else:
            reasons.append(f"{eligible_best['hero']} ({eligible_best['build_type']})의 부옵 성장점수 {eligible_best['hero_score']['score']:g}점이 +{int(stage)} 강화 기준 {eligible_best['hero_score']['minimum']:g}점 이상이며 주옵·핵심 옵션 조건을 충족합니다.")
    elif stage is not None and stage >= active["stop_review_from_enhancement"] and (quality is None or quality < active["stop_quality_below"] or not qualified):
        decision = "강화 중단 검토"
        reasons.append("현재 강화 단계에서 표의 유효 부옵 조합 또는 수치 기준을 충족하지 못합니다. 다음 강화에 자원을 쓰기 전에 기존 장비와 비교하세요.")
    elif salvage_flag:
        reasons.append("첨부 표의 개인 분해 검토 점수에 해당합니다. 판매·분해 방식과 보유 장비 비교가 필요하므로 보류합니다.")
    else:
        reasons.append("현재 표의 우선 강화 조합과 수치 기준을 함께 충족하는 빌드를 찾지 못했습니다.")
    if other_use_protection and not errors and not missing:
        names = sorted({r["hero"] for r in other_confirmed_uses})
        decision = "보류"
        driver = None
        projection["applied"] = False
        speed_trial.update(active=False, next_stage=None, max_stage=None)
        reasons.append("선택 영웅의 추천 조건은 충족하지 못했지만, 선택 범위 밖의 사용 후보(" + ", ".join(names) + ")를 확인했습니다. 이 영웅들의 평가를 먼저 확인하며 장비 전체 처분이나 일률적인 강화 중단으로 연결하지 않습니다.")
    critical_blocked = [r for r in compatible if r["critical_fit"]["applied"] and not r["critical_fit"]["met"]]
    if critical_blocked and not qualified and not errors and not missing:
        reasons.append("비교한 빌드의 권장 핵심 옵션 누락을 먼저 반영했습니다. 유효 부옵 개수·높은 다른 옵션·픽밴 순위만으로 누락을 보완하거나 다른 부위의 보충·옵션 변환을 가정하지 않습니다.")
    if development_blocked and not qualified and not errors and not missing:
        examples = []
        for row in development_blocked:
            if any(e.startswith(row["hero"] + ":") for e in examples):
                continue
            examples.append(row["hero"] + ": " + ", ".join(f"{s['stat']} {s['value']:g}" for s in row["use_fit"]["critical_development"]["weak_stats"]))
            if len(examples) == 3:
                break
        reasons.append("핵심 옵션이 존재해도 강화 단계별 수치 비교 기준을 충족하지 못해 주력 보관·강화 추천에서 제외했습니다. " + " · ".join(examples) + ". 보조 옵션의 높은 수치로 이 부족을 상쇄하지 않습니다.")
    if not results and not errors and not selected:
        if not all_results:
            reasons.append("이 세트의 사용처가 첨부 빌드표에 없습니다. 표 밖 사용처는 판별하지 못합니다.")
        else:
            reasons.append("세트는 일치하지만 현재 주옵션이 맞는 빌드를 첨부 표에서 찾지 못했습니다. 표 밖 사용처는 별도로 확인하세요.")
    if no_selected_use and not errors:
        reasons.append("선택한 영웅에서 이 세트·주옵 조합 사용처를 찾지 못했습니다. 선택하지 않은 영웅과 표 밖 사용처가 있어 처분을 확정할 수 없습니다.")
    if flat_present or len(item["substats"]) == 3:
        reasons.append("추천 영웅은 참고할 수 있지만 미포함·미공개 옵션 때문에 최종 결정은 확인이 필요합니다.")
    if flat_present:
        reasons.append("깡 부옵은 실제 능력치에 대한 보조 기여로 별도 표시합니다. 주력 유효옵 개수·성장 달성도·일반 강화 목표는 주력 옵션으로 평가합니다.")
    if non_speed_boots:
        reasons.append("비속도 주옵 신발은 주옵·다른 유효 부옵의 종류와 수치로 평가합니다. 속도 최우선 빌드에는 부옵 속도 수치를 사용 근거로 더하지 않습니다.")
        if boot_usage_hold:
            reasons.append("현재 평가 범위에서 이 주옵·다른 부옵 조합이 수치 사용 기준을 충족하는 빌드를 찾지 못해 보류합니다.")
    reasons.extend(projection["reasons"])
    next_step = None
    if speed_trial["active"]:
        next_step = f"속도 시험을 선택한다면 +{speed_trial['next_stage']}까지만 강화한 뒤 다시 판별하세요. 특정 영웅용으로 +15까지 강화하라는 추천이 아닙니다."
    if trial_eligible and not errors and not missing and decision != "처분 후보":
        next_step = f"+{min(15, int(stage) // 3 * 3 + 3)}까지 시험 강화 후 수치와 네 번째 부옵 공개 여부를 확인하고 다시 판별 검토"
        reasons.append("현재 공개된 옵션이 이 부위의 유효 조합·수치 기준을 충족합니다. " + next_step + ".")
    if stage == 15:
        reasons.append("최대 강화 +15 장비에는 추가 강화를 추천하지 않습니다.")
    growth = growth_model(item)
    mana = mana_control(item, qualified if not errors and not missing and not scope_hold else [])
    if mana["candidate"]:
        next_step = "일반 강화를 시작하기 전에 마력 제어의 제외 부옵·촉매제 비용과 보유 장비를 비교하세요."
    if driver:
        driver["decision_driver"] = True
        results.remove(driver)
        results.insert(0, driver)
        if driver["use_fit"]["concentration"]:
            reasons.append("유효 부옵 종류 수가 적어도 충분한 수치가 집중된 장비라 집중 수치 기준을 적용했습니다.")
    # The old 6.5 * .55 diagnostics stay readable for saved result compatibility,
    # but never become the new score or a silently rescaled 100-point boundary.
    legacy_decision, legacy_reasons = decision, list(reasons)
    # Legacy projection may suppress its diagnostic speed flag using retired
    # stage-quality cutoffs. Current guidance uses the explicit speed settings
    # independently, while the historical API fields retain their old values.
    guidance = overall_guidance(item, results, all_results, _speed_protection(item, active), errors, missing)
    chosen = guidance.pop("driver", None)
    guidance["source_row"] = chosen["source_row"] if chosen else None
    # Keep the historical API fields stable for saved results and integrations.
    # New clients use upgrade_guidance as the authoritative action/score pair.
    guidance["legacy_fields_are_diagnostics"] = True
    enhancement_routes = collect_enhancement_routes(item, results, builds, errors, missing)
    # Reforge eligibility and legal raw-stat increases belong to the item even
    # when no hero/build drives the current verdict. Do not choose a substitute
    # hero or change the action/attainment to make that preview available.
    reforge = chosen.get("reforge_assessment") if chosen else assess_equipment_reforge(item)
    if reforge is not None:
        guidance["reforge_assessment"] = reforge
    confidence = {"level": "낮음" if hard_hold or flat_present else "보통", "missing_fields": missing,
                  "notice": "판정 신뢰도는 입력 완전성과 표 적용 가능성을 뜻합니다. 확률이 아닙니다."}
    disposition = {
        "automatic_action": False,
        "protected": bool(protections) and decision != "처분 후보",
        "overridden_protections": protections if decision == "처분 후보" else [],
        "salvage_source_rule_matches": salvage_flag,
        "preference": active["disposition_preference"],
        "method": active["disposition_preference"] if active["disposition_preference"] in ("판매", "분해") else "미정",
        "review_only": True,
        "scope": "equipment",
        "has_confirmed_use": bool(confirmed_all_uses),
        "blocked_by_other_use": other_use_protection,
        "notice": "판매/분해의 경제성과 보유 장비는 자동 비교하지 않습니다. 최종 행동은 게임에서 직접 선택하세요.",
    }
    return {
        "score_schema_version": 2, "decision_scope": "equipment",
        "rta_target_grade": active["rta_target_grade"],
        "rta_target_grade_label": RTA_GRADE_LABELS[active["rta_target_grade"]],
        "judge_hero_scope": judge_hero_scope() if active["_sample_first"] else None,
        "flat_substat_policy": FLAT_SUBSTAT_POLICY,
        "enhancement_routes": enhancement_routes,
        "recheck_roll": ({"previous_stage": _number(recheck_roll["previous_stage"]),
                          "stat": observed_roll[0], "gain": observed_roll[1]} if observed_roll else None),
        "reforge_assessment": reforge,
        "valid": not errors, "errors": errors, "item": item,
        "growth": growth, "mana_control": mana,
        "community_score": _community_score(item),
        "completed_score_review": _completed_score_review(item, not errors and not missing),
        "recommendation_basis": "opener_speed_pending" if driver and driver["hero_score"]["conditional_speed_use"] else "opener_speed_below" if driver and driver["hero_score"]["opener_speed"]["hard_requirement"] and driver["hero_score"]["opener_speed"]["target_met"] is False else "hero_fit" if driver else "speed_trial" if speed_trial["active"] else "speed_value" if speed["active"] and stage == 15 and decision == "완성 장비 보관 후보" else "review",
        "speed_trial": speed_trial,
        "critical_option_summary": {"applied": active["critical_options_required_enabled"],
                                    "blocked_builds": len(critical_blocked),
                                    "blocked_heroes": sorted({r["hero"] for r in critical_blocked}),
                                    "growth_blocked_builds": len(development_blocked),
                                    "qualified_builds": len(qualified)},
        "decision_build": {"hero": driver["hero"], "build_type": driver["build_type"], "source_row": driver["source_row"],
                           "hero_score": driver["hero_score"], "hero_contribution": driver["hero_contribution"],
                           "upgrade_judgment": driver["upgrade_judgment"]} if driver else None,
        "projection": projection, "user_speed_rule": projection,
        "boot_policy": {
            "applicable": item["slot"] == "신발", "mainstat": item["mainstat"],
            "speed_mainstat": item["mainstat"] == "속도", "focus": "주옵 적합도와 유효 부옵의 종류·수치",
            "decision_scope_filtered": non_speed_boots,
            "decision_candidates": len(qualified) if item["slot"] == "신발" else None,
            "decision_heroes": sorted({r["hero"] for r in qualified}) if item["slot"] == "신발" else [],
            "notice": "신발은 주옵과 다른 유효 부옵의 적합도로 평가합니다. 비속도 주옵은 속도가 핵심이 아닌 영웅의 사용처를 우선합니다.",
        },
        "decision": decision, "reasons": reasons, "warnings": warnings, "next_step": next_step,
        "upgrade_guidance": guidance,
        "legacy_assessment": {"decision": legacy_decision, "reasons": legacy_reasons,
                              "notice": "이전 임시 단계 기준의 진단 기록입니다. 현재 대표 강화 판단점수로 사용하지 않습니다."},
        "require_review": hard_hold or bool(protections) or decision != "강화 후보",
        "protections": protections, "confidence": confidence,
        "recommendations": results, "matching_builds": len(results),
        "matching_heroes": len({r["hero"] for r in results}),
        "all_matching_builds": len(all_results), "other_candidates_count": len(other_candidates),
        "other_candidate_heroes_count": len({r["hero"] for r in other_candidates}),
        "other_confirmed_use_heroes": sorted({r["hero"] for r in other_confirmed_uses}),
        "equipment_usage_scope": {
            "selected_heroes": sorted(selected),
            "confirmed_heroes": sorted({r["hero"] for r in confirmed_all_uses}),
            "other_confirmed_heroes": sorted({r["hero"] for r in other_confirmed_uses}),
            "has_confirmed_use": bool(confirmed_all_uses),
            "disposition_blocked_by_other_use": other_use_protection,
            "notice": "한 영웅·빌드의 추천 탈락과 장비 전체 처분은 별도 판단입니다. 현재 등록된 다른 영웅의 사용 후보도 확인하며 최종 착용 능력치나 표 밖 사용처를 확정하지 않습니다.",
        },
        "selected_heroes": sorted(selected),
        "heuristic": {
            "is_official": False, "best_quality": _decision_quality(driver) if driver else quality,
            "best_hero": driver["hero"] if driver else value_best["hero"] if value_best else None,
            "speed_protection": speed, "active_settings": active,
            "formula": "Σ(우선도 2·3 부옵 수치 × 공통 환산율 × 판별 가중치 / 3) / (6.5 × (min(초기 부옵 수, 해당 부위의 유효 부옵 종류 수) + 강화단계//3))",
            "notice": "주옵·부위 제한을 반영한 사용자 수치 평가입니다. 주옵 수치를 부옵 점수에 합산하지 않고 실제 강화 횟수나 최종 영웅 능력치를 확정하지 않습니다.",
        },
        "source": _source(), "disposition": disposition,
    }
