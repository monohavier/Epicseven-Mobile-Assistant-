"""Evidence-backed growth data and dated RTA context, separate from workbook scores."""
from pathlib import Path
import json
import math

from app.hero_targets import statistical_speed_target
from app.contribution import critical_chance_context
from app.spec_builds import spec_weights, is_core_priority, raw_priority
from app.meta_targets import official_snapshot


DATA = Path(__file__).parent / "data"
SNAPSHOT = json.loads((DATA / "rta_snapshot.json").read_text(encoding="utf-8"))
PROFILE_DATA = json.loads((DATA / "build_profiles.json").read_text(encoding="utf-8"))
PROFILES = {row["source_row"]: row for row in PROFILE_DATA["profiles"]}
ALLOWED_MAINSTATS = json.loads((DATA / "rules.json").read_text(encoding="utf-8"))["allowed_mainstats"]
PROBABILITY_SOURCE = "https://page.onstove.com/epicseven/kr/view/10067869"
MANA_SOURCE = "https://page.onstove.com/epicseven/kr/view/13101895"
PERCENT_STATS = ("공격력%", "생명력%", "방어력%", "속도", "치명확률%", "치명피해%", "효과적중%", "효과저항%")
CRITICAL_STATS = ("공격력%", "생명력%", "방어력%", "효과적중%", "효과저항%")


def assessment_weights(build):
    """Keep user/build priority corrections separate from workbook scores."""
    sample = build.get("_sample_reference")
    if isinstance(sample, dict) and sample.get("priority_source") == "official_rta_distribution":
        # The inferred 0..3 levels are already calibrated. In particular an
        # all-effective profile must not become all-core via relative scaling.
        aliases = {"공격력": "공격력%", "생명력": "생명력%", "방어력": "방어력%"}
        return {aliases.get(stat, stat): value for stat, value in sample.get("assessment_weights", {}).items()
                if (aliases.get(stat, stat) in PERCENT_STATS and isinstance(value, (int, float)) and
                    not isinstance(value, bool) and math.isfinite(value) and value in (0, 1, 2, 3))}
    if isinstance(build.get("_user_spec"), dict):
        return spec_weights(build["_user_spec"])
    weights = dict(build["substat_weights"])
    priority = PROFILES.get(build["source_row"], {}).get("assessment_priority", {})
    overrides = priority.get("weights", {}) if isinstance(priority, dict) else {}
    if isinstance(overrides, dict):
        for stat, weight in overrides.items():
            if (stat in PERCENT_STATS and isinstance(weight, (int, float)) and
                    not isinstance(weight, bool) and math.isfinite(weight) and 0 <= weight <= 3):
                weights[stat] = weight
    return weights


def priority_source(build):
    sample = build.get("_sample_reference")
    if isinstance(sample, dict) and sample.get("priority_source") == "official_rta_distribution":
        grade = {"warlord": "워로드", "emperor": "엠페러", "legend": "레전드"}.get(sample.get("official_grade"), "등급별")
        if (sample.get("priority_basis") or {}).get("role"):
            if sample['priority_basis']['role'].get('source') == 'registered_hero_role':
                return f"공식 실레나 {grade} 분포 기준 목표 · 등록 영웅 핵심·유효 역할 기준"
            return f"공식 실레나 {grade} 분포에서 추정한 가중치 · 사용자 영웅 역할 보정 포함"
        return f"공식 실레나 {grade} 영웅 전체 능력치 분포에서 추정한 가중치 · 부족한 능력치는 Fribbels 보완"
    if sample:
        return "Fribbels 동일 영웅·세트 표본에서 산출한 추정 가중치"
    if build.get("_user_spec"):
        return "영웅·세트별 기본 스펙 우선순위"
    priority = PROFILES.get(build["source_row"], {}).get("assessment_priority", {})
    if isinstance(priority, dict) and priority.get("weights"):
        return priority.get("source") or "빌드별 판별 우선도"
    return "첨부 영웅 빌드표"


