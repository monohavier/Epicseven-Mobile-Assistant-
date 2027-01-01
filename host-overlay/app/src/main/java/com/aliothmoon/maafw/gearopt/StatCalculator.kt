package com.aliothmoon.maafw.gearopt

/**
 * Epic Seven's stat arithmetic, as Fribbels' StatCalculator has it (read 2026-12-13):
 *
 * - a percent multiplies the hero's base stat; a flat is added after it:
 *   attack = base attack x (1 + attack% / 100) + flat attack
 * - a set bonus that is a percent of a base stat is one more percent of that base (a Health pair is +20% of the
 *   base health, like 20% health on a gear); a pair of a two-piece set counts once for every complete pair, and a
 *   four-piece bonus needs its four pieces. The Speed set's +25% is of the base speed, like flat speed.
 *
 * The engine counts in "units", so that every number of a build is a sum over its gears: a percent is a percent, a
 * flat of the three combat stats is taken as a percent of the hero's base stat ([scale]). The value the game shows
 * for a combat stat is (its units + its percent's units) x its scale ([finalValues]).
 */
object StatCalculator {
    val TYPES: List<StatType> = StatType.entries
    val COUNT: Int = TYPES.size

    /** Crit chance and effect resistance stop at 100% in the game: what is over it is worth nothing in a score. */
    fun capOf(type: StatType): Double? = when (type) {
        StatType.CriticalHitChancePercent, StatType.EffectResistancePercent -> 100.0
        else -> null
    }

    /** Whether a build can be scored for this hero: the three combat flats are taken as a percent of the hero's own
     *  stats, so those have to be above zero (a hero typed in by hand, or one of a file that has no stats, may not be). */
    fun canScore(hero: Hero): Boolean = hero.atk > 0.0 && hero.hp > 0.0 && hero.def > 0.0

    /** Whether every number is a number. A file may carry one that is not finite (`1e999`, or "NaN" as a word), and a
     *  score summed from such a one is nothing: it compares with nothing, so it would be ranked first. */
    fun isFinite(hero: Hero): Boolean = hero.numbers.all { it.isFinite() }

    fun isFinite(gear: Gear): Boolean = gear.numbers.all { it.isFinite() }

    /** One unit of the stat in the stat's own units: the three combat flats are percent of the hero's base. */
    fun scale(hero: Hero, type: StatType): Double = when (type) {
        StatType.Attack -> hero.atk / 100
        StatType.Health -> hero.hp / 100
        StatType.Defense -> hero.def / 100
        else -> 1.0
    }

    /** What the hero is before any gear, in units. */
    fun heroUnits(hero: Hero): DoubleArray = DoubleArray(COUNT) { index ->
        val type = TYPES[index]
        val value = when (type) {
            StatType.Attack -> hero.atk * (1 + hero.bonusAtkPercent / 100) + hero.bonusAtk
            StatType.Health -> hero.hp * (1 + hero.bonusHpPercent / 100) + hero.bonusHp
            StatType.Defense -> hero.def
            StatType.AttackPercent, StatType.HealthPercent, StatType.DefensePercent -> 0.0
            StatType.CriticalHitChancePercent -> hero.critChance
            StatType.CriticalHitDamagePercent -> hero.critDamage
            StatType.EffectivenessPercent -> hero.effectiveness
            StatType.EffectResistancePercent -> hero.effectResistance
            StatType.Speed -> hero.speed
            StatType.Dac -> hero.dualAttack
        }
        value / scale(hero, type)
    }

    /** What a gear gives, in units, for this hero. */
    fun gearUnits(gear: Gear, hero: Hero): DoubleArray = DoubleArray(COUNT) { index -> gear.raw[index] / scale(hero, TYPES[index]) }

    /** What the complete sets give, in units. `pieces[set]` is how many of each set the build wears; pieces over a
     *  complete set (a fifth of a four-piece set, the third of a pair) give nothing. */
    fun setUnits(pieces: IntArray, hero: Hero): DoubleArray {
        val units = DoubleArray(COUNT)
        for (set in GearSet.entries) {
            val bonus = set.bonus ?: continue
            val count = pieces[set.ordinal]
            val times = if (set.pieces == 4) (if (count >= 4) 1 else 0) else count / 2
            if (times == 0) continue
            units[bonus.stat.ordinal] += times * (if (bonus.ofBaseSpeed) hero.speed * bonus.value / 100 else bonus.value)
        }
        return units
    }

    /** The units of a build: the hero's, its complete sets' and its gears', added. */
    fun totalUnits(hero: Hero, gears: Collection<Gear>): DoubleArray {
        val units = heroUnits(hero)
        val pieces = IntArray(GearSet.entries.size)
        for (gear in gears) {
            pieces[gear.set.ordinal]++
            val given = gearUnits(gear, hero)
            for (index in units.indices) units[index] += given[index]
        }
        val sets = setUnits(pieces, hero)
        for (index in units.indices) units[index] += sets[index]
        return units
    }

    /** The value the game shows for each stat, in [TYPES] order. A combat stat takes its percent's units too. */
    fun finalValues(units: DoubleArray, hero: Hero): DoubleArray = DoubleArray(COUNT) { index ->
        val type = TYPES[index]
        val percent = type.percentStat?.let { units[it.ordinal] } ?: 0.0
        (units[index] + percent) * scale(hero, type)
    }
}
