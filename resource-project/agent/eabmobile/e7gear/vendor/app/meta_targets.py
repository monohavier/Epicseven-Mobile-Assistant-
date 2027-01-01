"""Official hero priorities and separate sample goals, with saved manual fallback."""
from copy import deepcopy
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
import json
import math
from pathlib import Path

from app.priority_cap import apply_priority_cap
from app.set_names import FOUR_PIECE_SETS, canonical_set_name


DATA_PATH = Path(__file__).parent / "data" / "meta_targets.json"
CATALOG = json.loads(DATA_PATH.read_text(encoding="utf-8")) if DATA_PATH.exists() else {}
JUDGE_PICK_RANKS = json.loads(DATA_PATH.with_name("judge_pick_ranks.json").read_text(encoding="utf-8"))
_FRIBBELS_PATH = DATA_PATH.with_name("fribbels_set_targets.json")
FRIBBELS_SET_TARGETS = json.loads(_FRIBBELS_PATH.read_text(encoding="utf-8")) if _FRIBBELS_PATH.exists() else {}
HERO_RELEASES = json.loads(DATA_PATH.with_name("hero_release_order.json").read_text(encoding="utf-8"))["heroes"]
JUDGE_PICK_LIMIT = 150
JUDGE_RELEASE_MONTHS = 6
STAT_FIELDS = {"공격력": "base_attack", "생명력": "base_health", "방어력": "base_defense",
               "속도": "base_speed", "치명확률%": "base_critical_chance", "치명피해%": "base_critical_damage",
               "효과적중%": "base_effectiveness", "효과저항%": "base_effect_resistance"}
NOTICE = ("수치 목표와 참고 범위는 선택한 공식 실레나 등급의 능력치 분포를 먼저 사용합니다. "
          "가중치도 해당 영웅·등급의 공식 능력치 분포에서 추정한 우선도를 먼저 적용합니다. "
          "영웅 역할 보정이 등록된 경우 보정 출처를 따로 기록하고 유효 능력치의 최소 우선도를 반영합니다. "
          "공식 분포를 확인할 수 없는 능력치만 동일 영웅·세트 Fribbels 표본으로 보완합니다. "
          "마지막 표시 구간에 묶인 능력치는 공식 마지막 표시값 이상인 관측만 따로 모은 표본 30개 이상으로 보완합니다. "
          "상단 부분 표본을 쓴 목표는 그 부분 표본의 참고값이며 전체 세트의 전형값이 아닙니다. "
          "상단을 보완할 표본이 없으면 공식 마지막 표시값을 기준 목표로 사용합니다. "
          "정상 표시 구간의 핵심·유효 능력치는 Fribbels 표본 수와 관계없이 공식 P75 표시 구간의 하한을 기준 목표로 사용합니다. "
          "이는 확정 분위수나 서버 구간의 실제 하한이 아닌 공식 표시 기준입니다. "
          "공식 분포는 해당 영웅·등급 전체 자료이며 특정 세트의 실측 스펙이 아닙니다. "
          "Fribbels 표본의 실레나 등급과 아티팩트 일치는 확인하지 않습니다. "
          "능력치별 목표가 한 실제 세팅이나 동시 달성 가능성을 뜻하지 않습니다.")
PRIORITY_SOURCES = frozenset(("sample_distribution", "official_rta_distribution"))
SUPPORTED_STATUSES = frozenset(("ready", "official_weights_only"))
OFFICIAL_FIRST_TARGET_POLICY = "official_grade_distribution_first_v1"
# Agreed with the user on 2026-12-07 (was 5): a set combination counts as a hero's main set from 10%.
MIN_OFFICIAL_SET_USAGE_PCT = 10
GRADE_ORDER = ("warlord", "emperor", "legend")
GRADE_LABELS = {"warlord": "워로드", "emperor": "엠페러", "legend": "레전드"}


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def official_display_target(reference, stat):
    """Validate an explicit official display goal without claiming exact P75."""
    if not isinstance(reference, dict) or reference.get("priority_source") != "official_rta_distribution":
        return None
    entries = reference.get("official_targets")
    if isinstance(entries, dict) and stat in entries:
        entry = entries[stat]
        if not isinstance(entry, dict) or entry.get("source") != "official_display":
            return None
        target, count = entry.get("target"), entry.get("displayed_observation_count")
        bounds = entry.get("display_bin", {})
        if not isinstance(bounds, dict):
            return None
        index, lower, upper = bounds.get("index"), bounds.get("lower_display_bound"), bounds.get("upper_display_bound")
        if (not isinstance(index, int) or isinstance(index, bool) or not 0 <= index <= 9 or
                not _finite(lower) or not _finite(upper) or not 0 <= lower < upper or
                not _finite(target) or target <= 0 or target != int(target) or
                not _finite(count) or count < 100 or entry.get("quantile") != .75 or
                target != entry.get("display_value") or target != (upper if index == 9 else lower) or
                entry.get("grade", reference.get("official_grade")) != reference.get("official_grade")):
            return None
        return target
    tail = reference.get("tail_supplements", {}).get(stat)
    if isinstance(tail, dict) and tail.get("target_source") == "official_display":
        target = tail.get("target")
        if _finite(target) and target > 0 and target == int(target) and target == tail.get("display_ceiling"):
            return target
    return None


