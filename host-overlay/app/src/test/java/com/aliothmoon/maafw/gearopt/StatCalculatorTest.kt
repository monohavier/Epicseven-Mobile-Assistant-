package com.aliothmoon.maafw.gearopt

import com.aliothmoon.maafw.gearopt.TestGears.gear
import com.aliothmoon.maafw.gearopt.TestGears.hero
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class StatCalculatorTest {
    @Test
    fun aHeroNeedsItsOwnCombatStatsAboveZeroToBeScored() {
        assertTrue(StatCalculator.canScore(hero))
        assertFalse(StatCalculator.canScore(hero.copy(atk = 0.0)))     // a flat would be a percent of nothing
        assertFalse(StatCalculator.canScore(hero.copy(hp = 0.0)))
        assertFalse(StatCalculator.canScore(hero.copy(def = 0.0)))
        assertTrue(StatCalculator.canScore(hero.copy(speed = 0.0, critChance = 0.0)))   // the rest may be zero
    }

    private fun one(slot: Slot, set: GearSet, vararg stats: Pair<StatType, Double>) = listOf(gear("g", slot, set, *stats))

    private fun value(gears: List<Gear>, type: StatType) = StatCalculator.finalValues(StatCalculator.totalUnits(hero, gears), hero)[type.ordinal]

    @Test
    fun aPercentMultipliesTheBaseStatAndAFlatIsAddedAfterIt() {
        val worn = one(Slot.Weapon, GearSet.Speed, StatType.AttackPercent to 50.0) + one(Slot.Ring, GearSet.Speed, StatType.Attack to 200.0)
        assertEquals(1700.0, value(worn, StatType.Attack), 1e-9)     // 1000 x 1.5 + 200, not (1000 + 200) x 1.5
        assertEquals(6000.0, value(worn, StatType.Health), 1e-9)
        assertEquals(50.0, value(worn, StatType.AttackPercent), 1e-9)
    }

    @Test
    fun everySetThatGivesAStat() {
        assertEquals(7200.0, value(one(Slot.Weapon, GearSet.Health, StatType.Speed to 1.0) + one(Slot.Ring, GearSet.Health), StatType.Health), 1e-9)
        assertEquals(8400.0, value(one(Slot.Weapon, GearSet.Health) + one(Slot.Ring, GearSet.Health) + one(Slot.Boots, GearSet.Health) + one(Slot.Armor, GearSet.Health), StatType.Health), 1e-9)
        assertEquals(600.0, value(one(Slot.Weapon, GearSet.Defense) + one(Slot.Ring, GearSet.Defense), StatType.Defense), 1e-9)
        val attack = listOf(Slot.Weapon, Slot.Ring, Slot.Boots, Slot.Armor).map { gear("g-$it", it, GearSet.Attack, StatType.AttackPercent to 10.0) }
        assertEquals(1000.0 * (1 + 0.40 + 0.45), value(attack, StatType.Attack), 1e-9)     // the set is one more 45% of the base
        val speed = listOf(Slot.Weapon, Slot.Ring, Slot.Boots, Slot.Armor).map { gear("g-$it", it, GearSet.Speed, StatType.Speed to 10.0) }
        assertEquals(100.0 + 40.0 + 25.0, value(speed, StatType.Speed), 1e-9)               // a quarter of the base speed, like flat speed
        assertEquals(27.0, value(one(Slot.Weapon, GearSet.Critical) + one(Slot.Ring, GearSet.Critical), StatType.CriticalHitChancePercent), 1e-9)
        assertEquals(20.0, value(one(Slot.Weapon, GearSet.Hit) + one(Slot.Ring, GearSet.Hit), StatType.EffectivenessPercent), 1e-9)
        assertEquals(20.0, value(one(Slot.Weapon, GearSet.Resist) + one(Slot.Ring, GearSet.Resist), StatType.EffectResistancePercent), 1e-9)
        val destruction = listOf(Slot.Weapon, Slot.Ring, Slot.Boots, Slot.Armor).map { gear("g-$it", it, GearSet.Destruction) }
        assertEquals(210.0, value(destruction, StatType.CriticalHitDamagePercent), 1e-9)
        for (set in listOf(GearSet.Revenge, GearSet.Reversal, GearSet.Weakening)) {
            val four = listOf(Slot.Weapon, Slot.Ring, Slot.Boots, Slot.Armor).map { gear("g-$it", it, set) }
            val expected = 100.0 + mapOf(GearSet.Revenge to 12.0, GearSet.Reversal to 15.0, GearSet.Weakening to 15.0).getValue(set)
            assertEquals(set.name, expected, value(four, StatType.Speed), 1e-9)
        }
        val warfare = listOf(Slot.Weapon, Slot.Ring, Slot.Boots, Slot.Armor).map { gear("g-$it", it, GearSet.Warfare) }
        assertEquals(7200.0, value(warfare, StatType.Health), 1e-9)
        assertEquals(5400.0, value(one(Slot.Weapon, GearSet.Torrent) + one(Slot.Ring, GearSet.Torrent), StatType.Health), 1e-9)
    }

    @Test
    fun aSetThatIsNotCompleteGivesNothing() {
        val three = listOf(Slot.Weapon, Slot.Ring, Slot.Boots).map { gear("g-$it", it, GearSet.Speed, StatType.Speed to 1.0) }
        assertEquals(103.0, value(three, StatType.Speed), 1e-9)
        val oddHealth = listOf(Slot.Weapon, Slot.Ring, Slot.Boots).map { gear("g-$it", it, GearSet.Health) }
        assertEquals(7200.0, value(oddHealth, StatType.Health), 1e-9)                       // one pair, a third piece for nothing
        val five = listOf(Slot.Weapon, Slot.Ring, Slot.Boots, Slot.Armor, Slot.Helmet).map { gear("g-$it", it, GearSet.Attack) }
        assertEquals(1450.0, value(five, StatType.Attack), 1e-9)                            // four pieces' bonus, once
        assertEquals(100.0, value(one(Slot.Weapon, GearSet.Lifesteal) + one(Slot.Ring, GearSet.Counter), StatType.Speed), 1e-9)
    }

    @Test
    fun aUnitsArePercentsOfTheBaseSoAGearSaysTheSameWhoeverWearsIt() {
        val units = StatCalculator.gearUnits(gear("g", Slot.Ring, GearSet.Health, StatType.Attack to 250.0), hero)
        assertEquals(25.0, units[StatType.Attack.ordinal], 1e-9)
        assertEquals(100.0, StatCalculator.heroUnits(hero)[StatType.Attack.ordinal], 1e-9)
        assertNull(StatCalculator.capOf(StatType.Speed))
        assertEquals(100.0, StatCalculator.capOf(StatType.CriticalHitChancePercent)!!, 0.0)
        assertEquals(100.0, StatCalculator.capOf(StatType.EffectResistancePercent)!!, 0.0)
    }
}
