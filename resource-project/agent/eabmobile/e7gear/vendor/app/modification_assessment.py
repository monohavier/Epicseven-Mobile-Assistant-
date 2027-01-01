"""Conditional one-line modification advice, never part of current points.

Additional enhancement counts exclude the initial stat generation. Numeric
modification ranges are a dated Fribbels reference, not a promise of a gem the
user owns. Unknown modification history and unsupported growth models remain
unknown. The module does not decide whether to sell or enhance an item.
"""
from copy import deepcopy
from itertools import product
import math

from app.contribution import BASE_FIELDS, COEFFICIENTS, effective_stat_value, hero_contribution
from app.policies import assessment_weights, critical_requirements


FRIBBELS_SNAPSHOT = "https://github.com/fribbels/Fribbels-Epic-7-Optimizer/blob/4e2f6a04041ee20dcc2b534be6ff19d3d4876065/app/js/lib/"
FRIBBELS_CONSTANTS_SOURCE = FRIBBELS_SNAPSHOT + "constants.js"
FRIBBELS_ROLL_SOURCE = FRIBBELS_SNAPSHOT + "itemSimulator.js"
FRIBBELS_RULE_SOURCE = FRIBBELS_SNAPSHOT + "modificationFilter.js"
OFFICIAL_GROWTH_SOURCE = "https://page.onstove.com/epicseven/kr/view/10067869"
REFERENCE_DATE = "2026-10-13"
PERCENT_STATS = ("공격력%", "생명력%", "방어력%", "효과적중%", "효과저항%")
ALL_STATS = (*COEFFICIENTS, *BASE_FIELDS)

# Array indexes are additional enhancements 0..5, whereas Fribbels rolls is 1..6.
# Reproduced from the locally inspected original constants.js, both gem grades.
_MOD_RANGES = {
    "reforged": {
        "greater": {
            "속도": ((2, 4), (4, 6), (6, 8), (8, 11), (10, 13), (11, 14)),
            "생명력": ((214, 259), (347, 448), (490, 590), (602, 685), (715, 858), (897, 995)),
            "방어력": ((37, 44), (50, 79), (78, 103), (96, 116), (118, 142), (148, 165)),
            "공격력": ((44, 58), (72, 99), (101, 134), (123, 153), (149, 184), (194, 217)),
            "치명확률%": ((3, 5), (5, 8), (8, 11), (11, 14), (14, 16), (16, 18)),
            "치명피해%": ((5, 8), (8, 11), (11, 15), (15, 19), (19, 22), (21, 24)),
            "percent": ((5, 9), (10, 14), (14, 18), (18, 22), (22, 25), (24, 27)),
        },
        "lesser": {
            "속도": ((2, 3), (3, 5), (5, 7), (7, 9), (9, 11), (10, 12)),
            "생명력": ((190, 228), (312, 397), (442, 527), (545, 616), (650, 771), (813, 896)),
            "방어력": ((33, 39), (45, 70), (70, 92), (87, 104), (107, 127), (134, 148)),
            "공격력": ((39, 51), (64, 87), (91, 119), (111, 137), (135, 165), (175, 194)),
            "치명확률%": ((3, 4), (4, 6), (6, 8), (8, 11), (11, 13), (13, 15)),
            "치명피해%": ((4, 5), (6, 8), (9, 12), (13, 16), (17, 19), (19, 21)),
            "percent": ((4, 6), (8, 11), (12, 15), (16, 19), (20, 22), (22, 24)),
        },
    },
    "unreforged": {
        "greater": {
            "속도": ((2, 4), (3, 5), (4, 6), (5, 8), (6, 9), (7, 10)),
            "생명력": ((158, 203), (235, 336), (322, 422), (378, 461), (435, 578), (561, 659)),
            "방어력": ((28, 35), (32, 61), (51, 76), (60, 80), (73, 97), (94, 111)),
            "공격력": ((33, 47), (50, 77), (68, 101), (79, 109), (94, 129), (128, 151)),
            "치명확률%": ((2, 4), (3, 6), (5, 8), (7, 10), (9, 11), (10, 12)),
            "치명피해%": ((4, 7), (6, 9), (8, 12), (11, 15), (13, 16), (14, 17)),
            "percent": ((4, 8), (7, 11), (10, 14), (13, 17), (15, 18), (16, 19)),
        },
        "lesser": {
            "속도": ((2, 3), (2, 4), (3, 5), (4, 6), (5, 7), (6, 8)),
            "생명력": ((134, 172), (200, 285), (274, 359), (321, 392), (370, 491), (477, 560)),
            "방어력": ((24, 30), (27, 52), (43, 65), (51, 68), (62, 82), (80, 94)),
            "공격력": ((28, 40), (42, 65), (58, 86), (67, 93), (80, 110), (109, 128)),
            "치명확률%": ((2, 3), (2, 4), (3, 5), (4, 7), (6, 8), (7, 9)),
            "치명피해%": ((3, 4), (4, 6), (6, 9), (9, 12), (11, 13), (12, 14)),
            "percent": ((3, 5), (5, 8), (8, 11), (11, 14), (13, 15), (14, 16)),
        },
    },
}

