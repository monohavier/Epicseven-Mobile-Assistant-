package com.aliothmoon.maafw.epiccoach

import com.aliothmoon.maafw.RemoteService
import com.aliothmoon.maafw.privileged.PrivilegedServicePort
import com.aliothmoon.maafw.privileged.ServiceConnectResult
import com.aliothmoon.maafw.runner.DisplayResolution
import io.mockk.coEvery
import io.mockk.every
import io.mockk.mockk
import io.mockk.verify
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runTest
import okhttp3.Interceptor
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Protocol
import okhttp3.Response
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

@OptIn(ExperimentalCoroutinesApi::class)
class EpicCoachControllerTest {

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

    private fun buildFixture(
        scope: TestScope,
        startDisplayResult: Int = 7,
        recommendCounter: IntArray = intArrayOf(0),
        winProbCounter: IntArray = intArrayOf(0),
    ): Triple<EpicCoachController, RemoteService, FakeStore> {
        val service = mockk<RemoteService>(relaxed = true)
        every { service.setVirtualDisplayMode(any()) } returns true
        every { service.startVirtualDisplay() } returns startDisplayResult
        every { service.captureFrameJpeg(any()) } returns null
        every { service.isPackageInstalled(any()) } returns false

        val servicePort = mockk<PrivilegedServicePort>(relaxed = true)
        coEvery { servicePort.connect() } returns ServiceConnectResult.Connected
        every { servicePort.serviceOrNull() } returns service
        coEvery { servicePort.callOrRestart<Any?>(any(), any(), any(), any()) } answers {
            val block = arg<(RemoteService) -> Any?>(3)
            block(service)
        }

        val http = OkHttpClient.Builder()
            .addInterceptor(Interceptor { chain ->
                val url = chain.request().url.encodedPath
                val body = when {
                    url.endsWith("/api/bootstrap") -> """{"heroCount":0,"heroes":[],"available_models":[{"key":"free","label":"Standard","available":true}],"effective_tier":"guest"}"""
                    url.endsWith("/api/recommend") -> {
                        recommendCounter[0] += 1
                        """{"results":[{"code":"c1144","score":0.91,"name_ko":"아비게일"}]}"""
                    }
                    url.endsWith("/api/draft/win-probability") -> {
                        winProbCounter[0] += 1
                        """{"available":true,"estimated_win_probability":0.58,"opponent_win_probability":0.42,"confidence":"high"}"""
                    }
                    else -> """{}"""
                }
                Response.Builder()
                    .request(chain.request())
                    .protocol(Protocol.HTTP_1_1)
                    .code(200)
                    .message("ok")
                    .body(body.toResponseBody("application/json".toMediaType()))
                    .build()
            })
            .build()

        val store = FakeStore()
        val api = EpicCoachApiClient(httpClient = http)
        val controller = EpicCoachController(
            servicePort = servicePort,
            apiClient = api,
            store = store,
            appScope = scope,
            ioDispatcher = StandardTestDispatcher(scope.testScheduler),
            nativeDisplayProvider = { DisplayConfigSpec(2400, 1080, 420) },
            frameDecoder = { null },
            captureIntervalMs = 600L,
        )
        return Triple(controller, service, store)
    }

    @Test
    fun `start rejects when tasks tab runner is busy without touching virtual display`() = runTest {
        val (controller, service, _) = buildFixture(this)
        controller.start(isTasksBusy = true)
        advanceUntilIdle()

        assertFalse(controller.uiState.value.running)
        assertNull(controller.uiState.value.activeResolution)
        assertNotNull(controller.uiState.value.errorMessage)
        verify(exactly = 0) { service.setVirtualDisplayResolution(any(), any(), any()) }
    }

    @Test
    fun `start switches virtual display to landscape native resolution and stop restores 720p`() = runTest {
        val (controller, service, _) = buildFixture(this)
        controller.start(isTasksBusy = false)
        // Advance enough to run start() coroutine without looping forever
        testScheduler.runCurrent()

        assertTrue(controller.uiState.value.running)
        assertEquals(DisplayResolution(2400, 1080), controller.uiState.value.activeResolution)
        verify(exactly = 1) { service.setVirtualDisplayResolution(2400, 1080, 420) }
        verify(exactly = 1) { service.startVirtualDisplay() }

        controller.stop()
        advanceUntilIdle()

        assertFalse(controller.uiState.value.running)
        assertNull(controller.uiState.value.activeResolution)
        verify(exactly = 1) { service.setVirtualDisplayResolution(1280, 720, 240) }
    }

    @Test
    fun `failed startVirtualDisplay rolls back virtual display resolution to 720p`() = runTest {
        val (controller, service, _) = buildFixture(this, startDisplayResult = -1)
        controller.start(isTasksBusy = false)
        advanceUntilIdle()

        assertFalse(controller.uiState.value.running)
        assertNull(controller.uiState.value.activeResolution)
        verify(exactly = 1) { service.setVirtualDisplayResolution(2400, 1080, 420) }
        verify(exactly = 1) { service.setVirtualDisplayResolution(1280, 720, 240) }
    }

    @Test
    fun `manual slot edit locks slot, requests recommendation once per unique signature, and fetches win probability when complete`() = runTest {
        val recCalls = intArrayOf(0)
        val wpCalls = intArrayOf(0)
        val (controller, _, _) = buildFixture(this, recommendCounter = recCalls, winProbCounter = wpCalls)

        val slot = SlotRef(DraftSlotKind.ALLY_PICK, 0)
        controller.setSlotManually(slot, "c1001")
        advanceUntilIdle()
        assertEquals("c1001", controller.uiState.value.draftState.slotValue(slot))
        assertTrue(slot in controller.uiState.value.draftState.lockedSlots)
        assertEquals(1, recCalls[0])
        assertEquals(1, controller.uiState.value.recommendations.size)

        // Setting the exact same value again does NOT re-call /api/recommend
        controller.setSlotManually(slot, "c1001")
        advanceUntilIdle()
        assertEquals(1, recCalls[0])

        // Complete the full draft (2+2 prebans, 5+5 picks, 2 final bans) -> triggers win-probability
        controller.setSlotManually(SlotRef(DraftSlotKind.ALLY_PREBAN, 0), "b1")
        controller.setSlotManually(SlotRef(DraftSlotKind.ALLY_PREBAN, 1), "b2")
        controller.setSlotManually(SlotRef(DraftSlotKind.ENEMY_PREBAN, 0), "b3")
        controller.setSlotManually(SlotRef(DraftSlotKind.ENEMY_PREBAN, 1), "b4")
        listOf("c1002", "c1003", "c1004", "c1005").forEachIndexed { i, code ->
            controller.setSlotManually(SlotRef(DraftSlotKind.ALLY_PICK, i + 1), code)
        }
        listOf("e1", "e2", "e3", "e4", "e5").forEachIndexed { i, code ->
            controller.setSlotManually(SlotRef(DraftSlotKind.ENEMY_PICK, i), code)
        }
        controller.setSlotManually(SlotRef(DraftSlotKind.ALLY_FINAL_BAN, 0), "e1")
        controller.setSlotManually(SlotRef(DraftSlotKind.ENEMY_FINAL_BAN, 0), "c1001")
        advanceUntilIdle()

        assertTrue(wpCalls[0] >= 1)
        assertEquals(0.58f, controller.uiState.value.winProbability?.normalizedAllyProbability ?: 0f, 0.001f)
    }
}