def critical_requirements(item, build):
    """Conservative per-piece priorities, not verified final hero stat targets.

    Speed retains its own trial policy. Critical chance/damage depend on the
    entire loadout, so their sheet weights alone do not make them compulsory
    on every piece. A future sourced build profile can override these defaults.
    """
    profile = PROFILES.get(build["source_row"], {})
    override = profile.get("critical_options")
    if build.get("_user_spec"):
        weights = assessment_weights(build)
        wanted = [s for s in CRITICAL_STATS if is_core_priority(build, s, weights.get(s, 0))]
        verified, source = False, priority_source(build)
    elif isinstance(override, dict) and isinstance(override.get("stats"), list):
        wanted = [s for s in override["stats"] if s in PERCENT_STATS]
        verified = override.get("verified") is True
        source = override.get("source") or "빌드별 핵심 옵션 설정"
    else:
        weights = assessment_weights(build)
        wanted = [s for s in CRITICAL_STATS if is_core_priority(build, s, weights.get(s, 0))]
        verified, source = False, priority_source(build)
    wanted = list(dict.fromkeys(wanted))
    impossible = {"무기": {"방어력%"}, "갑옷": {"공격력%"}}.get(item["slot"], set())
    required = [s for s in wanted if s not in impossible]
    present_stats = {s["stat"] for s in item["substats"]
                     if isinstance(s.get("value"), (int, float)) and s["value"] > 0}
    # Only selectable mains supply a percentage requirement. Every helmet has
    # a fixed HP main; neither that nor flat HP substats substitutes for HP%.
    if item["slot"] in ("목걸이", "반지", "신발") and (item.get("mainstat_value") or 0) > 0:
        present_stats.add(item["mainstat"])
    missing = [s for s in required if s not in present_stats]
    return {"required": required, "present": [s for s in required if s in present_stats],
            "missing": missing, "unavailable": [s for s in wanted if s in impossible],
            "met": not missing, "inferred": not verified, "verified": verified,
            "source": source,
            "notice": "빌드별 최우선 옵션을 바탕으로 한 보수적인 우선 추천 기준입니다. 핵심 옵션 누락은 착용 불가를 뜻하지 않으며 다른 부위의 보충·옵션 변환·최종 능력치 충족은 가정하지 않습니다."}


def meta_for(hero, *, sample_first=False, grade=None):
    snapshot = (official_snapshot() if sample_first else None) or SNAPSHOT
    cohorts = {}
    priorities = []
    for name, rows in snapshot["cohorts"].items():
        if grade is not None and name != grade:
            continue
        row = next((r for r in rows if r["name"] == hero), None)
        if row is None:
            continue
        cohorts[name] = row
        # Pick and ban are separate within-cohort percentiles. Never combine
        # ranks into a synthetic aggregate rate without underlying game counts.
        ranks = [sum(r["rates"][i] <= row["rates"][i] for r in rows) / len(rows) for i in (0, 2)]
        priorities.append(max(ranks))
    if not cohorts:
        return None
    return {"priority": round(max(priorities), 3), "cohorts": cohorts,
            "target_grade": grade,
            "season": snapshot["season"], "observed_at": next(iter(cohorts.values())).get("observed_at") or snapshot["observed_at"],
            "source": snapshot["source"], "scope": snapshot["scope"],
            "top_per_grade": snapshot.get("top_per_grade"),
            **({"coverage_hero_count": snapshot["coverage_hero_count"]} if "coverage_hero_count" in snapshot else {}),
            "notice": "수집한 각 등급의 픽률 상위 영웅 안에서 계산한 상대 우선도입니다. 수집 시점의 시즌 누적 자료이며 등급별로 비교합니다. 장비 적합 조건을 별도로 확인합니다."}


