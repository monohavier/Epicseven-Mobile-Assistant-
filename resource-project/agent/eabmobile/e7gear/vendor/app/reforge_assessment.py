"""Separate, conditional 85 -> 90 plans; current points never change.

The item level alone cannot establish reforge eligibility. Unknown normality,
grade or acquisition evidence may support a labelled reference envelope, never
a claim that the user's item can actually be reforged. Score extrema are taken
over complete legal enhancement allocations, not independently chosen per-line
extrema. This module has no authority to recommend spending materials.
"""
from copy import deepcopy
from itertools import product
import math
import re

from app.contribution import BASE_FIELDS, COEFFICIENTS, hero_contribution
from app.growth_assessment import _legal_stats
from app.modification_assessment import (
    FRIBBELS_ROLL_SOURCE, _reforge_gain, _roll_ranges, infer_enhanced_rolls,
)
from app.policies import assessment_weights


REFORGE_SOURCE = "https://github.com/fribbels/Fribbels-Epic-7-Optimizer/blob/4e2f6a04041ee20dcc2b534be6ff19d3d4876065/app/js/lib/reforge.js"
MAIN_SOURCE = "https://github.com/fribbels/Fribbels-Epic-7-Optimizer/blob/4e2f6a04041ee20dcc2b534be6ff19d3d4876065/app/js/lib/mainStatFixer.js"
OFFICIAL_SOURCE = "https://page.onstove.com/epicseven/global/view/5123027"
MAIN_VALUES_85 = {"공격력": 500, "생명력": 2700, "방어력": 300,
                  "치명피해%": 65, "치명확률%": 55, "속도": 40,
                  **dict.fromkeys(("공격력%", "생명력%", "방어력%", "효과적중%", "효과저항%"), 60)}
MAIN_VALUES_90 = {"공격력": 525, "생명력": 2835, "방어력": 310,
                  "치명피해%": 70, "치명확률%": 60, "속도": 45,
                  **dict.fromkeys(("공격력%", "생명력%", "방어력%", "효과적중%", "효과저항%"), 65)}
_ELIGIBLE_SOURCES = {"hunt", "craft", "crafting", "conversion", "equipment_conversion"}
_EXCLUDED_SOURCES = {"special_reward", "goblin", "goblin_reward", "gaveleet", "gaveleets"}


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _level(item):
    levels = [item.get(k) for k in ("level", "growth_level") if item.get(k) is not None]
    if not levels or any(not _number(v) or v != int(v) for v in levels) or len(set(levels)) != 1:
        return None
    return int(levels[0])


def _range(values):
    if not values or any(not _number(v) for v in values):
        return None
    return {"minimum": round(min(values), 4), "maximum": round(max(values), 4)}


def _speed(item):
    values = [s.get("value") for s in item.get("substats", []) if s.get("stat") == "속도"]
    if item.get("mainstat") == "속도":
        values.append(item.get("mainstat_value"))
    return sum(values) if all(_number(v) for v in values) else None


def _raw_score_parts(contribution):
    """Recover actual contribution, including supplemental flat substats.

    Recommendation points exclude those substats, so they cannot reconstruct
    total contribution. Recompute precision from the observed per-stat fields.
    """
    if "total_score_raw" in contribution and "substat_score_raw" in contribution:
        return contribution["total_score_raw"], contribution["substat_score_raw"]

    def points(detail):
        value, base = detail.get("effective_value"), detail.get("base_stat")
        equivalent = value
        if detail.get("stat") in BASE_FIELDS:
            equivalent = value / base * 100 if _number(value) and _number(base) and base > 0 else None
        coefficient, factor = detail.get("coefficient"), detail.get("priority_factor")
        return equivalent * coefficient * factor if all(_number(v) for v in (equivalent, coefficient, factor)) else None

    main = points(contribution.get("main", {}))
    values = [points(detail) for detail in contribution.get("stat_scores", [])]
    substats = sum(values) if all(_number(value) for value in values) else None
    return (main + substats if _number(main) and _number(substats) else None), substats


