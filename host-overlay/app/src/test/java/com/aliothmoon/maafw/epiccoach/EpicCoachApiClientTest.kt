package com.aliothmoon.maafw.epiccoach

import kotlinx.coroutines.test.runTest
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
import java.time.Instant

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
        assertTrue(res is ApiResult.Success)
        assertNull(seenAuth)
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
}
