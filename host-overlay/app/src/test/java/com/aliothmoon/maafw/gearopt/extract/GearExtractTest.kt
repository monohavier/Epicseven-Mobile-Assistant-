package com.aliothmoon.maafw.gearopt.extract

import com.aliothmoon.maafw.gearopt.FribbelsFormat
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.io.IOException
import java.nio.file.Files
import java.security.KeyStoreException
import java.security.SecureRandom
import java.util.concurrent.CountDownLatch
import java.util.concurrent.atomic.AtomicBoolean
import java.time.Instant
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import kotlin.random.Random

/** v0.3.14: one extraction's course — EAB's `collect` on this device: the registration, the catalog, the capture and
 *  its ending by time, by hand or by failure, the packing, the sending, the conversion, the file, and every way it can
 *  go wrong in EAB's words. The capture, the files and the game's restart are the tests' own; the server is the fake. */
class GearExtractTest {
    private val server = FakeGearServer()
    private val signers = FakeGearServer.MemorySigners()
    private val store = FakeGearServer.MemoryStore()
    private val api = GearApi(baseUrl = server.baseUrl)
    private val device = GearDevice(api, store, signers, random = { ByteArray(16) { (it + 1).toByte() } })
    private val extract = GearExtract(device, api)
    private val steps = ArrayList<GearExtract.Step>()
    private val clock = 1_700_000_000_123L
    private val random = Random(SecureRandom().nextInt())

    @After
    fun close() {
        server.close()
        GearCatalog.setOverlay(null)
    }

    private fun likely(size: Int) = ByteArray(size) { if (it % 256 % 16 == 0) 0x11 else random.nextInt(256).toByte() }

    private fun json(text: String): JsonObject = Json.parseToJsonElement(text).jsonObject

    /** What the server says of one hero and one gear — EAB's own example. */
    private fun answer() {
        server.decoded = FakeGearServer.Decoded(
            units = listOf(listOf(json("""{"code":"c1144","id":12,"g":5,"z":3}"""))),
            data = listOf(json("""{"code":"e1j6w","id":7,"g":5,"f":"set_speed","p":12,"op":[["att",95],["att_rate",0.08],["att_rate",0.04]]}""")),
        )
    }

    /** A capture played by hand: what it holds, when its first response came, and how it ends. */
    private inner class ScriptedCapture(private val held: List<ByteArray> = listOf(likely(70000))) : Capture {
        /** How long the recording has left until it ends by itself; null while no response has come. */
        var left: Long? = null
        var refuse: String? = null
        /** Ends by itself the moment it is started. */
        var endsWith: String? = null
        var started = false
            private set
        var stopped = false
            private set
        private var tell: ((String) -> Unit)? = null

        override suspend fun start(onEnded: (String) -> Unit) {
            refuse?.let { throw CaptureRefused(it) }
            tell = onEnded
            started = true
            endsWith?.let(onEnded)
        }

        fun end(how: String) = tell!!.invoke(how)

        override fun stop() {
            stopped = true
        }

        override fun blocks() = held

        override fun recordingLeft(): Long? = left
    }

    private class MemoryExtractFiles(private val cache: File? = null, private val fail: Boolean = false) : ExtractFiles {
        val files = LinkedHashMap<String, String>()
        override fun write(name: String, text: String): String {
            if (fail) throw IOException("no space left")
            files[name] = text
            return name
        }

        override fun catalogCache(): File? = cache
    }

    /** The user's 끝내기, never pressed. */
    private val never = CompletableDeferred<Unit>()

    private suspend fun course(capture: Capture, files: ExtractFiles = MemoryExtractFiles(), restart: suspend () -> Boolean? = { true },
                               cancelled: () -> Boolean = { false }): GearExtract.Outcome =
        extract.run(capture, files, restart, never, cancelled, { steps += it }) { clock }

    private fun failing(capture: Capture, files: ExtractFiles = MemoryExtractFiles(), restart: suspend () -> Boolean? = { true },
                        cancelled: () -> Boolean = { false }): GearExtract.Failed =
        assertThrows(GearExtract.Failed::class.java) { runBlocking { course(capture, files, restart, cancelled) } }

    /** One whole course that goes well: the device is registered from then on. */
    private fun once() = runBlocking { course(ScriptedCapture().apply { endsWith = "timeout" }) }

