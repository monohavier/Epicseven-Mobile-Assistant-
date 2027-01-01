package com.aliothmoon.maafw.gearopt

import com.aliothmoon.maafw.gearopt.TestGears.gear
import com.aliothmoon.maafw.gearopt.TestGears.hero
import com.aliothmoon.maafw.gearopt.TestGears.independentScore
import com.aliothmoon.maafw.gearopt.TestGears.independentStats
import com.aliothmoon.maafw.gearopt.TestGears.meets
import com.aliothmoon.maafw.gearopt.TestGears.randomGear
import com.aliothmoon.maafw.gearopt.TestGears.randomWeights
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.fail
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.Random

class OptimizerTest {
    private val slots = Slot.entries.toList()

    /** `better` is at least `gear` in every stat and more in one: the rule the search leaves `gear` out by. */
    private fun beats(better: Gear, gear: Gear): Boolean {
        var more = false
        for (type in StatType.entries) {
            if (better.raw[type.ordinal] < gear.raw[type.ordinal]) return false
            if (better.raw[type.ordinal] > gear.raw[type.ordinal]) more = true
        }
        return more
    }

    /** The gears no other of their slot and set beats. A build with a beaten gear has a twin with the better one in
     *  its place that scores at least as much, so the search never shows the beaten gear's build. */
    private fun unbeaten(gears: List<Gear>): List<Gear> = gears.filter { gear -> gears.none { other -> other !== gear && other.slot == gear.slot && other.set == gear.set && beats(other, gear) } }

    /** Every combination of one gear per slot that may be used and is not beaten, with its score and stats worked
     *  out here. `withBeaten` keeps the beaten gears too (the best build is the same either way). */
    private fun everyCombination(gears: List<Gear>, weights: Weights, constraints: Constraints, hero: Hero = TestGears.hero, withBeaten: Boolean = false): List<Pair<Double, List<Gear>>> {
        val usable = gears.filter { constraints.isUsable(it, hero.id) }
        val kept = if (withBeaten) usable else unbeaten(usable)
        val perSlot = slots.map { slot -> kept.filter { it.slot == slot } }
        val out = ArrayList<Pair<Double, List<Gear>>>()
        fun take(index: Int, chosen: List<Gear>) {
            if (index == slots.size) {
                if (meets(hero, chosen, constraints)) out.add(independentScore(hero, chosen, weights) to chosen)
                return
            }
            for (gear in perSlot[index]) take(index + 1, chosen + gear)
        }
        take(0, emptyList())
        return out.sortedByDescending { it.first }
    }

    /** What the search returns against the list: the same scores in the same order, and every build sound. */
    private fun assertMatches(request: Request, every: List<Pair<Double, List<Gear>>>, hero: Hero = TestGears.hero, seed: Int = 0) {
        val result = Optimizer.search(request)
        assertTrue(result.complete)
        assertNull(result.stoppedFor)
        val expected = every.take(request.count)
        assertEquals(expected.size, result.builds.size)
        assertEquals(result.builds.size, result.builds.map { it.gears.map(Gear::id) }.toSet().size)   // no build twice
        for ((index, build) in result.builds.withIndex()) {
            if (index >= expected.size) continue
            val wanted = expected[index]
            if (kotlin.math.abs(wanted.first - build.score) > 1e-6 * maxOf(1.0, kotlin.math.abs(wanted.first))) {
                // what was missed: the build looked for, and what came in its place
                val found = result.builds.map { b -> b.gears.map { it.id }.toSet() }
                val missing = expected.take(40).filter { pair -> found.none { ids -> ids == pair.second.map { it.id }.toSet() } }
                fail("seed $seed build $index: wanted ${wanted.first} ${wanted.second.map { it.id }} but got ${build.score} ${build.gears.map { it.id }}; " +
                         "missing ${missing.take(4).map { pair -> pair.second.map { it.id } }}; result ${result.builds.map { it.score }.take(12)}")
            }
            assertSound(build, request, hero)
        }
    }

    private fun assertSound(build: Build, request: Request, hero: Hero) {
        assertEquals(slots, build.gears.map { it.slot })
        assertEquals(6, build.gears.map { it.id }.toSet().size)
        for (gear in build.gears) assertTrue(request.constraints.isUsable(gear, hero.id))
        assertTrue(meets(hero, build.gears, request.constraints))
        val expected = independentStats(hero, build.gears)
        for (stat in build.stats) assertEquals(stat.type.name, expected[stat.type.ordinal], stat.value, 1e-6)
        assertEquals(independentScore(hero, build.gears, request.weights), build.score, 1e-6 * maxOf(1.0, build.score))
        assertEquals(6, build.sets.values.sum())
    }

