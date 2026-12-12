package com.aliothmoon.maafw.epiccoach

import kotlinx.serialization.Serializable
import kotlinx.serialization.SerializationException
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.decodeFromJsonElement
import okhttp3.Call
import okhttp3.Callback
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import java.io.IOException
import java.time.Instant
import java.util.UUID
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicLong
import kotlin.coroutines.resume
import kotlinx.coroutines.suspendCancellableCoroutine
import timber.log.Timber

/** Overall limits per call kind. A call that exceeds its limit ends as a Failure instead of holding a thread. */
data class ApiTimeouts(
    val defaultSeconds: Long = 30,
    /** The site's own client waits 60 s for a recommendation; the model can take that long. */
    val recommendSeconds: Long = 75,
    val downloadSeconds: Long = 20,
    /**
     * For a download there is another place for (a face art): one that does not come in this time is asked of the next
     * place, and of this one again later. Well under a second on a line that reaches the place.
     */
    val quickDownloadSeconds: Long = 8,
)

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

/**
 * Calls to epic7coach.com. Every call is cancellable from its coroutine and bounded by a whole-call timeout (which
 * covers DNS too, where connect and read timeouts do not reach), so a server that goes silent can never keep a
 * thread or a "loading" flag waiting for good.
 */
class EpicCoachApiClient(
    httpClient: OkHttpClient,
    private val baseUrl: String = DEFAULT_BASE_URL,
    private val clockMs: () -> Long = { System.currentTimeMillis() },
    timeouts: ApiTimeouts = ApiTimeouts(),
) {
    /** Derived clients share the host's pools and only add a limit on the whole call. */
    private val defaultClient = httpClient.newBuilder().callTimeout(timeouts.defaultSeconds, TimeUnit.SECONDS).build()
    private val recommendClient = httpClient.newBuilder().callTimeout(timeouts.recommendSeconds, TimeUnit.SECONDS).build()
    private val downloadClient = httpClient.newBuilder().callTimeout(timeouts.downloadSeconds, TimeUnit.SECONDS).build()
    private val quickDownloadClient = httpClient.newBuilder().callTimeout(timeouts.quickDownloadSeconds, TimeUnit.SECONDS).build()

    private val json = Json {
        ignoreUnknownKeys = true
        encodeDefaults = true
        isLenient = true
        // The site's data is not ours to keep in step with: where a field has a default, a null is that default
        coerceInputValues = true
    }

    private val recommendBlockedUntilMs = AtomicLong(0L)

    suspend fun fetchBootstrap(token: String?): ApiResult<BootstrapResponse> =
        getJson("/api/bootstrap", token, ::decodeBootstrap)

    /**
     * The catalog is the site's data and changes without notice: on 2026-12-04 two entries came with no rarity, and
     * the whole catalog stopped syncing. Its lists are read one entry at a time, so that an entry that does not read
     * is left out and the rest still come. A list in which nothing reads is not a list with bad entries but an answer
     * we do not understand, and is reported as such; so is a field that is not the kind we know.
     */
    private fun decodeBootstrap(body: String): BootstrapResponse {
        val root = json.parseToJsonElement(body) as? JsonObject
            ?: throw SerializationException("the catalog is not a JSON object")
        val heroes = root.listAt("heroes")
        val models = root.listAt("available_models")
        val quota = root["recommend_quota"]?.let { element ->
            runCatching { json.decodeFromJsonElement<QuotaInfo>(element) }.getOrNull()
        }
        val base = json.decodeFromJsonElement<BootstrapResponse>(
            JsonObject(root - "heroes" - "available_models" - "recommend_quota"),
        )
        return base.copy(
            heroes = heroes.readEntries<HeroInfo>("heroes"),
            availableModels = models.readEntries<ModelInfo>("available_models"),
            recommendQuota = quota,
        )
    }

    /** The list under [name]: null when the answer has none; something else there is an answer we do not understand. */
    private fun JsonObject.listAt(name: String): JsonArray? = when (val element = this[name]) {
        null, is JsonNull -> null
        is JsonArray -> element
        else -> throw SerializationException("$name is not a list")
    }

    /** Every entry of the list that reads, in order; what does not read is left out and said of in the log. */
    private inline fun <reified T> JsonArray?.readEntries(name: String): List<T> {
        val entries = this ?: return emptyList()
        val read = entries.mapNotNull { element -> runCatching { json.decodeFromJsonElement<T>(element) }.getOrNull() }
        // An empty list is a catalog with nothing in it; a list from which nothing reads is not understood
        if (read.isEmpty() && entries.isNotEmpty()) throw SerializationException("no entry of $name could be read")
        if (read.size < entries.size) {
            Timber.w("EpicCoach: %d of %d entries of %s were left out: they did not read", entries.size - read.size, entries.size, name)
        }
        return read
    }

    suspend fun fetchMe(token: String): ApiResult<UserProfileResponse> =
        getJson("/api/me", token) { body -> json.decodeFromString<UserProfileResponse>(body) }

    suspend fun loginWithEmail(email: String, password: String): ApiResult<EmailLoginResponse> =
        postJson(
            path = "/api/auth/email/login",
            token = null,
            payload = json.encodeToString(EmailLoginRequest(email.trim(), password)),
        ) { body -> json.decodeFromString<EmailLoginResponse>(body) }

    suspend fun recommend(token: String?, request: RecommendRequest): ApiResult<RecommendResponse> {
        val now = clockMs()
        val blockedUntil = recommendBlockedUntilMs.get()
        if (blockedUntil > now) {
            return ApiResult.RateLimited(
                message = "요청이 일시적으로 제한되어 있습니다. 잠시 후 다시 시도해 주세요.",
                blockedUntilMs = blockedUntil,
            )
        }
        return postJson(
            path = "/api/recommend",
            token = token,
            payload = json.encodeToString(request),
            trackRecommendCooldown = true,
            client = recommendClient,
        ) { body -> json.decodeFromString<RecommendResponse>(body) }
    }

    suspend fun winProbability(token: String?, request: WinProbabilityRequest): ApiResult<WinProbabilityResponse> =
        postJson(
            path = "/api/draft/win-probability",
            token = token,
            payload = json.encodeToString(request),
        ) { body -> json.decodeFromString<WinProbabilityResponse>(body) }

    /**
     * The bytes at [pathOrUrl], or null for any failure, for an empty body, or for a body over [MAX_DOWNLOAD_BYTES].
     * Icons are a few KB.
     * Without [patient] the call is given up after [ApiTimeouts.quickDownloadSeconds] instead of the whole download limit:
     * for a file there is another place for.
     */
    suspend fun downloadBytes(pathOrUrl: String, patient: Boolean = true): ByteArray? {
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
        return when (val transport = await(if (patient) downloadClient else quickDownloadClient, request) { response ->
            if (!response.isSuccessful) return@await null
            val source = response.body.source()
            // true once more than the cap is in hand; false at the end of a shorter body, which is then all buffered
            if (source.request(MAX_DOWNLOAD_BYTES + 1)) return@await null
            // Nothing in it is no file: never kept, and among the places of a face art not one that gave it
            source.buffer.clone().readByteArray().takeIf { it.isNotEmpty() }
        }) {
            is Transport.Done -> transport.value
            is Transport.Broken -> null
        }
    }

    private suspend fun <T> getJson(path: String, token: String?, decode: (String) -> T): ApiResult<T> {
        val req = buildRequest(path, token).get().build()
        return executeJson(defaultClient, req, trackRecommendCooldown = false, decode = decode)
    }

    private suspend fun <T> postJson(
        path: String,
        token: String?,
        payload: String,
        trackRecommendCooldown: Boolean = false,
        client: OkHttpClient = defaultClient,
        decode: (String) -> T,
    ): ApiResult<T> {
        val req = buildRequest(path, token)
            .post(payload.toRequestBody(JSON_MEDIA_TYPE))
            .build()
        return executeJson(client, req, trackRecommendCooldown = trackRecommendCooldown, decode = decode)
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

    private suspend fun <T> executeJson(
        client: OkHttpClient,
        request: Request,
        trackRecommendCooldown: Boolean,
        decode: (String) -> T,
    ): ApiResult<T> = when (val transport = await(client, request) { response ->
        parseJson(response, trackRecommendCooldown, decode)
    }) {
        is Transport.Done -> transport.value
        is Transport.Broken -> ApiResult.Failure(0, "네트워크 오류: ${transport.reason}")
    }

    private fun <T> parseJson(response: Response, trackRecommendCooldown: Boolean, decode: (String) -> T): ApiResult<T> {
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

        return ApiResult.Failure(response.code, detail)
    }

    /** What one call came to: an answer, or the reason it never arrived. */
    private sealed interface Transport<out T> {
        data class Done<T>(val value: T) : Transport<T>
        data class Broken(val reason: String) : Transport<Nothing>
    }

    /**
     * Runs [request] asynchronously and suspends until it is answered. Cancelling the caller cancels the HTTP call
     * itself; a call that does not come back is reported as [Transport.Broken] and never as an exception.
     */
    private suspend fun <T> await(client: OkHttpClient, request: Request, answer: (Response) -> T): Transport<T> =
        suspendCancellableCoroutine { continuation ->
            val call = client.newCall(request)
            continuation.invokeOnCancellation { call.cancel() }
            call.enqueue(object : Callback {
                override fun onFailure(call: Call, e: IOException) {
                    if (continuation.isActive) {
                        continuation.resume(Transport.Broken(e.message ?: e::class.java.simpleName))
                    }
                }

                override fun onResponse(call: Call, response: Response) {
                    val transport = try {
                        Transport.Done(response.use(answer))
                    } catch (e: Exception) {
                        Transport.Broken(e.message ?: e::class.java.simpleName)
                    }
                    if (continuation.isActive) continuation.resume(transport)
                }
            })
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
        private const val MAX_DOWNLOAD_BYTES = 1024 * 1024L
        private val JSON_MEDIA_TYPE = "application/json; charset=utf-8".toMediaType()
    }
}
