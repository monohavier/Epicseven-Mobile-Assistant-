package com.aliothmoon.maafw.gearopt

import java.util.PriorityQueue

/** One search: a hero, the gears to choose from, how a build is valued, and how many builds are wanted. */
data class Request(
    val hero: Hero,
    val gears: List<Gear>,
    val weights: Weights,
    val constraints: Constraints = Constraints(),
    /** How many builds come back, the best first. */
    val count: Int = 10,
    val timeBudgetNanos: Long = Optimizer.DEFAULT_TIME_BUDGET_NANOS,
    val nodeLimit: Long = Long.MAX_VALUE,
)

/** One combination of six gears with its score. */
data class Build(
    /** The six, in [Slot] order. */
    val gears: List<Gear>,
    val score: Double,
    /** The value the game shows for each stat, in [StatCalculator.TYPES] order. */
    val stats: List<StatValue>,
    /** How many pieces of each set are worn. */
    val sets: Map<GearSet, Int>,
)

/** Why a search stopped before it had looked everywhere. */
enum class Stop { TIME, NODES, CANCELLED }

data class Result(
    val builds: List<Build>,
    /** False when the search stopped early: these are good builds, but better ones may be missing. */
    val complete: Boolean,
    val stoppedFor: Stop?,
    val nodes: Long,
    val nanos: Long,
    val patternsSearched: Int,
    val patternsTotal: Int,
    /** What was left in each slot, in [Slot] order, after the worn-by-another rule and the dominance pruning. */
    val candidates: List<Int>,
)

/**
 * The best combinations of one gear per slot, found exactly where the budget lasts.
 *
 * 1. Slot by slot, the gears another hero wears are left out (unless said otherwise), and so is every gear that
 *    another of the same slot and the same set equals or beats in every stat: wherever the one could go, the other
 *    goes with a score at least as high and every floor at least as well met.
 * 2. The combinations are gone through by "set pattern": which four-piece set is complete (at most one), which
 *    pairs are complete, and how many pieces are left over. A pattern fixes what the sets add, so that in it every
 *    stat of a build is a sum over its gears ([StatCalculator]).
 * 3. In a pattern, the slots are filled fewest-candidates first and the candidates best-score first. A partial
 *    build is left when what it has plus the most the empty slots could add (each one's best, a valid bound because
 *    no weight is negative) cannot pass the worst build kept, or cannot reach a floor.
 *
 * The score of a finished build is [Score.of]; the bound uses the same sum without the caps, which is never lower.
 * The search stops at its time or node budget, or when [cancelled] says so, and says so in [Result.complete].
 */
object Optimizer {
    const val DEFAULT_TIME_BUDGET_NANOS = 20_000_000_000L

    private fun weightsAreFinite(weights: Weights): Boolean = StatType.entries.all { weights[it].isFinite() }

    fun search(
        request: Request,
        cancelled: () -> Boolean = { false },
        onProgress: ((searched: Int, total: Int) -> Unit)? = null,
    ): Result {
        // a flat is a percent of the hero's own stat: with a base of zero the units are not numbers
        require(StatCalculator.canScore(request.hero)) { "영웅의 기본 공격력·생명력·방어력은 0보다 커야 합니다." }
        // and a value that is not a finite number makes every comparison with it false: nothing would be found but noise
        require(StatCalculator.isFinite(request.hero)) { "영웅의 능력치에 숫자가 아닌 값이 있어 순위를 매길 수 없습니다. 목록에서 지우고 다시 추가해 주세요." }
        require(weightsAreFinite(request.weights)) { "가중치에 숫자가 아닌 값이 있어 순위를 매길 수 없습니다. 목표를 다시 골라 주세요." }
        val started = System.nanoTime()
        return Search(request, started + request.timeBudgetNanos, cancelled, started).run(onProgress)
    }

    private class Entry(val score: Double, val gears: IntArray, val order: String)

