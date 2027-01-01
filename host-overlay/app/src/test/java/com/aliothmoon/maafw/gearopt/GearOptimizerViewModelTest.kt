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
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.io.IOException
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

/** The tab's view model on files in memory: what it reads, what it keeps, and what it says. Every dispatcher is the
 *  test scheduler's, so a step is finished by advancing. */
@OptIn(ExperimentalCoroutinesApi::class)
class GearOptimizerViewModelTest {
    private val scheduler = StandardTestDispatcher()
    private val files = MemoryGearFiles()
    private val other = hero.copy(id = "hero-2", name = "다른 영웅", speed = 90.0)

    /** What no coroutine of the view model may let go: on a phone an exception that reaches the thread's handler ends the app. */
    private val uncaught = ArrayList<Throwable>()
    private var handlerBefore: Thread.UncaughtExceptionHandler? = null

    @Before
    fun setUp() {
        Dispatchers.setMain(scheduler)
        handlerBefore = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { _, failed -> uncaught.add(failed) }
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
        Thread.setDefaultUncaughtExceptionHandler(handlerBefore)
        assertTrue("an exception was let go: $uncaught", uncaught.isEmpty())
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
            assertEquals(id, "이 영웅은 기본 공격력·생명력·방어력이 없어 순위를 매길 수 없습니다. '영웅 직접 추가'에서 같은 이름으로 능력치를 넣어 주세요.", state(model).message)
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
    fun aGearWornByTheGamesHeroNumberOfAHeroInTheBoxIsLeftOutToo() {
        // v0.3.14: a file may name the wearer by the game's hero number; when a hero of the box has that number for
        // its id, the gear is that hero's — left out for another hero, kept for its own
        val worn = gear("w-fast", Slot.Weapon, GearSet.Health, StatType.Attack to 100.0, StatType.Speed to 30.0).copy(marks = GearMarks(inGameEquippedId = "111"))
        val weapons = listOf(gear("w-slow", Slot.Weapon, GearSet.Speed, StatType.Attack to 100.0, StatType.Speed to 1.0), worn)
        val rest = Slot.entries.filter { it != Slot.Weapon }.map { gear("g-$it", it, GearSet.Speed, StatType.Speed to 5.0) }
        val ras = hero.copy(id = "111", name = "Ras")
        files.files[GearFiles.BOX] = FribbelsFormat.write(Box(listOf(hero, ras), weapons + rest))
        val model = model()
        model.setWeight(StatType.Speed, 1.0)
        model.optimize()
        idle()
        fun weapon() = state(model).result!!.builds.first().gears.first { it.slot == Slot.Weapon }.id
        assertEquals("w-slow", weapon())                                               // worn by another hero of the box
        model.chooseHero("111")
        model.optimize()
        idle()
        assertEquals("w-fast", weapon())                                               // its own wearer keeps it
    }

    @Test
    fun aFileOfEabsGearManagementIsAskedAboutWithTheHeroesItHasNoStatsFor() {
        // v0.3.14: EAB's gear management writes heroes without stats; they are kept, and the asking says how many
        files.picked["content://eab"] = """{"items":[{"gear":"Ring","set":"AttackSet","rank":"Epic","level":85,"enhance":9,"main":{"type":"AttackPercent","value":100},
                                                   "substats":[{"type":"Speed","value":5}],"id":880002,"l":false,"storage":true,"ingameEquippedId":"111"}],
                                      "heroes":[{"id":111,"code":"c1001","name":"Ras","stars":5},{"id":222,"code":"c1002","name":"Ainos"}]}"""
        val model = model()
        model.importFile("content://eab")
        idle()
        val asked = state(model).pendingImport!!
        assertTrue(asked.summary, asked.summary.contains("파일: 영웅 2명(능력치 없음 2명) · 장비 1개"))
        assertFalse(asked.summary.contains("읽지 못한 것"))
        model.confirmImport(replace = true)
        idle()
        assertEquals(listOf("111", "222"), state(model).heroes.map { it.id })
        assertFalse(state(model).heroes.any { StatCalculator.canScore(it) })
        assertTrue(state(model).gears.single().marks.inStorage)
    }

    @Test
    fun aHeroAddedByHandWithTheNameOfOneWithoutStatsFillsThatOne() {
        files.files[GearFiles.BOX] = FribbelsFormat.write(Box(listOf(hero.copy(id = "111", name = "Ras", atk = 0.0, hp = 0.0, def = 0.0)), listOf(
            gear("1", Slot.Weapon, GearSet.Attack, StatType.Attack to 100.0, wornBy = "111"))))
        val model = model()
        model.addHero(hero.copy(id = "", name = "Ras", atk = 1170.0, hp = 5734.0, def = 537.0))
        idle()
        val ras = state(model).heroes.single()
        assertEquals("111", ras.id)                                                     // the same hero, not another of the name: its gear stays on it
        assertEquals(1170.0, ras.atk, 0.0)
        assertTrue(StatCalculator.canScore(ras))
        assertEquals("111", state(model).gears.single().wornBy)
        // one that can be scored already is not written over: the same name makes another hero, as before
        model.addHero(hero.copy(id = "", name = "Ras", atk = 1000.0))
        idle()
        assertEquals(listOf("111", "hero1"), state(model).heroes.map { it.id })
    }

    @Test
    fun aHeroWithoutStatsGoesOutWithoutStats() {
        val ras = hero.copy(id = "111", name = "Ras", atk = 0.0, hp = 0.0, def = 0.0, critChance = 0.0, dualAttack = 0.0, speed = 0.0)
        files.files[GearFiles.BOX] = FribbelsFormat.write(Box(listOf(ras, hero)))
        val model = model()
        model.exportTo("content://out")
        idle()
        val heroes = (Json.parseToJsonElement(files.written.single().second) as JsonObject)["heroes"] as JsonArray
        assertEquals(listOf("id", "name"), (heroes[0] as JsonObject).keys.toList())
        assertEquals(Box(listOf(ras, hero)), FribbelsFormat.parse(files.written.single().second).box)
    }

    @Test
    fun theNewestSetsAreNamedAsTheGameNamesThem() {
        assertEquals(listOf("역습", "개전", "쇠약", "광폭"), listOf(GearSet.Reversal, GearSet.Warfare, GearSet.Weakening, GearSet.Fervor).map { it.label })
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

    @Test
    fun whenTheBoxCannotBeKeptItIsSaidAndWhatWasAddedStays() {
        val troubled = TroubledFiles()
        troubled.failWrites[GearFiles.BOX] = IOException("write failed: ENOSPC (No space left on device)")
        val model = GearOptimizerViewModel(troubled, io = scheduler, compute = scheduler).also { idle() }
        model.addHero(hero)
        idle()
        assertEquals(listOf(hero), state(model).heroes)                       // what was added is still in hand
        assertTrue(state(model).message!!.contains("저장하지 못했습니다"))

        troubled.failWrites[GearFiles.BOX] = IllegalStateException("cannot make /data/user/0/app/files/gearopt")
        model.addGear(gear("w", Slot.Weapon, GearSet.Speed, StatType.Attack to 100.0))
        idle()
        assertEquals(1, state(model).gears.size)
        assertTrue(state(model).message!!.contains("저장하지 못했습니다"))

        troubled.failWrites.clear()                                            // the phone takes it again
        model.removeGear("w")
        idle()
        assertEquals(listOf(hero), FribbelsFormat.parse(troubled.kept.getValue(GearFiles.BOX)).box.heroes)
    }

    @Test
    fun whenTheChoicesCannotBeKeptTheyStillApplyAndItIsSaid() {
        val troubled = TroubledFiles()
        troubled.failWrites[GearFiles.SETTINGS] = IOException("write failed: ENOSPC (No space left on device)")
        val model = GearOptimizerViewModel(troubled, io = scheduler, compute = scheduler).also { idle() }
        model.setCount(50)
        idle()
        assertEquals(50, state(model).count)                                   // the choice is the user's all the same
        assertTrue(state(model).message!!.contains("저장하지 못했습니다"))
    }

    @Test
    fun aBoxOnThePhoneThatCannotBeReadIsSaidAndTheTabOpens() {
        val troubled = TroubledFiles()
        troubled.kept[GearFiles.BOX] = FribbelsFormat.write(aBox())
        troubled.kept[GearFiles.SETTINGS] = Json.encodeToString(SavedSettings.serializer(), SavedSettings(count = 25))
        troubled.failReads[GearFiles.BOX] = IOException("read failed: EIO (I/O error)")
        troubled.failReads[GearFiles.SETTINGS] = IOException("read failed: EIO (I/O error)")
        val state = state(GearOptimizerViewModel(troubled, io = scheduler, compute = scheduler).also { idle() })
        assertTrue(state.loaded)
        assertNotNull(state.problem)
        assertTrue(state.gears.isEmpty())
        assertEquals(10, state.count)                                          // the choices start over
        assertEquals(FribbelsFormat.write(aBox()), troubled.kept[GearFiles.BOX])   // and the file is left as it is
    }

    @Test
    fun aChoiceChangedWhileTheSearchRunsMakesItsResultOutOfDate() {
        files.files[GearFiles.BOX] = FribbelsFormat.write(aBox())
        val model = model()
        model.optimize()
        model.setMinimum(StatType.Speed, 250.0)      // while it runs, with no result yet to be marked
        idle()
        assertEquals(Phase.Done, state(model).phase)
        assertTrue(state(model).stale)               // what came out is for the choices before the change
        assertTrue(state(model).result!!.builds.isNotEmpty())
    }

    @Test
    fun aGearAddedWhileTheSearchRunsMakesItsResultOutOfDate() {
        files.files[GearFiles.BOX] = FribbelsFormat.write(aBox())
        val model = model()
        model.optimize()
        model.addGear(gear("w-new", Slot.Weapon, GearSet.Speed, StatType.Speed to 99.0))
        idle()
        assertTrue(state(model).stale)
        // the search began before it was added: it is in none of the builds, so what is shown is not for the box in hand
        assertTrue(state(model).result!!.builds.none { build -> build.gears.any { it.id == "w-new" } })
    }

    @Test
    fun aPlaceThatRefusesAnExportSaysSo() {
        val troubled = TroubledFiles()
        troubled.kept[GearFiles.BOX] = FribbelsFormat.write(aBox())
        troubled.refusePickedWrites = SecurityException("no grant")
        val model = GearOptimizerViewModel(troubled, io = scheduler, compute = scheduler).also { idle() }
        model.exportTo("content://out")
        idle()
        assertTrue(state(model).message!!.contains("내보내지 못했습니다"))
    }

    @Test
    fun aFileNestedTooDeepIsSaidNotACrash() {
        val troubled = TroubledFiles()
        troubled.picked["content://deep"] = "{\"items\":" + "[".repeat(100_000) + "]".repeat(100_000) + "}"
        val model = GearOptimizerViewModel(troubled, io = scheduler, compute = scheduler).also { idle() }
        model.importFile("content://deep")
        idle()
        assertNull(state(model).pendingImport)
        assertTrue(state(model).message!!.contains("저장 파일을 읽지 못했습니다"))
    }

    @Test
    fun keepsAreMadeOneAtATimeAndTheLastOneIsTheOneKept() {
        Dispatchers.setMain(Dispatchers.Unconfined)                             // real threads: nothing keeps in step but the lock
        val troubled = TroubledFiles()
        val model = GearOptimizerViewModel(troubled, io = Dispatchers.IO, compute = Dispatchers.Default)
        await { model.uiState.value.loaded }
        model.setCount(25)
        model.setCount(50)
        model.setRequiredSet(GearSet.Speed)
        await { troubled.kept[GearFiles.SETTINGS]?.let(::kept)?.let { it.count == 50 && it.requiredSet == "Speed" } == true }
        Thread.sleep(100)                                                       // an older keep landing after a newer one would show here
        val kept = kept(troubled.kept.getValue(GearFiles.SETTINGS))
        assertEquals(50, kept.count)
        assertEquals("Speed", kept.requiredSet)
        assertEquals("writes were in hand at once", 1, troubled.mostInHand.get())
    }

    @Test
    fun aPickedFileTooLargeToBeAGearFileSaysSo() {
        val troubled = TroubledFiles()
        troubled.refusePickedReads = FileTooLargeException(AndroidGearFiles.MOST_BYTES)
        val model = GearOptimizerViewModel(troubled, io = scheduler, compute = scheduler).also { idle() }
        model.importFile("content://video")
        idle()
        assertNull(state(model).pendingImport)
        assertTrue(state(model).message!!.contains("너무 커서"))
    }

    private fun kept(text: String): SavedSettings = Json.decodeFromString(SavedSettings.serializer(), text)

    private fun await(what: () -> Boolean) {
        val until = System.nanoTime() + 20_000_000_000L
        while (!what()) {
            if (System.nanoTime() > until) throw AssertionError("not in time")
            Thread.sleep(5)
        }
    }
}

/** Files that can be told to fail, and that count how many writes were in hand at once. */
private class TroubledFiles : GearFiles {
    val kept = HashMap<String, String>()
    val picked = HashMap<String, String>()
    val failReads = HashMap<String, Exception>()
    val failWrites = HashMap<String, Exception>()
    var refusePickedWrites: Exception? = null
    var refusePickedReads: Exception? = null
    var writesHanded: CountDownLatch? = null
    private val inHand = AtomicInteger()
    val mostInHand = AtomicInteger()

    override fun read(name: String): String? {
        failReads[name]?.let { throw it }
        return kept[name]
    }

    override fun write(name: String, text: String) {
        failWrites[name]?.let { throw it }
        val now = inHand.incrementAndGet()
        mostInHand.updateAndGet { maxOf(it, now) }
        try {
            Thread.sleep(2)
            kept[name] = text
        } finally {
            inHand.decrementAndGet()
            writesHanded?.countDown()
        }
    }

    override fun readPicked(uri: String): String = refusePickedReads?.let { throw it } ?: (picked[uri] ?: throw IOException("no such file: $uri"))

    override fun writePicked(uri: String, text: String) {
        refusePickedWrites?.let { throw it }
        kept[uri] = text
    }
}
