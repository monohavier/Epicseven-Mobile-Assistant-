package com.aliothmoon.maafw.gearopt

import com.aliothmoon.maafw.gearopt.TestGears.gear
import com.aliothmoon.maafw.gearopt.TestGears.hero
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** v0.3.12: the results of a judgment as the tab lists them — the three tabs, the search, the filters and the sorts
 *  of e7gear's own page, on the gears of the box. */
class GearJudgeListTest {
    private val other = hero.copy(id = "hero-2", name = "다른 영웅")

    private fun result(id: String, category: String?, vararg heroes: String) =
        JudgedGear(id, "", category, "보관 추천", "keep", "recommend", "근거", heroes.map { JudgedHero(it, "빌드", "보관 추천", "속도+속도", "이유", 70.0) })

    /** A result of the very gear, as the agent's files give it: with what tells the gear from another. */
    private fun judged(gear: Gear, category: String?, vararg heroes: String) = result(gear.id, category, *heroes).copy(gear = GearJudge.gearHash(gear))

    private fun line(gear: Gear, category: String?, vararg heroes: String) = Judged(gear, judged(gear, category, *heroes))

    private fun ring(id: String, set: GearSet = GearSet.Speed, enhance: Int = 15, rank: String = "Epic", wornBy: String? = null) = Gear(
        id = id, slot = Slot.Ring, set = set, rank = rank, level = 85, enhance = enhance,
        main = StatValue(StatType.AttackPercent, 60.0),
        substats = listOf(StatValue(StatType.Speed, 20.0), StatValue(StatType.CriticalHitChancePercent, 15.0)),
        equippedById = wornBy,
    )

    private val first = ring("7")
    private val firstJudged = line(first, "keep", "혼돈의 로자리아")
    private val boots = gear("b", Slot.Boots, GearSet.Health, StatType.Health to 2970.0, StatType.DefensePercent to 10.0).copy(rank = "Heroic", enhance = 9)
    private val bootsJudged = line(boots, "dispose", "에스텔")
    private val necklace = gear("n", Slot.Necklace, GearSet.Attack, StatType.CriticalHitDamagePercent to 60.0, StatType.Speed to 5.0, StatType.HealthPercent to 8.0)
        .copy(rank = "Rare", enhance = 0, equippedById = "nobody")
    private val necklaceJudged = line(necklace, "below_score")
    private val lines = listOf(firstJudged, bootsJudged, necklaceJudged)

    /** The same three, all under 보관할 장비: what a search, a filter or a sort is looked at through. */
    private val kept = lines.map { it.copy(result = it.result.copy(category = "keep")) }

    @Test
    fun aGearIsShownWithE7gearsWords() {
        val plain = JudgeCard.of(first, listOf(hero))
        assertEquals("전설 속도 반지", plain.name)
        assertEquals("반지", plain.slotLabel)
        assertEquals("속도", plain.setLabel)
        assertEquals("전설", plain.rankLabel)
        assertEquals("공격력 60%", plain.mainText)                                  // as the site writes an option: its name without the percent sign, the number, the sign
        assertEquals(listOf("속도 20", "치명확률 15%"), plain.substatTexts)
        assertEquals("게임 장비창에서 반지 → 속도 세트 → 주옵션 공격력 60% 순서로 조건을 좁히세요.", plain.searchHint)
        assertEquals("속도 · 반지", plain.heading)
        // v0.3.14: without a score in the file, the in-game score is estimated (25 for a level 85 at +15, 20×2 + 15×1.6)
        // and said to be an estimate; the file's own score is taken as it is
        assertEquals("전설 · Lv.85 +15 · 장비 점수 89(추정)", plain.meta)
        assertNull(plain.score)
        assertEquals(89.0, plain.scoreShown, 0.0)
        assertTrue(plain.scoreEstimated)
        assertFalse(plain.stored)
        assertFalse(plain.locked)
        assertEquals(JudgeOwner("미착용", known = false, equipped = false), plain.owner)

        val scored = JudgeCard.of(ring("8", GearSet.Health, enhance = 12).copy(marks = GearMarks(locked = true, gearScore = 88.5)), listOf(hero))
        assertEquals("전설 체력 반지", scored.name)
        assertEquals("체력", scored.setLabel)
        assertEquals("전설 · Lv.85 +12 · 장비 점수 88.5", scored.meta)
        assertEquals(88.5, scored.score!!, 0.0)
        assertEquals(88.5, scored.scoreShown, 0.0)
        assertFalse(scored.scoreEstimated)
        assertTrue(scored.locked)
        assertTrue(JudgeCard.of(ring("8").copy(marks = GearMarks(inStorage = true)), listOf(hero)).stored)   // EAB's storage mark

        // numbers are written as Korea writes them, with as many decimals as there are
        val big = JudgeCard.of(gear("w", Slot.Helmet, GearSet.Health, StatType.Health to 2970.0, StatType.Speed to 0.5), listOf(hero))
        assertEquals("생명력 2,970", big.mainText)
        assertEquals(listOf("속도 0.5"), big.substatTexts)
        // a rank e7gear has no name for is shown as the file says it, and no rank at all is said so
        assertEquals("Moonlight", JudgeCard.of(necklace.copy(rank = "Moonlight"), listOf(hero)).rankLabel)
        assertEquals("등급 정보 없음 공격 목걸이", JudgeCard.of(necklace.copy(rank = ""), listOf(hero)).name)
    }

