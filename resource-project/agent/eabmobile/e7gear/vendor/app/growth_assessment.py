"""Source-bounded, hero-weighted growth comparisons.

100 means reaching this module's explicitly modelled mean reference, not a
success probability or a perfect item. Neither game equipment score nor the
legacy 6.5/0.55 stage heuristic participates in these calculations.
"""
from collections import defaultdict
from functools import lru_cache
import math

from app.contribution import BASE_FIELDS, COEFFICIENTS, critical_chance_context


FRIBBELS = "https://github.com/fribbels/Fribbels-Epic-7-Optimizer/blob/4e2f6a04041ee20dcc2b534be6ff19d3d4876065/app/js/lib/itemSimulator.js"
SPEED_SOURCE = "https://page.onstove.com/epicseven/kr/view/10067869"
PERCENT_STATS = ("공격력%", "생명력%", "방어력%", "효과적중%", "효과저항%")
STATS = tuple(COEFFICIENTS) + tuple(BASE_FIELDS)
REFORGE = {
    "percent": (1, 3, 4, 5, 7, 8),
    "치명확률%": (1, 2, 3, 4, 5, 6),
    "치명피해%": (1, 2, 3, 4, 6, 7),
    "속도": (0, 1, 2, 3, 4, 4),
}
INITIAL_NOTICE = "초기 옵션 생성은 추가 강화와 같은 수치 분포를 따른다는 모형 가정입니다. 공식 초기 생성 확률로 확정하지 않습니다."
POLICY_NOTICE = "분포 평균 비교 운영정책: 현재 수치와 평균적인 남은 성장 모두 평균 참조를 충족하면 진행, 평균은 부족하지만 가능한 상한이 도달하면 시험, 모든 상한이 미달하면 해당 영웅용 일반 강화 중단입니다. 장비 처분·워로드 달성 판정이 아닙니다."


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _uniform(low, high):
    return tuple((value, 1 / (high - low + 1)) for value in range(low, high + 1))


def _probabilities(values):
    total = sum(weight for _, weight in values)
    return tuple((value, weight / total) for value, weight in values)


@lru_cache(maxsize=256)
def _roll_distribution(level, grade, stat):
    """The verified Fribbels table, with official normal 85 speed weights."""
    if stat in PERCENT_STATS:
        return _uniform(4, 8) if level == 85 else _uniform(5, 9)
    if stat == "치명확률%":
        return _uniform(3, 5) if level == 85 else _uniform(3, 6)
    if stat == "치명피해%":
        return _uniform(4, 7) if level == 85 else _uniform(4, 8)
    if stat == "속도":
        if level == 85:
            values = ((2, 33.223), (3, 33.223), (4, 33.223), (5, .332)) if grade == "전설" else ((1, 3.833), (2, 34.843), (3, 34.843), (4, 26.481))
        else:
            values = ((3, .49751), (4, .49751), (5, .00498)) if grade == "전설" else ((2, .08333), (3, .52083), (4, .39583))
        return _probabilities(values)
    flats = {
        (85, "전설"): {"공격력": (33, 46), "방어력": (28, 35), "생명력": (157, 202)},
        (85, "영웅"): {"공격력": (31, 44), "방어력": (26, 33), "생명력": (149, 192)},
        (88, "전설"): {"공격력": (37, 53), "방어력": (32, 40), "생명력": (178, 229)},
        (88, "영웅"): {"공격력": (36, 50), "방어력": (30, 38), "생명력": (169, 218)},
    }
    return _uniform(*flats[(level, grade)][stat])


@lru_cache(maxsize=1024)
def _sum_distribution(level, grade, stat, rolls):
    values = {0: 1.0}
    for _ in range(rolls):
        next_values = defaultdict(float)
        for value, probability in values.items():
            for increment, chance in _roll_distribution(level, grade, stat):
                next_values[value + increment] += probability * chance
        values = next_values
    return tuple(sorted(values.items()))


def _bonus(stat, rolls):
    if stat in PERCENT_STATS:
        return REFORGE["percent"][rolls - 1]
    if stat in REFORGE:
        return REFORGE[stat][rolls - 1]
    return {"공격력": 11, "방어력": 9, "생명력": 56}.get(stat, 0) * rolls


