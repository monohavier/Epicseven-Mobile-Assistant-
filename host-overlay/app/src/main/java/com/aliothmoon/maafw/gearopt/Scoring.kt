package com.aliothmoon.maafw.gearopt

/**
 * What one unit of each stat is worth in a score. A unit is a percent for every stat but speed: a percent on a gear
 * is a percent, and a flat of the three combat stats is a percent of the hero's base stat (StatCalculator). So one
 * weight means the same for "attack" and for "attack %" on every hero. The weights are never negative: that is what
 * lets the search leave a combination out when its best can no longer reach what was found.
 */
data class Weights(
    val attack: Double = 0.0,
    val health: Double = 0.0,
    val defense: Double = 0.0,
    val attackPercent: Double = 0.0,
    val healthPercent: Double = 0.0,
    val defensePercent: Double = 0.0,
    val critChance: Double = 0.0,
    val critDamage: Double = 0.0,
    val effectiveness: Double = 0.0,
    val effectResistance: Double = 0.0,
    val speed: Double = 0.0,
    val dualAttack: Double = 0.0,
) {
    operator fun get(type: StatType): Double = when (type) {
        StatType.Attack -> attack
        StatType.Health -> health
        StatType.Defense -> defense
        StatType.AttackPercent -> attackPercent
        StatType.HealthPercent -> healthPercent
        StatType.DefensePercent -> defensePercent
        StatType.CriticalHitChancePercent -> critChance
        StatType.CriticalHitDamagePercent -> critDamage
        StatType.EffectivenessPercent -> effectiveness
        StatType.EffectResistancePercent -> effectResistance
        StatType.Speed -> speed
        StatType.Dac -> dualAttack
    }

    fun with(type: StatType, value: Double): Weights = when (type) {
        StatType.Attack -> copy(attack = value)
        StatType.Health -> copy(health = value)
        StatType.Defense -> copy(defense = value)
        StatType.AttackPercent -> copy(attackPercent = value)
        StatType.HealthPercent -> copy(healthPercent = value)
        StatType.DefensePercent -> copy(defensePercent = value)
        StatType.CriticalHitChancePercent -> copy(critChance = value)
        StatType.CriticalHitDamagePercent -> copy(critDamage = value)
        StatType.EffectivenessPercent -> copy(effectiveness = value)
        StatType.EffectResistancePercent -> copy(effectResistance = value)
        StatType.Speed -> copy(speed = value)
        StatType.Dac -> copy(dualAttack = value)
    }

    /** The weights as given, with every negative one made zero. */
    fun madeNonNegative(): Weights = StatType.entries.fold(this) { acc, type -> acc.with(type, maxOf(0.0, acc[type])) }

    /** The twelve, in [StatType] order. */
    fun toArray(): DoubleArray = DoubleArray(StatCalculator.COUNT) { this[StatCalculator.TYPES[it]] }

    fun isNothing(): Boolean = StatType.entries.all { this[it] <= 0.0 }

    companion object {
        fun of(values: DoubleArray): Weights = StatType.entries.fold(Weights()) { acc, type -> acc.with(type, values[type.ordinal]) }
    }
}

/** Five ways of valuing stats; every weight can be changed after one is chosen. */
enum class Preset(val label: String, val note: String, val weights: Weights) {
    Dealer(
        "딜러", "공격·치명타·속도",
        Weights(attack = 1.0, attackPercent = 1.0, critChance = 1.5, critDamage = 1.0, speed = 2.0, effectiveness = 0.5, dualAttack = 0.3),
    ),
    Bruiser(
        "브루저", "공격·생명력·속도",
        Weights(attack = 1.0, attackPercent = 1.0, health = 0.4, healthPercent = 0.4, critChance = 1.0, critDamage = 0.7,
                speed = 1.5, effectiveness = 0.5),
    ),
    Tank(
        "탱커", "생명력·방어력·효과 저항",
        Weights(health = 1.0, healthPercent = 1.0, defense = 0.7, defensePercent = 0.7, speed = 1.2, effectResistance = 1.0),
    ),
    Support(
        "서포터", "속도·적중·생명력",
        Weights(health = 0.6, healthPercent = 0.6, defense = 0.3, defensePercent = 0.3, speed = 2.5, effectiveness = 1.0, effectResistance = 0.8),
    ),
    Speed("속도", "속도만", Weights(speed = 1.0)),
}

/** What a build must be: the least value of any stat, and a four-piece set it must complete. */
data class Constraints(
    /** The least final value of a stat, in the stat's own units (percent for a percent); a stat not named has no floor. */
    val minimums: Map<StatType, Double> = emptyMap(),
    /** A four-piece set every build must complete; null for none. */
    val requiredSet: GearSet? = null,
    /** No gear that another hero wears; the hero being optimized keeps what it wears. On unless turned off. */
    val excludeEquipped: Boolean = true,
    /** v0.3.14. The ids of the box's heroes: a wearer named by the game's hero number is one of them only when a
     *  hero here has that number for its id. */
    val inGameHeroIds: Set<String> = emptySet(),
) {
    /** The floors that hold something (one of zero asks for nothing). */
    val realMinimums: Map<StatType, Double> get() = minimums.filterValues { it > 0.0 }

    fun withMinimum(type: StatType, value: Double?): Constraints = copy(minimums = if (value == null || value <= 0.0) minimums - type else minimums + (type to value))

    fun isUsable(gear: Gear, heroId: String): Boolean {
        if (!excludeEquipped) return true
        val wearer = gear.wornBy ?: gear.marks.inGameEquippedId?.takeIf { it in inGameHeroIds } ?: return true
        return wearer == heroId
    }
}

object Score {
    /** The score of a finished build from its total units (StatCalculator.totalUnits): every stat's units times its
     *  own weight — a combat stat's flats as a percent of the hero's base under its weight, its percents (the gear's
     *  and the sets') under the percent's — and crit chance and effect resistance counted up to 100 only. The
     *  weights being none negative, this is never more than the same sum without the caps, which is what the search
     *  bounds a partial build by. */
    fun of(units: DoubleArray, weights: Weights): Double {
        var total = 0.0
        for (type in StatCalculator.TYPES) {
            val value = units[type.ordinal]
            val cap = StatCalculator.capOf(type)
            total += weights[type] * (if (cap != null) minOf(value, cap) else value)
        }
        return total
    }
}
