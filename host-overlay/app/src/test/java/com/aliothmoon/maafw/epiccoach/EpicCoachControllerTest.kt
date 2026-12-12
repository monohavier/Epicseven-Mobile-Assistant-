package com.aliothmoon.maafw.epiccoach

import com.aliothmoon.maafw.RemoteService
import com.aliothmoon.maafw.privileged.PrivilegedServicePort
import com.aliothmoon.maafw.privileged.PrivilegedServiceState
import com.aliothmoon.maafw.privileged.RemoteCallStuckException
import com.aliothmoon.maafw.privileged.ServiceConnectResult
import com.aliothmoon.maafw.runner.DisplayResolution
import com.aliothmoon.maafw.runner.RunnerPhase
import com.aliothmoon.maafw.runner.RunnerState
import io.mockk.coEvery
import io.mockk.every
import io.mockk.mockk
import io.mockk.verify
import kotlinx.coroutines.CoroutineDispatcher
import kotlin.coroutines.CoroutineContext
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import okhttp3.Dispatcher
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Interceptor
import okhttp3.OkHttpClient
import okhttp3.Protocol
import okhttp3.Request
import okhttp3.Response
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.After
import org.junit.rules.Timeout
import org.junit.Assert.fail
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.util.Collections
import java.util.concurrent.ConcurrentHashMap
import java.io.IOException
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicReference
import kotlin.math.cos
import kotlin.math.sin

@OptIn(ExperimentalCoroutinesApi::class)
class EpicCoachControllerTest {

    /**
     * No test may hang. The scheduler's `advanceUntilIdle` spins for good when a loop that a stop should have ended is
     * still scheduling work — seen once, on a check that undid the stop's ending of the face indexing: one core for two
     * hours, and no failure reported. On the test thread nothing else can cut in, so the watchdog is JUnit's own.
     */
    @get:Rule
    val watchdog: Timeout = Timeout.seconds(120)

    private companion object {
        const val GAME = "com.stove.epic7.google"

        /** The host's `WindowManager.DISPLAY_IME_POLICY_*`: the keyboard on the app's own screen, or none. */
        const val KEYBOARD_ON_THE_APP = 1
        const val KEYBOARD_HIDDEN = 2
    }

    private class FakeStore : EpicCoachStorePort {
        var current = EpicCoachSettings()
        var cachedBootstrap: BootstrapResponse? = null
        val icons = HashMap<String, ByteArray>()

        override fun loadSettings(): EpicCoachSettings = current
        override fun saveSettings(settings: EpicCoachSettings) {
            current = settings
        }

        override fun loadBootstrapCache(): BootstrapResponse? = cachedBootstrap
        override fun saveBootstrapCache(response: BootstrapResponse) {
            cachedBootstrap = response
        }

        override fun readIconBytes(code: String): ByteArray? = icons[code]
        override fun writeIconBytes(code: String, bytes: ByteArray) {
            icons[code] = bytes
        }
        override fun dropIconBytes(code: String) {
            icons.remove(code)
        }

        override fun iconFile(code: String): File = File("/tmp/fake-$code.png")

        val faces = HashMap<String, ByteArray>()

        /** How many more reads of a face art fail, as while a disk cannot be read. */
        @Volatile var failFaceReads = 0

        /** How many more writes of a face art fail, as while a disk is full. */
        @Volatile var failFaceWrites = 0
        override fun readFaceBytes(code: String): ByteArray? {
            if (failFaceReads > 0) {
                failFaceReads--
                throw IOException("the disk cannot be read")
            }
            return faces[code]
        }

        override fun writeFaceBytes(code: String, bytes: ByteArray) {
            if (failFaceWrites > 0) {
                failFaceWrites--
                throw IOException("the disk is full")
            }
            faces[code] = bytes
        }
        override fun dropFaceBytes(code: String) {
            faces.remove(code)
        }
        override fun faceFile(code: String): File = File("/tmp/fake-face-$code.png")

        val screenTemplates = HashMap<String, ByteArray>()
        val registeredColumns = HashMap<String, ByteArray>()
        override fun readScreenTemplates(width: Int, height: Int): ByteArray? = screenTemplates["${width}x${height}"]
        override fun writeScreenTemplates(width: Int, height: Int, bytes: ByteArray) {
            screenTemplates["${width}x${height}"] = bytes
        }

        override fun readRegisteredColumns(width: Int, height: Int): ByteArray? = registeredColumns["${width}x${height}"]
        override fun writeRegisteredColumns(width: Int, height: Int, bytes: ByteArray) {
            registeredColumns["${width}x${height}"] = bytes
        }

        override fun deleteScreenTemplates() {
            screenTemplates.clear()
            registeredColumns.clear()
        }
    }

    /** Answers each call on the thread that made it, where a real pool would answer on its own. */
    private class InlineExecutor : java.util.concurrent.AbstractExecutorService() {
        private val stopped = AtomicInteger()

        override fun execute(command: Runnable) = command.run()
        override fun shutdown() {
            stopped.set(1)
        }

        override fun shutdownNow(): MutableList<Runnable> {
            stopped.set(1)
            return mutableListOf()
        }

        override fun isShutdown(): Boolean = stopped.get() == 1
        override fun isTerminated(): Boolean = stopped.get() == 1
        override fun awaitTermination(timeout: Long, unit: TimeUnit): Boolean = stopped.get() == 1
    }

    /**
     * What the web side answers. Answered on the calling thread unless [inline] is false: under virtual time a call
     * must come back before the scheduler runs out of work. With real threads the handlers run on OkHttp's own, so a
     * test may block inside them.
     */
    private class FakeWeb(private val inline: Boolean = true) {
        val recommendCalls = AtomicInteger()
        val winProbCalls = AtomicInteger()
        val meCalls = AtomicInteger()

        /**
         * A request to vouch for a token waits on this latch before it is answered. Only where the handlers run on
         * OkHttp's own threads.
         */
        val meHeld = AtomicReference<CountDownLatch?>()

        /** A recommendation request waits on this latch before it is answered, as above. */
        val recommendHeld = AtomicReference<CountDownLatch?>()

        /** When on, the site refuses a recommendation as it does one of a session that has ended. */
        @Volatile var refusesRecommend: Boolean = false
        val iconCalls = AtomicInteger()

        /** The bodies of the recommend requests, in order. */
        val recommendBodies = CopyOnWriteArrayList<String>()

        /** Requests for the face arts, however answered. */
        val faceCalls = AtomicInteger()

        /** Where each request for a face art went, in order. */
        val facePaths = CopyOnWriteArrayList<String>()

        /** How many more requests for this path are answered with a service error before it is answered properly. */
        val failFirst = ConcurrentHashMap<String, AtomicInteger>()

        /**
         * How long a request for this face-art path is held before it is answered, in ms — as a place the line can
         * barely reach holds it. Only where the handlers run on OkHttp's own threads; a held request ends as soon as
         * the caller gives the call up.
         */
        val faceStallMs = ConcurrentHashMap<String, Long>()

        /**
         * Requests for this face-art path wait on the latch before they are answered — as a line that has not come
         * through yet. Only where the handlers run on OkHttp's own threads.
         */
        val faceHeld = ConcurrentHashMap<String, CountDownLatch>()
        @Volatile var heroCount = 0
        @Volatile var iconBytes: ByteArray = byteArrayOf(1)
        @Volatile var onRecommend: (callIndex: Int) -> Unit = {}
        @Volatile var onIcon: (callIndex: Int) -> Unit = {}

        /** When on, the site vouches for whatever token it is shown, and answers a mail login with one. */
        @Volatile var acceptsLogin: Boolean = false

        val client: OkHttpClient = OkHttpClient.Builder()
            .apply { if (inline) dispatcher(Dispatcher(InlineExecutor())) }
            .addInterceptor { chain -> answer(chain) }
            .build()

        /** Holds a request for [ms] in steps, ending with an IOException as soon as the caller gives the call up. */
        private fun held(chain: Interceptor.Chain, ms: Long) {
            val deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(ms)
            while (System.nanoTime() < deadline) {
                if (chain.call().isCanceled()) throw IOException("held request given up")
                Thread.sleep(20)
            }
        }

        private fun ok(req: Request, media: String, body: ByteArray): Response = Response.Builder()
            .request(req)
            .protocol(Protocol.HTTP_1_1)
            .code(200)
            .message("ok")
            .body(body.toResponseBody(media.toMediaType()))
            .build()

        private fun answer(chain: Interceptor.Chain): Response {
            val req = chain.request()
            val path = req.url.encodedPath
            if (path.contains("/assets/face/")) {
                faceCalls.incrementAndGet()
                facePaths += path
                if (!inline) {
                    faceHeld[path]?.let { latch -> latch.await(15, TimeUnit.SECONDS) }
                    faceStallMs[path]?.let { held(chain, it) }
                }
            }
            failFirst[path]?.let { left ->
                if (left.getAndDecrement() > 0) {
                    return Response.Builder()
                        .request(req)
                        .protocol(Protocol.HTTP_1_1)
                        .code(503)
                        .message("unavailable")
                        .body("{}".toResponseBody("application/json".toMediaType()))
                        .build()
                }
            }
            return when {
                path.endsWith("/api/bootstrap") -> {
                    // As the site's catalog has since 2026-12-04: entries with no rarity
                    val heroes = (0 until heroCount).joinToString(",") {
                        """{"code":"c$it","name":"Hero $it","star":${if (it % 7 == 3) "null" else "5"},"icon":"/images/c${it}_s.png"}"""
                    }
                    val body =
                        """{"heroCount":$heroCount,"heroes":[$heroes],"available_models":[{"key":"free","label":"Standard","available":true},""" +
                            """{"key":"premium","label":"Premium","available":true}],"effective_tier":"guest"}"""
                    ok(req, "application/json", body.toByteArray())
                }

                path.endsWith("/api/recommend") -> {
                    val n = recommendCalls.incrementAndGet()
                    onRecommend(n)
                    req.body?.let { body -> recommendBodies += okio.Buffer().also { body.writeTo(it) }.readUtf8() }
                    if (!inline) recommendHeld.get()?.await(15, TimeUnit.SECONDS)
                    if (refusesRecommend) {
                        return Response.Builder()
                            .request(req)
                            .protocol(Protocol.HTTP_1_1)
                            .code(401)
                            .message("unauthorized")
                            .body("""{"detail":"expired"}""".toResponseBody("application/json".toMediaType()))
                            .build()
                    }
                    ok(req, "application/json", """{"results":[{"code":"c${9000 + n}","score":0.9}]}""".toByteArray())
                }

                path.endsWith("/api/draft/win-probability") -> {
                    winProbCalls.incrementAndGet()
                    ok(
                        req, "application/json",
                        """{"available":true,"estimated_win_probability":0.58,"opponent_win_probability":0.42,"confidence":"high"}""".toByteArray(),
                    )
                }

                path.endsWith("/api/auth/email/login") -> ok(
                    req, "application/json",
                    (if (acceptsLogin) """{"session_token":"tok-mail","user":{"email":"a@x","name":"A"}}""" else "{}").toByteArray(),
                )

                path.endsWith("/api/me") -> {
                    meCalls.incrementAndGet()
                    if (!inline) meHeld.get()?.await(15, TimeUnit.SECONDS)
                    if (acceptsLogin) {
                        return ok(req, "application/json", """{"email":"a@x","name":"A"}""".toByteArray())
                    }
                    Response.Builder()
                        .request(req)
                        .protocol(Protocol.HTTP_1_1)
                        .code(401)
                        .message("unauthorized")
                        .body("""{"detail":"expired"}""".toResponseBody("application/json".toMediaType()))
                        .build()
                }

                path.startsWith("/images/") -> {
                    onIcon(iconCalls.incrementAndGet())
                    ok(req, "image/png", iconBytes)
                }

                else -> ok(req, "application/json", "{}".toByteArray())
            }
        }
    }

    /** The card matcher as a test needs it: which arts are indexed, what a match answers, and what it was asked. */
    private class FakeCardFaces : CardFaceMatching {
        val indexed = LinkedHashSet<String>()
        val calls = ArrayList<Pair<CardFaceZone, Set<String>>>()

        /** Answers each match in turn, by its number (from 1); null is what the matcher says when it cannot place any art. */
        @Volatile var answer: (attempt: Int) -> CardFaceMatch? = { null }

        override fun indexedCount(): Int = indexed.size

        override fun isIndexed(code: String): Boolean = code in indexed

        override fun indexArt(code: String, width: Int, height: Int, argb: IntArray): Boolean {
            indexed += code
            return true
        }

        override fun match(zone: CardFaceZone, excluded: Set<String>): CardFaceMatch? {
            calls += zone to excluded
            return answer(calls.size)
        }
    }

    /** A dispatcher that keeps what it is given until the test lets it run. */
    private class HeldDispatcher : CoroutineDispatcher() {
        private val held = ArrayDeque<Runnable>()

        override fun dispatch(context: CoroutineContext, block: Runnable) {
            held.addLast(block)
        }

        /** How many runs are waiting. */
        fun pending(): Int = held.size

        fun release() {
            while (held.isNotEmpty()) held.removeFirst().run()
        }
    }

    /** A match the matcher is sure of: [code] well ahead of the rest. */
    private fun sure(code: String) = CardFaceMatch(code = code, score = 1.9f, runnerUp = 1.3f, confident = true, candidates = listOf(code to 1.9f))

    /** A match the matcher is not sure of: its best candidates, none far enough ahead. */
    private fun unsure(vararg codes: String) = CardFaceMatch(
        code = codes.first(),
        score = 1.55f,
        runnerUp = 1.4f,
        confident = false,
        candidates = codes.map { it to 1.5f },
    )

    /** The first pick each recommend request so far went by. */
    private fun firstPickOf(world: World): List<String> =
        world.web.recommendBodies.map { Regex("\"my_first_pick\":(true|false)").find(it)!!.groupValues[1] }

    /** The knobs of one test; the harness wires them into the fakes the controller talks to. */
    private class World {
        var startDisplayResults: ArrayDeque<Int> = ArrayDeque(listOf(7))
        var gameInstalled = false
        var stuckCalls: Set<String> = emptySet()
        var connectError: RuntimeException? = null
        var displayFlagTier = 0
        var capturedJpeg: ByteArray? = null
        var web = FakeWeb()
        var store = FakeStore()
        var frameDecoder: ((ByteArray) -> DecodedFrame?)? = null
        var pooledDecoder: ((ByteArray, ReusableFrameBuffers) -> DecodedFrame?)? = null
        var densityChangeHandled = true
        var nativeDisplay = DisplayConfigSpec(2400, 1080, 420)
        var cardFaces: FakeCardFaces = FakeCardFaces()

        /** How many capture intervals pass between two frames while nothing moves, on the draft screen and off it; one interval each, as in the other tests. */
        var cadence: Pair<Int, Int> = 1 to 1

        /** How many face arts are asked for at once, and how long the helper waits before asking again for one that did not come. */
        var faceDownloads: Pair<Int, Long> = 4 to 20_000L

        /** How many face arts come in before the ones that came are indexed, and how many more must come in for a guess to be looked at once more meanwhile. */
        var faceWave: Int = 24
        var faceLookEvery: Int = 64

        /** Set, and the cards are matched only when the test lets it run: a matcher that takes time. */
        var cardMatchDispatcher: HeldDispatcher? = null
        var onCaptureCall: (suspend () -> Unit)? = null
        var onBoundedCall: (suspend (String) -> Unit)? = null

        /** What reached a scope's handler: a test fails when anything does. */
        val uncaught = CopyOnWriteArrayList<Throwable>()

        /** The web calls' time limits; null for the app's own. */
        var apiTimeouts: ApiTimeouts? = null
    }

    private class Harness(val world: World, val appScope: CoroutineScope, ioDispatcher: CoroutineDispatcher) {
        /** Names of the privileged calls made through the time-limited path, in order. */
        val boundedCalls = CopyOnWriteArrayList<String>()
        val serviceState = MutableStateFlow<PrivilegedServiceState>(PrivilegedServiceState.Connected)
        val runnerState = MutableStateFlow(RunnerState())
        val service = mockk<RemoteService>(relaxed = true)
        val servicePort = mockk<PrivilegedServicePort>(relaxed = true)
        val controller: EpicCoachController

        init {
            every { service.setVirtualDisplayMode(any()) } returns true
            every { service.startVirtualDisplay() } answers { world.startDisplayResults.removeFirstOrNull() ?: 7 }
            every { service.captureFrameJpeg(any()) } answers { world.capturedJpeg }
            every { service.isPackageInstalled(GAME) } returns world.gameInstalled
            every { service.isAppOnVirtualDisplay(any()) } returns false
            every { service.getVirtualDisplayFlagTier() } returns world.displayFlagTier
            coEvery { servicePort.connect() } answers {
                world.connectError?.let { throw it }
                ServiceConnectResult.Connected
            }
            every { servicePort.serviceOrNull() } returns service
            every { servicePort.serviceState } returns serviceState
            coEvery { servicePort.callOrRestart<Any?>(any(), any(), any(), any()) } coAnswers {
                val name = arg<String>(1)
                boundedCalls += name
                // As the host's bounded path: a caller that was cancelled gets no answer, so its block is not run
                currentCoroutineContext().ensureActive()
                if (name == "captureFrameJpeg") world.onCaptureCall?.invoke()
                world.onBoundedCall?.invoke(name)
                if (name in world.stuckCalls) throw RemoteCallStuckException(name, null)
                arg<(RemoteService) -> Any?>(3)(service)
            }
            controller = EpicCoachController(
                servicePort = servicePort,
                apiClient = EpicCoachApiClient(httpClient = world.web.client, timeouts = world.apiTimeouts ?: ApiTimeouts()),
                store = world.store,
                appScope = appScope,
                ioDispatcher = ioDispatcher,
                nativeDisplayProvider = { world.nativeDisplay },
                // Through the world, so that a test may change what is decoded while the helper runs
                frameDecoder = { bytes -> world.frameDecoder?.invoke(bytes) },
                pooledFrameDecoder = { bytes, pool -> world.pooledDecoder?.invoke(bytes, pool) },
                captureIntervalMs = 600L,
                idleCaptureFactor = world.cadence.first,
                awayCaptureFactor = world.cadence.second,
                faceDownloadConcurrency = world.faceDownloads.first,
                faceRetryMs = world.faceDownloads.second,
                faceWave = world.faceWave,
                faceLookEvery = world.faceLookEvery,
                runnerState = runnerState,
                densityChangeHandled = { world.densityChangeHandled },
                cardFaces = world.cardFaces,
                cardMatchDispatcher = world.cardMatchDispatcher ?: ioDispatcher,
            )
        }
    }

    private val scopes = ArrayList<CoroutineScope>()

    private var lastWorld: World? = null

    @After
    fun tearDown() {
        scopes.forEach { it.cancel() }
        lastWorld?.uncaught?.firstOrNull()?.let { throw AssertionError("uncaught in the controller's scope", it) }
    }

    /**
     * The controller's own scope on the test scheduler. Its watchers collect for as long as the controller lives, so
     * they must not be children of the test coroutine, which is expected to finish.
     */
    private fun newScope(dispatcher: CoroutineDispatcher, world: World): CoroutineScope {
        lastWorld = world
        return            CoroutineScope(SupervisorJob() + dispatcher + CoroutineExceptionHandler { _, e -> world.uncaught += e })
                .also(scopes::add)
    }

    private fun TestScope.harness(world: World = World()): Harness {
        val dispatcher = StandardTestDispatcher(testScheduler)
        val scope = newScope(dispatcher, world)
        // The helper may still be running when the test body ends. Its capture tick would keep the virtual clock
        // going for good while runTest drains the scheduler at the end, so the helper stops with the test body.
        coroutineContext[Job]?.invokeOnCompletion { scope.cancel() }
        return Harness(world, scope, dispatcher)
    }

    /** A catalog and its icon files already on disk: indexing them needs no network. */
    private fun cachedIcons(world: World = World()): World {
        world.store.cachedBootstrap = BootstrapResponse(heroes = listOf(HeroInfo(code = "c1001"), HeroInfo(code = "c1002")))
        world.store.icons["c1001"] = byteArrayOf(1)
        world.store.icons["c1002"] = byteArrayOf(2)
        world.frameDecoder = { bytes -> DecodedFrame(112, 112, syntheticPortrait(bytes[0].toInt(), 112)) }
        return world
    }

    /** Real threads and real waits, for behaviour that virtual time cannot show (concurrency, blocked calls). */
    private fun awaitUntil(what: String, state: () -> String = { "" }, condition: () -> Boolean) {
        val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(15)
        while (!condition()) {
            if (System.nanoTime() > deadline) fail("timed out waiting for $what; ${state()}")
            Thread.sleep(10)
        }
    }

    /** The web answering on its own threads: the test's scheduler is run, without moving time, until [condition] holds. */
    private fun TestScope.pumpUntil(what: String, state: () -> String = { "" }, condition: () -> Boolean) {
        val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(15)
        while (!condition()) {
            if (System.nanoTime() > deadline) fail("timed out waiting for $what; ${state()}")
            runCurrent()
            Thread.sleep(5)
        }
        runCurrent()
    }

