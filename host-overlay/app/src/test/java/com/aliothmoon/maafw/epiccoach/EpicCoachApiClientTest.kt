package com.aliothmoon.maafw.epiccoach

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.withTimeout
import okhttp3.Interceptor
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Protocol
import okhttp3.Request
import okhttp3.Response
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.Closeable
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.time.Instant
import kotlin.system.measureTimeMillis

class EpicCoachApiClientTest {

    private fun fakeClient(
        clockMs: () -> Long = { 1_700_000_000_000L },
        handler: (Request) -> Pair<Int, String>,
    ): EpicCoachApiClient {
        val http = OkHttpClient.Builder()
            .addInterceptor(Interceptor { chain ->
                val req = chain.request()
                val (code, body) = handler(req)
                Response.Builder()
                    .request(req)
                    .protocol(Protocol.HTTP_1_1)
                    .code(code)
                    .message("mock")
                    .body(body.toResponseBody("application/json".toMediaType()))
                    .build()
            })
            .build()
        return EpicCoachApiClient(httpClient = http, baseUrl = "https://epic7coach.com", clockMs = clockMs)
    }

    private fun bytesClient(bytes: ByteArray): EpicCoachApiClient {
        val http = OkHttpClient.Builder()
            .addInterceptor { chain ->
                Response.Builder()
                    .request(chain.request())
                    .protocol(Protocol.HTTP_1_1)
                    .code(200)
                    .message("ok")
                    .body(bytes.toResponseBody("image/png".toMediaType()))
                    .build()
            }
            .build()
        return EpicCoachApiClient(httpClient = http, baseUrl = "https://epic7coach.com")
    }

    @Test
    fun `fetchBootstrap sends bearer token when provided and parses heroes, models, and quota`() = runTest {
        var seenAuth: String? = null
        var seenTrace: String? = null
        val client = fakeClient { req ->
            seenAuth = req.header("Authorization")
            seenTrace = req.header("X-E7-Client-Trace-ID")
            200 to """
                {
                  "heroCount": 1,
                  "heroes": [{"code":"c1144","name":"Abigail","name_ko":"아비게일","star":5,"role":"warrior","attribute":"fire","icon":"/images/c1144_s.png"}],
                  "available_models": [{"key":"free","label":"Standard","available":true}],
                  "recommend_quota": {"daily_limit":3,"used_today":1,"remaining_today":2,"is_limited":false},
                  "effective_tier": "supporter_plus"
                }
            """.trimIndent()
        }

        val res = client.fetchBootstrap(token = "tok_abc")
        assertTrue(res is ApiResult.Success)
        val data = (res as ApiResult.Success).data
        assertEquals("Bearer tok_abc", seenAuth)
        assertTrue(!seenTrace.isNullOrBlank())
        assertEquals(1, data.heroes.size)
        assertEquals("아비게일", data.heroes[0].nameKo)
        assertEquals("supporter_plus", data.effectiveTier)
        assertEquals(2, data.recommendQuota?.remainingToday)
    }

    @Test
    fun `fetchBootstrap omits Authorization header for anonymous guest`() = runTest {
        var seenAuth: String? = "unexpected"
        val client = fakeClient { req ->
            seenAuth = req.header("Authorization")
            200 to """{"heroCount":0,"heroes":[],"available_models":[],"effective_tier":"guest"}"""
        }
        val res = client.fetchBootstrap(token = null)
        assertTrue("$res", res is ApiResult.Success)
        assertNull(seenAuth)
    }

