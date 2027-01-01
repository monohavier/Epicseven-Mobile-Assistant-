"""Common floor for unenhanced gear that hero verdicts would keep.

Hero-specific judging keeps any +0 item that some build could still grow
into. That keeps most of the inventory, so an unenhanced item must also
clear a role-based useful-substat floor (agreed with the user, 2026-12-07):

* useful substats are counted per role group, and the better group decides:
  dealers use attack%, crit chance, crit damage, speed and health%;
  supports and tanks use health%, effectiveness, effect resistance, speed and
  defense%;
* a crit set does not count effectiveness, a hit set does not count crit
  chance or crit damage;
* legendary needs 3 useful substats, heroic 3 (all of its substats);
* the useful values divided by one roll (6 for %-stats, crit chance 4,
  crit damage 5.5, speed 3) must add up to at least 2.5.

The two fixed role groups miss cross-role builds (attack% with
effectiveness, crit stats on a hit set), so the floor never overrides a hero
verdict that recommends enhancing the item, and it leaves speed-main boots
alone (2026-12-08). Items with a speed substat are never auto-checked anyway,
so the floor leaves them to the hero verdict. Enhanced items keep their hero
verdict.
"""
from __future__ import annotations

ROLL_UNITS = {"공격력%": 6, "생명력%": 6, "방어력%": 6, "효과적중%": 6, "효과저항%": 6,
              "치명확률%": 4, "치명피해%": 5.5, "속도": 3}
ROLE_GROUPS = {"딜러": frozenset({"공격력%", "치명확률%", "치명피해%", "속도", "생명력%"}),
               "서포터·탱커": frozenset({"생명력%", "효과적중%", "효과저항%", "속도", "방어력%"})}
SET_EXCLUSIONS = {"치명": frozenset({"효과적중%"}), "적중": frozenset({"치명확률%", "치명피해%"})}
REQUIRED_USEFUL = {"전설": 3, "영웅": 3}
MIN_ROLL_SUM = 2.5
# 2026-12-08 director decision: gear enhanced for speed alone must reach this
# speed by +9 (+9..+11) to stay out of the auto check. +0 speed 2 stays
# protected because a +4 roll can still make it 6.
SPEED_MINIMUM_BY_CHECKPOINT = {9: 10}
# 2026-12-08 director decision: a speed substat above 19 keeps the item in
# any slot, whatever its main stat (flat mains included). A level 85 +15 item
# is judged by its speed after reforging to 90; level 88 has no reforge and
# is judged as it is.
HIGH_SPEED_KEEP = 20
# Reforge speed bonus by the number of speed enhancements (0..5), the same
# table as app.growth_assessment.REFORGE["속도"].
REFORGE_SPEED_BONUS = (0, 1, 2, 3, 4, 4)


def substat_speed(item):
    value = next((entry.get("value") for entry in item.get("substats") or ()
                  if isinstance(entry, dict) and entry.get("stat") == "속도"), None)
    return value if type(value) in (int, float) else None


def speed_reforge_bonus(item, extra_rolls=0):
    """Speed the 85 → 90 reforge adds, after ``extra_rolls`` more speed rolls.

    Level 88 and other levels have no reforge. Without a recorded enhancement
    count, the count is estimated from the value at about 3 speed per
    occurrence, never more than the enhancements so far.
    """
    speed = substat_speed(item)
    # Otherworld gear is reforged like normal gear (2026-12-08).
    if speed is None or (item.get("growth_level") or item.get("level")) != 85:
        return 0
    rolls = item.get("speed_rolls")
    if type(rolls) is not int or not 0 <= rolls <= 5:
        stage = item.get("enhancement")
        most = int(stage) // 3 if type(stage) in (int, float) and 0 <= stage <= 15 else 5
        rolls = max(0, min(most, round(speed / 3) - 1))
    return REFORGE_SPEED_BONUS[min(5, rolls + extra_rolls)]


def reforged_speed(item):
    """Speed substat as equipped: after the reforge for level 85 +15 gear."""
    speed = substat_speed(item)
    if speed is None or item.get("enhancement") != 15:
        return speed
    return speed + speed_reforge_bonus(item)