def speed_role(build):
    profile = PROFILES.get(build["source_row"], {})
    spec = build.get("_user_spec")
    if build.get("_sample_reference") and spec:
        priority = spec["stats"]["속도"]["priority"]
        return {"mode": "tuned" if priority >= 2 else "low" if priority else "unneeded",
                "label": "공식 분포 우선 속도 추정 우선도" if build["_sample_reference"].get("priority_source") == "official_rta_distribution" else "표본에서 추정한 속도 우선도", "verified": False, "inferred": True,
                "source": priority_source(build), "target": None}
    if spec:
        priority = spec["stats"]["속도"]["priority"]
        original_role = profile.get("speed_role") or {}
        mode = ("opener" if priority >= 4 and original_role.get("mode") == "opener" else
                "race" if priority == 5 else "tuned" if priority >= 2 else
                "low" if priority == 1 else "unneeded")
        return {"mode": mode, "label": "기본 스펙의 속도 우선순위", "verified": True,
                "source": priority_source(build), "target": None}
    if profile.get("speed_role"):
        return profile["speed_role"]
    weight = assessment_weights(build).get("속도", 0)
    # The sheet provides priorities, not final speed targets or turn-order ranges.
    mode, label = {3: ("race", "속도 최우선 · 첨부표 추정"),
                   2: ("tuned", "속도 유효 · 목표 수치 미확인"),
                   1: ("low", "속도 선택 · 첨부표 추정"),
                   0: ("unneeded", "속도 비주류 · 첨부표 추정")}.get(weight, ("unverified", "속도 요구 미확인"))
    return {"mode": mode, "label": label, "verified": False, "source": "첨부 영웅 빌드표", "target": None}


def mainstat_fit(item, build):
    if item["slot"] in ("무기", "투구", "갑옷"):
        return {"allowed": True, "verified": True, "inferred": False, "basis": "부위 고정 주옵"}
    if build.get("_user_spec"):
        weights = assessment_weights(build)
        all_stats = {**weights, **{s.removesuffix("%"): w for s, w in weights.items()
                                  if s in ("공격력%", "생명력%", "방어력%")}}
        accepted = [s for s, w in all_stats.items() if w > 0]
        requirement = right_mainstat_requirement(item, build)
        if requirement.get("exception") == "core_main_unavailable":
            accepted = requirement["allowed_stats"]
        return {"allowed": item["mainstat"] in accepted, "allowed_stats": accepted,
                "preferred": [s for s, w in all_stats.items() if w >= 2 and is_core_priority(build, s, w)],
                "verified": False, "inferred": True, "source": priority_source(build),
                "target_stats": build["_user_spec"]["stats"], "priority_requirement": requirement}
    profile = PROFILES.get(build["source_row"], {})
    main = profile.get("mainstats", {}).get(item["slot"], {})
    accepted = sum((main.get(key, []) for key in ("preferred", "allowed", "optional", "conditional_flat")), [])
    return {**main, "allowed": item["mainstat"] in accepted,
            "allowed_stats": accepted, "inferred": not main.get("verified", False),
            "target_stats": profile.get("target_stats"),
            "source": profile.get("source"), "source_period_end": profile.get("source_period_end")}


