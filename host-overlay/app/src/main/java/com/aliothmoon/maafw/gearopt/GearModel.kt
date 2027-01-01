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
    Reversal("역습", 4, SetBonus(StatType.Speed, 15.0, ofBaseSpeed = true)),
    Riposte("응수", 4, null),
    Warfare("개전", 4, SetBonus(StatType.HealthPercent, 20.0)),
    Pursuit("추격", 2, null),
    Weakening("쇠약", 4, SetBonus(StatType.Speed, 15.0, ofBaseSpeed = true)),
    Fervor("광폭", 2, null);

    companion object {
        fun fromJson(name: String): GearSet? {
            val trimmed = name.trim()
            return entries.firstOrNull { it.name.equals(trimmed, ignoreCase = true) }
                ?: entries.firstOrNull { "${it.name}Set".equals(trimmed, ignoreCase = true) }
        }
    }
}

/** One option of a gear. [modified] (v0.3.12) is what a file says of a modification, when it says yes or no: only
 *  e7gear's judgment reads it. */
data class StatValue(val type: StatType, val value: Double, val modified: Boolean? = null)

/** What a file says of a gear that only e7gear's judgment reads (v0.3.12): whether it is locked, the score the file's
 *  tool gave it, whether it was modified, and who wears it in the names other tools have for that. It is read so that
 *  the engine can be asked of the gear as the site asks of the same file, and it is written out again; nothing else
 *  here looks at it. A gear typed in has none. */
data class GearMarks(
    /** The site's `!!(e.locked || e.lock)`. */
    val locked: Boolean = false,
    /** The file's `gear_score`, when it is a number above zero. */
    val gearScore: Double? = null,
    /** The file's `modification_state`, when it is a word. */
    val modificationState: String? = null,
    val ownerId: String? = null,
    val equippedBy: String? = null,
    /** The file's `ingameEquippedId`, when it says an owner. */
    val inGameEquippedId: String? = null,
    /** The file's `equippedByName`, when it is a name. */
    val equippedByName: String? = null,
    val ownerUnresolved: Boolean = false,
    /** v0.3.14. EAB's gear management marks the gear that stands in the game's equipment storage (`storage`). */
    val inStorage: Boolean = false,
) {
    /** Worn as the site counts it besides the owner the box knows: an owner named in any of its ways. */
    val worn: Boolean get() = ownerId != null || equippedBy != null || inGameEquippedId != null || equippedByName != null || ownerUnresolved
}

/** v0.3.14. The hero of [heroes] known to wear [gear]: the one the file named by id, or — EAB's files name the wearer by
 *  the game's hero number, which is also their heroes' id — the one whose id is that number. Null when the box cannot say. */
fun wearerOf(gear: Gear, heroes: List<Hero>): Hero? =
    gear.wornBy?.let { id -> heroes.firstOrNull { it.id == id } }
        ?: gear.marks.inGameEquippedId?.let { id -> heroes.firstOrNull { it.id == id } }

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
    val marks: GearMarks = GearMarks(),
) {
    /** Who wears it: blank means nobody. */
    val wornBy: String? get() = equippedById?.takeIf { it.isNotBlank() }

    /** Worn as e7gear counts it (v0.3.12): by a hero of the box, or in any other way its file named an owner. */
    val worn: Boolean get() = wornBy != null || marks.worn

    /** The gear on nobody, whichever way its file said who wears it; what it said of a lock and a score stays. */
    fun withoutOwner(): Gear =
        copy(equippedById = null, marks = marks.copy(ownerId = null, equippedBy = null, inGameEquippedId = null, equippedByName = null, ownerUnresolved = false))

    /** The main stat and the substats added up, in the stat's own units (a flat as a flat, a percent as percent). */
    val raw: DoubleArray by lazy {
        val sums = DoubleArray(StatType.entries.size)
        (listOfNotNull(main) + substats).forEach { sums[it.type.ordinal] += it.value }
        sums
    }

    /** Every number on it: the main stat's and the substats'. */
    val numbers: List<Double> get() = (listOfNotNull(main) + substats).map { it.value }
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
) {
    /** Every number of the hero. */
    val numbers: List<Double>
        get() = listOf(atk, hp, def, critChance, critDamage, effectiveness, effectResistance, dualAttack, speed,
                       bonusAtk, bonusHp, bonusAtkPercent, bonusHpPercent)
}

/** What is kept: the heroes and the gears of a box. */
data class Box(val heroes: List<Hero> = emptyList(), val gears: List<Gear> = emptyList())

/** The main option a gear of the slot can have, as the game gives them: a weapon attack, a helmet health, an armour
 *  defense, a necklace or a ring one of five percentages of its own, boots one of the three or speed. A gear typed in
 *  against this would be refused whole, with the file it is in, by another reader of Fribbels' files. */
fun mainStatsOf(slot: Slot): List<StatType> = when (slot) {
    Slot.Weapon -> listOf(StatType.Attack)
    Slot.Helmet -> listOf(StatType.Health)
    Slot.Armor -> listOf(StatType.Defense)
    Slot.Necklace -> listOf(StatType.AttackPercent, StatType.HealthPercent, StatType.DefensePercent,
                             StatType.CriticalHitChancePercent, StatType.CriticalHitDamagePercent)
    Slot.Ring -> listOf(StatType.AttackPercent, StatType.HealthPercent, StatType.DefensePercent,
                        StatType.EffectivenessPercent, StatType.EffectResistancePercent)
    Slot.Boots -> listOf(StatType.AttackPercent, StatType.HealthPercent, StatType.DefensePercent, StatType.Speed)
}

/** The sub options a gear of the slot can have: no defense on a weapon, no attack on an armour, speed on the boots as
 *  their main option only. Whether one is the main option's own kind is left to the one showing the list. */
fun subStatsOf(slot: Slot): List<StatType> = StatType.entries.filter { it != StatType.Dac && when (slot) {
    Slot.Weapon -> it != StatType.Defense && it != StatType.DefensePercent
    Slot.Armor -> it != StatType.Attack && it != StatType.AttackPercent
    Slot.Boots -> it != StatType.Speed
    else -> true
} }