    /** Waits for the course, which runs beside on the same thread: so by yielding, never by blocking. A course that
     *  blocks in a request of the server runs on IO (v0.3.16), and is watched the same way. */
    private suspend fun awaitUntil(what: String, condition: () -> Boolean) {
        try {
            withTimeout(10_000) { while (!condition()) delay(10) }
        } catch (tooLong: CancellationException) {
            throw AssertionError("timed out waiting for $what")
        }
    }

    /** The course's result within the same ten seconds: a course that does not end is a failure, never a wait. */
    private suspend fun <T> awaited(what: String, result: CompletableDeferred<T>): T =
        try {
            withTimeout(10_000) { result.await() }
        } catch (tooLong: CancellationException) {
            throw AssertionError("timed out waiting for $what")
        }

    private val paths get() = server.requests.map { it.path }

    @Test
    fun theWholeCourseRegistersRefreshesTheCatalogCapturesSendsAndWritesTheFile() {
        answer()
        server.catalog = """{"schema_version":1,"heroes":{"c1001":{"en":"Ras"}}}"""
        val block = likely(70000)
        val capture = ScriptedCapture(listOf(block)).apply { endsWith = "timeout" }
        val files = MemoryExtractFiles()
        val outcome = runBlocking { course(capture, files) }
        // the steps as they came: the registration, the wait for the first response with its two minutes, the sending
        assertEquals(listOf(GearExtract.Step.Registering, GearExtract.Step.Waiting(clock + 120_000), GearExtract.Step.Processing), steps)
        assertTrue(capture.started)
        assertTrue(capture.stopped)
        assertEquals(listOf("/v1/challenge", "/v1/register", "/v1/catalog", "/v1/gear"), paths)
        val sent = server.requests.last().body
        assertEquals("EAB1", sent.copyOfRange(0, 4).decodeToString())
        assertEquals(2, sent[4].toInt())                                                   // the flag that lets the server find the storage
        assertArrayEquals(block, sent.copyOfRange(9, sent.size))
        assertNull(server.failure)
        assertEquals("timeout", outcome.endedBy)
        assertFalse(outcome.storageIncluded)
        assertFalse(outcome.excludedUnverified)
        assertEquals(1, outcome.rows)
        assertEquals(0, outcome.skippedItems)
        assertEquals(0, outcome.skippedHeroes)
        assertEquals(GearExtract.fileName(clock), outcome.fileName)
        assertEquals(listOf(outcome.fileName), files.files.keys.toList())
        assertEquals(outcome.document.toString(), files.files.getValue(outcome.fileName))
        // the file is one the box reads: one gear, one hero
        val imported = FribbelsFormat.parse(files.files.getValue(outcome.fileName))
        assertEquals(1, imported.box.gears.size)
        assertEquals(1, imported.box.heroes.size)
        assertEquals("Abigail", imported.box.heroes.single().name)
        assertEquals("Abigail", outcome.document["heroes"]!!.jsonArray.single().jsonObject["name"]!!.jsonPrimitive.content)
    }

    @Test
    fun theStepsFollowTheCaptureAndTheUsersHandEndsIt() = runBlocking {
        answer()
        val capture = ScriptedCapture().apply { left = null }
        val outcome = CompletableDeferred<GearExtract.Outcome>()
        val job = launch { outcome.complete(course(capture, restart = { null })) }
        awaitUntil("the capture started") { capture.started }
        awaitUntil("the waiting step") { steps.isNotEmpty() }
        assertEquals(GearExtract.Step.Waiting(clock + 120_000), steps.last())
        val before = steps.size
        capture.left = 300_000                                              // the first response came this moment
        awaitUntil("the recording step") { steps.size > before }
        assertEquals(GearExtract.Step.Recording(clock + 300_000), steps.last())
        assertFalse(outcome.isCompleted)                                      // nothing sent while it records
        assertTrue(paths.none { it == "/v1/gear" })
        never.complete(Unit)                                                  // 끝내기
        val result = awaited("the course to end after 끝내기", outcome)
        job.join()
        assertEquals("stopped", result.endedBy)
        assertTrue(capture.stopped)
        assertEquals(listOf(GearExtract.Step.Registering, GearExtract.Step.Waiting(clock + 120_000),
            GearExtract.Step.Recording(clock + 300_000), GearExtract.Step.Processing), steps)
        assertTrue(paths.contains("/v1/gear"))
    }