def right_mainstat_requirement(item, build):
    """Check a selectable main before using substats to recommend its build.

    Keep the saved 0..5 choices rather than relative scoring weights. Require
    core mains when this slot can supply one; otherwise use the highest saved
    priority among its legal mains. Only a slot with no positively prioritized
    main retains the unrestricted exception for core stats available elsewhere.
    This gate leaves the coarse compatibility list and numeric scores intact.
    """
    slot = item.get("slot")
    applied = slot in ("목걸이", "반지", "신발") and isinstance(build.get("_user_spec"), dict)
    result = {"applied": applied, "required": applied, "met": None, "minimum_priority": None,
              "maximum_available_priority": None, "current_priority": None,
              "allowed_stats": [], "fallback": False, "exception": None,
              "source": "등록한 가중치의 부위별 주옵 우선순위", "reason": None}
    if not applied:
        return result
    priorities = {stat: raw_priority(build, stat) or 0 for stat in ALLOWED_MAINSTATS[slot]}
    maximum = max(priorities.values(), default=0)
    global_maximum = max((entry.get("priority", 0) for entry in build["_user_spec"].get("stats", {}).values()), default=0)
    threshold = min(4, global_maximum) if global_maximum > 0 else None
    if maximum > 0:
        threshold = min(4, maximum)
    current = raw_priority(build, item.get("mainstat")) or 0
    accepted = [stat for stat, priority in priorities.items() if threshold is not None and priority >= threshold]
    result.update(minimum_priority=threshold, maximum_available_priority=maximum,
                  current_priority=current, allowed_stats=accepted, fallback=0 < maximum < 4,
                  met=item.get("mainstat") in accepted if threshold is not None else None)
    if threshold is not None and maximum == 0:
        result.update(required=False, met=True, exception="core_main_unavailable",
                      allowed_stats=list(ALLOWED_MAINSTATS[slot]),
                      reason=f"이 빌드에는 {slot}에서 사용할 주옵 우선순위가 등록되어 있지 않아 주옵 종류로 제한하지 않습니다. 등록한 우선순위로 부옵을 평가합니다.")
    elif threshold is None:
        result["reason"] = f"등록한 가중치에 {slot}에서 사용할 주옵이 없습니다. 해당 빌드의 주옵 기준을 확인하세요."
    elif result["met"] is False:
        criterion = "핵심(4) 이상" if threshold == 4 else f"부위 내 최고 우선순위({threshold})"
        result["reason"] = (f"{slot} 주옵은 {criterion}을 먼저 충족해야 합니다. "
                            f"현재 {item.get('mainstat')}의 우선순위는 {current}로 주옵 조건에 미달합니다. "
                            f"허용 주옵: {', '.join(accepted)}. 부옵 수치로 주옵 조건을 상쇄하지 않습니다.")
    return result


def role_requires_speed(role, weight):
    return role.get("mode") in ("race", "opener") if role.get("verified") else weight == 3


def is_speed_priority(build):
    if build.get("_sample_reference"):
        # Final-stat distributions do not identify opener roles or boot mains.
        # Kept off on 2026-12-08 after measuring the alternative: treating the
        # 209 speed-core sample builds as speed-first removed speed from the
        # useful pool of non-speed boots, which lowered their reference and
        # kept 14 more boots instead of disposing of any. Speed is handled by
        # the common speed protection (app/baseline_filter.py) instead.
        return False
    return role_requires_speed(speed_role(build), assessment_weights(build).get("속도", 0))