    @Test
    fun whoWearsItIsSaidAsFarAsTheBoxKnows() {
        val heroes = listOf(hero, other)
        assertEquals(JudgeOwner("테스트 영웅", known = true, equipped = true), JudgeCard.of(ring("1", wornBy = "hero-1"), heroes).owner)
        assertEquals("착용 · 테스트 영웅", JudgeCard.of(ring("1", wornBy = "hero-1"), heroes).owner.said)
        assertEquals(JudgeOwner("다른 영웅", known = true, equipped = true), JudgeCard.of(ring("1", wornBy = "hero-2"), heroes).owner)
        // worn by someone the box does not have, or in a way the file names without a name: worn all the same
        assertEquals(JudgeOwner("착용 중", known = false, equipped = true), JudgeCard.of(necklace, heroes).owner)
        assertEquals("착용 중", JudgeCard.of(necklace, heroes).owner.said)
        assertEquals("미착용", JudgeOwner("미착용", known = false, equipped = false).said)
        assertEquals(JudgeOwner("착용 중", known = false, equipped = true), JudgeCard.of(ring("1").copy(marks = GearMarks(ownerId = "x")), heroes).owner)
        assertEquals(JudgeOwner("착용 중", known = false, equipped = true), JudgeCard.of(ring("1").copy(marks = GearMarks(ownerUnresolved = true)), heroes).owner)
        // the file itself said who wears it, by name
        assertEquals(JudgeOwner("클로린", known = true, equipped = true), JudgeCard.of(ring("1").copy(marks = GearMarks(equippedByName = "클로린")), heroes).owner)
        // a locked gear that nobody wears is not worn
        assertFalse(JudgeCard.of(ring("1").copy(marks = GearMarks(locked = true)), heroes).owner.equipped)
    }

    @Test
    fun aWearerNamedByTheGamesHeroNumberIsKnownWhenTheBoxHasThatHero() {
        // v0.3.14, EAB's files: its heroes carry the game's hero number as their id, and a gear's `ingameEquippedId` is
        // that number — the wearer is named when the box has the hero, and is only "worn" when it has not
        val ras = hero.copy(id = "111", name = "Ras", atk = 0.0, hp = 0.0, def = 0.0)
        val byNumber = ring("1").copy(marks = GearMarks(inGameEquippedId = "111"))
        assertEquals(JudgeOwner("Ras", known = true, equipped = true), JudgeCard.of(byNumber, listOf(ras)).owner)
        assertEquals("착용 · Ras", JudgeCard.of(byNumber, listOf(ras)).owner.said)
        assertEquals(JudgeOwner("착용 중", known = false, equipped = true), JudgeCard.of(byNumber, listOf(hero, other)).owner)
        // what the box knows by Fribbels' own id comes first
        // what the box knows by Fribbels' own id comes first when it has that hero
        assertEquals(JudgeOwner("테스트 영웅", known = true, equipped = true), JudgeCard.of(ring("1", wornBy = "hero-1").copy(marks = GearMarks(inGameEquippedId = "111")), listOf(hero, ras)).owner)
    }

