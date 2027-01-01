package com.aliothmoon.maafw.gearopt

import java.text.Collator
import java.util.Locale

/** A gear of the box with what was judged of it. */
data class Judged(val gear: Gear, val result: JudgedGear)

/** How many gears are under each of the three tabs. */
data class JudgeCounts(val keep: Int, val belowScore: Int, val dispose: Int) {
    fun of(tab: JudgeTab): Int = when (tab) {
        JudgeTab.Keep -> keep
        JudgeTab.BelowScore -> belowScore
        JudgeTab.Dispose -> dispose
    }
}

/** Who wears a gear, as far as it can be said: [equipped] when the file names an owner in any way, [known] when the
 *  owner's name is known ([label] is that name). */
data class JudgeOwner(val label: String, val known: Boolean, val equipped: Boolean) {
    /** What the card's chip says: "착용 · 이름", "착용 중" or "미착용". */
    val said: String get() = if (!equipped) label else if (known) "착용 · $label" else label
}

/** The filters and the sort of e7gear's results page. Empty sets and false switches are no filter; [minSubs] is asked
 *  only once [subs] has something in it. */
data class JudgeFilter(
    val slots: Set<Slot> = emptySet(),
    val sets: Set<GearSet> = emptySet(),
    val mains: Set<StatType> = emptySet(),
    val subs: Set<StatType> = emptySet(),
    val minSubs: Int = 1,
    /** "사용 중인 장비 숨김". */
    val hideEquipped: Boolean = false,
    /** "최대 강화 장비 숨김": what is at +15 goes. */
    val hideMax: Boolean = false,
    val sort: JudgeSort = JudgeSort.Default,
    val descending: Boolean = true,
    val sortStat: StatType = StatType.Speed,
) {
    val any: Boolean get() = slots.isNotEmpty() || sets.isNotEmpty() || mains.isNotEmpty() || subs.isNotEmpty() || hideEquipped || hideMax

    fun takes(gear: Gear): Boolean =
        (slots.isEmpty() || gear.slot in slots) &&
            (sets.isEmpty() || gear.set in sets) &&
            (mains.isEmpty() || gear.main?.type in mains) &&
            (subs.isEmpty() || gear.substats.count { it.type in subs } >= minSubs) &&
            (!hideEquipped || !gear.worn) &&
            (!hideMax || gear.enhance < 15)
}

/** What one card of the results says of a gear, in e7gear's words (v0.3.12). [heroes] are the box's: they say who
 *  wears it where the file named an owner by its id. */
class JudgeCard(gear: Gear, heroes: List<Hero>) {
    val slotLabel: String = gear.slot.label
    val setLabel: String = gear.set.judged
    val rankLabel: String = GearJudge.rankLabel(gear.rank)
    val name: String = "$rankLabel $setLabel $slotLabel"
    val mainText: String = statText(gear.main)
    val substatTexts: List<String> = gear.substats.map(::statText)
    val searchHint: String = "게임 장비창에서 $slotLabel → $setLabel 세트 → 주옵션 $mainText 순서로 조건을 좁히세요."
    val heading: String = "$setLabel · $slotLabel"
    /** The file's own `gear_score`; null where it has none, and the estimate stands in (v0.3.14). */
    val score: Double? = gear.marks.gearScore
    val scoreEstimated: Boolean = score == null
    val scoreShown: Double = IngameScore.shown(gear)
    val meta: String = "$rankLabel · Lv.${gear.level} +${gear.enhance}" +
        " · 장비 점수 ${GearFormat.number(scoreShown, decimals = 12)}" + (if (scoreEstimated) "(추정)" else "")
    val owner: JudgeOwner = owner(gear, heroes)
    val locked: Boolean = gear.marks.locked
    val stored: Boolean = gear.marks.inStorage
    val gearId: String = gear.id

    companion object {
        fun of(gear: Gear, heroes: List<Hero>) = JudgeCard(gear, heroes)

        /** The site's `Nr`: the stat's name without its percent sign, the number as Korea writes it, the percent sign. */
        internal fun statText(stat: StatValue?): String {
            val label = stat?.type?.judged ?: return "정보 없음"
            return label.removeSuffix("%") + " " + GearFormat.number(stat.value, decimals = 12) + (if (label.endsWith("%")) "%" else "")
        }

        /** The site's `Pr`: worn when the file says so in any of its ways; the name is known when the box has the hero
         *  the file named by id, or when the file itself gave a name. */
        internal fun owner(gear: Gear, heroes: List<Hero>): JudgeOwner {
            if (gear.marks.ownerUnresolved) return JudgeOwner("착용 중", known = false, equipped = true)
            val marks = gear.marks
            val owner = gear.wornBy ?: marks.ownerId ?: marks.equippedBy ?: marks.inGameEquippedId
            // v0.3.14: a wearer named by the game's hero number is known when a hero of the box has it for an id (EAB's files)
            val named = wearerOf(gear, heroes)?.name ?: marks.equippedByName
            return when {
                named != null -> JudgeOwner(named, known = true, equipped = true)
                owner != null || marks.equippedByName != null -> JudgeOwner("착용 중", known = false, equipped = true)
                else -> JudgeOwner("미착용", known = false, equipped = false)
            }
        }
    }
}

/** v0.3.12: the results of a judgment as e7gear's page lists them — its three tabs, its search (a slot, a set, the
 *  wearer, an id, a hero), its filters, its sorts (the sets in the order of a Korean dictionary; what has no value for
 *  the sort last, whichever way the order goes) and its pages of twenty. */
object GearJudgeList {
    const val PAGE = 20

