"""Current equipment versus the substat budget of a selected-rank target.

Main choices are an explicit 90/+15 planning scenario, not observed usage.
The independent roll-quality and upgrade-decision models do not participate.
"""
from collections import Counter
import math

from app.contribution import COEFFICIENTS, effective_stat_value
from app.gear_planner import (MAIN_VALUES, RULES, SET_BONUSES, SLOTS, STATS,
                              _base_stats, _legal_substat)
from app.meta_targets import GRADE_LABELS, set_key, validated_profile_target
from app.policies import assessment_weights
from app.set_names import FOUR_PIECE_SETS, SET_NAMES, canonical_set_name
from app.speed_budget import base_speed_for


POLICY = "rank_target_slot_average_v2"
RIGHT_SLOTS = ("신발", "반지", "목걸이")
FIXED_MAINS = {"무기": "공격력", "투구": "생명력", "갑옷": "방어력"}
FLAT_STATS = frozenset(FIXED_MAINS.values())
EPSILON = 1e-9


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _shown(value):
    return round(value, 6) if _finite(value) else None


def _substat(stat):
    return stat + "%" if stat in FLAT_STATS else stat


def _equivalent(stat, value, base):
    if stat in FLAT_STATS:
        return value / base[stat] * 100
    return value


def assess_slot_target(item, build, settings=None):
    """The rank attainment; tied right-side main plans are all tried.

    Equal-value useful mains on one right slot (e.g. a ring's 공격력% or
    효과저항% 65) are the player's choice: they take whichever their other
    gear lacks (director, 2026-12-09). Each tied plan is assessed and the one
    under which this piece fits best is kept, instead of a fixed tie-break.
    """
    result = _assess_slot_target(item, build, settings)
    ties = result.pop("_main_ties", {})
    if not ties or not result.get("known"):
        return result
    best = result
    plans = [{}]
    for planned_slot, stats in ties.items():
        plans = [{**plan, planned_slot: stat} for plan in plans for stat in stats]
    for plan in plans:
        candidate = _assess_slot_target(item, build, settings, forced_mains=plan)
        candidate.pop("_main_ties", None)
        if candidate.get("known") and candidate["score"] > best["score"] + EPSILON:
            best = candidate
    chosen = ", ".join(f"{planned_slot} {best['planned_mains'][planned_slot]['stat']}" for planned_slot in ties)
    best["main_plan_choices"] = {planned_slot: list(stats) for planned_slot, stats in ties.items()}
    best["assumptions"].append(f"같은 수치의 유효 주옵 중 이 장비와 맞는 쪽을 골랐다고 가정했습니다: {chosen}.")
    return best


