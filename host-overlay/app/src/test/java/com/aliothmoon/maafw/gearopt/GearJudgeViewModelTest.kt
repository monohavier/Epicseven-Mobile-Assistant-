package com.aliothmoon.maafw.gearopt

import androidx.lifecycle.viewModelScope
import com.aliothmoon.maafw.gearopt.TestGears.gear
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.io.IOException

/** v0.3.12: the judgment as the tab runs it — the request written, the task started, what the agent writes watched and
 *  kept, and what is said when it is stopped, cut off or fails. The agent's files and the run session are answered
 *  from a table; every dispatcher is the test scheduler's. */
@OptIn(ExperimentalCoroutinesApi::class)
class GearJudgeViewModelTest {
    private val scheduler = StandardTestDispatcher()
    private val files = MemoryGearFiles()
    private val door = FakeDoor()
    private val uncaught = ArrayList<Throwable>()
    private var handlerBefore: Thread.UncaughtExceptionHandler? = null
    private var model: GearOptimizerViewModel? = null

    @Before
    fun setUp() {
        Dispatchers.setMain(scheduler)
        handlerBefore = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { _, failed -> uncaught.add(failed) }
    }

    @After
    fun tearDown() {
        close()
        Dispatchers.resetMain()
        Thread.setDefaultUncaughtExceptionHandler(handlerBefore)
        assertTrue("an exception was let go: $uncaught", uncaught.isEmpty())
    }

    private fun close() {
        model?.viewModelScope?.cancel()
        model = null
    }

    /** Four gears that are judged and one under level 85 that is not. */
    private val judged = Slot.entries.take(4).map { gear("g-$it", it, GearSet.Speed, StatType.Attack to 100.0) }
    private val box = judged + gear("low", Slot.Ring, GearSet.Health, StatType.Health to 100.0).copy(level = 70)

    /** Runs what was started until nothing is left. Only where nothing goes on for good: a watch never ends by itself. */
    private fun idle() = scheduler.scheduler.advanceUntilIdle()

    private fun run() = scheduler.scheduler.runCurrent()

    /** Lets [millis] pass, running what each moment starts. */
    private fun tick(millis: Long) {
        scheduler.scheduler.advanceTimeBy(millis)
        scheduler.scheduler.runCurrent()
    }

    private fun model(with: ((CoroutineScope) -> GearJudgeDoor)? = { GearJudgeDoor(door, door) }): GearOptimizerViewModel {
        close()
        files.files[GearFiles.BOX] = FribbelsFormat.write(Box(gears = box))
        return GearOptimizerViewModel(files, io = scheduler, compute = scheduler, judge = with).also {
            model = it
            run()
        }
    }

    private fun state() = model!!.uiState.value

    private fun fingerprint() = GearJudge.fingerprint(GearJudge.items(judged))

    private fun written(): List<JsonObject> = door.written.map { Json.parseToJsonElement(it).jsonObject }

    private fun request(): JsonObject = Json.parseToJsonElement(door.request()!!).jsonObject

    private fun saved(): Judgment? = files.read(GearFiles.JUDGMENT)?.let { Json.decodeFromString(Judgment.serializer(), it) }

    /** What the agent comes to say of the n-th gear of the box, for the tests' variety. */
    private fun categoryOf(n: Int): String = listOf("keep", "below_score", "dispose", "keep")[n]

    /** The agent's files as it leaves them for the request on disk: [done] gears judged, each in its tab. */
    private fun theAgentWrites(status: String, done: Int, message: String? = null, run: String? = null) {
        val asked = request()
        val counts = (0 until done).groupingBy { categoryOf(it) }.eachCount()
        fun count(tab: String) = counts[tab] ?: 0
        door.progressText = """{"version": 1, "fingerprint": "${asked["fingerprint"]!!.jsonPrimitive.content}", "grade": "${asked["grade"]!!.jsonPrimitive.content}",
            "judged_on": "2026-12-13", "total": 4, "done": $done, "status": "$status",
            "counts": {"keep": ${count("keep")}, "below_score": ${count("below_score")}, "dispose": ${count("dispose")}}""" +
            (message?.let { ", \"message\": \"$it\"" } ?: "") + (run?.let { ", \"run\": \"$it\"" } ?: "") + "}"
        door.resultsText = (0 until done).joinToString("\n") { """{"id": "${judged[it].id}", "category": "${categoryOf(it)}"}""" }
    }

    /** A judgment from its start to its end, as the agent and the session play it. */
    private fun judgeToEnd(status: String, done: Int, message: String? = null) {
        model!!.startJudgment()
        run()
        door.begin(judging = true)
        run()
        theAgentWrites(status, done, message)
        tick(500)
        door.begin(judging = false)
        run()
    }