    @Test
    fun aRegisteredDeviceIsNotRegisteredAgain() {
        answer()
        once()
        assertEquals(listOf("/v1/challenge", "/v1/register", "/v1/catalog", "/v1/gear"), paths)
        once()
        assertEquals(listOf("/v1/challenge", "/v1/register", "/v1/catalog", "/v1/gear", "/v1/catalog", "/v1/gear"), paths)
    }

    @Test
    fun aCaptureAlreadyRecordingIsShownAsRecording() {
        answer()
        runBlocking { course(ScriptedCapture().apply { endsWith = "timeout"; left = 123_000 }) }
        assertEquals(listOf(GearExtract.Step.Registering, GearExtract.Step.Recording(clock + 123_000), GearExtract.Step.Processing), steps)
    }

    /** v0.3.15. The real recorder keeps a clock of its own (milliseconds since the boot) and the course the wall
     *  clock's; the recording's end must land five minutes from now all the same. On the emulator the tab said
     *  "0초 남음" through the whole recording (v0.3.14): the two clocks had been subtracted. */
    @Test
    fun theRecordingEndsFiveMinutesFromNowWhateverClockTheCaptureKeeps() = runBlocking {
        answer()
        val recorder = ResponseRecorder()
        recorder.begin()
        val capture = object : Capture {
            var tell: ((String) -> Unit)? = null
            override suspend fun start(onEnded: (String) -> Unit) { tell = onEnded }
            override fun stop() {}
            override fun blocks() = recorder.blocks()
            override fun recordingLeft(): Long? = recorder.recordingLeft()
        }
        val outcome = CompletableDeferred<GearExtract.Outcome>()
        val job = launch {
            outcome.complete(extract.run(capture, MemoryExtractFiles(), { true }, never, { false }, { steps += it }) { System.currentTimeMillis() })
        }
        awaitUntil("the capture started") { capture.tell != null }
        recorder.receive(ResponseRecorder.Flow("10.0.2.2", 3333, 40000), ack = 1, seq = 1, data = likely(70000))
        awaitUntil("the recording step") { steps.any { it is GearExtract.Step.Recording } }
        val left = (steps.last() as GearExtract.Step.Recording).until - System.currentTimeMillis()
        assertTrue("the recording would end in $left ms of the wall clock", left in (ResponseRecorder.RECORD_MILLIS - 5_000)..ResponseRecorder.RECORD_MILLIS)
        capture.tell!!.invoke("timeout")
        assertEquals("timeout", awaited("the course to end by time", outcome).endedBy)
        job.join()
    }

    @Test
    fun noPacketsIsEabsNoPacketsAndNothingIsSent() {
        val capture = ScriptedCapture().apply { endsWith = "no_packets"; left = null }
        val failed = failing(capture)
        assertEquals("no_packets", failed.code)
        assertNull(failed.retryAfter)
        assertTrue(capture.stopped)
        assertEquals(listOf("/v1/challenge", "/v1/register", "/v1/catalog"), paths)
    }

    @Test
    fun aCaptureThatDiedIsAFailureAndNothingIsSent() {
        assertEquals("failure", failing(ScriptedCapture().apply { endsWith = "failed" }).code)
        assertTrue(paths.none { it == "/v1/gear" })
    }

    /** v0.3.15. A capture whose start is cut short — the course cancelled while the service was still coming up — is
     *  stopped all the same: the service, arriving late, then lets go instead of holding a connection no course reads
     *  (the game would be offline until the app died). */
    @Test
    fun aCaptureWhoseStartIsCutShortIsStoppedAllTheSame() {
        val cut = object : Capture {
            var stopped = false
            override suspend fun start(onEnded: (String) -> Unit) = throw CancellationException("cancelled while the service was coming up")
            override fun stop() { stopped = true }
            override fun blocks(): List<ByteArray> = emptyList()
            override fun recordingLeft(): Long? = null
        }
        assertThrows(CancellationException::class.java) { runBlocking { course(cut) } }
        assertTrue(cut.stopped)
    }

    @Test
    fun theConnectionTakenAwayWhileRecordingKeepsWhatThereIsAndBeforeIsItsRefusal() {
        answer()
        val outcome = runBlocking { course(ScriptedCapture().apply { endsWith = "revoked"; left = 200_000 }) }
        assertEquals("revoked", outcome.endedBy)
        assertEquals(1, outcome.rows)
        once()
        val sent = server.requests.count { it.path == "/v1/gear" }
        assertEquals("vpn", failing(ScriptedCapture().apply { endsWith = "revoked" }).code)
        assertEquals(sent, server.requests.count { it.path == "/v1/gear" })   // nothing sent
    }