    private val EpicCoachController.running get() = uiState.value.running
    private val EpicCoachController.switching get() = uiState.value.switchingDisplay
    private val EpicCoachController.resolution get() = uiState.value.activeResolution

    @Test
    fun `start rejects while a script run is busy, whether the tab says so or the runner does`() = runTest {
        val h = harness()
        h.controller.start(isTasksBusy = true)
        advanceUntilIdle()

        assertFalse(h.controller.running)
        assertNull(h.controller.resolution)
        assertNotNull(h.controller.uiState.value.errorMessage)

        // The tab's flag was stale, but the runner itself is busy: still no display change
        h.controller.clearError()
        h.runnerState.value = RunnerState(phase = RunnerPhase.Preparing)
        h.controller.start(isTasksBusy = false)
        advanceUntilIdle()

        assertFalse(h.controller.running)
        assertNotNull(h.controller.uiState.value.errorMessage)
        verify(exactly = 0) { h.service.setVirtualDisplayResolution(any(), any(), any()) }
    }

    @Test
    fun `start switches the virtual display to landscape native through bounded calls and stop restores 720p`() = runTest {
        val h = harness()
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()

        assertTrue(h.controller.running)
        assertTrue(h.controller.isActive)
        assertEquals(DisplayResolution(2400, 1080), h.controller.resolution)
        verify(exactly = 1) { h.service.setVirtualDisplayResolution(2400, 1080, 420) }
        verify(exactly = 1) { h.service.startVirtualDisplay() }
        assertTrue(
            h.boundedCalls.containsAll(listOf("setVirtualDisplayMode", "setVirtualDisplayResolution", "startVirtualDisplay")),
        )

        h.controller.stop()
        advanceUntilIdle()

        assertFalse(h.controller.running)
        assertFalse(h.controller.isActive)
        assertFalse(h.controller.switching)
        assertNull(h.controller.resolution)
        verify(exactly = 1) { h.service.setVirtualDisplayResolution(1280, 720, 240) }
        // The resolution change rebuilds the display; making sure it exists costs one idempotent call
        verify(exactly = 2) { h.service.startVirtualDisplay() }
    }

    @Test
    fun `while running the game's input fields bring up the phone's keyboard, and stopping hides it again`() = runTest {
        val h = harness()
        every { h.service.setVirtualDisplayImePolicy(any()) } returns true
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()

        assertTrue(h.controller.running)
        assertEquals(true, h.controller.uiState.value.gameKeyboard)
        // Asked for before the display is made (a display that is to bring the keyboard up has to be able to hold
        // the top focus, which is settled when it is made), and again once it is up
        val asked = h.boundedCalls.withIndex().filter { it.value == "setVirtualDisplayImePolicy" }.map { it.index }
        assertEquals(2, asked.size)
        assertTrue(asked[0] < h.boundedCalls.indexOf("setVirtualDisplayResolution"))
        assertTrue(asked[0] < h.boundedCalls.indexOf("startVirtualDisplay"))
        assertTrue(asked[1] > h.boundedCalls.indexOf("startVirtualDisplay"))
        verify(exactly = 2) { h.service.setVirtualDisplayImePolicy(KEYBOARD_ON_THE_APP) }
        verify(exactly = 0) { h.service.setVirtualDisplayImePolicy(KEYBOARD_HIDDEN) }

        h.controller.stop()
        advanceUntilIdle()

        assertNull(h.controller.uiState.value.gameKeyboard)
        // Hidden before anything else is put back, so that a display rebuilt for the scripts is built without it
        assertTrue(h.boundedCalls.lastIndexOf("setVirtualDisplayImePolicy") < h.boundedCalls.lastIndexOf("setVirtualDisplayResolution"))
        verify(exactly = 1) { h.service.setVirtualDisplayImePolicy(KEYBOARD_HIDDEN) }
    }

    @Test
    fun `the keyboard is asked for in time for a display that is rebuilt at the start`() = runTest {
        // With the setting off the display is made anew at every start: the ask has to come before it goes, or the
        // new display cannot bring the keyboard up
        val h = harness()
        every { h.service.setVirtualDisplayImePolicy(any()) } returns true
        h.controller.updateSettings { it.copy(resizeWithoutRestart = false) }
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()

        assertTrue(h.controller.running)
        assertEquals(true, h.controller.uiState.value.gameKeyboard)
        val asked = h.boundedCalls.indexOf("setVirtualDisplayImePolicy")
        assertTrue(asked > h.boundedCalls.indexOf("stopVirtualDisplay"))
        assertTrue(asked < h.boundedCalls.indexOf("setVirtualDisplayResolution"))
        assertTrue(asked < h.boundedCalls.indexOf("startVirtualDisplay"))
    }

    @Test
    fun `with the game's keyboard switched off the display is asked for none, at the start as at the stop`() = runTest {
        val h = harness()
        every { h.service.setVirtualDisplayImePolicy(any()) } returns true
        h.controller.updateSettings { it.copy(gameKeyboard = false) }
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()

        assertTrue(h.controller.running)
        assertNull(h.controller.uiState.value.gameKeyboard)
        // Hidden before the display is made as well as after it is up
        verify(exactly = 2) { h.service.setVirtualDisplayImePolicy(KEYBOARD_HIDDEN) }
        verify(exactly = 0) { h.service.setVirtualDisplayImePolicy(KEYBOARD_ON_THE_APP) }

        h.controller.stop()
        advanceUntilIdle()

        verify(exactly = 3) { h.service.setVirtualDisplayImePolicy(KEYBOARD_HIDDEN) }
    }

    @Test
    fun `a device that will not let the keyboard be shown for the game is no reason not to start`() = runTest {
        val h = harness()
        every { h.service.setVirtualDisplayImePolicy(any()) } returns false
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()

        assertTrue(h.controller.running)
        assertNull(h.controller.uiState.value.errorMessage)
        assertEquals(false, h.controller.uiState.value.gameKeyboard)
        verify(exactly = 0) { h.service.stopVirtualDisplay() }
    }

    @Test
    fun `a privileged service that does not know the keyboard call is no reason not to start either`() = runTest {
        val h = harness()
        // What a privileged process left over from an older app answers
        every { h.service.setVirtualDisplayImePolicy(any()) } throws IllegalStateException("Method setVirtualDisplayImePolicy is unimplemented in the remote process")
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()

        assertTrue(h.controller.running)
        assertNull(h.controller.uiState.value.errorMessage)
        assertEquals(false, h.controller.uiState.value.gameKeyboard)
    }

    @Test
    fun `the keyboard setting changed while running is asked for at once`() = runTest {
        val h = harness()
        every { h.service.setVirtualDisplayImePolicy(any()) } returns true
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()
        assertEquals(true, h.controller.uiState.value.gameKeyboard)

        h.controller.updateSettings { it.copy(gameKeyboard = false) }
        testScheduler.runCurrent()

        assertNull(h.controller.uiState.value.gameKeyboard)
        verify(exactly = 1) { h.service.setVirtualDisplayImePolicy(KEYBOARD_HIDDEN) }

        h.controller.updateSettings { it.copy(gameKeyboard = true) }
        testScheduler.runCurrent()

        assertEquals(true, h.controller.uiState.value.gameKeyboard)
        // Twice at the start, once for the change
        verify(exactly = 3) { h.service.setVirtualDisplayImePolicy(KEYBOARD_ON_THE_APP) }
    }

    @Test
    fun `a start given up after the keyboard was asked for hides it again`() = runTest {
        // The runner becomes busy just as the display is up: the start is given up and everything is put back
        val h = harness()
        every { h.service.setVirtualDisplayImePolicy(any()) } answers {
            h.runnerState.value = RunnerState(phase = RunnerPhase.Preparing)
            true
        }
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()

        assertFalse(h.controller.running)
        assertNull(h.controller.uiState.value.gameKeyboard)
        verify(exactly = 2) { h.service.setVirtualDisplayImePolicy(KEYBOARD_ON_THE_APP) }
        verify(exactly = 1) { h.service.setVirtualDisplayImePolicy(KEYBOARD_HIDDEN) }
    }

    @Test
    fun `stop puts the game back on the restored 720p display`() = runTest {
        val h = harness(World().apply { gameInstalled = true })
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()
        verify(exactly = 1) { h.service.moveAppToVirtualDisplay(GAME) }

        h.controller.stop()
        advanceUntilIdle()

        val restoredAt = h.boundedCalls.lastIndexOf("setVirtualDisplayResolution")
        val movedAt = h.boundedCalls.lastIndexOf("moveAppToVirtualDisplay")
        assertTrue("the game is moved only after 720p is set", restoredAt >= 0 && restoredAt < movedAt)
        verify(exactly = 2) { h.service.moveAppToVirtualDisplay(GAME) }
        assertFalse(h.controller.running)
    }

    @Test
    fun `a failed native start brings back the 720p display it found open, with the game on it`() = runTest {
        val world = World().apply {
            startDisplayResults = ArrayDeque(listOf(-1, 7))
            gameInstalled = true
        }
        val h = harness(world)

        h.controller.start(isTasksBusy = false)
        advanceUntilIdle()

        assertFalse(h.controller.running)
        assertFalse(h.controller.switching)
        assertNull(h.controller.resolution)
        assertNotNull(h.controller.uiState.value.errorMessage)
        verify(exactly = 1) { h.service.setVirtualDisplayResolution(2400, 1080, 420) }
        verify(exactly = 1) { h.service.setVirtualDisplayResolution(1280, 720, 240) }
        // The native attempt failed; the 720p display the user had is opened again
        verify(exactly = 2) { h.service.startVirtualDisplay() }
        verify(exactly = 1) { h.service.moveAppToVirtualDisplay(GAME) }
    }

    @Test
    fun `a failed native start leaves the display closed when none was open before`() = runTest {
        val world = World().apply {
            startDisplayResults = ArrayDeque(listOf(-1, 7))
            displayFlagTier = -1
        }
        val h = harness(world)

        h.controller.start(isTasksBusy = false)
        advanceUntilIdle()

        assertFalse(h.controller.running)
        verify(exactly = 1) { h.service.startVirtualDisplay() }
        verify(exactly = 0) { h.service.moveAppToVirtualDisplay(any()) }
    }

    @Test
    fun `a script run that begins while the display is being switched makes the start give the screen back`() = runTest {
        // The run does not wait for this start, and the script needs its 720p screen
        val h = harness()
        every { h.service.startVirtualDisplay() } answers {
            h.runnerState.value = RunnerState(phase = RunnerPhase.Preparing)
            7
        }

        h.controller.start(isTasksBusy = false)
        advanceUntilIdle()

        assertFalse(h.controller.running)
        assertFalse(h.controller.switching)
        assertNull(h.controller.resolution)
        assertNotNull(h.controller.uiState.value.errorMessage)
        verify(exactly = 1) { h.service.setVirtualDisplayResolution(2400, 1080, 420) }
        verify(exactly = 1) { h.service.setVirtualDisplayResolution(1280, 720, 240) }
        verify(exactly = 0) { h.service.moveAppToVirtualDisplay(any()) }
    }

    @Test
    fun `a privileged call that hangs while starting rolls back to 720p and leaves nothing stuck`() = runTest {
        val world = World().apply {
            stuckCalls = setOf("moveAppToVirtualDisplay")
            gameInstalled = true
        }
        val h = harness(world)

        h.controller.start(isTasksBusy = false)
        advanceUntilIdle()

        assertFalse(h.controller.running)
        assertFalse(h.controller.switching)
        assertNull(h.controller.resolution)
        assertNotNull(h.controller.uiState.value.errorMessage)
        verify(exactly = 1) { h.service.setVirtualDisplayResolution(1280, 720, 240) }
        verify(exactly = 2) { h.service.startVirtualDisplay() }
    }

    @Test
    fun `an exception before the display is touched clears the switching flag`() = runTest {
        val h = harness(World().apply { connectError = IllegalStateException("binder dead") })

        h.controller.start(isTasksBusy = false)
        advanceUntilIdle()

        assertFalse(h.controller.running)
        assertFalse(h.controller.switching)
        assertNull(h.controller.resolution)
        assertNotNull(h.controller.uiState.value.errorMessage)
    }

    @Test
    fun `the privileged service dying while running stops EpicCoach instead of pretending the native display is still there`() = runTest {
        val h = harness()
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()
        assertTrue(h.controller.running)

        h.serviceState.value = PrivilegedServiceState.Died
        advanceUntilIdle()

        assertFalse(h.controller.running)
        assertFalse(h.controller.isActive)
        assertNull(h.controller.resolution)
        assertNotNull(h.controller.uiState.value.statusMessage)
    }

    @Test
    fun `a script run started by another path stops EpicCoach capture and leaves the display to the runner`() = runTest {
        val h = harness()
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()
        assertTrue(h.controller.running)
        val resolutionCalls = h.boundedCalls.count { it == "setVirtualDisplayResolution" }

        h.runnerState.value = RunnerState(phase = RunnerPhase.Preparing)
        advanceUntilIdle()

        assertFalse(h.controller.running)
        assertNull(h.controller.resolution)
        assertEquals(resolutionCalls, h.boundedCalls.count { it == "setVirtualDisplayResolution" })
    }

    @Test
    fun `icons are indexed on first start, not at app launch`() = runTest {
        val h = harness(cachedIcons())
        advanceUntilIdle()
        assertEquals(0, h.controller.uiState.value.indexedHeroCount)

        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()

        assertEquals(2, h.controller.uiState.value.indexedHeroCount)
    }

    @Test
    fun `capture ticks read the frame through the bounded path into a reused buffer`() = runTest {
        val world = cachedIcons()
        world.capturedJpeg = byteArrayOf(1)
        val decodes = AtomicInteger()
        val pools = Collections.synchronizedSet(HashSet<ReusableFrameBuffers>())
        world.pooledDecoder = { _, pool ->
            decodes.incrementAndGet()
            pools += pool
            null
        }
        val h = harness(world)

        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()

        assertEquals(2, h.controller.uiState.value.indexedHeroCount)
        assertEquals(1, decodes.get())
        assertTrue(h.boundedCalls.contains("captureFrameJpeg"))

        testScheduler.advanceTimeBy(601)
        testScheduler.runCurrent()

        assertEquals(2, decodes.get())
        assertEquals("every tick decodes into the one buffer", 1, pools.size)
    }

    @Test
    fun `a failing icon decode does not leave the catalog stuck syncing`() = runTest {
        val world = World().apply {
            web.heroCount = 2
            frameDecoder = { throw IllegalStateException("broken png") }
        }
        val h = harness(world)

        h.controller.refreshCatalog(forceIcons = false)
        advanceUntilIdle()

        assertFalse(h.controller.uiState.value.catalogSyncing)
        assertEquals(2, h.controller.uiState.value.heroes.size)
    }

    @Test
    fun `a corrupt icon download is not kept in the cache`() = runTest {
        val world = World().apply {
            web.heroCount = 1
            web.iconBytes = "BAD".toByteArray()
            frameDecoder = { bytes ->
                if (String(bytes) == "BAD") null else DecodedFrame(112, 112, syntheticPortrait(1, 112))
            }
        }
        val h = harness(world)

        h.controller.refreshCatalog(forceIcons = false)
        advanceUntilIdle()

        assertFalse(world.store.icons.containsKey("c0"))
        assertEquals(0, h.controller.uiState.value.indexedHeroCount)
    }

    @Test
    fun `icons download a few at a time and are decoded one at a time`() {
        val iconInFlight = AtomicInteger()
        val iconPeak = AtomicInteger()
        val decodeInFlight = AtomicInteger()
        val decodePeak = AtomicInteger()
        val world = World().apply {
            web = FakeWeb(inline = false)
            web.heroCount = 24
            web.onIcon = {
                iconInFlight.incrementAndGet()
                iconPeak.updateAndGet { peak -> maxOf(peak, iconInFlight.get()) }
                Thread.sleep(30)
                iconInFlight.decrementAndGet()
            }
            frameDecoder = { bytes ->
                decodeInFlight.incrementAndGet()
                decodePeak.updateAndGet { peak -> maxOf(peak, decodeInFlight.get()) }
                Thread.sleep(2)
                decodeInFlight.decrementAndGet()
                DecodedFrame(112, 112, syntheticPortrait(bytes[0].toInt(), 112))
            }
        }
        val h = Harness(world, newScope(Dispatchers.IO, world), Dispatchers.IO)

        h.controller.refreshCatalog(forceIcons = false)
        // "not syncing" also holds in the instant before the refresh starts, so wait for the outcome itself: the face
        // arts of the same catalog are indexed after the icons
        awaitUntil("the 24 icons and face arts to be indexed", state = {
            "count=${h.controller.uiState.value.indexedHeroCount} faces=${h.controller.uiState.value.indexedFaceCount} " +
                "syncing=${h.controller.uiState.value.catalogSyncing} " +
                "error=${h.controller.uiState.value.errorMessage} iconCalls=${world.web.iconCalls.get()} " +
                "uncaught=${world.uncaught}"
        }) {
            h.controller.uiState.value.indexedHeroCount == 24 && h.controller.uiState.value.indexedFaceCount == 24 &&
                !h.controller.uiState.value.catalogSyncing
        }

        assertTrue("peak concurrent icon requests ${iconPeak.get()}", iconPeak.get() <= 4)
        assertEquals("peak concurrent decodes ${decodePeak.get()}", 1, decodePeak.get())
        assertTrue("nothing should reach the scope's handler: ${world.uncaught}", world.uncaught.isEmpty())
    }

    @Test
    fun `a newer recommendation is never overwritten by a superseded one and the spinner clears`() {
        val releaseFirst = java.util.concurrent.CountDownLatch(1)
        val released = AtomicInteger()
        val world = World().apply { web = FakeWeb(inline = false) }
        world.web.onRecommend = { call ->
            if (call == 1) releaseFirst.await(15, TimeUnit.SECONDS)
            released.incrementAndGet()
        }
        val h = Harness(world, newScope(Dispatchers.IO, world), Dispatchers.IO)
        val slot0 = SlotRef(DraftSlotKind.ALLY_PICK, 0)
        val slot1 = SlotRef(DraftSlotKind.ALLY_PICK, 1)

        // Request 1 is still being answered when the draft moves on and request 2 goes out
        h.controller.setSlotManually(slot0, "c1001")
        awaitUntil("the first recommend call") { world.web.recommendCalls.get() >= 1 }
        h.controller.setSlotManually(slot1, "c1002")
        awaitUntil("the second answer") { h.controller.uiState.value.recommendations.firstOrNull()?.code == "c9002" }

        releaseFirst.countDown()
        awaitUntil("the first request to come back") { released.get() > 0 }
        Thread.sleep(300)

        assertEquals("c9002", h.controller.uiState.value.recommendations.first().code)
        assertFalse(h.controller.uiState.value.loadingRecommend)
        assertTrue("nothing should reach the scope's handler: ${world.uncaught}", world.uncaught.isEmpty())
    }

    @Test
    fun `changing a setting that does not alter the request does not spend another recommendation`() = runTest {
        val h = harness()
        h.controller.setSlotManually(SlotRef(DraftSlotKind.ALLY_PICK, 0), "c1001")
        advanceUntilIdle()
        assertEquals(1, h.world.web.recommendCalls.get())

        h.controller.updateSettings { it.copy(autoRecognizeEnabled = false) }
        advanceUntilIdle()
        assertEquals(1, h.world.web.recommendCalls.get())

        h.controller.updateSettings { it.copy(modelKey = "premium") }
        advanceUntilIdle()
        assertEquals(2, h.world.web.recommendCalls.get())
    }

    @Test
    fun `a rejected session token is not verified again on every sync`() = runTest {
        val h = harness()

        repeat(3) {
            h.controller.applySessionToken("tok")
            advanceUntilIdle()
        }

        assertEquals(1, h.world.web.meCalls.get())
        assertTrue(h.controller.uiState.value.authExpired)
    }

    @Test
    fun `stored settings are loaded before any change is persisted`() = runTest {
        val world = World().apply { store.current = EpicCoachSettings(sessionToken = "tok", modelKey = "premium") }
        val h = harness(world)
        advanceUntilIdle()

        assertEquals("tok", h.controller.uiState.value.settings.sessionToken)
        assertEquals("premium", h.controller.uiState.value.settings.modelKey)

        h.controller.updateSettings { it.copy(rosterMode = "owned_only") }
        advanceUntilIdle()

        assertEquals(
            EpicCoachSettings(sessionToken = "tok", modelKey = "premium", rosterMode = "owned_only"),
            world.store.current,
        )
    }

