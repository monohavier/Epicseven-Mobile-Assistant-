"""Small, evidence-bounded next checks for unfinished conditional equipment.

Targets describe hypothetical observed growth. They never enter the current
score, and final speed/core requirements are not presented as one-roll goals.
"""
from copy import deepcopy
import math

from app.baseline_filter import speed_reforge_bonus
from app.contribution import BASE_FIELDS, critical_chance_context, effective_stat_value
from app.growth_assessment import _roll_distribution, assess_growth
from app.policies import assessment_weights, legal_useful_pool


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _name(stat):
    # Qualitative advice must distinguish percentage and flat options.
    return stat


def _value(stat, value):
    return f"{stat.removesuffix('%')} {value:g}{'%' if stat.endswith('%') else ''}"


def _plan(kind, label, detail, targets=(), **extra):
    targets = [target for target in targets if target.get("stat") not in BASE_FIELDS]
    return {"schema_version": 1, "kind": kind, "label": label, "compact_label": label,
            "detail": detail, "targets": list(targets), "reason_known": True,
            "numeric_targets_known": any(_finite(t.get("target")) for t in targets),
            "future_points_applied": False, **extra}


def reachable_speed(item):
    """Highest +15 speed substat this piece can still reach (None if unknown).

    Every remaining roll adds the largest speed roll that is not a rare
    outlier (chance at least 1%); a heroic item below +12 spends one
    checkpoint on its new fourth substat. Otherworld gear uses the normal
    level 85 table. Normal level 85 gear is used after its 85 -> 90 reforge,
    whose speed bonus grows with every speed roll (+0~+4).
    """
    speed = next((sub.get("value") for sub in item.get("substats", []) if sub.get("stat") == "속도"), None)
    stage = item.get("enhancement")
    if not _finite(speed) or not _finite(stage) or not 0 <= stage <= 15:
        return None
    rolls = 5 - int(stage) // 3
    if item.get("grade") == "영웅" and stage < 12 and len(item.get("substats", [])) == 3:
        rolls -= 1
    level = (item.get("growth_level") or item.get("level"))
    level = level if level in (85, 88) and item.get("equipment_family") != "otherworld" else 85
    grade = item.get("grade") if item.get("grade") in ("전설", "영웅") else "전설"
    distribution = _roll_distribution(level, grade, "속도")
    largest = max((value for value, chance in distribution if chance >= 0.01), default=None)
    if largest is None:
        return None
    rolls = max(0, rolls)
    return speed + rolls * largest + speed_reforge_bonus(item, rolls)


def _cap_speed_goal(item, goal, speed_main):
    """(shown target, label, note) with the goal capped at what the piece can reach."""
    reach = None if speed_main else reachable_speed(item)
    if reach is not None and reach < goal:
        return (reach, "final_reachable_speed", f"+15 속도 최대 {reach:g} (필요 {goal})",
                f"이 장비는 남은 강화가 모두 속도에 최대로 붙어도 (85레벨은 재련 후) {reach:g}까지라 필요 평균 {goal}에 닿지 못합니다. "
                f"부족한 {goal - reach:g}은 다른 부위에서 보완해야 합니다. ")
    return goal, "final_main_speed" if speed_main else "final_slot_average", None, ""


def _priorities(item, build, row):
    pool = legal_useful_pool(item, build)
    weights = assessment_weights(build)
    crit = critical_chance_context(item, build)
    # The pool also excludes overcapped crit and speed on unsuitable boots.
    candidates = []
    for sub in item.get("substats", []):
        stat, value = sub.get("stat", ""), sub.get("value")
        if stat in BASE_FIELDS or stat not in pool or not _finite(value):
            continue
        if stat == "치명확률%" and crit["known"] and value >= crit["remaining"]:
            continue
        effective = effective_stat_value(stat, value, item, build)
        if not _finite(effective) or effective <= 0 or effective < value:
            continue
        candidates.append({"stat": stat, "current": value, "target": None,
                           "target_kind": "priority_only", "weight": weights.get(stat, 0)})
    candidates.sort(key=lambda target: (-target["weight"], target["stat"] != "속도", target["stat"]))
    return candidates