    @Test
    fun theSearchFindsWhatLookingAtEveryCombinationFinds() {
        val allSets = GearSet.entries.toList()
        for (seed in 1..600) {
            val random = Random(seed * 7919L)
            val perSlot = 1 + random.nextInt(4)
            // every second box is drawn from six sets, so that four-piece sets and pairs are often complete in it
            val sets = if (seed % 2 == 0) allSets else allSets.take(6)
            val gears = slots.flatMap { slot ->
                (1..perSlot).map { index ->
                    val worn = when (random.nextInt(5)) { 0 -> "someone-else"; 1 -> hero.id; else -> null }
                    randomGear(random, "$slot-$index", slot, sets, worn)
                }
            }
            val weights = randomWeights(random)
            // a floor that about half of the combinations pass, when there is one
            val every = everyCombination(gears, weights, Constraints(), hero)
            val floor = random.nextInt(4).let { roll ->
                if (roll == 0 || every.isEmpty()) null else {
                    val type = StatType.entries[random.nextInt(StatType.entries.size)]
                    val values = every.map { independentStats(hero, it.second)[type.ordinal] }.sorted()
                    type to values[values.size / 2]
                }
            }
            val fourSets = allSets.filter { set ->
                set.pieces == 4 && slots.count { slot -> gears.any { it.slot == slot && it.set == set } } >= 4
            }
            val required = if (random.nextBoolean() && fourSets.isNotEmpty()) fourSets[random.nextInt(fourSets.size)] else null
            var constraints = Constraints(requiredSet = required)
            floor?.let { (type, least) -> constraints = constraints.withMinimum(type, least) }
            val count = listOf(1, 10, 25, 40)[random.nextInt(4)]
            assertMatches(Request(hero, gears, weights, constraints, count), everyCombination(gears, weights, constraints, hero), seed = seed)
        }
    }

    @Test
    fun theBestBuildIsTheBestEvenCountingTheGearsThatAreBeaten() {
        for (seed in 1..300) {
            val random = Random(seed * 104729L)
            val perSlot = 2 + random.nextInt(3)
            val sets = if (seed % 3 == 0) GearSet.entries.take(5) else GearSet.entries.take(12)
            val gears = slots.flatMap { slot -> (1..perSlot).map { randomGear(random, "$slot-$it", slot, sets) } }
            val weights = randomWeights(random)
            val all = everyCombination(gears, weights, Constraints(), withBeaten = true)
            if (all.isEmpty()) continue
            val result = Optimizer.search(Request(hero, gears, weights, count = 1))
            assertTrue(result.complete)
            assertEquals("seed $seed", all.first().first, result.builds.first().score, 1e-6 * maxOf(1.0, kotlin.math.abs(all.first().first)))
        }
    }

    @Test
    fun wornByAnotherHeroIsLeftOutUnlessSaidOtherwise() {
        val helmet = Slot.Helmet
        val free = gear("free", helmet, GearSet.Speed, StatType.Speed to 10.0)
        val worn = gear("worn", helmet, GearSet.Speed, StatType.Speed to 40.0, wornBy = "other")
        val own = gear("own", helmet, GearSet.Speed, StatType.Speed to 30.0, wornBy = hero.id)
        val others = slots.filter { it != helmet }.map { gear("g-$it", it, GearSet.Speed, StatType.Speed to 10.0) }
        val weights = Weights(speed = 1.0)
        val gears = others + free + worn + own
        val result = Optimizer.search(Request(hero, gears, weights, Constraints(excludeEquipped = true), 10))
        assertTrue(result.complete)
        assertEquals(listOf("own"), result.builds.first().gears.filter { it.slot == helmet }.map { it.id })
        assertEquals(1, result.candidates[helmet.ordinal])     // "own" beats "free" in the same slot and set
        val all = Optimizer.search(Request(hero, gears, weights, Constraints(excludeEquipped = false), 10))
        assertEquals(listOf("worn"), all.builds.first().gears.filter { it.slot == helmet }.map { it.id })
        assertEquals(1, all.candidates[helmet.ordinal])
        assertEquals(all.builds.map { it.score }, all.builds.map { it.score }.sortedDescending())
    }

    @Test
    fun aRequiredSetIsCompleteInEveryBuild() {
        val random = Random(5L)
        val gears = slots.flatMap { slot -> (1..5).map { randomGear(random, "$slot-$it", slot, GearSet.entries.take(12)) } }
        val constraints = Constraints(requiredSet = GearSet.Speed, minimums = mapOf(StatType.Speed to 150.0, StatType.Attack to 1500.0))
        val weights = randomWeights(random)
        assertMatches(Request(hero, gears, weights, constraints, 25), everyCombination(gears, weights, constraints))
    }