    @Test
    fun onlyAGearThatIsStillWhatItWasWhenJudgedIsListed() {
        val judgment = Judgment("warlord", "abc", "2026-12-13", "done", 4, 4, null, listOf(
            judged(first, "keep", "혼돈의 로자리아"), judged(boots, "dispose", "에스텔"), judged(necklace, "below_score"),
            judged(ring("9"), "keep"),                                             // a gear gone from the box
        ))
        // in the order of the box, whatever the order they were judged in
        assertEquals(listOf(necklaceJudged, bootsJudged, firstJudged), GearJudgeList.join(listOf(necklace, boots, first), judgment))
        // a gear changed since — enhanced, locked, worn — is not the one that was judged
        val changed = listOf(necklace, boots.copy(enhance = 15), first.copy(marks = GearMarks(locked = true)), first.copy(equippedById = "hero-1"), first.copy(rank = "Heroic"))
        assertEquals(listOf(necklaceJudged), GearJudgeList.join(changed, judgment))
        // a gear under level 85 is never listed, and no judgment is no lines
        assertEquals(emptyList<Judged>(), GearJudgeList.join(listOf(first.copy(level = 84)), judgment))
        assertEquals(emptyList<Judged>(), GearJudgeList.join(listOf(first), null))
        // a result without its gear (an older record) tells no gear
        assertEquals(emptyList<Judged>(), GearJudgeList.join(listOf(first, boots), judgment.copy(results = listOf(result("7", "keep")))))
        // what the engine did not answer is in none of the tabs
        val unanswered = judgment.copy(results = listOf(result("7", null), judged(boots, "dispose", "에스텔")))
        assertEquals(listOf(bootsJudged), GearJudgeList.join(listOf(first, boots), unanswered))
        assertEquals(JudgeCounts(keep = 0, belowScore = 0, dispose = 1), GearJudgeList.counts(GearJudgeList.join(listOf(first, boots), unanswered)))
    }

    @Test
    fun whatWasNotAnsweredOrIsUnderTheLevelIsInNoListHoweverItIsGiven() {
        // a gear the engine did not answer, with what tells its very gear: in none of the tabs
        val unanswered = Judgment("warlord", "abc", "2026-12-13", "done", 1, 1, null, listOf(judged(first, null)))
        assertEquals(emptyList<Judged>(), GearJudgeList.join(listOf(first), unanswered))
        for (tab in JudgeTab.entries) assertEquals(emptyList<Judged>(), GearJudgeList.shown(GearJudgeList.join(listOf(first), unanswered), tab, "", JudgeFilter()))
        assertEquals(JudgeCounts(0, 0, 0), GearJudgeList.counts(GearJudgeList.join(listOf(first), unanswered)))
        // a gear under level 85 is in no list though a result tells its very gear
        val low = first.copy(level = 84)
        val lowJudged = Judgment("warlord", "abc", "2026-12-13", "done", 1, 1, null, listOf(judged(low, "keep")))
        assertEquals(emptyList<Judged>(), GearJudgeList.join(listOf(low), lowJudged))
    }

    @Test
    fun aGearTheFileSaysIsWornInAnyWayIsHiddenWithTheEquipped() {
        val saidWorn = listOf(
            firstJudged,                                                              // on nobody
            line(ring("2", wornBy = "hero-1"), "keep"),                               // a hero of the box
            line(ring("3").copy(marks = GearMarks(inGameEquippedId = "12")), "keep"), // the game's own id, which the box cannot name
            line(ring("4").copy(marks = GearMarks(equippedByName = "루엘")), "keep"),  // a name the box does not know
            line(ring("5").copy(marks = GearMarks(ownerId = "3")), "keep"),
            line(ring("6").copy(marks = GearMarks(ownerUnresolved = true)), "keep"),  // the file says there is an owner it cannot name
            line(ring("8").copy(marks = GearMarks(locked = true)), "keep"),           // locked, which is not worn
        )
        val ids = { filter: JudgeFilter -> GearJudgeList.shown(saidWorn, JudgeTab.Keep, "", filter).map { it.gear.id } }
        assertEquals(listOf("7", "2", "3", "4", "5", "6", "8"), ids(JudgeFilter()))
        assertEquals(listOf("7", "8"), ids(JudgeFilter(hideEquipped = true)))
    }

    @Test
    fun theCountsAreOverWhatIsListedAndEachTabHasItsOwn() {
        assertEquals(JudgeCounts(keep = 1, belowScore = 1, dispose = 1), GearJudgeList.counts(lines))
        assertEquals(JudgeCounts(keep = 3, belowScore = 0, dispose = 0), GearJudgeList.counts(kept))
        assertEquals(listOf(firstJudged), GearJudgeList.shown(lines, JudgeTab.Keep, "", JudgeFilter()))
        assertEquals(listOf(necklaceJudged), GearJudgeList.shown(lines, JudgeTab.BelowScore, "", JudgeFilter()))
        assertEquals(listOf(bootsJudged), GearJudgeList.shown(lines, JudgeTab.Dispose, "", JudgeFilter()))
    }