    private fun keep(record: Judgment) {
        files.files[GearFiles.JUDGMENT] = Json { encodeDefaults = true }.encodeToString(Judgment.serializer(), record)
    }

    @Test
    fun withoutADoorTheJudgmentIsSaidToBeMissingAndNothingIsStarted() {
        model(with = null)
        val state = state()
        assertNotNull(state.judgeBlocked)
        model!!.startJudgment()
        idle()
        assertTrue(door.written.isEmpty())
        assertEquals(0, door.starts)
    }

    @Test
    fun whatIsOnDiskWhenTheTabOpensIsTheJudgmentItShows() {
        val fingerprint = fingerprint()
        door.putAway(GearJudge.request(judged, JudgeGrade.Emperor, fresh = false))
        door.progressText = """{"version": 1, "fingerprint": "$fingerprint", "grade": "emperor", "judged_on": "2026-12-13", "total": 4, "done": 3, "status": "cancelled",
            "counts": {"keep": 2, "below_score": 0, "dispose": 1}}"""
        door.resultsText = """{"id": "g-Weapon", "category": "keep"}""" + "\n" + """{"id": "g-Helmet", "category": "dispose"}""" + "\n" +
            """{"id": "g-Armor", "category": "keep"}""" + "\n"
        model()
        val state = state()
        val judgment = state.judgment!!
        assertEquals("cancelled", judgment.status)
        assertEquals("emperor", judgment.grade)
        assertEquals(3 to 4, judgment.done to judgment.total)
        assertEquals(listOf("g-Weapon", "g-Helmet", "g-Armor"), judgment.results.map { it.id })
        assertEquals(GearJudge.gearHash(judged[0]), judgment.results[0].gear)
        assertEquals(1, GearJudgeList.counts(GearJudgeList.join(state.gears, judgment)).dispose)
        assertNull(state.judgeRun)
        assertNull(state.judgeBlocked)
    }

    @Test
    fun theRecordTheAppKeptIsShownWhenTheAgentsFolderIsEmpty() {
        val record = Judgment("warlord", "abc", "2026-12-13", "done", 4, 4, null, listOf(JudgedGear("g-Weapon", GearJudge.gearHash(judged[0]), "keep")))
        keep(record)
        model()
        assertEquals(record, state().judgment)
    }

    @Test
    fun theAgentsFilesAreBelievedOverTheRecordTheAppKept() {
        keep(Judgment("warlord", "abc", "2026-12-13", "failed", 4, 1))
        door.putAway(GearJudge.request(judged, JudgeGrade.Warlord, fresh = false))
        door.progressText = """{"version": 1, "fingerprint": "${fingerprint()}", "grade": "warlord", "judged_on": "2026-12-13", "total": 4, "done": 2, "status": "done",
            "counts": {"keep": 2, "below_score": 0, "dispose": 0}}"""
        door.resultsText = ""
        model()
        assertEquals("done", state().judgment!!.status)
    }

    @Test
    fun aRecordThatCannotBeReadIsNoRecordAndIsLeftAsItIs() {
        files.files[GearFiles.JUDGMENT] = "{oops"
        model()
        assertNull(state().judgment)
        assertEquals("{oops", files.read(GearFiles.JUDGMENT))
    }

    @Test
    fun theRequestIsWrittenBeforeTheTaskIsStarted() {
        model()
        val state = state()
        model!!.startJudgment()
        run()
        val asked = written().single()
        assertEquals(listOf("version", "grade", "fingerprint", "items"), asked.keys.toList())
        assertEquals("warlord", asked["grade"]!!.jsonPrimitive.content)
        assertEquals(fingerprint(), asked["fingerprint"]!!.jsonPrimitive.content)
        assertEquals(4, asked["items"]!!.jsonArray.size)                              // the gear under level 85 is not asked about
        assertEquals(1, door.starts)
        assertTrue(state().judgeRun is JudgeRun.Starting)
        assertNull(state().judgment)                                                  // nothing was judged yet
    }

    @Test
    fun theJudgmentIsWatchedAsItGoesAndKeptWhenItEnds() {
        model()
        model!!.startJudgment()
        run()
        door.begin(judging = true)
        run()
        assertTrue(state().judgeRun is JudgeRun.Going)
        theAgentWrites("running", 2)
        tick(500)
        assertEquals(2 to 4, state().judgment!!.let { it.done to it.total })
        assertEquals("running", state().judgment!!.status)
        assertNull(saved())                                                           // nothing is kept of a judgment half way
        theAgentWrites("done", 4)
        tick(500)
        assertEquals(4, state().judgment!!.done)
        assertEquals(JudgeCounts(keep = 2, belowScore = 1, dispose = 1), GearJudgeList.counts(GearJudgeList.join(state().gears, state().judgment)))
        door.begin(judging = false)
        run()
        assertNull(state().judgeRun)
        assertEquals("done", state().judgment!!.status)
        assertEquals(state().judgment, saved())                                       // kept in the app's own file
        assertNull(state().judgeNotice)
        assertEquals(1, door.settles)                                                 // the session is let go once, and only once
    }