def high_speed(item):
    speed = reforged_speed(item)
    return speed is not None and speed >= HIGH_SPEED_KEEP


def _value(entry):
    value = entry.get("value") if isinstance(entry, dict) else None
    return value if type(value) in (int, float) and value > 0 else None


def best_role_fit(item):
    """Return (useful count, roll sum, role group) of the better role group."""
    substats = [entry for entry in item.get("substats") or () if isinstance(entry, dict)]
    excluded = SET_EXCLUSIONS.get(item.get("set"), frozenset())
    fits = []
    for group, stats in ROLE_GROUPS.items():
        useful = [entry for entry in substats if entry.get("stat") in stats - excluded and _value(entry) is not None]
        rolls = sum(_value(entry) / ROLL_UNITS[entry["stat"]] for entry in useful)
        fits.append((len(useful), round(rolls, 2), group))
    return max(fits)


def baseline_shortfall(item, verdict=None):
    """Why an unenhanced item falls below the common floor, or None.

    ``verdict`` is the overall hero verdict; a recommended item is kept.
    """
    if item.get("enhancement") != 0 or item.get("grade") not in REQUIRED_USEFUL:
        return None
    if isinstance(verdict, dict) and verdict.get("classification") == "recommend":
        return None
    if item.get("slot") == "신발" and item.get("mainstat") == "속도":
        return None
    if any(isinstance(entry, dict) and entry.get("stat") == "속도" for entry in item.get("substats") or ()):
        return None
    useful, rolls, group = best_role_fit(item)
    required = REQUIRED_USEFUL[item["grade"]]
    if useful < required:
        return f"공통 유효옵 기준 미달: {group} 기준 유효 부옵 {useful}개 (필요 {required}개)"
    if rolls < MIN_ROLL_SUM:
        return f"공통 유효옵 기준 미달: {group} 기준 유효 부옵 롤 합 {rolls:g} (필요 {MIN_ROLL_SUM:g})"
    return None


def _roll_chances(stage, grade):
    """Speed roll chances an item has had up to its enhancement stage."""
    checkpoints = stage // 3
    if grade == "영웅" and stage >= 12:
        checkpoints -= 1  # Heroic gear gains its fourth substat at +12 instead of a roll.
    return checkpoints


def speed_still_promising(item):
    """True while a speed substat keeps the item out of the auto check.

    Some gear is enhanced for speed alone. Legendary gear may miss speed once:
    until +6 any speed substat keeps it, and from +6 speed must have rolled at
    least once less than the chances so far (+6 once, +9 twice, +12 three
    times, +15 four times). Heroic gear may not miss at all: from +3 speed
    must have rolled at every chance (+3 once, +6 twice, +9 and +12 three
    times, +15 four times). Otherwise the item is judged by its score like
    others. Unknown roll counts keep the item. At +9 the speed must also be
    at least 10 (SPEED_MINIMUM_BY_CHECKPOINT), whatever the roll count.
    """
    speed = next((entry.get("value") for entry in item.get("substats") or ()
                  if isinstance(entry, dict) and entry.get("stat") == "속도"), None)
    if not any(isinstance(entry, dict) and entry.get("stat") == "속도" for entry in item.get("substats") or ()):
        return False
    if high_speed(item):
        return True
    stage, rolls = item.get("enhancement"), item.get("speed_rolls")
    # The judge normalizes stages to floats (10.0); the scanner gives ints.
    if type(stage) is float and stage.is_integer():
        stage = int(stage)
    minimum = SPEED_MINIMUM_BY_CHECKPOINT.get(stage // 3 * 3) if type(stage) is int else None
    if minimum is not None and type(speed) in (int, float) and speed < minimum:
        return False
    heroic = item.get("grade") == "영웅"
    if type(stage) is not int or stage < (3 if heroic else 6) or type(rolls) is not int:
        return True
    allowed_misses = 0 if heroic else 1
    return rolls >= _roll_chances(stage, item.get("grade")) - allowed_misses