    private val RANKS = listOf("Normal", "Good", "Rare", "Heroic", "Epic")
    private val collation: Collator = Collator.getInstance(Locale.KOREAN)

    /** The gears judged that are still what they were when they were, in the order of the box. A gear that changed
     *  since, that is gone, that is under level 85, or that the engine did not answer, is not among them. */
    fun join(gears: List<Gear>, judgment: Judgment?): List<Judged> =
        join(gears, GearJudge.told(gears), judgment)

    /** The same with what tells the gears apart already made ([GearJudge.told]): quick enough to be made as often as
     *  the judgment changes. */
    fun join(gears: List<Gear>, told: GearJudge.Told, judgment: Judgment?): List<Judged> {
        if (judgment == null) return emptyList()
        val results = HashMap<String, JudgedGear>()
        for (result in judgment.results) {
            if (result.category != null && result.gear.isNotEmpty()) results.putIfAbsent("${result.id}|${result.gear}", result)
        }
        // of the gears [told] tells — those that would be judged — each with the result that tells its very gear
        return gears.mapNotNull { gear -> told.byGear[gear.id]?.let { results["${gear.id}|$it"] }?.let { Judged(gear, it) } }
    }

    fun counts(lines: List<Judged>): JudgeCounts = JudgeCounts(
        keep = lines.count { it.result.category == JudgeTab.Keep.key },
        belowScore = lines.count { it.result.category == JudgeTab.BelowScore.key },
        dispose = lines.count { it.result.category == JudgeTab.Dispose.key },
    )

    /** What the search looks at of each line: the name (its rank, set and slot), the id, the wearer, the heroes judged
     *  for. Worked out once for a list — it takes a moment for a long one — and given to [shown]. */
    fun searchTexts(lines: List<Judged>, heroes: List<Hero>): List<String> = lines.map { searchable(it, heroes) }

    /** What one tab shows, as the site's `L`: the gear under the tab and under the filters, then those the search
     *  finds, then in the order of the sort (as they were judged when none is chosen). */
    fun shown(lines: List<Judged>, tab: JudgeTab, query: String, filter: JudgeFilter, heroes: List<Hero> = emptyList()): List<Judged> =
        shown(lines, searchTexts(lines, heroes), tab, query, filter)

    fun shown(lines: List<Judged>, texts: List<String>, tab: JudgeTab, query: String, filter: JudgeFilter): List<Judged> {
        require(texts.size == lines.size) { "${texts.size} search texts for ${lines.size} results" }
        val wanted = query.trim().lowercase(Locale.ROOT)
        val found = lines.indices.filter { index -> lines[index].result.category == tab.key && filter.takes(lines[index].gear) }
            .filter { index -> wanted.isEmpty() || texts[index].contains(wanted) }
            .map(lines::get)
        if (filter.sort == JudgeSort.Default) return found
        return found.sortedWith { one, other ->
            val first = key(one.gear, filter)
            val second = key(other.gear, filter)
            if (first == null || second == null) {
                (if (first == null) 1 else 0) - (if (second == null) 1 else 0)
            } else {
                val order = if (first is String) collation.compare(first, second as String) else (first as Double).compareTo(second as Double)
                if (filter.descending) -order else order
            }
        }
    }

    /** The site's `mi`: what a gear is sorted by; null for what has none. */
    private fun key(gear: Gear, filter: JudgeFilter): Comparable<*>? = when (filter.sort) {
        JudgeSort.Enhance -> gear.enhance.toDouble()
        JudgeSort.Rank -> RANKS.indexOf(gear.rank).takeIf { it >= 0 }?.toDouble()
        JudgeSort.Substat -> gear.substats.firstOrNull { it.type == filter.sortStat }?.value
        JudgeSort.Level -> gear.level.toDouble()
        JudgeSort.Set -> gear.set.judged
        JudgeSort.Score -> IngameScore.shown(gear)                           // v0.3.14: the file's score, else the estimate
        JudgeSort.Default -> null
    }

    /** Everything the search looks at: the name (its rank, set and slot), the id, the wearer, the heroes judged for. */
    private fun searchable(line: Judged, heroes: List<Hero>): String {
        val card = JudgeCard(line.gear, heroes)
        return (listOf(card.name, card.slotLabel, card.setLabel, card.gearId) + listOfNotNull(card.owner.label.takeIf { card.owner.known }) +
            line.result.heroes.map { it.name }).joinToString(" ").lowercase(Locale.ROOT)
    }

    fun page(shown: List<Judged>, page: Int): List<Judged> = shown.drop(page.coerceAtLeast(0) * PAGE).take(PAGE)

    /** How many pages [shown] takes: one, even when it is empty. */
    fun pages(shown: List<Judged>): Int = ((shown.size + PAGE - 1) / PAGE).coerceAtLeast(1)

    /** How many of [lines] show the same options as [line]'s gear — the game cannot tell them apart, so the wearer and
     *  the lock are to be looked at too. */
    fun alike(lines: List<Judged>, line: Judged): Int = lines.count { signature(it.gear) == signature(line.gear) }

    /** The same for every line of [lines] at once, by line. */
    fun alike(lines: List<Judged>): Map<Judged, Int> {
        val counts = lines.groupingBy { signature(it.gear) }.eachCount()
        return lines.associateWith { counts.getValue(signature(it.gear)) }
    }

    private fun signature(gear: Gear): String {
        val options = listOfNotNull(gear.main) + gear.substats
        return (listOf(gear.rank, gear.slot.name, gear.set.name, gear.level.toString(), gear.enhance.toString()) +
            options.sortedWith(compareBy({ it.type.name }, { it.value })).map { "${it.type.name}=${it.value}" }).joinToString("|")
    }
}