    @Test
    fun `a hero with no rarity still synces, and so does any null where the app has a default`() = runTest {
        // What the site sent on 2026-12-04: two entries of its catalog have no rarity
        val client = fakeClient {
            200 to """
                {
                  "heroCount": 3,
                  "heroes": [
                    {"code":"c1144","name":"Abigail","star":5,"role":"warrior"},
                    {"code":"m0063","name":"Mighty Scout","star":null,"role":"assassin"},
                    {"code":"m0171","name":"Wild Angara","star":null,"name_ko":null,"icon":null}
                  ],
                  "available_models": [{"key":"free","label":null,"group":null,"available":null,"elite":null}],
                  "recommend_quota": {"feature_key":"recommend","daily_limit":null,"used_today":null,"is_limited":null,"quota_mode":null},
                  "effective_tier": null,
                  "can_use_all_models": null
                }
            """.trimIndent()
        }

        val res = client.fetchBootstrap(null)
        assertTrue("$res", res is ApiResult.Success)
        val data = (res as ApiResult.Success).data
        assertEquals(listOf("c1144", "m0063", "m0171"), data.heroes.map { it.code })
        assertNull("no rarity is no rarity, not five stars", data.heroes[1].star)
        assertEquals("", data.heroes[2].icon)
        assertEquals(listOf("free"), data.availableModels.map { it.key })
        assertEquals("free", data.availableModels[0].displayLabel)
        assertTrue(data.availableModels[0].available)
        assertEquals(0, data.recommendQuota?.usedToday)
        assertEquals("guest", data.effectiveTier)
    }

    @Test
    fun `an entry of the catalog that does not read is left out, and the rest of the catalog still comes`() = runTest {
        val client = fakeClient {
            200 to """
                {
                  "heroCount": 5,
                  "heroes": [
                    {"code":"c1144","name":"Abigail"},
                    {"code":null,"name":"No code"},
                    {"name":"No code at all"},
                    {"code":"c0001","star":"five"},
                    {"code":"c2016","name":"Abyssal Yufine"}
                  ],
                  "available_models": [{"key":"free"},{"label":"No key"},{"key":"premium","elite":"yes"}]
                }
            """.trimIndent()
        }

        val res = client.fetchBootstrap(null)
        assertTrue("$res", res is ApiResult.Success)
        val data = (res as ApiResult.Success).data
        assertEquals(listOf("c1144", "c2016"), data.heroes.map { it.code })
        assertEquals(listOf("free"), data.availableModels.map { it.key })
    }

    @Test
    fun `a catalog in which nothing reads is an answer the app does not understand, not an empty one`() = runTest {
        val nothingReads = fakeClient { 200 to """{"heroCount":2,"heroes":[{"nope":1},{"nope":2}]}""" }
        val first = nothingReads.fetchBootstrap(null)
        assertTrue("$first", first is ApiResult.Failure)
        assertTrue((first as ApiResult.Failure).message.contains("응답 형식 오류"))

        val notAList = fakeClient { 200 to """{"heroCount":2,"heroes":{"code":"c1144"}}""" }
        assertTrue(notAList.fetchBootstrap(null) is ApiResult.Failure)

        // No list at all is a catalog with nothing in it: another thing, and it reads
        val none = fakeClient { 200 to """{"heroCount":0,"heroes":null,"available_models":[],"effective_tier":"guest"}""" }
        assertTrue(none.fetchBootstrap(null) is ApiResult.Success)
    }

    @Test
    fun `401 response maps to AuthExpired without retry`() = runTest {
        var calls = 0
        val client = fakeClient {
            calls += 1
            401 to """{"detail":"Session expired"}"""
        }
        val res = client.recommend(
            token = "expired_tok",
            request = DraftRequestBuilder.buildRecommendRequest(DraftState()),
        )
        assertTrue(res is ApiResult.AuthExpired)
        assertEquals(1, calls)
    }

    @Test
    fun `403 with blocked_until sets client cooldown and short-circuits recommend until expiry`() = runTest {
        var now = 1_700_000_000_000L
        val blockedUntilIso = Instant.ofEpochMilli(now + 60_000L).toString()
        var calls = 0
        val client = fakeClient(clockMs = { now }) {
            calls += 1
            if (calls == 1) {
                403 to """{"detail":"Temporarily blocked","blocked_until":"$blockedUntilIso"}"""
            } else {
                200 to """{"results":[{"code":"c1144","score":0.82}]}"""
            }
        }
        val req = DraftRequestBuilder.buildRecommendRequest(DraftState())

        val first = client.recommend(token = null, request = req)
        assertTrue(first is ApiResult.RateLimited)
        assertEquals(1, calls)

        // Still inside cooldown window -> must NOT hit network
        now += 10_000L
        val second = client.recommend(token = null, request = req)
        assertTrue(second is ApiResult.RateLimited)
        assertEquals(1, calls)

        // Past cooldown window -> network call succeeds
        now += 60_000L
        val third = client.recommend(token = null, request = req)
        assertTrue(third is ApiResult.Success)
        assertEquals(2, calls)
        assertEquals("c1144", (third as ApiResult.Success).data.results[0].code)
    }