    private class Search(
        val request: Request,
        val deadline: Long,
        val cancelled: () -> Boolean,
        val started: Long,
    ) {
        private val hero = request.hero
        private val count = maxOf(1, request.count)
        private val constraints = request.constraints
        private val weights = request.weights.madeNonNegative()
        private val weight = weights.toArray()
        private val heroUnits = StatCalculator.heroUnits(hero)
        private val floors: List<Pair<StatType, Double>> = constraints.realMinimums.toList()

        // the gears that can be used, each with what it gives in units and its score
        private val gears = ArrayList<Gear>()
        private val units = ArrayList<DoubleArray>()
        private val gearScore = ArrayList<Double>()
        private val gearOrder = ArrayList<String>()
        private val bySlot = Array(Slot.entries.size) { ArrayList<Int>() }
        private val slotsWith = IntArray(GearSet.entries.size)

        private val heap = PriorityQueue<Entry>(compareBy<Entry> { it.score }.thenByDescending { it.order })
        private var stopped: Stop? = null
        private var nodes = 0L
        /** The clock is asked this often; a node budget is kept exactly. */
        private val checkEvery = if (request.nodeLimit == Long.MAX_VALUE) 4096L else 1L
        private var patternsTotal = 0
        private var patternsSearched = 0

        // the pattern being searched
        private var four: GearSet? = null
        private var bonus = DoubleArray(StatCalculator.COUNT)

        /** What the hero and the pattern's sets add to a build's score, caps aside: the score of a build is this
         *  plus its gears' scores. */
        private var base = 0.0
        private var order = IntArray(Slot.entries.size)
        private var lists = arrayOf<IntArray>()
        private var remainingScore = DoubleArray(Slot.entries.size + 1)
        private var floorIndex = IntArray(0)
        private var floorPercent = IntArray(0)
        private var floorLeast = DoubleArray(0)
        private var floorHave = DoubleArray(0)
        private var remainingFloor = Array(Slot.entries.size + 1) { DoubleArray(0) }

        // the partial build
        private val chosen = arrayOfNulls<Int>(Slot.entries.size)
        private val sum = DoubleArray(StatCalculator.COUNT)
        private var score = 0.0
        private var needFour = 0
        private var needPairs = 0
        private val needPair = IntArray(GearSet.entries.size)
        private var freeLeft = 0
        private val freeUsed = BooleanArray(GearSet.entries.size)

        /** Spare pieces of each four-piece set in the partial build. Four of one set would be its complete set, and
         *  such a build belongs to the pattern that completes it: so at most three are spare pieces here. */
        private val spareFours = IntArray(GearSet.entries.size)

        fun run(onProgress: ((searched: Int, total: Int) -> Unit)?): Result {
            collect()
            // the sets that add the most to the score first: what is found early bounds the rest
            val patterns = patterns().sortedByDescending { pattern ->
                pattern.bonus.indices.sumOf { weight[it] * pattern.bonus[it] }
            }
            patternsTotal = patterns.size
            for (pattern in patterns) {
                if (checkStop()) break
                four = pattern.four
                search(pattern)
                patternsSearched++
                onProgress?.invoke(patternsSearched, patternsTotal)
            }
            val builds = heap.sortedWith(compareByDescending<Entry> { it.score }.thenBy { it.order }).map(::toBuild)
            return Result(
                builds = builds,
                complete = stopped == null,
                stoppedFor = stopped,
                nodes = nodes,
                nanos = System.nanoTime() - started,
                patternsSearched = patternsSearched,
                patternsTotal = patternsTotal,
                candidates = bySlot.map { it.size },
            )
        }

        /** The gears that may be used, the dominated ones out; each with its units and its score. */
        private fun collect() {
            val kept = Array(Slot.entries.size) { ArrayList<Gear>() }
            for (gear in request.gears) {
                if (constraints.isUsable(gear, hero.id)) {
                    require(StatCalculator.isFinite(gear)) {
                        "장비 '${gear.id}'의 능력치에 숫자가 아닌 값이 있어 순위를 매길 수 없습니다. 목록에서 지우고 다시 추가해 주세요."
                    }
                    kept[gear.slot.ordinal].add(gear)
                }
            }
            for (slot in Slot.entries) {
                for (gear in undominated(kept[slot.ordinal])) {
                    val given = StatCalculator.gearUnits(gear, hero)
                    var total = 0.0
                    for (index in weight.indices) total += weight[index] * given[index]
                    val index = gears.size
                    gears.add(gear)
                    units.add(given)
                    gearScore.add(total)
                    gearOrder.add(gear.id)
                    bySlot[slot.ordinal].add(index)
                }
            }
            for (set in GearSet.entries) {
                slotsWith[set.ordinal] = bySlot.count { slot -> slot.any { gears[it].set == set } }
            }
        }

        /** Every pattern the remaining gears could fill, with what its sets add. */
        private fun patterns(): List<Pattern> {
            val present = GearSet.entries.filter { slotsWith[it.ordinal] > 0 }
            val required = constraints.requiredSet?.takeIf { it.pieces == 4 }   // only a four-piece set can be required
            val out = ArrayList<Pattern>()
            if (required == null) {
                addPatterns(null, present.filter { it.pieces == 2 }, 3, out)
            }
            for (set in if (required != null) listOf(required) else present.filter { it.pieces == 4 }) {
                addPatterns(set, present.filter { it.pieces == 2 }, 1, out)
            }
            return out
        }

        private fun addPatterns(four: GearSet?, twoSets: List<GearSet>, mostPairs: Int, out: MutableList<Pattern>) {
            if (four != null && slotsWith[four.ordinal] < 4) return
            val pairs = IntArray(GearSet.entries.size)
            fun take(from: Int, left: Int) {
                add(four, pairs, out)
                if (left == 0) return
                for (index in from until twoSets.size) {
                    pairs[twoSets[index].ordinal]++
                    take(index, left - 1)
                    pairs[twoSets[index].ordinal]--
                }
            }
            take(0, mostPairs)
        }

        private fun add(four: GearSet?, pairs: IntArray, out: MutableList<Pattern>) {
            val pieces = IntArray(GearSet.entries.size)
            if (four != null) pieces[four.ordinal] = 4
            for (set in GearSet.entries) {
                val count = pairs[set.ordinal]               // pairs are made of two-piece sets only, so never of `four`
                if (count > 0 && slotsWith[set.ordinal] < 2 * count) return   // not enough slots have this set
                if (set != four) pieces[set.ordinal] = 2 * count
            }
            out.add(Pattern(four, pairs.clone(), 6 - pieces.sum(), StatCalculator.setUnits(pieces, hero)))
        }

        private class Pattern(val four: GearSet?, val pairs: IntArray, val freeSlots: Int, val bonus: DoubleArray)

        private fun search(pattern: Pattern) {
            bonus = pattern.bonus
            base = 0.0
            for (index in weight.indices) base += weight[index] * (heroUnits[index] + bonus[index])
            val used = GearSet.entries.filter { it == pattern.four || pattern.pairs[it.ordinal] > 0 }.toSet()
            val free = pattern.freeSlots > 0
            lists = Array(Slot.entries.size) { slot ->
                bySlot[slot].filter { free || gears[it].set in used }
                    .sortedWith(compareByDescending<Int> { gearScore[it] }.thenBy { gearOrder[it] })
                    .toIntArray()
            }
            if (lists.any { it.isEmpty() }) return
            order = Slot.entries.indices.sortedBy { lists[it].size }.toIntArray()

            // the most the empty slots can add from each depth on
            remainingScore[Slot.entries.size] = 0.0
            for (depth in Slot.entries.indices.reversed()) {
                val best = lists[order[depth]].firstOrNull()?.let { gearScore[it] } ?: 0.0
                remainingScore[depth] = remainingScore[depth + 1] + best
            }

            // the floors, in units, and what the hero and the sets already give of them
            floorIndex = IntArray(floors.size) { floors[it].first.ordinal }
            floorPercent = IntArray(floors.size) { floors[it].first.percentStat?.ordinal ?: -1 }
            floorLeast = DoubleArray(floors.size) { floors[it].second / scaleOf(floors[it].first) }
            floorHave = DoubleArray(floors.size) { index ->
                val type = floors[index].first
                val percent = type.percentStat
                heroUnits[type.ordinal] + bonus[type.ordinal] + (percent?.let { heroUnits[it.ordinal] + bonus[it.ordinal] } ?: 0.0)
            }
            for (depth in Slot.entries.indices) remainingFloor[depth] = DoubleArray(floors.size)
            remainingFloor[Slot.entries.size] = DoubleArray(floors.size)
            for (depth in Slot.entries.indices.reversed()) {
                for (index in floors.indices) {
                    val best = lists[order[depth]].maxOfOrNull { gives(it, floors[index].first) } ?: 0.0
                    remainingFloor[depth][index] = remainingFloor[depth + 1][index] + best
                }
            }

            for (index in sum.indices) sum[index] = 0.0
            score = 0.0
            needFour = if (pattern.four != null) 4 else 0
            for (set in GearSet.entries) needPair[set.ordinal] = 2 * pattern.pairs[set.ordinal]
            needPairs = 2 * pattern.pairs.sum()
            freeLeft = pattern.freeSlots
            freeUsed.fill(false)
            spareFours.fill(0)
            visit(0)
        }

        private fun scaleOf(type: StatType): Double = StatCalculator.scale(hero, type)

        /** What a gear gives towards a floor: a combat stat takes its percent too. */
        private fun gives(gear: Int, type: StatType): Double {
            val given = units[gear]
            val percent = type.percentStat
            return given[type.ordinal] + (percent?.let { given[it.ordinal] } ?: 0.0)
        }

        private fun visit(depth: Int) {
            // what this could come to, at the very most: what it has, the hero and the sets, and the best of each empty slot
            if (heap.size >= count && base + score + remainingScore[depth] <= heap.peek().score) return
            if (Slot.entries.size - depth < needFour + needPairs) return
            for (index in floorIndex.indices) {
                val stat = floorIndex[index]
                val percent = floorPercent[index]
                val have = floorHave[index] + sum[stat] + (if (percent >= 0) sum[percent] else 0.0)
                if (have + remainingFloor[depth][index] < floorLeast[index] - 1e-9) return
            }
            val list = lists[order[depth]]
            for (gear in list) {
                if (nodes % checkEvery == 0L && checkStop()) return
                nodes++

                // how this piece counts in the pattern: what a complete set still needs first, then a left-over piece
                val set = gears[gear].set
                val setIndex = set.ordinal
                val fourHere = four != null && setIndex == four!!.ordinal && needFour > 0
                val pairHere = !fourHere && set.pieces == 2 && needPair[setIndex] > 0
                var spare = false
                var spareFour = false
                when {
                    fourHere -> needFour--
                    pairHere -> { needPair[setIndex]--; needPairs-- }
                    else -> {
                        if (freeLeft == 0) continue
                        if (set.pieces == 2) {
                            if (freeUsed[setIndex]) continue      // two spare pieces of a pair set would be a pair
                            freeUsed[setIndex] = true
                        } else if (four?.ordinal != setIndex) {
                            if (spareFours[setIndex] >= 3) continue   // four would be the set this build is not here for
                            spareFours[setIndex]++
                            spareFour = true
                        }
                        freeLeft--
                        spare = true
                    }
                }

                val given = units[gear]
                val added = gearScore[gear]
                for (index in sum.indices) sum[index] += given[index]
                score += added
                chosen[depth] = gear
                if (depth == Slot.entries.size - 1) {
                    // complete for this pattern, and every floor reached: the check on the way in only said the
                    // empty slots could have reached it
                    if (needFour == 0 && needPairs == 0 && floorsReached()) offer()
                } else {
                    visit(depth + 1)
                }
                chosen[depth] = null
                score -= added
                for (index in sum.indices) sum[index] -= given[index]

                when {
                    fourHere -> needFour++
                    pairHere -> { needPair[setIndex]++; needPairs++ }
                    spare -> {
                        freeLeft++
                        if (set.pieces == 2) freeUsed[setIndex] = false
                        if (spareFour) spareFours[setIndex]--
                    }
                }
                if (stopped != null) return
            }
        }

        /** Whether the finished build in `chosen` has at least the least of every stat that has one. */
        private fun floorsReached(): Boolean {
            for (index in floorIndex.indices) {
                val stat = floorIndex[index]
                val percent = floorPercent[index]
                val have = floorHave[index] + sum[stat] + (if (percent >= 0) sum[percent] else 0.0)
                if (have < floorLeast[index] - 1e-9) return false
            }
            return true
        }

        /** The finished build in `chosen`, if it is among the best kept so far. */
        private fun offer() {
            val total = DoubleArray(sum.size) { heroUnits[it] + bonus[it] + sum[it] }
            val value = Score.of(total, weights)
            if (heap.size >= count) {
                val worst = heap.peek()
                if (value < worst.score || (value == worst.score && orderKey().compareTo(worst.order) >= 0)) return
                heap.poll()
            }
            heap.add(Entry(value, chosen.copyOf().requireNoNulls().toIntArray(), orderKey()))
        }

        private fun orderKey(): String = chosen.joinToString("|") { gearOrder[it!!] }

        private fun checkStop(): Boolean {
            if (stopped != null) return true
            stopped = when {
                nodes >= request.nodeLimit -> Stop.NODES
                System.nanoTime() >= deadline -> Stop.TIME
                cancelled() -> Stop.CANCELLED
                else -> null
            }
            return stopped != null
        }

        private fun toBuild(entry: Entry): Build {
            val worn = entry.gears.map { gears[it] }.sortedBy { it.slot.ordinal }
            val values = StatCalculator.finalValues(StatCalculator.totalUnits(hero, worn), hero)
            val sets = LinkedHashMap<GearSet, Int>()
            for (gear in worn) sets.merge(gear.set, 1, Int::plus)
            return Build(worn, entry.score, StatCalculator.TYPES.mapIndexed { index, type -> StatValue(type, values[index]) }, sets)
        }

        private fun undominated(list: List<Gear>): List<Gear> {
            val out = ArrayList<Gear>(list.size)
            var lookedAt = 0
            for (group in list.groupBy { it.set }.values) {
                for (gear in group) {
                    // a box far larger than any account's is compared pair by pair before the first pattern is looked
                    // at: a stop is looked for as it goes, or the 20 seconds and the 중지 button would not hold here
                    if (++lookedAt % 256 == 0 && checkStop()) return out
                    if (group.none { other -> other !== gear && dominates(other, gear) }) out.add(gear)
                }
            }
            return out
        }

        /** `better` is at least `gear` in every stat, and more in one. */
        private fun dominates(better: Gear, gear: Gear): Boolean {
            var more = false
            for (index in 0 until StatCalculator.COUNT) {
                if (better.raw[index] < gear.raw[index] - 1e-9) return false
                if (better.raw[index] > gear.raw[index] + 1e-9) more = true
            }
            return more
        }
    }
}