def _eligibility(item, level):
    """Negative evidence wins; unknown 85 is never silently reforgeable."""
    if level == 90:
        return {"known": True, "reforgeable": False, "status": "already_reforged",
                "reason": "90레벨은 현재 수치에 재련 증가분이 이미 포함되어 있습니다."}
    if level == 88:
        return {"known": True, "reforgeable": False, "status": "not_reforgeable",
                "reason": "88레벨에는 85→90 재련 증가분을 추가하지 않습니다."}
    if level != 85:
        return {"known": level is not None, "reforgeable": False if level is not None else None,
                "status": "unsupported_level" if level is not None else "unknown_level",
                "reason": "확인한 85레벨 장비에만 85→90 재련을 검토합니다."}
    source = item.get("equipment_source")
    compact_name = re.sub(r"[^a-z]", "", str(item.get("name") or item.get("equipment_name") or "").lower())
    excluded = (item.get("reforgeable") is False or item.get("reforge_state") in
                ("not_reforgeable", "excluded", "ineligible") or item.get("special_reward") is True or
                source in _EXCLUDED_SOURCES or "gaveleet" in compact_name)
    if excluded:
        return {"known": True, "reforgeable": False, "status": "excluded",
                "reason": "재련 불가 예외 장비로 확인되어 재련 보너스를 더하지 않습니다."}
    # Otherworld gear is reforged like normal gear (director, 2026-12-08).
    positive = (item.get("reforgeable") is True or item.get("reforge_state") == "eligible" or
                source in _ELIGIBLE_SOURCES)
    return {"known": positive, "reforgeable": True if positive else None,
            "status": "eligible" if positive else "unconfirmed",
            "reason": "재련 가능 장비로 확인했습니다." if positive else
                      "85레벨만으로 재련 가능 여부를 확정하지 않습니다. 일반 재련 가능 장비를 가정한 참고값입니다."}


def _histories(item):
    """Joint feasible additional-roll allocations; no invented single count."""
    rows = item.get("substats", [])
    if len(rows) != 4 or item.get("grade") not in ("전설", "영웅"):
        return []
    if sum(r.get("modified") is True for r in rows) > 1:
        return []
    if item.get("modification_state") == "unmodified" and any(r.get("modified") is True for r in rows):
        return []
    # A known modification with no identified line cannot be naturally reverse-fit.
    if item.get("modification_state") == "modified" and not any(r.get("modified") is True for r in rows):
        return []
    legal = set(_legal_stats(item))
    names = [r.get("stat") for r in rows]
    if len(set(names)) != 4 or any(n not in legal for n in names):
        return []
    rolls = []
    for index, row in enumerate(rows):
        if not _number(row.get("value")) or row["value"] <= 0 or row["value"] != int(row["value"]):
            return []
        candidates = infer_enhanced_rolls(item, row, index).get("possible", [])
        if row.get("modified") is not True and row.get("enhanced_rolls") is not None:
            # An explicit natural history must still be compatible with its observed value.
            ranges = _roll_ranges(item, row.get("stat"))
            if ranges:
                (initial_low, initial_high), (gain_low, gain_high) = ranges
                candidates = [n for n in candidates if initial_low + n * gain_low <= row["value"] <= initial_high + n * gain_high]
        if not candidates:
            return []
        rolls.append(candidates)
    budget = 5 if item["grade"] == "전설" else 4
    return [counts for counts in product(*rolls) if sum(counts) == budget and
            (item["grade"] != "영웅" or counts[3] <= 1)]


def assess_reforge(item, build, weights=None, contribution=None):
    """Return a current score and a separately labelled post-reforge envelope."""
    weights = assessment_weights(build) if weights is None else weights
    return _assess_reforge(item, lambda candidate: hero_contribution(candidate, build, weights),
                           contribution, scope="hero", hero=build.get("hero"))


def _equipment_substat_score(item):
    """Unweighted common substat points; never invent a hero or flat base stat."""
    rows = item.get("substats", [])
    score = (sum(row["value"] * COEFFICIENTS.get(row.get("stat"), 0) for row in rows)
             if all(_number(row.get("value")) for row in rows) else None)
    return {"substat_score": round(score, 1) if score is not None else None,
            "substat_score_raw": score, "total_score_raw": None}


def assess_equipment_reforge(item):
    """Expose the same legal item projection even when no build drives a verdict.

    Main and flat stat increases remain visible as raw values. The common score
    uses only the published substat coefficients, without hero weights, main
    stat points, flat conversion or critical chance assumptions.
    """
    return _assess_reforge(item, _equipment_substat_score, scope="equipment")


