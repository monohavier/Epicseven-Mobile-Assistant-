"""Named normal growth reference when only the actual equipment family is unknown.

This comparison does not establish the item's origin or authorize an automatic
growth recommendation/rejection. Level, grade and current values must already
be known; explicitly otherworld equipment never receives the normal fallback.
"""
from copy import deepcopy

from app.growth_assessment import _finite, assess_growth


def assess_growth_reference(item, build, weights=None):
    """Return a normal reference for a supported unfinished item, or no fallback."""
    stage = item.get("enhancement")
    levels = [item.get(key) for key in ("growth_level", "level") if item.get(key) is not None]
    if (item.get("equipment_family") is not None or item.get("grade") not in ("전설", "영웅") or
            not _finite(stage) or stage != int(stage) or not 0 <= stage < 15 or
            not levels or any(not _finite(value) or value != int(value) for value in levels) or
            len(set(levels)) != 1 or levels[0] not in (85, 88)):
        return None
    level, grade = int(levels[0]), item["grade"]
    reference_item = deepcopy(item)
    reference_item["equipment_family"] = "normal"
    result = assess_growth(reference_item, build, weights)
    label = f"일반{level} {grade} 기준 참고 성장"
    result.update(reference_only=True,
                  reference_type="growth_reference_distribution_mean",
                  reference_label=label,
                  actual_metadata={key: item.get(key) for key in
                                   ("level", "growth_level", "grade", "equipment_family")},
                  model_assumption={"equipment_family": "normal", "level": level, "grade": grade},
                  action_limit="conditional",
                  actual_equipment_family_confirmed=False)
    result["notice"] = (label + "을 별도 비교 기준으로 사용합니다. 실제 장비 종류를 일반으로 확정한 값이 아닙니다. "
                        "종류 미확인 상태에서는 이 참고 모델만으로 강화 추천이나 강화 중단을 확정하지 않습니다. " +
                        result.get("notice", ""))
    return result