_REFORGE_PERCENT = (1, 3, 4, 5, 7, 8)
_REFORGE_DAMAGE = (1, 2, 3, 4, 6, 7)
_REFORGE_SPEED = (0, 1, 2, 3, 4, 4)


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _stage(item):
    value = item.get("enhancement")
    return int(value) if _finite(value) and value == int(value) and value in (0, 3, 6, 9, 12, 15) else None


def _known_level(item):
    level, growth = item.get("level"), item.get("growth_level")
    if level is not None and growth is not None and level != growth:
        return None
    value = growth if growth is not None else level
    return int(value) if _finite(value) and value == int(value) else None


def _available_enhancements(item, index=None):
    stage = _stage(item)
    grade = item.get("grade")
    if stage is None or grade not in ("전설", "영웅"):
        return None
    used = stage // 3 - int(grade == "영웅" and stage >= 12)
    if grade == "영웅" and index == 3 and stage >= 12:
        return int(stage == 15)
    return used


def _efficiency(possible):
    if not possible or min(possible) <= 1 < max(possible):
        return "uncertain"
    return "preferred" if max(possible) <= 1 else "low_efficiency"


def _roll_ranges(item, stat):
    """Verified reference subsets; unknown initial distributions stay absent.

    Initial heroic speed generation is deliberately not equated with the 1..4
    enhancement distribution. Otherworld initial generation also lacks a
    verified local table, so explicit counts are accepted but not reverse-fit.
    """
    level, family, grade = _known_level(item), item.get("equipment_family"), item.get("grade")
    if family != "normal" or level not in (85, 88, 90) or grade not in ("전설", "영웅"):
        return None
    tier = 85 if level == 90 else level
    if stat in PERCENT_STATS:
        return ((4, 8), (4, 8)) if tier == 85 else ((5, 9), (5, 9))
    if stat == "치명확률%":
        return ((3, 5), (3, 5)) if tier == 85 else ((3, 6), (3, 6))
    if stat == "치명피해%":
        return ((4, 7), (4, 7)) if tier == 85 else ((4, 8), (4, 8))
    if stat == "속도":
        if grade == "영웅":
            return None
        # Rare +5 is possible, and must not be removed as a supposed OCR error.
        return ((2, 5), (2, 5)) if tier == 85 else ((3, 5), (3, 5))
    flats = {
        (85, "전설"): {"공격력": (33, 46), "방어력": (28, 35), "생명력": (157, 202)},
        (85, "영웅"): {"공격력": (31, 44), "방어력": (26, 33), "생명력": (149, 192)},
        (88, "전설"): {"공격력": (37, 53), "방어력": (32, 40), "생명력": (178, 229)},
        (88, "영웅"): {"공격력": (36, 50), "방어력": (30, 38), "생명력": (169, 218)},
    }
    pair = flats.get((tier, grade), {}).get(stat)
    return (pair, pair) if pair else None


def _reforge_gain(stat, additional):
    if stat in PERCENT_STATS:
        return _REFORGE_PERCENT[additional]
    if stat == "치명확률%":
        return additional + 1
    if stat == "치명피해%":
        return _REFORGE_DAMAGE[additional]
    if stat == "속도":
        return _REFORGE_SPEED[additional]
    return {"공격력": 11, "방어력": 9, "생명력": 56}.get(stat, 0) * (additional + 1)