def reforge_evaluation_scenarios(item):
    """Return complete legal projections; never combine independent extrema."""
    plan = assess_equipment_reforge(item)
    scenarios, seen = [], set()
    if item.get("enhancement") != 15 or plan.get("level") != 85 or not plan.get("possible_histories"):
        return plan, scenarios
    for history in plan["possible_histories"]:
        projected = deepcopy(item)
        projected.pop("evaluate_reforged", None)
        projected.pop("_invalid_gear_score", None)
        projected.update(level=90, growth_level=90, equipment_family="normal", grade=history["grade"],
                         mainstat_value=MAIN_VALUES_90[item["mainstat"]], gear_score=None)
        for row, count in zip(projected["substats"], history["enhanced_rolls"]):
            row["value"] += _reforge_gain(row["stat"], count)
            # These counts describe the original rolls and remain diagnostic.
            row["enhanced_rolls"] = count
        speed_gain = _speed(projected) - _speed(item)
        context = projected.get("speed_context")
        if isinstance(context, dict) and _number(context.get("total_speed")):
            context["total_speed"] += speed_gain
        identity = (projected["grade"], tuple(row["value"] for row in projected["substats"]))
        if identity not in seen:
            seen.add(identity)
            scenarios.append({"index": len(scenarios), "item": projected,
                              "enhanced_rolls": list(history["enhanced_rolls"])})
    return plan, scenarios