    @Test
    fun `downloads larger than the cap are rejected instead of being read into memory`() = runTest {
        val client = bytesClient(ByteArray(2 * 1024 * 1024) { 7 })

        assertNull(client.downloadBytes("/images/c1144_s.png"))
    }

    @Test
    fun `a file that comes back with nothing in it is had as nothing`() = runTest {
        // A place that answers with an empty body gave no file: nothing is kept of it, and it does not count as given
        assertNull(bytesClient(ByteArray(0)).downloadBytes("/images/c1144_s.png"))
    }

    @Test
    fun `a small icon is returned whole`() = runTest {
        val icon = ByteArray(4096) { (it % 251).toByte() }

        assertTrue(icon.contentEquals(bytesClient(icon).downloadBytes("/images/c1144_s.png")))
    }

    /** Accepts TCP connections and then says nothing at all: a server that hangs. */
    private class SilentServer : Closeable {
        private val server = ServerSocket(0, 16, InetAddress.getByName("127.0.0.1"))
        private val held = java.util.concurrent.CopyOnWriteArrayList<Socket>()
        private val acceptor = Thread({
            while (!server.isClosed) {
                runCatching { server.accept() }.getOrNull()?.let(held::add)
            }
        }, "silent-server").apply { isDaemon = true; start() }

        val baseUrl: String get() = "http://127.0.0.1:${server.localPort}"

        override fun close() {
            server.close()
            held.forEach { runCatching { it.close() } }
        }
    }

    @Test
    fun `a server that never answers fails within the call timeout`() {
        SilentServer().use { server ->
            val client = EpicCoachApiClient(
                httpClient = OkHttpClient(),
                baseUrl = server.baseUrl,
                timeouts = ApiTimeouts(defaultSeconds = 1, recommendSeconds = 1, downloadSeconds = 1),
            )
            lateinit var res: ApiResult<BootstrapResponse>
            val elapsed = measureTimeMillis { res = runBlocking { client.fetchBootstrap(null) } }

            assertTrue(res is ApiResult.Failure)
            assertTrue("took ${elapsed}ms", elapsed < 5_000)
        }
    }

    @Test
    fun `a download there are other places for is given up long before the whole time limit is over`() {
        SilentServer().use { server ->
            // The whole limit is 20 s; a face art that does not come in a second is asked of the next place
            val client = EpicCoachApiClient(
                httpClient = OkHttpClient(),
                baseUrl = server.baseUrl,
                timeouts = ApiTimeouts(downloadSeconds = 20, quickDownloadSeconds = 1),
            )
            var bytes: ByteArray? = null
            val elapsed = measureTimeMillis { bytes = runBlocking { client.downloadBytes("/face.png", patient = false) } }

            assertNull(bytes)
            assertTrue("took ${elapsed}ms", elapsed < 5_000)
        }
    }

    @Test
    fun `cancelling the caller cancels the HTTP call instead of leaving a thread blocked`() = runBlocking {
        SilentServer().use { server ->
            val client = EpicCoachApiClient(
                httpClient = OkHttpClient(),
                baseUrl = server.baseUrl,
                timeouts = ApiTimeouts(defaultSeconds = 30, recommendSeconds = 30, downloadSeconds = 30),
            )
            val job = launch(Dispatchers.IO) { client.fetchBootstrap(null) }
            delay(300)
            withTimeout(3_000) { job.cancelAndJoin() }
        }
    }
}