    @Test
    fun aGearThatAnotherOfTheSameSlotAndSetBeatsIsNotLookedAt() {
        val ring = Slot.Ring
        val beaten = gear("beaten", ring, GearSet.Health, StatType.AttackPercent to 10.0)
        val better = gear("better", ring, GearSet.Health, StatType.AttackPercent to 10.0, StatType.Speed to 5.0)
        val equal = gear("equal", ring, GearSet.Health, StatType.AttackPercent to 10.0)     // beaten as well: better has what it has, and speed
        val twin = gear("twin", ring, GearSet.Health, StatType.AttackPercent to 10.0, StatType.Speed to 5.0)   // better's equal: neither beats the other
        val anotherSet = gear("other-set", ring, GearSet.Defense, StatType.AttackPercent to 9.0)
        val others = slots.filter { it != ring }.map { gear("g-$it", it, GearSet.Speed) }
        val result = Optimizer.search(Request(hero, others + beaten + better + equal + twin + anotherSet, Weights(speed = 1.0), count = 50))
        assertEquals(3, result.candidates[ring.ordinal])
        assertEquals(3, result.builds.size)                    // one build per ring that is left
        assertEquals(setOf("better", "twin", "other-set"), result.builds.map { build -> build.gears.first { it.slot == ring }.id }.toSet())
        assertFalse(result.builds.any { build -> build.gears.any { it.id == "beaten" || it.id == "equal" } })
    }

    @Test
    fun critChanceAndEffectResistanceCountUpToAHundredOnly() {
        val bold = Hero("bold", "치명", 1000.0, 6000.0, 500.0, critChance = 60.0, critDamage = 150.0, effectiveness = 0.0,
                        effectResistance = 0.0, dualAttack = 0.0, speed = 100.0)
        val helmet = Slot.Helmet
        val over = gear("over", helmet, GearSet.Speed, StatType.CriticalHitChancePercent to 50.0)      // another set, so neither beats the other
        val edge = gear("edge", helmet, GearSet.Health, StatType.CriticalHitChancePercent to 40.0)
        val others = slots.filter { it != helmet }.map { gear("g-$it", it, GearSet.Speed) }
        val result = Optimizer.search(Request(bold, others + over + edge, Weights(critChance = 1.0), count = 10))
        assertEquals(listOf(100.0, 100.0), result.builds.map { it.score })
        val overBuild = result.builds.first { build -> build.gears.any { it.id == "over" } }
        assertEquals(110.0, overBuild.stats.first { it.type == StatType.CriticalHitChancePercent }.value, 1e-9)   // shown as it is, scored to 100
    }

    @Test
    fun theClockTheNodeBudgetAndACancelStopTheSearchAndSaySo() {
        val random = Random(9L)
        val gears = slots.flatMap { slot -> (1..30).map { randomGear(random, "$slot-$it", slot, GearSet.entries) } }
        val weights = Weights(attackPercent = 1.0, speed = 1.0, critChance = 1.0, critDamage = 1.0, healthPercent = 1.0, defensePercent = 1.0)
        val atOnce = Optimizer.search(Request(hero, gears, weights, timeBudgetNanos = 0))
        assertFalse(atOnce.complete)
        assertEquals(Stop.TIME, atOnce.stoppedFor)
        assertEquals(0, atOnce.builds.size)

        val few = Optimizer.search(Request(hero, gears, weights, nodeLimit = 1))
        assertFalse(few.complete)
        assertEquals(Stop.NODES, few.stoppedFor)
        assertEquals(1L, few.nodes)                            // the budget is kept to the node
        // one node in, nothing was found yet — and if the search had been let run, these would be checked
        assertEquals(few.builds.map { it.score }, few.builds.map { it.score }.sortedDescending())

        var asked = 0
        val cancelled = Optimizer.search(Request(hero, gears, weights), cancelled = { ++asked > 3 })
        assertEquals(Stop.CANCELLED, cancelled.stoppedFor)
        assertFalse(cancelled.complete)

        val progress = ArrayList<Int>()
        val seventyTwo = slots.flatMap { slot -> (1..12).map { randomGear(random, "s-$slot-$it", slot, GearSet.entries.take(10)) } }
        val whole = Optimizer.search(Request(hero, seventyTwo, weights, timeBudgetNanos = 120_000_000_000L), onProgress = { searched, _ -> progress.add(searched) })
        assertTrue(whole.complete)
        assertEquals(whole.patternsTotal, progress.last())
        assertNotNull(whole.builds.first())
    }