def official_distribution(reference, stat):
    """Return a self-consistent histogram only for the selected grade."""
    entry = reference.get("official_distributions", {}).get(stat)
    if (not isinstance(entry, dict) or entry.get("status") != "available" or
            entry.get("grade") != reference.get("official_grade") or
            entry.get("scope") != "hero_grade_all_sets_and_artifacts"):
        return None
    counts, bounds = entry.get("counts"), entry.get("display_boundaries")
    if (not isinstance(counts, list) or len(counts) != 10 or
            any(not isinstance(count, int) or isinstance(count, bool) or count < 0 for count in counts) or
            not isinstance(bounds, list) or len(bounds) != 11 or
            any(not _finite(value) or value < 0 for value in bounds) or
            any(left >= right for left, right in zip(bounds, bounds[1:]))):
        return None
    total = sum(counts)
    if total < 100 or entry.get("displayed_observation_count") != total or entry.get("quantile") != .75:
        return None
    cumulative = 0
    for index, count in enumerate(counts):
        cumulative += count
        if cumulative * 4 >= total * 3:
            break
    display = entry.get("display_bin")
    if (not isinstance(display, dict) or not isinstance(display.get("index"), int) or isinstance(display.get("index"), bool) or
            display.get("index") != index or
            display.get("lower_display_bound") != bounds[index] or
            display.get("upper_display_bound") != bounds[index + 1]):
        return None
    return entry


def validated_profile_target(reference, stat, value):
    """Reject unsupported supplemental goals in official-first saved profiles."""
    if reference.get("target_policy") != OFFICIAL_FIRST_TARGET_POLICY:
        return value
    if not _finite(value) or value < 0 or value != int(value):
        return None
    row = reference.get("stats", {}).get(stat, {})
    if not isinstance(row, dict):
        return None
    source = row.get("target_source")
    evidence = official_distribution(reference, stat)
    if source == "official_display":
        official = reference.get("official_targets", {}).get(stat)
        if (not evidence or not isinstance(official, dict) or official_display_target(reference, stat) != value or
                row.get("target") != value or official.get("displayed_observation_count") != evidence["displayed_observation_count"]):
            return None
        official_bin, actual_bin = official.get("display_bin", {}), evidence["display_bin"]
        if any(official_bin.get(key) != actual_bin[key]
               for key in ("index", "lower_display_bound", "upper_display_bound")):
            return None
        return value
    if row.get("rta_rank_verified") is not False or row.get("p75") != value or row.get("target") != value:
        return None
    count = row.get("sample_count", reference.get("sample_count"))
    if not _finite(count) or count < 30 or count != int(count):
        return None
    if source == "fribbels_upper_display":
        tail = reference.get("tail_supplements", {}).get(stat)
        if (not evidence or stat in ("치명확률%", "치명피해%") or evidence["display_bin"]["index"] != 9 or
                not isinstance(tail, dict) or tail.get("status") != "resolved_tail_subset"):
            return None
        used, minimum = tail.get("used_sample_count"), tail.get("minimum_samples", 30)
        lower = row.get("p25")
        if (not _finite(used) or not _finite(minimum) or used < max(30, minimum) or used != count or
                tail.get("target") != value or tail.get("display_ceiling") != evidence["display_boundaries"][-1] or
                not _finite(lower) or lower < evidence["display_boundaries"][-1] or lower > value):
            return None
        return value
    if source in ("fribbels_missing_official", "fribbels_insufficient_official"):
        raw = reference.get("official_distributions", {}).get(stat, {})
        if evidence or not isinstance(raw, dict) or raw.get("grade") != reference.get("official_grade"):
            return None
        if source == "fribbels_missing_official" and raw.get("status") != "unavailable":
            return None
        if source == "fribbels_insufficient_official":
            observed = raw.get("displayed_observation_count")
            if raw.get("status") != "insufficient" or not _finite(observed) or not 0 < observed < 100:
                return None
        return value
    return None


