"""Opener (선턴잡이) builds: heroes set up above 300 speed to act first.

Director decisions (2026-12-08):

* openers are the registered heroes below plus any build whose speed target
  is at least 300;
* such a hero needs about 20 speed on every piece. The exact average comes
  from the build's speed budget (base speed, speed sets, 45 speed boots); a
  piece may fall up to 2 short of it, since other pieces can make it up;
* boots must have a speed main stat;
* an unfinished piece stays on track while its speed can still reach that
  value with +3 on every remaining enhancement;
* level 85 gear is compared after reforging to 90 at +15 (more speed rolls,
  bigger bonus); level 88 has no reforge and is compared as it is;
* a piece that meets the speed standard is kept for the opener whatever its
  other substats, as long as set and main stat fit. A piece that misses it is
  rejected for that opener only; other heroes still judge it.
"""
from __future__ import annotations

import math

from app.baseline_filter import speed_reforge_bonus

OPENER_HEROES = frozenset({"바니걸 명탐정 모로", "오브", "심해의 눈 후미르", "리안나 루시엘라",
                           "리디카", "불신자 리디카"})
OPENER_TARGET_SPEED = 300
FALLBACK_AVERAGE = 20
TOLERANCE = 2
ASSUMED_GAIN = 3


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def is_opener(build, requirement=None):
    target = (requirement or {}).get("target_speed")
    return build.get("hero") in OPENER_HEROES or (_finite(target) and target >= OPENER_TARGET_SPEED)


def remaining_speed_rolls(item):
    stage, grade = item.get("enhancement"), item.get("grade")
    if not _finite(stage) or grade not in ("전설", "영웅"):
        return 0
    return max(0, 5 - int(stage) // 3 - int(grade == "영웅" and stage < 12))


def assess_opener(item, build, requirement=None, budget=None):
    """Per-piece speed standard of an opener build, or applies=False."""
    if not is_opener(build, requirement):
        return {"applies": False}
    target = (requirement or {}).get("target_speed")
    result = {"applies": True, "hero": build.get("hero"), "target_speed": target if _finite(target) else None,
              "source": "registered" if build.get("hero") in OPENER_HEROES else "target_300"}
    if item.get("slot") == "신발":
        met = item.get("mainstat") == "속도"
        return {**result, "met": met, "basis": "boots_main",
                "reason": "선턴잡이용 속도 주옵 신발" if met else
                "선턴잡이는 속도 주옵 신발만 사용합니다."}
    average = (budget or {}).get("average_required") if (budget or {}).get("known") else None
    average = average if _finite(average) else FALLBACK_AVERAGE
    minimum = round(average - TOLERANCE, 1)
    speed = next((sub.get("value") for sub in item.get("substats", []) if sub.get("stat") == "속도"), None)
    result.update(basis="substat", required_average=round(average, 1), minimum=minimum)
    if not _finite(speed):
        return {**result, "met": False, "current": None, "projected": None,
                "reason": f"선턴잡이 속도 기준 미달: 속도 부옵 없음 (부위 기준 {minimum:g})"}
    remaining = remaining_speed_rolls(item)
    # Level 85 gear is used after its +15 reforge; every remaining roll on
    # speed also raises that bonus.
    bonus = speed_reforge_bonus(item, remaining)
    projected = speed + remaining * ASSUMED_GAIN + bonus
    met = projected + 1e-9 >= minimum
    stage = item.get("enhancement")
    reforge = f" + 재련 {bonus:g}" if bonus else ""
    if stage == 15:
        value = f"재련 후 속도 {projected:g}" if bonus else f"속도 {speed:g}"
        reason = (f"선턴잡이용 {value} (부위 기준 {minimum:g})" if met else
                  f"선턴잡이 속도 기준 미달: {value} < 부위 기준 {minimum:g}")
    elif met:
        reason = f"선턴잡이용 속도 경로: 현재 {speed:g}, 남은 {remaining}회 매번 +{ASSUMED_GAIN}{reforge} 시 {projected:g} (부위 기준 {minimum:g})"
    else:
        reason = f"선턴잡이 속도 기준 미달: 현재 {speed:g}, 남은 {remaining}회 매번 +{ASSUMED_GAIN}{reforge}여도 {projected:g} < 부위 기준 {minimum:g}"
    return {**result, "met": met, "current": speed, "projected": projected, "reforge_bonus": bonus,
            "remaining_rolls": remaining, "reason": reason}