def infer_enhanced_rolls(item, substat, index=None):
    """Return possible additional counts, without selecting a guessed count."""
    result = {"known": False, "possible": [], "minimum": None, "maximum": None,
              "efficiency": "uncertain", "source": None, "status": "unknown",
              "notice": "최초 수치와 강화 이력을 확인하지 못해 추가 강화 횟수를 확정하지 않습니다."}
    cap = _available_enhancements(item, index)
    explicit = substat.get("enhanced_rolls")
    if explicit is not None:
        if (not isinstance(explicit, int) or isinstance(explicit, bool) or not 0 <= explicit <= 5 or
                cap is not None and explicit > cap):
            result.update(status="invalid_explicit", notice="입력한 추가 강화 횟수가 현재 단계와 맞지 않습니다.")
            return result
        possible, source, status = [explicit], "사용자 명시 추가 강화 횟수", "explicit"
    elif substat.get("modified") is True:
        result.update(status="modified_value", notice="이미 변환된 수치로 원래 강화 횟수를 역산하지 않습니다.")
        return result
    else:
        ranges = _roll_ranges(item, substat.get("stat"))
        value = substat.get("value")
        if cap is None or ranges is None or not _finite(value) or value <= 0:
            return result
        (initial_min, initial_max), (gain_min, gain_max) = ranges
        reforged = _known_level(item) == 90
        possible = []
        for additional in range(min(5, cap) + 1):
            bonus = _reforge_gain(substat["stat"], additional) if reforged else 0
            if initial_min + additional * gain_min + bonus <= value <= initial_max + additional * gain_max + bonus:
                possible.append(additional)
        source, status = FRIBBELS_ROLL_SOURCE, "inferred" if possible else "incompatible_value"
    result.update(known=bool(possible), possible=possible, minimum=min(possible) if possible else None,
                  maximum=max(possible) if possible else None, efficiency=_efficiency(possible),
                  source=source, status=status,
                  notice="초기 발생을 제외한 추가 강화 횟수입니다. 수치만으로 가능한 횟수 범위를 보존합니다.")
    return result


def _modification_history(item):
    flags = [i for i, row in enumerate(item.get("substats", [])) if row.get("modified") is True]
    stated = item.get("modification_state", "unknown")
    if stated not in ("unmodified", "modified", "unknown") or len(flags) > 1:
        return {"state": "unknown", "known": False, "index": None, "conflict": True}
    if flags:
        return {"state": "modified", "known": stated != "unmodified", "index": flags[0],
                "conflict": stated == "unmodified"}
    rows = item.get("substats", [])
    if len(rows) == 4 and all(row.get("modified") is False for row in rows):
        return {"state": "unmodified", "known": stated != "modified", "index": None,
                "conflict": stated == "modified"}
    return {"state": stated, "known": stated == "unmodified", "index": None, "conflict": False}


def _weight(stat, weights):
    value = weights.get(stat + "%" if stat in BASE_FIELDS else stat, 0)
    return value if _finite(value) else 0


def _legal_targets(item, build, weights, index):
    other = {s.get("stat") for i, s in enumerate(item.get("substats", [])) if i != index}
    forbidden = {item.get("mainstat"), *other}
    forbidden.update({"무기": {"방어력", "방어력%"}, "갑옷": {"공격력", "공격력%"}}.get(item.get("slot"), ()))
    return [stat for stat in COEFFICIENTS if stat not in forbidden and _weight(stat, weights) >= 2 and
            effective_stat_value(stat, 1, item, build) != 0]


def _prune_rolls(item, rolls):
    """Constrain natural counts by the item's total enhancement budget."""
    cap = _available_enhancements(item)
    if cap is None or len(rolls) not in (3, 4) or not all(r["possible"] for r in rolls):
        return rolls
    feasible = [values for values in product(*(r["possible"] for r in rolls)) if sum(values) == cap]
    result = deepcopy(rolls)
    for index, row in enumerate(result):
        possible = sorted({values[index] for values in feasible})
        row.update(known=bool(possible), possible=possible, minimum=min(possible) if possible else None,
                   maximum=max(possible) if possible else None, efficiency=_efficiency(possible))
        if not feasible:
            row.update(status="incompatible_total", notice="옵션별 수치와 장비 전체 강화 횟수를 동시에 만족하는 이력이 없습니다.")
    return result


def modification_value_range(item, stat, possible_rolls, gem_grade="greater"):
    """Actual current-level reference only; no guessed 85->90 reforge here."""
    gem_grade = {"상급": "greater", "하급": "lesser", "전설": "legendary"}.get(gem_grade, gem_grade)
    level = _known_level(item)
    if (item.get("equipment_family") != "normal" or level not in (85, 88, 90) or
            item.get("grade") not in ("전설", "영웅") or gem_grade not in ("lesser", "greater") or
            not possible_rolls or any(not isinstance(r, int) or isinstance(r, bool) or not 0 <= r <= 5 for r in possible_rolls)):
        return None
    table = _MOD_RANGES["reforged" if level == 90 else "unreforged"][gem_grade]
    values = table.get("percent" if stat in PERCENT_STATS else stat)
    if values is None:
        return None
    return {"minimum": min(values[r][0] for r in possible_rolls),
            "maximum": max(values[r][1] for r in possible_rolls), "gem_grade": gem_grade,
            "level": level, "enhanced_rolls": list(possible_rolls), "source": FRIBBELS_CONSTANTS_SOURCE,
            "reference_date": REFERENCE_DATE, "official": False,
            "notice": "Fribbels의 현재 레벨 변환 참고범위입니다. 변환석 보유와 최고값 획득을 보장하지 않습니다."}