    @Test
    fun whatTheAgentWroteOfAnEarlierJudgmentIsNotShownAsTheOneAskedForNow() {
        // the day's judgment, whole, on disk — and with it what tells that it was another judgment's
        door.putAway(GearJudge.request(judged, JudgeGrade.Warlord, fresh = false))
        theAgentWrites("done", 4, run = "run-1")
        model()
        assertEquals(JudgeButton.Again, state().judgeButton)
        assertEquals(4, state().judgment!!.done)
        model!!.startJudgment()                                                       // asked to judge again
        run()
        door.begin(judging = true)
        tick(500)
        tick(500)
        tick(500)                                                                    // looked at thrice: the agent has not written yet
        assertEquals(JudgeRun.Going, state().judgeRun)
        assertNull("the last judgment's numbers are not this one's", state().judgment)
        assertEquals(JudgeCounts(0, 0, 0), GearJudgeList.counts(state().judgeLines))
        // the agent's first word is where this judgment stands
        theAgentWrites("running", 0, run = "run-2")
        tick(500)
        assertEquals(0 to 4, state().judgment!!.let { it.done to it.total })
        theAgentWrites("done", 4, run = "run-2")
        tick(500)
        door.begin(judging = false)
        run()
        assertEquals("done", state().judgment!!.status)
        assertEquals(4, state().judgment!!.done)
        assertNull(state().judgeNotice)
        assertEquals(1, door.settles)
    }

    @Test
    fun aJudgmentGoneOnWithKeepsSayingWhereItStoppedUntilTheAgentWrites() {
        door.putAway(GearJudge.request(judged, JudgeGrade.Warlord, fresh = false))
        theAgentWrites("cancelled", 2, run = "run-1")
        model()
        assertEquals(JudgeButton.GoOn, state().judgeButton)
        model!!.startJudgment()
        run()
        door.begin(judging = true)
        tick(500)
        assertEquals("cancelled" to 2, state().judgment!!.let { it.status to it.done })   // what was judged is still what is shown
        theAgentWrites("done", 4, run = "run-2")
        tick(500)
        door.begin(judging = false)
        run()
        assertEquals("done", state().judgment!!.status)
        assertEquals(4, state().judgment!!.results.size)
    }

    @Test
    fun aTaskThatEndsWithTheAgentWritingNothingOfTheJudgmentIsSaidSo() {
        door.putAway(GearJudge.request(judged, JudgeGrade.Warlord, fresh = false))
        theAgentWrites("done", 4, run = "run-1")
        model()
        model!!.startJudgment()
        run()
        door.begin(judging = true)
        tick(500)
        door.begin(judging = false)                                                   // ended without the agent's writing a word
        run()
        assertNull(state().judgeRun)
        assertNull("the last judgment's result is not given as this one's", state().judgment)
        assertEquals("판별이 끝났지만 에이전트가 이번 판별의 진행을 적지 않았습니다. 작업 탭의 로그를 확인한 뒤 다시 시작해 주세요.", state().judgeNotice)
        assertEquals(JudgeButton.Start, state().judgeButton)
        assertEquals(1, door.settles)
        assertNull(saved())                                                           // and nothing of it is kept over the last judgment
        // the files on disk are read again as they are when the tab is opened anew
        model()
        assertEquals(4, state().judgment!!.done)
    }

    @Test
    fun whatTheAgentWroteOfAnotherRequestIsSaidUnreadNotUnwritten() {
        // the agent did write in this run, but of another request: that is a file the tab cannot read, not a judgment
        // that never wrote
        door.putAway(GearJudge.request(judged, JudgeGrade.Warlord, fresh = false))
        theAgentWrites("done", 4, run = "run-1")
        model()
        model!!.startJudgment()
        run()
        door.begin(judging = true)
        tick(500)                                                                    // still the earlier judgment's
        door.progressText = door.progressText!!.replace("\"run\": \"run-1\"", "\"run\": \"run-2\"").replace("\"fingerprint\":", "\"fingerprint_x\":")
        tick(500)
        assertNull(state().judgment)
        door.begin(judging = false)
        run()
        assertEquals("판별 결과를 읽지 못했습니다. 다시 시작해 주세요.", state().judgeNotice)
    }