def _legal_stats(item):
    excluded = {item.get("mainstat")}
    if item.get("slot") == "무기":
        excluded.update(("방어력", "방어력%"))
    if item.get("slot") == "갑옷":
        excluded.update(("공격력", "공격력%"))
    return tuple(stat for stat in STATS if stat not in excluded)


def _factors(item, build, weights):
    legal = set(_legal_stats(item))
    # This is a build preference, distinct from physical stat legality.
    speed_excluded = False
    if item.get("slot") == "신발" and item.get("mainstat") != "속도":
        from app.policies import is_speed_priority
        try:
            speed_excluded = is_speed_priority(build)
        except (KeyError, TypeError):
            speed_excluded = False
    crit = critical_chance_context(item, build)
    result = {}
    for stat in STATS:
        # Flat substats remain physically legal roll destinations, but they are
        # supplemental contributions. They cannot raise attainment or occupy a
        # primary reference slot, even when the corresponding % stat is useful.
        if stat in BASE_FIELDS:
            result[stat] = 0.0
            continue
        weight = weights.get(stat, 0)
        factor = weight / 3 if _finite(weight) and weight >= 2 else 0
        if stat not in legal or stat == "속도" and speed_excluded or stat == "치명확률%" and crit["known"] and crit["remaining"] == 0:
            factor = 0
        result[stat] = COEFFICIENTS[stat] * factor
    return result, crit, [], speed_excluded


def _points(stat, value, factors, crit):
    if stat is None:
        return 0.0
    multiplier = factors[stat]
    if multiplier is None:
        return None
    if stat == "치명확률%" and crit["known"]:
        value = min(value, crit["remaining"])
    return value * multiplier


@lru_cache(maxsize=128)
def _reference_allocations(grade, stage):
    native = 3 if grade == "영웅" else 4
    outcomes = {(1,) * native: 1.0}
    for next_stage in range(3, stage + 1, 3):
        updated = defaultdict(float)
        for counts, probability in outcomes.items():
            if grade == "영웅" and next_stage == 12:
                updated[counts + (1,)] += probability
            else:
                for index in range(len(counts)):
                    next_counts = list(counts)
                    next_counts[index] += 1
                    updated[tuple(next_counts)] += probability / len(counts)
        outcomes = updated
    return tuple(outcomes.items())


@lru_cache(maxsize=64)
def _future_allocations(grade, checkpoint):
    visible = 3 if grade == "영웅" and checkpoint < 12 else 4
    outcomes = {(0,) * visible: 1.0}
    for next_stage in range(checkpoint + 3, 16, 3):
        updated = defaultdict(float)
        for counts, probability in outcomes.items():
            if grade == "영웅" and next_stage == 12:
                updated[counts + (1,)] += probability
            else:
                for index in range(len(counts)):
                    next_counts = list(counts)
                    next_counts[index] += 1
                    updated[tuple(next_counts)] += probability / len(counts)
        outcomes = updated
    return tuple(outcomes.items())


def _mean_points(stat, rolls, offset, model, factors, crit, reforged=False):
    if stat is None or factors[stat] == 0:
        return 0.0
    bonus = _bonus(stat, rolls) if reforged else 0
    if stat != "치명확률%" or not crit["known"]:
        mean_gain = sum(value * probability for value, probability in
                        _roll_distribution(model["origin_level"], model["grade"], stat))
        return _points(stat, offset + rolls * mean_gain + bonus, factors, crit)
    return sum(probability * _points(stat, offset + value + bonus, factors, crit)
               for value, probability in _sum_distribution(model["origin_level"], model["grade"], stat, rolls))


def _reference_score(stats, stage, model, factors, crit):
    total = 0.0
    for counts, probability in _reference_allocations(model["grade"], stage):
        total += probability * sum(_mean_points(stat, count, 0, model, factors, crit, model["level"] == 90)
                                   for stat, count in zip(stats, counts))
    return total


