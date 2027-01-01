package com.aliothmoon.maafw.gearopt

import com.aliothmoon.maafw.gearopt.extract.Capture
import com.aliothmoon.maafw.gearopt.extract.CaptureRefused
import com.aliothmoon.maafw.gearopt.extract.ExtractFiles
import com.aliothmoon.maafw.gearopt.extract.FakeGearServer
import com.aliothmoon.maafw.gearopt.extract.GearApi
import com.aliothmoon.maafw.gearopt.extract.GearDevice
import com.aliothmoon.maafw.gearopt.extract.GearExtract
import com.aliothmoon.maafw.gearopt.extract.GearMessages
import com.aliothmoon.maafw.gearopt.extract.GearSigner
import com.aliothmoon.maafw.gearopt.extract.GearSignerFactory
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.security.SecureRandom
import java.util.concurrent.CountDownLatch
import kotlin.random.Random

/** v0.3.14: EAB's gear extraction as the "장비" tab drives it — the consent, the system's leave, the course's steps,
 *  끝내기, the file offered to the box, every failure said, and the device's reset. The device's parts are behind the
 *  door, played by hand; the server is the fake. Every dispatcher is the test scheduler's. */
@OptIn(ExperimentalCoroutinesApi::class)
class GearExtractViewModelTest {
    private val scheduler = StandardTestDispatcher()
    private val files = MemoryGearFiles()
    private val server = FakeGearServer()
    private val random = Random(SecureRandom().nextInt())
    private val uncaught = ArrayList<Throwable>()
    private var handlerBefore: Thread.UncaughtExceptionHandler? = null
    private val doors = Doors()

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
        server.close()
        assertTrue("an exception was let go: $uncaught", uncaught.isEmpty())
    }

    /** Runs what was started until nothing is left: once the capture was ended, a few polls are all it takes. Bounded,
     *  so that a course left polling by a test shows in its assertions and does not hang the run. */
    private fun idle() = repeat(20) {
        scheduler.scheduler.advanceTimeBy(GearExtract.POLL_MILLIS)
        scheduler.scheduler.runCurrent()
    }

    private fun start() = scheduler.scheduler.advanceUntilIdle()

    /** One moment: a course that starts reaches its first wait. */
    private fun moment() {
        scheduler.scheduler.advanceTimeBy(10)
        scheduler.scheduler.runCurrent()
    }

    /** One of the course's polls. */
    private fun poll() {
        scheduler.scheduler.advanceTimeBy(GearExtract.POLL_MILLIS)
        scheduler.scheduler.runCurrent()
    }

    private fun model(doors: GearExtractDoors? = this.doors): GearOptimizerViewModel =
        GearOptimizerViewModel(files, io = scheduler, compute = scheduler, judge = null, extract = doors).also { start() }

    private fun GearOptimizerViewModel.state() = uiState.value

    private fun likely(size: Int) = ByteArray(size) { if (it % 256 % 16 == 0) 0x11 else random.nextInt(256).toByte() }

    private fun json(text: String): JsonObject = Json.parseToJsonElement(text).jsonObject

    private fun answer() {
        server.decoded = FakeGearServer.Decoded(
            units = listOf(listOf(json("""{"code":"c1144","id":12,"g":5,"z":3}"""))),
            data = listOf(json("""{"code":"e1j6w","id":7,"g":5,"f":"set_speed","p":12,"op":[["att",95],["att_rate",0.08],["att_rate",0.04]]}""")),
        )
    }

    /** A capture the test holds: it ends when the test says so. */
    private class Held(private val block: ByteArray) : Capture {
        var tell: ((String) -> Unit)? = null
        var started = false
        var stopped = false
        /** How long the recording has left until it ends by itself; null while no response has come. */
        var left: Long? = null
        var refuse: String? = null
        /** v0.3.15: when set, the blocks are not given until it is counted down — and then not given at all. */
        var holdBlocks: CountDownLatch? = null
        var askedForBlocks = false

        override suspend fun start(onEnded: (String) -> Unit) {
            refuse?.let { throw CaptureRefused(it) }
            tell = onEnded
            started = true
        }

        fun end(how: String) = tell!!.invoke(how)

        override fun stop() {
            stopped = true
        }

        override fun blocks(): List<ByteArray> {
            askedForBlocks = true
            holdBlocks?.let { it.await(); holdBlocks = null; throw IllegalStateException("the blocks are gone") }
            return listOf(block)
        }

        override fun recordingLeft(): Long? = left
    }

    private inner class Doors : GearExtractDoors {
        override val device = GearDevice(GearApi(baseUrl = server.baseUrl), FakeGearServer.MemoryStore(), FakeGearServer.MemorySigners(),
            random = { ByteArray(16) { 1 } })
        override val api = GearApi(baseUrl = server.baseUrl)
        val written = LinkedHashMap<String, String>()
        override val files = object : ExtractFiles {
            override fun write(name: String, text: String): String {
                written[name] = text
                return name
            }

            override fun catalogCache() = null
        }
        var consent = false
        var restarts = 0
        var restart: Boolean? = true
        val capture = Held(likely(70000))
        override fun consented() = consent
        override fun agree() {
            consent = true
        }

        override fun capture(): Capture = capture

        override suspend fun restartGame(): Boolean? {
            restarts++
            return restart
        }
    }

    /** Consents, asks the system, is granted: the course begins. */
    private fun begin(model: GearOptimizerViewModel) {
        model.startExtraction()
        model.agreeExtraction()
        model.vpnAnswered(true)
    }

    @Test
    fun withoutADoorTheExtractionIsSaidToBeMissing() {
        val model = model(doors = null)
        assertFalse(model.state().extractRegistered)
        model.startExtraction()
        assertEquals("이 기기에서는 장비 추출을 할 수 없습니다.", model.state().extractNotice)
        model.resetDevice()
        assertEquals("이 기기에서는 장비 추출을 할 수 없습니다.", model.state().extractNotice)
        model.dismissExtractNotice()
        assertNull(model.state().extractNotice)
    }

    @Test
    fun theFirstExtractionAsksForConsentAndThenTheSystemsLeave() {
        val model = model()
        assertFalse(model.state().extractRegistered)
        model.startExtraction()
        assertTrue(model.state().extractConsent)
        assertFalse(model.state().extractVpn)
        assertFalse(doors.consent)
        assertNull(model.state().extractRun)
        model.refuseExtraction()
        assertFalse(model.state().extractConsent)
        assertFalse(doors.consent)
        model.startExtraction()
        model.agreeExtraction()
        assertFalse(model.state().extractConsent)
        assertTrue(doors.consent)
        assertTrue(model.state().extractVpn)
        model.vpnAnswered(false)
        assertFalse(model.state().extractVpn)
        assertEquals(GearMessages.of("vpn"), model.state().extractNotice)
        assertNull(model.state().extractRun)
        assertFalse(doors.capture.started)
        assertTrue(server.requests.isEmpty())
        // agreed once, the system is asked straight away from then on
        model.dismissExtractNotice()
        model.startExtraction()
        assertTrue(model.state().extractVpn)
        assertFalse(model.state().extractConsent)
    }

    @Test
    fun theCourseRunsInStepsAndTheUsersHandEndsItIntoAFileForTheBox() {
        answer()
        val model = model()
        begin(model)
        moment()
        assertTrue(doors.capture.started)
        assertFalse(doors.capture.stopped)
        assertEquals(1, doors.restarts)
        assertTrue(model.state().extractRun is ExtractRun.Waiting)
        assertTrue(server.requests.none { it.path == "/v1/gear" })
        doors.capture.left = 300_000                                          // the first response came this moment
        model.startExtraction()                                           // while one goes on, a second is not started
        poll()
        assertFalse(model.state().extractConsent)                           // nor the consent, nor the system, asked again
        val recording = model.state().extractRun as ExtractRun.Recording   // its end is five minutes away by the wall clock
        assertTrue("the recording would end in ${recording.until - System.currentTimeMillis()} ms",
            recording.until - System.currentTimeMillis() in 290_000..300_000)
        assertTrue(server.requests.none { it.path == "/v1/gear" })
        model.stopExtraction()
        idle()
        assertTrue(doors.capture.stopped)
        assertNull(model.state().extractRun)
        assertTrue(model.state().extractRegistered)
        val pending = model.state().pendingImport
        assertNotNull(pending)
        val name = doors.written.keys.single()
        assertTrue(name, Regex("EAB-gear-\\d{8}-\\d{6}-\\d{6}\\.json").matches(name))
        assertEquals(1, pending!!.imported.box.gears.size)
        assertEquals(pending.imported.box.gears.single(), FribbelsFormat.parse(doors.written.getValue(name)).box.gears.single())
        assertEquals("장비 파일을 만들었습니다: $name", model.state().extractNotice)
        assertEquals(
            // as EAB writes them, the heroes come without their stats: said as a picked file's are
            "추출한 파일: $name\n영웅 1명(능력치 없음 1명) · 장비 1개\n현재 보관함: 영웅 0명 · 장비 0개", pending.summary,
        )
        assertNull(server.failure)
        model.confirmImport(replace = true)
        assertEquals(1, model.state().gears.size)
        assertEquals(1, model.state().heroes.size)
        // and the tab keeps the file the box was given
        model.dismissExtractNotice()
        assertNull(model.state().extractNotice)
    }

    @Test
    fun whatTheServerLeftOutAndTheConnectionDidNotVerifyIsSaidWithTheFile() {
        server.decoded = FakeGearServer.Decoded(
            units = listOf(listOf(json("""{"code":"c1144","id":12}"""), json("""{"code":"zzzzz","id":13}"""))),
            data = listOf(json("""{"code":"e1j6w","id":7,"g":5,"f":"set_speed","op":[["att",95]]}"""),
                json("""{"code":"zzzzz","id":8,"g":5,"f":"set_speed","op":[["att",95]]}""")),
        )
        val model = model()
        begin(model)
        moment()
        doors.capture.end("timeout")                                      // the five minutes ran out by themselves
        idle()
        assertNull(model.state().extractRun)
        val pending = model.state().pendingImport!!
        assertEquals(1, pending.imported.box.gears.size)
        assertTrue(pending.summary, pending.summary.contains("해석 서버가 옮기지 못한 것 장비 1개·영웅 1명"))
    }

    @Test
    fun everyWayItEndsIsSaidAndNothingStaysRunning() {
        val model = model()
        // the capture's own end before any response
        begin(model)
        moment()
        doors.capture.end("no_packets")
        idle()
        assertNull(model.state().extractRun)
        assertEquals(GearMessages.of("no_packets"), model.state().extractNotice)
        assertTrue(doors.capture.stopped)
        // the connection could not be opened
        model.dismissExtractNotice()
        doors.capture.refuse = "vpn"
        begin(model)
        idle()                                                            // refused at its start: no wait at all
        assertEquals(GearMessages.of("vpn"), model.state().extractNotice)
        assertNull(model.state().extractRun)
        // the game could not be restarted
        doors.capture.refuse = null
        doors.restart = false
        model.dismissExtractNotice()
        begin(model)
        idle()                                                            // it fails before the capture's first wait
        assertEquals(GearMessages.of("restart"), model.state().extractNotice)
        assertNull(model.state().extractRun)
        assertTrue(doors.capture.stopped)
        // no shell at hand: the game is only waited for
        doors.restart = null
        model.dismissExtractNotice()
        begin(model)
        moment()
        assertNotNull(model.state().extractRun)
        doors.capture.end("no_packets")
        idle()
        assertEquals(GearMessages.of("no_packets"), model.state().extractNotice)
        assertTrue(server.requests.none { it.path == "/v1/gear" })
    }

    @Test
    fun endingItBeforeTheCaptureRunsJustEndsTheCourse() {
        val model = model()
        begin(model)
        assertEquals(ExtractRun.Registering, model.state().extractRun)
        model.stopExtraction()
        idle()
        assertNull(model.state().extractRun)
        assertFalse(doors.capture.started)
        assertTrue(server.requests.isEmpty())
        assertEquals("수집을 시작하기 전에 끝냈습니다.", model.state().extractNotice)
    }

    /** v0.3.15. Waits in real time for a course on a real dispatcher, pumping the main scheduler as it goes; bounded. */
    private fun awaitReal(what: String, condition: () -> Boolean) {
        val deadline = System.nanoTime() + 10_000_000_000L
        while (!condition() && System.nanoTime() < deadline) {
            scheduler.scheduler.runCurrent()
            Thread.sleep(10)
        }
        scheduler.scheduler.runCurrent()
        assertTrue("timed out waiting for $what", condition())
    }

    /** Lets a course on a real dispatcher do what is left after the test's last word, in under a second. */
    private fun settle() = repeat(50) {
        scheduler.scheduler.runCurrent()
        Thread.sleep(20)
    }

    /** v0.3.15. 취소 while the server's challenge is out is obeyed the moment the answer comes: nothing more is
     *  asked of the server (v0.3.14 went on to register the device — the real one — behind the user's back, for no
     *  cancellation reached the course), and no capture is started after it. The course runs on a real dispatcher
     *  here, so that the cancel lands while the question is out, as a user's does. */
    @Test
    fun cancelWhileTheChallengeIsOutStopsTheRegistrationBeforeAnythingElseIsAsked() {
        val gate = CountDownLatch(1)
        server.holdChallenge = gate
        val model = GearOptimizerViewModel(files, io = Dispatchers.IO, compute = scheduler, judge = null, extract = doors)
        try {
            awaitReal("the box to be read") { model.state().loaded }           // the tab's button waits for that too
            begin(model)
            awaitReal("the challenge to be asked") { server.requests.any { it.path == "/v1/challenge" } }
            assertTrue("run=${model.state().extractRun} paths=${server.requests.map { it.path }}", model.state().extractRun is ExtractRun.Registering)
            model.stopExtraction()                                     // 취소, "기기 등록 중…"
            gate.countDown()                                           // the answer comes after it
            settle()
            assertFalse("the capture was started after the 취소", doors.capture.started)
            assertEquals(listOf("/v1/challenge"), server.requests.map { it.path })
            assertEquals("수집을 시작하기 전에 끝냈습니다.", model.state().extractNotice)
            assertNull(model.state().extractRun)
        } finally {
            gate.countDown()
        }
    }

    /** v0.3.15. The button while "읽은 응답을 보내 해석하는 중…" ends something: the course is cancelled, the answer is
     *  not waited for and no file is made, and it says so. (v0.3.14's did nothing there.) */
    @Test
    fun theButtonWhileTheAnswerIsWaitedForEndsTheCourseAndNoFileIsMade() {
        answer()
        val gate = CountDownLatch(1)
        server.holdGear = gate
        val model = GearOptimizerViewModel(files, io = Dispatchers.IO, compute = scheduler, judge = null, extract = doors)
        try {
            awaitReal("the box to be read") { model.state().loaded }
            begin(model)
            awaitReal("the capture to start") { doors.capture.started }
            doors.capture.left = 300_000
            doors.capture.end("timeout")
            awaitReal("the gear request") { server.requests.any { it.path == "/v1/gear" } }
            assertEquals(ExtractRun.Processing, model.state().extractRun)
            model.stopExtraction()
            gate.countDown()
            settle()
            assertNull(model.state().extractRun)
            assertNull(model.state().pendingImport)
            assertTrue(doors.written.isEmpty())
            assertEquals("해석 결과를 기다리지 않고 끝냈습니다. 이미 보낸 응답은 되돌리지 못하며 파일은 만들지 않습니다.", model.state().extractNotice)
        } finally {
            gate.countDown()
        }
    }

    /** v0.3.15. A course cancelled while its question was out ends a while later, and what it finds then is not news:
     *  the answer's failure — a timeout is one to the course — does not take the place of what the 취소 said (seen on
     *  the emulator: twelve seconds later a red "could not connect" stood where "수집을 시작하기 전에 끝냈습니다." was). */
    @Test
    fun aCourseCancelledWhileItsQuestionIsOutSaysNothingOfTheQuestionsFailureAfterwards() {
        val gate = CountDownLatch(1)
        server.holdChallenge = gate
        val model = GearOptimizerViewModel(files, io = Dispatchers.IO, compute = scheduler, judge = null, extract = doors)
        try {
            awaitReal("the box to be read") { model.state().loaded }
            begin(model)
            awaitReal("the challenge to be asked") { server.requests.any { it.path == "/v1/challenge" } }
            model.stopExtraction()
            server.challengeStatus = 500                                   // the answer, when it comes at last, is a refusal
            gate.countDown()
            settle()
            assertEquals("수집을 시작하기 전에 끝냈습니다.", model.state().extractNotice)
            assertFalse(model.state().extractNoticeBad)
            assertNull(model.state().extractRun)
            assertFalse(doors.capture.started)
            assertEquals(listOf("/v1/challenge"), server.requests.map { it.path })
        } finally {
            gate.countDown()
        }
    }

    /** v0.3.15. The same while "읽은 응답을 보내 해석하는 중…": the answer that comes after the 취소, refused or not,
     *  changes nothing. */
    @Test
    fun theAnswerThatComesAfterTheCourseWasEndedWhileProcessingChangesNothing() {
        answer()
        val gate = CountDownLatch(1)
        server.holdGear = gate
        val model = GearOptimizerViewModel(files, io = Dispatchers.IO, compute = scheduler, judge = null, extract = doors)
        try {
            awaitReal("the box to be read") { model.state().loaded }
            begin(model)
            awaitReal("the capture to start") { doors.capture.started }
            doors.capture.left = 300_000
            doors.capture.end("timeout")
            awaitReal("the gear request") { server.requests.any { it.path == "/v1/gear" } }
            assertEquals(ExtractRun.Processing, model.state().extractRun)
            model.stopExtraction()
            server.gearStatus = 500
            gate.countDown()
            settle()
            assertEquals("해석 결과를 기다리지 않고 끝냈습니다. 이미 보낸 응답은 되돌리지 못하며 파일은 만들지 않습니다.", model.state().extractNotice)
            assertFalse(model.state().extractNoticeBad)
            assertNull(model.state().extractRun)
            assertNull(model.state().pendingImport)
            assertTrue(doors.written.isEmpty())
        } finally {
            gate.countDown()
        }
    }

    /** v0.3.15. The same for a failure no one foresaw, found once the course was cancelled: it is logged, not shown
     *  over the 취소. */
    @Test
    fun anUnexpectedFailureOfACancelledCourseIsNotShownOverItsCancel() {
        val blocks = CountDownLatch(1)
        doors.capture.holdBlocks = blocks
        val model = GearOptimizerViewModel(files, io = Dispatchers.IO, compute = scheduler, judge = null, extract = doors)
        try {
            awaitReal("the box to be read") { model.state().loaded }
            begin(model)
            awaitReal("the capture to start") { doors.capture.started }
            doors.capture.left = 300_000
            doors.capture.end("timeout")
            awaitReal("the blocks to be asked for") { doors.capture.askedForBlocks }
            assertEquals(ExtractRun.Processing, model.state().extractRun)
            model.stopExtraction()
            blocks.countDown()
            settle()
            assertEquals("해석 결과를 기다리지 않고 끝냈습니다. 이미 보낸 응답은 되돌리지 못하며 파일은 만들지 않습니다.", model.state().extractNotice)
            assertFalse(model.state().extractNoticeBad)
            assertNull(model.state().extractRun)
            assertNull(model.state().pendingImport)
            assertTrue(doors.written.isEmpty())
        } finally {
            blocks.countDown()
        }
    }

    /** v0.3.15. A course begun while a cancelled one still waits for its question's answer is left alone when the old
     *  one ends: its tab stays and its 끝내기 ends it into a file. (The old one's ending took both away.) */
    @Test
    fun aCourseBegunWhileACancelledOneStillWaitsKeepsItsTabAndItsEnding() {
        answer()
        val gate = CountDownLatch(1)
        server.holdChallenge = gate
        val model = GearOptimizerViewModel(files, io = Dispatchers.IO, compute = scheduler, judge = null, extract = doors)
        try {
            awaitReal("the box to be read") { model.state().loaded }
            begin(model)
            awaitReal("the challenge to be asked") { server.requests.any { it.path == "/v1/challenge" } }
            model.stopExtraction()                                     // 취소; its question stays out
            begin(model)                                               // and at once again: a new course behind the old one's question
            assertEquals(ExtractRun.Registering, model.state().extractRun)
            gate.countDown()                                           // the old one's answer comes: it ends, the new one registers
            awaitReal("the new course's capture") { doors.capture.started }
            doors.capture.left = 300_000
            awaitReal("the new course's recording") { model.state().extractRun is ExtractRun.Recording }
            model.stopExtraction()                                     // the new course's 끝내기
            awaitReal("the new course's file") { model.state().pendingImport != null }
            assertNull(model.state().extractRun)
            assertEquals(1, server.requests.count { it.path == "/v1/register" })
            assertTrue(doors.capture.stopped)
            assertTrue(model.state().extractNotice ?: "", model.state().extractNotice!!.startsWith("장비 파일을 만들었습니다: "))
            assertNull(server.failure)
        } finally {
            gate.countDown()
        }
    }

    /** v0.3.16. The old one's answer does not come: its question is given up the moment it is cancelled, so the new
     *  course's registration is not kept waiting behind the device's lock (v0.3.15: twelve seconds — the question's
     *  read timeout — on the emulator and here). */
    @Test
    fun aCourseBegunWhileACancelledOneStillWaitsForItsAnswerDoesNotWaitForIt() {
        answer()
        val gate = CountDownLatch(1)
        server.holdChallenge = gate
        val model = GearOptimizerViewModel(files, io = Dispatchers.IO, compute = scheduler, judge = null, extract = doors)
        try {
            awaitReal("the box to be read") { model.state().loaded }
            begin(model)
            awaitReal("the first challenge to be asked") { server.requests.count { it.path == "/v1/challenge" } == 1 }
            model.stopExtraction()
            val began = System.nanoTime()
            begin(model)                                               // at once again, the old question still out
            awaitReal("the new course's capture") { doors.capture.started }
            val waited = (System.nanoTime() - began) / 1_000_000
            assertTrue("the new course waited $waited ms behind a course that was cancelled", waited < 5_000)
            assertEquals(2, server.requests.count { it.path == "/v1/challenge" })          // it asked a question of its own
            doors.capture.left = 300_000
            awaitReal("the new course's recording") { model.state().extractRun is ExtractRun.Recording }
            model.stopExtraction()
            awaitReal("the new course's file") { model.state().pendingImport != null }
            assertNull(model.state().extractRun)
            assertTrue(model.state().extractNotice ?: "", model.state().extractNotice!!.startsWith("장비 파일을 만들었습니다: "))
            assertNull(server.failure)
        } finally {
            gate.countDown()
            settle()                                                    // whatever a course still holds ends while Main is this test's
        }
    }

    /** v0.3.15. No extraction before the box is read: the state that reading leaves behind takes the whole state's
     *  place, and a course begun before it would run on with nothing on the tab to end it. The tab's button waits
     *  for that, and so does the model, whoever calls it (found while the 취소 tests were written). */
    @Test
    fun nothingIsBegunBeforeTheBoxIsRead() {
        val model = GearOptimizerViewModel(files, io = scheduler, compute = scheduler, judge = null, extract = doors)   // not yet run: unread
        model.startExtraction()
        assertFalse(model.state().extractConsent)
        assertFalse(model.state().extractVpn)
        model.vpnAnswered(true)                                            // a late answer of the system's, the same
        assertNull(model.state().extractRun)
        assertFalse(doors.capture.started)
        assertTrue(server.requests.isEmpty())
        start()
        assertTrue(model.state().loaded)
        begin(model)                                                       // read now: begun as always
        moment()
        assertTrue(doors.capture.started)
    }

    @Test
    fun theDeviceIsResetOnlyBetweenExtractions() {
        answer()
        val model = model()
        model.resetDevice()
        idle()
        assertEquals("지울 기기 등록이 없습니다.", model.state().extractNotice)
        begin(model)
        moment()
        doors.capture.end("timeout")
        idle()
        assertTrue(model.state().extractRegistered)
        model.resetDevice()                                               // a reset while nothing goes on: the registration goes
        idle()
        assertFalse(model.state().extractRegistered)
        assertEquals("기기 등록을 지웠습니다. 다음 장비 추출에 다시 등록합니다.", model.state().extractNotice)
        // and while a course goes on it is not done, and nothing is said
        model.dismissExtractNotice()
        begin(model)
        moment()
        model.resetDevice()
        idle()
        assertNull(model.state().extractNotice)
        assertNotNull(model.state().extractRun)
        doors.capture.end("no_packets")
        idle()
        assertTrue(model.state().extractRegistered)                          // it registered anew, though nothing was sent
    }
}