def _assess_slot_target(item, build, settings=None, forced_mains=None):
    """Return a current, rank-specific percentage without guessing missing goals.

The weighted ratio uses *all* applicable useful goals, including absent lines.
Useful right-side mains appear on both sides of the ratio at their observed
and planned values, respectively; fixed left mains only reduce the budget.
Core speed is a non-substitutable requirement: a surplus in another stat
cannot conceal a shortfall against this slot's speed reference. Other useful
stats retain the weighted comparison rather than requiring every possible
useful stat on one four-substat item.
"""
    settings = settings if isinstance(settings, dict) else {}
    reference = build.get("_sample_reference")
    grade = settings.get("rta_target_grade", reference.get("official_grade") if isinstance(reference, dict) else "warlord")
    result = {"schema_version": 2, "policy": POLICY, "known": False, "score": None,
              "weighted_score": None, "constraints": [], "limited_by": [], "remaining_requirements": [],
              "grade": grade, "grade_label": GRADE_LABELS.get(grade),
              "reference_label": f"{GRADE_LABELS.get(grade, '선택 등급')} 목표 · 부위별 필요 평균 대비",
              "reason": "선택 등급의 목표 스펙을 확인해야 합니다.", "status": "unknown",
              "current_score": None, "reference_score": None,
              "substat_current_score": None, "substat_reference_score": None,
              "mainstat_credit": {"stat": item.get("mainstat"), "comparison_stat": None, "current_value": item.get("mainstat_value"),
                                  "reference_value": None, "effective_current": 0, "effective_reference": 0,
                                  "current_score": 0, "reference_score": 0, "included": False},
              "planned_mains": {}, "assumptions": [], "requirements": [], "missing_targets": [],
              "notice": "능력치마다 남은 전체 필요량까지만 인정해 가중합합니다. 필요량을 넘는 초과분은 다른 능력치 부족을 메우지 않으며, 남은 부위의 속도 보충 부담이 높으면 달성도를 더 낮춥니다. 최종 착용 능력치를 확인한 결과는 아닙니다."}

    def unknown(reason, status="unknown"):
        result.update(reason=reason, status=status)
        return result

    if (grade not in GRADE_LABELS or not isinstance(reference, dict) or
            reference.get("official_grade") != grade):
        return unknown("선택 등급의 검증된 목표가 없어 달성도를 계산하지 않습니다.", "missing_rank_targets")
    if "hero" in reference and reference["hero"] != build.get("hero"):
        return unknown("영웅의 목표 자료가 현재 영웅과 일치하지 않습니다.", "missing_rank_targets")
    if set_key(reference.get("set_combination")) != set_key(build.get("set_combination")):
        return unknown("영웅의 목표 자료와 세트 조합이 일치하지 않습니다.", "missing_rank_targets")
    slot, main = item.get("slot"), item.get("mainstat")
    if slot not in SLOTS or main not in RULES["allowed_mainstats"][slot]:
        return unknown("장비 부위와 주옵션을 확인해 주세요.", "invalid_item")
    weights = assessment_weights(build)
    targets = {}
    for stat in STATS:
        weight = weights.get(_substat(stat), 0)
        if not _finite(weight) or weight < 2:
            continue
        value = reference.get("target_values", {}).get(stat)
        target = validated_profile_target(reference, stat, value)
        if (not _finite(target) or target < 0 or target != int(target) or
                stat == "치명확률%" and target > 100 or stat == "치명피해%" and target > 350):
            result["missing_targets"].append(stat)
        else:
            targets[stat] = target
    if result["missing_targets"]:
        return unknown("유효 능력치의 등급별 목표가 부족해 달성도를 계산하지 않습니다.", "missing_rank_targets")
    if not targets:
        return unknown("비교할 유효 능력치 목표가 없습니다.", "missing_rank_targets")
    base = dict(_base_stats(build["hero"]))
    config = settings.get("build_speed_budgets", {}).get(str(build.get("source_row")), {})
    config = config if isinstance(config, dict) else {}
    if "속도" in targets and _finite(config.get("base_speed")) and config["base_speed"] > 0:
        base["속도"] = config["base_speed"]
        result["assumptions"].append("기본 속도는 저장한 사용자 입력을 적용했습니다.")
    missing_base = [stat for stat in targets if not _finite(base.get(stat)) or
                    base[stat] < 0 or stat in STATS[:4] and base[stat] <= 0]
    if missing_base:
        result["missing_base_stats"] = missing_base
        return unknown("목표 계산에 필요한 영웅 기본 능력치가 확인되지 않았습니다.", "missing_base_stats")

    combination = build.get("set_combination", "")
    sets = [canonical_set_name(part.strip()) for part in combination.split("+")]
    if any(name not in SET_NAMES for name in sets) or sum(4 if name in FOUR_PIECE_SETS else 2 for name in sets) != 6:
        return unknown("완성된 6부위 세트 조합을 확인해야 합니다.", "invalid_set_plan")
    set_raw = Counter()
    speed_rate = 0
    for name in sets:
        for stat, value in SET_BONUSES.get(name, {}).items():
            if stat == "속도":
                speed_rate += value / 100
            else:
                set_raw[stat] += value
    set_bonus = {stat: base[stat] * set_raw[_substat(stat)] / 100 if stat in FLAT_STATS else
                 base[stat] * speed_rate if stat == "속도" else set_raw[stat] for stat in targets}
    extras = Counter()
    if "속도" in targets:
        speed_record = base_speed_for(build["hero"])
        exclusive = config.get("exclusive_equipment_speed", speed_record["exclusive_equipment_speed"])
        if "extra_speed" in config and "exclusive_equipment_speed" not in config:
            exclusive = 0
        extra = config.get("extra_speed", 0)
        if not _finite(exclusive) or exclusive < 0 or not _finite(extra) or extra < 0:
            return unknown("전용장비·추가 속도 계획을 확인해야 합니다.", "missing_speed_plan")
        extras["속도"] = exclusive + extra
        if extras["속도"]:
            result["assumptions"].append(f"전용장비·추가 속도 {extras['속도']:g}를 적용했습니다.")

    planned = {fixed_slot: {"stat": stat, "value": MAIN_VALUES[stat]} for fixed_slot, stat in FIXED_MAINS.items()}
    result["planned_mains"] = planned

    def main_totals():
        raw = Counter()
        for plan in planned.values():
            raw[plan["stat"]] += plan["value"]
        return {stat: base[stat] * raw[_substat(stat)] / 100 + raw[stat] if stat in FLAT_STATS else raw[stat]
                for stat in targets}

    def remaining():
        main_bonus = main_totals()
        return {stat: max(0, target - base[stat] - set_bonus[stat] - extras[stat] - main_bonus[stat]) /
                      base[stat] * 100 if stat in FLAT_STATS else
                      max(0, target - base[stat] - set_bonus[stat] - extras[stat] - main_bonus[stat])
                for stat, target in targets.items()}

    original_need = remaining()
    # The observed right-side main chooses the plan's stat. Its value remains a
    # final-use reference; it is never added to current substats in advance.
    if slot in RIGHT_SLOTS:
        planned[slot] = {"stat": main, "value": MAIN_VALUES[main]}
    configured_boots = config.get("boots_speed")
    explicit_boots = _finite(configured_boots) and configured_boots >= 0
    forced_mains = forced_mains or {}
    ties = {}
    for planned_slot in RIGHT_SLOTS:
        if planned_slot in planned:
            continue
        if planned_slot in forced_mains:
            planned[planned_slot] = {"stat": forced_mains[planned_slot], "value": MAIN_VALUES[forced_mains[planned_slot]]}
            continue
        if planned_slot == "신발" and explicit_boots and configured_boots > 0 and "속도" in targets:
            planned[planned_slot] = {"stat": "속도", "value": configured_boots}
            continue
        need = remaining()
        choices = []
        for stat in RULES["allowed_mainstats"][planned_slot]:
            target_stat = stat.removesuffix("%") if stat in ("공격력%", "생명력%", "방어력%") else stat
            if target_stat not in targets or planned_slot == "신발" and stat == "속도" and explicit_boots and configured_boots == 0:
                continue
            equivalent = _equivalent(stat, MAIN_VALUES[stat], base)
            sub = _substat(target_stat)
            reduction = min(need[target_stat], equivalent) * COEFFICIENTS[sub] * weights[sub] / 3
            if reduction > EPSILON:
                # Prefer percentage over flat mains when their useful reduction
                # ties, then retain the canonical allowed-stat order.
                choices.append((reduction, stat not in FLAT_STATS, stat))
        if choices:
            best = max(choices, key=lambda value: value[:2])
            planned[planned_slot] = {"stat": best[2], "value": MAIN_VALUES[best[2]]}
            tied = [choice[2] for choice in choices
                    if choice[1] and abs(choice[0] - best[0]) <= EPSILON]
            if best[1] and len(tied) > 1:
                ties[planned_slot] = tied
    result["assumptions"].extend([
        "주옵 계획은 90레벨 +15 기준이며 현재 우측 주옵을 먼저 고정했습니다.",
        "나머지 우측은 신발·반지·목걸이 순서로 유효 목표의 부족량을 가장 많이 줄이는 주옵을 가정했습니다.",
        "기본·완성 세트·계획 주옵을 뺀 능력치별 필요량을 해당 부옵이 가능한 부위에 균등 배분했습니다.",
        "깡 부옵은 보조 기여로 제외하며, 아티팩트·각인·전투 효과는 추가하지 않았습니다.",
    ])
    if explicit_boots and slot != "신발":
        result["assumptions"].append(f"신발 속도 계획은 사용자 설정 {configured_boots:g}를 적용했습니다.")
    if slot == "신발" and main == "속도" and explicit_boots and configured_boots == 0:
        result["assumptions"].append("현재 속도 주옵 신발을 우선해 비속도 신발 계획 대신 완성 주옵45를 사용했습니다.")

    need, totals = remaining(), main_totals()
    subs = item.get("substats", [])
    if not isinstance(subs, list) or any(not isinstance(row, dict) or not _finite(row.get("value")) or row["value"] < 0 for row in subs):
        return unknown("현재 부옵션 수치를 확인해 주세요.", "invalid_item")
    names = [row.get("stat") for row in subs]
    if (any(not isinstance(stat, str) or stat not in COEFFICIENTS and stat not in FLAT_STATS for stat in names) or
            len(names) != len(set(names)) or any(not _legal_substat(slot, main, stat) for stat in names)):
        return unknown("부옵션 중복과 부위·주옵 제약을 확인해 주세요.", "invalid_item")
    current_raw, reference_raw = 0.0, 0.0
    credited = {}
    for stat, target in targets.items():
        sub, weight = _substat(stat), weights[_substat(stat)]
        eligible = [candidate for candidate in SLOTS if _legal_substat(candidate, planned.get(candidate, {}).get("stat"), sub)]
        required = need[stat]
        if stat not in FLAT_STATS:
            required = math.ceil(required - EPSILON)
        average = required / len(eligible) if eligible else None
        included = slot in eligible and required > EPSILON
        value = next((row["value"] for row in subs if row.get("stat") == sub), 0)
        effective = effective_stat_value(sub, value, item, build)
        # A surplus beyond the stat's whole remaining need (all eligible
        # pieces) is worth nothing and must not hide another stat's shortfall
        # (2026-12-09: 속도 0·생명력 30% 갑옷 scored 188% for 아비게일).
        credited[stat] = min(effective, required) if included else 0
        coefficient = COEFFICIENTS[sub]
        points = credited[stat] * coefficient * weight / 3 if included else 0
        comparison = average * coefficient * weight / 3 if included else 0
        current_raw += points
        reference_raw += comparison
        result["requirements"].append({"stat": stat, "substat": sub, "target": target, "base": base[stat],
            "set_bonus": _shown(set_bonus[stat]), "main_bonus": _shown(totals[stat]), "extra_bonus": _shown(extras[stat]),
            "required_total": _shown(required), "eligible_slots": eligible, "average_required": _shown(average),
            "current_value": value, "effective_current": _shown(effective), "credited_current": _shown(credited[stat]),
            "current_points": _shown(points), "reference_points": _shown(comparison), "included": included,
            "weight": weight, "coefficient": coefficient,
            "source": reference.get("stats", {}).get(stat, {}).get("target_source", "rank_target")})
    result.update(substat_current_score=_shown(current_raw), substat_reference_score=_shown(reference_raw))
    if slot in RIGHT_SLOTS:
        target_stat = main.removesuffix("%") if main in ("공격력%", "생명력%", "방어력%") else main
        main_reference = planned[slot]["value"]
        credit = result["mainstat_credit"]
        credit["reference_value"] = main_reference
        if target_stat in targets and original_need[target_stat] > EPSILON:
            observed = item.get("mainstat_value")
            if not _finite(observed) or observed < 0:
                return unknown("유효 주옵션의 현재 수치를 확인해야 합니다.", "missing_mainstat")
            sub = _substat(target_stat)
            credit["comparison_stat"] = sub
            factor = COEFFICIENTS[sub] * weights[sub] / 3
            # The main and a same-stat substat share one need.
            effective_current = min(max(0, original_need[target_stat] - credited.get(target_stat, 0)),
                                    _equivalent(main, observed, base))
            effective_reference = min(original_need[target_stat], _equivalent(main, main_reference, base))
            if sub == "치명확률%":
                effective_current = effective_stat_value(sub, effective_current, item, build)
                effective_reference = effective_stat_value(sub, effective_reference, item, build)
            main_current, main_comparison = effective_current * factor, effective_reference * factor
            credit.update(included=effective_reference > EPSILON, effective_current=_shown(effective_current),
                          effective_reference=_shown(effective_reference), current_score=_shown(main_current),
                          reference_score=_shown(main_comparison))
            current_raw += main_current
            reference_raw += main_comparison
    result.update(current_score=_shown(current_raw), reference_score=_shown(reference_raw))
    if reference_raw <= EPSILON:
        return unknown("이 부위에 배분할 유효 목표 요구량이 없어 달성도를 계산하지 않습니다.", "no_required_stats")
    weighted_score = current_raw / reference_raw * 100
    score = weighted_score
    # A weak individual line is compensable. Assess the burden actually left
    # on the other eligible pieces, including an unfinished selected main.
    speed_limit = config.get("realistic_substat_speed", 19)
    if not _finite(speed_limit) or not 1 <= speed_limit <= 60:
        speed_limit = 19
    for requirement in result["requirements"]:
        stat = requirement["stat"]
        other_slots = [candidate for candidate in requirement["eligible_slots"] if candidate != slot]
        own_plan = own_current = 0
        target_stat = main.removesuffix("%") if main in ("공격력%", "생명력%", "방어력%") else main
        if target_stat == stat and slot in planned:
            own_plan = planned[slot]["value"]
            own_current = item.get("mainstat_value", 0)
            if not _finite(own_current) or own_current < 0:
                return unknown("현재 주옵션 수치를 확인해야 합니다.", "missing_mainstat")
            if stat in FLAT_STATS and main not in FLAT_STATS:
                own_plan *= base[stat] / 100
                own_current *= base[stat] / 100
        current_sub = requirement["effective_current"] if slot in requirement["eligible_slots"] else 0
        if stat in FLAT_STATS:
            current_sub *= base[stat] / 100
        remaining_raw = (targets[stat] - base[stat] - set_bonus[stat] - extras[stat]
                         - totals[stat] + own_plan - own_current - current_sub)
        remaining = max(0, remaining_raw) / base[stat] * 100 if stat in FLAT_STATS else math.ceil(max(0, remaining_raw) - EPSILON)
        average = remaining / len(other_slots) if other_slots else (0 if remaining <= EPSILON else None)
        rest = {"stat": stat, "substat": requirement["substat"], "remaining_slots": other_slots,
                "required_total": _shown(remaining), "average_required": _shown(average)}
        result["remaining_requirements"].append(rest)
        if stat != "속도" or remaining <= EPSILON:
            continue
        capacity = len(other_slots) * speed_limit
        attainable = capacity / remaining * 100
        high_burden = remaining >= capacity - EPSILON
        applied = high_burden and attainable < weighted_score - EPSILON
        result["constraints"].append({**rest, "kind": "remaining_slots_budget",
            "comparison_limit": speed_limit, "capacity": _shown(capacity),
            "attainment": round(attainable, 1), "high_burden": high_burden, "applied": applied,
            "source": "user_speed_compensation_reference", "official_limit": False,
            "reason": "남은 부위의 필요 평균과 사용자가 정한 속도 보충 비교값을 비교합니다. 게임의 불가능 상한이 아닙니다."})
        if applied:
            score = min(score, attainable)
            result["limited_by"].append("속도")
    result["_main_ties"] = ties
    result.update(known=True, score=round(score, 1), weighted_score=round(weighted_score, 1),
                  status="met" if score >= 100 - EPSILON else "below",
                  reason=("남은 부위의 속도 보충 부담이 높아 대표 달성도를 제한했습니다."
                          if result["limited_by"] else
                          "선택 등급 목표에 필요한 부위별 평균과 현재 유효 수치를 비교했습니다."))
    return result