def set_key(value):
    if not isinstance(value, str):
        return None
    parts = [canonical_set_name(part.strip()) for part in value.split("+")]
    return "+".join(sorted(parts, key=lambda part: (part not in FOUR_PIECE_SETS, part))) if all(parts) else None


def hero_records():
    heroes = CATALOG.get("heroes", {})
    return [row for row in heroes.values() if isinstance(row, dict) and isinstance(row.get("name"), str)] if isinstance(heroes, dict) else []


def judge_date():
    return datetime.now(timezone(timedelta(hours=9))).date()


def recently_released(code, today=None):
    """Released less than JUDGE_RELEASE_MONTHS ago (official data may still be thin)."""
    released_at = (HERO_RELEASES.get(code) or {}).get("released_at")
    if not released_at:
        return False
    today = today or judge_date()
    release = date.fromisoformat(released_at)
    year, month = divmod(release.year * 12 + release.month - 1 + JUDGE_RELEASE_MONTHS, 12)
    month += 1
    expires = date(year, month, min(release.day, monthrange(year, month)[1]))
    return release <= today < expires


def judge_hero_codes(grade, today=None):
    """Use published pick rank and first release dates as independent criteria."""
    today = today or judge_date()
    eligible = set(JUDGE_PICK_RANKS["cohorts"][grade][:JUDGE_PICK_LIMIT])
    eligible.update(code for code in HERO_RELEASES if recently_released(code, today))
    return eligible


def unlisted_combination(hero, combination, grade=None, today=None):
    """The combination is below MIN_OFFICIAL_SET_USAGE_PCT in this grade's official set statistics.

    Director's decision (2026-12-08): only set combinations used by at least
    10% in the hero's official set ranking for the selected grade are
    recommended; a lower or unlisted combination is not recommended at all.
    Unknown cases keep the build: a hero without official set data for the
    grade (ranked past the collected top 100) and a hero released within
    JUDGE_RELEASE_MONTHS, whose statistics may lag.
    """
    grade = grade or GRADE_ORDER[0]
    same = hero.replace(" ", "")
    row = next((record for record in hero_records() if record["name"].replace(" ", "") == same and
                record.get("reference_only") is not True), None)
    if row is None or recently_released(row.get("code"), today):
        return False
    usage = {}
    for build in row.get("builds", []):
        if not isinstance(build, dict):
            continue
        for entry in build.get("official") or ():
            if isinstance(entry, dict) and entry.get("grade") == grade and _finite(entry.get("use_pct")):
                usage[set_key(build.get("set_combination"))] = entry["use_pct"]
    if not usage:
        return False
    return usage.get(set_key(combination), 0) < MIN_OFFICIAL_SET_USAGE_PCT


def judge_hero_scope():
    return {"pick_rank_limit": JUDGE_PICK_LIMIT, "release_months": JUDGE_RELEASE_MONTHS,
            "ranking_observed_at": JUDGE_PICK_RANKS["observed_at"],
            "ranking_season": JUDGE_PICK_RANKS["season_name"],
            "ranking_source": JUDGE_PICK_RANKS["source"]}


def sample_base_record(hero):
    row = next((row for row in hero_records() if row["name"] == hero), {})
    bases = row.get("base_stats", {})
    result = {field: bases[key] for key, field in STAT_FIELDS.items() if _finite(bases.get(key))}
    if result:
        result.update(code=row.get("code"), english_name=row.get("english_name"),
                      source_url=CATALOG.get("sources", {}).get("fribbels", {}).get("url"))
    return result


def _effective_reference(build, grade=None):
    """Select a single official grade without pooling its distribution with others."""
    profiles = build.get("grade_profiles")
    if not isinstance(profiles, dict) or not profiles:
        return None if grade is not None and grade != build.get("official_grade") else deepcopy(build)
    if grade is None:
        grade = build.get("official_grade")
        if grade not in profiles:
            grade = next((key for key in GRADE_ORDER if key in profiles), next(iter(profiles)))
    if not isinstance(profiles.get(grade), dict):
        return None
    # The runtime applies one grade. Carrying every alternate grade into each
    # item recommendation duplicates unused distributions and response data.
    reference = deepcopy({key: value for key, value in build.items() if key != "grade_profiles"})
    # Optional tail evidence belongs to one grade and must not leak from the
    # catalog's default profile when the selected grade has no upper tail.
    reference.pop("tail_supplements", None)
    reference.pop("official_targets", None)
    reference.pop("official_distributions", None)
    reference.pop("target_policy", None)
    reference.update(deepcopy(profiles[grade]))
    reference["official_grade"] = grade
    return reference