def _assess_reforge(item, score_item, contribution=None, *, scope, hero=None):
    current = score_item(item) if contribution is None else contribution
    current_total_raw, current_substat_raw = _raw_score_parts(current)
    level = _level(item)
    eligibility = _eligibility(item, level)
    current_speed = _speed(item)
    result = {"schema_version": 1, "scope": scope, "hero": hero,
              "scoring_basis": "common_substat" if scope == "equipment" else "hero_contribution",
              "known": False, "status": "unknown", "level": level,
              "eligibility": eligibility, "current_recommendation_score": current.get("recommendation_score"),
              "current_total_score": current.get("score"), "current_substat_score": current.get("substat_score"),
              "current_speed": current_speed, "projected_recommendation_score_range": None,
              "projected_total_score_range": None, "projected_substat_score_range": None,
              "recommendation_gain_range": None, "total_gain_range": None, "speed_gain_range": None,
              "projected_speed_range": None, "mainstat_range": None, "stat_ranges": [],
              "possible_history_count": 0, "history_exact": False, "possible_histories": [],
              "projection_model_assumed": False, "assumptions": [], "requires_completion": False,
              "future_points_applied": False, "label": "재련 후 예상 참고", "sources": [OFFICIAL_SOURCE, REFORGE_SOURCE, MAIN_SOURCE, FRIBBELS_ROLL_SOURCE],
              "notice": eligibility["reason"]}
    if eligibility["reforgeable"] is False:
        result.update(known=eligibility["known"], status=eligibility["status"],
                      projected_recommendation_score_range=_range([current.get("recommendation_score_raw", current.get("recommendation_score"))]),
                      projected_total_score_range=_range([current_total_raw]),
                      projected_substat_score_range=_range([current_substat_raw]),
                      recommendation_gain_range=None if scope == "equipment" else _range([0]),
                      total_gain_range=None if scope == "equipment" else _range([0]),
                      speed_gain_range=_range([0]), projected_speed_range=_range([current_speed]))
        return result
    if level != 85 or eligibility["status"] == "unsupported_family":
        return result
    if item.get("enhancement") != 15:
        result.update(status="requires_completion", requires_completion=True,
                      notice="85레벨은 +15 완성 후 재련을 검토합니다. 남은 강화 결과가 미확정이므로 현재 수치에 재련 예상점을 미리 더하지 않습니다.")
        return result
    family = item.get("equipment_family")
    grade = item.get("grade") or None
    assumptions = []
    if family != "normal":
        if family is not None:
            result.update(status="unsupported_family", notice="검증하지 않은 장비 종류에 일반 재련 모형을 적용하지 않습니다.")
            return result
        assumptions.append("일반 장비라고 가정")
    if not eligibility["known"]:
        assumptions.append("재련 가능한 85레벨 장비라고 가정")
    if grade is None:
        assumptions.append("전설·영웅 중 현재 수치와 양립하는 등급만 비교")
        grades = ("전설", "영웅")
    elif grade in ("전설", "영웅"):
        grades = (grade,)
    else:
        result.update(status="unsupported_grade", notice="현재 재련 참고 모형은 전설·영웅 등급만 지원합니다.")
        return result
    if item.get("modification_state") not in ("unmodified", "modified") and not any(s.get("modified") is True for s in item.get("substats", [])):
        assumptions.append("변환 표식이 없는 부옵은 원래 강화 수치라고 가정")
    result.update(projection_model_assumed=bool(assumptions), assumptions=assumptions)
    mainstat, mainvalue = item.get("mainstat"), item.get("mainstat_value")
    if mainstat not in MAIN_VALUES_85 or mainvalue != MAIN_VALUES_85[mainstat]:
        result.update(status="main_value_conflict", notice="85레벨 +15의 일반 주옵 수치와 맞지 않아 재련 후 총점 예상은 보류합니다. 현재 입력 수치의 기여점수는 유지합니다.")
        return result
    possible = []
    for candidate_grade in grades:
        candidate = {**item, "grade": candidate_grade, "equipment_family": "normal"}
        possible.extend((candidate_grade, counts) for counts in _histories(candidate))
    if not possible:
        result.update(status="history_unknown", notice="현재 옵션과 장비 전체 강화 횟수를 함께 만족하는 이력을 확인하지 못했습니다. 재련 보너스를 일정한 점수로 가정하지 않습니다.")
        return result
    scores, totals, subscores, speeds, recommendation_gains, total_gains = [], [], [], [], [], []
    stat_values = [[] for _ in item["substats"]]
    for candidate_grade, counts in possible:
        projected = deepcopy(item)
        projected.update(level=90, growth_level=90, equipment_family="normal", grade=candidate_grade,
                         mainstat_value=MAIN_VALUES_90[mainstat])
        for index, (row, count) in enumerate(zip(projected["substats"], counts)):
            row["value"] += _reforge_gain(row["stat"], count)
            stat_values[index].append(row["value"])
        projected_score = score_item(projected)
        score = projected_score.get("recommendation_score_raw")
        total, substat_score = _raw_score_parts(projected_score)
        scores.append(score)
        totals.append(total)
        subscores.append(substat_score)
        speeds.append(_speed(projected))
        recommendation_gains.append(score - current["recommendation_score_raw"] if _number(score) and _number(current.get("recommendation_score_raw")) else None)
        total_gains.append(total - current_total_raw if _number(total) and _number(current_total_raw) else None)
    stat_ranges = [{"stat": row["stat"], "current": row["value"], "projected_range": _range(values),
                    "gain_range": _range([value - row["value"] for value in values]),
                    "enhanced_rolls": sorted({counts[index] for _, counts in possible})}
                   for index, (row, values) in enumerate(zip(item["substats"], stat_values))]
    score_known = (_range(subscores) is not None if scope == "equipment" else
                   _range(scores) is not None and _range(totals) is not None)
    # Unknown modification flags remain an assumption even when counts fit naturally.
    result.update(known=score_known and not assumptions,
                  status="estimated" if score_known and not assumptions else "conditional_reference" if score_known else "score_unknown",
                  projected_recommendation_score_range=_range(scores), projected_total_score_range=_range(totals),
                  projected_substat_score_range=_range(subscores), recommendation_gain_range=_range(recommendation_gains),
                  total_gain_range=_range(total_gains), projected_speed_range=_range(speeds),
                  speed_gain_range=_range([value - current_speed if _number(value) and _number(current_speed) else None for value in speeds]),
                  mainstat_range={"stat": mainstat, "current": mainvalue, "projected": MAIN_VALUES_90[mainstat], "gain": MAIN_VALUES_90[mainstat] - mainvalue},
                  stat_ranges=stat_ranges, possible_history_count=len(possible),
                  history_exact=len(possible) == 1,
                  possible_histories=[{"grade": candidate_grade, "enhanced_rolls": list(counts)} for candidate_grade, counts in possible],
                  notice=("일반 85 장비의 재련 후 조건부 참고범위입니다. 확인하지 못한 조건을 가정하며 현재 점수에 합산하지 않습니다. " + " · ".join(assumptions)
                          if assumptions else "현재 수치와 전체 강화 횟수를 만족하는 모든 이력의 재련 후 참고범위입니다. 강화 횟수는 가능한 범위이며 현재 점수에 재련 증가분을 합산하지 않습니다."))
    return result