    @Test
    fun `manual slot edit locks slot, requests recommendation once per unique signature, and fetches win probability when complete`() = runTest {
        val h = harness()

        val slot = SlotRef(DraftSlotKind.ALLY_PICK, 0)
        h.controller.setSlotManually(slot, "c1001")
        advanceUntilIdle()
        assertEquals("c1001", h.controller.uiState.value.draftState.slotValue(slot))
        assertTrue(slot in h.controller.uiState.value.draftState.lockedSlots)
        assertEquals(1, h.world.web.recommendCalls.get())
        assertEquals(1, h.controller.uiState.value.recommendations.size)

        // Setting the exact same value again does NOT re-call /api/recommend
        h.controller.setSlotManually(slot, "c1001")
        advanceUntilIdle()
        assertEquals(1, h.world.web.recommendCalls.get())

        // Complete the full draft (2+2 prebans, 5+5 picks, 2 final bans) -> triggers win-probability
        h.controller.setSlotManually(SlotRef(DraftSlotKind.ALLY_PREBAN, 0), "b1")
        h.controller.setSlotManually(SlotRef(DraftSlotKind.ALLY_PREBAN, 1), "b2")
        h.controller.setSlotManually(SlotRef(DraftSlotKind.ENEMY_PREBAN, 0), "b3")
        h.controller.setSlotManually(SlotRef(DraftSlotKind.ENEMY_PREBAN, 1), "b4")
        listOf("c1002", "c1003", "c1004", "c1005").forEachIndexed { i, code ->
            h.controller.setSlotManually(SlotRef(DraftSlotKind.ALLY_PICK, i + 1), code)
        }
        listOf("e1", "e2", "e3", "e4", "e5").forEachIndexed { i, code ->
            h.controller.setSlotManually(SlotRef(DraftSlotKind.ENEMY_PICK, i), code)
        }
        h.controller.setSlotManually(SlotRef(DraftSlotKind.ALLY_FINAL_BAN, 0), "e1")
        h.controller.setSlotManually(SlotRef(DraftSlotKind.ENEMY_FINAL_BAN, 0), "c1001")
        advanceUntilIdle()

        assertTrue(h.world.web.winProbCalls.get() >= 1)
        assertEquals(0.58f, h.controller.uiState.value.winProbability?.normalizedAllyProbability ?: 0f, 0.001f)
    }

    // ── the display switch (2026-12-03): the game is not sent back to its title screen ──

    @Test
    fun `a display that is up is resized where it stands, so nothing that runs on it is ended`() = runTest {
        val h = harness(World().apply { gameInstalled = true })
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()
        h.controller.stop()
        advanceUntilIdle()

        // Rebuilding the display (a stop before the size changes) is gone from the way there and the way back
        verify(exactly = 0) { h.service.stopVirtualDisplay() }
        assertEquals(2, h.boundedCalls.count { it == "setVirtualDisplayResolution" })
    }

