"""Hero-specific current stat contribution, separate from upgrade quality.

Every actual main and substat is evaluated in the same units. Flat attack,
health and defense use the sourced hero base stat; no substitute base value or
unobserved loadout is invented. This score is not the game's equipment score.
"""
from pathlib import Path
import json
import math

from app.spec_builds import is_core_priority, priority_role, raw_priority
from app.meta_targets import sample_base_record


DATA_PATH = Path(__file__).parent / "data" / "hero_base_stats.json"
BASE_DATA = json.loads(DATA_PATH.read_text(encoding="utf-8")) if DATA_PATH.exists() else {"heroes": {}}
BASE_FIELDS = {"공격력": "base_attack", "생명력": "base_health", "방어력": "base_defense"}
COEFFICIENTS = {"공격력%": 1, "생명력%": 1, "방어력%": 1,
                "효과적중%": 1, "효과저항%": 1, "속도": 2,
                "치명확률%": 1.6, "치명피해%": 1.14}
FLAT_SUBSTAT_POLICY = "supplemental_after_primary"


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def critical_chance_context(item, build):
    """Only a matching explicit loadout may reduce this item's crit chance.

    Other crit already includes base stats, the other five items and constant
    effects. A source row narrows the input to one build of the named hero.
    """
    context = item.get("contribution_context")
    matches = (isinstance(context, dict) and context.get("hero") == build["hero"] and
               ("source_row" not in context or context.get("source_row") == build["source_row"]))
    saved = build.get("_user_spec", {}).get("stats", {}).get("치명확률%", {})
    saved_target = saved.get("value")
    default_target = (saved_target if _finite(saved_target) and 0 <= saved_target <= 100 and
                      saved.get("mode") != "unused" else 100)
    if build.get("_sample_reference", {}).get("priority_source") == "official_rta_distribution":
        # The official histogram supplies priorities, not an exact crit target.
        # A suppressed/missing sample target must not reappear as a default 100.
        if saved.get("priority", 0) < 2 or saved.get("mode") in ("optional", "unused") or not _finite(saved_target):
            default_target = None
    target = (default_target if build.get("_sample_reference") else context.get("target_critical_chance", default_target)) if matches else None
    other = context.get("other_critical_chance") if matches else None
    known = bool(matches and _finite(target) and 0 <= target <= 100 and
                 _finite(other) and 0 <= other <= 1000)
    return {"known": known, "applied": known,
            "status": "provided" if known else "not_provided" if context is None else "different_build" if not matches else "invalid",
            "target": target if known else None, "other_critical_chance": other if known else None,
            "remaining": max(0, target - other) if known else None,
            "source": "사용자 입력 · 해당 장비 제외 총치확" if known else None,
            "notice": "다른 다섯 부위·기본 치확·세트·각인·상시 효과를 포함한 사용자 입력입니다. 전체 세팅 입력이 없으면 치확 초과분을 추정해 차감하지 않습니다."}


def effective_stat_value(stat, value, item, build):
    if not _finite(value):
        return None
    context = critical_chance_context(item, build)
    if stat == "치명확률%" and context["known"]:
        return min(value, context["remaining"])
    return value