    @Test
    fun whatThisJudgmentWroteOfAnotherRequestIsSaidUnreadNotUnwritten() {
        // the earlier judgment's word is seen first — so "the agent wrote nothing of this judgment" is what the tab is
        // ready to say — and then this judgment does write, whole and in its own run, but of another request than the
        // one on disk: that is a file the tab cannot read, not a judgment that never wrote
        door.putAway(GearJudge.request(judged, JudgeGrade.Warlord, fresh = false))
        theAgentWrites("done", 4, run = "run-1")
        model()
        model!!.startJudgment()
        run()
        door.begin(judging = true)
        tick(500)                                                                    // still the earlier judgment's
        theAgentWrites("running", 2, run = "run-2")
        door.progressText = door.progressText!!.replace("\"fingerprint\": \"", "\"fingerprint\": \"another-box")
        tick(500)
        assertNull(state().judgment)
        door.begin(judging = false)
        run()
        assertEquals("판별 결과를 읽지 못했습니다. 다시 시작해 주세요.", state().judgeNotice)
        assertEquals(1, door.settles)
    }

    @Test
    fun aProgressThatDoesNotSayWhichJudgmentWroteItIsTakenAsItIs() {
        door.putAway(GearJudge.request(judged, JudgeGrade.Warlord, fresh = false))
        theAgentWrites("done", 4)                                                     // no `run` in it: nothing tells it from this judgment's
        model()
        model!!.startJudgment()
        run()
        door.begin(judging = true)
        tick(500)
        assertEquals(4, state().judgment!!.done)
        door.begin(judging = false)
        run()
        assertEquals("done", state().judgment!!.status)
    }

    @Test
    fun aStopKeepsWhatWasJudgedAndTheNextStartGoesOnFromThere() {
        model()
        model!!.startJudgment()
        run()
        door.begin(judging = true)
        run()
        theAgentWrites("running", 2)
        tick(500)
        model!!.stopJudgment()
        assertEquals(1, door.stops)
        theAgentWrites("cancelled", 2)
        tick(500)
        door.begin(judging = false)
        run()
        assertNull(state().judgeRun)
        assertEquals("cancelled", state().judgment!!.status)
        assertEquals(2, state().judgment!!.results.size)
        assertNotNull(state().judgeNotice)
        assertEquals(state().judgment, saved())
        // "이어서 판별": the same box and the same grade, asked of as they were — the agent goes on from where it stopped
        model!!.startJudgment()
        run()
        assertFalse(request().containsKey("fresh"))
        assertEquals(fingerprint(), request()["fingerprint"]!!.jsonPrimitive.content)
        assertEquals(2, state().judgment!!.results.size)                              // what was judged is still shown while it goes on
        assertEquals(2, door.starts)
    }

    @Test
    fun aStopBeforeTheTaskIsSeenGoingOnAsksTheSessionForNothing() {
        model()
        model!!.startJudgment()
        run()
        model!!.stopJudgment()
        assertEquals(0, door.stops)                                                   // there is nothing yet that could be stopped
    }

    @Test
    fun aJudgmentThatIsDoneIsJudgedAgainOnlyWhenAskedSo() {
        model()
        judgeToEnd("done", 4)
        assertEquals("done", state().judgment!!.status)
        model!!.startJudgment()
        run()
        assertEquals(true, request()["fresh"]!!.jsonPrimitive.content.toBoolean())
        assertNull(state().judgment)                                                  // the old answer is not shown as the new one's
    }

    @Test
    fun anotherGradeIsAnotherJudgmentAndNotAGoingOn() {
        model()
        judgeToEnd("cancelled", 2)
        model!!.chooseJudgeGrade(JudgeGrade.Legend)
        model!!.startJudgment()
        run()
        val asked = request()
        assertEquals("legend", asked["grade"]!!.jsonPrimitive.content)
        assertFalse(asked.containsKey("fresh"))
        assertNull(state().judgment)
        val settings = Json.decodeFromString(SavedSettings.serializer(), files.read(GearFiles.SETTINGS)!!)
        assertEquals(JudgeGrade.Legend, JudgeGrade.entries.first { it.key == settings.judgeGrade })
    }

    @Test
    fun aBoxChangedIsNotTakenForTheOneJudged() {
        model()
        judgeToEnd("done", 4)
        val was = fingerprint()
        model!!.addGear(gear("new", Slot.Ring, GearSet.Speed, StatType.Attack to 100.0))
        run()
        model!!.startJudgment()
        run()
        val asked = request()
        assertFalse("it is a new judgment, not the old one again", asked.containsKey("fresh"))
        assertTrue("the box changed but its fingerprint did not", asked["fingerprint"]!!.jsonPrimitive.content != was)
    }

    @Test
    fun aFailedJudgmentSaysWhyInItsWords() {
        model()
        judgeToEnd("failed", 0, message = "메모리가 부족해 판별을 시작하지 못했습니다. 다른 앱을 끄고 다시 시도하세요.")
        assertNull(state().judgeRun)
        assertEquals("failed", state().judgment!!.status)
        assertTrue(state().judgeNotice!!.contains("메모리가 부족해 판별을 시작하지 못했습니다. 다른 앱을 끄고 다시 시도하세요."))
        assertEquals(state().judgment, saved())
    }

