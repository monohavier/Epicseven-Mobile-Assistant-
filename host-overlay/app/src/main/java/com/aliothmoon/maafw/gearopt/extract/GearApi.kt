package com.aliothmoon.maafw.gearopt.extract

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonPrimitive
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.URI
import java.net.URISyntaxException
import java.net.URL
import java.util.concurrent.atomic.AtomicBoolean

/** v0.3.14. What the decode server said of a request it refused, in EAB's own words: `limit`, `server`, `setup`,
 *  `register_limit`. */
class GearApiException(val code: String) : Exception(code)

/** One HTTP exchange. The app's goes over `HttpURLConnection`; the tests' is that too, against their own server. */
interface GearHttp {
    class Reply(val status: Int, val headers: Map<String, String>, val body: ByteArray)

    /** [IOException] when the server cannot be reached or answers with more than [limit] bytes. The header names of the
     *  reply are in lower case. [abandoned], when given, is asked while the answer is waited for; true ends the wait at
     *  once (v0.3.16: a course cancelled while its request was out). */
    fun request(method: String, url: String, headers: Map<String, String>, body: ByteArray?, timeoutMillis: Int, limit: Int,
                abandoned: (() -> Boolean)? = null): Reply
}

class UrlConnectionGearHttp : GearHttp {
    override fun request(method: String, url: String, headers: Map<String, String>, body: ByteArray?, timeoutMillis: Int, limit: Int,
                         abandoned: (() -> Boolean)?): GearHttp.Reply {
        val connection = URL(url).openConnection() as HttpURLConnection
        // v0.3.16: a request whose course was cancelled is dropped from beside. HttpURLConnection's blocked read knows
        // no interrupt — only disconnect() from another thread; both sides' disconnect() take the same turn
        val turn = Any()
        fun drop() = synchronized(turn) { connection.disconnect() }
        var watcher: RequestWatcher? = null
        try {
            watcher = abandoned?.let { RequestWatcher(it) { drop() } }
            connection.requestMethod = method
            connection.instanceFollowRedirects = false                       // a redirect is an answer, not a way to go
            connection.connectTimeout = timeoutMillis
            connection.readTimeout = timeoutMillis
            for ((name, value) in headers) connection.setRequestProperty(name, value)
            if (body != null) {
                connection.doOutput = true
                connection.setFixedLengthStreamingMode(body.size)
                connection.outputStream.use { it.write(body) }
            }
            val status = connection.responseCode
            val replyHeaders = connection.headerFields.entries.filter { it.key != null }
                .associate { (name, values) -> name.lowercase() to values.first() }
            val stream = try { connection.inputStream } catch (e: IOException) { connection.errorStream }
            val raw = stream?.use { it.readAtMost(limit + 1) } ?: ByteArray(0)
            if (raw.size > limit) throw IOException("response too large")
            return GearHttp.Reply(status, replyHeaders, raw)
        } finally {
            watcher?.stop()
            drop()
        }
    }

    /** No more than [max] bytes, and one more when there are more — enough to know it was too many. */
    private fun InputStream.readAtMost(max: Int): ByteArray {
        val out = ByteArrayOutputStream()
        val buffer = ByteArray(8192)
        while (out.size() < max) {
            val wanted = minOf(buffer.size, max - out.size())
            val read = read(buffer, 0, wanted)
            if (read < 0) break
            out.write(buffer, 0, read)
        }
        return out.toByteArray()
    }
}

/** v0.3.16. Asks [abandoned] every [WATCH_MILLIS] while the request waits and [giveUp]s the request each time it says so
 *  — not once: taken before the connection exists, a drop is for nothing. A daemon thread that lives exactly as long
 *  as the request: [stop]ped by the request's own end. Nothing it does may throw: an exception of a daemon thread
 *  would end the app. */
internal class RequestWatcher(private val abandoned: () -> Boolean, private val giveUp: () -> Unit) {
    private val stopped = AtomicBoolean()
    private val thread = Thread({
        try {
            while (!stopped.get()) {
                Thread.sleep(WATCH_MILLIS)
                if (runCatching { abandoned() }.getOrDefault(false)) runCatching { giveUp() }
            }
        } catch (over: InterruptedException) {
            // stopped while it slept
        }
    }, "gear-http-abandon").apply {
        isDaemon = true
        start()
    }

    fun stop() {
        stopped.set(true)
        thread.interrupt()
    }

    private companion object {
        const val WATCH_MILLIS = 100L
    }
}


/** What `GET /v1/catalog` came back with: the status, the ETag it named, and the body when there was one. */
class CatalogFetch(val status: Int, val etag: String?, val raw: ByteArray?)

/** v0.3.14. The decode server's four calls as EAB's client makes them (설계 §9.4), with its timeouts and its size
 *  limits. HTTPS is required; `http://127.0.0.1` and `http://localhost` alone are spoken to over HTTP, for the tests'
 *  server and nothing else. */
