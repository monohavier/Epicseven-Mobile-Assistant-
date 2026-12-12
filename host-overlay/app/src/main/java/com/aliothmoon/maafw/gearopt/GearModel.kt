package com.aliothmoon.maafw.gearopt

/** Where a gear is worn. The names are Fribbels' (the `gear` field of its save files). */
enum class Slot(val label: String) {
    Weapon("무기"), Helmet("투구"), Armor("갑옷"), Necklace("목걸이"), Ring("반지"), Boots("신발");

    companion object {
        /** Fribbels' name, whatever its case; null for one that is not known. */
        fun fromJson(name: String): Slot? = entries.firstOrNull { it.name.equals(name.trim(), ignoreCase = true) }
    }
}

/** The twelve stats a gear can carry. The names are Fribbels'. */
enum class StatType(val label: String) {
    Attack("공격력"), Health("생명력"), Defense("방어력"),
    AttackPercent("공격력 %"), HealthPercent("생명력 %"), DefensePercent("방어력 %"),
    CriticalHitChancePercent("치명타 확률"), CriticalHitDamagePercent("치명타 피해"),
    EffectivenessPercent("적중"), EffectResistancePercent("효과 저항"), Speed("속도"), Dac("연속 공격");

    /** The base stat this one is a percent of (attack, health and defense); null for the others. */
    val baseStat: StatType? get() = when (this) {
        AttackPercent -> Attack
        HealthPercent -> Health
        DefensePercent -> Defense
        else -> null
    }

    /** The other way round: the percent of this stat (attack, health and defense); null for the others. */
    val percentStat: StatType? get() = when (this) {
        Attack -> AttackPercent
        Health -> HealthPercent
        Defense -> DefensePercent
        else -> null
    }

    companion object {
        fun fromJson(name: String): StatType? = entries.firstOrNull { it.name.equals(name.trim(), ignoreCase = true) }
    }
}

/** What a complete set gives. [value] is in percent: of the hero's base stat for the three combat stats, of the
 *  hero's base speed when [ofBaseSpeed] is set, or a percentage point for the rest. Unity gives nothing here: its
 *  bonus is commented out in Fribbels' calculator too, and the sets whose effect is not a stat (lifesteal, counter,
 *  immunity...) give nothing to score. */
data class SetBonus(val stat: StatType, val value: Double, val ofBaseSpeed: Boolean = false)

/** The 24 sets, in Fribbels' order with its JSON names (`enums/Set.java`). [pieces]: what a complete set takes. */
enum class GearSet(val label: String, val pieces: Int, val bonus: SetBonus?) {
    Health("생명", 2, SetBonus(StatType.HealthPercent, 20.0)),
    Defense("방어", 2, SetBonus(StatType.DefensePercent, 20.0)),
    Attack("공격", 4, SetBonus(StatType.AttackPercent, 45.0)),
    Speed("속도", 4, SetBonus(StatType.Speed, 25.0, ofBaseSpeed = true)),
    Critical("치명타", 2, SetBonus(StatType.CriticalHitChancePercent, 12.0)),
    Hit("적중", 2, SetBonus(StatType.EffectivenessPercent, 20.0)),
    Destruction("파괴", 4, SetBonus(StatType.CriticalHitDamagePercent, 60.0)),
    Lifesteal("흡혈", 4, null),
    Counter("반격", 4, null),
    Resist("저항", 2, SetBonus(StatType.EffectResistancePercent, 20.0)),
    Unity("연합", 2, null),
    Rage("격노", 4, null),
    Immunity("면역", 2, null),
    Penetration("관통", 2, null),
    Revenge("복수", 4, SetBonus(StatType.Speed, 12.0, ofBaseSpeed = true)),
    Injury("부상", 4, null),
    Protection("보호", 4, null),
    Torrent("급류", 2, SetBonus(StatType.HealthPercent, -10.0)),
    Reversal("역전", 4, SetBonus(StatType.Speed, 15.0, ofBaseSpeed = true)),
    Riposte("응수", 4, null),
    Warfare("전운", 4, SetBonus(StatType.HealthPercent, 20.0)),
    Pursuit("추격", 2, null),
    Weakening("약화", 4, SetBonus(StatType.Speed, 15.0, ofBaseSpeed = true)),
    Fervor("열광", 2, null);

    companion object {
        fun fromJson(name: String): GearSet? {
            val trimmed = name.trim()
            return entries.firstOrNull { it.name.equals(trimmed, ignoreCase = true) }
                ?: entries.firstOrNull { "${it.name}Set".equals(trimmed, ignoreCase = true) }
        }
    }
}

data class StatValue(val type: StatType, val value: Double)

/** One gear as the game shows it: a main stat and up to four substats, each the final value (enhance included). */
data class Gear(
    val id: String,
    val slot: Slot,
    val set: GearSet,
    val rank: String = "",
    val level: Int = 85,
    val enhance: Int = 0,
    val main: StatValue? = null,
    val substats: List<StatValue> = emptyList(),
    /** The hero wearing it, if any. */
    val equippedById: String? = null,
) {
    /** Who wears it: blank means nobody. */
    val wornBy: String? get() = equippedById?.takeIf { it.isNotBlank() }

    /** The main stat and the substats added up, in the stat's own units (a flat as a flat, a percent as percent). */
    val raw: DoubleArray by lazy {
        val sums = DoubleArray(StatType.entries.size)
        (listOfNotNull(main) + substats).forEach { sums[it.type.ordinal] += it.value }
        sums
    }
}

/** A hero's stats at max level, awake, without gear (`heroes[]` of a Fribbels file). The bonus fields are an
 *  artifact's, when the file has them. */
data class Hero(
    val id: String,
    val name: String,
    val atk: Double,
    val hp: Double,
    val def: Double,
    val critChance: Double,
    val critDamage: Double,
    val effectiveness: Double,
    val effectResistance: Double,
    val dualAttack: Double,
    val speed: Double,
    /** What the file says of the hero besides its stats, kept to go out again. */
    val rarity: String = "",
    val attribute: String = "",
    val role: String = "",
    val bonusAtk: Double = 0.0,
    val bonusHp: Double = 0.0,
    val bonusAtkPercent: Double = 0.0,
    val bonusHpPercent: Double = 0.0,
)

/** What is kept: the heroes and the gears of a box. */
data class Box(val heroes: List<Hero> = emptyList(), val gears: List<Gear> = emptyList())