    @Test
    fun aRunThatEndsWithTheAgentStillWritingIsSaidToBeCutOffAndCanBeGoneOnWith() {
        model()
        model!!.startJudgment()
        run()
        door.begin(judging = true)
        run()
        theAgentWrites("running", 2)
        tick(500)
        door.begin(judging = false)                                                  // the agent died: its progress still says running
        run()
        assertNull(state().judgeRun)
        assertEquals("running", state().judgment!!.status)
        assertEquals(2, state().judgment!!.done)
        assertNotNull(state().judgeNotice)
        assertEquals(state().judgment, saved())
        // what was judged is kept for going on with: the next start does not ask to judge again
        model!!.startJudgment()
        run()
        assertFalse(request().containsKey("fresh"))
    }

    @Test
    fun whatTheSessionSaidAloneEndsAStartThatDidNotBegin() {
        model()
        model!!.startJudgment()
        run()
        assertTrue(state().judgeRun is JudgeRun.Starting)
        door.say("Shizuku 가 연결되어 있지 않습니다")
        run()
        assertNull(state().judgeRun)
        assertEquals("Shizuku 가 연결되어 있지 않습니다", state().judgeNotice)
        assertEquals(1, door.settles)                                                 // nothing more will come of that start
    }

    @Test
    fun aStartThatIsNeverSeenGoingOnIsGivenUpAfterAWhileAndFollowedIfItBeginsLater() {
        model()
        model!!.startJudgment()
        run()
        tick(29_000)
        assertTrue(state().judgeRun is JudgeRun.Starting)
        tick(2_000)
        assertNull(state().judgeRun)
        assertNotNull(state().judgeNotice)
        assertEquals(0, door.settles)                                                 // a question of the session's may still be open
        // a confirmation the user gave late: the judgment goes on all the same, and the tab follows it
        door.begin(judging = true)
        run()
        assertNull(state().judgeNotice)
        assertTrue(state().judgeRun is JudgeRun.Going)
        theAgentWrites("done", 4)
        tick(500)
        door.begin(judging = false)
        run()
        assertEquals("done", state().judgment!!.status)
        assertEquals(state().judgment, saved())
        assertEquals(1, door.settles)
    }

    @Test
    fun whatTheSessionBlocksIsSaidAndNothingIsStarted() {
        model()
        door.block("다른 작업이 실행 중입니다.")
        run()
        assertEquals("다른 작업이 실행 중입니다.", state().judgeBlocked)
        model!!.startJudgment()
        run()
        assertEquals(0, door.starts)
        assertTrue(door.written.isEmpty())
        door.block(null)
        run()
        assertNull(state().judgeBlocked)
    }

    @Test
    fun aSecondPressWhileOneStartsStartsNothing() {
        model()
        model!!.startJudgment()
        run()
        model!!.startJudgment()
        run()
        assertEquals(1, door.written.size)
        assertEquals(1, door.starts)
    }

    @Test
    fun nothingToJudgeIsSaidAndNothingIsWritten() {
        model()
        for (gear in state().gears) model!!.removeGear(gear.id)
        model!!.addGear(gear("young", Slot.Weapon, GearSet.Speed, StatType.Attack to 100.0).copy(level = 50))
        run()
        model!!.startJudgment()
        run()
        assertTrue(door.written.isEmpty())
        assertEquals(0, door.starts)
        assertTrue(state().message!!, state().message!!.contains("85레벨"))
    }

    @Test
    fun aRequestThatCannotBeWrittenIsSaidAndTheTaskIsNotStarted() {
        model()
        door.refuseWrites = true
        model!!.startJudgment()
        run()
        assertEquals(0, door.starts)
        assertNull(state().judgeRun)
        assertTrue(state().message!!, state().message!!.contains("쓰지 못했습니다"))
    }

    @Test
    fun whileAJudgmentGoesOnTheResultsAreReadEveryFourthLookAndNotAtEveryOne() {
        // the progress is a small file and says how far the judgment got, so it is looked at every half second; the
        // results are the whole file (600 gears are 200 KB, 20,000 are 7 MB), and while the judgment goes on they are
        // read every fourth look. How far it got is shown at every look all the same, and a look that goes on with
        // what was read keeps the progress it was read with: the fourth look reads what changed since the first even
        // though nothing changed since the third
        model()
        model!!.startJudgment()
        run()
        door.begin(judging = true)
        run()
        val reads = door.resultsReads
        val said = listOf(1, 2, 3, 3, 4, 4, 4, 4, 4)                                   // how far the agent says it got at each look
        val results = listOf(1, 1, 1, 3, 3, 3, 3, 4, 4)                                // what the tab has at each look
        for (look in 1..9) {
            theAgentWrites("running", said[look - 1], run = "r${said[look - 1]}")     // the same progress written again reads the same
            tick(500)
            assertEquals(said[look - 1], state().judgment!!.done)
            assertEquals("look $look", results[look - 1], state().judgment!!.results.size)
        }
        assertTrue("the results were read ${door.resultsReads - reads} times in nine looks", door.resultsReads - reads <= 3)
        assertEquals(listOf("keep", "below_score", "dispose", "keep"), GearJudgeList.join(state().gears, state().judgment).map { it.result.category })
    }

