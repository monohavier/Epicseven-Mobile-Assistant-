package com.aliothmoon.maafw.gearopt

import java.lang.Math.rint
import kotlin.math.max

/** v0.3.14. Epic Seven's in-game equipment score as EAB's gear management estimates it for its own table: a base that
 *  the level and the enhance give, and every substat under its weight. An estimate for the eye — it is shown and
 *  sorted by where the file brought no score of its own, and it never goes into a judgment's request. */
object IngameScore {
    /** What one point of a substat is worth: the five percents as they are, speed twice, crit chance 1.6, crit damage
     *  8/7, and the flats hardly at all. */
    private val WEIGHTS = mapOf(
        StatType.AttackPercent to 1.0, StatType.DefensePercent to 1.0, StatType.HealthPercent to 1.0,
        StatType.EffectivenessPercent to 1.0, StatType.EffectResistancePercent to 1.0,
        StatType.Speed to 2.0, StatType.CriticalHitChancePercent to 1.6, StatType.CriticalHitDamagePercent to 8.0 / 7.0,
        StatType.Attack to 0.1, StatType.Health to 0.02, StatType.Defense to 0.15,
    )

    /** The most a gear of the level is worth before any substat: 26 from level 88, 25 from 85, 24 from 78, 23 from 75,
     *  22 from 70, and below that the level's 0.28. */
    private fun baseOf(level: Int): Double = when {
        level >= 88 -> 26.0
        level >= 85 -> 25.0
        level >= 78 -> 24.0
        level >= 75 -> 23.0
        level >= 70 -> 22.0
        else -> max(0.0, rint(level * 0.28))
    }

    /** The base a gear holds at its enhance: all of it at +15, a fifth at +0 and a twenty-fifth more per enhance. */
    internal fun base(level: Int, enhance: Int): Double {
        val most = baseOf(level)
        return if (enhance >= 15) most else most * (0.2 + 0.04 * max(0, enhance))
    }

    /** The estimate, a whole number (as Python's `round` rounds: a half to the even). */
    fun estimate(gear: Gear): Int {
        var score = base(gear.level, gear.enhance)
        for (sub in gear.substats) score += sub.value * (WEIGHTS[sub.type] ?: 0.0)
        return rint(score).toInt()
    }

    /** What is shown and sorted by: the file's own score where it has one, the estimate where it has not. */
    fun shown(gear: Gear): Double = gear.marks.gearScore ?: estimate(gear).toDouble()
}