def hero_contribution(item, build, weights, speed_adjustment=0):
    """Current hero-weighted contribution from main and substats, at precision.

    Relative weights retain the existing scale: 3 -> all, 2 -> two thirds,
    1/0 -> no primary points. Flat substats preserve actual contribution using
    their corresponding % priority, but never supply the primary recommendation.
    Speed fit is an independent reference and never changes current points.
    """
    record = {**sample_base_record(build["hero"]), **BASE_DATA.get("heroes", {}).get(build["hero"], {})}
    base_stats = {field: record.get(field) for field in BASE_FIELDS.values()}
    base_stats.update({"base_critical_chance": record.get("base_critical_chance"),
                       "base_critical_damage": record.get("base_critical_damage"),
                       "source_url": record.get("source_url") or BASE_DATA.get("source", {}).get("url"),
                       "level": BASE_DATA.get("level"), "fully_awakened": BASE_DATA.get("fully_awakened")})
    crit = critical_chance_context(item, build)

    def row(stat, value, kind):
        effective = effective_stat_value(stat, value, item, build)
        equivalent_stat = stat + "%" if stat in BASE_FIELDS else stat
        base = record.get(BASE_FIELDS[stat]) if stat in BASE_FIELDS else None
        equivalent = effective
        if stat in BASE_FIELDS:
            equivalent = effective / base * 100 if effective is not None and _finite(base) and base > 0 else None
        weight = weights.get(equivalent_stat, 0)
        factor = weight / 3 if _finite(weight) and weight >= 2 else 0
        coefficient = COEFFICIENTS.get(equivalent_stat)
        points = equivalent * coefficient * factor if equivalent is not None and coefficient is not None else None
        supplemental = kind == "substat" and stat in BASE_FIELDS
        primary_useful = not supplemental and factor > 0 and _finite(effective) and effective > 0
        return {"stat": stat, "value": value, "effective_value": effective,
                "wasted_value": max(0, value - effective) if _finite(value) and effective is not None else None,
                "equivalent_stat": equivalent_stat,
                "equivalent_value": round(equivalent, 3) if equivalent is not None else None,
                "base_stat": base, "coefficient": coefficient, "weight": weight,
                "priority_factor": factor, "points": round(points, 3) if points is not None else None,
                "priority": raw_priority(build, equivalent_stat),
                "core_priority": not supplemental and is_core_priority(build, equivalent_stat, weight),
                "role": ("보조 깡옵" if factor > 0 else "비유효") if supplemental else priority_role(build, equivalent_stat, weight),
                "assessment_role": "supplemental_flat" if supplemental and factor > 0 else "primary" if primary_useful else "unused",
                "primary_useful": primary_useful,
                "kind": kind, "_raw_points": points}

    main = row(item.get("mainstat", ""), item.get("mainstat_value"), "main")
    subs = [row(s.get("stat", ""), s.get("value"), "substat") for s in item.get("substats", [])]
    complete = all(r["_raw_points"] is not None for r in [main, *subs])
    main_raw = main["_raw_points"]
    sub_raw = sum(r["_raw_points"] for r in subs) if all(r["_raw_points"] is not None for r in subs) else None
    primary_subs = [r for r in subs if r["stat"] not in BASE_FIELDS]
    supplemental_subs = [r for r in subs if r["stat"] in BASE_FIELDS]
    primary_complete = all(r["_raw_points"] is not None for r in primary_subs)
    supplemental_complete = all(r["_raw_points"] is not None for r in supplemental_subs)
    primary_raw = sum(r["_raw_points"] for r in primary_subs) if primary_complete else None
    supplemental_raw = sum(r["_raw_points"] for r in supplemental_subs) if supplemental_complete else None
    raw = main_raw + sub_raw if complete else None
    adjustment = speed_adjustment if _finite(speed_adjustment) else 0
    # Fixed left-side mains are supplied by every item of that slot. Keep their
    # actual contribution in the details, but rank this item's variable stats.
    includes_main = item.get("slot") not in ("무기", "투구", "갑옷")
    recommendation_complete = primary_complete and (not includes_main or main_raw is not None)
    recommendation_base = (main_raw + primary_raw if includes_main else primary_raw) if recommendation_complete else None
    recommendation_raw = recommendation_base
    for detail in [main, *subs]:
        detail.pop("_raw_points")
    return {"score_schema_version": 2,
            "flat_substat_policy": FLAT_SUBSTAT_POLICY,
            "label": "영웅 기여점수", "score": round(raw, 1) if raw is not None else None,
            "raw_score": round(raw, 1) if raw is not None else None,
            "total_score_raw": raw, "main_score_raw": main_raw, "substat_score_raw": sub_raw,
            "main_score": round(main_raw, 1) if main_raw is not None else None,
            "substat_score": round(sub_raw, 1) if sub_raw is not None else None,
            "primary_substat_score": round(primary_raw, 1) if primary_raw is not None else None,
            "primary_substat_score_raw": primary_raw, "primary_substat_complete": primary_complete,
            "supplemental_substat_score": round(supplemental_raw, 1) if supplemental_raw is not None else None,
            "supplemental_substat_score_raw": supplemental_raw, "supplemental_complete": supplemental_complete,
            "speed_adjustment": round(adjustment, 1),
            "speed_fit_adjustment": round(adjustment, 1),
            "speed_adjustment_applied": False,
            # Compatibility field: no independent speed fit is added to points.
            "adjusted_score": round(raw, 1) if raw is not None else None,
            "recommendation_label": "영웅 추천점수",
            "recommendation_score": round(recommendation_raw, 1) if recommendation_raw is not None else None,
            "recommendation_score_raw": recommendation_raw,
            "recommendation_base_score": round(recommendation_base, 1) if recommendation_base is not None else None,
            "recommendation_complete": recommendation_complete,
            "recommendation_includes_main": includes_main,
            "recommendation_speed_adjustment_applied": False,
            "main": main, "stat_scores": subs, "base_stats": base_stats,
            "critical_chance": crit, "complete": complete,
            "unconverted_stats": [r["stat"] for r in [main, *subs] if r["points"] is None],
            "notice": "총 기여점수는 실제 주옵·부옵을 모두 합산합니다. 주력 추천점수는 깡 부옵과 좌측 고정 주옵을 제외하고 우측 선택 주옵을 포함합니다. 깡공·깡생·깡방 부옵은 영웅 기본 수치로 환산한 보조 기여로 별도 표시하며 주력 유효옵·성장 달성도·일반 강화 목표에 포함하지 않습니다. 보조 기여는 주력 조건을 충족한 후보의 후순위 비교에만 사용합니다. 속도 평균 비교는 독립적인 적합 조건이며 추천점수에 가감하지 않습니다. 깡 주옵은 선택 주옵 적합성으로 별도 판단합니다."}
