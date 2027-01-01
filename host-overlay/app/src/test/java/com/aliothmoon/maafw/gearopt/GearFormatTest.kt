package com.aliothmoon.maafw.gearopt

import com.aliothmoon.maafw.gearopt.TestGears.gear
import org.junit.Assert.assertEquals
import org.junit.Test

class GearFormatTest {
    @Test
    fun numbersHaveNoDecimalUnlessThereIsOne() {
        assertEquals("3,500", GearFormat.number(3500.0, decimals = 0))
        assertEquals("3500", GearFormat.number(3500.0, decimals = 0, grouped = false))      // a field that is typed into: no comma to take out again
        assertEquals("12345.5", GearFormat.number(12345.5, grouped = false))
        assertEquals("210", GearFormat.number(210.0))
        assertEquals("3.5", GearFormat.number(3.5))
        assertEquals("15.25", GearFormat.number(15.25))
        assertEquals("15.25", GearFormat.number(15.2499))      // at most two decimals
        assertEquals("0", GearFormat.number(0.0))
        assertEquals("85%", GearFormat.percent(85.0))
        assertEquals("2.3초", GearFormat.seconds(2_300_000_000L))
    }

    @Test
    fun aGearIsWrittenSlotSetMainThenSubs() {
        val gear = gear("g", Slot.Weapon, GearSet.Speed, StatType.Attack to 100.0, StatType.Speed to 30.0, StatType.CriticalHitChancePercent to 15.0)
        assertEquals("무기 · 속도 세트 · 주 옵션 공격력 100 · 부옵션 속도 +30, 치명타 확률 +15%", GearFormat.gear(gear))
        assertEquals("반지 · 생명 세트 · 주 옵션 없음 · 부옵션 없음", GearFormat.gear(gear("b", Slot.Ring, GearSet.Health)))
        // a percent carries its unit once: the names of the three percent stats of the combat stats have no " %"
        // here (they have one where a weight or a stat is chosen, to tell them from the flat ones)
        val percent = gear("p", Slot.Helmet, GearSet.Attack, StatType.AttackPercent to 45.0, StatType.DefensePercent to 10.0, StatType.Health to 120.0)
        assertEquals("투구 · 공격 세트 · 주 옵션 공격력 45% · 부옵션 방어력 +10%, 생명력 +120", GearFormat.gear(percent))
        val effect = gear("e", Slot.Necklace, GearSet.Resist, StatType.EffectResistancePercent to 28.0, StatType.CriticalHitChancePercent to 8.0)
        assertEquals("목걸이 · 저항 세트 · 주 옵션 효과 저항 28% · 부옵션 치명타 확률 +8%", GearFormat.gear(effect))
    }

    @Test
    fun theSetsOfABuildAreItsCompleteOnes() {
        assertEquals("생명 2세트 ×2 · 속도 4세트", GearFormat.sets(mapOf(GearSet.Speed to 4, GearSet.Health to 4)))   // in the game's order of sets
        assertEquals("생명 2세트", GearFormat.sets(mapOf(GearSet.Health to 2, GearSet.Attack to 3, GearSet.Torrent to 1)))
        assertEquals("급류 2세트", GearFormat.sets(mapOf(GearSet.Torrent to 2)))
        assertEquals("흡혈 4세트", GearFormat.sets(mapOf(GearSet.Lifesteal to 4)))                       // complete, though it gives no stat
        assertEquals("완성된 세트 없음 (세트 보너스 없음)", GearFormat.sets(emptyMap()))
    }

    @Test
    fun theStatsOfABuildAreShownWithoutThePercentsOfTheBase() {
        val stats = StatCalculator.TYPES.mapIndexed { index, type -> StatValue(type, (index + 1) * 100.0) }
        assertEquals("공격력 100 · 생명력 200 · 방어력 300 · 치명타 확률 700% · 치명타 피해 800% · 적중 900% · 효과 저항 1,000% · 속도 1,100 · 연속 공격 1,200%",
                     GearFormat.stats(stats))
    }
}
