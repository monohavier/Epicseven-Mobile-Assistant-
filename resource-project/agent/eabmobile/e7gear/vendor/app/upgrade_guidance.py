"""Action guidance from explicit references, without invented score bands.

100 is attainment of a stated reference, not a probability or a maximum score.
Current contributions, future growth and modification plans remain separate.
"""
import math

from app.contribution import BASE_FIELDS
from app.completed_assessment import assess_completed
from app.enhancement_plan import assess_enhancement_plan, unreachable_speed_goal
from app.growth_assessment import _legal_stats, _roll_distribution, assess_growth
from app.growth_reference import assess_growth_reference
from app.modification_assessment import assess_modification
from app.baseline_filter import speed_still_promising, substat_speed
from app.opener_role import assess_opener
from app.policies import assessment_weights, legal_useful_pool, right_mainstat_requirement, speed_boots_requirement
from app.spec_builds import is_core_priority


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _current_option_assessment(item, row, required_useful, excluded_stats=()):
    """Describe the observed option fit, independently of growth metadata.

    A count describes this build's useful options, never roll quality, a future
    completion claim or a new recommendation band. Flat options are separate
    supplemental contributions, never primary options or substitutes for them.
    """
    substats = item.get("substats", [])
    details = row.get("hero_contribution", {}).get("stat_scores", [])
    names = [sub.get("stat") for sub in substats]
    legal = set(_legal_stats(item))
    valid = (0 < len(substats) <= 4 and len(names) == len(set(names)) and
             all(sub.get("stat") in legal and _number(sub.get("value")) and sub["value"] > 0
                 for sub in substats))
    by_stat = {detail.get("stat"): detail for detail in details}
    useful_options = []
    supplemental_options = []
    for sub in substats:
        stat, value = sub.get("stat"), sub.get("value")
        detail = by_stat.get(stat, {})
        effective = detail.get("effective_value")
        if (stat in legal and stat not in excluded_stats and _number(value) and value > 0 and
                _number(detail.get("priority_factor")) and detail["priority_factor"] > 0 and
                _number(effective) and effective > 0):
            options = supplemental_options if stat in BASE_FIELDS else useful_options
            options.append({"stat": stat, "value": value, "effective_value": effective})
    useful_stats = list(dict.fromkeys(option["stat"] for option in useful_options))
    supplemental_stats = list(dict.fromkeys(option["stat"] for option in supplemental_options))
    main = row.get("mainstat_profile", {}).get("allowed")
    main_fit = "allowed" if main is True else "mismatch" if main is False else "unknown"
    critical = row.get("critical_fit", {})
    missing_core = list(critical.get("missing", [])) if critical.get("applied") else []
    core_status = ("not_applied" if not critical.get("applied") else
                   "missing" if missing_core else "met" if critical.get("met") is True else "unknown")
    development = row.get("use_fit", {}).get("critical_development", {})
    weak_core = [{key: weak.get(key) for key in ("stat", "value", "minimum_value")}
                 for weak in development.get("weak_stats", [])] if development.get("applied") else []
    if not valid:
        label, detail = "옵션 입력 확인", "부옵 종류·수치 확인 필요"
    elif main_fit == "mismatch":
        label, detail = "주옵 부적합", f"{item.get('mainstat') or '현재 주옵'}은 이 빌드에 맞지 않음"
    elif missing_core and item.get("enhancement") != 15:
        label, detail = "핵심옵 부족", "·".join(missing_core) + " 필요"
    elif weak_core and item.get("enhancement") != 15:
        label, detail = "핵심옵 수치 부족", "·".join(weak["stat"] for weak in weak_core) + " 수치 부족"
    else:
        label = f"유효옵 {len(useful_stats)}개"
        detail = "·".join(useful_stats) if useful_stats else "이 빌드의 유효 부옵 없음"
    stage = item.get("enhancement")
    hidden_substat_count = (1 if valid and len(substats) == 3 and item.get("grade") == "영웅" and
                           _number(stage) and stage == int(stage) and 0 <= stage < 12 else None)
    return {"schema_version": 1, "basis": "observed_options", "known": valid,
            "flat_substat_policy": "supplemental_after_primary",
            "label": label, "detail": detail, "useful_count": len(useful_stats),
            "total_count": len(substats), "required_useful_count": required_useful,
            "useful_stats": useful_stats, "useful_options": useful_options,
            "supplemental_count": len(supplemental_stats), "supplemental_stats": supplemental_stats,
            "supplemental_options": supplemental_options,
            "excluded_stats": list(excluded_stats),
            "missing_core_stats": missing_core, "weak_core_stats": weak_core,
            "mainstat_fit": main_fit, "core_status": core_status,
            "hidden_substat_count": hidden_substat_count,
            "current_only": True, "growth_evaluated": False, "future_points_applied": False}


