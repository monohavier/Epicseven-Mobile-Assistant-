"""Deterministic current main stats for supported equipment levels.

Keep the fractional value used by the game (for example, an 85-level +9
percentage main is 33.6 although the equipment screen shows 34).  The formula
uses the original enhancement observations, not a linear interpolation between
+0 and +15.  A reforged level-90 item exists at +15 only.

Flat mains vary within the broad OCR tier ranges, so those ranges must not be
used to infer unverified equipment levels.  Otherworld equipment and special
reward variants are deliberately left to their observed values by the caller.
"""
from copy import deepcopy

from app.reforge_assessment import MAIN_SOURCE, MAIN_VALUES_85, MAIN_VALUES_90, REFORGE_SOURCE


ENHANCEMENT_SOURCE = "https://www.reddit.com/r/EpicSeven/comments/bfyoxk/gear_enhancement_multipliers/"
FRACTIONAL_SOURCE = "https://www.reddit.com/r/EpicSeven/comments/h16f53/"
MAINSTAT_VALUE_NOTICE = "일반 85·88레벨은 강화 단계별 주옵 원값, 재련 90레벨은 +15 값만 제공합니다. 화면 표시·평가 입력에는 원값을 올림한 게임 표기 정수를 사용합니다. 미지원 레벨과 이계·특수 장비는 인식된 원본 수치를 보존합니다."
# Multipliers of the +0 value, stored as integer hundredths.  +15 is 5x.
ENHANCEMENT_FACTORS = (100, 120, 140, 160, 180, 200, 220, 240,
                       260, 280, 300, 330, 360, 390, 425, 500)
MAIN_VALUES_88 = {**MAIN_VALUES_90, "공격력": 515, "생명력": 2765}
_COMPLETED_VALUES = {85: MAIN_VALUES_85, 88: MAIN_VALUES_88, 90: MAIN_VALUES_90}
_VALUES = {
    str(level): {
        stat: [round(value * factor / 500, 4) if level != 90 or stage == 15 else None
               for stage, factor in enumerate(ENHANCEMENT_FACTORS)]
        for stat, value in completed.items()
    }
    for level, completed in _COMPLETED_VALUES.items()
}


def mainstat_values():
    """Return fresh JSON tables: level -> stat -> values indexed by +0..+15."""
    return deepcopy(_VALUES)


def mainstat_value(level, stat, enhancement):
    """Return a known raw main value; invalid or unsupported inputs stay unknown."""
    if (isinstance(level, bool) or not isinstance(level, (int, float)) or
            isinstance(enhancement, bool) or not isinstance(enhancement, (int, float)) or
            level not in _COMPLETED_VALUES or not 0 <= enhancement <= 15 or
            enhancement != int(enhancement) or not isinstance(stat, str)):
        return None
    return _VALUES.get(str(int(level)), {}).get(stat, [None] * 16)[int(enhancement)]


def mainstat_value_sources():
    return {"completed_values": MAIN_SOURCE,
            "reforged_values": REFORGE_SOURCE,
            "enhancement_multipliers": ENHANCEMENT_SOURCE,
            "fractional_values": FRACTIONAL_SOURCE}