    @Test
    fun theEndOfAJudgmentIsReadAtOnceWhateverTheLook() {
        model()
        model!!.startJudgment()
        run()
        door.begin(judging = true)
        run()
        theAgentWrites("running", 1, run = "r1")
        tick(500)
        theAgentWrites("running", 2, run = "r2")
        tick(500)
        theAgentWrites("done", 4, run = "r3")
        tick(500)                                                                     // the third look: not one that reads a going judgment
        val judgment = state().judgment!!
        assertEquals("done" to 4, judgment.status to judgment.done)
        assertEquals(4, judgment.results.size)
        assertEquals(JudgeCounts(keep = 2, belowScore = 1, dispose = 1), GearJudgeList.counts(GearJudgeList.join(state().gears, judgment)))
    }

    @Test
    fun aJudgmentGoingOnIsKeptOnceInAWhileNotEveryFewSeconds() {
        // what was judged so far is kept from time to time while it goes on (half a minute), so that little is lost if
        // the app goes — not every few seconds: the kept file is the whole results. Until v0.3.12's last build it was
        // never kept while it went on: the looks were counted only for the slow looks
        model()
        model!!.startJudgment()
        run()
        door.begin(judging = true)
        run()
        for (look in 1..58) {
            theAgentWrites("running", look.coerceAtMost(4), run = "r$look")
            tick(500)
        }
        assertNull(saved())
        theAgentWrites("running", 4, run = "r59")
        tick(500)
        assertEquals("running", saved()?.status)                                     // the fifty-ninth look keeps it
        assertEquals(state().judgment, saved())
    }

    @Test
    fun aLookThatReadsButSeesTheProgressWhereItWasReadsTheResultsNoMore() {
        // the engine is read before the first gear is judged, and of a judgment gone on with the results stand already:
        // for those seconds the progress does not change, and a look that reads reads nothing more of a file that
        // did not grow
        model()
        model!!.startJudgment()
        run()
        door.begin(judging = true)
        run()
        theAgentWrites("running", 1, run = "r1")
        tick(500)
        val reads = door.resultsReads
        for (look in 2..9) {
            tick(500)
            assertEquals("look $look", 1, state().judgment!!.done)
        }
        assertEquals("the results were read again though the progress did not change", reads, door.resultsReads)
    }

    @Test
    fun aJudgmentThatEndedAtTheLookThatKeepsIsKeptByItsEndAndNotAsOneThatGoesOn() {
        // the keep of a going judgment is for what would be lost if the app went; a judgment that ended is kept once,
        // when the task is no longer going on, with what is said of its end
        model()
        model!!.startJudgment()
        run()
        door.begin(judging = true)
        run()
        for (look in 1..58) {
            theAgentWrites("running", look.coerceAtMost(4), run = "r$look")
            tick(500)
        }
        theAgentWrites("failed", 4, message = "메모리가 부족해", run = "r59")
        tick(500)                                                                     // the fifty-ninth look, at which a going judgment is kept
        assertEquals("failed", state().judgment!!.status)
        assertNull(saved())
        door.begin(judging = false)
        run()
        assertEquals("failed", saved()?.status)
        assertEquals("판별에 실패했습니다: 메모리가 부족해", state().judgeNotice)
    }

    @Test
    fun aJudgmentGoingOnWhenTheTabOpensIsFollowedWithoutAPress() {
        // the tab was closed and opened again while the task ran: nothing is pressed, and the progress is shown all the same
        door.putAway(GearJudge.request(judged, JudgeGrade.Warlord, fresh = false))
        door.begin(judging = true)
        model()
        val state = state()
        assertTrue(state.judgeRun is JudgeRun.Going)
        theAgentWrites("running", 2)
        tick(500)
        assertEquals(2, state().judgment!!.done)
        door.begin(judging = false)
        run()
        assertNull(state().judgeRun)
        assertEquals("running", state().judgment!!.status)                           // and said to be cut off, as it looks
        assertNotNull(state().judgeNotice)
    }

