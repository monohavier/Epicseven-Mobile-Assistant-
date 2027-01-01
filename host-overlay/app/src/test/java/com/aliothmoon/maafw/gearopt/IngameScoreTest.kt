package com.aliothmoon.maafw.gearopt

import com.aliothmoon.maafw.gearopt.TestGears.gear
import org.junit.Assert.assertEquals
import org.junit.Test

/** v0.3.14: Epic Seven's in-game equipment score as EAB's gear management estimates it for its table — a base by level
 *  and enhance, and the substats under their weights. Every case is added up here by hand. */
class IngameScoreTest {
    private fun score(level: Int, enhance: Int, vararg stats: Pair<StatType, Double>): Int {
        val made = gear("g", Slot.Weapon, GearSet.Attack, *stats).copy(level = level, enhance = enhance)
        return IngameScore.estimate(made)
    }

    @Test
    fun aFullyEnhancedGearIsTheBasePlusTheWeightedSubstats() {
        // 25 (level 85, +15) + 25×1 + 10×2 + 15×1.6 + 30×8/7 = 25 + 103.29 = 128.29
        assertEquals(128, score(85, 15, StatType.Attack to 500.0, StatType.AttackPercent to 25.0, StatType.Speed to 10.0,
            StatType.CriticalHitChancePercent to 15.0, StatType.CriticalHitDamagePercent to 30.0))
        // the flats are worth little: 25 + 40×0.1 + 300×0.02 + 20×0.15 + 5×2 = 48
        assertEquals(48, score(85, 15, StatType.Attack to 500.0, StatType.Attack to 40.0, StatType.Health to 300.0,
            StatType.Defense to 20.0, StatType.Speed to 5.0))
    }

    @Test
    fun aGearThatIsNotEnhancedKeepsAFifthOfTheBase() {
        assertEquals(5, score(88, 0, StatType.Attack to 500.0))           // 26 × 0.2 = 5.2
        assertEquals(3, score(55, 0, StatType.Health to 3000.0))          // round(55 × 0.28) = 15; 15 × 0.2 = 3
        assertEquals(0, score(1, 0, StatType.Health to 3000.0))           // round(0.28) = 0
    }

    @Test
    fun theBaseGrowsWithTheLevelAndTheEnhance() {
        // 22 × (0.2 + 0.36) = 12.32; + 300×0.02 + 20×0.15 = 9 → 21.32
        assertEquals(21, score(70, 9, StatType.Health to 3000.0, StatType.Health to 300.0, StatType.Defense to 20.0))
        // 24 × (0.2 + 0.48) = 16.32; + 20×1 + 10×1 → 46.32
        assertEquals(46, score(78, 12, StatType.Attack to 100.0, StatType.EffectivenessPercent to 20.0, StatType.EffectResistancePercent to 10.0))
        // 26 × 0.56 = 14.56 → 15: from level 88 the base is 26
        assertEquals(15, score(88, 9, StatType.Attack to 100.0))
        assertEquals(26, score(100, 15, StatType.Attack to 100.0))        // the greatest base, and nothing more
        assertEquals(66, score(90, 15, StatType.Health to 3000.0, StatType.HealthPercent to 40.0))
    }
}