def _completed_loadout_warnings(critical, development, requirement, budget):
    """Describe what other equipment must supply without rejecting storage."""
    warnings = []
    missing = critical.get("missing", []) if critical.get("applied") else []
    for stat in missing:
        warnings.append({"kind": "missing_core", "stats": [stat],
                         "message": f"{stat.removesuffix('%')}을 다른 부위에서 보완하세요. 이 장비에는 해당 옵션이 없습니다."})
    weak_stats = development.get("weak_stats", []) if development.get("applied") else []
    for weak in weak_stats:
        stat = weak["stat"]
        unit = "%" if stat.endswith("%") else ""
        minimum = weak.get("minimum_value")
        detail = f"현재 {weak['value']:g}{unit}"
        if _number(minimum):
            detail += f" · 단품 참고 {minimum:g}{unit}"
        warnings.append({"kind": "weak_core", "stats": [stat],
                         "message": f"{stat.removesuffix('%')}을 다른 부위에서 보완하세요. {detail}."})
    check = budget.get("minimum_check", {})
    hard = requirement.get("hard_requirement") is True
    actual = requirement.get("target_met")
    if hard and actual is False:
        total, target = requirement.get("total_speed"), requirement.get("target_speed")
        detail = f"최종 속도 {total:g} / 최소 {target:g}. " if _number(total) and _number(target) else ""
        warnings.append({"kind": "actual_speed_below", "stats": ["속도"],
                         "message": detail + "현재 조합은 속도 하한 미달입니다. 착용 전에 다른 부위에서 속도를 보완하세요."})
    elif actual is not True and check.get("known") and check.get("basis") == "slot_average" and check.get("met") is False:
        current, minimum = check.get("current"), check.get("minimum")
        detail = f"현재 {current:g} · 부위별 참고 평균 {minimum:g}." if _number(current) and _number(minimum) else ""
        warnings.append({"kind": "speed_average", "stats": ["속도"],
                         "message": "속도를 다른 부위에서 보완하세요. " + detail})
    elif hard and actual is not True and not check.get("known"):
        warnings.append({"kind": "speed_unknown", "stats": ["속도"],
                         "message": "최종 속도 조건이 미확인입니다. 착용 전에 전체 세팅을 확인하세요."})
    return warnings


