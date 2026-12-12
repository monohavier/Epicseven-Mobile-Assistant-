package com.aliothmoon.maafw.gearopt

import java.util.Random
import kotlin.math.min

/** Heroes and gears for the tests, made by hand or at random, and the stats of a build worked out here from the
 *  rules once more, apart from StatCalculator, to check it against. */
object TestGears {
    val hero = Hero(
        id = "hero-1", name = "테스트 영웅", atk = 1000.0, hp = 6000.0, def = 500.0, critChance = 15.0, critDamage = 150.0,
        effectiveness = 0.0, effectResistance = 0.0, dualAttack = 5.0, speed = 100.0,
    )

    fun gear(id: String, slot: Slot, set: GearSet, vararg stats: Pair<StatType, Double>, wornBy: String? = null): Gear = Gear(
        id = id, slot = slot, set = set,
        main = stats.firstOrNull()?.let { StatValue(it.first, it.second) },
        substats = stats.drop(1).map { StatValue(it.first, it.second) },
        equippedById = wornBy,
    )

    private val types = StatType.entries.filter { it != StatType.Dac }

    /** A gear with a main stat and up to four substats of random size (what a level 85 gear at +15 can have, roughly). */
    fun randomGear(random: Random, id: String, slot: Slot, sets: List<GearSet>, wornBy: String? = null): Gear {
        val stats = ArrayList<StatValue>()
        val count = 1 + random.nextInt(4)
        val used = HashSet<StatType>()
        repeat(count) {
            var type = types[random.nextInt(types.size)]
            var tries = 0
            while (!used.add(type) && tries++ < 20) type = types[random.nextInt(types.size)]
            val size = when (type) {
                StatType.Speed -> 5 + random.nextInt(26)
                StatType.AttackPercent, StatType.HealthPercent, StatType.DefensePercent -> 4 + random.nextInt(36)
                StatType.CriticalHitDamagePercent -> 4 + random.nextInt(31)
                StatType.Attack -> 20 + random.nextInt(66) * 5
                StatType.Health -> 100 + random.nextInt(85) * 25
                StatType.Defense -> 10 + random.nextInt(26) * 5
                else -> 4 + random.nextInt(26)
            }
            stats.add(StatValue(type, size.toDouble()))
        }
        return Gear(
            id = id, slot = slot, set = sets[random.nextInt(sets.size)], rank = "Epic", level = 85, enhance = 15,
            main = stats.first(), substats = stats.drop(1), equippedById = wornBy,
        )
    }

    fun randomWeights(random: Random): Weights {
        var weights = Weights()
        for (type in StatType.entries) {
            weights = weights.with(type, when (random.nextInt(4)) { 0 -> 0.0; else -> random.nextInt(30) / 10.0 })
        }
        return weights
    }

    /** The final stats of a build in [StatType] order, from the rules: a percent of the base stat, a flat after it,
     *  and the set bonuses as Fribbels' calculator has them. */
    fun independentStats(hero: Hero, gears: List<Gear>): DoubleArray {
        var attackPercent = 0.0
        var healthPercent = 0.0
        var defensePercent = 0.0
        var attack = 0.0
        var health = 0.0
        var defense = 0.0
        var speed = 0.0
        var crit = 0.0
        var critDamage = 0.0
        var effectiveness = 0.0
        var resistance = 0.0
        var dual = 0.0
        for (gear in gears) {
            for (stat in listOfNotNull(gear.main) + gear.substats) {
                when (stat.type) {
                    StatType.Attack -> attack += stat.value
                    StatType.Health -> health += stat.value
                    StatType.Defense -> defense += stat.value
                    StatType.AttackPercent -> attackPercent += stat.value
                    StatType.HealthPercent -> healthPercent += stat.value
                    StatType.DefensePercent -> defensePercent += stat.value
                    StatType.CriticalHitChancePercent -> crit += stat.value
                    StatType.CriticalHitDamagePercent -> critDamage += stat.value
                    StatType.EffectivenessPercent -> effectiveness += stat.value
                    StatType.EffectResistancePercent -> resistance += stat.value
                    StatType.Speed -> speed += stat.value
                    StatType.Dac -> dual += stat.value
                }
            }
        }
        val count = IntArray(GearSet.entries.size)
        gears.forEach { count[it.set.ordinal]++ }
        fun four(set: GearSet) = count[set.ordinal] >= 4
        fun pairs(set: GearSet) = count[set.ordinal] / 2
        if (four(GearSet.Attack)) attackPercent += 45.0
        if (four(GearSet.Speed)) speed += 0.25 * hero.speed
        if (four(GearSet.Revenge)) speed += 0.12 * hero.speed
        if (four(GearSet.Reversal)) speed += 0.15 * hero.speed
        if (four(GearSet.Weakening)) speed += 0.15 * hero.speed
        if (four(GearSet.Warfare)) healthPercent += 20.0
        if (four(GearSet.Destruction)) critDamage += 60.0
        healthPercent += 20.0 * pairs(GearSet.Health) - 10.0 * pairs(GearSet.Torrent)
        defensePercent += 20.0 * pairs(GearSet.Defense)
        crit += 12.0 * pairs(GearSet.Critical)
        effectiveness += 20.0 * pairs(GearSet.Hit)
        resistance += 20.0 * pairs(GearSet.Resist)
        return doubleArrayOf(
            attack + hero.atk * (1 + attackPercent / 100),
            health + hero.hp * (1 + healthPercent / 100),
            defense + hero.def * (1 + defensePercent / 100),
            attackPercent, healthPercent, defensePercent,
            hero.critChance + crit, hero.critDamage + critDamage, hero.effectiveness + effectiveness,
            hero.effectResistance + resistance, hero.speed + speed, hero.dualAttack + dual,
        )
    }

    /** The score of a build, from the rules. Each stat has its own weight, and the hero's own stat counts too. The
     *  three combat stats are taken without their percents (those have their own weights), as a percent of the
     *  hero's base stat; crit chance and effect resistance count up to 100. */
    fun independentScore(hero: Hero, gears: List<Gear>, weights: Weights): Double {
        val values = independentStats(hero, gears)
        var total = 0.0
        for (type in StatType.entries) {
            val value = when (type) {
                StatType.Attack -> (values[0] - hero.atk * values[3] / 100) / hero.atk * 100
                StatType.Health -> (values[1] - hero.hp * values[4] / 100) / hero.hp * 100
                StatType.Defense -> (values[2] - hero.def * values[5] / 100) / hero.def * 100
                StatType.CriticalHitChancePercent -> min(values[6], 100.0)
                StatType.EffectResistancePercent -> min(values[9], 100.0)
                else -> values[type.ordinal]
            }
            total += weights[type] * value
        }
        return total
    }

    fun meets(hero: Hero, gears: List<Gear>, constraints: Constraints): Boolean {
        val values = independentStats(hero, gears)
        return constraints.realMinimums.all { (type, least) -> values[type.ordinal] >= least - 1e-9 } &&
            (constraints.requiredSet == null || gears.count { it.set == constraints.requiredSet } >= 4)
    }
}
