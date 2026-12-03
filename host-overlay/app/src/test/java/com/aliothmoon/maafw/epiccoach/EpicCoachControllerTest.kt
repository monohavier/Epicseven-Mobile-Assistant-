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
        var densityChangeHandled = true
        var nativeDisplay = DisplayConfigSpec(2400, 1080, 420)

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
                nativeDisplayProvider = { world.nativeDisplay },
                // Through the world, so that a test may change what is decoded while the helper runs
                frameDecoder = { bytes -> world.frameDecoder?.invoke(bytes) },
                pooledFrameDecoder = { bytes, pool -> world.pooledDecoder?.invoke(bytes, pool) },
                captureIntervalMs = 600L,
                runnerState = runnerState,
                densityChangeHandled = { world.densityChangeHandled },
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
}