    @Test
    fun aJudgmentTheAgentGoesOnWithAloneIsWatchedSlowly() {
        // the app was opened again while the agent still judged, and the session does not know: the numbers on the
        // tab follow the agent's files all the same
        door.putAway(GearJudge.request(judged, JudgeGrade.Warlord, fresh = false))
        door.progressText = """{"version": 1, "fingerprint": "${fingerprint()}", "grade": "warlord", "judged_on": "2026-12-13", "total": 4, "done": 1, "status": "running",
            "counts": {"keep": 1, "below_score": 0, "dispose": 0}}"""
        door.resultsText = """{"id": "g-Weapon", "category": "keep"}""" + "\n"
        model()
        val state = state()
        assertEquals(1, state().judgment!!.done)
        assertNull(state().judgeRun)                                                 // nobody started anything from here
        tick(1_999)
        assertEquals(1, state().judgment!!.done)
        theAgentWrites("running", 3)
        tick(1)
        assertEquals(3, state().judgment!!.done)                                     // looked at again after two seconds, and not before
        assertTrue(state().judgeRun is JudgeRun.Going)
        theAgentWrites("done", 4)
        tick(500)
        assertEquals("done", state().judgment!!.status)                              // seen without the session saying it ended
        assertNull(state().judgeRun)
        assertEquals(state().judgment, saved())
    }

    @Test
    fun aJudgmentCutOffThatGoesNowhereIsLeftAloneAfterAWhile() {
        door.putAway(GearJudge.request(judged, JudgeGrade.Warlord, fresh = false))
        door.progressText = """{"version": 1, "fingerprint": "${fingerprint()}", "grade": "warlord", "judged_on": "2026-12-13", "total": 4, "done": 1, "status": "running",
            "counts": {"keep": 1, "below_score": 0, "dispose": 0}}"""
        door.resultsText = """{"id": "g-Weapon", "category": "keep"}""" + "\n"
        model()
        val reads = door.reads
        tick(70_000)
        val watched = door.reads - reads
        tick(70_000)
        assertTrue("the tab kept looking at files that do not change", door.reads - reads - watched < watched / 4)
        assertEquals(1, state().judgment!!.done)
    }

    @Test
    fun theSlowLooksAreFifteenHalfAMinuteAndNoMore() {
        // the first look is at once and the fifteenth twenty-eight seconds after it; a sixteenth, at thirty seconds, is not
        door.putAway(GearJudge.request(judged, JudgeGrade.Warlord, fresh = false))
        door.progressText = """{"version": 1, "fingerprint": "${fingerprint()}", "grade": "warlord", "judged_on": "2026-12-13", "total": 4, "done": 1, "status": "running",
            "counts": {"keep": 1, "below_score": 0, "dispose": 0}}"""
        door.resultsText = """{"id": "g-Weapon", "category": "keep"}""" + "\n"
        model()
        val looks = door.progressReads                                                // the opening's look is the first of the fifteen
        tick(28_000)
        assertEquals(15, door.progressReads - looks + 1)
        tick(2_000)
        assertEquals("the tab looked again after half a minute", 15, door.progressReads - looks + 1)
    }

    @Test
    fun aJudgmentThatEndedWhileTheTabWasClosedIsSaidOfAsIfItsEndHadBeenWatched() {
        // the app was closed, or the tab left, as the judgment ended: how the agent's last word says it ended is said
        // when the tab opens — a failure in its words, where a stop or a cut-off goes on from
        val said = mapOf(
            "failed" to "판별에 실패했습니다: 메모리가 부족해 판별을 시작하지 못했습니다. 다른 앱을 끄고 다시 시도하세요.",
            "cancelled" to "판별을 멈췄습니다(2/4개까지). '이어서 판별'을 누르면 멈춘 곳부터 이어 갑니다.",
            "running" to "판별이 중단되었습니다(2/4개까지). '이어서 판별'을 누르면 멈춘 곳부터 이어 갑니다.",
        )
        val words = "메모리가 부족해 판별을 시작하지 못했습니다. 다른 앱을 끄고 다시 시도하세요."
        for ((status, notice) in said) {
            door.putAway(GearJudge.request(judged, JudgeGrade.Warlord, fresh = false))
            door.progressText = """{"version": 1, "fingerprint": "${fingerprint()}", "grade": "warlord", "judged_on": "2026-12-13", "total": 4, "done": 2, "status": "$status",
                "counts": {"keep": 2, "below_score": 0, "dispose": 0}""" + (if (status == "failed") ", \"message\": \"$words\"" else "") + "}"
            door.resultsText = (0 until 2).joinToString("\n") { """{"id": "${judged[it].id}", "category": "keep"}""" }
            model()
            assertEquals(status, notice, state().judgeNotice)
            assertEquals(JudgeButton.GoOn, state().judgeButton)
        }
        // and of what the app kept alone, when the agent's folder has nothing (the project's was unpacked again)
        keep(Judgment("warlord", fingerprint(), "2026-12-13", "failed", 4, 2, "엔진을 읽지 못했습니다."))
        door.progressText = null
        door.resultsText = null
        model()
        assertEquals("판별에 실패했습니다: 엔진을 읽지 못했습니다.", state().judgeNotice)
        // a judgment that ended well is not said of
        door.progressText = """{"version": 1, "fingerprint": "${fingerprint()}", "grade": "warlord", "judged_on": "2026-12-13", "total": 4, "done": 4, "status": "done",
            "counts": {"keep": 4, "below_score": 0, "dispose": 0}}"""
        model()
        assertNull(state().judgeNotice)
        assertEquals(JudgeButton.Again, state().judgeButton)
    }