def _infer_histories(substats, checkpoint, model, item):
    possible = []
    for counts, _ in _reference_allocations(model["grade"], checkpoint):
        feasible = True
        for stat, count in zip(substats, counts):
            if stat.get("modified") is True:
                from app.modification_assessment import modification_value_range
                ranges = [modification_value_range(item, stat["stat"], [count - 1], grade)
                          for grade in ("greater", "lesser")]
                if not any(value_range and value_range["minimum"] <= stat["value"] <= value_range["maximum"]
                           for value_range in ranges):
                    feasible = False
                    break
                continue
            values = _roll_distribution(model["origin_level"], model["grade"], stat["stat"])
            bonus = _bonus(stat["stat"], count) if model["level"] == 90 else 0
            low = min(value for value, _ in values) * count + bonus
            high = max(value for value, _ in values) * count + bonus
            if not low <= stat["value"] <= high:
                feasible = False
                break
        if feasible:
            possible.append(counts)
    # Saved counts can disambiguate observed totals when they match a valid history.
    reported = [row.get("enhanced_rolls") for row in substats]
    if all(roll is None for roll in reported):
        return possible
    matching = [counts for counts in possible if all(
        roll is None or count - 1 == roll for count, roll in zip(counts, reported))]
    return matching or possible


def _forecast(substats, late, checkpoint, model, factors, crit):
    rows = list(substats)
    if late is not None:
        rows.append({"stat": late, "value": 0})
    mean, low, high = 0.0, math.inf, -math.inf
    for counts, probability in _future_allocations(model["grade"], checkpoint):
        branch_mean, branch_low, branch_high = 0.0, 0.0, 0.0
        for row, count in zip(rows, counts):
            stat, value = row["stat"], row["value"]
            branch_mean += _mean_points(stat, count, value, model, factors, crit)
            distribution = _roll_distribution(model["origin_level"], model["grade"], stat)
            branch_low += _points(stat, value + count * min(v for v, _ in distribution), factors, crit)
            branch_high += _points(stat, value + count * max(v for v, _ in distribution), factors, crit)
        mean += probability * branch_mean
        low = min(low, branch_low)
        high = max(high, branch_high)
    return mean, low, high


def _rounded(value):
    return round(value, 4) if value is not None else None


def _unknown(reason, current=None):
    return {"schema_version": 1, "known": False, "status": "unknown", "reason": reason,
            "current_score": _rounded(current), "stage_reference": None, "final_reference": None,
            "attainment": None, "current_attainment": None, "projected_attainment": None,
            "future_mean_range": None, "future_minimum": None, "future_best": None,
            "references": [], "history_range": None, "sources": [FRIBBELS, SPEED_SOURCE],
            "policy_notice": POLICY_NOTICE, "notice": INITIAL_NOTICE}


