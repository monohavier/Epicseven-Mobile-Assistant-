"""Whether a +9 or later item can still reach a useful share of the rank target.

Director's policy (2026-12-08): from +9, a hero's piece stops when even the
remaining enhancements, each adding an average roll to the best of this
build's useful substats, leave the selected-rank target attainment below 90%.
100% was judged too strict: about a fifth of the director's equipped +15 gear
sits below it, and only about 5% below 90%.

* the main stat is taken at its +15 value (90 level after a reforge);
* every remaining roll goes to one of the item's current useful substats
  (all allocations are tried, the best counts). A heroic item below +12 keeps
  one checkpoint for its new fourth substat, which adds nothing here;
* roll sizes are the averages of the verified normal-gear tables; otherworld
  gear, without a verified table of its own, uses the normal level 85 table;
* normal level 85 gear is compared after its 85 -> 90 reforge: 90-level main
  stat and each substat's reforge bonus for its estimated enhancement count
  (existing rolls estimated from the value, plus the assumed new ones).
  Level 88 has no reforge; otherworld level 85 gear is reforged like normal gear.
"""
from __future__ import annotations

from itertools import combinations_with_replacement

from app.contribution import BASE_FIELDS
from app.growth_assessment import _roll_distribution
from app.mainstat_values import mainstat_value
from app.modification_assessment import _reforge_gain
from app.policies import assessment_weights
from app.slot_target_attainment import assess_slot_target

MINIMUM_ATTAINMENT = 90
FIRST_STAGE = 9


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def remaining_rolls(item, first_stage=FIRST_STAGE):
    stage = item.get("enhancement")
    if not _number(stage) or not first_stage <= stage < 15:
        return None
    rolls = 5 - int(stage) // 3
    if item.get("grade") == "영웅" and stage < 12:
        rolls -= 1
    return max(0, rolls)


def _average_roll(level, grade, stat):
    distribution = _roll_distribution(level, grade, stat)
    return sum(value * chance for value, chance in distribution) if distribution else None


MAIN_VALUES_90 = {"공격력": 525, "생명력": 2835, "방어력": 310, "공격력%": 65, "생명력%": 65,
                  "방어력%": 65, "치명확률%": 60, "치명피해%": 70, "효과적중%": 65, "효과저항%": 65, "속도": 45}


def _existing_rolls(item, sub, level, grade):
    """Enhancement rolls a line already has: recorded, else estimated from its value."""
    done = int(item.get("enhancement", 0)) // 3
    if sub.get("stat") == "속도" and type(item.get("speed_rolls")) is int:
        return max(0, min(done, item["speed_rolls"]))
    if type(sub.get("enhanced_rolls")) is int:
        return max(0, min(done, sub["enhanced_rolls"]))
    average = _average_roll(level, grade, sub.get("stat"))
    if not average or not _number(sub.get("value")):
        return 0
    return max(0, min(done, round(sub["value"] / average) - 1))


def reforge_eligible(item):
    """Level 85 gear (normal or otherworld) is reforged to 90 at +15; 88 is not."""
    return ((item.get("growth_level") or item.get("level")) == 85 and item.get("mainstat") in MAIN_VALUES_90 and
            item.get("reforgeable") is not False)


def estimated_reforge(item, extra=()):
    """The item at 90 level after its reforge, with ``extra`` rolls already added.

    Each line's reforge bonus follows its enhancement count: recorded when
    known (speed from the scanner), otherwise estimated from the value.
    """
    level = 85
    grade = item.get("grade") if item.get("grade") in ("전설", "영웅") else "전설"
    substats = [dict(sub) for sub in item.get("substats", [])]
    for sub in substats:
        if _number(sub.get("value")):
            before = _existing_rolls(item, sub, level, grade)
            sub["value"] += _reforge_gain(sub["stat"], min(5, before + list(extra).count(sub["stat"])))
    return {**item, "level": 90, "growth_level": 90, "enhancement": 15,
            "mainstat_value": MAIN_VALUES_90[item["mainstat"]], "substats": substats,
            "gear_score": None, "reforge_estimated": True}


def assess_outlook(item, build, settings=None, first_stage=FIRST_STAGE):
    """Best attainment after average remaining rolls, or None when not applicable.

    The stop rule uses it from +9 only; with ``first_stage=0`` it is also the
    "+15 예상" a card shows for an unfinished item (2026-12-08).
    """
    rolls = remaining_rolls(item, first_stage)
    if rolls is None:
        return None
    weights = assessment_weights(build)
    useful = [sub["stat"] for sub in item.get("substats", [])
              if sub.get("stat") not in BASE_FIELDS and weights.get(sub.get("stat"), 0) > 0]
    level = (item.get("growth_level") or item.get("level"))
    level = level if level in (85, 88) and item.get("equipment_family") != "otherworld" else 85
    grade = item.get("grade") if item.get("grade") in ("전설", "영웅") else "전설"
    gains = {stat: _average_roll(level, grade, stat) for stat in useful}
    if any(gain is None for gain in gains.values()):
        return None
    reforge = reforge_eligible(item)
    main = mainstat_value(level, item.get("mainstat"), 15)
    base = {**item, "enhancement": 15,
            "mainstat_value": main if _number(main) else item.get("mainstat_value")}
    best = None
    for allocation in (combinations_with_replacement(useful, rolls) if useful and rolls else [()]):
        # Existing roll counts come from the current values; the reforge
        # bonus counts them plus the assumed new rolls.
        projected = estimated_reforge(item, allocation) if reforge else {**base}
        projected["substats"] = [dict(sub) for sub in projected.get("substats", [])]
        for stat in allocation:
            for sub in projected["substats"]:
                if sub.get("stat") == stat:
                    sub["value"] = sub["value"] + gains[stat]
        target = assess_slot_target(projected, build, settings)
        score = target.get("score") if target.get("known") else None
        if _number(score) and (best is None or score > best[0]):
            best = (score, allocation, target.get("grade_label"))
    if best is None:
        return None
    score, allocation, label = best
    expected = _expected_score(item, build, settings, base, rolls, gains, reforge)
    return {"known": True, "score": round(score, 1), "minimum": MINIMUM_ATTAINMENT, "reforged": reforge,
            "met": score + 1e-9 >= MINIMUM_ATTAINMENT, "remaining_rolls": rolls,
            "allocation": list(allocation), "grade_label": label,
            "expected_score": round(expected, 1) if _number(expected) else None}


def _expected_score(item, build, settings, base, rolls, gains, reforge):
    """The card's "+15 예상": each remaining roll lands on every current line
    with equal chance, so a useful line gets ``rolls / lines`` average rolls.

    ``score`` above stays the best case: the stop rule asks whether even the
    luckiest rolls can reach the target (2026-12-09). A heroic item's fourth
    line, added at +12, takes no roll here; its roll count already excludes it.
    """
    lines = len(item.get("substats", []))
    if not lines:
        return None
    share = rolls / lines
    if reforge:
        extra = [stat for stat in gains for _ in range(round(share))]
        projected = estimated_reforge(item, extra)
    else:
        projected = {**base}
    projected["substats"] = [dict(sub) for sub in projected.get("substats", [])]
    for sub in projected["substats"]:
        if sub.get("stat") in gains:
            sub["value"] = sub["value"] + gains[sub["stat"]] * share
    target = assess_slot_target(projected, build, settings)
    return target.get("score") if target.get("known") else None