    @Test
    fun aJudgmentGoingOnWhenTheTabOpensIsNotSaidToBeCutOffHoweverItsFilesLook() {
        // the task runs while the tab opens again: its files say running and 2 of 4, as a cut-off one's would — but it
        // is going on, and nothing of a cut-off is said
        door.putAway(GearJudge.request(judged, JudgeGrade.Warlord, fresh = false))
        door.begin(judging = true)
        door.progressText = """{"version": 1, "fingerprint": "${fingerprint()}", "grade": "warlord", "judged_on": "2026-12-13", "total": 4, "done": 2, "status": "running",
            "counts": {"keep": 2, "below_score": 0, "dispose": 0}}"""
        door.resultsText = (0 until 2).joinToString("\n") { """{"id": "${judged[it].id}", "category": "keep"}""" }
        model()
        assertTrue(state().judgeRun is JudgeRun.Going)
        assertEquals(2, state().judgment!!.done)
        assertNull(state().judgeNotice)
        // what the app kept says the one before failed: that is not said of the one going on
        keep(Judgment("warlord", fingerprint(), "2026-12-13", "failed", 4, 1, "엔진을 읽지 못했습니다."))
        model()
        assertTrue(state().judgeRun is JudgeRun.Going)
        assertNull(state().judgeNotice)
    }

    @Test
    fun theResultsAreListedWithTheGearsTheyWereJudgedOfAndTheButtonSaysWhatAPressDoes() {
        model()
        assertEquals(JudgeButton.Start, state().judgeButton)
        judgeToEnd("done", 4)
        assertEquals(JudgeButton.Again, state().judgeButton)
        assertEquals(listOf("g-Weapon", "g-Helmet", "g-Armor", "g-Necklace"), state().judgeLines.map { it.gear.id })
        assertEquals(0, state().judgeMissing)
        // a gear taken out of the box: its result is not shown, and that is said
        model!!.removeGear("g-Helmet")
        run()
        assertEquals(listOf("g-Weapon", "g-Armor", "g-Necklace"), state().judgeLines.map { it.gear.id })
        assertEquals(1, state().judgeMissing)
        assertEquals(JudgeButton.Start, state().judgeButton)                          // another box: not the old judgment again
    }

    @Test
    fun theButtonSaysToGoOnAfterAStopAndToStartOverForAnotherGrade() {
        model()
        judgeToEnd("cancelled", 2)
        assertEquals(JudgeButton.GoOn, state().judgeButton)
        assertEquals(2, state().judgeLines.size)
        model!!.chooseJudgeGrade(JudgeGrade.Emperor)
        run()
        assertEquals(JudgeButton.Start, state().judgeButton)
    }

    /** The agent's files and the run session, answered from a table. */
    private class FakeDoor : GearJudgeFiles, GearJudgeSession {
        val written = ArrayList<String>()
        private var requestText: String? = null
        var progressText: String? = null
        var resultsText: String? = null
        var refuseWrites = false
        var starts = 0
        var stops = 0
        var settles = 0
        var reads = 0
        var resultsReads = 0
        var progressReads = 0
        private val going = MutableStateFlow(false)
        private val kept = MutableStateFlow<String?>(null)
        private val said = MutableSharedFlow<String>(extraBufferCapacity = 16)

        override val judging: StateFlow<Boolean> = going.asStateFlow()
        override val blocked: StateFlow<String?> = kept.asStateFlow()
        override val notices: Flow<String> = said

        fun begin(judging: Boolean) {
            going.value = judging
        }

        fun block(reason: String?) {
            kept.value = reason
        }

        fun say(text: String) {
            said.tryEmit(text)
        }

        /** What the tab wrote at another time. */
        fun putAway(text: String) {
            requestText = text
        }

        override fun write(text: String) {
            if (refuseWrites) throw IOException("no space left")
            written.add(text)
            requestText = text
        }

        override fun request(): String? { reads++; return requestText }

        override fun progress(): String? { reads++; progressReads++; return progressText }

        override fun results(): String? { reads++; resultsReads++; return resultsText }

        override fun start() {
            starts++
        }

        override fun stop() {
            stops++
        }

        override fun settle() {
            settles++
        }
    }
}