class GearApi(baseUrl: String = DEFAULT_BASE_URL, private val http: GearHttp = UrlConnectionGearHttp()) {
    companion object {
        const val DEFAULT_BASE_URL = "https://gear.dpadpa.com"
        const val CHALLENGE_TIMEOUT = 12_000
        const val REGISTER_TIMEOUT = 15_000
        const val GEAR_TIMEOUT = 30_000
        const val CATALOG_TIMEOUT = 8_000
        const val CHALLENGE_LIMIT = 4096
        const val REGISTER_LIMIT = 4096
        const val CATALOG_LIMIT = 2 * 1024 * 1024
        const val GEAR_LIMIT = 8 * 1024 * 1024
        private val LOOPBACK = setOf("127.0.0.1", "localhost")

        /** The base URL without its trailing slash and with nothing but a scheme, a host and a port: [IllegalArgumentException]
         *  for anything else, for a path, a query or a fragment (the signature covers the path), and for HTTP anywhere
         *  but the loopback. */
        fun checkedBaseUrl(text: String): String {
            val uri = try { URI(text.trim()) } catch (e: URISyntaxException) { throw IllegalArgumentException("invalid API URL") }
            val scheme = uri.scheme?.lowercase()
            val host = uri.host
            if (scheme == null || host == null || uri.userInfo != null) throw IllegalArgumentException("invalid API URL")
            val https = scheme == "https"
            val loopback = scheme == "http" && host.lowercase() in LOOPBACK
            if (!https && !loopback) throw IllegalArgumentException("HTTPS required for gear API")
            if (uri.rawQuery != null || uri.rawFragment != null || (uri.path.isNotEmpty() && uri.path != "/")) throw IllegalArgumentException("invalid API URL")
            val port = when {
                uri.port != -1 -> uri.port
                https -> 443
                else -> 80
            }
            val default = if (https) port == 443 else port == 80
            return "$scheme://${host.lowercase()}" + if (default) "" else ":$port"
        }
    }

    private val json = Json { ignoreUnknownKeys = true }
    private val base = checkedBaseUrl(baseUrl)

    /** The challenge as it came: the fields may be of the wrong kind, and then the solver refuses them (EAB says `setup`). */
    class Challenge(val token: String?, val seed: String?, val difficulty: Int?)

    private fun GearHttp.Reply.objectBody(): JsonObject? =
        (runCatching { json.parseToJsonElement(body.decodeToString()) }.getOrNull() as? JsonObject)

    private fun JsonObject.text(key: String): String? = (this[key] as? JsonPrimitive)?.takeIf { it.isString }?.jsonPrimitive?.content

    private fun JsonObject.whole(key: String): Int? = (this[key] as? JsonPrimitive)?.takeIf { !it.isString }?.intOrNull

    /** `GET /v1/challenge`. A network failure, a body that is not JSON or lacks a field, or any status but 200 is
     *  `server`; 429 is `limit`. */
    fun challenge(abandoned: (() -> Boolean)? = null): Challenge {
        val reply = ask { http.request("GET", "$base/v1/challenge", emptyMap(), null, CHALLENGE_TIMEOUT, CHALLENGE_LIMIT, abandoned) }
        if (reply.status == 429) throw GearApiException("limit")
        if (reply.status != 200) throw GearApiException("server")
        val doc = reply.objectBody() ?: throw GearApiException("server")
        if (!doc.containsKey("token") || !doc.containsKey("seed") || !doc.containsKey("difficulty")) throw GearApiException("server")
        return Challenge(doc.text("token"), doc.text("seed"), doc.whole("difficulty"))
    }

    /** `POST /v1/register` with EAB's JSON. The status is the caller's to read. */
    fun register(body: ByteArray, abandoned: (() -> Boolean)? = null): GearHttp.Reply =
        ask { http.request("POST", "$base/v1/register", mapOf("Content-Type" to "application/json"), body, REGISTER_TIMEOUT, REGISTER_LIMIT, abandoned) }

    /** `POST /v1/gear` with the signed headers and the EAB1 body. The status is the caller's to read. */
    fun postGear(headers: Map<String, String>, body: ByteArray, abandoned: (() -> Boolean)? = null): GearHttp.Reply =
        ask { http.request("POST", "$base/v1/gear", headers, body, GEAR_TIMEOUT, GEAR_LIMIT, abandoned) }

    /** `GET /v1/catalog`, with the ETag of what is kept. A 304 has no body. */
    fun fetchCatalog(etag: String?, abandoned: (() -> Boolean)? = null): CatalogFetch {
        val headers = if (etag == null) emptyMap() else mapOf("If-None-Match" to etag)
        val reply = ask { http.request("GET", "$base/v1/catalog", headers, null, CATALOG_TIMEOUT, CATALOG_LIMIT, abandoned) }
        return if (reply.status == 304) CatalogFetch(304, reply.headers["etag"] ?: etag, null)
        else CatalogFetch(reply.status, reply.headers["etag"], reply.body)
    }

    private inline fun ask(call: () -> GearHttp.Reply): GearHttp.Reply =
        try { call() } catch (e: IOException) { throw GearApiException("server") }
}