def _below_minimum_set_usage(build, grade):
    """Filter by the unrounded official rate for this grade only."""
    return any(
        isinstance(entry, dict) and entry.get("grade") == grade
        and _finite(entry.get("use_pct"))
        and 0 <= entry["use_pct"] < MIN_OFFICIAL_SET_USAGE_PCT
        for entry in (build.get("official") or ())
    )


def sample_reference(hero, combination, grade=None):
    key = set_key(combination)
    for row in hero_records():
        if row["name"] != hero or row.get("reference_only") is True:
            continue
        for build in row.get("builds", []):
            if not isinstance(build, dict) or set_key(build.get("set_combination")) != key:
                continue
            reference = apply_priority_cap(_effective_reference(build, grade), row)
            if (reference and not _below_minimum_set_usage(build, reference.get("official_grade")) and
                    reference.get("status") in SUPPORTED_STATUSES and
                    reference.get("priority_source") in PRIORITY_SOURCES and
                    reference.get("assessment_weights") and
                    (reference.get("target_values") or reference.get("priority_source") == "official_rta_distribution")):
                return reference
    return None


def target_gap(hero, combination, grade=None):
    """Why a build has no official target for the selected grade (2026-12-08).

    ``minor_set``: the hero has official data but this set combination's
    usage is below MIN_OFFICIAL_SET_USAGE_PCT; ``set_not_observed``: the
    official record has no such combination; ``no_official_data``: the hero
    has no official profile for the grade at all.
    """
    grade = grade or GRADE_ORDER[0]
    key = set_key(combination)
    row = next((record for record in hero_records() if record["name"] == hero and record.get("reference_only") is not True), None)
    builds = [build for build in (row or {}).get("builds", []) if isinstance(build, dict)]
    official = any(isinstance(build.get("grade_profiles"), dict) and grade in build["grade_profiles"] for build in builds)
    base = {"grade": grade, "grade_label": GRADE_LABELS.get(grade, grade), "minimum_use_pct": MIN_OFFICIAL_SET_USAGE_PCT,
            # Whether same-set Fribbels samples (30+) can stand in for display.
            "fribbels_samples": fribbels_set_reference(hero, combination, grade) is not None}
    if not official:
        return {**base, "kind": "no_official_data"}
    for build in builds:
        if set_key(build.get("set_combination")) != key:
            continue
        rates = [entry.get("use_pct") for entry in (build.get("official") or ())
                 if isinstance(entry, dict) and entry.get("grade") == grade and _finite(entry.get("use_pct"))]
        if rates:
            return {**base, "kind": "minor_set", "use_pct": rates[0]}
    return {**base, "kind": "set_not_observed"}


def fribbels_set_reference(hero, combination, grade=None):
    """Fribbels samples of this exact set combination as a display reference.

    Director's direction (2026-12-08): some heroes change their whole stat
    setup with the set combination, so a combination without its own official
    target is compared with Fribbels samples of the same combination (P75,
    at least 30 rows; analysis/build_fribbels_set_targets.py), never with the
    hero's main set. Weights stay the build's own. Verdicts never use it.
    """
    row = FRIBBELS_SET_TARGETS.get("heroes", {}).get(hero)
    if not isinstance(row, dict):
        return None
    key = set_key(combination)
    entry = next((value for name, value in row.get("combinations", {}).items() if set_key(name) == key), None)
    if not isinstance(entry, dict) or not isinstance(entry.get("target_values"), dict):
        return None
    grade = grade or GRADE_ORDER[0]
    return {"hero": hero, "official_grade": grade, "set_combination": combination,
            "target_values": dict(entry["target_values"]), "reference_kind": "fribbels_set",
            "sample_count": entry.get("sample_count"), "window_start": row.get("window_start"),
            "window_end": row.get("window_end"), "source_url": row.get("source_url")}