def assess_growth(item, build, weights=None):
    """Compare actual substats against explicit, legal reference equipment.

    Normal 85/88 epic/heroic and explicitly normal, reforged 90 +15 are
    supported. A missing family is never silently treated as normal.
    Unknown heroic fourth-stat types form an envelope, not a uniform draw.
    Root-level core, speed, set/main and modification decisions remain separate.
    """
    if weights is None:
        from app.policies import assessment_weights
        weights = assessment_weights(build)
    levels = [item.get(key) for key in ("growth_level", "level") if item.get(key) is not None]
    if not levels or any(not _finite(v) or v != int(v) for v in levels) or len(set(levels)) != 1:
        return _unknown("장비 레벨이 미확인 또는 서로 충돌해 수치 분포를 적용하지 않았습니다.")
    level = int(levels[0])
    grade, family, stage = item.get("grade"), item.get("equipment_family"), item.get("enhancement")
    if family != "normal":
        return _unknown("일반·이계 장비 종류가 미확인이거나 검증된 전체 부옵 분포가 없는 종류입니다.")
    if level not in (85, 88, 90) or grade not in ("전설", "영웅"):
        return _unknown("현재 모형은 일반 85·88 전설/영웅과 출처가 확인된 일반 재련 90만 지원합니다.")
    if not _finite(stage) or stage != int(stage) or not 0 <= stage <= 15:
        return _unknown("강화 단계가 미확인입니다.")
    if level == 90 and stage != 15:
        return _unknown("재련 90은 +15 완성 상태에서만 비교합니다.")
    checkpoint = int(stage) // 3 * 3
    model = {"id": f"normal_{level}_{grade}", "level": level, "origin_level": 85 if level == 90 else level,
             "grade": grade, "family": family}
    substats = item.get("substats", [])
    expected_visible = 3 if grade == "영웅" and checkpoint < 12 else 4
    if len(substats) != expected_visible:
        return _unknown("현재 등급·단계에서 공개되는 부옵이 모두 확인되지 않았습니다.")
    names = [row.get("stat") for row in substats]
    legal = set(_legal_stats(item))
    if len(set(names)) != len(names) or any(name not in legal for name in names):
        return _unknown("주옵 중복·부위 제약·중복 부옵을 확인하세요.")
    if any(not _finite(row.get("value")) or row["value"] <= 0 for row in substats):
        return _unknown("부옵 수치가 미확인입니다.")
    if any(row["value"] != int(row["value"]) for row in substats):
        return _unknown("현재 수치표는 정수 부옵을 모델링합니다. 소수 수치를 임의의 강화 이력으로 맞추지 않습니다.")
    if checkpoint < 15 and any(row.get("modified") is True for row in substats):
        return _unknown("변환 표식과 현재 강화 단계가 맞지 않습니다.")
    if sum(row.get("modified") is True for row in substats) > 1:
        return _unknown("여러 부옵의 변환 표식이 충돌해 원본 강화 배분을 추정하지 않습니다.")
    factors, crit, _, speed_excluded = _factors(item, build, weights)
    current = sum(_points(row["stat"], row["value"], factors, crit) for row in substats)
    pool = [name for name in _legal_stats(item) if factors[name] is not None and factors[name] > 0]
    if not pool:
        return _unknown("이 영웅에 대한 합법적인 유효 부옵 참조가 없습니다.", current)
    histories = _infer_histories(substats, checkpoint, model, item)
    if not histories:
        return _unknown("관측 수치가 이 모형의 가능한 강화 배분과 맞지 않습니다. 종류·레벨·변환 여부를 확정하지 않고 보류합니다.", current)
    unknown_late = grade == "영웅" and checkpoint < 12
    late_choices = [name for name in _legal_stats(item) if name not in names] if unknown_late else [None]
    native = 3 if grade == "영웅" else 4
    forecasts, reference_branches = [], []
    for late in late_choices:
        actual_late = late if unknown_late else names[3] if grade == "영웅" else None
        available = [name for name in pool if name != actual_late]
        available.sort(key=lambda name: (-_mean_points(name, 1, 0, model, factors, crit, level == 90), name))
        representatives = available[:native]
        reference_stats = representatives + [None] * (native - len(representatives))
        if grade == "영웅":
            reference_stats.append(actual_late)
        reference_branches.append({"late": actual_late, "initial_stats": representatives,
                                   "scores": [_reference_score(reference_stats, target, model, factors, crit)
                                              for target in (0, 3, 6, 9, 12, 15)]})
        if level == 90:
            forecasts.append((current, current, current))
        else:
            forecasts.append(_forecast(substats, late, checkpoint, model, factors, crit))
    references = []
    for index, target in enumerate((0, 3, 6, 9, 12, 15)):
        if level == 90 and target != 15:
            references.append({"stage": target, "reference": None, "range": None, "applicable": False})
            continue
        scores = [branch["scores"][index] for branch in reference_branches]
        references.append({"stage": target, "reference": _rounded(max(scores)),
                           "range": [_rounded(min(scores)), _rounded(max(scores))], "applicable": True})
    stage_ref = max(branch["scores"][checkpoint // 3] for branch in reference_branches)
    final_ref = max(branch["scores"][-1] for branch in reference_branches)
    final_ref_low = min(branch["scores"][-1] for branch in reference_branches)
    mean_low = min(value[0] for value in forecasts)
    mean_high = max(value[0] for value in forecasts)
    minimum = min(value[1] for value in forecasts)
    best = max(value[2] for value in forecasts)
    current_attainment = current / stage_ref * 100 if stage_ref > 0 else None
    projected_attainment = mean_low / final_ref * 100 if final_ref > 0 else None
    if current_attainment is None or projected_attainment is None:
        return _unknown("유효 성장 참조가 0이므로 달성도를 만들지 않습니다.", current)
    attainment = min(current_attainment, projected_attainment)
    branch_comparisons = [{"new_stat": branch["late"], "mean": _rounded(forecast[0]),
                           "minimum": _rounded(forecast[1]), "best": _rounded(forecast[2]),
                           "final_reference": _rounded(branch["scores"][-1]),
                           "can_reach_reference": forecast[2] + 1e-9 >= branch["scores"][-1]}
                          for branch, forecast in zip(reference_branches, forecasts)]
    if current + 1e-9 >= stage_ref and mean_low + 1e-9 >= final_ref:
        status, reason = "recommend", "현재 단계와 평균적인 남은 성장 모두 평균 참조를 충족합니다."
    elif any(branch["can_reach_reference"] for branch in branch_comparisons):
        status, reason = "conditional", "평균 참조 미달 또는 미공개 부옵 불확실성이 있으나 유리한 성장 경로는 도달 가능합니다."
    else:
        status, reason = "stop", "이 모형에서 가능한 모든 유리한 성장 경로도 평균 참조에 미달합니다."
    history_range = {row["stat"]: [min(counts[index] - 1 for counts in histories), max(counts[index] - 1 for counts in histories)]
                     for index, row in enumerate(substats)}
    non_useful = [index for index, row in enumerate(substats) if factors[row["stat"]] == 0]
    minimum_non_useful_rolls = min(sum(counts[index] - 1 for index in non_useful) for counts in histories)
    details = [{"stat": row["stat"], "value": row["value"],
                "points": _rounded(_points(row["stat"], row["value"], factors, crit)),
                "point_multiplier": _rounded(factors[row["stat"]])} for row in substats]
    return {"schema_version": 1, "known": True, "status": status, "reason": reason,
            "model": model, "checkpoint": checkpoint, "current_score": _rounded(current),
            "stage_reference": _rounded(stage_ref), "final_reference": _rounded(final_ref),
            "final_reference_range": [_rounded(final_ref_low), _rounded(final_ref)],
            "attainment": _rounded(attainment), "current_attainment": _rounded(current_attainment),
            "projected_attainment": _rounded(projected_attainment),
            "future_mean_range": [_rounded(mean_low), _rounded(mean_high)],
            "future_minimum": _rounded(minimum), "future_best": _rounded(best),
            "future_has_unknown_stat": unknown_late, "references": references,
            "future_branch_comparisons": branch_comparisons,
            "legal_useful_pool": pool, "reference_initial_count": min(native, len(pool)),
            "reference_initial_stats": [branch["initial_stats"] for branch in reference_branches],
            "history_range": history_range, "possible_history_count": len(histories),
            "minimum_non_useful_rolls": minimum_non_useful_rolls,
            "history_values": {row["stat"]: sorted({counts[index] - 1 for counts in histories}) for index, row in enumerate(substats)},
            "stat_scores": details, "selected_main_included": False,
            "speed_preference_excluded": speed_excluded, "sources": [FRIBBELS, SPEED_SOURCE],
            "source_basis": {"85_speed": "공식 일반 72~85 강화 분포", "other_stats": "고정 Fribbels 스냅샷 수치표",
                             "88_speed": "Fribbels 88레벨 강화 분포", "initial_generation": "추가 강화 분포와 동일하다는 모형 가정",
                             "applied_speed": "공식 일반 72~85 강화 분포" if model["origin_level"] == 85 else "Fribbels 88레벨 강화 분포",
                             "flat_growth": "Fribbels 범위 안 정수 균등 모형", "future_stat_type": "종류별 범위만 유지; 생성 확률 미확인"},
            "policy_notice": POLICY_NOTICE,
            "notice": INITIAL_NOTICE + " 주력 유효 부옵만 달성도와 평균 참조에 포함하며 깡 부옵은 보조 기여로 제외합니다. 주옵 수치는 포함하지 않고, 재련 전 장비에 미래 재련 수치를 더하지 않습니다. 가능한 추가 강화 횟수는 이력의 확정값이 아닙니다. 100은 평균 참조 달성이며 100 초과가 가능합니다. 속도·핵심·변환·장비 전체 처분은 별도 조건입니다."}