    @Test
    fun aRefusedCaptureIsSaidInItsOwnWordAndNothingIsSent() {
        val failed = failing(ScriptedCapture().apply { refuse = "vpn" })
        assertEquals("vpn", failed.code)
        assertEquals(listOf("/v1/challenge", "/v1/register", "/v1/catalog"), paths)
    }

    @Test
    fun aRestartThatFailedIsRestartAndWithoutAShellTheGameIsOnlyWaitedFor() {
        val capture = ScriptedCapture().apply { endsWith = "no_packets" }
        assertEquals("restart", failing(capture, restart = { false }).code)
        assertTrue(capture.stopped)
        assertEquals("no_packets", failing(ScriptedCapture().apply { endsWith = "no_packets" }, restart = { null }).code)
    }

    @Test
    fun everyRefusalOfTheServerComesThroughInEabsWords() {
        // a registration refused: asked before anything else
        server.challengeStatus = 429
        assertEquals("limit", failing(ScriptedCapture().apply { endsWith = "timeout" }).code)
        server.challengeStatus = 200
        // a key that cannot be made: the registration itself is refused
        val broken = GearExtract(GearDevice(api, FakeGearServer.MemoryStore(), object : GearSignerFactory {
            override fun open(alias: String): GearSigner? = null
            override fun create(alias: String): GearSigner = throw KeyStoreException("the keystore is locked")
            override fun delete(alias: String) {}
        }), api)
        val setup = assertThrows(GearExtract.Failed::class.java) {
            runBlocking { broken.run(ScriptedCapture().apply { endsWith = "timeout" }, MemoryExtractFiles(), { true }, never, { false }, {}) }
        }
        assertEquals("setup", setup.code)
        answer()
        once()
        fun fails(setup: () -> Unit): GearExtract.Failed = try {
            setup()
            failing(ScriptedCapture().apply { endsWith = "timeout" })
        } finally {
            server.gearStatus = 200
            server.gearBody = null
            server.gearHeaders = emptyMap()
        }
        assertEquals("signature", fails { server.gearStatus = 401 }.code)
        assertEquals("setup", fails { server.gearStatus = 403 }.code)
        assertEquals("server", fails { server.gearStatus = 500 }.code)
        assertEquals("server", fails { server.gearBody = """{"status":"FAIL"}""" }.code)
        val limit = fails { server.gearStatus = 429; server.gearHeaders = mapOf("Retry-After" to "30") }
        assertEquals("limit", limit.code)
        assertEquals(30, limit.retryAfter)
        assertEquals("storage", fails { server.gearStatus = 422; server.gearBody = """{"error":"storage"}""" }.code)
        assertEquals("mixed", fails { server.gearStatus = 422; server.gearBody = """{"error":"mixed"}""" }.code)
        assertEquals("LOGIN_FAILED", fails { server.gearStatus = 422; server.gearBody = """{"error":"login","reason":"LOGIN_FAILED"}""" }.code)
        val unnamed = fails { server.gearStatus = 422; server.gearBody = """{"error":"login","reason":"NO_SUCH_REASON"}""" }
        assertEquals("login", unnamed.code)                                   // a reason EAB has no word for: the kind itself
        assertNull(unnamed.retryAfter)
        // refused before anything is asked: no login-sized block, or more blocks than go in one request
        assertEquals("login", failing(ScriptedCapture(listOf(likely(20000))).apply { endsWith = "timeout" }).code)
        assertEquals("limit", failing(ScriptedCapture(List(7) { likely(70000) }).apply { endsWith = "timeout" }).code)
    }

    @Test
    fun whatCannotBeConvertedOrWrittenIsFormatAndSave() {
        server.decoded = FakeGearServer.Decoded(
            units = listOf(listOf(json("""{"code":"c1144","id":12}"""))),
            data = listOf(json("""{"code":"zzzzz","id":7,"g":5,"f":"set_speed","op":[["att",95]]}""")),
        )
        assertEquals("format", failing(ScriptedCapture().apply { endsWith = "timeout" }).code)
        answer()
        assertEquals("save", failing(ScriptedCapture().apply { endsWith = "timeout" }, files = MemoryExtractFiles(fail = true)).code)
    }