    @Test
    fun theSearchLooksAtTheSlotTheSetTheWearerTheIdAndTheHeroes() {
        fun found(query: String) = GearJudgeList.shown(kept, JudgeTab.Keep, query, JudgeFilter()).map { it.gear.id }
        assertEquals(listOf("7"), found("속도"))               // the set, in the name
        assertEquals(listOf("7"), found("반지"))
        assertEquals(listOf("n"), found("목걸이"))
        assertEquals(listOf("7"), found("로자리아"))
        assertEquals(listOf("b"), found("에스텔"))
        assertEquals(listOf("7"), found(" 7 "))
        assertEquals(listOf("7"), found("로자리아 "))                // what is typed is trimmed, as on the site: the text does not end with a space
        assertEquals(listOf("n"), found("n "))
        assertEquals(listOf("7"), found("\t로자리아"))
        assertEquals(listOf("7"), found("전설"))
        assertEquals(emptyList<String>(), found("SPEED"))              // what e7gear has a word for is searched by that word
        assertEquals(emptyList<String>(), found("없는 것"))
        assertEquals(listOf("7", "b", "n"), found("   "))
        // the wearer's name, as the box knows it
        val worn = line(ring("5", wornBy = "hero-2"), "keep")
        assertEquals(listOf("5"), GearJudgeList.shown(listOf(worn, firstJudged), JudgeTab.Keep, "다른", JudgeFilter(), listOf(other)).map { it.gear.id })
    }

    @Test
    fun theFiltersAreE7gears() {
        fun ids(filter: JudgeFilter, of: List<Judged> = kept) = GearJudgeList.shown(of, JudgeTab.Keep, "", filter).map { it.gear.id }
        val everything = listOf("7", "b", "n")
        assertEquals(everything, ids(JudgeFilter()))
        assertEquals(listOf("b"), ids(JudgeFilter(slots = setOf(Slot.Boots))))
        assertEquals(listOf("b"), ids(JudgeFilter(sets = setOf(GearSet.Health))))
        assertEquals(listOf("b", "n"), ids(JudgeFilter(mains = setOf(StatType.CriticalHitDamagePercent, StatType.Health))))
        assertEquals(listOf("7", "n"), ids(JudgeFilter(subs = setOf(StatType.Speed, StatType.AttackPercent))))            // one of the chosen is enough; a main option is not a sub
        assertEquals(emptyList<String>(), ids(JudgeFilter(subs = setOf(StatType.DefensePercent, StatType.HealthPercent), minSubs = 4)))   // more asked for than a gear holds
        assertEquals(everything, ids(JudgeFilter(minSubs = 3)))                                                       // asked only once stats are chosen
        // "사용 중인 장비 숨김": worn by a hero of the box, or in any other way the file said
        val worn = listOf(firstJudged, necklaceJudged, line(ring("2", wornBy = "hero-1"), "keep"), line(ring("3").copy(marks = GearMarks(locked = true)), "keep"))
        assertEquals(listOf("7", "3"), ids(JudgeFilter(hideEquipped = true), worn))
        // "최대 강화 장비 숨김" hides what is at +15
        assertEquals(listOf("b", "n"), ids(JudgeFilter(hideMax = true)))
        assertEquals(listOf("b"), ids(JudgeFilter(slots = setOf(Slot.Boots, Slot.Ring), hideMax = true)))
        assertFalse(JudgeFilter().any)
        assertTrue(JudgeFilter(hideMax = true).any)
        assertTrue(JudgeFilter(slots = setOf(Slot.Boots)).any)
    }