def speed_requirement(item, build, settings=None):
    """A build's speed floor is independent of its other useful-stat points.

    Numeric priorities alone never imply a final speed minimum. A profile or
    explicit user setting supplies the requirement, including ordinary builds.
    """
    role = speed_role(build)
    profile = PROFILES.get(build["source_row"], {})
    configured = profile.get("speed_requirement", {})
    configured = configured if isinstance(configured, dict) else {}
    opener = role.get("verified") is True and role.get("mode") == "opener"
    explicit_role = role.get("verified") is True and role.get("mode") in ("opener", "minimum", "tuned", "race")
    target = configured.get("minimum") if configured.get("required") is True else role.get("target") if explicit_role else None
    if isinstance(target, bool) or not isinstance(target, (int, float)) or not math.isfinite(target) or target <= 0:
        target = None
    applicable = opener or configured.get("required") is True or target is not None
    source = configured.get("source") if configured.get("required") is True else role.get("source")
    kind = configured.get("target_kind", "profile_minimum") if configured.get("required") is True else role.get("target_kind")
    enforcement = "explicit_minimum" if applicable else "none"
    source_url = None
    overrides = settings.get("build_speed_minimums", {}) if isinstance(settings, dict) else {}
    key = str(build["source_row"])
    override = overrides.get(key) if isinstance(overrides, dict) else None
    override_valid = (isinstance(override, (int, float)) and not isinstance(override, bool) and
                      math.isfinite(override) and 0 <= override <= 600 and override == int(override))
    spec = build.get("_user_spec")
    if spec:
        goal = spec["stats"]["속도"]
        target = goal["value"] if goal["priority"] > 0 and goal["mode"] not in ("unused", "optional") else None
        applicable = target is not None and target > 0
        source, source_url = "영웅·세트별 기본 스펙 속도 목표", None
        kind = "user_spec_minimum" if goal["mode"] == "minimum" else "user_spec_target"
        enforcement = "explicit_minimum" if applicable and goal["mode"] == "minimum" else "target_reference" if applicable else "none"
        if build.get("_sample_reference"):
            source = "Fribbels 동일 영웅·세트 표본의 P75 속도 목표"
            from app.meta_targets import CATALOG
            source_url = CATALOG.get("sources", {}).get("fribbels", {}).get("url")
            kind = "sample_distribution"
            reference = statistical_speed_target(build)
            if reference is not None and reference.get("target_source") == "official_display":
                source, source_url = reference["source"], reference["source_url"]
                kind = "official_display"
        # A saved unset/unused speed goal also supersedes workbook/library guesses.
    elif override_valid:
        applicable, target = override > 0, override if override > 0 else None
        source, kind = "사용자 지정 · 해당 영웅의 빌드별 최소 속도", "user_minimum"
        enforcement = "explicit_minimum" if applicable else "none"
    elif target is None and assessment_weights(build).get("속도", 0) >= 2:
        reference = statistical_speed_target(build)
        if reference is not None:
            applicable, target = True, reference.get("comparison_target", reference["minimum"])
            source, source_url = reference["source"], reference["source_url"]
            kind = enforcement = "statistical_reference"
            if reference.get("target_source") == "official_display":
                kind, enforcement = "official_display", "target_reference"
    speed = (item.get("mainstat_value") if item.get("slot") == "신발" and item.get("mainstat") == "속도"
             else next((s.get("value") for s in item.get("substats", []) if s.get("stat") == "속도"), 0))
    context = item.get("speed_context")
    context_matches = (isinstance(context, dict) and context.get("hero") == build["hero"] and
                       ("source_row" not in context or context.get("source_row") == build["source_row"]))
    total = context.get("total_speed") if applicable and context_matches else None
    if (isinstance(total, bool) or not isinstance(total, (int, float)) or not math.isfinite(total) or
            not 0 < total <= 600 or total != int(total) or speed is not None and total < speed):
        total = None
    met = total >= target if total is not None and target is not None else None
    status = "not_applicable" if not applicable else "loadout_unknown" if total is None else "target_unknown" if target is None else "target_met" if met else "target_below"
    if enforcement in ("statistical_reference", "target_reference"):
        status = "reference_unknown" if total is None else "reference_met" if met else "reference_below"
    notice = ("Hero Library의 같은 역할·세트 표본 P25를 속도 평균 계산의 참고 목표로 사용합니다. "
              "워로드 최소 속도나 확정 하한이 아니며 사용자 최종 속도가 참고값보다 낮아도 사용 불가·처분 조건으로 삼지 않습니다. "
              "속도 평균 차이는 독립적인 적합 참고값이며 추천·부옵 성장점수에 합산하지 않습니다. 다른 다섯 부위의 실제 세팅 달성을 확정하지 않습니다."
              if enforcement == "statistical_reference" else
              "속도 하한이 있는 빌드는 다른 옵션 점수로 속도 부족을 보상하지 않습니다. 사용자 기준과 출처가 확인된 빌드 기준을 구분하며, 우선도·통계 그래프만으로 최소 속도를 정하지 않습니다. 최종 속도는 현재 장비를 포함한 사용자 입력만 비교하며, 미입력 시 다른 다섯 부위·기초 속도·실제 세트 효과를 가정하지 않습니다. 한 부위의 평균 속도를 강제 하한으로 쓰지 않습니다.")
    if enforcement == "target_reference":
        notice = "저장한 목표값·전후값을 평균 속도 계산의 참고로 사용합니다. 추천·부옵 성장점수에는 합산하지 않으며 최소 속도 하한이 아니므로 이 수치 미달만으로 착용 불가를 판정하지 않습니다."
        if build.get("_sample_reference"):
            notice = "동일 영웅·세트 Fribbels 표본의 P75를 속도 참고 목표로 우선합니다. 표본의 RTA 등급이나 선턴 역할을 확인한 값이 아니며, 한 부위의 속도 부족만으로 착용 불가·처분을 판정하지 않습니다."
            if kind == "official_display":
                notice = "공식 표시 구간의 기준값을 속도 참고 목표로 사용합니다. 해당 영웅·등급 전체의 표시 기준이며 특정 세트의 실측 P75나 확정 최소 속도가 아닙니다. 한 부위의 속도 부족만으로 착용 불가·처분을 판정하지 않습니다."
    return {"applicable": applicable, "role_kind": "opener" if opener else "reference" if enforcement in ("statistical_reference", "target_reference") else "minimum",
            "source_row": build["source_row"], "target_speed": target if applicable else None,
            "target_kind": kind if applicable else None,
            "enforcement": enforcement, "hard_requirement": applicable and enforcement == "explicit_minimum",
            "source": source if applicable else None,
            "source_url": source_url if applicable else None,
            "current_item_speed": speed, "total_speed": total, "target_met": met,
            "shortfall": max(0, target - total) if target is not None and total is not None else None,
            "input_source": "사용자 입력 · 현재 장비 포함 최종속도" if total is not None else None,
            "status": status,
            "notice": notice}