    @Test
    fun aCourseCancelledSendsNothing() = runBlocking {
        answer()
        // cancelled before anything: nothing is asked, the capture is not even started
        val early = ScriptedCapture().apply { endsWith = "timeout" }
        val before = runCatching { course(early, cancelled = { true }) }
        assertTrue(before.exceptionOrNull() is CancellationException)
        assertTrue(server.requests.isEmpty())
        assertFalse(early.started)
        // cancelled while it records: the capture is stopped and nothing is sent
        val late = ScriptedCapture()
        var cancel = false
        val result = CompletableDeferred<Result<GearExtract.Outcome?>>()
        val job = launch { result.complete(runCatching { course(late, cancelled = { cancel }) }) }
        awaitUntil("the capture started") { late.started }
        cancel = true
        val outcome = awaited("the course to end after its cancellation", result)
        job.join()
        assertTrue(outcome.exceptionOrNull() is CancellationException)
        assertTrue(late.stopped)
        assertTrue(paths.none { it == "/v1/gear" })
    }

    @Test
    fun aCourseCancelledAfterTheSendingWritesNoFile() {
        answer()
        val files = MemoryExtractFiles()
        // cancelled only once the answer came back: what was sent is not turned into a file, as EAB returns before saving
        val result = runBlocking {
            runCatching { extract.run(ScriptedCapture().apply { endsWith = "timeout" }, files, { true }, never, { server.requests.any { it.path == "/v1/gear" } }, {}) }
        }
        assertTrue(result.exceptionOrNull() is CancellationException)
        assertTrue(files.files.isEmpty())
        assertEquals(1, paths.count { it == "/v1/gear" })
    }

    /** v0.3.15. A 취소 that lands while the registration's own answer is waited for is obeyed the moment the
     *  registration is done — before the catalog, the capture and the game's restart, none of which is a cancelled
     *  course's to touch (found while the 취소 was tried on the emulator). The registration the server answered is kept. */
    @Test
    fun aCourseCancelledWhileItsRegistrationIsAnsweredStopsBeforeTheCatalogTheCaptureAndTheGame() {
        var cancelledNow = false
        val lateDevice = GearDevice(GearApi(server.baseUrl, object : GearHttp {
            override fun request(method: String, url: String, headers: Map<String, String>, body: ByteArray?, timeoutMillis: Int, limit: Int,
                                 abandoned: (() -> Boolean)?): GearHttp.Reply =
                UrlConnectionGearHttp().request(method, url, headers, body, timeoutMillis, limit, abandoned)
                    .also { if (url.endsWith("/v1/register")) cancelledNow = true }        // the 취소 lands as the answer comes
        }), store, signers, random = { ByteArray(16) { (it + 1).toByte() } })
        val capture = ScriptedCapture()
        var restarts = 0
        val result = runCatching {
            runBlocking {
                GearExtract(lateDevice, api).run(capture, MemoryExtractFiles(), { restarts++; true }, never, { cancelledNow }, { steps += it }) { clock }
            }
        }
        assertTrue(result.exceptionOrNull() is CancellationException)
        assertEquals(listOf("/v1/challenge", "/v1/register"), paths)
        assertTrue(store.saved != null)                                    // kept, as EAB keeps a registration it was given
        assertFalse(capture.started)
        assertEquals(0, restarts)
    }

    /** v0.3.16. A 취소 that lands while a request of the course is out is not sat out to its read timeout: the
     *  request is given up at once and the course ends by cancellation, never by the server's failure. */
    @Test
    fun aCourseCancelledWhileItsQuestionIsOutIsNotWaitedFor() = runBlocking {
        val gate = CountDownLatch(1)
        server.holdChallenge = gate
        try {
            val cancel = AtomicBoolean()
            val result = CompletableDeferred<Result<GearExtract.Outcome?>>()
            val job = launch(Dispatchers.IO) { result.complete(runCatching { course(ScriptedCapture(), cancelled = { cancel.get() }) }) }
            awaitUntil("the question to be asked") { paths.contains("/v1/challenge") }
            val began = System.nanoTime()
            cancel.set(true)
            val outcome = awaited("the course to end once cancelled", result)
            job.join()
            assertTrue(outcome.exceptionOrNull() is CancellationException)
            assertTrue("the course waited ${(System.nanoTime() - began) / 1_000_000} ms for a question it was not to use", System.nanoTime() - began < 4_000_000_000L)
            assertEquals(listOf("/v1/challenge"), paths)
        } finally {
            gate.countDown()
        }
    }

