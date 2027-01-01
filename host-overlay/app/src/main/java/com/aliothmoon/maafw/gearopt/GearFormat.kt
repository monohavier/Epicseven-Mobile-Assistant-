package com.aliothmoon.maafw.gearopt

import java.util.Locale

/** How a stat, a gear and a build's sets are written on the tab. No decimals unless there are some. */
object GearFormat {
    /** A comma every three digits as results are read; a field that is typed into shows none ([grouped] is false). */
    fun number(value: Double, decimals: Int = 2, grouped: Boolean = true): String {
        val pattern = "%${if (grouped) "," else ""}.${decimals}f"
        val shown = String.format(Locale.US, pattern, value)
        return if (decimals == 0) shown else shown.trimEnd('0').trimEnd('.')
    }

    fun percent(value: Double): String = number(value) + "%"

    /** The name of a stat where its value is written with its unit right after: the three percents of the combat stats
     *  are "공격력 %" where a weight or a stat is chosen (to tell them from the flat ones), and "공격력 45%" here. */
    private val StatType.plainLabel: String get() = label.removeSuffix(" %")

    fun stat(type: StatType, value: Double): String = type.plainLabel + " " + when (type) {
        StatType.Attack, StatType.Health, StatType.Defense, StatType.Speed -> number(value, decimals = 0)
        else -> percent(value)
    }

    /** The value with its sign and its unit, as one substat is written: "+30", "+15%". */
    fun bonus(type: StatType, value: Double): String = "+" + when (type) {
        StatType.Attack, StatType.Health, StatType.Defense, StatType.Speed -> number(value, decimals = 0)
        else -> percent(value)
    }

    /** "무기 · 속도 세트 · 주 옵션 공격력 100 · 부옵션 속도 +30, 치명타 확률 +15%". */
    fun gear(gear: Gear): String {
        val parts = mutableListOf(gear.slot.label, "${gear.set.label} 세트")
        parts.add(gear.main?.let { "주 옵션 " + stat(it.type, it.value) } ?: "주 옵션 없음")
        parts.add(if (gear.substats.isEmpty()) "부옵션 없음" else "부옵션 " + gear.substats.joinToString(", ") { "${it.type.plainLabel} ${bonus(it.type, it.value)}" })
        return parts.joinToString(" · ")
    }

    /** What the complete sets of a build are: "속도 4세트 · 생명 2세트 ×2", or that there is none. */
    fun sets(worn: Map<GearSet, Int>): String {
        val parts = ArrayList<String>()
        for (set in GearSet.entries) {
            val count = worn[set] ?: continue
            if (set.pieces == 4) {
                if (count >= 4) parts.add("${set.label} 4세트")
            } else {
                val pairs = count / 2
                if (pairs > 0) parts.add("${set.label} 2세트" + (if (pairs > 1) " ×$pairs" else ""))
            }
        }
        return if (parts.isEmpty()) "완성된 세트 없음 (세트 보너스 없음)" else parts.joinToString(" · ")
    }

    /** The stats of a build on a line: "공격력 3,500 · 생명력 15,200 · …". */
    fun stats(stats: List<StatValue>): String =
        stats.filter { it.type != StatType.AttackPercent && it.type != StatType.HealthPercent && it.type != StatType.DefensePercent }
            .joinToString(" · ") { stat(it.type, it.value) }

    fun seconds(nanos: Long): String = String.format(Locale.US, "%.1f초", nanos / 1e9)
}