def sample_profiles(grade=None):
    """Generate effective profiles in memory; originals remain untouched."""
    profiles = []
    for hero in hero_records():
        if hero.get("reference_only") is True:
            continue
        for build in hero.get("builds", []):
            reference = sample_reference(hero["name"], build.get("set_combination"), grade)
            if reference is None:
                continue
            stats = {}
            for stat in STAT_FIELDS:
                weight = reference["assessment_weights"].get(stat, 0)
                if not _finite(weight) or weight not in (0, 1, 2, 3):
                    break
                priority = {0: 0, 1: 1, 2: 2, 3: 5}[weight]
                value = reference.get("target_values", {}).get(stat)
                value = validated_profile_target(reference, stat, value)
                tail = reference.get("tail_supplements", {}).get(stat)
                declared_official = (reference.get("stats", {}).get(stat, {}).get("target_source") == "official_display" or
                                     reference.get("target_policy") != OFFICIAL_FIRST_TARGET_POLICY and
                                     stat in reference.get("official_targets", {}))
                unresolved_tail = isinstance(tail, dict) and tail.get("status") not in ("resolved_whole_sample", "resolved_tail_subset")
                if declared_official or unresolved_tail:
                    if value is None or official_display_target(reference, stat) != value:
                        value = None
                # Official priorities also suppress contrary sample/manual goals.
                if reference["priority_source"] == "official_rta_distribution" and weight < 2:
                    value = None
                if value is not None and (not _finite(value) or value < 0 or value != int(value)):
                    break
                stats[stat] = {"value": int(value) if value is not None else None,
                               "mode": "target" if value is not None else "optional",
                               "priority": priority, "note": ("공식 등급별 스탯 분포 우선 · 분포 미확인·표시 상단만 등급 미확인 표본 보완"
                                                            if reference["priority_source"] == "official_rta_distribution"
                                                            else "동일 영웅·세트 표본에서 산출한 우선도")}
            else:
                profiles.append({"hero": hero["name"], "set_combination": reference["set_combination"],
                                 "stats": stats, "notes": NOTICE,
                                 "source": {"kind": reference["priority_source"], "provided_at": hero.get("observed_at") or CATALOG.get("observed_at", "")},
                                 "_sample_reference": reference})
    return profiles


def metadata(grade=None):
    return {"observed_at": CATALOG.get("observed_at"), "patch": deepcopy(CATALOG.get("patch")),
            "sources": deepcopy(CATALOG.get("sources", {})), "sample_first": True, "official_first": True,
            "priority_policy": "official_rta_distribution_then_sample_distribution",
            "target_policy": CATALOG.get("target_policy"),
            "default_grade_order": list(GRADE_ORDER),
            "selected_grade": grade, "selected_grade_label": GRADE_LABELS.get(grade),
            "supported_grades": [{"value": value, "label": GRADE_LABELS[value]} for value in GRADE_ORDER],
            "grade_selection_policy": "selected_grade_only" if grade is not None else "legacy_default_grade",
            "hero_count": len(hero_records()), "profile_count": len(sample_profiles(grade)), "notice": NOTICE}


def official_snapshot():
    """Adapt official usage for the existing rank-aware recommendation view."""
    source = CATALOG.get("sources", {}).get("official", {})
    expansion = CATALOG.get("sources", {}).get("coverage_expansion")
    cohorts = {}
    heroes = [hero for hero in hero_records() if hero.get("reference_only") is not True]
    for hero in heroes:
        for usage in hero.get("usage", []):
            grade = usage.get("grade")
            rates = [usage.get(key) for key in ("pick_pct", "win_pct", "ban_pct")]
            if not isinstance(grade, str) or not all(_finite(rate) and 0 <= rate <= 100 for rate in rates):
                continue
            cohorts.setdefault(grade, []).append({"name": hero["name"], "rates": rates,
                                                  "observed_at": hero.get("observed_at") or source.get("observed_at") or CATALOG.get("observed_at"),
                                                  "href": "/ko/gg/herorecord/" + str(hero.get("code", "")), "sets": []})
    if not cohorts:
        return None
    season = source.get("season", {})
    return {"source": source.get("url") or "https://epic7.onstove.com/ko/gg/herorecord",
            "observed_at": source.get("observed_at") or CATALOG.get("observed_at"),
            "season": season.get("name", season.get("code", "")) if isinstance(season, dict) else str(season),
            "top_per_grade": None if expansion else source.get("scope", {}).get("top_per_grade"),
            **({"coverage_hero_count": len(heroes)} if expansion else {}),
            "scope": "공식 실레나 등급별 픽률 상위 표본 · 수집 시점의 시즌 누적 통계 · 등급 합산 없음",
            "cohorts": {grade: sorted(rows, key=lambda row: -row["rates"][0]) for grade, rows in cohorts.items()}}