def assess_upgrade(item, build, row, settings=None, *, include_plan=True, check_upgrade_rolls=False, recheck_roll=None):
    weights = assessment_weights(build)
    growth = assess_growth(item, build, weights)
    modification = assess_modification(item, build, weights, row.get("hero_contribution"))
    stage = item.get("enhancement")
    completed = assess_completed(item, build, weights, growth) if stage == 15 else None
    excluded_stats = ("속도",) if completed and completed.get("speed_preference_excluded") else ()
    growth_reference = assess_growth_reference(item, build, weights) if stage != 15 else None
    next_stage = min(15, int(stage) // 3 * 3 + 3) if _number(stage) and stage < 15 else None
    current = row.get("hero_contribution", {})
    useful = sum(r.get("stat") not in BASE_FIELDS and r.get("stat") not in excluded_stats and r.get("priority_factor", 0) > 0 and _number(r.get("effective_value")) and
                 r["effective_value"] > 0 for r in current.get("stat_scores", []))
    useful_pool = legal_useful_pool(item, build)
    required = min(3, len(useful_pool))
    structure = required > 0 and useful >= required
    critical = row.get("critical_fit", {})
    development = row.get("use_fit", {}).get("critical_development", {})
    requirement = row.get("hero_score", {}).get("speed_requirement", {})
    budget = row.get("hero_score", {}).get("speed_budget", {})
    speed_check = budget.get("minimum_check", {})
    hard_speed = requirement.get("hard_requirement") is True
    boots = speed_boots_requirement(item, build, settings)
    main_requirement = right_mainstat_requirement(item, build)
    candidates = modification.get("candidates", [])
    mod_fills_core = any(c.get("target_fills_missing_core") for c in candidates)
    # A heroic item reveals its fourth substat at +12. That one option can add
    # a single useful (or missing core) stat, nothing more.
    hidden_fourth = (len(item.get("substats", [])) == 3 and item.get("grade") == "영웅" and
                     _number(stage) and stage < 12)
    fourth_can_complete = hidden_fourth and useful + 1 >= required
    result = {"schema_version": 1, "flat_substat_policy": "supplemental_after_primary", "known": False, "score": None, "action": "보류", "tone": "hold",
              "reason": "성장 기준을 확인할 수 없어 점수를 만들지 않습니다.", "next_stage": next_stage,
              "hero": build["hero"], "build_type": build.get("build_type"), "classification": "review",
              "growth": growth, "modification": modification, "useful_substats": useful,
              "required_useful_substats": required, "reference_label": "기준 달성도 · 100%가 비교 기준",
              "current_assessment": _current_option_assessment(item, row, required, excluded_stats),
              "reference_type": None, "future_points_applied": False, "eligible": False,
              "notice": "분포평균 기준은 모델 비교이며 인게임 95·90점으로 환산한 값이나 강화 성공 확률이 아닙니다. 평균 경로를 기준으로 권고하며 다음 단계에서 다시 판별합니다."}
    if completed is not None:
        result["completed_current"] = completed
        result.update(judgment_scope="item_storage", game_score_policy="advisory_only", loadout_verified=False,
                      loadout_warnings=_completed_loadout_warnings(critical, development, requirement, budget),
                      loadout_notice="보관 추천은 장비 후보 평가이며 최종 착용 조건은 별도 확인합니다.")
        result["reference_label"] = completed["reference_label"] + " · 100%가 비교 기준"
        result["notice"] = completed["notice"]
    elif growth_reference is not None:
        result["growth_reference"] = growth_reference
        result["reference_label"] = growth_reference["reference_label"] + " · 100%가 비교 기준"
        result["notice"] = growth_reference["notice"]
    # A fit gate changes the action, not a numeric comparison that is already
    # calculable. Preserve attainment even when speed/core/main checks fail.
    comparison = completed if completed is not None else growth_reference if growth_reference is not None else growth
    reference_score = comparison.get("attainment") if comparison.get("known") else None
    reference_type = ("completed_normal90_distribution_mean" if completed is not None else
                      "growth_reference_distribution_mean" if growth_reference is not None else
                      "distribution_mean") if _number(reference_score) else None
    # Optional game display scores belong to the independent equipment-quality
    # advisory. They neither cap useful-stat attainment nor gate hero storage.
    result["speed_check"] = speed_check
    if boots["applied"]:
        result["boots_mainstat_requirement"] = boots
    if main_requirement["applied"]:
        result["mainstat_requirement"] = main_requirement

    def finish(classification, action, reason, score=None, reference=None, *, option_mismatch=False):
        if score is None and _number(reference_score):
            score, reference = reference_score, reference or reference_type
        result.update(classification=classification, action=action, tone="keep" if classification == "recommend" else
                      "stop" if classification == "stop" else "hold", reason=reason,
                      score=round(score, 1) if _number(score) else None, known=_number(score),
                      eligible=classification == "recommend", reference_type=reference)
        if option_mismatch:
            result["option_mismatch"] = True
        if classification in ("recommend", "conditional") and _number(stage) and stage < 15:
            unreachable = unreachable_speed_goal(item, row, result)
            if unreachable is not None:
                reach, goal = unreachable
                return finish("stop", "강화 중단",
                              f"속도가 필수인 빌드인데 남은 강화가 모두 속도에 최대로 붙어도 "
                              f"{'재련 후 ' if (item.get('growth_level') or item.get('level')) == 85 else ''}"
                              f"속도 {reach:g}로 이 부위 필요 평균 {goal}에 못 미칩니다.")
        plan = assess_enhancement_plan(item, build, row, result) if include_plan else None
        if plan is not None:
            result["enhancement_plan"] = plan
        return result

    if boots["applied"] and boots["met"] is False:
        result["current_assessment"].update(label="신발 주옵 부적합", mainstat_fit="mismatch",
                                            detail="속도 최우선 빌드의 속도 주옵 신발 조건 미충족")
        if stage == 15:
            result["loadout_warnings"] = []
        return finish("stop", "보관 비추천" if stage == 15 else "강화 중단", boots["reason"], option_mismatch=True)
    if not row.get("mainstat_profile", {}).get("allowed"):
        return finish("stop", "보관 비추천" if stage == 15 else "강화 중단", "이 빌드에 주옵이 맞지 않습니다.", option_mismatch=True)
    if main_requirement["applied"] and main_requirement["met"] is not True:
        result["current_assessment"].update(label="주옵 부적합" if main_requirement["met"] is False else "주옵 기준 확인",
                                            mainstat_fit="mismatch" if main_requirement["met"] is False else "unknown",
                                            detail=main_requirement["reason"])
        if stage == 15:
            result["loadout_warnings"] = []
        if main_requirement["met"] is None:
            return finish("review", "보류", main_requirement["reason"])
        return finish("stop", "보관 비추천" if stage == 15 else "강화 중단", main_requirement["reason"], option_mismatch=True)
    # Opener builds judge each piece by its speed first (app/opener_role.py):
    # a piece meeting the per-piece speed standard is kept for the opener
    # whatever its other substats; one missing it is not this hero's piece.
    opener = assess_opener(item, build, requirement, budget)
    if opener["applies"]:
        result["opener"] = opener
        if not opener["met"]:
            return finish("stop", "보관 비추천" if stage == 15 else "강화 중단", opener["reason"], option_mismatch=True)
        if stage == 15:
            result["loadout_warnings"] = []
            return finish("recommend", "보관 추천", opener["reason"] + " · 다른 부옵과 상관없이 선턴용으로 보관합니다.")
        return finish("recommend", "강화 추천", opener["reason"] + f". +{next_stage}에서 다시 판별합니다.")
    # A piece whose only useful substat for this build is speed is enhanced
    # for speed alone: it follows the helper's speed-only rule (+9 needs speed
    # 10, legendary may miss speed once, heroic never; 2026-12-08).
    if (_number(stage) and 3 <= stage < 15 and
            result["current_assessment"].get("useful_stats") == ["속도"] and not speed_still_promising(item)):
        return finish("stop", "강화 중단",
                      f"이 빌드의 유효 부옵은 속도뿐인데 +{stage:g} 속도 {substat_speed(item):g}로 "
                      "속도만 보고 강화하는 기준(+9 속도 10, 상승 횟수)을 벗어났습니다.")
    # A completed item is kept for its useful current stats. A
    # per-stat shortfall describes loadout work, not this item's storage value.
    if stage == 15:
        if not structure:
            return finish("stop", "보관 비추천",
                          f"유효 부옵 {useful}개로 일반 기준 {required}개를 충족하지 못합니다. 속도·특화 사용처는 별도로 확인합니다.",
                          option_mismatch=required > 0)
        if not completed.get("known"):
            return finish("conditional", "보관 보류", completed["reason"])
        if completed.get("status") == "recommend":
            return finish("recommend", "보관 추천",
                          f"유효 부옵 {useful}개 · 영웅별 유효 부옵이 완성 분포평균 기준을 충족합니다. 최종 착용 조건은 별도 확인합니다.")
        return finish("conditional", "보관 보류",
                      "이 영웅의 유효 부옵 수치가 완성 분포평균 기준에 미달합니다. 변환·특화 사용처를 확인합니다.")
    if hard_speed and requirement.get("target_met") is False:
        return finish("stop", "보관 비추천" if stage == 15 else "강화 중단", "확인한 최종 속도가 이 빌드의 명시적 최소 속도보다 낮습니다.")
    if recheck_roll is not None:
        stat, gain = recheck_roll
        name = stat.removesuffix("%")
        stop_reason = None
        if stat not in useful_pool:
            stop_reason = f"+{stage:g}에서 오른 {name}은 이 영웅의 유효 부옵에 해당하지 않습니다."
        elif growth.get("known") and growth["current_score"] + 1e-6 < growth["stage_reference"]:
            model = growth["model"]
            distribution = _roll_distribution(model["origin_level"], model["grade"], stat)
            average = sum(value * chance for value, chance in distribution)
            if gain + 1e-9 < average:
                unit = "%p" if stat.endswith("%") else ""
                stop_reason = (f"+{stage:g}에서 {name}이 {gain:g}{unit} 올랐지만 평균 상승량보다 낮고 "
                               "현재 유효 부옵 수치도 이 단계 기준에 미달합니다.")
        if stop_reason:
            result.update(next_stage=None, roll_recheck_stop=True)
            return finish("stop", "강화 중단", stop_reason)
    if check_upgrade_rolls and growth.get("known") and stage >= 6:
        non_useful_rolls = growth["minimum_non_useful_rolls"]
        if non_useful_rolls >= 2:
            return finish("conditional", "강화 보류",
                          f"이 영웅의 유효 부옵이 아닌 옵션에 강화가 {non_useful_rolls}회 이상 붙었습니다.")
        histories = growth["history_range"]
        core_stats = [stat["stat"] for stat in growth["stat_scores"]
                      if stat["point_multiplier"] > 0 and
                      is_core_priority(build, stat["stat"], weights.get(stat["stat"], 0))]
        if core_stats and all(histories[stat][1] == 0 for stat in core_stats):
            names = "·".join(stat.removesuffix("%") for stat in core_stats)
            return finish("conditional", "강화 보류",
                          f"+{stage}까지 핵심 부옵({names})에 강화가 한 번도 붙지 않았습니다.")
    if critical.get("applied") and not critical.get("met"):
        missing = ", ".join(critical.get("missing", []))
        if mod_fills_core:
            return finish("conditional", "변환 고려 보류" if stage == 15 else "조건부 강화",
                          f"핵심 {missing}이 없습니다. 한 줄 변환 가능성을 확인하며 현재 충족으로 계산하지 않습니다.")
        if fourth_can_complete and len(critical.get("missing", [])) == 1:
            return finish("conditional", "조건부 강화", f"핵심 {missing}과 네 번째 부옵이 미확인입니다.")
        return finish("stop", "보관 비추천" if stage == 15 else "강화 중단", f"이 빌드의 핵심 옵션이 없습니다: {missing}",
                      option_mismatch=required > 0)
    if not structure:
        if fourth_can_complete:
            # The hidden fourth substat could still complete the structure.
            result["hidden_substat_pending"] = True
        return finish("stop", "보관 비추천" if stage == 15 else "강화 중단",
                      f"유효 부옵 {useful}개로 일반 기준 {required}개를 충족하지 못합니다. 속도·특화 사용처는 별도로 확인합니다.",
                      option_mismatch=True)
    if development.get("applied") and not development.get("met"):
        weak = ", ".join(f"{s['stat']} {s['value']:g}" for s in development.get("weak_stats", []))
        return finish("conditional" if stage != 15 or modification.get("candidate") else "stop",
                      "조건부 강화" if stage != 15 else "보관 보류" if modification.get("candidate") else "보관 비추천",
                      f"개인 핵심 성장 조건 미달: {weak}. 다른 옵션의 높은 수치로 상쇄하지 않습니다.")
    if hard_speed and requirement.get("target_met") is not True:
        if speed_check.get("known") and speed_check.get("basis") == "slot_average":
            if speed_check.get("met") is not True:
                average = budget.get("average_required")
                comparison = speed_check.get("minimum")
                current_speed = speed_check.get("current")
                detail = (f"속도 신발 {budget.get('boots_speed', 45):g} 기준 남은 {budget.get('contributing_slots', 5)}부위 필요 평균 {average:g} · 현재 부옵 {current_speed:g}"
                          if budget.get("comparison_kind") != "boots_main" else
                          f"속도 신발 완성 기준 {comparison:g} · 현재 주옵 {current_speed:g}")
                reason = (detail + ". 다른 부위에서 속도를 보완해야 합니다. 이 장비의 전체 처분 조건은 아닙니다."
                          if stage == 15 else detail + ". 남은 강화에서 속도 상승 또는 다른 부위의 보완이 필요한 조건부 경로입니다.")
                return finish("conditional", "속도 보완 보류" if stage == 15 else "조건부 강화", reason)
            # This piece covers the equal-share speed plan. A missing manually
            # entered final total no longer makes an otherwise valid piece wait.
        else:
            return finish("conditional", "속도 기준 확인" if stage == 15 else "조건부 강화",
                          "필요 평균을 계산할 기본 속도·전용장비 추가 속도·목표 속도 정보를 확인해야 합니다.")

    if growth_reference is not None:
        label = growth_reference["reference_label"]
        if not growth_reference.get("known"):
            return finish("conditional", "조건부 강화", f"{label}을 적용할 현재 수치 근거가 미확인입니다. {growth_reference['reason']}")
        status = growth_reference.get("status")
        observation = ("현재 단계와 평균 성장 경로는 참고선을 충족합니다." if status == "recommend" else
                       "이 참고 모델의 가능한 성장 상한은 참고선에 미달합니다." if status == "stop" else
                       "평균 경로는 참고선에 미달하지만 유리한 성장 경로는 남아 있습니다.")
        return finish("conditional", "조건부 강화", f"{label}: {observation} 실제 장비 종류가 미확인이라 참고 경로로만 판단합니다. 다음 단계에서 실제 수치를 다시 판별합니다.")
    if not growth.get("known"):
        return finish("conditional", "조건부 강화", f"유효 부옵 {useful}개 · 성장 모델 미확인. 다음 강화에서 핵심 수치를 재확인합니다.")
    attainment = growth.get("attainment")
    status = growth.get("status")
    if status in ("recommend", "progress", "mean_met"):
        return finish("recommend", "강화 추천", f"현재 단계와 평균 성장 경로가 분포 참조를 충족합니다. +{next_stage}에서 다시 판별합니다.", attainment, "distribution_mean")
    if status in ("stop", "unreachable", "best_below"):
        if modification.get("candidate"):
            return finish("conditional", "조건부 강화", "현재 성장 경로의 참고 목표는 부족합니다. 한 줄 변환 가능성을 확인합니다.", attainment, "distribution_mean")
        return finish("stop", "강화 중단", "현재 옵션의 가능한 성장 상한도 이 빌드의 분포 참고 목표에 미달합니다.", attainment, "distribution_mean")
    return finish("conditional", "조건부 강화", "평균 성장 경로는 부족하지만 유효 옵션에 붙는 경로가 남아 있습니다. 다음 단계에서 다시 판별합니다.", attainment, "distribution_mean")


def guidance_rank(row):
    judgment = row.get("upgrade_judgment", {})
    target = judgment.get("target_attainment")
    score = (target.get("score") if target.get("known") is True else None) if isinstance(target, dict) else judgment.get("score")
    contribution = row.get("hero_contribution", {})
    primary = contribution.get("recommendation_score_raw")
    supplemental = contribution.get("supplemental_substat_score_raw") if judgment.get("eligible") is True else 0
    priority = {"recommend": 3, "conditional": 2, "review": 1, "stop": 0}
    return (priority.get(judgment.get("classification"), 1), score if _number(score) else -1,
            primary if _number(primary) else contribution.get("recommendation_score") or 0,
            supplemental if _number(supplemental) else 0)


def overall_guidance(item, selected_rows, all_rows, speed, errors=(), missing=(), *, allow_option_mismatch_disposal=False):
    """A rejected hero never implies disposal when another use remains."""
    stage = item.get("enhancement")
    next_stage = min(15, int(stage) // 3 * 3 + 3) if _number(stage) and stage < 15 else None
    base = {"schema_version": 1, "known": False, "score": None, "action": "보류", "tone": "hold",
            "reason": "판단 근거를 확인해야 합니다.", "next_stage": next_stage, "hero": None,
            "classification": "review", "decision_ready": True, "reference_label": "기준 달성도", "driver": None}
    if errors or missing:
        return {**base, "action": "확인 필요", "reason": "입력 정보가 부족하거나 서로 맞지 않습니다."}
    best = max(selected_rows, key=guidance_rank, default=None)
    outside = [] if selected_rows is all_rows else [r for r in all_rows if r not in selected_rows and r.get("mainstat_profile", {}).get("allowed") and
               r.get("upgrade_judgment", {}).get("classification") in ("recommend", "conditional")]
    chosen = best.get("upgrade_judgment", {}) if best else {}
    if best and chosen.get("classification") != "stop":
        return {**base, **chosen, "driver": best, "decision_ready": True}
    roll_stop = max((row for row in selected_rows if row.get("upgrade_judgment", {}).get("roll_recheck_stop")),
                    key=guidance_rank, default=None)
    if outside:
        return {**base, "next_stage": None if roll_stop else next_stage,
                "reason": "선택 범위 밖에 사용 후보가 있습니다: " + ", ".join(sorted({r["hero"] for r in outside}))}
    if roll_stop:
        return {**base, **roll_stop["upgrade_judgment"], "driver": roll_stop}
    if speed.get("active"):
        final = speed.get("reforged_speed", speed.get("speed"))
        label = (f"재련 후 속도 {final:g}" if final != speed.get("speed") else f"속도 {final:g}") if speed.get("high_speed") else ""
        reason = (f"{label}: 속도 20 이상 장비는 주옵·다른 부옵과 상관없이 보관합니다."
                  if speed.get("high_speed") else
                  "속도 전용 사용 가치를 확인했습니다. 일반 유효 옵션 점수로 이 사용처를 탈락시키지 않습니다.")
        return {**base, "action": "보관 추천" if stage == 15 else "속도 시험 강화", "tone": "keep" if stage == 15 else "hold",
                "classification": "recommend" if stage == 15 else "conditional", "reason": reason}
    if best:
        allowed = [r for r in all_rows if r.get("mainstat_profile", {}).get("allowed")]
        judgments = [row.get("upgrade_judgment", {}) for row in allowed]
        substats = item.get("substats", [])
        # A heroic item with its fourth substat still hidden is final only when
        # no single extra option could change any hero's stop.
        hidden_fourth = (len(substats) == 3 and item.get("grade") == "영웅" and
                         _number(stage) and stage < 12)
        fully_reviewed = (len(substats) == 4 or hidden_fourth) and all(
            judgment.get("classification") == "stop" and
            not judgment.get("roll_recheck_stop") and
            not judgment.get("hidden_substat_pending") and
            (judgment.get("growth", {}).get("known") or
             allow_option_mismatch_disposal and judgment.get("option_mismatch")) and
            # Modification needs +15, so an unfinished item that every hero
            # stops is not held back by a conversion it cannot receive yet.
            not (stage == 15 and judgment.get("modification", {}).get("candidate"))
            for judgment in judgments)
        if fully_reviewed and allowed:
            option_only = any(not judgment.get("growth", {}).get("known") for judgment in judgments)
            reason = ("현재 주옵·부옵 조합이 등록된 영웅의 사용 조건에 맞지 않고 속도·변환으로 보완할 후보도 없습니다."
                      if option_only else
                      "등록된 영웅의 가능한 성장·속도·변환 사용처를 찾지 못했습니다. 표 밖 사용처와 비교해 처분을 검토하세요.")
            return {**base, **chosen, "action": "처분 후보", "driver": best, "tone": "stop",
                    "reason": reason, "decision_ready": True}
        return {**base, **chosen, "action": "보류" if stage == 15 else "강화 중단", "driver": best,
                "reason": chosen.get("reason", "현재 등록된 사용처의 일반 강화 조건 미달") + " · 장비 전체 처분은 확정하지 않습니다.",
                "decision_ready": True}
    if all_rows:
        return {**base, "reason": "선택한 영웅 범위에 이 세트·주옵 사용처가 없습니다. 범위 밖 사용처를 확인하세요."}
    # 2026-12-08: an item no judged hero uses (e.g. a set below the usage
    # floor) may still serve content outside RTA, so it is kept, not reviewed.
    return {**base, "action": "보관", "classification": "conditional",
            "reason": "판정 대상 영웅 중 이 세트를 쓰는 빌드가 없습니다. 실레나 밖 사용처가 있을 수 있어 보관합니다."}