    @Test
    fun theSortsAreE7gears() {
        fun ids(sort: JudgeSort, of: List<Judged> = kept, descending: Boolean = true, stat: StatType = StatType.Speed) =
            GearJudgeList.shown(of, JudgeTab.Keep, "", JudgeFilter(sort = sort, descending = descending, sortStat = stat)).map { it.gear.id }
        assertEquals(listOf("7", "b", "n"), ids(JudgeSort.Default))                     // as they were judged, whichever way the order goes
        assertEquals(listOf("7", "b", "n"), ids(JudgeSort.Default, descending = false))
        assertEquals(listOf("7", "b", "n"), ids(JudgeSort.Enhance))                     // +15, +9, +0
        assertEquals(listOf("n", "b", "7"), ids(JudgeSort.Enhance, descending = false))
        assertEquals(listOf("7", "b", "n"), ids(JudgeSort.Rank))                         // 전설, 영웅, 희귀
        assertEquals(listOf("n", "b", "7"), ids(JudgeSort.Rank, descending = false))
        // a rank e7gear has no place for comes last, whichever way the order goes
        val odd = listOf(firstJudged, line(ring("m").copy(rank = "Moonlight"), "keep"))
        assertEquals(listOf("7", "m"), ids(JudgeSort.Rank, odd))
        assertEquals(listOf("7", "m"), ids(JudgeSort.Rank, odd, descending = false))
        // a stat: the sub option's value, and a gear without it last
        assertEquals(listOf("7", "n", "b"), ids(JudgeSort.Substat))                     // 속도 20, 5, none
        assertEquals(listOf("n", "7", "b"), ids(JudgeSort.Substat, descending = false))
        assertEquals(listOf("n", "7", "b"), ids(JudgeSort.Substat, stat = StatType.HealthPercent))   // 8 %, none, none
        // the sets, in the order of a Korean dictionary: 공격, 속도, 체력
        assertEquals(listOf("b", "7", "n"), ids(JudgeSort.Set))
        assertEquals(listOf("n", "7", "b"), ids(JudgeSort.Set, descending = false))
        assertEquals(listOf("7", "b", "n"), ids(JudgeSort.Level))                        // all 85: as they were
        val scored = listOf(line(ring("1").copy(marks = GearMarks(gearScore = 70.0)), "keep"), firstJudged, line(ring("3").copy(marks = GearMarks(gearScore = 90.0)), "keep"))
        // a gear without a score in the file is sorted by the estimate (89), between the two (v0.3.14)
        assertEquals(listOf("3", "7", "1"), ids(JudgeSort.Score, scored))
        assertEquals(listOf("1", "7", "3"), ids(JudgeSort.Score, scored, descending = false))
    }

    @Test
    fun theDayAJudgmentWasMadeIsSaidAsADay() {
        assertEquals("12월 13일 판별", judgedOn("2026-12-13"))
        assertEquals("1월 1일 판별", judgedOn("2027-01-01"))
        assertEquals("", judgedOn(""))
        assertEquals("언제인지 모릅니다 판별", judgedOn("언제인지 모릅니다"))                          // a day that is not one is said as it is
    }

    @Test
    fun aPageIsTwentyGears() {
        val many = (1..45).map { line(ring(it.toString()), "keep") }
        assertEquals(20, GearJudgeList.PAGE)
        assertEquals(20, GearJudgeList.page(many, 0).size)
        assertEquals(5, GearJudgeList.page(many, 2).size)
        assertEquals(listOf("21"), GearJudgeList.page(many, 1).first().let { listOf(it.gear.id) })
        assertEquals(emptyList<Judged>(), GearJudgeList.page(many, 3))
        assertEquals(3, GearJudgeList.pages(many))
        assertEquals(1, GearJudgeList.pages(emptyList()))
    }

    @Test
    fun gearsWithTheSameOptionsAreToldHowManyTheyAre() {
        // "동일한 옵션의 장비 N개가 있습니다": gears that differ in nothing the game shows — not in who wears them or a lock
        val twins = listOf(line(ring("1"), "keep"), line(ring("2"), "keep"), line(ring("3"), "keep"), line(ring("4", wornBy = "hero-1"), "keep"), bootsJudged)
        assertEquals(listOf(4, 4, 4, 4, 1), twins.map { GearJudgeList.alike(twins, it) })
        val two = listOf(firstJudged, line(ring("8").copy(enhance = 14), "keep"))
        assertEquals(listOf(1, 1), two.map { GearJudgeList.alike(two, it) })
        assertEquals(twins.associateWith { if (it === bootsJudged) 1 else 4 }, GearJudgeList.alike(twins))
    }

    @Test
    fun theSearchWorksOnTextsWorkedOutOnce() {
        val texts = GearJudgeList.searchTexts(kept, listOf(other))
        assertEquals(kept.size, texts.size)
        assertTrue(texts[0].contains("로자리아"))
        val once = GearJudgeList.shown(kept, texts, JudgeTab.Keep, "에스텔", JudgeFilter())
        assertEquals(listOf("b"), once.map { it.gear.id })
        assertEquals(GearJudgeList.shown(kept, JudgeTab.Keep, "에스텔", JudgeFilter()), once)
        assertEquals(GearJudgeList.shown(kept, texts, JudgeTab.Keep, "   ", JudgeFilter(sort = JudgeSort.Enhance)).map { it.gear.id }, listOf("7", "b", "n"))
        try {
            GearJudgeList.shown(kept, texts.drop(1), JudgeTab.Keep, "", JudgeFilter())
            throw AssertionError("texts of another list taken")
        } catch (expected: IllegalArgumentException) {
            // the caller says it
        }
    }
}