def _modification_plan(candidates, next_stage, missing=()):
    candidates = [candidate for candidate in candidates if candidate.get("target_stat") not in BASE_FIELDS]
    choices = [c for c in candidates if c.get("target_stat") in missing] or list(candidates)
    if not choices:
        return None
    choice = choices[0]
    source, target = choice["source_stat"], choice["target_stat"]
    label = f"+15 후 {_name(source)} → {_name(target)} 변환 검토"
    return _plan("modification_after_completion", label,
                 f"현재 강화로 없는 {_name(target)} 옵션을 만들 수는 없습니다. +15 완성 후 {_name(source)} 줄의 변환 가능 여부를 확인하세요. 변환 수치는 현재 점수에 포함하지 않습니다.",
                 [{"stat": target, "source_stat": source, "current": None, "target": None,
                   "target_kind": "future_modification"}], next_stage=next_stage,
                 applies_at_stage=15, completion_recommended=False)


def assess_enhancement_plan(item, build, row, judgment):
    """Preserve the decision and add an actionable check when it is conditional."""
    stage, next_stage = item.get("enhancement"), judgment.get("next_stage")
    if (judgment.get("classification") != "conditional" or judgment.get("action") != "조건부 강화" or
            not _finite(stage) or not 0 <= stage < 15 or next_stage is None):
        return None
    common = {"next_stage": next_stage, "reference_only": False}
    critical = row.get("critical_fit", {})
    missing = [stat for stat in critical.get("missing", []) if stat not in BASE_FIELDS] if critical.get("applied") and not critical.get("met") else []
    modification = judgment.get("modification", {})
    candidates = modification.get("candidates", [])
    if missing:
        mod = _modification_plan(candidates, next_stage, missing)
        if mod:
            return mod
        names = "·".join(_name(stat) for stat in missing)
        # A heroic fourth stat is generated at +12, not enhanced at each +3.
        return _plan("reveal_core", f"+12 {names} 새 부옵 확인",
                     f"{names} 옵션은 현재 없습니다. +12에 공개되는 네 번째 부옵에서 확인해야 하며, 기존 부옵의 상승으로 대신 충족되지 않습니다.",
                     [{"stat": stat, "current": None, "target": None,
                       "target_kind": "new_stat_reveal"} for stat in missing], **common,
                     applies_at_stage=12)

    if item.get("grade") == "영웅" and next_stage == 12 and len(item.get("substats", [])) == 3:
        priorities = _priorities(item, build, row)
        names = "·".join(_name(target["stat"]) for target in priorities[:3])
        detail = f"+12에서는 기존 부옵 상승 대신 새 부옵이 공개됩니다. {names or '이 빌드의 유효 옵션'}과 함께 쓸 수 있는 옵션인지 확인하세요."
        budget = row.get("hero_score", {}).get("speed_budget", {})
        check = budget.get("minimum_check", {})
        if check.get("known") and check.get("basis") == "slot_average" and check.get("met") is not True and _finite(check.get("minimum")):
            detail += f" 최종 속도 {math.ceil(check['minimum'])} 목표는 +15 성장이나 다른 부위의 보완으로 따로 확인합니다."
        return _plan("reveal_useful", "+12 네 번째 부옵 확인", detail, [], **common, applies_at_stage=12)

    development = row.get("use_fit", {}).get("critical_development", {})
    weak = [value for value in development.get("weak_stats", []) if value.get("stat") not in BASE_FIELDS] if development.get("applied") and not development.get("met") else []
    if weak:
        targets = [{"stat": value["stat"], "current": value.get("value"),
                    "target": value.get("minimum_value"), "target_kind": "current_core_requirement",
                    "requirement_stage": int(stage) // 3 * 3} for value in weak]
        first = targets[0]
        label = (_value(first["stat"], first["target"]) + " 기준 미달" if _finite(first["target"]) else
                 f"{_name(first['stat'])} 상승 우선")
        required = " · ".join(_value(t["stat"], t["target"]) + " 이상" for t in targets if _finite(t["target"]))
        detail = (f"현재 +{int(stage) // 3 * 3} 핵심 비교 기준은 {required}입니다. " if required else "현재 핵심 옵션의 수치가 부족합니다. ")
        detail += f"+{next_stage}에서 실제 상승 수치와 다음 단계 기준을 다시 확인하세요. 이 수치는 다음 한 번의 강화 목표나 최종 영웅 능력치가 아닙니다."
        return _plan("core_growth", label, detail, targets, **common, target_relation="all")

    requirement = row.get("hero_score", {}).get("speed_requirement", {})
    budget = row.get("hero_score", {}).get("speed_budget", {})
    check = budget.get("minimum_check", {})
    if requirement.get("hard_requirement") and requirement.get("target_met") is not True:
        if check.get("known") and check.get("basis") == "slot_average" and check.get("met") is not True:
            goal = check.get("minimum")
            if _finite(goal):
                goal = math.ceil(goal)
                speed_main = budget.get("comparison_kind") == "boots_main"
                label = f"+15 속도 {'주옵 ' if speed_main else ''}{goal} 목표"
                current = check.get("current")
                has_speed = any(sub.get("stat") == "속도" for sub in item.get("substats", []))
                if not speed_main and not has_speed:
                    if item.get("grade") == "영웅" and len(item.get("substats", [])) == 3 and stage < 12:
                        return _plan("reveal_speed", "+12 속도 새 부옵 확인",
                                     f"현재 속도 부옵이 없어 기존 옵션 강화로 속도가 오르지 않습니다. +12 새 부옵에 속도가 나오는지 확인하세요. 최종 필요 평균 {goal}은 다른 부위에서도 보완할 수 있습니다.",
                                     [{"stat": "속도", "current": None, "target": None,
                                       "target_kind": "new_stat_reveal"}], **common, applies_at_stage=12)
                    speed_candidates = [candidate for candidate in candidates if candidate.get("target_stat") == "속도"]
                    mod = _modification_plan(speed_candidates, next_stage, ("속도",))
                    if mod:
                        mod["detail"] += f" 최종 필요 평균 {goal}은 다른 부위에서 보완하는 경로와 비교하세요."
                        return mod
                    slots, total = budget.get("contributing_slots"), budget.get("required_substat_total")
                    other_average = total / (slots - 1) if _finite(total) and _finite(slots) and slots > 1 else None
                    detail = "현재 장비에 속도 부옵이 없어 기존 옵션 강화로 속도가 오르지 않습니다. "
                    if other_average is not None:
                        detail += ("속도 신발 가정에서 " if budget.get("boots_speed", 0) > 0 else "")
                        detail += f"다른 {slots - 1:g}부위의 최종 필요 평균 {other_average:g}을 확인하세요."
                    else:
                        detail += f"이 빌드의 최종 필요 평균 {goal}을 다른 부위에서 보완해야 합니다."
                    return _plan("other_equipment_speed", "다른 부위 속도 보완", detail,
                                 [{"stat": "속도", "current": None, "target": other_average,
                                   "target_kind": "other_equipment_average", "requirement_stage": 15}],
                                 **common, applies_at_stage=15)
                shown, target_kind, capped_label, note = _cap_speed_goal(item, goal, speed_main)
                detail = (f"속도 주옵의 완성 목표는 {goal}입니다. " if speed_main else note or
                          f"이 장비의 최종 속도 {goal} 이상이 남은 {budget.get('contributing_slots', 5)}부위 필요 평균을 채우는 목표입니다. 다른 부위에서 보완할 수도 있습니다. ")
                detail += f"+{next_stage}에서 속도 상승을 확인하세요. 다음 한 번의 강화로 {shown:g}에 도달한다는 뜻은 아닙니다."
                return _plan("final_speed_goal", capped_label or label, detail,
                             [{"stat": "속도", "current": current, "target": shown,
                               "target_kind": target_kind, "required_target": goal,
                               "requirement_stage": 15}], **common, applies_at_stage=15)
        else:
            missing_inputs = [label for key, label in (("base_speed", "기본 속도"),
                                                       ("exclusive_equipment_speed_applied", "전용장비 속도"),
                                                       ("target_speed", "목표 속도")) if budget.get(key) is None]
            return _plan("speed_inputs", "속도 목표 정보 확인",
                         " · ".join(missing_inputs or ["속도 기준"]) + "를 확인해야 필요한 장비 속도를 계산할 수 있습니다. 입력한 현재 점수에는 예상 속도를 더하지 않습니다.",
                         **common, missing_information=missing_inputs, reason_known=False)

    return _next_growth_plan(item, build, row, judgment)


def _next_growth_plan(item, build, row, judgment, *, verify_checkpoint=True):
    """Useful growth choices are independent of remaining hero fit gates."""
    next_stage = judgment.get("next_stage")
    common = {"next_stage": next_stage, "reference_only": False}
    modification = judgment.get("modification", {})
    candidates = modification.get("candidates", [])
    priorities = _priorities(item, build, row)
    growth = judgment.get("growth", {})
    reference = judgment.get("growth_reference")
    if reference is not None:
        common["reference_only"] = True
    comparison = reference or growth
    # Missing actual model, conflicting history and a named fallback never
    # provide a verified actual next-roll range. Priorities are still useful.
    if not growth.get("known"):
        if priorities:
            names = "·".join(_name(target["stat"]) for target in priorities[:3])
            detail = f"+{next_stage}에서 {names} 중 하나에 상승이 붙는지 확인하세요. "
            # Grade/family are independent of level. Preserve the actual cause
            # rather than telling users all their entered values are missing.
            missing_information = (["장비 레벨"] if not (item.get("growth_level") or item.get("level")) else [])
            missing_information += [label for key, label in (("grade", "등급"), ("equipment_family", "장비 종류")) if not item.get(key)]
            detail += ("현재 참고 달성도는 기준을 충족합니다. 장비 종류가 미확인이라 실제 목표 상승량은 아직 계산할 수 없습니다." if
                       reference and reference.get("known") and reference.get("attainment", 0) >= 100 else
                       (" · ".join(missing_information) + "가 미확인이라 목표 수치는 아직 계산할 수 없습니다." if missing_information else
                        growth.get("reason", "성장 수치 근거가 미확인입니다.") + " 목표 수치는 아직 계산할 수 없습니다."))
            return _plan("metadata_priority", names + " 상승 우선", detail, priorities, **common,
                         missing_information=missing_information,
                         reason_known=False)
        return _plan("metadata_check", "강화 정보 확인",
                     "장비 레벨·등급과 현재 부옵을 확인해야 다음 강화에서 볼 옵션과 수치를 정할 수 있습니다.",
                     **common, reason_known=False)

    if comparison.get("status") in ("stop", "unreachable", "best_below") and modification.get("candidate"):
        plan = _modification_plan(candidates, next_stage)
        if plan:
            return plan

    model = growth["model"]
    next_reference = next((value.get("reference") for value in growth.get("references", [])
                           if value.get("stage") == next_stage), None)
    details = {value["stat"]: value for value in growth.get("stat_scores", [])}
    routes, average_targets = [], []
    crit = critical_chance_context(item, build)
    for target in priorities:
        stat, current = target["stat"], target["current"]
        if stat not in details:
            continue
        distribution = _roll_distribution(model["origin_level"], model["grade"], stat)
        physical_increments = sorted(value for value, _ in distribution)
        increments = physical_increments
        if stat == "치명확률%" and crit["known"]:
            increments = [increment for increment in increments if current + increment <= crit["remaining"]]
            if not increments:
                continue
        rounded_mean = math.ceil(sum(value * probability for value, probability in distribution) - 1e-9)
        average = next((value for value in increments if value >= rounded_mean), increments[-1])
        target = {**target, "target": current + average, "increment": average,
                  "possible_increment_range": {"minimum": physical_increments[0], "maximum": physical_increments[-1]},
                  "target_kind": "next_roll_mean" if average >= rounded_mean else "next_roll_useful_cap",
                  "meets_growth_reference": False}
        average_targets.append(target)
        multiplier = details[stat].get("point_multiplier")
        # Skip impossible one-roll checkpoints before asking the full existing
        # growth model, which also validates capped crit and joint roll history.
        for increment in increments if verify_checkpoint else ():
            if (_finite(next_reference) and _finite(multiplier) and
                    growth["current_score"] + increment * multiplier + 1e-6 < next_reference):
                continue
            hypothetical = deepcopy(item)
            hypothetical["enhancement"] = next_stage
            for sub in hypothetical["substats"]:
                if sub["stat"] == stat:
                    sub["value"] += increment
                    break
            after = assess_growth(hypothetical, build)
            if after.get("known") and after.get("status") == "recommend":
                routes.append({**target, "target": current + increment, "increment": increment,
                               "target_kind": "next_checkpoint_reference", "meets_growth_reference": True})
                break
    weighted = lambda target: (-(target["increment"] * details[target["stat"]].get("point_multiplier", 0)), target["stat"])
    routes.sort(key=weighted)
    average_targets.sort(key=weighted)
    targets = routes or average_targets
    if not targets:
        return _plan("metadata_check", "유효 옵션 정보 확인",
                     "현재 유효 부옵에서 검증된 다음 상승 목표를 계산하지 못했습니다. 현재 부옵과 성장 정보를 확인하세요.",
                     **common, reason_known=False)
    first = targets[0]
    label = f"+{next_stage} {_value(first['stat'], first['target'])} 목표"
    choices = " 또는 ".join(_value(target["stat"], target["target"]) + " 이상" for target in targets)
    if routes:
        detail = f"+{next_stage}에서 {choices}이면 이 성장 모델의 다음 단계·남은 평균 경로 참고선을 함께 충족합니다. 한 번에 하나의 옵션이 오르는 대안 경로이며, 최종 속도·핵심 조건은 별도로 확인합니다."
    else:
        detail = f"+{next_stage}의 유효 상승 목표는 {choices}입니다. 해당 옵션에 붙었을 때 분포 평균 이상을 보는 목표이며, 한 번의 상승으로 참고선 충족을 보장하지 않습니다. 남은 강화에서 실제 수치를 다시 판별하세요."
    return _plan("growth_checkpoint", label, detail, targets, **common,
                 target_relation="alternatives", next_reference=next_reference,
                 current_growth_score=growth.get("current_score"))


def _pending_speed_plan(item, row, judgment):
    """Describe the equal-share final plan even when a core gate came first."""
    requirement = row.get("hero_score", {}).get("speed_requirement", {})
    budget = row.get("hero_score", {}).get("speed_budget", {})
    check = budget.get("minimum_check", {})
    if (not requirement.get("hard_requirement") or requirement.get("target_met") is True or
            not check.get("known") or check.get("basis") != "slot_average" or
            check.get("met") is True or not _finite(check.get("minimum"))):
        return None
    goal = math.ceil(check["minimum"])
    speed_main = budget.get("comparison_kind") == "boots_main"
    has_speed = any(sub.get("stat") == "속도" for sub in item.get("substats", []))
    if not speed_main and not has_speed:
        # An existing option cannot turn into speed through ordinary enhancement.
        return None
    shown, target_kind, capped_label, note = _cap_speed_goal(item, goal, speed_main)
    return _plan("final_speed_goal", capped_label or f"+15 속도 {goal} 목표", note.strip(),
                 [{"stat": "속도", "current": check.get("current"), "target": shown,
                   "target_kind": target_kind, "required_target": goal,
                   "requirement_stage": 15}], next_stage=judgment.get("next_stage"),
                 applies_at_stage=15, completion_recommended=False)


def unreachable_speed_goal(item, row, judgment):
    """(reachable, required) when a hard speed build cannot reach this slot's goal.

    2026-12-08 director decision: if every remaining roll landing on speed at
    its largest common value (plus the 85-level reforge) still falls short of
    the slot's required average, the piece is not enhanced for that hero.
    """
    plan = _pending_speed_plan(item, row, judgment)
    if plan is None:
        return None
    target = plan["targets"][0]
    if target.get("target_kind") != "final_reachable_speed":
        return None
    return target["target"], target["required_target"]


def _route(row, plan, *, pending_speed=False):
    kind = plan["kind"]
    final = kind in ("final_speed_goal", "other_equipment_speed", "modification_after_completion")
    scope = ({"final_speed_goal": "slot_average", "other_equipment_speed": "other_equipment",
              "modification_after_completion": "post_completion_modification",
              "core_growth": "current_core_requirement", "reveal_core": "new_stat_reveal",
              "reveal_speed": "new_stat_reveal", "reveal_useful": "new_stat_reveal",
              "speed_inputs": "missing_speed_information"}.get(kind, "equipment_growth"))
    if kind == "final_speed_goal" and any(goal.get("target_kind") == "final_main_speed"
                                         for goal in plan.get("targets", [])):
        scope = "boots_main"
    requirements = []
    if pending_speed and not final:
        requirements.append("최종 속도 별도 충족")
        if scope == "equipment_growth":
            scope = "growth_only"
    if plan.get("reference_only"):
        requirements.append("참고 성장 기준")
    if kind in ("metadata_priority", "metadata_check"):
        requirements.append("성장 정보 확인")
    if kind == "speed_inputs":
        requirements.append("최종 속도 기준 확인")
    goals = deepcopy([goal for goal in plan.get("targets", []) if goal.get("stat") not in BASE_FIELDS])
    for goal in goals:
        if _finite(goal.get("current")) and _finite(goal.get("target")):
            goal["increment"] = round(goal["target"] - goal["current"], 8)
    relation = plan.get("target_relation") or ("all" if kind == "reveal_core" and len(goals) > 1 else
                                               "alternatives" if kind == "metadata_priority" and len(goals) > 1 else "single")
    return {"hero": row["hero"], "heroes": [row["hero"]], "build_type": row.get("build_type"),
            "source_row": row.get("source_row"), "sets": row.get("sets"),
            "builds": [{"hero": row["hero"], "build_type": row.get("build_type"),
                        "source_row": row.get("source_row"), "sets": row.get("sets")}],
            "stage": plan.get("applies_at_stage") if final or kind.startswith("reveal_") else plan.get("next_stage"),
            "kind": kind, "relation": relation, "goals": goals, "scope": scope,
            "label": plan.get("compact_label") or plan.get("label"),
            "reference_only": bool(plan.get("reference_only")), "requirements": requirements,
            "final_requirement_pending": pending_speed,
            "completion_recommended": False, "future_points_applied": False,
            "classification": row.get("upgrade_judgment", {}).get("classification"),
            "numeric_targets_known": bool(plan.get("numeric_targets_known")),
            "missing_information": list(plan.get("missing_information", []))}


def _merge_routes(routes):
    """Share equal choices, keeping different qualifications in separate rows."""
    merged, positions = [], {}
    for route in routes:
        goal_key = tuple(tuple((name, goal.get(name)) for name in
                               ("stat", "source_stat", "current", "target", "increment", "target_kind",
                                "requirement_stage", "meets_growth_reference"))
                         for goal in route["goals"])
        key = (route["stage"], route["kind"], route["relation"], goal_key, route["scope"],
               tuple(route["requirements"]), route["reference_only"], route["final_requirement_pending"],
               route["classification"], tuple(route["missing_information"]))
        if key not in positions:
            positions[key] = len(merged)
            merged.append(route)
            continue
        existing = merged[positions[key]]
        for hero in route["heroes"]:
            if hero not in existing["heroes"]:
                existing["heroes"].append(hero)
        existing["builds"].extend(build for build in route["builds"] if build not in existing["builds"])
    return merged


def collect_enhancement_routes(item, selected_rows, builds, errors=(), missing=()):
    """Collect selected hero choices without replacing any score or fit gate.

    A growth checkpoint says which existing option can grow. It never clears a
    remaining final-speed, reveal or conversion requirement for that hero.
    """
    result = {"schema_version": 1, "next": [], "final": [], "future_points_applied": False}
    stage = item.get("enhancement")
    if errors or missing or not _finite(stage) or not 0 <= stage < 15:
        return result
    profiles = {(build["hero"], build.get("source_row")): build for build in builds}
    priority = {"recommend": 3, "conditional": 2, "review": 1, "stop": 0}

    def current_rank(row):
        judgment = row.get("upgrade_judgment", {})
        score = judgment.get("score")
        contribution = row.get("hero_contribution", {}).get("recommendation_score")
        return (priority.get(judgment.get("classification"), 1), score if _finite(score) else -1,
                contribution if _finite(contribution) else 0)

    # The legacy recommendation table has a separate diagnostic ranking.
    # Match current action/attainment guidance without reordering its rows.
    for row in sorted(selected_rows, key=current_rank, reverse=True):
        judgment = row.get("upgrade_judgment", {})
        profile = profiles.get((row.get("hero"), row.get("source_row")))
        if (profile is None or not row.get("mainstat_profile", {}).get("allowed") or
                judgment.get("classification") not in ("recommend", "conditional")):
            continue
        final_speed = _pending_speed_plan(item, row, judgment)
        requirement = row.get("hero_score", {}).get("speed_requirement", {})
        check = row.get("hero_score", {}).get("speed_budget", {}).get("minimum_check", {})
        pending_speed = (requirement.get("hard_requirement") is True and
                         requirement.get("target_met") is not True and check.get("met") is not True)
        primary = judgment.get("enhancement_plan")
        if primary and any(goal.get("stat") in BASE_FIELDS for goal in primary.get("targets", [])):
            primary = None
        if primary is None:
            if item.get("grade") == "영웅" and judgment.get("next_stage") == 12:
                primary = _plan("reveal_useful", "+12 네 번째 부옵 확인", "", [],
                                next_stage=12, applies_at_stage=12)
            else:
                primary = _next_growth_plan(item, profile, row, judgment, verify_checkpoint=False)
        plans = [primary]
        # A final speed target must not hide another useful option on this hero.
        # Mean-roll checks remain growth-only until the final speed gate is met.
        if primary["kind"] in ("final_speed_goal", "other_equipment_speed", "speed_inputs"):
            if not (item.get("grade") == "영웅" and judgment.get("next_stage") == 12):
                plans.insert(0, _next_growth_plan(item, profile, row, judgment, verify_checkpoint=False))
        if final_speed is not None and primary["kind"] != "final_speed_goal":
            plans.append(final_speed)
        for plan in plans:
            route = _route(row, plan, pending_speed=pending_speed)
            bucket = "final" if plan["kind"] in ("final_speed_goal", "other_equipment_speed",
                                                  "modification_after_completion") else "next"
            result[bucket].append(route)
    result["next"] = _merge_routes(result["next"])
    result["final"] = _merge_routes(result["final"])
    return result