def assess_modification(item, build, weights=None, contribution=None, gem_grade="greater"):
    """Describe one bad line; do not award future points or recommend upgrades."""
    weights = assessment_weights(build) if weights is None else dict(weights)
    current = hero_contribution(item, build, weights) if contribution is None else contribution
    subs = item.get("substats", [])
    useful = sum(s.get("stat") not in BASE_FIELDS and _weight(s.get("stat"), weights) >= 2 and
                 _finite(s.get("value")) and effective_stat_value(s.get("stat"), s["value"], item, build) > 0 for s in subs)
    history = _modification_history(item)
    rolls = _prune_rolls(item, [infer_enhanced_rolls(item, row, i) for i, row in enumerate(subs)])
    critical = critical_requirements(item, build)
    result = {"schema_version": 1, "candidate": False, "general_candidate": False,
              "useful_substats": useful, "required_useful_substats": 3,
              "modification_history": history, "roll_assessments": rolls, "candidates": [],
              "current_recommendation_score": current.get("recommendation_score"),
              "current_substat_score": current.get("substat_score"),
              "future_points_applied": False, "can_modify_now": _stage(item) == 15,
              "core_missing_now": critical["missing"], "core_filled_now": False,
              "status": "not_candidate", "source": FRIBBELS_RULE_SOURCE,
              "notice": "변환 계획은 현재 점수와 분리합니다. 일반 후보는 현재 유효 부옵 3개 이상이며 속도 장비는 별도 평가합니다."}
    if len(subs) != 4 or useful < 3 or history["conflict"]:
        if useful < 3:
            result["notice"] = "현재 유효 부옵이 3개 미만입니다. 변환으로 3개가 된다는 가정만으로 일반 강화를 권하지 않습니다. 속도·특화 사용처는 별도 확인합니다."
        if history["conflict"]:
            result.update(status="history_conflict", notice="이미 변환한 옵션에 대한 입력이 서로 맞지 않습니다.")
        return result
    for index, row in enumerate(subs):
        if (row.get("stat") not in BASE_FIELDS and _weight(row.get("stat"), weights) >= 2 and _finite(row.get("value")) and
                effective_stat_value(row.get("stat"), row["value"], item, build) > 0):
            continue
        if history["index"] is not None and index != history["index"]:
            continue
        for target in _legal_targets(item, build, weights, index):
            roll = rolls[index]
            known_history = history["known"] and (history["state"] == "unmodified" or history["index"] == index)
            can_estimate = _stage(item) == 15 and known_history and roll["known"]
            value_range = modification_value_range(item, target, roll["possible"], gem_grade) if can_estimate else None
            score_range = None
            if value_range:
                points = []
                for value in (value_range["minimum"], value_range["maximum"]):
                    possible = deepcopy(item)
                    possible["substats"][index] = {**row, "stat": target, "value": value, "modified": True}
                    points.append(hero_contribution(possible, build, weights).get("recommendation_score"))
                if all(point is not None for point in points):
                    score_range = {"minimum": min(points), "maximum": max(points), "label": "변환 후 영웅 추천점수 참고범위"}
            conditions = []
            if not known_history:
                conditions.append("이미 변환한 옵션과 변경할 수 있는 줄 확인 필요")
            if not roll["known"] or roll["efficiency"] == "uncertain":
                conditions.append("추가 강화 0~1회인지 2회 이상인지 확인 필요")
            if _stage(item) != 15:
                conditions.append("+15 완성 후 변환 가능")
            if value_range is None:
                conditions.append("변환 수치 범위 미확인")
            if roll["efficiency"] == "low_efficiency":
                conditions.append("추가 강화 2회 이상 · 변환 손실과 다른 유효 옵션의 품질 비교")
            result["candidates"].append({"source_index": index, "source_stat": row["stat"],
                                         "target_stat": target, "enhanced_rolls": roll["possible"],
                                         "efficiency": roll["efficiency"], "conditional": bool(conditions),
                                         "conditions": conditions, "target_fills_missing_core": target in critical["missing"],
                                         "core_filled_now": False, "value_range": value_range,
                                         "potential_modded_score_range": score_range, "future_points_applied": False})
    result["candidate"] = result["general_candidate"] = bool(result["candidates"])
    if result["candidate"]:
        result["status"] = "conditional" if all(c["conditional"] for c in result["candidates"]) else "reference_candidate"
    return result