def speed_boots_requirement(item, build, settings=None):
    """Use speed-main boots for saved speed-first minimum builds.

    This is a recommendation policy for the declared build, not a proof that
    every possible non-speed-boots loadout is mathematically impossible.
    """
    requirement = speed_requirement(item, build, settings)
    applied = (item.get("slot") == "신발" and isinstance(build.get("_user_spec"), dict)
               and raw_priority(build, "속도") == 5 and requirement["hard_requirement"])
    result = {"applied": applied, "required": applied, "met": None,
              "required_mainstat": "속도", "reference_main_speed": 45,
              "target_speed": requirement.get("target_speed"),
              "source": "등록된 속도 최우선·명시적 최소 속도의 신발 사용 기준",
              "exception": None, "reason": None}
    if not applied:
        return result
    config = (settings or {}).get("build_speed_budgets", {}).get(str(build["source_row"]), {})
    configured_boots = config.get("boots_speed")
    if isinstance(configured_boots, (int, float)) and not isinstance(configured_boots, bool) and configured_boots == 0:
        result.update(required=False, met=True, exception="explicit_non_speed_boots")
        return result
    if requirement.get("target_met") is True:
        result.update(required=False, met=True, exception="confirmed_total_speed")
        return result
    met = item.get("mainstat") == "속도"
    result["met"] = met
    if not met:
        result["reason"] = (f"속도 최우선·최소 {requirement['target_speed']:g} 빌드는 속도 주옵 신발을 기준으로 평가합니다. "
                            "현재 신발은 주옵 조건에 맞지 않아 이 빌드용 보관 비추천입니다.")
    return result


def opener_speed_review(item, build, settings=None):
    """Compatibility name for the former opener-only requirement response."""
    return speed_requirement(item, build, settings)


def legal_useful_pool(item, build):
    pool = {s for s in PERCENT_STATS if assessment_weights(build).get(s, 0) >= 2}
    pool.discard(item["mainstat"])
    crit = critical_chance_context(item, build)
    if crit["known"] and crit["remaining"] == 0:
        pool.discard("치명확률%")
    if item["slot"] == "무기":
        pool.discard("방어력%")
    if item["slot"] == "갑옷":
        pool.discard("공격력%")
    if item["slot"] == "신발" and item["mainstat"] != "속도" and is_speed_priority(build):
        # Unknown fast builds need evidence from other stats to use non-speed
        # boots. A large speed substat alone is not such evidence.
        pool.discard("속도")
    return pool


