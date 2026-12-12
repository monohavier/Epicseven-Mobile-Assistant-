package com.aliothmoon.maafw.gearopt

import com.aliothmoon.maafw.gearopt.TestGears.gear
import com.aliothmoon.maafw.gearopt.TestGears.hero
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import kotlinx.serialization.json.Json
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

/** The tab's view model on files in memory: what it reads, what it keeps, and what it says. Every dispatcher is the
 *  test scheduler's, so a step is finished by advancing. */
@OptIn(ExperimentalCoroutinesApi::class)
class GearOptimizerViewModelTest {
    private val scheduler = StandardTestDispatcher()
    private val files = MemoryGearFiles()
    private val other = hero.copy(id = "hero-2", name = "다른 영웅", speed = 90.0)

    @Before
    fun setUp() {
        Dispatchers.setMain(scheduler)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    /** Runs what was started until nothing is left. */
    private fun idle() = scheduler.scheduler.advanceUntilIdle()

    private fun model(): GearOptimizerViewModel = GearOptimizerViewModel(files, io = scheduler, compute = scheduler).also { idle() }

    private fun state(model: GearOptimizerViewModel) = model.uiState.value

    /** Six slots with a few gears each: the weapon alone decides the order (speed). */
    private fun aBox(worn: Boolean = false): Box {
        val weapons = listOf(
            gear("w-slow", Slot.Weapon, GearSet.Speed, StatType.Attack to 100.0, StatType.Speed to 1.0),
            gear("w-fast", Slot.Weapon, GearSet.Health, StatType.Attack to 100.0, StatType.Speed to 30.0, wornBy = if (worn) "someone" else null),
        )
        val rest = Slot.entries.filter { it != Slot.Weapon }.map { gear("g-$it", it, GearSet.Speed, StatType.Speed to 5.0) }
        return Box(listOf(hero, other), weapons + rest)
    }

    private fun settingsOf(): SavedSettings? = files.read(GearFiles.SETTINGS)?.let { Json.decodeFromString(SavedSettings.serializer(), it) }

    @Test
    fun withNothingKeptItStartsEmptyWithTheDealerWeights() {
        val state = state(model())
        assertTrue(state.loaded)
        assertTrue(state.heroes.isEmpty())
        assertTrue(state.gears.isEmpty())
        assertNull(state.hero)
        assertEquals(Preset.Dealer, state.preset)
        assertEquals(Preset.Dealer.weights, state.weights)
        assertEquals(10, state.count)
        assertTrue(state.excludeEquipped)
        assertEquals(Phase.Idle, state.phase)
        assertNull(state.result)
    }

    @Test
    fun theBoxAndTheChoicesComeBackFromTheFiles() {
        files.files[GearFiles.BOX] = FribbelsFormat.write(aBox())
        files.files[GearFiles.SETTINGS] = Json.encodeToString(
            SavedSettings.serializer(),
            SavedSettings(heroId = "hero-2", preset = null, weights = List(12) { 0.0 }.mapIndexed { index, _ -> if (index == StatType.Speed.ordinal) 2.0 else 0.0 },
                          minimums = mapOf("Speed" to 180.0), requiredSet = "Speed", excludeEquipped = false, count = 25),
        )
        val state = state(model())
        assertEquals(2, state.heroes.size)
        assertEquals(7, state.gears.size)
        assertEquals(other, state.hero)
        assertNull(state.preset)
        assertEquals(2.0, state.weights.speed, 0.0)
        assertEquals(0.0, state.weights.attack, 0.0)
        assertEquals(mapOf(StatType.Speed to 180.0), state.minimums)
        assertEquals(GearSet.Speed, state.requiredSet)
        assertFalse(state.excludeEquipped)
        assertEquals(25, state.count)
    }

    @Test
    fun aBoxThatCannotBeReadIsSaidAndLeftAsItIs() {
        files.files[GearFiles.BOX] = "{oops"
        val state = state(model())
        assertTrue(state.loaded)
        assertNotNull(state.problem)
        assertTrue(state.gears.isEmpty())
        assertEquals("{oops", files.files[GearFiles.BOX])
    }

    @Test
    fun aBoxWithNamesUnknownHereSaysHowManyWereLeftOut() {
        files.files[GearFiles.BOX] = """{"items":[{"gear":"Boots","set":"SpeedSet","main":{"type":"Speed","value":40},"id":1},
                                                   {"gear":"Boots","set":"NoSuchSet","main":{"type":"Speed","value":40},"id":2}]}"""
        val state = state(model())
        assertEquals(1, state.gears.size)
        assertTrue(state.problem!!.contains("장비 1개"))
    }

    @Test
    fun aHeroWhoseOwnCombatStatsAreZeroIsNotSearchedFor() {
        // a flat is counted as a percent of the hero's own stat: with nothing to be a percent of there is no answer
        val model = model()
        model.addGear(gear("w", Slot.Weapon, GearSet.Speed, StatType.Attack to 100.0))
        model.addHero(hero.copy(id = "zero", atk = 0.0))
        model.addHero(hero.copy(id = "none", hp = 0.0))
        idle()
        for (id in listOf("zero", "none")) {
            model.chooseHero(id)
            model.consumeMessage()
            model.optimize()
            idle()
            assertEquals(id, "이 영웅의 기본 공격력·생명력·방어력이 0이라 순위를 매길 수 없습니다. 목록에서 지우고 다시 추가해 주세요.", state(model).message)
            assertEquals(id, Phase.Idle, state(model).phase)
            assertNull(state(model).result)
        }
    }

    @Test
    fun withNothingToOptimizeItSaysWhyAndDoesNotSearch() {
        val empty = model()
        empty.optimize()
        idle()
        assertEquals("영웅이 없습니다. 저장 파일을 가져오거나 영웅을 직접 추가해 주세요.", state(empty).message)
        assertEquals(Phase.Idle, state(empty).phase)

        val bare = model()
        bare.addHero(hero)
        idle()
        bare.consumeMessage()
        bare.optimize()
        idle()
        assertEquals("장비가 없습니다. 저장 파일을 가져오거나 장비를 직접 추가해 주세요.", state(bare).message)

        files.files[GearFiles.BOX] = FribbelsFormat.write(aBox())
        val model = GearOptimizerViewModel(files, io = scheduler, compute = scheduler)
        idle()
        model.applyPreset(Preset.Support)
        model.setWeight(StatType.Speed, 0.0)
        model.setWeight(StatType.Health, 0.0)
        model.setWeight(StatType.HealthPercent, 0.0)
        model.setWeight(StatType.Defense, 0.0)
        model.setWeight(StatType.DefensePercent, 0.0)
        model.setWeight(StatType.EffectivenessPercent, 0.0)
        model.setWeight(StatType.EffectResistancePercent, 0.0)
        idle()
        model.optimize()
        idle()
        assertEquals("가중치가 모두 0이라 순위를 매길 수 없습니다. 목표를 골라 주세요.", state(model).message)
        assertEquals(Phase.Idle, state(model).phase)
    }

    @Test
    fun aSearchPutsTheBestFirstAndSaysWhoseItIs() {
        files.files[GearFiles.BOX] = FribbelsFormat.write(aBox())
        val model = model()
        model.chooseHero("hero-2")
        model.optimize()
        assertEquals(Phase.Running, state(model).phase)
        idle()
        val state = state(model)
        assertEquals(Phase.Done, state.phase)
        assertEquals(other, state.resultHero)
        assertTrue(state.result!!.complete)
        assertEquals(state.result!!.builds.map { it.score }, state.result!!.builds.map { it.score }.sortedDescending())
        assertEquals("w-fast", state.result!!.builds.first().gears.first { it.slot == Slot.Weapon }.id)
        assertFalse(state.stale)
    }

    @Test
    fun aChoiceChangedAfterwardsMakesTheResultOutOfDateAndASearchMakesItCurrent() {
        files.files[GearFiles.BOX] = FribbelsFormat.write(aBox())
        val model = model()
        model.optimize()
        idle()
        assertFalse(state(model).stale)
        model.setMinimum(StatType.Speed, 250.0)
        assertTrue(state(model).stale)
        model.optimize()
        assertFalse(state(model).stale)
        idle()
        val state = state(model)
        assertEquals(Phase.Done, state.phase)
        assertTrue(state.result!!.builds.isEmpty())        // nothing is that fast
        assertFalse(state.stale)
        model.setMinimum(StatType.Speed, null)
        model.optimize()
        idle()
        assertTrue(state(model).result!!.builds.isNotEmpty())
    }

    @Test
    fun theChoicesAreKept() {
        val model = model()
        model.chooseHero("hero-2")
        model.applyPreset(Preset.Tank)
        assertEquals(Preset.Tank, state(model).preset)
        model.setWeight(StatType.Speed, 3.5)
        assertNull(state(model).preset)                     // the weights are the user's own now
        model.setMinimum(StatType.CriticalHitChancePercent, 50.0)
        model.setMinimum(StatType.EffectivenessPercent, 0.0)
        model.setMinimum(StatType.Attack, 1200.0)
        model.setMinimum(StatType.Attack, null)
        model.setRequiredSet(GearSet.Destruction)
        model.setExcludeEquipped(false)
        model.setCount(50)
        idle()
        val saved = settingsOf()!!
        assertNull(saved.preset)
        assertEquals("hero-2", saved.heroId)
        assertEquals(StatType.entries.map { state(model).weights[it] }, saved.weights)
        assertEquals(mapOf("CriticalHitChancePercent" to 50.0), saved.minimums)
        assertEquals("Destruction", saved.requiredSet)
        assertFalse(saved.excludeEquipped)
        assertEquals(50, saved.count)

        files.files[GearFiles.BOX] = FribbelsFormat.write(aBox())
        val again = model()
        assertNull(state(again).preset)
        assertEquals(3.5, state(again).weights.speed, 0.0)
        assertEquals(mapOf(StatType.CriticalHitChancePercent to 50.0), state(again).minimums)
        assertEquals(GearSet.Destruction, state(again).requiredSet)
    }

    @Test
    fun whatIsAddedAndRemovedIsKeptInFribbelsFormat() {
        val model = model()
        model.addHero(hero)
        model.addGear(gear("new", Slot.Boots, GearSet.Speed, StatType.Speed to 20.0))
        idle()
        val kept = FribbelsFormat.parse(files.files[GearFiles.BOX]!!).box
        assertEquals(listOf(hero), kept.heroes)
        assertEquals(listOf("new"), kept.gears.map { it.id })

        model.addGear(gear("new", Slot.Ring, GearSet.Health, StatType.Health to 300.0))   // the same id again: it gets its own
        model.addGear(gear("", Slot.Ring, GearSet.Health, StatType.Health to 300.0))
        model.addHero(hero.copy(id = ""))
        idle()
        val state = state(model)
        assertEquals(listOf("new", "1", "2"), state.gears.map { it.id })
        assertEquals(listOf("hero-1", "hero1"), state.heroes.map { it.id })

        model.removeGear("1")
        idle()
        assertEquals(listOf("new", "2"), FribbelsFormat.parse(files.files[GearFiles.BOX]!!).box.gears.map { it.id })
    }

    @Test
    fun aHeroTakenOutLeavesItsGearOnNobody() {
        files.files[GearFiles.BOX] = FribbelsFormat.write(aBox())
        val model = model()
        model.removeHero("hero-2")
        idle()
        val state = state(model)
        assertEquals(listOf(hero), state.heroes)
        assertTrue(state.gears.none { it.wornBy == "hero-2" })
    }

    @Test
    fun aGearWornByAnotherHeroIsLeftOutUntilItIsSaidOtherwise() {
        files.files[GearFiles.BOX] = FribbelsFormat.write(aBox(worn = true))
        val model = model()
        model.setWeight(StatType.Speed, 1.0)
        idle()
        model.optimize()
        idle()
        assertEquals("w-slow", state(model).result!!.builds.first().gears.first { it.slot == Slot.Weapon }.id)
        model.setExcludeEquipped(false)
        model.optimize()
        idle()
        assertEquals("w-fast", state(model).result!!.builds.first().gears.first { it.slot == Slot.Weapon }.id)
    }

    @Test
    fun anImportedFileIsAskedAboutBeforeAnythingChanges() {
        files.files[GearFiles.BOX] = FribbelsFormat.write(Box(listOf(hero), listOf(gear("1", Slot.Boots, GearSet.Speed, StatType.Speed to 1.0))))
        files.picked["content://save"] = FribbelsFormat.write(Box(listOf(other), listOf(gear("1", Slot.Ring, GearSet.Health, StatType.Health to 9.0), gear("7", Slot.Ring, GearSet.Health, StatType.Health to 5.0))))
        val model = model()
        model.importFile("content://save")
        assertEquals(Phase.Idle, state(model).phase)
        idle()
        val asked = state(model).pendingImport
        assertNotNull(asked)
        assertTrue(asked!!.summary.contains("영웅 1명 · 장비 2개"))
        assertTrue(asked.summary.contains("현재 보관함: 영웅 1명 · 장비 1개"))
        assertEquals(listOf("1"), state(model).gears.map { it.id })        // nothing has changed yet
        assertEquals(1, FribbelsFormat.parse(files.files[GearFiles.BOX]!!).box.gears.size)

        model.confirmImport(replace = false)
        idle()
        assertNull(state(model).pendingImport)
        assertEquals(listOf("hero-1", "hero-2"), state(model).heroes.map { it.id })
        assertEquals(Slot.Ring, state(model).gears.first { it.id == "1" }.slot)   // the file's word on the same id
        assertEquals(listOf("1", "7"), FribbelsFormat.parse(files.files[GearFiles.BOX]!!).box.gears.map { it.id })

        model.importFile("content://save")
        idle()
        model.confirmImport(replace = true)
        idle()
        assertEquals(listOf("hero-2"), state(model).heroes.map { it.id })
        assertEquals(listOf("1", "7"), state(model).gears.map { it.id })
    }

    @Test
    fun anImportThatIsDismissedChangesNothing() {
        files.picked["content://save"] = FribbelsFormat.write(Box(listOf(other)))
        val model = model()
        model.importFile("content://save")
        idle()
        model.dismissImport()
        assertNull(state(model).pendingImport)
        assertTrue(state(model).heroes.isEmpty())
    }

    @Test
    fun aFileThatIsNotASaveOrCannotBeOpenedSaysSo() {
        files.picked["content://bad"] = "{not a save"
        val model = model()
        model.importFile("content://bad")
        idle()
        assertNull(state(model).pendingImport)
        assertTrue(state(model).message!!.contains("저장 파일을 읽지 못했습니다"))

        model.consumeMessage()
        model.importFile("content://gone")
        idle()
        assertEquals("파일을 열지 못했습니다. 다시 선택해 주세요.", state(model).message)
    }

    @Test
    fun whatIsExportedIsTheBoxInFribbelsFormat() {
        files.files[GearFiles.BOX] = FribbelsFormat.write(aBox())
        val model = model()
        model.exportTo("content://out")
        idle()
        val written = files.written.single()
        assertEquals("content://out", written.first)
        assertEquals(aBox(), FribbelsFormat.parse(written.second).box)
        assertEquals("내보냈습니다. 영웅 2명 · 장비 7개.", state(model).message)
    }

    @Test
    fun aSearchThatIsCancelledEndsQuietly() {
        files.files[GearFiles.BOX] = FribbelsFormat.write(aBox())
        val model = model()
        model.optimize()
        assertEquals(Phase.Running, state(model).phase)
        model.cancel()
        idle()
        assertEquals(Phase.Idle, state(model).phase)
        assertNull(state(model).result)
    }
}
