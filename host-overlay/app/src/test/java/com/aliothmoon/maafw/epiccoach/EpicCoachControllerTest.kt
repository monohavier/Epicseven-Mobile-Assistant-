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
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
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
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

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
        @Volatile var heroCount = 0
        @Volatile var iconBytes: ByteArray = byteArrayOf(1)
        @Volatile var onRecommend: (callIndex: Int) -> Unit = {}
        @Volatile var onIcon: (callIndex: Int) -> Unit = {}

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
            return when {
                path.endsWith("/api/bootstrap") -> {
                    val heroes = (0 until heroCount).joinToString(",") {
                        """{"code":"c$it","name":"Hero $it","icon":"/images/c${it}_s.png"}"""
                    }
                    val body =
                        """{"heroCount":$heroCount,"heroes":[$heroes],"available_models":[{"key":"free","label":"Standard","available":true},""" +
                            """{"key":"premium","label":"Premium","available":true}],"effective_tier":"guest"}"""
                    ok(req, "application/json", body.toByteArray())
                }

                path.endsWith("/api/recommend") -> {
                    val n = recommendCalls.incrementAndGet()
                    onRecommend(n)
                    ok(req, "application/json", """{"results":[{"code":"c${9000 + n}","score":0.9}]}""".toByteArray())
                }

                path.endsWith("/api/draft/win-probability") -> {
                    winProbCalls.incrementAndGet()
                    ok(
                        req, "application/json",
                        """{"available":true,"estimated_win_probability":0.58,"opponent_win_probability":0.42,"confidence":"high"}""".toByteArray(),
                    )
                }

                path.endsWith("/api/me") -> {
                    meCalls.incrementAndGet()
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

        /** What reached a scope's handler: a test fails when anything does. */
        val uncaught = CopyOnWriteArrayList<Throwable>()
    }

    private class Harness(val world: World, appScope: CoroutineScope, ioDispatcher: CoroutineDispatcher) {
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
            coEvery { servicePort.callOrRestart<Any?>(any(), any(), any(), any()) } answers {
                val name = arg<String>(1)
                boundedCalls += name
                if (name in world.stuckCalls) throw RemoteCallStuckException(name, null)
                arg<(RemoteService) -> Any?>(3)(service)
            }
            controller = EpicCoachController(
                servicePort = servicePort,
                apiClient = EpicCoachApiClient(httpClient = world.web.client),
                store = world.store,
                appScope = appScope,
                ioDispatcher = ioDispatcher,
                nativeDisplayProvider = { DisplayConfigSpec(2400, 1080, 420) },
                frameDecoder = world.frameDecoder ?: { null },
                pooledFrameDecoder = world.pooledDecoder ?: { _, _ -> null },
                captureIntervalMs = 600L,
                runnerState = runnerState,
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
        // "not syncing" also holds in the instant before the refresh starts, so wait for the outcome itself
        awaitUntil("the 24 icons to be indexed", state = {
            "count=${h.controller.uiState.value.indexedHeroCount} syncing=${h.controller.uiState.value.catalogSyncing} " +
                "error=${h.controller.uiState.value.errorMessage} iconCalls=${world.web.iconCalls.get()} " +
                "uncaught=${world.uncaught}"
        }) { h.controller.uiState.value.indexedHeroCount == 24 }

        assertFalse(h.controller.uiState.value.catalogSyncing)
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
}
