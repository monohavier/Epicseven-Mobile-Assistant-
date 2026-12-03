package com.aliothmoon.maafw.epiccoach

import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.time.Instant
import java.util.UUID
import java.util.concurrent.atomic.AtomicLong

sealed interface ApiResult<out T> {
    data class Success<T>(val data: T) : ApiResult<T>
    data class AuthExpired(val message: String) : ApiResult<Nothing>
    data class RateLimited(val message: String, val blockedUntilMs: Long?) : ApiResult<Nothing>
    data class Failure(val statusCode: Int, val message: String) : ApiResult<Nothing>
}

@Serializable
private data class ErrorEnvelope(
    val detail: String? = null,
    val message: String? = null,
    val error: String? = null,
    val blocked_until: String? = null,
)

class EpicCoachApiClient(
    private val httpClient: OkHttpClient,
    private val baseUrl: String = DEFAULT_BASE_URL,
    private val clockMs: () -> Long = { System.currentTimeMillis() },
) {
    private val json = Json {
        ignoreUnknownKeys = true
        encodeDefaults = true
        isLenient = true
    }

    private val recommendBlockedUntilMs = AtomicLong(0L)

    fun fetchBootstrap(token: String?): ApiResult<BootstrapResponse> =
        getJson("/api/bootstrap", token) { body -> json.decodeFromString<BootstrapResponse>(body) }

    fun fetchMe(token: String): ApiResult<UserProfileResponse> =
        getJson("/api/me", token) { body -> json.decodeFromString<UserProfileResponse>(body) }

    fun loginWithEmail(email: String, password: String): ApiResult<EmailLoginResponse> =
        postJson(
            path = "/api/auth/email/login",
            token = null,
            payload = json.encodeToString(EmailLoginRequest(email.trim(), password)),
        ) { body -> json.decodeFromString<EmailLoginResponse>(body) }

    fun recommend(token: String?, request: RecommendRequest): ApiResult<RecommendResponse> {
        val now = clockMs()
        val blockedUntil = recommendBlockedUntilMs.get()
        if (blockedUntil > now) {
            return ApiResult.RateLimited(
                message = "요청이 일시적으로 제한되어 있습니다. 잠시 후 다시 시도해 주세요.",
                blockedUntilMs = blockedUntil,
            )
        }
        val result = postJson(
            path = "/api/recommend",
            token = token,
            payload = json.encodeToString(request),
            trackRecommendCooldown = true,
        ) { body -> json.decodeFromString<RecommendResponse>(body) }
        return result
    }

    fun winProbability(token: String?, request: WinProbabilityRequest): ApiResult<WinProbabilityResponse> =
        postJson(
            path = "/api/draft/win-probability",
            token = token,
            payload = json.encodeToString(request),
        ) { body -> json.decodeFromString<WinProbabilityResponse>(body) }

    fun downloadBytes(pathOrUrl: String): ByteArray? {
        val url = if (pathOrUrl.startsWith("http://") || pathOrUrl.startsWith("https://")) {
            pathOrUrl
        } else {
            val clean = if (pathOrUrl.startsWith("/")) pathOrUrl else "/$pathOrUrl"
            "${baseUrl.trimEnd('/')}$clean"
        }
        val request = Request.Builder()
            .url(url)
            .get()
            .build()
        return runCatching {
            httpClient.newCall(request).execute().use { resp ->
                if (!resp.isSuccessful) null else resp.body.bytes()
            }
        }.getOrNull()
    }

    private fun <T> getJson(path: String, token: String?, decode: (String) -> T): ApiResult<T> {
        val req = buildRequest(path, token).get().build()
        return executeJson(req, trackRecommendCooldown = false, decode = decode)
    }

    private fun <T> postJson(
        path: String,
        token: String?,
        payload: String,
        trackRecommendCooldown: Boolean = false,
        decode: (String) -> T,
    ): ApiResult<T> {
        val req = buildRequest(path, token)
            .post(payload.toRequestBody(JSON_MEDIA_TYPE))
            .build()
        return executeJson(req, trackRecommendCooldown = trackRecommendCooldown, decode = decode)
    }

    private fun buildRequest(path: String, token: String?): Request.Builder {
        val cleanPath = if (path.startsWith("/")) path else "/$path"
        val builder = Request.Builder()
            .url("${baseUrl.trimEnd('/')}$cleanPath")
            .header("Accept", "application/json")
            .header("X-E7-Client-Trace-ID", "eab-${UUID.randomUUID().toString().take(12)}")
        val cleanToken = token?.trim().orEmpty()
        if (cleanToken.isNotEmpty()) {
            builder.header("Authorization", "Bearer $cleanToken")
        }
        return builder
    }

    private fun <T> executeJson(
        request: Request,
        trackRecommendCooldown: Boolean,
        decode: (String) -> T,
    ): ApiResult<T> {
        return try {
            httpClient.newCall(request).execute().use { response ->
                val rawBody = response.body.string()
                if (response.isSuccessful) {
                    return try {
                        ApiResult.Success(decode(rawBody))
                    } catch (e: Exception) {
                        ApiResult.Failure(response.code, "응답 형식 오류: ${e.message ?: "파싱 실패"}")
                    }
                }
                val parsedError = runCatching { json.decodeFromString<ErrorEnvelope>(rawBody) }.getOrNull()
                val detail = parsedError?.detail?.ifBlank { null }
                    ?: parsedError?.message?.ifBlank { null }
                    ?: parsedError?.error?.ifBlank { null }
                    ?: "HTTP ${response.code}"

                if (response.code == 401) {
                    return ApiResult.AuthExpired("세션이 만료되었습니다. 옵션에서 다시 로그인해 주세요.")
                }

                val blockedUntilMs = parseBlockedUntil(parsedError?.blocked_until, response.header("Retry-After"))
                if (response.code == 429 || (response.code == 403 && blockedUntilMs != null)) {
                    if (trackRecommendCooldown && blockedUntilMs != null) {
                        recommendBlockedUntilMs.updateAndGet { prev -> maxOf(prev, blockedUntilMs) }
                    }
                    return ApiResult.RateLimited(detail, blockedUntilMs)
                }

                ApiResult.Failure(response.code, detail)
            }
        } catch (e: Exception) {
            ApiResult.Failure(0, "네트워크 오류: ${e.message ?: e::class.java.simpleName}")
        }
    }

    private fun parseBlockedUntil(iso: String?, retryAfterHeader: String?): Long? {
        if (!iso.isNullOrBlank()) {
            runCatching { Instant.parse(iso.trim()).toEpochMilli() }.getOrNull()?.let { return it }
        }
        val seconds = retryAfterHeader?.trim()?.toLongOrNull()
        if (seconds != null && seconds > 0) {
            return clockMs() + seconds * 1000L
        }
        return null
    }

    companion object {
        const val DEFAULT_BASE_URL = "https://epic7coach.com"
        private val JSON_MEDIA_TYPE = "application/json; charset=utf-8".toMediaType()
    }
}