    @Test
    fun `with the setting off the display is rebuilt for the switch, as it was before`() = runTest {
        val world = World().apply {
            gameInstalled = true
            store = FakeStore().apply { current = EpicCoachSettings(resizeWithoutRestart = false) }
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()
        h.controller.stop()
        advanceUntilIdle()

        // Each size change is preceded by the display being taken down, and the keyboard is settled before the
        // display made in between: asked for at the start (it has to be able to bring the keyboard up), hidden at the
        // stop (the scripts' display must not be able to)
        val changes = h.boundedCalls.indices.filter { h.boundedCalls[it] == "setVirtualDisplayResolution" }
        assertEquals(2, changes.size)
        val (start, stop) = changes
        assertEquals(
            listOf("stopVirtualDisplay", "setVirtualDisplayImePolicy"),
            h.boundedCalls.subList(start - 2, start),
        )
        assertEquals(
            listOf("setVirtualDisplayImePolicy", "stopVirtualDisplay"),
            h.boundedCalls.subList(stop - 2, stop),
        )
        verify(exactly = 2) { h.service.stopVirtualDisplay() }
    }

    @Test
    fun `the display keeps its dpi unless the game takes a density change without being started over`() = runTest {
        val h = harness(World().apply { densityChangeHandled = false })
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()

        assertEquals(DisplayResolution(2400, 1080), h.controller.resolution)
        verify(exactly = 1) { h.service.setVirtualDisplayResolution(2400, 1080, 240) }
    }

    // ── draft screen recognition (2026-12-03): a registered screen keeps other screens from being read ──

    private fun TestScope.nextTick() {
        testScheduler.advanceTimeBy(601)
        testScheduler.runCurrent()
    }

    private fun allPicks(): Set<SlotRef> =
        (0 until 5).flatMap { listOf(SlotRef(DraftSlotKind.ALLY_PICK, it), SlotRef(DraftSlotKind.ENEMY_PICK, it)) }.toSet()

    /** A running helper whose virtual display shows what [shown] returns at the time. */
    private fun TestScope.runningWithScreen(cadence: Pair<Int, Int> = 1 to 1, shown: () -> DecodedFrame): Pair<Harness, World> {
        val world = cachedIcons().apply { this.cadence = cadence }
        world.capturedJpeg = byteArrayOf(1)
        world.pooledDecoder = { _, _ -> shown() }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()
        return h to world
    }

    /** The draft after the first pick: one ally card, every other slot still empty. */
    private fun firstPickTaken() = draftFrame(
        960, 540,
        ally = listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
        enemy = List(5) { RowState.EMPTY },
    )

    /** The end of the pick phase: both columns full, so no empty slot is left to say where they are. */
    private fun allPicksTaken() = draftFrame(960, 540, List(5) { RowState.CARD }, List(5) { RowState.CARD })

    @Test
    fun `a pick the game has made is noted once it has held for two frames, and the site is not asked until its hero is entered`() = runTest {
        val (h, world) = runningWithScreen { firstPickTaken() }
        val ally0 = SlotRef(DraftSlotKind.ALLY_PICK, 0)
        // The first tick has read one frame: one frame is not a pick yet
        assertTrue(h.controller.uiState.value.draftState.unknownPicks.isEmpty())

        nextTick()

        assertEquals(setOf(ally0), h.controller.uiState.value.draftState.unknownPicks)
        assertNull(h.controller.uiState.value.draftState.slotValue(ally0))
        assertTrue(h.controller.uiState.value.onDraftScreen)
        assertEquals("nine empty slots vote for the screen", 9, h.controller.uiState.value.emptySlotsSeen)
        assertEquals("one pick row holds a card", 1, h.controller.uiState.value.cardsSeen)
        repeat(3) { nextTick() }
        assertEquals("nothing is asked of the site while a pick is unknown", 0, world.web.recommendCalls.get())

        // The user enters the hero: the pick is known, and the draft is worth asking about
        h.controller.setSlotManually(ally0, "c1001")
        testScheduler.runCurrent()

        assertTrue(h.controller.uiState.value.draftState.unknownPicks.isEmpty())
        assertEquals("c1001", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals(1, world.web.recommendCalls.get())
    }

    @Test
    fun `a noted pick is dropped once its row has shown an empty slot for three frames`() = runTest {
        var shown = firstPickTaken()
        val (h, _) = runningWithScreen { shown }
        val ally0 = SlotRef(DraftSlotKind.ALLY_PICK, 0)
        nextTick()
        assertEquals(setOf(ally0), h.controller.uiState.value.draftState.unknownPicks)

        shown = draftFrame(960, 540, List(5) { RowState.EMPTY }, List(5) { RowState.EMPTY })
        repeat(2) { nextTick() }
        assertEquals(setOf(ally0), h.controller.uiState.value.draftState.unknownPicks)

        nextTick()
        assertTrue(h.controller.uiState.value.draftState.unknownPicks.isEmpty())
    }

    @Test
    fun `a hero entered by hand is not undone by the screen, and a card seen on one frame is not a pick`() = runTest {
        var shown = firstPickTaken()
        val (h, _) = runningWithScreen { shown }
        val ally0 = SlotRef(DraftSlotKind.ALLY_PICK, 0)
        val ally2 = SlotRef(DraftSlotKind.ALLY_PICK, 2)
        val ally3 = SlotRef(DraftSlotKind.ALLY_PICK, 3)
        h.controller.setSlotManually(ally3, "c1002")

        // The game's third ally slot is empty on every frame: what the user entered stays
        repeat(3) { nextTick() }
        assertEquals("c1002", h.controller.uiState.value.draftState.slotValue(ally3))

        // A card in the third slot for one frame only — flying in, or a flicker — is gone the next
        shown = draftFrame(
            960, 540,
            ally = listOf(RowState.CARD, RowState.EMPTY, RowState.CARD, RowState.EMPTY, RowState.EMPTY),
            enemy = List(5) { RowState.EMPTY },
        )
        nextTick()
        assertFalse(ally2 in h.controller.uiState.value.draftState.unknownPicks)
        shown = firstPickTaken()
        nextTick()
        nextTick()
        assertEquals(setOf(ally0), h.controller.uiState.value.draftState.unknownPicks)
    }

    @Test
    fun `with no screen registered, a frame that shows fewer than two empty slots is not read`() = runTest {
        val (h, world) = runningWithScreen { allPicksTaken() }

        repeat(3) { nextTick() }

        assertTrue(h.controller.uiState.value.draftState.unknownPicks.isEmpty())
        assertFalse(h.controller.uiState.value.onDraftScreen)
        assertEquals(0, h.controller.uiState.value.emptySlotsSeen)
        assertEquals(0, world.web.recommendCalls.get())
    }

    // ── how often frames are read (2026-12-06, design §14) ──

    private fun Harness.captures() = boundedCalls.count { it == "captureFrameJpeg" }

    @Test
    fun `frames come every interval while the picks may still be moving, then every third`() = runTest {
        val (h, _) = runningWithScreen(cadence = Pair(3, 4)) { firstPickTaken() }

        // The first frame found the columns, the second the pick: each keeps the quick cadence for twelve frames
        assertEquals(1, h.captures())
        repeat(12) { nextTick() }
        assertEquals("twelve more frames, one per interval", 13, h.captures())
        nextTick()
        assertEquals("the twelfth after the pick was the last quick one", 14, h.captures())

        // Nothing moved since: one frame in three
        nextTick()
        nextTick()
        assertEquals("two intervals on: nothing read", 14, h.captures())
        nextTick()
        assertEquals(15, h.captures())
        repeat(2) { nextTick() }
        assertEquals(15, h.captures())
        nextTick()
        assertEquals(16, h.captures())
    }

    @Test
    fun `a card where the frame before showed none brings the quick cadence back at once`() = runTest {
        var shown = firstPickTaken()
        val (h, _) = runningWithScreen(cadence = Pair(3, 4)) { shown }
        // Past the quick cadence: every third interval now
        repeat(14) { nextTick() }
        assertEquals(14, h.captures())

        // The game's second pick: seen on the slow frame, noted on the next — which is one interval later, not three
        shown = draftFrame(
            960, 540,
            ally = listOf(RowState.CARD, RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
            enemy = List(5) { RowState.EMPTY },
        )
        nextTick()
        nextTick()
        assertEquals("one interval later", 15, h.captures())
        nextTick()
        assertEquals(SlotRef(DraftSlotKind.ALLY_PICK, 1), h.controller.uiState.value.draftState.unknownPicks.last())
        assertEquals(16, h.captures())
        repeat(12) { nextTick() }
        assertEquals("and quick again for twelve frames", 28, h.captures())
        repeat(2) { nextTick() }
        assertEquals(28, h.captures())
    }

    @Test
    fun `off the draft screen a frame is read every fourth interval, and the draft brings the quick cadence back`() = runTest {
        var shown = allPicksTaken()
        val (h, _) = runningWithScreen(cadence = Pair(3, 4)) { shown }
        assertFalse(h.controller.uiState.value.onDraftScreen)

        // No empty slot and no column known: not the draft, and nothing to read quickly
        repeat(3) { nextTick() }
        assertEquals("three intervals on: nothing read", 1, h.captures())
        nextTick()
        assertEquals("the fourth", 2, h.captures())
        repeat(3) { nextTick() }
        assertEquals(2, h.captures())
        nextTick()
        assertEquals(3, h.captures())

        // The draft comes up: found by the frame that was due anyway, and read every interval from then on
        shown = firstPickTaken()
        repeat(3) { nextTick() }
        assertEquals(3, h.captures())
        nextTick()
        assertEquals(4, h.captures())
        assertTrue(h.controller.uiState.value.onDraftScreen)
        nextTick()
        assertEquals(5, h.captures())
        nextTick()
        assertEquals(6, h.captures())
    }

    @Test
    fun `a frame that shows what the one before did tells the interface nothing`() = runTest {
        val (h, _) = runningWithScreen { firstPickTaken() }
        val shown = ArrayList<EpicCoachUiState>()
        backgroundScope.launch(UnconfinedTestDispatcher(testScheduler)) { h.controller.uiState.collect { shown += it } }
        nextTick()
        nextTick()
        // The pick is noted by now; the frames after it show the same screen
        assertEquals(setOf(SlotRef(DraftSlotKind.ALLY_PICK, 0)), h.controller.uiState.value.draftState.unknownPicks)
        val told = shown.size
        repeat(5) { nextTick() }
        assertEquals("five frames, no change to draw", told, shown.size)
        assertEquals(1, h.controller.uiState.value.cardsSeen)
    }

    @Test
    fun `a face art that one place will not give is had from the other`() = runTest {
        val world = cachedIcons().apply {
            capturedJpeg = byteArrayOf(1)
            pooledDecoder = { _, _ -> firstPickTaken() }
            // The first place fails every time it is asked in this session
            web.failFirst["/CeciliaBot/E7Assets-Temp/main/assets/face/c1002_l.png"] = AtomicInteger(50)
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        settle()

        assertEquals("both arts indexed all the same", setOf("c1001", "c1002"), world.cardFaces.indexed)
        assertEquals(2, h.controller.uiState.value.indexedFaceCount)
        assertEquals(setOf("c1001", "c1002"), world.store.faces.keys)
        assertEquals(1, world.web.facePaths.count { it.startsWith("/gh/CeciliaBot/") && it.endsWith("c1002_l.png") })
        assertEquals("the first place is not asked again once the other gave it", 3, world.web.faceCalls.get())
    }

    @Test
    fun `a face art that two places will not give the first time is had from the third`() = runTest {
        val world = cachedIcons().apply {
            capturedJpeg = byteArrayOf(1)
            pooledDecoder = { _, _ -> firstPickTaken() }
            // Both lose the first request for one art
            web.failFirst["/CeciliaBot/E7Assets-Temp/main/assets/face/c1002_l.png"] = AtomicInteger(1)
            web.failFirst["/gh/CeciliaBot/E7Assets-Temp@main/assets/face/c1002_l.png"] = AtomicInteger(1)
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        settle()

        assertEquals("both arts indexed in the one start", setOf("c1001", "c1002"), world.cardFaces.indexed)
        assertEquals(2, h.controller.uiState.value.indexedFaceCount)
        assertEquals(
            "the lost one asked of each place in its turn, until the third gives it",
            listOf("/CeciliaBot/E7Assets-Temp/main/assets/face/c1002_l.png", "/gh/CeciliaBot/E7Assets-Temp@main/assets/face/c1002_l.png", "/gh/CeciliaBot/E7Assets-Temp/main/assets/face/c1002_l.png"),
            world.web.facePaths.filter { it.endsWith("c1002_l.png") },
        )
        assertEquals("and the other once", 4, world.web.faceCalls.get())
    }

    // ── how the face arts are fetched: of each place in its turn, and again while the helper runs (2026-12-06, design §16) ──

    /** The three places an art is asked of, first to last. */
    private val facePlaces = listOf("CeciliaBot/E7Assets-Temp/main", "gh/CeciliaBot/E7Assets-Temp@main", "gh/CeciliaBot/E7Assets-Temp/main")

    private fun facePath(place: Int, code: String) = "/${facePlaces[place]}/assets/face/${code}_l.png"

    @Test
    fun `an art is asked of its places one after another until one gives it, and the place that answered is asked first`() = runTest {
        val world = cachedIcons().apply {
            // The first place will not give the first art
            web.failFirst[facePath(0, "c1001")] = AtomicInteger(1)
            // One art is asked for at a time, so that the order is seen
            faceDownloads = 1 to 20_000L
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        settle()

        assertEquals("both arts indexed", setOf("c1001", "c1002"), world.cardFaces.indexed)
        // Asked one art at a time: the first art is had from the second place before the second art is asked for at all,
        // and that place, which answered, is asked first for the second art
        assertEquals(
            listOf(facePath(0, "c1001"), facePath(1, "c1001"), facePath(1, "c1002")),
            world.web.facePaths.toList(),
        )
    }

    @Test
    fun `a face art that two places will not give is had from the third`() = runTest {
        val world = cachedIcons().apply {
            web.failFirst[facePath(0, "c1001")] = AtomicInteger(3)
            web.failFirst[facePath(1, "c1001")] = AtomicInteger(3)
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        settle()

        assertEquals("both arts indexed", setOf("c1001", "c1002"), world.cardFaces.indexed)
        assertEquals(1, world.web.facePaths.count { it == facePath(2, "c1001") })
    }

    @Test
    fun `an art that did not come at the start is asked for again while the helper runs, and a guess is looked at again once it is there`() = runTest {
        // Every place refuses the second hero's art for the start's two rounds
        val world = cachedIcons().apply {
            capturedJpeg = byteArrayOf(1)
            pooledDecoder = { _, _ -> firstPickTaken() }
            for (place in facePlaces.indices) web.failFirst[facePath(place, "c1002")] = AtomicInteger(2)
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        settle()
        assertEquals("one art is indexed; the other is not to be had for now", setOf("c1001"), world.cardFaces.indexed)
        assertEquals(1, h.controller.uiState.value.indexedFaceCount)
        val askedAtStart = world.web.faceCalls.get()

        // The card is filled with a guess, which no later frame settles: three goes, and no more
        world.cardFaces.answer = { attempt -> if (attempt <= 3) unsure("c1002", "c1001") else sure("c1002") }
        nextTick()
        settle()
        assertEquals("c1002", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals(setOf(ally0), h.controller.uiState.value.guessedSlots)
        repeat(22) {
            nextTick()
            settle()
        }
        assertEquals(3, world.cardFaces.calls.size)
        assertEquals(setOf(ally0), h.controller.uiState.value.guessedSlots)

        // The line comes back. Until the wait is over nothing is asked; then the art is had and indexed
        assertEquals("not asked again while the wait lasts", askedAtStart, world.web.faceCalls.get())
        advanceTimeBy(world.faceDownloads.second - testScheduler.currentTime - 1)
        settle()
        assertEquals(askedAtStart, world.web.faceCalls.get())
        advanceTimeBy(2)
        settle()
        assertEquals(setOf("c1001", "c1002"), world.cardFaces.indexed)
        assertEquals(2, h.controller.uiState.value.indexedFaceCount)
        assertEquals("the guesses are not handed over on the frame the art came", 3, world.cardFaces.calls.size)

        // The next frame hands the guess to the matcher once more: now that the art is there, it is settled
        nextTick()
        settle()
        assertEquals(4, world.cardFaces.calls.size)
        assertEquals("c1002", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals(setOf(ally0), h.controller.uiState.value.autoFilledSlots)
        assertTrue(h.controller.uiState.value.guessedSlots.isEmpty())
    }

    @Test
    fun `a place that does not answer a face art in good time is left for the next`() {
        // Real threads and real waits: a place that holds the art, as one the line can barely reach does
        val stalled = "/CeciliaBot/E7Assets-Temp/main/assets/face/c1002_l.png"
        val world = World().apply {
            web = FakeWeb(inline = false).apply { faceStallMs[stalled] = 1_500L }
            apiTimeouts = ApiTimeouts(downloadSeconds = 20, quickDownloadSeconds = 1)
            store.cachedBootstrap = BootstrapResponse(heroes = listOf(HeroInfo(code = "c1002")))
            store.icons["c1002"] = byteArrayOf(2)
            frameDecoder = { bytes -> DecodedFrame(112, 112, syntheticPortrait(bytes[0].toInt(), 112)) }
        }
        val h = Harness(world, newScope(Dispatchers.IO, world), Dispatchers.IO)
        h.controller.start(isTasksBusy = false)
        try {
            awaitUntil("the art indexed", state = { "indexed ${world.cardFaces.indexed} paths ${world.web.facePaths}" }) { world.cardFaces.indexed.isNotEmpty() }
            // Given up after a second, had from the next place at once: not waited the second and a half of the first
            assertEquals(
                listOf(stalled, "/gh/CeciliaBot/E7Assets-Temp@main/assets/face/c1002_l.png"),
                world.web.facePaths.toList(),
            )
            assertEquals(1, h.controller.uiState.value.indexedFaceCount)
        } finally {
            h.controller.stop()
            awaitUntil("the stop to finish") { !h.controller.isActive }
        }
    }

    @Test
    fun `the asking again for a missing art goes on while the helper runs and ends with it`() = runTest {
        val world = cachedIcons().apply {
            // Nothing is to be had this session
            for (place in facePlaces.indices) web.failFirst[facePath(place, "c1002")] = AtomicInteger(1000)
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        settle()
        assertEquals(setOf("c1001"), world.cardFaces.indexed)
        val askedAtStart = world.web.faceCalls.get()

        // One wait later it is asked for again: every place, twice over
        advanceTimeBy(world.faceDownloads.second - testScheduler.currentTime - 1)
        settle()
        assertEquals(askedAtStart, world.web.faceCalls.get())
        advanceTimeBy(2)
        settle()
        assertEquals(askedAtStart + 6, world.web.faceCalls.get())

        // Stopped: nothing more is asked for. (The clock is not run idle: a loop that went on asking never would be)
        h.controller.stop()
        repeat(8) { settle() }
        assertFalse("stopped", h.controller.isActive)
        val askedByTheStop = world.web.faceCalls.get()
        advanceTimeBy(world.faceDownloads.second * 6)
        settle()
        assertEquals("nothing asked for a helper that is down", askedByTheStop, world.web.faceCalls.get())
    }

    @Test
    fun `a guess that no later frame settles is looked at three times in all`() = runTest {
        val (h, world) = runningWithFaces { firstPickTaken() }
        world.cardFaces.answer = { attempt -> if (attempt == 1) unsure("c1002", "c1001") else unsure("c1001", "c1002") }
        nextTick()
        settle()
        repeat(60) {
            nextTick()
            settle()
        }
        assertEquals("a guess is not worked on for good", 3, world.cardFaces.calls.size)
        assertEquals("the first guess stands", "c1002", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals(setOf(ally0), h.controller.uiState.value.guessedSlots)
    }

    @Test
    fun `a helper stopped and started again inside the retry wait does not keep the asking loop of the session before`() = runTest {
        val world = cachedIcons().apply {
            // Nothing is to be had, at any place
            for (place in facePlaces.indices) web.failFirst[facePath(place, "c1002")] = AtomicInteger(1000)
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        settle()
        assertEquals("the start's pass: the one art that is to be had, and every place twice for the other", 7, world.web.faceCalls.get())

        // Stopped and started again at once, the clock hardly moving: the session before has not waited its wait out
        h.controller.stop()
        repeat(8) { settle() }
        assertFalse("stopped", h.controller.isActive)
        h.controller.start(isTasksBusy = false)
        settle()
        assertTrue(h.controller.running)
        assertEquals("the new session's start asks for the missing one as much again", 13, world.web.faceCalls.get())

        // One wait later it asks once — by then the loop of the session before would have woken too
        advanceTimeBy(world.faceDownloads.second + 1)
        settle()
        assertEquals("one asking loop", 19, world.web.faceCalls.get())
        advanceTimeBy(world.faceDownloads.second)
        settle()
        assertEquals(25, world.web.faceCalls.get())
    }

    // ── a token check in flight, the refresh button, damaged cache files (2026-12-07, design §17) ──

    /** A decoder for which a file kept by an earlier session and damaged since is not an image: it starts with a zero. */
    private fun decodingOnlySoundFiles(): (ByteArray) -> DecodedFrame? = { bytes ->
        if (bytes[0] == 0.toByte()) throw IOException("not an image")
        DecodedFrame(112, 112, syntheticPortrait(bytes[0].toInt(), 112))
    }

    @Test
    fun `a face art on disk that does not decode is dropped, and fetched again`() = runTest {
        val world = cachedIcons().apply { frameDecoder = decodingOnlySoundFiles() }
        world.store.faces["c1001"] = byteArrayOf(0)
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        settle()

        assertEquals("fetched again in the same pass, and indexed with the other", setOf("c1001", "c1002"), world.cardFaces.indexed)
        assertTrue("asked of the line again", facePath(0, "c1001") in world.web.facePaths)
        assertTrue("what is kept now decodes", world.store.faces.getValue("c1001").contentEquals("{}".toByteArray()))
    }

    @Test
    fun `an icon on disk that does not decode is dropped, and fetched at the next sync`() = runTest {
        val world = cachedIcons().apply {
            web.heroCount = 2
            frameDecoder = decodingOnlySoundFiles()
        }
        val h = harness(world)
        // The catalog as the site gives it here has c0 and c1; the icon of c0, kept by an earlier session, was damaged since
        world.store.icons["c0"] = byteArrayOf(0)
        h.controller.refreshCatalog()
        settle()
        assertEquals("not indexed, and no longer kept as one", null, world.store.icons["c0"])
        val indexed = h.controller.uiState.value.indexedHeroCount

        h.controller.refreshCatalog()
        settle()
        assertTrue("fetched again at the next sync", world.store.icons.getValue("c0").contentEquals(byteArrayOf(1)))
        assertEquals("indexed then, and no more", indexed + 1, h.controller.uiState.value.indexedHeroCount)
    }

    @Test
    fun `a token check in flight does not overwrite a login made after it`() {
        // Real threads: the site's answer to the token check is held back
        val world = World().apply { web = FakeWeb(inline = false).apply { acceptsLogin = true } }
        val h = Harness(world, newScope(Dispatchers.IO, world), Dispatchers.IO)
        val held = CountDownLatch(1)
        world.web.meHeld.set(held)
        h.controller.applySessionToken("tok-site")
        awaitUntil("the check asked for") { world.web.meCalls.get() >= 1 }

        // The user logs in by mail meanwhile: that is the session they asked for last
        h.controller.loginWithEmail("a@x", "pw")
        awaitUntil("logged in by mail", state = { "token ${h.controller.uiState.value.settings.sessionToken}" }) {
            h.controller.uiState.value.settings.sessionToken == "tok-mail"
        }
        held.countDown()
        Thread.sleep(400)
        assertEquals("the login by mail stands", "tok-mail", h.controller.uiState.value.settings.sessionToken)
        assertTrue(h.controller.uiState.value.statusMessage.orEmpty().contains("로그인 완료"))
    }

    @Test
    fun `asking again by hand while the arts are still coming in asks for the draft once they are in`() = runTest {
        val world = heldFaces(2, 2).apply { cardFaces.answer = { unsure("c1001", "c1002") } }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        pumpUntil("the first art indexed", state = { "indexed ${world.cardFaces.indexed}" }) { world.cardFaces.indexed.isNotEmpty() }
        repeat(3) { nextTick() }
        settle()
        assertEquals(setOf(ally0), h.controller.uiState.value.guessedSlots)

        // The refresh button: the pick on the page is a guess against part of the index, and is not asked for yet
        h.controller.requestRecommendationNow()
        settle()
        Thread.sleep(100)
        assertEquals("not asked for a draft of guesses", 0, world.web.recommendCalls.get())
        assertTrue("and says why", h.controller.uiState.value.statusMessage.orEmpty().contains("그림"))

        // The arts are in: the draft frames ask for the draft as it stands then, once
        latchOf(world, 2).countDown()
        pumpUntil("the arts ready") { h.controller.uiState.value.faceArtsReady }
        repeat(3) { nextTick() }
        settle()
        pumpUntil("asked for once the arts are in") { world.web.recommendCalls.get() == 1 }
        Thread.sleep(100)
        assertEquals(1, world.web.recommendCalls.get())
    }

    @Test
    fun `asking again by hand while the answer is still waited for asks nothing more`() {
        // Real threads: the site's answer is held back
        val world = cachedIcons().apply { web = FakeWeb(inline = false) }
        val h = Harness(world, newScope(Dispatchers.IO, world), Dispatchers.IO)
        val held = CountDownLatch(1)
        world.web.recommendHeld.set(held)
        h.controller.setSlotManually(SlotRef(DraftSlotKind.ALLY_PICK, 0), "c1001")
        awaitUntil("asked once") { world.web.recommendCalls.get() == 1 }
        assertTrue(h.controller.uiState.value.loadingRecommend)

        // The refresh button twice more while the answer is waited for
        h.controller.requestRecommendationNow()
        h.controller.requestRecommendationNow()
        Thread.sleep(300)
        assertEquals("one of the day's questions for one draft", 1, world.web.recommendCalls.get())
        held.countDown()
        awaitUntil("answered", state = { "loading ${h.controller.uiState.value.loadingRecommend}" }) { !h.controller.uiState.value.loadingRecommend }
        assertEquals(1, world.web.recommendCalls.get())
    }

    @Test
    fun `a request refused because a session ended does not say so once the user has logged out`() {
        // Real threads: the site's answer to the recommendation is held back, and is a refusal
        val world = cachedIcons().apply {
            web = FakeWeb(inline = false).apply { refusesRecommend = true }
            store.current = EpicCoachSettings(sessionToken = "tok")
        }
        val h = Harness(world, newScope(Dispatchers.IO, world), Dispatchers.IO)
        awaitUntil("the stored session loaded", state = { "token ${h.controller.uiState.value.settings.sessionToken}" }) {
            h.controller.uiState.value.settings.sessionToken == "tok"
        }
        val held = CountDownLatch(1)
        world.web.recommendHeld.set(held)
        h.controller.setSlotManually(SlotRef(DraftSlotKind.ALLY_PICK, 0), "c1001")
        awaitUntil("asked") { world.web.recommendCalls.get() == 1 }

        // The user logs out before the answer comes
        h.controller.logout()
        assertEquals("", h.controller.uiState.value.settings.sessionToken)
        held.countDown()
        Thread.sleep(400)
        assertFalse("not told of a session they ended themselves; error=${h.controller.uiState.value.errorMessage} status=${h.controller.uiState.value.statusMessage} me=${world.web.meCalls.get()}", h.controller.uiState.value.authExpired)
        assertNull(h.controller.uiState.value.errorMessage)
    }

    // ── cards filled while the face arts are still coming in (2026-12-06, design §16) ──

    /** A world of [count] heroes whose face arts the line holds back, one latch per art from [first] on. */
    private fun heldFaces(count: Int, first: Int): World {
        val world = World().apply {
            web = FakeWeb(inline = false)
            store.cachedBootstrap = BootstrapResponse(heroes = (1..count).map { HeroInfo(code = "c${1000 + it}") })
            frameDecoder = { bytes -> DecodedFrame(112, 112, syntheticPortrait(bytes[0].toInt(), 112)) }
            faceDownloads = 1 to 20_000L
            faceWave = 1
            capturedJpeg = byteArrayOf(1)
            pooledDecoder = { _, _ -> firstPickTaken() }
        }
        for (n in 1..count) world.store.icons["c${1000 + n}"] = byteArrayOf(n.toByte())
        for (n in first..count) world.web.faceHeld[facePath(0, "c${1000 + n}")] = CountDownLatch(1)
        return world
    }

    private fun latchOf(world: World, n: Int) = world.web.faceHeld.getValue(facePath(0, "c${1000 + n}"))

    /** One card on each side. */
    private fun oneCardEach() = draftFrame(
        960, 540,
        ally = listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
        enemy = listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
    )

    @Test
    fun `a card is filled while the arts are still coming in, as a guess even where the matcher is sure, and settled once they are all in`() = runTest {
        val world = heldFaces(2, 2).apply { cardFaces.answer = { sure("c1001") } }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)

        // The first art is indexed while the second is still waited for: the card is filled with it at once
        pumpUntil("the first art indexed", state = { "indexed ${world.cardFaces.indexed} paths ${world.web.facePaths}" }) { world.cardFaces.indexed.isNotEmpty() }
        assertFalse(h.controller.uiState.value.faceArtsReady)
        repeat(3) { nextTick() }
        settle()
        assertEquals("c1001", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals(setOf(ally0), h.controller.uiState.value.autoFilledSlots)
        assertEquals("a guess, though the matcher is sure: the index is not whole yet", setOf(ally0), h.controller.uiState.value.guessedSlots)
        assertEquals("the site is not asked on a guess made against part of the index", 0, world.web.recommendCalls.get())

        // The second art comes and the pass is over: the card is looked at once more, and is the matcher's own
        latchOf(world, 2).countDown()
        pumpUntil("the arts ready") { h.controller.uiState.value.faceArtsReady }
        assertEquals(setOf("c1001", "c1002"), world.cardFaces.indexed)
        repeat(3) { nextTick() }
        settle()
        assertEquals("c1001", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals(setOf(ally0), h.controller.uiState.value.autoFilledSlots)
        assertTrue(h.controller.uiState.value.guessedSlots.isEmpty())
        pumpUntil("the site asked for the settled card") { world.web.recommendCalls.get() == 1 }
    }

    @Test
    fun `a guess made while the arts are still coming in gives way to the matcher's best as more come in, and then stands`() = runTest {
        val world = heldFaces(4, 2).apply {
            faceLookEvery = 1
            // Against part of the index the picture fits c1001 best; once c1003's art is in, that one
            cardFaces.answer = { if ("c1003" in cardFaces.indexed) unsure("c1003", "c1001") else unsure("c1001", "c1003") }
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        pumpUntil("the first art indexed", state = { "indexed ${world.cardFaces.indexed} paths ${world.web.facePaths}" }) { world.cardFaces.indexed.isNotEmpty() }
        repeat(3) { nextTick() }
        settle()
        assertEquals("c1001", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals(setOf(ally0), h.controller.uiState.value.guessedSlots)

        // Another wave in, no surer than before: the best there is now goes in
        latchOf(world, 2).countDown()
        pumpUntil("the second art indexed") { "c1002" in world.cardFaces.indexed }
        nextTick()
        settle()
        assertEquals("c1001", h.controller.uiState.value.draftState.slotValue(ally0))
        latchOf(world, 3).countDown()
        pumpUntil("the third art indexed") { "c1003" in world.cardFaces.indexed }
        nextTick()
        settle()
        assertEquals("c1003", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals("a guess still", setOf(ally0), h.controller.uiState.value.guessedSlots)
        assertEquals("and the site has not been asked yet", 0, world.web.recommendCalls.get())

        // The pass is over: from now on a guess is changed by a sure match alone, as any other
        latchOf(world, 4).countDown()
        pumpUntil("the arts ready") { h.controller.uiState.value.faceArtsReady }
        nextTick()
        settle()
        assertEquals("c1003", h.controller.uiState.value.draftState.slotValue(ally0))
        pumpUntil("the site asked for the draft as it stands") { world.web.recommendCalls.get() == 1 }
        world.cardFaces.answer = { unsure("c1001", "c1003") }
        repeat(24) { nextTick() }
        settle()
        assertEquals("left alone by what is no surer", "c1003", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals("asked for once", 1, world.web.recommendCalls.get())
    }

    @Test
    fun `the site is asked once for a frame in which several slots change`() {
        // Real threads: a request launched in the meantime is on its way at once, as it is on a phone
        val busy = java.util.concurrent.CountDownLatch(1)
        val gate = java.util.concurrent.CountDownLatch(1)
        val world = World().apply {
            store.cachedBootstrap = BootstrapResponse(heroes = (1..4).map { HeroInfo(code = "c${1000 + it}") })
            for (n in 1..4) store.icons["c${1000 + n}"] = byteArrayOf(n.toByte())
            frameDecoder = { bytes -> DecodedFrame(112, 112, syntheticPortrait(bytes[0].toInt(), 112)) }
            capturedJpeg = byteArrayOf(1)
            pooledDecoder = { _, _ -> oneCardEach() }
            cardFaces.answer = { attempt ->
                // The ally's card is matched first in each frame and the enemy's second. Guessed at first, sure — of
                // other heroes — ten frames later
                val allys = attempt % 2 == 1
                if (attempt == 4) {
                    busy.countDown()
                    gate.await(15, TimeUnit.SECONDS)
                }
                when {
                    attempt <= 2 && allys -> unsure("c1001", "c1002")
                    attempt <= 2 -> unsure("c1002", "c1001")
                    allys -> sure("c1003")
                    else -> sure("c1004")
                }
            }
        }
        val h = Harness(world, newScope(Dispatchers.IO, world), Dispatchers.IO)
        h.controller.start(isTasksBusy = false)
        awaitUntil("asked for the draft filled with guesses") { world.web.recommendCalls.get() == 1 }
        assertEquals("c1001", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals("c1002", h.controller.uiState.value.draftState.slotValue(enemy0))
        assertEquals(setOf(ally0, enemy0), h.controller.uiState.value.guessedSlots)

        // Ten frames later both guesses are looked at again, on one frame, and both turn out sure of another hero.
        // The ally's is in, and the matcher is still busy with the enemy's
        awaitUntil("the matcher busy with the enemy's card") { busy.count == 0L }
        Thread.sleep(300)
        assertEquals("c1003", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals(setOf(enemy0), h.controller.uiState.value.guessedSlots)
        assertEquals("nothing asked for it yet: the frame's cards are not all in", 1, world.web.recommendCalls.get())

        gate.countDown()
        awaitUntil("asked for the draft as it stands", state = { "calls ${world.web.recommendCalls.get()} enemy ${h.controller.uiState.value.draftState.slotValue(enemy0)}" }) { world.web.recommendCalls.get() == 2 }
        Thread.sleep(300)
        assertEquals("c1004", h.controller.uiState.value.draftState.slotValue(enemy0))
        assertEquals("asked once for the draft as it stands, not once per slot", 2, world.web.recommendCalls.get())
        h.controller.stop()
        awaitUntil("the stop to finish") { !h.controller.isActive }
    }

    @Test
    fun `a card looked at again for its slot is matched with what its own slot holds left among the candidates`() = runTest {
        val world = cachedIcons().apply {
            capturedJpeg = byteArrayOf(1)
            pooledDecoder = { _, _ -> oneCardEach() }
            cardFaces.answer = { attempt -> if (attempt % 2 == 1) unsure("c1001", "c1002") else unsure("c1002", "c1001") }
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        settle()
        repeat(3) { nextTick() }
        settle()
        assertEquals("c1001", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals("c1002", h.controller.uiState.value.draftState.slotValue(enemy0))
        // What each card was matched without: the ally's nothing (no other slot held a hero yet), the enemy's the
        // ally's hero
        assertEquals(emptySet<String>(), world.cardFaces.calls[0].second)
        assertEquals(setOf("c1001"), world.cardFaces.calls[1].second)

        // Looked at again ten frames later: still the other's hero, and not its own — a guess is to be confirmed
        // or bettered with every hero to choose from, never made to give way to the second best for want of its own
        repeat(12) { nextTick() }
        settle()
        assertTrue(world.cardFaces.calls.size >= 4)
        assertEquals(setOf("c1002"), world.cardFaces.calls[2].second)
        assertEquals(setOf("c1001"), world.cardFaces.calls[3].second)
    }

    @Test
    fun `a session started while an art is still missing, its pass slow for it, is asked for as soon as the pass is over`() = runTest {
        val world = heldFaces(2, 2).apply {
            cardFaces.answer = { sure("c1001") }
            // The second art is to be had nowhere, whichever place is asked
            for (place in facePlaces.indices) web.failFirst[facePath(place, "c1002")] = AtomicInteger(1000)
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        pumpUntil("the second art asked for", state = { "paths ${world.web.facePaths}" }) { world.web.facePaths.isNotEmpty() }
        // Stopped with the pass still waiting on the line: that pass ends with the session, having indexed nothing more
        h.controller.stop()
        repeat(8) { settle() }
        assertFalse(h.controller.isActive)
        latchOf(world, 2).countDown()
        assertEquals(setOf("c1001"), world.cardFaces.indexed)
        val asked = world.web.facePaths.size

        // Started again: the one missing art is asked for once more, and the pass is slow for it. The screen's card is
        // matched meanwhile — a guess, and the site not asked
        val held = CountDownLatch(1)
        world.web.faceHeld[facePath(0, "c1002")] = held
        h.controller.start(isTasksBusy = false)
        pumpUntil("the missing art asked for again", state = { "paths ${world.web.facePaths.size}" }) { world.web.facePaths.size > asked }
        repeat(3) { nextTick() }
        settle()
        assertEquals("c1001", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals(setOf(ally0), h.controller.uiState.value.guessedSlots)
        assertEquals(0, world.web.recommendCalls.get())

        // The pass is over, the index no bigger than before: the card is looked at on the very next frame all the same
        held.countDown()
        pumpUntil("the pass of the second session over") { h.controller.uiState.value.faceArtsReady }
        assertEquals(setOf("c1001"), world.cardFaces.indexed)
        nextTick()
        settle()
        assertTrue(h.controller.uiState.value.guessedSlots.isEmpty())
        assertEquals(setOf(ally0), h.controller.uiState.value.autoFilledSlots)
        pumpUntil("the site asked", state = { "calls ${world.cardFaces.calls.size}" }) { world.web.recommendCalls.get() == 1 }
    }

    @Test
    fun `a draft filled in by hand while the arts are still coming in is asked for all the same`() = runTest {
        val world = heldFaces(2, 2).apply { cardFaces.answer = { null } }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        pumpUntil("the second art asked for", state = { "paths ${world.web.facePaths}" }) { world.web.facePaths.isNotEmpty() }
        repeat(3) { nextTick() }
        settle()
        assertEquals(setOf(ally0), h.controller.uiState.value.draftState.unknownPicks)
        assertEquals(0, world.web.recommendCalls.get())

        h.controller.setSlotManually(ally0, "c1001")
        pumpUntil("the site asked for the draft filled in by hand") { world.web.recommendCalls.get() == 1 }
        latchOf(world, 2).countDown()
        pumpUntil("the arts ready") { h.controller.uiState.value.faceArtsReady }
    }

    @Test
    fun `what is on disk is indexed before anything is asked of the line`() = runTest {
        val world = heldFaces(2, 2).apply {
            store.faces["c1001"] = byteArrayOf(1)
            cardFaces.answer = { sure("c1001") }
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)

        pumpUntil("the second art asked for", state = { "indexed ${world.cardFaces.indexed} paths ${world.web.facePaths}" }) { world.web.facePaths.isNotEmpty() }
        repeat(3) { nextTick() }
        settle()
        assertEquals(setOf("c1001"), world.cardFaces.indexed)
        assertEquals("filled with what is on disk, the line having answered nothing yet", "c1001", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals(setOf(ally0), h.controller.uiState.value.guessedSlots)
        latchOf(world, 2).countDown()
        pumpUntil("the arts ready") { h.controller.uiState.value.faceArtsReady }
    }

    @Test
    fun `a guess gets one more go for every so many arts that come in, and three more once the pass is over`() = runTest {
        val world = heldFaces(4, 2).apply {
            faceLookEvery = 2
            cardFaces.answer = { unsure("c1002", "c1001") }
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)

        pumpUntil("the first art indexed", state = { "indexed ${world.cardFaces.indexed} paths ${world.web.facePaths}" }) { world.cardFaces.indexed.isNotEmpty() }
        repeat(3) { nextTick() }
        settle()
        assertEquals("filled with a guess", setOf(ally0), h.controller.uiState.value.guessedSlots)
        assertEquals(1, world.cardFaces.calls.size)

        // Two arts in: the guess is looked at on the very next frame, once — not ten frames later, as an ordinary
        // retry would — and then not again
        latchOf(world, 2).countDown()
        pumpUntil("the second art indexed") { "c1002" in world.cardFaces.indexed }
        nextTick()
        settle()
        assertEquals(2, world.cardFaces.calls.size)
        repeat(12) { nextTick() }
        settle()
        assertEquals("once for the two", 2, world.cardFaces.calls.size)

        // One art more is not two: no look before its time
        latchOf(world, 3).countDown()
        pumpUntil("the third art indexed") { "c1003" in world.cardFaces.indexed }
        repeat(12) { nextTick() }
        settle()
        assertEquals("not for one art", 2, world.cardFaces.calls.size)

        // The fourth makes it two since the last look
        latchOf(world, 4).countDown()
        pumpUntil("the fourth art indexed") { "c1004" in world.cardFaces.indexed }
        nextTick()
        settle()
        assertEquals("one for the two", 3, world.cardFaces.calls.size)

        // The pass is over with that wave, and gives three goes of its own in place of that one: ten frames apart, and
        // no more. (The capture is slower now that nothing moves on the screen: the frames take their ticks.)
        pumpUntil("the arts ready") { h.controller.uiState.value.faceArtsReady }
        repeat(12) { nextTick() }
        settle()
        assertEquals("and ten frames later the second", 4, world.cardFaces.calls.size)
        var ticks = 0
        while (world.cardFaces.calls.size < 5 && ticks < 400) {
            nextTick()
            ticks++
        }
        settle()
        assertEquals("three in all", 5, world.cardFaces.calls.size)
        repeat(120) { nextTick() }
        settle()
        assertEquals("and no more", 5, world.cardFaces.calls.size)
    }

    // ── cards read from their pictures, and whose first pick it is (2026-12-05, design §10) ──

    /** Runs what the last tick started on the test scheduler, without moving time: a match, the request it brings, the answer. */
    private fun TestScope.settle() {
        repeat(4) { testScheduler.runCurrent() }
    }

    /**
     * A running helper on [shown] whose catalog's two heroes have their face arts indexed: from then on cards are
     * matched. With [held], the matcher runs only when the test lets it: a matcher that takes time.
     */
    private fun TestScope.runningWithFaces(held: HeldDispatcher? = null, shown: () -> DecodedFrame): Pair<Harness, World> {
        val world = cachedIcons().apply {
            capturedJpeg = byteArrayOf(1)
            pooledDecoder = { _, _ -> shown() }
            cardMatchDispatcher = held
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        settle()
        assertEquals("the face arts of the catalog are indexed", setOf("c1001", "c1002"), world.cardFaces.indexed)
        assertTrue(h.controller.uiState.value.faceArtsReady)
        assertEquals(2, h.controller.uiState.value.indexedFaceCount)
        return h to world
    }

    /** The draft after the enemy's first pick: one enemy card, every other slot still empty. */
    private fun enemyFirstTaken() = draftFrame(
        960, 540,
        ally = List(5) { RowState.EMPTY },
        enemy = listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
    )

    private val ally0 = SlotRef(DraftSlotKind.ALLY_PICK, 0)

    private val ally1 = SlotRef(DraftSlotKind.ALLY_PICK, 1)

    private val enemy0 = SlotRef(DraftSlotKind.ENEMY_PICK, 0)

    @Test
    fun `a card whose hero the matcher is sure of is entered by itself, unlocked, and the site is asked for it`() = runTest {
        val (h, world) = runningWithFaces { firstPickTaken() }
        world.cardFaces.answer = { sure("c1002") }

        // One frame is not a pick yet, and so is nothing to match
        assertTrue(world.cardFaces.calls.isEmpty())

        // The second frame notes the pick and cuts its face out of that frame for the matcher, which works off the capture loop
        nextTick()
        settle()

        val state = h.controller.uiState.value.draftState
        val (zone, excluded) = world.cardFaces.calls.single()
        assertEquals("c1002", state.slotValue(ally0))
        assertTrue(state.unknownPicks.isEmpty())
        assertFalse("the user may change it", ally0 in state.lockedSlots)
        assertEquals(setOf(ally0), h.controller.uiState.value.autoFilledSlots)
        assertTrue(h.controller.uiState.value.guessedSlots.isEmpty())
        assertTrue(h.controller.uiState.value.cardSuggestions.isEmpty())
        assertEquals(1, world.web.recommendCalls.get())
        assertTrue("nothing else was entered", excluded.isEmpty())
        // What the matcher got is the picture on the card: the ally column's first row, from the slot's edge inward
        // over most of the card's height
        assertTrue("the zone holds the card's picture", zone.pixels.all { isDraftArt(it) })
        assertEquals(95, zone.width)
        assertEquals(57, zone.height)
        assertEquals(0.116f * 540f, zone.cardHeight, 1e-3f)

        // The card stays for the rest of the draft: it is not handed over again
        repeat(12) {
            nextTick()
        }
        settle()
        assertEquals(1, world.cardFaces.calls.size)
        assertEquals("c1002", h.controller.uiState.value.draftState.slotValue(ally0))

        // Changed by hand, the slot is the user's: no longer marked as read off the card
        h.controller.setSlotManually(ally0, "c1001")
        assertTrue(h.controller.uiState.value.autoFilledSlots.isEmpty())
    }

    @Test
    fun `an enemy card is read the same way, and a card is matched without the heroes already in the draft`() = runTest {
        val (h, world) = runningWithFaces {
            draftFrame(
                960, 540,
                ally = List(5) { RowState.EMPTY },
                enemy = listOf(RowState.CARD, RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
            )
        }
        val enemy1 = SlotRef(DraftSlotKind.ENEMY_PICK, 1)
        // A ban the user entered is in the draft too
        h.controller.setSlotManually(SlotRef(DraftSlotKind.ALLY_PREBAN, 0), "c1001")
        world.cardFaces.answer = { attempt -> if (attempt == 1) sure("c1002") else null }

        nextTick()
        settle()

        // An enemy card's picture is at its outer end: the zone's last column is picture, its first the card's own colour
        val first = world.cardFaces.calls[0].first
        assertTrue(isDraftArt(first.pixels[first.width - 1]))
        assertFalse("before the picture: the card's own colour", isDraftArt(first.pixels[0]))
        assertEquals("the first card is matched without the ban", setOf("c1001"), world.cardFaces.calls[0].second)
        // The card read before it is in the draft by the time the second is matched
        assertEquals(setOf("c1001", "c1002"), world.cardFaces.calls[1].second)
        assertEquals("c1002", h.controller.uiState.value.draftState.slotValue(enemy0))
        assertNull(h.controller.uiState.value.draftState.slotValue(enemy1))
    }

    // ── a card the matcher is not sure of is filled with its best hero all the same (2026-12-06, design §15) ──

    @Test
    fun `a card the matcher is not sure of is filled with its best hero as a guess, its best candidates offered, and the site is asked for it`() = runTest {
        val (h, world) = runningWithFaces { firstPickTaken() }
        // Its best candidates, one of a hero the catalog does not have
        world.cardFaces.answer = { unsure("c1002", "c9999", "c1001") }

        nextTick()
        settle()

        val ui = h.controller.uiState.value
        val state = ui.draftState
        assertEquals("the best candidate goes in at once, right or wrong", "c1002", state.slotValue(ally0))
        assertTrue(state.unknownPicks.isEmpty())
        assertFalse("the user may change it", ally0 in state.lockedSlots)
        assertEquals(setOf(ally0), ui.autoFilledSlots)
        assertEquals("marked as a guess, not as a hero the matcher is sure of", setOf(ally0), ui.guessedSlots)
        assertEquals("the rest are the picker's first offers", listOf("c1002", "c1001"), ui.cardSuggestions[ally0])
        // A pick left without a name kept the site from being asked at all
        assertEquals("nothing is left without a name: asked at once", 1, world.web.recommendCalls.get())
        assertTrue("asked for the guessed hero", world.web.recommendBodies.single().contains("c1002"))
        assertFalse("not for a hero the catalog does not have", world.web.recommendBodies.single().contains("c9999"))
        assertFalse(ui.loadingRecommend)

        // The user picks another: the candidates and the guess mark are gone, and the slot is the user's
        h.controller.setSlotManually(ally0, "c1001")
        assertTrue(h.controller.uiState.value.cardSuggestions.isEmpty())
        assertTrue(h.controller.uiState.value.autoFilledSlots.isEmpty())
        assertTrue(h.controller.uiState.value.guessedSlots.isEmpty())
        assertEquals("c1001", h.controller.uiState.value.draftState.slotValue(ally0))
        assertTrue(ally0 in h.controller.uiState.value.draftState.lockedSlots)
    }

    @Test
    fun `a hero the catalog does not have is passed over for the next candidate, and a card with none known is left to the user`() = runTest {
        val (h, world) = runningWithFaces {
            draftFrame(
                960, 540,
                ally = listOf(RowState.CARD, RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
                enemy = List(5) { RowState.EMPTY },
            )
        }
        // The first card's best heroes are two the catalog does not have; the second's best one is, though the matcher
        // is sure of it — sure of a hero nobody can enter is no sure match
        world.cardFaces.answer = { attempt ->
            if (attempt == 1) unsure("c9999", "c8888", "c1001")
            else CardFaceMatch(code = "c9999", score = 1.9f, runnerUp = 1.3f, confident = true, candidates = listOf("c9999" to 1.9f, "c1002" to 1.3f))
        }

        nextTick()
        settle()

        val ui = h.controller.uiState.value
        assertEquals(listOf("c1001", "c1002"), ui.draftState.allyPicks.take(2))
        assertTrue(ui.draftState.unknownPicks.isEmpty())
        assertEquals(setOf(ally0, ally1), ui.guessedSlots)
        assertEquals(listOf("c1001"), ui.cardSuggestions[ally0])
        // A guessed hero is in the draft for the cards matched after it, as an entered one is: the game shows none twice
        assertEquals(setOf("c1001"), world.cardFaces.calls[1].second)

        // A new match on the same two cards, whose candidates the catalog now has none of: nothing to fill them with,
        // so they stay the user's to enter, and the site is not asked about the draft
        h.controller.newMatch()
        world.cardFaces.answer = { unsure("c9999", "c8888") }
        repeat(2) {
            nextTick()
            settle()
        }
        assertEquals(4, world.cardFaces.calls.size)
        assertTrue("nothing the catalog has: not filled", h.controller.uiState.value.draftState.allyPicks.all { it == null })
        assertEquals(setOf(ally0, ally1), h.controller.uiState.value.draftState.unknownPicks)
        assertTrue(h.controller.uiState.value.cardSuggestions.isEmpty())
        assertTrue(h.controller.uiState.value.guessedSlots.isEmpty())
        assertEquals(1, world.web.recommendCalls.get())
    }

    @Test
    fun `a guess is settled by a later frame that is sure of its hero, and left alone by one that is not`() = runTest {
        val (h, world) = runningWithFaces { firstPickTaken() }
        world.cardFaces.answer = { attempt ->
            when (attempt) {
                1 -> unsure("c1002", "c1001")
                2 -> unsure("c1001", "c1002")
                else -> sure("c1001")
            }
        }
        nextTick()
        settle()
        assertEquals("c1002", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals(setOf(ally0), h.controller.uiState.value.guessedSlots)

        // Eleven frames later the card goes to the matcher again, as a card without a hero does. One that is no surer
        // than the first changes nothing: the guess does not follow whatever is ahead on a frame
        repeat(10) {
            nextTick()
            settle()
        }
        assertEquals(1, world.cardFaces.calls.size)
        nextTick()
        settle()
        assertEquals(2, world.cardFaces.calls.size)
        assertEquals("c1002", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals(setOf(ally0), h.controller.uiState.value.guessedSlots)
        assertEquals(listOf("c1002", "c1001"), h.controller.uiState.value.cardSuggestions[ally0])
        assertEquals(1, world.web.recommendCalls.get())

        // The third go is sure of another hero: that settles it, and the changed draft is asked about
        repeat(10) {
            nextTick()
            settle()
        }
        nextTick()
        settle()
        assertEquals(3, world.cardFaces.calls.size)
        val ui = h.controller.uiState.value
        assertEquals("c1001", ui.draftState.slotValue(ally0))
        assertEquals(setOf(ally0), ui.autoFilledSlots)
        assertTrue(ui.guessedSlots.isEmpty())
        assertTrue(ui.cardSuggestions.isEmpty())
        assertEquals(2, world.web.recommendCalls.get())

        // A settled card is not worked on any more
        repeat(40) {
            nextTick()
            settle()
        }
        assertEquals(3, world.cardFaces.calls.size)
    }

    @Test
    fun `a card goes to the matcher only on a frame that ends two in a row showing it`() = runTest {
        var shown = firstPickTaken()
        val (h, world) = runningWithFaces { shown }
        world.cardFaces.answer = { attempt -> if (attempt == 1) null else unsure("c1002", "c1001") }
        nextTick()
        settle()
        assertEquals(1, world.cardFaces.calls.size)
        assertEquals(setOf(ally0), h.controller.uiState.value.draftState.unknownPicks)

        // The frame before the second go would fall shows an empty slot, a card flickering out
        repeat(9) {
            nextTick()
            settle()
        }
        shown = draftFrame(960, 540, List(5) { RowState.EMPTY }, List(5) { RowState.EMPTY })
        nextTick()
        settle()
        // Seen once more: the pick is still noted, but not handed over — the empty frame might have been cut instead
        shown = firstPickTaken()
        nextTick()
        settle()
        assertEquals("matched on no frame that did not show the card twice over", 1, world.cardFaces.calls.size)
        assertNull(h.controller.uiState.value.draftState.slotValue(ally0))

        // Seen twice in a row again: matched, and the guess fills the slot
        nextTick()
        settle()
        assertEquals(2, world.cardFaces.calls.size)
        assertEquals("c1002", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals(setOf(ally0), h.controller.uiState.value.guessedSlots)
    }

    @Test
    fun `the guesses of a draft are forgotten with the draft, and stay with it over a stop`() = runTest {
        val (h, world) = runningWithFaces { firstPickTaken() }
        world.cardFaces.answer = { unsure("c1002", "c1001") }
        nextTick()
        settle()
        assertEquals(setOf(ally0), h.controller.uiState.value.guessedSlots)

        // Stopped: the draft stays on the page, and with it what the helper filled by itself and what of that was a
        // guess — shown as such, and looked at again once the helper runs
        h.controller.stop()
        repeat(8) { settle() }
        assertFalse(h.controller.isActive)
        assertEquals("c1002", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals(setOf(ally0), h.controller.uiState.value.guessedSlots)
        assertEquals(setOf(ally0), h.controller.uiState.value.autoFilledSlots)
        assertEquals(setOf(ally0), h.controller.uiState.value.cardSuggestions.keys)

        // Started again with the same card on the screen: the guess goes to the matcher once more, and a sure match settles it
        world.cardFaces.answer = { sure("c1002") }
        h.controller.start(isTasksBusy = false)
        repeat(3) { nextTick() }
        settle()
        assertEquals("c1002", h.controller.uiState.value.draftState.slotValue(ally0))
        assertTrue(h.controller.uiState.value.guessedSlots.isEmpty())
        assertEquals(setOf(ally0), h.controller.uiState.value.autoFilledSlots)
        assertTrue(h.controller.uiState.value.cardSuggestions.isEmpty())

        // A new match forgets it all with the draft
        h.controller.newMatch()
        assertTrue(h.controller.uiState.value.guessedSlots.isEmpty())
        assertTrue(h.controller.uiState.value.autoFilledSlots.isEmpty())
        assertTrue(h.controller.uiState.value.cardSuggestions.isEmpty())
    }

    @Test
    fun `a card still without a hero goes to the matcher again on later frames, three times in all`() = runTest {
        val (h, world) = runningWithFaces { firstPickTaken() }
        world.cardFaces.answer = { null }
        nextTick()
        settle()
        assertEquals(1, world.cardFaces.calls.size)

        // Eleven frames later a second go (ten frames have to pass first), eleven more the third; then no more
        repeat(10) {
            nextTick()
            settle()
        }
        assertEquals(1, world.cardFaces.calls.size)
        nextTick()
        settle()
        assertEquals(2, world.cardFaces.calls.size)
        repeat(10) {
            nextTick()
            settle()
        }
        nextTick()
        settle()
        assertEquals(3, world.cardFaces.calls.size)
        repeat(40) {
            nextTick()
            settle()
        }
        assertEquals("a card the matcher cannot tell is not worked on for good", 3, world.cardFaces.calls.size)
        assertEquals(setOf(ally0), h.controller.uiState.value.draftState.unknownPicks)
        assertTrue(h.controller.uiState.value.cardSuggestions.isEmpty())
    }

    @Test
    fun `a card is matched once the face arts are indexed, which is not before`() = runTest {
        // Nothing decodes the face arts with: none are indexed
        val world = cachedIcons().apply {
            capturedJpeg = byteArrayOf(1)
            pooledDecoder = { _, _ -> firstPickTaken() }
            frameDecoder = { null }
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        repeat(5) { nextTick() }
        settle()
        assertEquals(setOf(ally0), h.controller.uiState.value.draftState.unknownPicks)
        assertEquals("no arts, no matching", 0, world.cardFaces.calls.size)
        assertEquals(0, h.controller.uiState.value.indexedFaceCount)

        // The arts arrive: the card noted already is handed over by the next frame
        world.cardFaces.indexed += "c1002"
        world.cardFaces.answer = { sure("c1002") }
        nextTick()
        settle()
        assertEquals("c1002", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals(1, world.cardFaces.calls.size)
    }

    @Test
    fun `what the matcher says of a card is dropped when the slot was filled by hand meanwhile`() = runTest {
        val held = HeldDispatcher()
        val (h, world) = runningWithFaces(held) { firstPickTaken() }
        world.cardFaces.answer = { sure("c1002") }
        nextTick()
        assertEquals("cut, and waiting for the matcher", 1, held.pending())

        h.controller.setSlotManually(ally0, "c1001")
        held.release()
        settle()

        assertEquals("the user's hero stands", "c1001", h.controller.uiState.value.draftState.slotValue(ally0))
        assertTrue(h.controller.uiState.value.autoFilledSlots.isEmpty())
        assertTrue(h.controller.uiState.value.cardSuggestions.isEmpty())
    }

    @Test
    fun `what the matcher says of a card is dropped when a new match began or the helper stopped meanwhile`() = runTest {
        val held = HeldDispatcher()
        val (h, world) = runningWithFaces(held) { firstPickTaken() }
        world.cardFaces.answer = { sure("c1002") }
        nextTick()
        assertEquals(1, held.pending())

        h.controller.newMatch()
        held.release()
        settle()
        assertTrue("the new match starts with nothing entered", h.controller.uiState.value.draftState.allyPicks.all { it == null })
        assertTrue(h.controller.uiState.value.autoFilledSlots.isEmpty())

        // Stopping the helper while a card is with the matcher: the same screen is the new match's first pick again,
        // noted once more after two frames
        repeat(2) { nextTick() }
        assertEquals(1, held.pending())
        h.controller.stop()
        advanceUntilIdle()
        assertFalse(h.controller.running)
        // The card that was waiting is dropped unread: the matcher is not run for a helper that is down
        held.release()
        settle()
        assertTrue("a stopped helper writes nothing", h.controller.uiState.value.draftState.allyPicks.all { it == null })
        assertEquals(0, world.cardFaces.calls.size)
    }

    @Test
    fun `a match of a card cut in a session that was stopped and started again writes nothing`() {
        // Real threads: the matcher is still busy with a card of the first session while the helper stops and starts
        // again, as a phone has it when a match outlasts a stop and a new start
        val busy = java.util.concurrent.CountDownLatch(1)
        val gate = java.util.concurrent.CountDownLatch(1)
        val answered = AtomicInteger()
        val world = cachedIcons().apply {
            capturedJpeg = byteArrayOf(1)
            pooledDecoder = { _, _ -> firstPickTaken() }
            cardFaces.answer = { attempt ->
                if (attempt == 1) {
                    busy.countDown()
                    gate.await(15, TimeUnit.SECONDS)
                }
                answered.incrementAndGet()
                // Sure of a hero for the first session's card; nothing on the empty card of the second session
                if (attempt == 1) sure("c1001") else null
            }
        }
        val h = Harness(world, newScope(Dispatchers.IO, world), Dispatchers.IO)
        h.controller.start(isTasksBusy = false)
        awaitUntil("the matcher to be busy with the first card") { busy.count == 0L }

        // The helper stops and starts again on a draft that has moved on: the card is gone
        h.controller.stop()
        awaitUntil("the stop to finish") { !h.controller.isActive }
        world.pooledDecoder = { _, _ -> draftFrame(960, 540, List(5) { RowState.EMPTY }, List(5) { RowState.EMPTY }) }
        h.controller.start(isTasksBusy = false)
        awaitUntil("the second session to run") { h.controller.running && h.controller.uiState.value.faceArtsReady }
        assertTrue(
            "the pick of the first session is still noted until the screen has said otherwise",
            ally0 in h.controller.uiState.value.draftState.unknownPicks,
        )

        // The slow answer to the first session's card comes back now, into the second session
        gate.countDown()
        awaitUntil("the matcher to answer") { answered.get() >= 1 }
        Thread.sleep(200)
        assertTrue(
            "a card of the session that ended fills nothing: ${h.controller.uiState.value.draftState.allyPicks}",
            h.controller.uiState.value.draftState.allyPicks.all { it == null },
        )
        assertTrue(h.controller.uiState.value.autoFilledSlots.isEmpty())
        assertTrue(h.controller.uiState.value.guessedSlots.isEmpty())
        assertEquals("and nothing is asked of the site for it", 0, world.web.recommendCalls.get())

        // The empty screen clears the pick in its time, and the slot stays empty
        awaitUntil("the pick to clear") { h.controller.uiState.value.draftState.unknownPicks.isEmpty() }
        assertTrue(h.controller.uiState.value.draftState.allyPicks.all { it == null })
        assertTrue("nothing should reach the scope's handler: ${world.uncaught}", world.uncaught.isEmpty())

        h.controller.stop()
        awaitUntil("the stop to finish") { !h.controller.isActive }
    }

    @Test
    fun `a card is cut from its own top when the rows sit a few pixels off the layout`() = runTest {
        // The rows 0.9 % of the height (5 px here) lower than the layout has them: still read as cards (design §10.7)
        val (h, world) = runningWithFaces {
            draftFrame(
                960, 540,
                ally = listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
                enemy = listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
                shiftY = 0.009f,
            )
        }
        world.cardFaces.answer = { attempt -> sure(if (attempt == 1) "c1001" else "c1002") }

        nextTick()
        settle()

        assertEquals(setOf(ally0, enemy0), h.controller.uiState.value.autoFilledSlots)
        // Each zone lies wholly on its card: cut by the layout's row, its first rows would be the black gap above it
        for ((zone, _) in world.cardFaces.calls) assertTrue("the zone lies on the card", zone.pixels.none { isDraftBackground(it) })
        assertTrue("the ally zone holds the card's picture", world.cardFaces.calls[0].first.pixels.all { isDraftArt(it) })
    }

    @Test
    fun `nothing is asked of the site while the frames are still finding out whose first pick it is`() = runTest {
        val (h, world) = runningWithFaces { enemyFirstTaken() }
        world.cardFaces.answer = { sure("c1002") }

        // The enemy's first pick is entered while one frame has pointed to the enemy picking first
        nextTick()
        settle()
        assertEquals("c1002", h.controller.uiState.value.draftState.slotValue(enemy0))
        assertTrue(h.controller.uiState.value.draftState.myFirstPick)
        assertEquals("not asked with the first pick still gone by the old answer", 0, world.web.recommendCalls.get())

        // Two frames more and the frames are sure: asked once, and for the right order
        repeat(2) { nextTick() }
        settle()
        assertFalse(h.controller.uiState.value.draftState.myFirstPick)
        assertEquals(1, world.web.recommendCalls.get())
        assertEquals("the one request is for a draft the enemy began", listOf("false"), firstPickOf(world))
        assertFalse(h.controller.uiState.value.loadingRecommend)
    }

    @Test
    fun `an evaluation put off is made by the frame that gives up on another first pick`() = runTest {
        val (h, world) = runningWithFaces { enemyFirstTaken() }
        world.cardFaces.answer = { sure("c1002") }
        nextTick()
        settle()
        assertEquals(0, world.web.recommendCalls.get())

        // The user enters our first pick by hand while the frames are not sure yet: put off as well
        h.controller.setSlotManually(ally0, "c1001")
        settle()
        assertEquals("not asked while the frames are still finding out", 0, world.web.recommendCalls.get())

        // The next frame has one pick each, which points no way: asked for now, with the first pick gone by
        nextTick()
        settle()
        assertEquals(1, world.web.recommendCalls.get())
        assertEquals(listOf("true"), firstPickOf(world))
        assertTrue(h.controller.uiState.value.draftState.myFirstPick)
        assertFalse(h.controller.uiState.value.loadingRecommend)
    }

    @Test
    fun `a frame that is not the draft screen asks for what was put off`() = runTest {
        var shown = enemyFirstTaken()
        val (h, world) = runningWithFaces { shown }
        world.cardFaces.answer = { sure("c1002") }
        nextTick()
        settle()
        assertEquals(0, world.web.recommendCalls.get())

        // The game shows something else: no draft frame is left to ask, and the draft that is entered is worth asking about
        shown = lobbyFrame(960, 540)
        nextTick()
        settle()
        assertEquals("not left waiting for a draft screen that may not come back", 1, world.web.recommendCalls.get())
        repeat(5) { nextTick() }
        settle()
        assertEquals("asked once", 1, world.web.recommendCalls.get())
    }

    @Test
    fun `the frames' count toward whose first pick it is starts over on a frame that is not the draft screen`() = runTest {
        var shown = enemyFirstTaken()
        val (h, _) = runningWithFaces { shown }
        val controller = h.controller
        nextTick() // noted: the first frame to point to the enemy picking first
        nextTick() // the second
        assertTrue(controller.uiState.value.draftState.myFirstPick)

        shown = lobbyFrame(960, 540)
        nextTick() // not the draft screen: the count starts over
        shown = enemyFirstTaken()
        nextTick()
        assertTrue("one frame of the draft since", controller.uiState.value.draftState.myFirstPick)
        repeat(2) { nextTick() }
        assertFalse(controller.uiState.value.draftState.myFirstPick)
    }

    @Test
    fun `the frames' count toward whose first pick it is starts over with a new session`() = runTest {
        val shown = enemyFirstTaken()
        val (h, _) = runningWithFaces { shown }
        val controller = h.controller
        nextTick()
        nextTick() // one frame short of an answer
        assertTrue(controller.uiState.value.draftState.myFirstPick)

        // Stopped and started again on the same screen: the frames of the session before do not count
        controller.stop()
        advanceUntilIdle()
        controller.start(isTasksBusy = false)
        settle() // the session's first frame
        nextTick() // the second
        assertTrue("two frames of this session", controller.uiState.value.draftState.myFirstPick)
        nextTick()
        assertFalse("found on the third frame of this session, as on any", controller.uiState.value.draftState.myFirstPick)
    }

    @Test
    fun `a face art that did not come is asked for again before its hero is left to the user`() = runTest {
        val world = cachedIcons().apply {
            capturedJpeg = byteArrayOf(1)
            pooledDecoder = { _, _ -> firstPickTaken() }
            // The first request for one art is lost on the line
            web.failFirst["/CeciliaBot/E7Assets-Temp/main/assets/face/c1002_l.png"] = AtomicInteger(1)
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        settle()

        assertEquals("both arts indexed in the one start", setOf("c1001", "c1002"), world.cardFaces.indexed)
        assertEquals("the lost one asked for again, at the other place; the other once", 3, world.web.faceCalls.get())
        assertEquals(2, world.web.facePaths.count { it.startsWith("/CeciliaBot/") })
        assertEquals(1, world.web.facePaths.count { it.startsWith("/gh/CeciliaBot/") })
        assertEquals(2, h.controller.uiState.value.indexedFaceCount)
        assertEquals(setOf("c1001", "c1002"), world.store.faces.keys)
    }

    @Test
    fun `whose first pick it is is read from the picks once they tell, and a choice made by hand is kept`() = runTest {
        var shown = enemyFirstTaken()
        val (h, _) = runningWithFaces { shown }
        val controller = h.controller
        assertTrue("to begin with", controller.uiState.value.draftState.myFirstPick)

        // Noted on the second frame; the answer is taken on the third frame that points to it
        repeat(2) { nextTick() }
        assertTrue(controller.uiState.value.draftState.myFirstPick)
        nextTick()
        assertFalse("the enemy's was the first pick", controller.uiState.value.draftState.myFirstPick)

        // Another draft, the other way round: the answer found before goes only by default
        shown = firstPickTaken()
        controller.newMatch()
        repeat(4) { nextTick() }
        assertTrue(controller.uiState.value.draftState.myFirstPick)

        // What the user chose is kept, whatever the cards say
        controller.newMatch()
        controller.setFirstPick(true)
        shown = enemyFirstTaken()
        repeat(6) { nextTick() }
        assertTrue("kept by hand", controller.uiState.value.draftState.myFirstPick)
        assertTrue(controller.uiState.value.draftState.firstPickLocked)

        // A new match is another draft: the choice made for the last one is no lock, and its cards tell again
        controller.newMatch()
        assertFalse(controller.uiState.value.draftState.firstPickLocked)
        repeat(4) { nextTick() }
        assertFalse("found again from the new draft's picks", controller.uiState.value.draftState.myFirstPick)
    }

    @Test
    fun `a card seen on two frames only does not say whose first pick it is`() = runTest {
        var shown = enemyFirstTaken()
        val (h, _) = runningWithFaces { shown }
        nextTick()
        assertEquals(setOf(enemy0), h.controller.uiState.value.draftState.unknownPicks)
        // Gone from the screen from the next frame on: while the pick is still noted, the frame does not show its card
        shown = draftFrame(960, 540, List(5) { RowState.EMPTY }, List(5) { RowState.EMPTY })
        repeat(6) { nextTick() }
        assertTrue(h.controller.uiState.value.draftState.myFirstPick)
        assertTrue(h.controller.uiState.value.draftState.unknownPicks.isEmpty())
    }

    @Test
    fun `registering a screen also finds the columns where the layout would not have looked for them, and keeps them across matches and restarts`() = runTest {
        val width = 1600
        val height = 720
        // A 20:9 screen of a shape no measurement has seen: both columns further in than the layout's guess
        val allyLeft = DraftGeometry.expectedAllyInnerLeft(width, height) + 0.28f * height
        val enemyRight = width - 0.60f * height
        fun unseen(ally: List<RowState>, enemy: List<RowState>) =
            draftFrame(width, height, ally, enemy, allyInnerLeft = allyLeft, enemyInnerRight = enemyRight)
        // Only the ally side has an empty slot at first: a column found for the first time counts only beside the
        // other side's, so nothing is made of it until the screen is registered
        var shown = unseen(listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY), List(5) { RowState.CARD })
        val world = cachedIcons().apply {
            nativeDisplay = DisplayConfigSpec(width, height, 420)
            capturedJpeg = byteArrayOf(1)
            pooledDecoder = { _, _ -> shown }
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()

        repeat(2) { nextTick() }
        assertEquals(0, h.controller.uiState.value.emptySlotsSeen)
        assertFalse(h.controller.uiState.value.onDraftScreen)
        assertTrue(h.controller.uiState.value.draftState.unknownPicks.isEmpty())

        // The user registers the screen; its columns are found as they are on it and persisted. The enemy side, all
        // cards on this frame, is learned from the next frame with an empty slot on it
        world.frameDecoder = { shown }
        h.controller.registerDraftScreen()
        testScheduler.runCurrent()
        assertEquals(1, h.controller.uiState.value.screenTemplates)
        assertNotNull(world.store.registeredColumns["${width}x${height}"])
        assertTrue(h.controller.uiState.value.statusMessage.orEmpty().contains("픽 열 한 곳만 찾았습니다"))

        shown = unseen(listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY), List(5) { RowState.EMPTY })
        world.frameDecoder = { shown }
        h.controller.registerDraftScreen()
        testScheduler.runCurrent()

        // Each registration keeps its own frame as a screen to know the draft by
        assertEquals(2, h.controller.uiState.value.screenTemplates)
        assertNotNull(world.store.registeredColumns["${width}x${height}"])
        assertTrue(h.controller.uiState.value.statusMessage.orEmpty().contains("픽 열 자리도 찾았습니다"))
        nextTick()
        nextTick()
        assertTrue(h.controller.uiState.value.onDraftScreen)
        assertEquals(9, h.controller.uiState.value.emptySlotsSeen)
        assertEquals(setOf(SlotRef(DraftSlotKind.ALLY_PICK, 0)), h.controller.uiState.value.draftState.unknownPicks)

        // Through to the last pick, even when all 10 cards change the frame past the template threshold
        shown = unseen(List(5) { RowState.CARD }, List(5) { RowState.CARD })
        repeat(2) { nextTick() }
        assertTrue(h.controller.uiState.value.onDraftScreen)
        assertEquals(allPicks(), h.controller.uiState.value.draftState.unknownPicks)

        // A new match keeps the registered columns so the next off-model draft works without registering again
        shown = unseen(listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY), List(5) { RowState.EMPTY })
        h.controller.newMatch()
        repeat(2) { nextTick() }
        assertTrue(h.controller.uiState.value.onDraftScreen)
        assertEquals(setOf(SlotRef(DraftSlotKind.ALLY_PICK, 0)), h.controller.uiState.value.draftState.unknownPicks)

        // Stopping and starting again reloads the registered columns from disk
        h.controller.stop()
        advanceUntilIdle()
        h.controller.newMatch()
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()
        repeat(2) { nextTick() }
        assertTrue(h.controller.uiState.value.onDraftScreen)
        assertEquals(setOf(SlotRef(DraftSlotKind.ALLY_PICK, 0)), h.controller.uiState.value.draftState.unknownPicks)

        // Clearing forgets both the screens and the learned columns: the frame both columns show on is still the
        // draft by its shape, and it is read as before; one side on its own is not made anything of again
        h.controller.clearDraftScreens()
        testScheduler.runCurrent()
        assertTrue(world.store.registeredColumns.isEmpty())
        h.controller.newMatch()
        repeat(2) { nextTick() }
        assertTrue(h.controller.uiState.value.onDraftScreen)
        assertEquals(setOf(SlotRef(DraftSlotKind.ALLY_PICK, 0)), h.controller.uiState.value.draftState.unknownPicks)
        shown = unseen(listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY), List(5) { RowState.CARD })
        h.controller.newMatch()
        repeat(2) { nextTick() }
        assertFalse(h.controller.uiState.value.onDraftScreen)
        assertTrue(h.controller.uiState.value.draftState.unknownPicks.isEmpty())
    }

    @Test
    fun `registering one side at a time combines the learned columns`() = runTest {
        val width = 1200
        val height = 540
        val allyLeft = DraftGeometry.expectedAllyInnerLeft(width, height) + 0.28f * height
        val enemyRight = width - 0.60f * height
        fun unseen(ally: List<RowState>, enemy: List<RowState>) =
            draftFrame(width, height, ally, enemy, allyInnerLeft = allyLeft, enemyInnerRight = enemyRight)
        val allyOnly = unseen(listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY), List(5) { RowState.CARD })
        val enemyOnly = unseen(List(5) { RowState.CARD }, listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY))
        var shown = allyOnly
        val (h, world) = runningWithScreen { shown }

        world.frameDecoder = { allyOnly }
        h.controller.registerDraftScreen()
        testScheduler.runCurrent()
        assertTrue(h.controller.uiState.value.statusMessage.orEmpty().contains("픽 열 한 곳만 찾았습니다"))

        world.frameDecoder = { enemyOnly }
        h.controller.registerDraftScreen()
        testScheduler.runCurrent()
        assertTrue(h.controller.uiState.value.statusMessage.orEmpty().contains("픽 열 자리도 찾았습니다"))
        val saved = PickCardReader.Columns.decode(world.store.registeredColumns["${width}x${height}"]!!)!!
        assertNotNull(saved.ally)
        assertNotNull(saved.enemy)
    }

    @Test
    fun `a registration that finds no column says so`() = runTest {
        val world = cachedIcons()
        val full = draftFrame(960, 540, List(5) { RowState.CARD }, List(5) { RowState.CARD })
        world.capturedJpeg = byteArrayOf(1)
        world.pooledDecoder = { _, _ -> full }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()

        world.frameDecoder = { full }
        h.controller.registerDraftScreen()
        testScheduler.runCurrent()

        assertEquals(1, h.controller.uiState.value.screenTemplates)
        assertTrue(h.controller.uiState.value.statusMessage.orEmpty().contains("픽 열 자리는 찾지 못했습니다"))
    }

    @Test
    fun `a registration that was under way when the screens were cleared does not bring them back`() = runTest {
        var shown = firstPickTaken()
        val (h, world) = runningWithScreen { shown }
        // The registration captures and decodes its frame; the user presses "clear" while it does
        world.frameDecoder = { bytes ->
            world.frameDecoder = { shown }
            h.controller.clearDraftScreens()
            shown
        }
        h.controller.registerDraftScreen()
        // Only the registration's own work: the capture loop keeps scheduling ticks while the helper runs
        testScheduler.runCurrent()

        assertEquals("the screens cleared stay cleared", 0, h.controller.uiState.value.screenTemplates)
        assertTrue("and so do the learned columns", world.store.registeredColumns.isEmpty())
        assertTrue(world.store.screenTemplates.isEmpty())
    }

    @Test
    fun `a registration that was under way when the helper stopped does not register a screen`() = runTest {
        var shown = firstPickTaken()
        val (h, world) = runningWithScreen { shown }
        val gate = kotlinx.coroutines.CompletableDeferred<Unit>()
        world.frameDecoder = { shown }
        world.onCaptureCall = {
            world.onCaptureCall = null
            gate.await()
        }
        h.controller.registerDraftScreen()
        testScheduler.runCurrent()

        // While the registration is suspended in captureFrameJpeg, the helper stops to completion
        h.controller.stopAndRestore720p()
        gate.complete(Unit)
        advanceUntilIdle()

        assertFalse(h.controller.uiState.value.running)
        assertEquals(0, h.controller.uiState.value.screenTemplates)
        assertTrue(world.store.screenTemplates.isEmpty())
        assertTrue(world.store.registeredColumns.isEmpty())
    }

    @Test
    fun `once the columns are known, the last picks are read with no screen registered`() = runTest {
        var shown = firstPickTaken()
        val (h, world) = runningWithScreen { shown }
        nextTick()

        // Every slot taken: nothing votes, the rows are cards with the black gaps between them
        shown = allPicksTaken()
        repeat(2) { nextTick() }

        assertTrue(h.controller.uiState.value.onDraftScreen)
        assertEquals(0, h.controller.uiState.value.emptySlotsSeen)
        assertEquals(0, h.controller.uiState.value.screenTemplates)
        assertEquals(allPicks(), h.controller.uiState.value.draftState.unknownPicks)
        assertEquals("nothing is asked while heroes are not entered", 0, world.web.recommendCalls.get())
    }

    @Test
    fun `the lobby after a draft is not read, though the columns are known and it has cards where they are`() = runTest {
        var shown = firstPickTaken()
        val (h, _) = runningWithScreen { shown }
        nextTick()

        shown = lobbyWithCards(960, 540)
        repeat(3) { nextTick() }

        assertFalse(h.controller.uiState.value.onDraftScreen)
        assertEquals(setOf(SlotRef(DraftSlotKind.ALLY_PICK, 0)), h.controller.uiState.value.draftState.unknownPicks)
    }

    @Test
    fun `with no screen registered, the lobby is not read even where it looks like a column`() = runTest {
        val (h, world) = runningWithScreen { lobbyFrame(960, 540) }

        repeat(3) { nextTick() }

        assertTrue(h.controller.uiState.value.draftState.unknownPicks.isEmpty())
        assertFalse(h.controller.uiState.value.onDraftScreen)
        assertEquals(0, h.controller.uiState.value.emptySlotsSeen)
        assertEquals(0, world.web.recommendCalls.get())
    }

    @Test
    fun `once a screen is registered it decides what is read, the last picks too, and nothing on another screen`() = runTest {
        var shown = firstPickTaken()
        val (h, world) = runningWithScreen { shown }
        nextTick()

        // The user registers the draft screen the game shows right now
        world.frameDecoder = { shown }
        h.controller.registerDraftScreen()
        testScheduler.runCurrent()
        assertEquals(1, h.controller.uiState.value.screenTemplates)
        assertNotNull(world.store.screenTemplates["960x540"])

        // Late in the draft no slot is there to vote with; the registered screen still says this is the draft, and
        // the columns found before still say where the rows are
        shown = allPicksTaken()
        repeat(2) { nextTick() }
        val seen = h.controller.uiState.value
        assertTrue("on draft: templates=${seen.screenTemplates} match=${seen.screenMatchRatio} slots=${seen.emptySlotsSeen}", seen.onDraftScreen)
        assertEquals(0, seen.emptySlotsSeen)
        val unknown = seen.draftState.unknownPicks
        assertEquals(
            // every pick of the draft, the first ally one included: its hero was never entered
            allPicks(),
            unknown,
        )

        // Back on the first screen: the rows that show an empty slot again are dropped as picks
        shown = firstPickTaken()
        repeat(3) { nextTick() }
        assertEquals(setOf(SlotRef(DraftSlotKind.ALLY_PICK, 0)), h.controller.uiState.value.draftState.unknownPicks)

        // The lobby, with cards where the ally column is: not read, because the registered screen says so
        shown = lobbyWithCards(960, 540)
        repeat(3) { nextTick() }
        assertFalse("on another screen: match=${h.controller.uiState.value.screenMatchRatio}", h.controller.uiState.value.onDraftScreen)
        assertEquals(setOf(SlotRef(DraftSlotKind.ALLY_PICK, 0)), h.controller.uiState.value.draftState.unknownPicks)
    }

    @Test
    fun `cleared registrations leave the empty slots to decide again`() = runTest {
        val (h, world) = runningWithScreen { firstPickTaken() }
        world.frameDecoder = { firstPickTaken() }
        h.controller.registerDraftScreen()
        testScheduler.runCurrent()
        assertEquals(1, h.controller.uiState.value.screenTemplates)

        h.controller.clearDraftScreens()
        testScheduler.runCurrent()

        assertEquals(0, h.controller.uiState.value.screenTemplates)
        assertNull(h.controller.uiState.value.screenMatchRatio)
        assertTrue(world.store.screenTemplates.isEmpty())
        repeat(2) { nextTick() }
        assertEquals(setOf(SlotRef(DraftSlotKind.ALLY_PICK, 0)), h.controller.uiState.value.draftState.unknownPicks)
        assertEquals(9, h.controller.uiState.value.emptySlotsSeen)
    }

    @Test
    fun `a screen can only be registered while the helper is running`() = runTest {
        val h = harness()

        h.controller.registerDraftScreen()
        testScheduler.runCurrent()

        assertEquals(0, h.controller.uiState.value.screenTemplates)
        assertNotNull(h.controller.uiState.value.errorMessage)
        assertTrue(h.world.store.screenTemplates.isEmpty())
    }

    @Test
    fun `registered screens are there again on the next start, and damaged bytes count as none`() = runTest {
        val world = World().apply {
            store.screenTemplates["2400x1080"] = ScreenTemplateGate()
                .apply {
                    register(draftFrame(2400, 1080, List(5) { RowState.EMPTY }, List(5) { RowState.EMPTY }).pixels, 2400, 1080)
                }
                .encode()
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()
        assertEquals(1, h.controller.uiState.value.screenTemplates)

        h.controller.stop()
        advanceUntilIdle()
        world.store.screenTemplates["2400x1080"] = byteArrayOf(1, 2, 3)
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()
        assertEquals(0, h.controller.uiState.value.screenTemplates)
        assertTrue(h.controller.uiState.value.onDraftScreen)
    }

    @Test
    fun `a new match forgets the noted picks and the columns`() = runTest {
        val (h, _) = runningWithScreen { firstPickTaken() }
        nextTick()
        assertFalse(h.controller.uiState.value.draftState.unknownPicks.isEmpty())

        h.controller.newMatch()

        assertTrue(h.controller.uiState.value.draftState.unknownPicks.isEmpty())
    }

    @Test
    fun `a pick the user cleared stays cleared, until they hand the slot back with auto restore`() = runTest {
        var shown = firstPickTaken()
        val (h, _) = runningWithScreen { shown }
        val ally0 = SlotRef(DraftSlotKind.ALLY_PICK, 0)
        repeat(2) { nextTick() }
        assertEquals(setOf(ally0), h.controller.uiState.value.draftState.unknownPicks)

        // The user says this row is no pick: cleared by hand, which locks the empty slot
        h.controller.setSlotManually(ally0, null)
        testScheduler.runCurrent()
        assertTrue(h.controller.uiState.value.draftState.unknownPicks.isEmpty())
        assertTrue(ally0 in h.controller.uiState.value.draftState.lockedSlots)

        // The screen keeps showing its card there: a slot cleared by hand is not re-noted
        repeat(4) { nextTick() }
        assertTrue("a slot cleared by hand is not filled by the screen", h.controller.uiState.value.draftState.unknownPicks.isEmpty())

        // The card flickers — a frame of animation, or the row hidden for a moment — and is back: still not re-noted
        shown = draftFrame(960, 540, List(5) { RowState.EMPTY }, List(5) { RowState.EMPTY })
        nextTick()
        shown = firstPickTaken()
        repeat(3) { nextTick() }
        assertTrue(
            "a slot cleared by hand is not filled by the screen after a flicker",
            h.controller.uiState.value.draftState.unknownPicks.isEmpty(),
        )

        // The user hands the slot back ("자동 복귀"): the card is noted again
        h.controller.clearSlotLock(ally0)
        repeat(2) { nextTick() }
        assertEquals(setOf(ally0), h.controller.uiState.value.draftState.unknownPicks)
    }

    @Test
    fun `screens and learned columns reload after restart when host downscales 2400x1080 captures to 1280x576`() = runTest {
        // Real phone: virtual display is 2400x1080, while RemoteServiceImpl.captureFrameJpeg caps long edge at 1280 -> 1280x576
        val capW = 1280
        val capH = 576
        val allyLeft = DraftGeometry.expectedAllyInnerLeft(capW, capH) + 0.28f * capH
        val enemyRight = capW - 0.60f * capH
        fun unseen(ally: List<RowState>, enemy: List<RowState>) =
            draftFrame(capW, capH, ally, enemy, allyInnerLeft = allyLeft, enemyInnerRight = enemyRight)
        val frame = unseen(listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY), List(5) { RowState.EMPTY })
        val world = cachedIcons().apply {
            nativeDisplay = DisplayConfigSpec(2400, 1080, 420)
            capturedJpeg = byteArrayOf(1)
            pooledDecoder = { _, _ -> frame }
            frameDecoder = { frame }
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()

        // Register while running -> saved under captured size 1280x576
        h.controller.registerDraftScreen()
        testScheduler.runCurrent()
        assertNotNull(world.store.screenTemplates["1280x576"])
        assertNotNull(world.store.registeredColumns["1280x576"])

        // Stop and start a fresh session on the same 2400x1080 display: must immediately reload 1280x576 screens & columns
        h.controller.stopAndRestore720p()
        h.controller.newMatch()
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()
        assertEquals(1, h.controller.uiState.value.screenTemplates)

        repeat(2) { nextTick() }
        assertTrue(h.controller.uiState.value.onDraftScreen)
        assertEquals(setOf(SlotRef(DraftSlotKind.ALLY_PICK, 0)), h.controller.uiState.value.draftState.unknownPicks)
    }

    @Test
    fun `screens and columns saved under an arbitrary captured size are lazily loaded on the first frame`() = runTest {
        // Captured frames arrive at 960x540 even though nativeDisplay is 2400x1080
        val capW = 960
        val capH = 540
        val allyLeft = DraftGeometry.expectedAllyInnerLeft(capW, capH) + 0.28f * capH
        val enemyRight = capW - 0.56f * capH
        val frame = draftFrame(
            capW, capH,
            ally = listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
            enemy = List(5) { RowState.EMPTY },
            allyInnerLeft = allyLeft,
            enemyInnerRight = enemyRight,
        )
        val world = cachedIcons().apply {
            nativeDisplay = DisplayConfigSpec(2400, 1080, 420)
            capturedJpeg = byteArrayOf(1)
            pooledDecoder = { _, _ -> frame }
            frameDecoder = { frame }
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()
        h.controller.registerDraftScreen()
        testScheduler.runCurrent()
        assertNotNull(world.store.registeredColumns["960x540"])

        h.controller.stopAndRestore720p()
        h.controller.newMatch()
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()
        // First two ticks lazily load 960x540 from disk and read the off-model pick
        repeat(2) { nextTick() }
        assertEquals(1, h.controller.uiState.value.screenTemplates)
        assertTrue(h.controller.uiState.value.onDraftScreen)
        assertEquals(setOf(SlotRef(DraftSlotKind.ALLY_PICK, 0)), h.controller.uiState.value.draftState.unknownPicks)
    }

    @Test
    fun `newMatch while a recommendation is queued never leaves loadingRecommend stuck`() = runTest {
        val world = World()
        val h = harness(world)
        h.controller.setSlotManually(SlotRef(DraftSlotKind.ALLY_PICK, 0), "c1001")
        // Call newMatch before the launched recommendation coroutine has run on the scheduler
        h.controller.newMatch()
        advanceUntilIdle()

        assertFalse(h.controller.uiState.value.loadingRecommend)
        assertTrue(h.controller.uiState.value.recommendations.isEmpty())
    }

    @Test
    fun `logout asks for the site's token to be cleared and the request is dropped once the site has done it`() = runTest {
        val (h, world) = runningWithScreen { firstPickTaken() }
        nextTick()
        assertFalse(h.controller.uiState.value.draftState.unknownPicks.isEmpty())

        // Refresh button with unknown picks gives an actionable hint instead of a silent no-op
        h.controller.requestRecommendationNow()
        assertTrue(h.controller.uiState.value.statusMessage.orEmpty().contains("미입력 픽"))

        // Nothing to forget while logged out as it is
        h.controller.logout()
        assertFalse(h.controller.uiState.value.settings.clearSiteTokenOnOpen)

        world.web.acceptsLogin = true

        // A session is logged out of: the site is to forget its token the next time it is opened
        h.controller.loginWithEmail("a@x", "secret")
        testScheduler.runCurrent()
        assertTrue(h.controller.uiState.value.settings.isLoggedIn)
        h.controller.logout()
        assertFalse(h.controller.uiState.value.settings.isLoggedIn)
        assertTrue(h.controller.uiState.value.settings.clearSiteTokenOnOpen)
        testScheduler.runCurrent()
        assertTrue("kept for a restart", world.store.current.clearSiteTokenOnOpen)

        // The site has done it: nothing is owed any more, now or after a restart
        h.controller.markWebViewTokenCleared()
        assertFalse(h.controller.uiState.value.settings.clearSiteTokenOnOpen)
        testScheduler.runCurrent()
        assertFalse(world.store.current.clearSiteTokenOnOpen)
    }

    @Test
    fun `editing a completed draft clears stale win probability when the draft is no longer complete`() = runTest {
        val h = harness(World())
        // Fill a full valid draft so winProbability is fetched
        h.controller.setSlotManually(SlotRef(DraftSlotKind.ALLY_PREBAN, 0), "c1001")
        h.controller.setSlotManually(SlotRef(DraftSlotKind.ALLY_PREBAN, 1), "c1002")
        h.controller.setSlotManually(SlotRef(DraftSlotKind.ENEMY_PREBAN, 0), "c1003")
        h.controller.setSlotManually(SlotRef(DraftSlotKind.ENEMY_PREBAN, 1), "c1004")
        for (i in 0 until 5) {
            h.controller.setSlotManually(SlotRef(DraftSlotKind.ALLY_PICK, i), "c200$i")
            h.controller.setSlotManually(SlotRef(DraftSlotKind.ENEMY_PICK, i), "c300$i")
        }
        h.controller.setSlotManually(SlotRef(DraftSlotKind.ALLY_FINAL_BAN, 0), "c3000")
        h.controller.setSlotManually(SlotRef(DraftSlotKind.ENEMY_FINAL_BAN, 0), "c2000")
        advanceUntilIdle()
        assertNotNull(h.controller.uiState.value.winProbability)

        // Clearing one pick makes the draft incomplete -> old winProbability must vanish immediately
        h.controller.setSlotManually(SlotRef(DraftSlotKind.ALLY_PICK, 4), null)
        assertNull(h.controller.uiState.value.winProbability)
    }

    @Test
    fun `if the privileged service disconnects mid-start, start rolls back instead of marking running`() = runTest {
        val world = World().apply { gameInstalled = true }
        val h = harness(world)
        every { h.service.isAppOnVirtualDisplay(any()) } answers {
            // Simulate service disconnect right as startNative finishes moving the game
            h.serviceState.value = PrivilegedServiceState.Disconnected
            true
        }
        h.controller.start(isTasksBusy = false)
        advanceUntilIdle()

        assertFalse(h.controller.uiState.value.running)
        assertFalse(h.controller.uiState.value.switchingDisplay)
        assertNull(h.controller.uiState.value.activeResolution)
        assertNotNull(h.controller.uiState.value.errorMessage)
    }

    @Test
    fun `the logout owed to the site outlives the app, and a login made meanwhile does not cancel it`() = runTest {
        val world = World().apply {
            web.acceptsLogin = true
            store.current = EpicCoachSettings(sessionToken = "tok-1", userLabel = "a@x")
        }
        val first = harness(world)
        advanceUntilIdle()
        assertTrue(first.controller.uiState.value.settings.isLoggedIn)
        assertFalse("nothing is owed before a logout", first.controller.uiState.value.settings.clearSiteTokenOnOpen)

        // Logged out: the token stays in the site's own storage, which is to be cleared before any is read there
        first.controller.logout()
        advanceUntilIdle()
        assertTrue(world.store.current.clearSiteTokenOnOpen)

        // Logged in again by mail before the site was ever opened: the old session is still to be forgotten there
        first.controller.loginWithEmail("a@x", "secret")
        advanceUntilIdle()
        assertTrue(first.controller.uiState.value.settings.isLoggedIn)
        assertEquals("tok-mail", world.store.current.sessionToken)
        assertTrue(world.store.current.clearSiteTokenOnOpen)

        // The app is killed and started again: what the next start loads still asks for it
        val again = harness(world)
        advanceUntilIdle()
        assertTrue(again.controller.uiState.value.settings.clearSiteTokenOnOpen)
        assertEquals("tok-mail", again.controller.uiState.value.settings.sessionToken)
    }

    @Test
    fun `a start cancelled while the display is being switched still puts the display back`() = runTest {
        val world = World().apply { gameInstalled = true }
        val gate = kotlinx.coroutines.CompletableDeferred<Unit>()
        world.onBoundedCall = { name ->
            if (name == "moveAppToVirtualDisplay") {
                world.onBoundedCall = null
                gate.await()
            }
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        testScheduler.runCurrent()
        assertTrue("the start is under way", h.controller.switching)

        // The scope the controller lives in goes away mid-start
        h.appScope.cancel()
        gate.complete(Unit)
        advanceUntilIdle()

        assertFalse(h.controller.running)
        assertFalse(h.controller.switching)
        verify(exactly = 1) { h.service.setVirtualDisplayResolution(1280, 720, 240) }
        verify(exactly = 2) { h.service.startVirtualDisplay() }
    }

    @Test
    fun `stopping waits for a frame that is being decoded, and nothing of that frame is written after the stop`() {
        val decoding = java.util.concurrent.CountDownLatch(1)
        val release = java.util.concurrent.CountDownLatch(1)
        val taken = draftFrame(
            960, 540,
            ally = listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
            enemy = List(5) { RowState.EMPTY },
        )
        val world = cachedIcons().apply {
            nativeDisplay = DisplayConfigSpec(960, 540, 420)
            capturedJpeg = byteArrayOf(1)
            // A decode that takes as long as the test likes: it is plain work, not a suspension, so it cannot be cancelled
            pooledDecoder = { _, _ ->
                decoding.countDown()
                release.await(15, TimeUnit.SECONDS)
                taken
            }
        }
        val h = Harness(world, newScope(Dispatchers.IO, world), Dispatchers.IO)
        h.controller.start(isTasksBusy = false)
        awaitUntil("the capture tick to be decoding") { decoding.count == 0L }

        h.controller.stop()
        // The display is put back at once; the session itself waits for the tick that holds a pooled buffer
        awaitUntil("the 720p restore", state = { h.boundedCalls.toString() }) {
            h.boundedCalls.count { it == "setVirtualDisplayResolution" } >= 2 &&
                h.boundedCalls.count { it == "startVirtualDisplay" } >= 2
        }
        awaitUntil("running to be cleared") { !h.controller.running }
        Thread.sleep(200)
        assertTrue("the stop waits for the frame being decoded", h.controller.switching)

        release.countDown()
        awaitUntil("the stop to finish", state = { "switching=${h.controller.switching} uncaught=${world.uncaught}" }) {
            !h.controller.switching
        }
        assertFalse(h.controller.isActive)
        assertTrue(h.controller.uiState.value.draftState.unknownPicks.isEmpty())
        assertEquals(0, h.controller.uiState.value.emptySlotsSeen)
        assertTrue("nothing should reach the scope's handler: ${world.uncaught}", world.uncaught.isEmpty())
    }

    // ── a helper started before the catalog is in (2026-12-07, design §17) ──

    @Test
    fun `a helper started before the catalog is in fills as guesses until the arts of the catalog are in, and asks the site only then`() = runTest {
        // The first run after the install: no catalog on disk, and the site's comes in after the start
        val world = World().apply {
            web = FakeWeb(inline = false).apply { heroCount = 2 }
            faceDownloads = 1 to 20_000L
            faceWave = 1
            capturedJpeg = byteArrayOf(1)
            pooledDecoder = { _, _ -> firstPickTaken() }
            frameDecoder = { bytes -> DecodedFrame(112, 112, syntheticPortrait(bytes[0].toInt(), 112)) }
            cardFaces.answer = { sure("c0") }
        }
        // The line holds the second hero's art back; the first comes at once
        val held = CountDownLatch(1)
        world.web.faceHeld[facePath(0, "c1")] = held
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        pumpUntil("the catalog in", state = { "heroes ${h.controller.uiState.value.heroes.size}" }) { h.controller.uiState.value.heroes.isNotEmpty() }
        pumpUntil("the first art indexed", state = { "indexed ${world.cardFaces.indexed} paths ${world.web.facePaths}" }) { world.cardFaces.indexed.isNotEmpty() }
        repeat(3) { nextTick() }
        settle()
        assertEquals("c0", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals(setOf(ally0), h.controller.uiState.value.autoFilledSlots)
        assertEquals("a guess, though the matcher is sure: the arts of the catalog are not all in", setOf(ally0), h.controller.uiState.value.guessedSlots)
        assertEquals("the site is not asked on a guess made against part of the index", 0, world.web.recommendCalls.get())

        // The second art comes and the pass is over: the card is looked at once more, is the matcher's own, and that draft is asked for
        held.countDown()
        pumpUntil("the arts ready") { h.controller.uiState.value.faceArtsReady }
        assertEquals(setOf("c0", "c1"), world.cardFaces.indexed)
        repeat(3) { nextTick() }
        settle()
        assertEquals("c0", h.controller.uiState.value.draftState.slotValue(ally0))
        assertTrue(h.controller.uiState.value.guessedSlots.isEmpty())
        pumpUntil("the site asked for the settled card") { world.web.recommendCalls.get() == 1 }
        Thread.sleep(100)
        assertEquals("asked once", 1, world.web.recommendCalls.get())
    }

    @Test
    fun `a pass of the arts cut short does not say the arts are in`() = runTest {
        // The catalog is refreshed while the helper is down: the refresh's own pass brings the arts, the line holding one back
        val world = World().apply {
            web = FakeWeb(inline = false).apply { heroCount = 2 }
            faceDownloads = 1 to 20_000L
            faceWave = 1
            frameDecoder = { bytes -> DecodedFrame(112, 112, syntheticPortrait(bytes[0].toInt(), 112)) }
        }
        val held = CountDownLatch(1)
        world.web.faceHeld[facePath(0, "c1")] = held
        val h = harness(world)
        h.controller.refreshCatalog()
        pumpUntil("the first art indexed") { world.cardFaces.indexed.isNotEmpty() }
        assertFalse(h.controller.uiState.value.faceArtsReady)

        // The helper is started meanwhile — its first pass waits behind that one — and the catalog is asked for again:
        // the first refresh is cut short in the middle of its pass
        h.controller.start(isTasksBusy = false)
        h.controller.refreshCatalog()
        pumpUntil("the newer refresh done") { !h.controller.uiState.value.catalogSyncing }
        assertFalse("a pass that did not finish says nothing", h.controller.uiState.value.faceArtsReady)

        // The helper's own pass, which waited behind that one, gets there: that one says it
        held.countDown()
        pumpUntil("the arts ready") { h.controller.uiState.value.faceArtsReady }
        assertEquals(setOf("c0", "c1"), world.cardFaces.indexed)
    }

    // ── a catalog that comes late, and the catalog's own pass over the arts (2026-12-07, design §17) ──

    @Test
    fun `a catalog that comes in after a start that could not get it has its arts fetched as the session's own, guesses first`() = runTest {
        val world = World().apply {
            web = FakeWeb(inline = false).apply { heroCount = 2 }
            faceDownloads = 1 to 20_000L
            faceWave = 1
            capturedJpeg = byteArrayOf(1)
            pooledDecoder = { _, _ -> firstPickTaken() }
            frameDecoder = { bytes -> DecodedFrame(112, 112, syntheticPortrait(bytes[0].toInt(), 112)) }
            cardFaces.answer = { sure("c0") }
            // The site would not give the catalog at the start
            web.failFirst["/api/bootstrap"] = AtomicInteger(1)
        }
        // The line holds the second hero's art back; the first comes at once
        val held = CountDownLatch(1)
        world.web.faceHeld[facePath(0, "c1")] = held
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        pumpUntil("the start's asking of the catalog over, and refused") { h.controller.running && !h.controller.uiState.value.catalogSyncing }
        assertTrue(h.controller.uiState.value.heroes.isEmpty())
        assertFalse("nothing to fetch for is not: the arts are in", h.controller.uiState.value.faceArtsReady)

        // The user asks for the catalog again and it comes in: the session fetches the arts itself, one wait later
        h.controller.refreshCatalog()
        pumpUntil("the catalog in") { h.controller.uiState.value.heroes.isNotEmpty() }
        advanceTimeBy(world.faceDownloads.second - testScheduler.currentTime - 1)
        settle()
        assertTrue("not before the wait is over", world.cardFaces.indexed.isEmpty())
        advanceTimeBy(2)
        pumpUntil("the first art indexed", state = { "indexed ${world.cardFaces.indexed} paths ${world.web.facePaths}" }) { world.cardFaces.indexed.isNotEmpty() }
        repeat(3) { nextTick() }
        settle()
        assertEquals("c0", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals("a guess, though the matcher is sure", setOf(ally0), h.controller.uiState.value.guessedSlots)
        assertEquals("and the site not asked", 0, world.web.recommendCalls.get())

        held.countDown()
        pumpUntil("the arts ready") { h.controller.uiState.value.faceArtsReady }
        repeat(3) { nextTick() }
        settle()
        assertTrue(h.controller.uiState.value.guessedSlots.isEmpty())
        pumpUntil("asked for the settled card") { world.web.recommendCalls.get() == 1 }
        Thread.sleep(100)
        assertEquals("once", 1, world.web.recommendCalls.get())
    }

    @Test
    fun `a refresh of the catalog while the helper is down brings its arts in, for the next start`() = runTest {
        val world = World().apply {
            web = FakeWeb(inline = false).apply { heroCount = 2 }
            faceDownloads = 1 to 20_000L
            frameDecoder = { bytes -> DecodedFrame(112, 112, syntheticPortrait(bytes[0].toInt(), 112)) }
        }
        val h = harness(world)
        h.controller.refreshCatalog()
        pumpUntil("the refresh done") { !h.controller.uiState.value.catalogSyncing }
        assertEquals("the arts indexed while the helper is down", setOf("c0", "c1"), world.cardFaces.indexed)
        assertEquals(2, h.controller.uiState.value.indexedFaceCount)
    }

    // ── what a review of the session's ends found: a stop, a start, a new match (2026-12-07, design §17) ──

    @Test
    fun `a pass of the arts a stop leaves waiting does not hold the next session's back`() {
        // Real threads: the line holds the first art of the first session for a long time
        val stalled = facePath(0, "c1001")
        val world = World().apply {
            web = FakeWeb(inline = false).apply { faceStallMs[stalled] = 60_000L }
            apiTimeouts = ApiTimeouts(downloadSeconds = 60, quickDownloadSeconds = 60)
            store.cachedBootstrap = BootstrapResponse(heroes = listOf(HeroInfo(code = "c1001"), HeroInfo(code = "c1002")))
            for (n in 1..2) store.icons["c${1000 + n}"] = byteArrayOf(n.toByte())
            frameDecoder = { bytes -> DecodedFrame(112, 112, syntheticPortrait(bytes[0].toInt(), 112)) }
            faceDownloads = 1 to 20_000L
            faceWave = 1
        }
        val h = Harness(world, newScope(Dispatchers.IO, world), Dispatchers.IO)
        h.controller.start(isTasksBusy = false)
        try {
            awaitUntil("the first art asked for", state = { "paths ${world.web.facePaths}" }) { stalled in world.web.facePaths }

            // Stopped while the first art is waited for: that wait is given up with the session
            h.controller.stop()
            awaitUntil("the stop to finish") { !h.controller.isActive }

            // Started again, the line answering now: the new session's pass asks at once, not once the old wait would be over
            world.web.faceStallMs.remove(stalled)
            h.controller.start(isTasksBusy = false)
            awaitUntil("the new session's pass asking for the first art", state = { "paths ${world.web.facePaths}" }) {
                world.web.facePaths.count { it == stalled } >= 2
            }
            awaitUntil("both arts in", state = { "indexed ${world.cardFaces.indexed}" }) { world.cardFaces.indexed.size == 2 }
            awaitUntil("the arts ready") { h.controller.uiState.value.faceArtsReady }
        } finally {
            h.controller.stop()
            awaitUntil("the stop to finish") { !h.controller.isActive }
        }
    }

    @Test
    fun `an art whose file cannot be written is indexed all the same, and the rest with it`() = runTest {
        // A disk that is full: nothing can be kept, and nothing kept from being indexed
        val world = World().apply {
            store.cachedBootstrap = BootstrapResponse(heroes = (1..3).map { HeroInfo(code = "c${1000 + it}") })
            for (n in 1..3) store.icons["c${1000 + n}"] = byteArrayOf(n.toByte())
            store.failFaceWrites = 1000
            frameDecoder = { bytes -> DecodedFrame(112, 112, syntheticPortrait(bytes[0].toInt(), 112)) }
            faceWave = 2
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        settle()
        assertEquals("every art indexed", setOf("c1001", "c1002", "c1003"), world.cardFaces.indexed)
        assertTrue("and none kept", world.store.faces.isEmpty())
        assertTrue(h.controller.uiState.value.faceArtsReady)
    }

    @Test
    fun `a pass of the arts that fails at its very start does not end the asking over again`() = runTest {
        val world = cachedIcons().apply { faceDownloads = 1 to 20_000L }
        // The disk cannot be read for a moment after the start
        world.store.failFaceReads = 1
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        settle()
        assertTrue("nothing came of the first pass", world.cardFaces.indexed.isEmpty())
        assertFalse("and a pass that did not finish does not pass for a whole one", h.controller.uiState.value.faceArtsReady)

        // One wait later the pass is made over, and this time it is whole
        advanceTimeBy(world.faceDownloads.second - testScheduler.currentTime - 1)
        settle()
        assertTrue(world.cardFaces.indexed.isEmpty())
        advanceTimeBy(2)
        settle()
        assertEquals(setOf("c1001", "c1002"), world.cardFaces.indexed)
        assertTrue(h.controller.uiState.value.faceArtsReady)
    }

    @Test
    fun `a new match while the frame's cards are still being matched does not ask for the empty draft`() {
        // Real threads: the matcher is still at the second card of a frame when the user starts another match
        val busy = java.util.concurrent.CountDownLatch(1)
        val gate = java.util.concurrent.CountDownLatch(1)
        val world = World().apply {
            store.cachedBootstrap = BootstrapResponse(heroes = listOf(HeroInfo(code = "c1001"), HeroInfo(code = "c1002")))
            for (n in 1..2) store.icons["c${1000 + n}"] = byteArrayOf(n.toByte())
            frameDecoder = { bytes -> DecodedFrame(112, 112, syntheticPortrait(bytes[0].toInt(), 112)) }
            capturedJpeg = byteArrayOf(1)
            pooledDecoder = { _, _ -> oneCardEach() }
            cardFaces.answer = { attempt ->
                // The ally's card is matched first in each frame and the enemy's second
                if (attempt == 2) {
                    busy.countDown()
                    gate.await(15, TimeUnit.SECONDS)
                }
                if (attempt == 1) unsure("c1001", "c1002") else unsure("c1002", "c1001")
            }
        }
        val h = Harness(world, newScope(Dispatchers.IO, world), Dispatchers.IO)
        h.controller.start(isTasksBusy = false)
        try {
            awaitUntil("the ally's card filled and the matcher busy with the enemy's") { busy.count == 0L }
            assertEquals("c1001", h.controller.uiState.value.draftState.slotValue(ally0))

            // A new match while the enemy's card is still being matched: nothing of that frame reaches the site
            h.controller.newMatch()
            gate.countDown()
            Thread.sleep(400)
            assertNull(h.controller.uiState.value.draftState.slotValue(ally0))
            assertEquals("not asked for the empty draft", 0, world.web.recommendCalls.get())
        } finally {
            gate.countDown()
            h.controller.stop()
            awaitUntil("the stop to finish") { !h.controller.isActive }
        }
    }

    @Test
    fun `what was put off until the frames were sure whose first pick it is asks for nothing of a new match`() = runTest {
        // No card on the screen: the picks are the user's own, and the frames only vote on whose first pick it is
        val (h, world) = runningWithScreen { draftFrame(960, 540, List(5) { RowState.EMPTY }, List(5) { RowState.EMPTY }) }
        h.controller.setSlotManually(enemy0, "c1001")
        settle()
        assertEquals(1, world.web.recommendCalls.get())

        // One frame with that pick points to the enemy's first pick, not surely yet: a change of the settings would ask,
        // and is put off
        nextTick()
        settle()
        h.controller.updateSettings { it.copy(recommendK = it.recommendK + 1) }
        settle()
        assertEquals("put off, not asked", 1, world.web.recommendCalls.get())

        // A new match before the frames are sure: what was put off was that draft's question, and that draft is gone
        h.controller.newMatch()
        repeat(3) { nextTick() }
        settle()
        assertEquals("not asked for the empty draft", 1, world.web.recommendCalls.get())

        // A stop is another matter: the draft stays on the page with what was put off for it, and the new session's
        // frames ask for it once they are sure
        h.controller.setSlotManually(enemy0, "c1001")
        settle()
        nextTick()
        settle()
        h.controller.updateSettings { it.copy(recommendK = it.recommendK + 1) }
        settle()
        val beforeTheStop = world.web.recommendCalls.get()
        h.controller.stop()
        repeat(8) { settle() }
        assertFalse(h.controller.isActive)
        h.controller.start(isTasksBusy = false)
        repeat(4) { nextTick() }
        settle()
        assertEquals("asked for by the new session, once", beforeTheStop + 1, world.web.recommendCalls.get())
    }

    @Test
    fun `what the frames settle while the arts are still coming in is not asked for until they are in`() = runTest {
        val world = heldFaces(2, 2).apply { pooledDecoder = { _, _ -> enemyFirstTaken() } }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        pumpUntil("the first art indexed", state = { "indexed ${world.cardFaces.indexed}" }) { world.cardFaces.indexed.isNotEmpty() }

        // The user enters the one pick by hand while the arts are still coming in: asked for, as a draft entered by hand is
        h.controller.setSlotManually(enemy0, "c1001")
        pumpUntil("asked for the draft filled in by hand") { world.web.recommendCalls.get() == 1 }

        // The frames settle whose first pick it is from that pick — a change of the helper's own, and put off
        repeat(4) { nextTick() }
        settle()
        assertEquals(false, h.controller.uiState.value.draftState.myFirstPick)
        assertEquals("not asked while the arts are still coming in", 1, world.web.recommendCalls.get())

        // The arts are in: the next frame asks for the draft as it stands then, once
        latchOf(world, 2).countDown()
        pumpUntil("the arts ready") { h.controller.uiState.value.faceArtsReady }
        repeat(3) { nextTick() }
        settle()
        pumpUntil("asked for the draft as it stands then") { world.web.recommendCalls.get() == 2 }
        Thread.sleep(100)
        assertEquals("once", 2, world.web.recommendCalls.get())
    }

    @Test
    fun `a frame that is not the draft screen asks for nothing while the arts are still coming in`() = runTest {
        var shown = enemyFirstTaken()
        val world = heldFaces(2, 2).apply { pooledDecoder = { _, _ -> shown } }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        pumpUntil("the first art indexed", state = { "indexed ${world.cardFaces.indexed}" }) { world.cardFaces.indexed.isNotEmpty() }

        // One pick entered by hand while the arts are still coming in: asked for, as a draft entered by hand is
        h.controller.setSlotManually(enemy0, "c1001")
        pumpUntil("asked for the draft filled in by hand") { world.web.recommendCalls.get() == 1 }

        // The frames settle whose first pick it is from that pick — a change of the helper's own, put off
        repeat(4) { nextTick() }
        settle()
        assertEquals(false, h.controller.uiState.value.draftState.myFirstPick)

        // The game shows something else for a moment: the question put off waits still. What is on the page are
        // guesses against part of the index, and the draft screen comes back for them to change
        shown = lobbyFrame(960, 540)
        repeat(3) { nextTick() }
        settle()
        assertFalse(h.controller.uiState.value.onDraftScreen)
        assertEquals("not asked for a draft of guesses", 1, world.web.recommendCalls.get())

        // The arts come in while the game is elsewhere: nothing without a draft frame, the question being for the draft
        // as it stands on one
        latchOf(world, 2).countDown()
        pumpUntil("the arts ready") { h.controller.uiState.value.faceArtsReady }
        repeat(3) { nextTick() }
        settle()
        Thread.sleep(100)
        assertEquals(1, world.web.recommendCalls.get())

        // Back on the draft: its first frames ask, once
        shown = enemyFirstTaken()
        repeat(3) { nextTick() }
        settle()
        pumpUntil("asked for once the draft is back") { world.web.recommendCalls.get() == 2 }
        Thread.sleep(100)
        assertEquals("once", 2, world.web.recommendCalls.get())
    }

    @Test
    fun `a change of the settings while the arts are still coming in asks for the draft only once they are in`() = runTest {
        val world = heldFaces(2, 2).apply { cardFaces.answer = { unsure("c1001", "c1002") } }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        pumpUntil("the first art indexed", state = { "indexed ${world.cardFaces.indexed}" }) { world.cardFaces.indexed.isNotEmpty() }
        repeat(3) { nextTick() }
        settle()
        assertEquals("c1001", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals(setOf(ally0), h.controller.uiState.value.guessedSlots)

        // What the recommendation depends on changes: the pick on the page is a guess against part of the index, and
        // the draft is not asked for until the arts are in
        h.controller.updateSettings { it.copy(recommendK = it.recommendK + 1) }
        settle()
        Thread.sleep(100)
        assertEquals("not asked for a draft of guesses", 0, world.web.recommendCalls.get())

        // The arts are in: the draft frames ask for the draft as it stands then, once
        latchOf(world, 2).countDown()
        pumpUntil("the arts ready") { h.controller.uiState.value.faceArtsReady }
        repeat(3) { nextTick() }
        settle()
        pumpUntil("asked for once the arts are in") { world.web.recommendCalls.get() == 1 }
        Thread.sleep(100)
        assertEquals("once", 1, world.web.recommendCalls.get())
    }

    @Test
    fun `what was put off for the arts asks for nothing of a new match`() = runTest {
        var shown = firstPickTaken()
        val world = heldFaces(2, 2).apply {
            cardFaces.answer = { unsure("c1001", "c1002") }
            pooledDecoder = { _, _ -> shown }
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        pumpUntil("the first art indexed", state = { "indexed ${world.cardFaces.indexed}" }) { world.cardFaces.indexed.isNotEmpty() }
        repeat(3) { nextTick() }
        settle()
        assertEquals(setOf(ally0), h.controller.uiState.value.guessedSlots)

        // A question put off for the arts
        h.controller.updateSettings { it.copy(recommendK = it.recommendK + 1) }
        settle()
        assertEquals(0, world.web.recommendCalls.get())

        // A new match before the arts are in, its screen still without a card: that draft's question goes with it, and
        // the empty draft is not asked for
        shown = draftFrame(960, 540, List(5) { RowState.EMPTY }, List(5) { RowState.EMPTY })
        h.controller.newMatch()
        latchOf(world, 2).countDown()
        pumpUntil("the arts ready") { h.controller.uiState.value.faceArtsReady }
        repeat(3) { nextTick() }
        settle()
        Thread.sleep(100)
        assertEquals("not asked for the empty draft", 0, world.web.recommendCalls.get())
    }

    @Test
    fun `whose first pick it is is not told by one column`() = runTest {
        // A screen registered with the enemy column alone: the ally column is not found on it, every ally slot holding
        // a card, so none votes. What the ally has picked is not on the page, and one side's count alone says nothing
        val shown = draftFrame(
            960, 540,
            ally = List(5) { RowState.CARD },
            enemy = listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
        )
        val (h, world) = runningWithFaces { shown }
        repeat(3) { nextTick() }
        assertFalse("one column on its own is not the draft screen", h.controller.uiState.value.onDraftScreen)

        world.frameDecoder = { shown }
        h.controller.registerDraftScreen()
        testScheduler.runCurrent()
        assertEquals(1, h.controller.uiState.value.screenTemplates)
        val saved = PickCardReader.Columns.decode(world.store.registeredColumns.getValue("960x540"))
        assertEquals("the ally column was not found to register", null, saved?.ally)
        assertNotNull(saved?.enemy)
        world.cardFaces.answer = { sure("c1002") }
        repeat(6) { nextTick() }
        settle()

        assertTrue(h.controller.uiState.value.onDraftScreen)
        assertEquals("one side read", 1, h.controller.uiState.value.cardsSeen)
        assertTrue("the ally's cards are not read, and not guessed at", h.controller.uiState.value.draftState.allyPicks.all { it == null })
        assertEquals("one side's count does not make it the enemy's first pick", true, h.controller.uiState.value.draftState.myFirstPick)
        assertEquals(listOf("true"), firstPickOf(world))
    }

    @Test
    fun `a guess made while the arts are still coming in is one still after a stop and a start, and takes the best there is once they are in`() = runTest {
        val world = heldFaces(2, 2).apply {
            // Against the one art there is the picture fits c1001; with both, c1002
            cardFaces.answer = { if ("c1002" in cardFaces.indexed) unsure("c1002", "c1001") else unsure("c1001", "c1002") }
        }
        val h = harness(world)
        h.controller.start(isTasksBusy = false)
        pumpUntil("the first art indexed", state = { "indexed ${world.cardFaces.indexed}" }) { world.cardFaces.indexed.isNotEmpty() }
        repeat(3) { nextTick() }
        settle()
        assertEquals("c1001", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals(setOf(ally0), h.controller.uiState.value.guessedSlots)

        // Stopped with the pass still waiting for the second art, and started again at once: the pass that asks now is the
        // new session's
        h.controller.stop()
        repeat(8) { settle() }
        assertFalse(h.controller.isActive)
        assertTrue("the page of a helper that is down does not say the arts are still coming in", h.controller.uiState.value.faceArtsReady)
        h.controller.start(isTasksBusy = false)
        settle()
        assertTrue(h.controller.running)
        assertFalse("started again, they are coming in again", h.controller.uiState.value.faceArtsReady)
        pumpUntil("the second art asked for again", state = { "paths ${world.web.facePaths}" }) {
            world.web.facePaths.count { it == facePath(0, "c1002") } >= 2
        }
        assertEquals("c1001", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals(setOf(ally0), h.controller.uiState.value.guessedSlots)

        // The second art comes: the guess is looked at once more against the whole index, and is the best there is
        latchOf(world, 2).countDown()
        pumpUntil("the arts ready") { h.controller.uiState.value.faceArtsReady }
        repeat(3) { nextTick() }
        settle()
        assertEquals("c1002", h.controller.uiState.value.draftState.slotValue(ally0))
        assertEquals("a guess still", setOf(ally0), h.controller.uiState.value.guessedSlots)
    }

    @Test
    fun `a refresh of the catalog does not wait for a pass of the arts that is in progress`() {
        // Real threads: the session's pass waits on an art the line holds
        val world = heldFaces(2, 2).apply { web.heroCount = 2 }
        val h = Harness(world, newScope(Dispatchers.IO, world), Dispatchers.IO)
        h.controller.start(isTasksBusy = false)
        try {
            awaitUntil("the held art asked for", state = { "paths ${world.web.facePaths}" }) { facePath(0, "c1002") in world.web.facePaths }

            // The catalog is asked for again meanwhile: it comes in at once, not once the pass is over
            h.controller.refreshCatalog()
            awaitUntil("the refresh done", state = { "syncing=${h.controller.uiState.value.catalogSyncing}" }) { !h.controller.uiState.value.catalogSyncing }
            assertEquals(2, h.controller.uiState.value.heroes.size)
            assertFalse("the pass of the session is still waiting where it was", h.controller.uiState.value.faceArtsReady)
        } finally {
            latchOf(world, 2).countDown()
            h.controller.stop()
            awaitUntil("the stop to finish") { !h.controller.isActive }
        }
    }
}