    /** v0.3.16. The same while the catalog is waited for — and no capture is started, the game not restarted after it. */
    @Test
    fun aCourseCancelledWhileTheCatalogIsWaitedForEndsBeforeTheCaptureAndTheGame() = runBlocking {
        val gate = CountDownLatch(1)
        server.holdCatalog = gate
        try {
            val cancel = AtomicBoolean()
            val capture = ScriptedCapture()
            var restarts = 0
            val result = CompletableDeferred<Result<GearExtract.Outcome?>>()
            val job = launch(Dispatchers.IO) { result.complete(runCatching { course(capture, restart = { restarts++; true }, cancelled = { cancel.get() }) }) }
            awaitUntil("the catalog to be asked for") { paths.contains("/v1/catalog") }
            val began = System.nanoTime()
            cancel.set(true)
            val outcome = awaited("the course to end once cancelled", result)
            job.join()
            assertTrue(outcome.exceptionOrNull() is CancellationException)
            assertTrue("the course waited ${(System.nanoTime() - began) / 1_000_000} ms", System.nanoTime() - began < 4_000_000_000L)
            assertFalse(capture.started)
            assertEquals(0, restarts)
            assertTrue(paths.none { it == "/v1/gear" })
        } finally {
            gate.countDown()
        }
    }

    /** v0.3.16. And the same while the answer to what was sent is waited for: thirty seconds are not sat out, no file. */
    @Test
    fun aCourseCancelledWhileTheAnswerIsWaitedForIsNotWaitedFor() = runBlocking {
        answer()
        val gate = CountDownLatch(1)
        server.holdGear = gate
        try {
            val cancel = AtomicBoolean()
            val files = MemoryExtractFiles()
            val result = CompletableDeferred<Result<GearExtract.Outcome?>>()
            val job = launch(Dispatchers.IO) { result.complete(runCatching { course(ScriptedCapture().apply { endsWith = "timeout" }, files, cancelled = { cancel.get() }) }) }
            awaitUntil("the gear request") { paths.contains("/v1/gear") }
            val began = System.nanoTime()
            cancel.set(true)
            val outcome = awaited("the course to end once cancelled", result)
            job.join()
            assertTrue(outcome.exceptionOrNull() is CancellationException)
            assertTrue("the course waited ${(System.nanoTime() - began) / 1_000_000} ms", System.nanoTime() - began < 4_000_000_000L)
            assertTrue(files.files.isEmpty())
        } finally {
            gate.countDown()
        }
    }

    /** v0.3.16. The registration's own request is the one not dropped: the server may have made the device already,
     *  and a device forgotten here is registered again next time (the server's registration limit). Its answer is
     *  waited for and kept — and the course still ends by its cancellation, before the capture. */
    @Test
    fun aCourseCancelledWhileItsRegistrationIsAnsweredKeepsWhatTheServerGave() = runBlocking {
        val gate = CountDownLatch(1)
        server.holdRegister = gate
        try {
            val cancel = AtomicBoolean()
            val capture = ScriptedCapture()
            val result = CompletableDeferred<Result<GearExtract.Outcome?>>()
            val job = launch(Dispatchers.IO) { result.complete(runCatching { course(capture, cancelled = { cancel.get() }) }) }
            awaitUntil("the registration to be asked") { paths.contains("/v1/register") }
            cancel.set(true)
            delay(300)                                                     // the answer comes after the 취소, as a slow one would
            gate.countDown()
            val outcome = awaited("the course to end once cancelled", result)
            job.join()
            assertTrue(outcome.exceptionOrNull() is CancellationException)
            assertTrue(store.saved != null)                                // kept: the device is registered for the next time
            assertEquals(1, signers.keys.size)
            assertFalse(capture.started)
            assertEquals(listOf("/v1/challenge", "/v1/register"), paths)
        } finally {
            gate.countDown()
        }
    }

    /** v0.3.16. A 취소 that lands as the capture starts is obeyed before the game is restarted: the capture is stopped
     *  again, the game left alone. */
    @Test
    fun aCourseCancelledAsTheCaptureStartsLeavesTheGameAlone() {
        var restarts = 0
        val capture = ScriptedCapture()
        val result = runBlocking { runCatching { course(capture, restart = { restarts++; true }, cancelled = { capture.started }) } }
        assertTrue(result.exceptionOrNull() is CancellationException)
        assertTrue(capture.started)
        assertTrue(capture.stopped)
        assertEquals(0, restarts)
    }

