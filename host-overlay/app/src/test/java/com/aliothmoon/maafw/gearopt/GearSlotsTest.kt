package com.aliothmoon.maafw.gearopt

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** What the game lets a gear of each slot carry. A file that breaks it is refused whole by other readers of Fribbels'
 *  files (the e7gear site's batch judgment, read 2026-12-13: a main option its slot cannot have ends the import). */
class GearSlotsTest {
    @Test
    fun theMainOptionIsOneTheGameGivesTheSlot() {
        assertEquals(listOf(StatType.Attack), mainStatsOf(Slot.Weapon))
        assertEquals(listOf(StatType.Health), mainStatsOf(Slot.Helmet))
        assertEquals(listOf(StatType.Defense), mainStatsOf(Slot.Armor))
        assertEquals(setOf(StatType.AttackPercent, StatType.HealthPercent, StatType.DefensePercent, StatType.CriticalHitChancePercent, StatType.CriticalHitDamagePercent), mainStatsOf(Slot.Necklace).toSet())
        assertEquals(setOf(StatType.AttackPercent, StatType.HealthPercent, StatType.DefensePercent, StatType.EffectivenessPercent, StatType.EffectResistancePercent), mainStatsOf(Slot.Ring).toSet())
        assertEquals(setOf(StatType.AttackPercent, StatType.HealthPercent, StatType.DefensePercent, StatType.Speed), mainStatsOf(Slot.Boots).toSet())
        for (slot in Slot.entries) assertFalse(mainStatsOf(slot).contains(StatType.Dac))    // no gear carries it
    }

    @Test
    fun theSubOptionsAreTheOnesTheSlotCanCarry() {
        for (slot in Slot.entries) {
            val subs = subStatsOf(slot)
            assertFalse(subs.contains(StatType.Dac))
            assertTrue(mainStatsOf(slot).filter { it != StatType.Speed }.all { it in subs })   // a percentage that is a main option is a sub option too; the main's own kind is left out where the list is shown
            assertTrue(subs.contains(StatType.CriticalHitChancePercent) && subs.contains(StatType.EffectResistancePercent))
        }
        assertFalse(subStatsOf(Slot.Boots).contains(StatType.Speed))       // speed is the boots' main option only
        assertFalse(subStatsOf(Slot.Weapon).contains(StatType.Defense))
        assertFalse(subStatsOf(Slot.Weapon).contains(StatType.DefensePercent))
        assertFalse(subStatsOf(Slot.Armor).contains(StatType.Attack))
        assertFalse(subStatsOf(Slot.Armor).contains(StatType.AttackPercent))
        assertTrue(subStatsOf(Slot.Weapon).contains(StatType.Health) && subStatsOf(Slot.Weapon).contains(StatType.Speed))
    }
}
