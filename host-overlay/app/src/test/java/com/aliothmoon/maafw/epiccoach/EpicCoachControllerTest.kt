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
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runTest
import okhttp3.Dispatcher
import okhttp3.MediaType.Companion.toMediaType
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
import org.junit.Assert.fail
import org.junit.Test
import java.io.File
import java.util.Collections
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import kotlin.math.cos
import kotlin.math.sin

@OptIn(ExperimentalCoroutinesApi::class)
class EpicCoachControllerTest {

    private companion object {
        const val GAME = "com.stove.epic7.google"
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

        override fun iconFile(code: String): File = File("/tmp/fake-$code.png")

        val faces = HashMap<String, ByteArray>()
        override fun readFaceBytes(code: String): ByteArray? = faces[code]
        override fun writeFaceBytes(code: String, bytes: ByteArray) {
            faces[code] = bytes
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
    private class FakeWeb(inline: Boolean = true) {
        val recommendCalls = AtomicInteger()
        val winProbCalls = AtomicInteger()
        val meCalls = AtomicInteger()
        val iconCalls = AtomicInteger()

        /** The bodies of the recommend requests, in order. */
        val recommendBodies = CopyOnWriteArrayList<String>()

        /** Requests for the face arts, however answered. */
        val faceCalls = AtomicInteger()

        /** How many more requests for this path are answered with a service error before it is answered properly. */
        val failFirst = ConcurrentHashMap<String, AtomicInteger>()
        @Volatile var heroCount = 0
        @Volatile var iconBytes: ByteArray = byteArrayOf(1)
        @Volatile var onRecommend: (callIndex: Int) -> Unit = {}
        @Volatile var onIcon: (callIndex: Int) -> Unit = {}

        /** When on, the site vouches for whatever token it is shown, and answers a mail login with one. */
        @Volatile var acceptsLogin: Boolean = false

        val client: OkHttpClient = OkHttpClient.Builder()
            .apply { if (inline) dispatcher(Dispatcher(InlineExecutor())) }
            .addInterceptor { chain -> answer(chain.request()) }
            .build()

        private fun ok(req: Request, media: String, body: ByteArray): Response = Response.Builder()
            .request(req)
            .protocol(Protocol.HTTP_1_1)
            .code(200)
            .message("ok")
            .body(body.toResponseBody(media.toMediaType()))
            .build()

        private fun answer(req: Request): Response {
            val path = req.url.encodedPath
            if (path.contains("/assets/face/")) faceCalls.incrementAndGet()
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

        /** Set, and the cards are matched only when the test lets it run: a matcher that takes time. */
        var cardMatchDispatcher: HeldDispatcher? = null
        var onCaptureCall: (suspend () -> Unit)? = null
        var onBoundedCall: (suspend (String) -> Unit)? = null

        /** What reached a scope's handler: a test fails when anything does. */
        val uncaught = CopyOnWriteArrayList<Throwable>()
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
                apiClient = EpicCoachApiClient(httpClient = world.web.client),
                store = world.store,
                appScope = appScope,
                ioDispatcher = ioDispatcher,
                nativeDisplayProvider = { world.nativeDisplay },
                // Through the world, so that a test may change what is decoded while the helper runs
                frameDecoder = { bytes -> world.frameDecoder?.invoke(bytes) },
                pooledFrameDecoder = { bytes, pool -> world.pooledDecoder?.invoke(bytes, pool) },
                captureIntervalMs = 600L,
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

        // Each size change is preceded by the display being taken down
        val changes = h.boundedCalls.indices.filter { h.boundedCalls[it] == "setVirtualDisplayResolution" }
        assertEquals(2, changes.size)
        changes.forEach { at -> assertEquals("stopVirtualDisplay", h.boundedCalls[at - 1]) }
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
    private fun TestScope.runningWithScreen(shown: () -> DecodedFrame): Pair<Harness, World> {
        val world = cachedIcons()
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

    @Test
    fun `a card the matcher is not sure of is left to the user, its best candidates offered, and nothing is asked of the site`() = runTest {
        val (h, world) = runningWithFaces { firstPickTaken() }
        // Its best candidates, one of a hero the catalog does not have
        world.cardFaces.answer = { unsure("c1002", "c9999", "c1001") }

        nextTick()
        settle()

        val state = h.controller.uiState.value.draftState
        assertEquals(setOf(ally0), state.unknownPicks)
        assertNull(state.slotValue(ally0))
        assertEquals(listOf("c1002", "c1001"), h.controller.uiState.value.cardSuggestions[ally0])
        assertTrue(h.controller.uiState.value.autoFilledSlots.isEmpty())
        assertEquals("a draft with a pick unknown is not asked about", 0, world.web.recommendCalls.get())

        // The user picks one: the candidates are gone and the draft is worth asking about
        h.controller.setSlotManually(ally0, "c1002")
        assertTrue(h.controller.uiState.value.cardSuggestions.isEmpty())
        assertEquals("c1002", h.controller.uiState.value.draftState.slotValue(ally0))
        settle()
        assertEquals(1, world.web.recommendCalls.get())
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
        assertEquals("the lost one asked for twice, the other once", 3, world.web.faceCalls.get())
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
        var shown = unseen(listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY), List(5) { RowState.EMPTY })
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

        // The user registers the screen; its columns are found as they are on it and persisted
        world.frameDecoder = { shown }
        h.controller.registerDraftScreen()
        testScheduler.runCurrent()
        assertEquals(1, h.controller.uiState.value.screenTemplates)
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

        // Clearing forgets both the screens and the learned columns
        h.controller.clearDraftScreens()
        testScheduler.runCurrent()
        assertTrue(world.store.registeredColumns.isEmpty())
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
}