def growth_model(item):
    family, level, grade = item.get("equipment_family"), item.get("growth_level"), item.get("grade")
    result = {"model": "unknown", "label": "성장 규칙 미확인", "known": False,
              "speed_rolls": None, "reference_values": {}, "source": PROBABILITY_SOURCE,
              "reference_date": "2025-09-18",
              "notice": "장비 종류·아이콘 레벨을 확실히 읽지 못해 사용자 비교 단위를 사용합니다. 매번 +3 비교값은 실제 평균이나 최대치가 아닙니다."}
    if family == "otherworld" and level == 85 and grade == "전설":
        result.update(model="otherworld_85", label="이계 85 전설 · 공식 상승 규칙", known=True,
                      speed_rolls=[{"gain": 3, "pct": 49.25}, {"gain": 4, "pct": 50.25}, {"gain": 5, "pct": .5}],
                      reference_values={**{s: 7.5 for s in ("공격력%", "생명력%", "방어력%", "효과적중%", "효과저항%")},
                                        "속도": 3.5125, "치명확률%": 4.5, "치명피해%": 6.5},
                      notice="속도 부옵이 선택됐을 때 +3 49.25% / +4 50.25% / +5 0.50%입니다. 각 공개 부옵이 선택될 확률은 1/부옵 수입니다. 초기 옵션 생성 확률과 구분합니다.")
    elif family == "normal" and level is not None and 72 <= level <= 85 and grade in ("전설", "영웅"):
        rolls = ([{"gain": 2, "pct": 33.223}, {"gain": 3, "pct": 33.223}, {"gain": 4, "pct": 33.223}, {"gain": 5, "pct": .332}]
                 if grade == "전설" else [{"gain": 1, "pct": 3.833}, {"gain": 2, "pct": 34.843}, {"gain": 3, "pct": 34.843}, {"gain": 4, "pct": 26.481}])
        result.update(model="normal_72_85", label=f"일반 72~85 {grade} · 공식 속도 상승 규칙", known=True,
                      speed_rolls=rolls,
                      notice="공식 수치는 속도 부옵이 선택됐을 때의 상승 분포입니다. 영웅 +9→+12는 네 번째 부옵 공개로 기존 속도 상승 기회에서 제외합니다. 옵션별 수치 비교 단위는 사용자 설정을 유지합니다.")
    return result


def mana_control(item, candidates):
    stage, grade, level = item.get("enhancement"), item.get("grade"), item.get("growth_level")
    result = {"eligible": False, "candidate": False, "excluded_stat": None,
              "reason": "85·88레벨 전설/이계 전설 +0 장비만 마력 제어 대상입니다.", "source": MANA_SOURCE}
    if stage == 0 and (not grade or (grade == "전설" and level is None)):
        result.update(eligible=None, reason="+0 장비지만 아이콘 레벨 또는 등급을 확실히 읽지 못해 마력 제어 대상 여부를 확정하지 않았습니다.")
    elif stage == 0 and grade == "전설" and level in (85, 88):
        result.update(eligible=True, reason="대상 조건은 충족합니다. 원하지 않는 부옵 하나를 성장에서 제외해 바로 +15로 강화하는 선택지입니다. 일반 강화를 시작하면 대상에서 제외됩니다.")
        for row in candidates:
            unwanted = [s for s in item["substats"] if row["heuristic_weights"].get(s["stat"], 0) < 2]
            if row["use_fit"]["eligible"] and len(item["substats"]) == 4 and len(unwanted) == 1:
                result.update(candidate=True, excluded_stat=unwanted[0]["stat"],
                              reason=f"{row['hero']} ({row['build_type']})에 유효한 부옵 3개와 제외할 부옵 1개가 있습니다. 촉매제 비용과 보유 장비를 비교한 뒤 일반 강화 전에 선택하세요.")
                break
    return result