    @Test
    fun skippedGearAndHeroesAreCountedForTheResult() {
        server.decoded = FakeGearServer.Decoded(
            units = listOf(listOf(json("""{"code":"c1144","id":12}"""), json("""{"code":"zzzzz","id":13}"""))),
            data = listOf(json("""{"code":"e1j6w","id":7,"g":5,"f":"set_speed","op":[["att",95]]}"""),
                json("""{"code":"zzzzz","id":8,"g":5,"f":"set_speed","op":[["att",95]]}"""),
                json("""{"code":"e1j6w","id":9,"g":5,"f":"set_nowhere","op":[["att",95]]}""")),   // a set nobody knows
        )
        val outcome = runBlocking { course(ScriptedCapture().apply { endsWith = "timeout" }) }
        assertEquals(3, outcome.rows)
        assertEquals(2, outcome.skippedItems)                                       // items and heroes are not alike: a swap is seen
        assertEquals(1, outcome.skippedHeroes)
    }

    @Test
    fun theCatalogsCacheIsKeptWhereTheCourseIsToldToKeepIt() {
        answer()
        server.catalog = """{"schema_version":1,"heroes":{"c1001":{"en":"Ras"}}}"""
        val folder = Files.createTempDirectory("eab-gear-course").toFile()
        try {
            val cache = File(folder, "catalog-cache.json")
            runBlocking { course(ScriptedCapture().apply { endsWith = "timeout" }, files = MemoryExtractFiles(cache = cache)) }
            assertTrue(cache.isFile)
        } finally {
            folder.deleteRecursively()
        }
    }

    @Test
    fun theFileIsNamedAsEabNamesIt() {
        assertTrue(GearExtract.fileName(clock).matches(Regex("EAB-gear-\\d{8}-\\d{6}-123000\\.json")))
        val stamp = LocalDateTime.ofInstant(Instant.ofEpochMilli(clock), ZoneId.systemDefault()).format(DateTimeFormatter.ofPattern("yyyyMMdd-HHmmss-SSSSSS"))
        assertEquals("EAB-gear-$stamp.json", GearExtract.fileName(clock))
    }

    @Test
    fun folderFilesMakeTheFolderAndNeverWriteOverOneThatIsThere() {
        val folder = Files.createTempDirectory("eab-gear-files").toFile()
        try {
            val files = FolderExtractFiles(File(folder, "gears"), File(folder, "gearopt/catalog-cache.json"))
            assertEquals("a.json", files.write("a.json", "one"))
            assertEquals("one", File(folder, "gears/a.json").readText())
            assertThrows(IOException::class.java) { files.write("a.json", "two") }
            assertEquals("one", File(folder, "gears/a.json").readText())
            assertEquals(File(folder, "gearopt/catalog-cache.json"), files.catalogCache())
            assertNull(FolderExtractFiles(File(folder, "gears"), null).catalogCache())
        } finally {
            folder.deleteRecursively()
        }
    }

    @Test
    fun everyWordIsThisAppsOwnKoreanWithTheWaitWhenTheServerNamedOne() {
        assertEquals(23, GearMessages.VALIDATION.size)
        for ((code, words) in GearMessages.VALIDATION) assertEquals(code, words, GearMessages.of(code))
        assertTrue(GearMessages.of("limit", 30).endsWith("(30초 뒤에 다시)"))
        assertFalse(GearMessages.of("limit").contains("("))
        assertFalse(GearMessages.of("no_packets", 30).contains("("))           // a wait is only the limit's to name
        val failure = GearMessages.of("failure")
        for (code in listOf("no_packets", "login", "storage", "signature", "setup", "register_limit", "server", "limit", "format", "save",
            "restart", "mixed", "vpn", "failure") + GearMessages.VALIDATION.keys) {
            assertTrue(code, GearMessages.of(code).endsWith("."))
            assertFalse("$code says of another machine", GearMessages.of(code).contains("Windows") || GearMessages.of(code).contains("블루스택"))
        }
        assertEquals(failure, GearMessages.of("no_such_word"))
        assertTrue(GearMessages.VALIDATION.values.none { it == failure })
    }
}
