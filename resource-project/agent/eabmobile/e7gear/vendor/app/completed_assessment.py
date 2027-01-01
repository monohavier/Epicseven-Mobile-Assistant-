"""Observed +15 performance against an explicitly named final-use benchmark.

The reference is ordinary reforged level-90 equipment, not an inference about
the supplied item's level, family, grade or roll history. Current points use
only the observed substats. Roll-history validation stays a separate diagnostic
and cannot invalidate an otherwise calculable current comparison.
"""
from app.growth_assessment import (
    FRIBBELS, SPEED_SOURCE, _factors, _finite, _legal_stats, _mean_points,
    _points, _reference_score, _rounded,
)


def assess_completed(item, build, weights=None, growth=None):
    """Reuse the existing legal useful-stat mean for a completed item.

    Every completed item uses the named epic benchmark by policy; the actual
    grade and other metadata are untouched.
    Decimal or history-incompatible observed values remain valid current values.
    """
    if weights is None:
        from app.policies import assessment_weights
        weights = assessment_weights(build)
    actual_grade = item.get("grade")
    grade = "전설"
    model = {"id": f"normal_90_{grade}", "level": 90, "origin_level": 85,
             "grade": grade, "family": "normal"}
    label = f"일반 재련90 {grade} +15 유효 부옵 분포평균"
    benchmark = {**model, "label": label, "grade_is_reference_default": True,
                 "policy": "모든 +15 장비에 공통 전설 최종 활용 참조 적용",
                 "actual_grade_known": actual_grade in ("전설", "영웅")}
    history = {"known": bool(growth and growth.get("known")),
               "reason": growth.get("reason") if growth else "강화 이력은 현재 성능 비교와 별도로 확인합니다."}
    if history["known"]:
        history.update(possible_history_count=growth.get("possible_history_count"),
                       history_range=growth.get("history_range"))
    result = {"schema_version": 1, "applicable": item.get("enhancement") == 15,
              "known": False, "current_known": False, "current_score": None,
              "attainment": None, "status": "unknown", "final_reference": None,
              "reference_type": "completed_normal90_distribution_mean",
              "reference_label": label, "benchmark": benchmark,
              "actual_metadata": {key: item.get(key) for key in
                                  ("level", "growth_level", "grade", "equipment_family")},
              "history_validation": history, "stat_scores": [],
              "selected_main_included": False, "future_points_applied": False,
              "sources": [FRIBBELS, SPEED_SOURCE],
              "notice": "현재 입력된 주력 유효 부옵만 공통 최종 활용 기준과 비교하며 깡 부옵은 보조 기여로 제외합니다. 모든 +15 장비에 일반 재련90 전설 분포평균을 공통 비교 기준으로 사용하며 실제 장비 종류·레벨·등급의 추정값이 아닙니다. 재련 예정 수치·주옵은 현재 유효 부옵점수에 더하지 않습니다."}

    def unknown(reason):
        result["reason"] = reason
        return result

    if not result["applicable"]:
        return unknown("+15 완성 장비의 현재 성능 비교입니다.")
    substats = item.get("substats", [])
    if len(substats) != 4:
        return unknown("완성 장비의 현재 부옵 네 개를 확인해야 합니다.")
    names = [row.get("stat") for row in substats]
    legal = set(_legal_stats(item))
    if len(set(names)) != len(names) or any(name not in legal for name in names):
        return unknown("주옵 중복·부위 제약·중복 부옵을 확인하세요.")
    if any(not _finite(row.get("value")) or row["value"] <= 0 for row in substats):
        return unknown("부옵 수치가 미확인입니다.")
    factors, crit, _, speed_excluded = _factors(item, build, weights)
    result["stat_scores"] = [{"stat": row["stat"], "value": row["value"],
                              "points": _rounded(_points(row["stat"], row["value"], factors, crit)),
                              "point_multiplier": _rounded(factors[row["stat"]])}
                             for row in substats]
    result["speed_preference_excluded"] = speed_excluded
    current = sum(_points(row["stat"], row["value"], factors, crit) for row in substats)
    result.update(current_known=True, current_score=_rounded(current))
    pool = [name for name in _legal_stats(item) if factors[name] is not None and factors[name] > 0]
    result["legal_useful_pool"] = pool
    if not pool:
        return unknown("이 영웅에 대한 합법적인 유효 부옵 참조가 없습니다.")
    native = 4
    available = list(pool)
    available.sort(key=lambda name: (-_mean_points(name, 1, 0, model, factors, crit, True), name))
    representatives = available[:native]
    reference_stats = representatives + [None] * (native - len(representatives))
    reference = _reference_score(reference_stats, 15, model, factors, crit)
    if reference <= 0:
        return unknown("유효 완성 참조가 0이므로 달성도를 만들지 않습니다.")
    attained = current / reference * 100
    meets = current + 1e-9 >= reference
    result.update(known=True, attainment=_rounded(attained),
                  final_reference=_rounded(reference),
                  reference_initial_count=min(native, len(pool)),
                  reference_initial_stats=representatives,
                  status="recommend" if meets else "below_reference",
                  reason="현재 유효 부옵이 공통 최종 활용 분포평균을 충족합니다." if meets else
                         "현재 유효 부옵이 공통 최종 활용 분포평균에 미달합니다.")
    return result