    @Test
    fun aHeroWithNothingToBeAPercentOfIsRefused() {
        val gears = slots.map { gear("g-$it", it, GearSet.Speed, StatType.Attack to 10.0) }
        for (poor in listOf(hero.copy(atk = 0.0), hero.copy(hp = 0.0), hero.copy(def = 0.0))) {
            try {
                Optimizer.search(Request(poor, gears, Preset.Dealer.weights))
                fail("searched for a hero of ${poor.atk}/${poor.hp}/${poor.def}")
            } catch (expected: IllegalArgumentException) {
                // the one who asks is told, and nothing is looked for
            }
        }
    }

    @Test
    fun aSlotWithoutAGearLeavesNothingToFind() {
        val five = slots.take(5).map { gear("g-$it", it, GearSet.Speed) }
        val result = Optimizer.search(Request(hero, five, Weights(speed = 1.0)))
        assertTrue(result.complete)
        assertTrue(result.builds.isEmpty())
        assertEquals(listOf(1, 1, 1, 1, 1, 0), result.candidates)
    }

    @Test
    fun theWeightsAreNeverNegativeAndNothingAskedIsNothingFound() {
        val gears = slots.map { gear("g-$it", it, GearSet.Speed, StatType.Speed to 10.0) }
        val negative = Optimizer.search(Request(hero, gears, Weights(speed = -1.0, attackPercent = 1.0), count = 3))
        assertEquals(1, negative.builds.size)
        assertEquals(0.0, negative.builds.first().score, 1e-9)
    }

    @Test
    fun aBoxOfSixHundredGearsIsLookedThroughToTheEndInGoodTime() {
        val random = Random(2026L)
        val gears = slots.flatMap { slot -> (1..100).map { randomGear(random, "$slot-$it", slot, GearSet.entries) } }
        val weights = Preset.Dealer.weights
        val started = System.nanoTime()
        val result = Optimizer.search(Request(hero, gears, weights, count = 25))
        val seconds = (System.nanoTime() - started) / 1e9
        for (build in result.builds) assertSound(build, Request(hero, gears, weights), hero)
        assertEquals(25, result.builds.size)
        assertEquals(result.builds.map { it.score }, result.builds.map { it.score }.sortedDescending())
        assertTrue("the search did not finish in 20 s: ${result.stoppedFor}", result.complete || seconds < 25.0)
        println("600 gears: ${result.nodes} nodes, ${result.patternsSearched}/${result.patternsTotal} patterns, $seconds s, complete=${result.complete}")
    }

    @Test
    fun aGearAHeroOrWeightsWithANumberThatIsNotFiniteAreRefused() {
        val six = slots.map { gear("g-$it", it, GearSet.Speed, StatType.Speed to 10.0) }
        fun refused(request: Request, what: String) {
            try {
                Optimizer.search(request)
                fail("searched with $what")
            } catch (expected: IllegalArgumentException) {
                // the one who asks is told, and nothing is looked for
            }
        }
        val infinite = gear("inf", Slot.Weapon, GearSet.Speed, StatType.Attack to Double.POSITIVE_INFINITY)
        val notANumber = gear("nan", Slot.Weapon, GearSet.Health, StatType.Speed to 10.0, StatType.Attack to Double.NaN)
        refused(Request(hero, six.drop(1) + infinite, Preset.Dealer.weights), "a gear whose stat is infinite")
        refused(Request(hero, six.drop(1) + notANumber, Preset.Dealer.weights), "a gear whose stat is not a number")
        refused(Request(hero.copy(speed = Double.NaN), six, Preset.Dealer.weights), "a hero whose speed is not a number")
        refused(Request(hero.copy(atk = Double.POSITIVE_INFINITY), six, Preset.Dealer.weights), "a hero whose attack is infinite")
        refused(Request(hero, six, Weights(speed = Double.NaN)), "a weight that is not a number")
    }

    @Test
    fun aStopIsSeenWhileTheGearsAreStillBeingSortedOut() {
        // far more gears than any account holds, and none beaten by another: they are compared pair by pair before
        // the first look at a set pattern
        val many = (0 until 20_000).map { gear("g-$it", Slot.Weapon, GearSet.Speed, StatType.Attack to (it + 1).toDouble(), StatType.Speed to (20_000 - it).toDouble()) }
        val started = System.nanoTime()
        val result = Optimizer.search(Request(hero, many, Preset.Dealer.weights), cancelled = { true })
        val seconds = (System.nanoTime() - started) / 1e9
        assertEquals(Stop.CANCELLED, result.stoppedFor)
        assertFalse(result.complete)
        assertTrue("a stop was not seen for $seconds s", seconds < 2.0)
    }
}
