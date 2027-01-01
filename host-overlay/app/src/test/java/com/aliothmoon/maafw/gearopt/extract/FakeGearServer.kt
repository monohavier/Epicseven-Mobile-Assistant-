package com.aliothmoon.maafw.gearopt.extract

import com.sun.net.httpserver.HttpExchange
import com.sun.net.httpserver.HttpServer
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonPrimitive
import java.net.InetSocketAddress
import java.security.KeyFactory
import java.security.KeyPair
import java.security.KeyPairGenerator
import java.security.MessageDigest
import java.security.Signature
import java.security.spec.ECGenParameterSpec
import java.security.spec.X509EncodedKeySpec
import java.util.Base64
import java.util.concurrent.ConcurrentLinkedQueue
import java.util.concurrent.Executors
import java.util.concurrent.CountDownLatch

/** The decode server as the tests have it. It checks what EAB's server is asked to check — the proof of work, the proof
 *  over the public key, and every gear request's RFC 9421 signature against the key that registered — and answers as
 *  EAB's server answers. Nothing here talks to the real one. */
internal class FakeGearServer : AutoCloseable {
    class Seen(val method: String, val path: String, val headers: Map<String, String>, val body: ByteArray)

    class Decoded(val units: List<List<JsonObject>> = emptyList(), val data: List<JsonObject> = emptyList(),
                  val exclusive: List<JsonObject> = emptyList(), val storageIncluded: Boolean = false) {
        fun json(): JsonObject = JsonObject(mapOf(
            "status" to JsonPrimitive("SUCCESS"),
            "units" to JsonArray(units.map { JsonArray(it) }),
            "data" to JsonArray(data),
            "exclusive" to JsonArray(exclusive),
            "storageIncluded" to JsonPrimitive(storageIncluded),
        ))
    }

    private val server: HttpServer = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
    val baseUrl = "http://127.0.0.1:${server.address.port}"
    val requests = ConcurrentLinkedQueue<Seen>()

    /** The first check that failed on the server's side: asserted empty by every test, so a broken request shows. */
    @Volatile
    var failure: AssertionError? = null

    var challenge: JsonObject = JsonObject(mapOf("token" to JsonPrimitive("a".repeat(32)), "seed" to JsonPrimitive("feedbeef"),
        "difficulty" to JsonPrimitive(6), "expires" to JsonPrimitive(9999999999L)))
    var challengeStatus = 200
    var challengeBody: String? = null
    /** v0.3.15: when set, the first challenge's answer waits on it — so that a test can cancel the course while its
     *  question is out, the way a user's 취소 lands in the middle of a registration. Taken by that first request alone
     *  (v0.3.16): a course begun behind a cancelled one asks its own question and is answered. */
    @Volatile
    var holdChallenge: CountDownLatch? = null
    /** v0.3.16: the same for the catalog's answer, and for the registration's. */
    @Volatile
    var holdCatalog: CountDownLatch? = null
    @Volatile
    var holdRegister: CountDownLatch? = null
    /** The same for the gear request's answer (the first request alone, v0.3.16): a test ends the course while the
     *  server is still thinking. */
    @Volatile
    var holdGear: CountDownLatch? = null
    var registerStatus = 200
    var registerBody: String? = null
    var gearStatus = 200
    var gearBody: String? = null
    var gearHeaders: Map<String, String> = emptyMap()
    var decoded: Decoded = Decoded()
    var catalog: String? = null
    var catalogEtag: String? = "\"v1\""
    val registeredKeys = ArrayList<ByteArray>()
    val device = "eab-" + "b".repeat(32)

    init {
        server.createContext("/v1/challenge") { exchange ->
            record(exchange)
            val hold = holdChallenge
            holdChallenge = null
            hold?.await()
            reply(exchange, challengeStatus, "application/json", (challengeBody ?: Json.encodeToString(JsonObject.serializer(), challenge)).toByteArray())
        }
        server.createContext("/v1/register") { exchange ->
            val seen = record(exchange)
            val hold = holdRegister
            holdRegister = null
            hold?.await()
            if (registerStatus != 200) return@createContext reply(exchange, registerStatus, "application/json", (registerBody ?: "{}").toByteArray())
            val doc = Json.parseToJsonElement(seen.body.decodeToString()) as JsonObject
            fun text(key: String) = (doc.getValue(key) as JsonPrimitive).jsonPrimitive.content
            check(GearProofOfWork.valid(challenge.getValue("seed").jsonPrimitive.content, text("nonce"), challenge.getValue("difficulty").jsonPrimitive.content.toInt())) {
                "the proof of work does not hold"
            }
            // The proof is over the very JSON EAB's client signs: its three fields, sorted, without a space.
            val payload = """{"nonce":"${text("nonce")}","public_key":"${text("public_key")}","token":"${text("token")}"}""".toByteArray()
            val publicKey = KeyFactory.getInstance("EC").generatePublic(X509EncodedKeySpec(Base64.getDecoder().decode(text("public_key"))))
            check(Signature.getInstance("SHA256withECDSA").apply { initVerify(publicKey); update(payload) }
                .verify(Base64.getDecoder().decode(text("proof")))) { "the proof does not verify against the public key sent" }
            registeredKeys += publicKey.encoded
            reply(exchange, 200, "application/json", (registerBody ?: """{"device":"$device","status":"active"}""").toByteArray())
        }
        server.createContext("/v1/gear") { exchange ->
            val seen = record(exchange)
            val hold = holdGear
            holdGear = null
            hold?.await()
            if (gearStatus != 200) return@createContext reply(exchange, gearStatus, "application/json", (gearBody ?: "{}").toByteArray(), gearHeaders)
            check(Rfc9421.verifies(seen.headers, "POST", "/v1/gear", seen.body, registeredKeys.last())) { "the request's signature does not verify" }
            check(seen.headers["x-eab-device"] == device) { "the device header is not the registered device" }
            check(seen.headers["content-type"] == "application/octet-stream") { "the content type is not octet-stream" }
            reply(exchange, 200, "application/json", (gearBody ?: Json.encodeToString(JsonObject.serializer(), decoded.json())).toByteArray())
        }
        server.createContext("/v1/catalog") { exchange ->
            record(exchange)
            val hold = holdCatalog
            holdCatalog = null
            hold?.await()
            val etag = catalogEtag
            if (catalog == null || exchange.requestHeaders.getFirst("If-None-Match") == etag) {
                return@createContext reply(exchange, 304, "application/json", ByteArray(0), if (etag == null) emptyMap() else mapOf("ETag" to etag))
            }
            reply(exchange, 200, "application/json", catalog!!.toByteArray(), if (etag == null) emptyMap() else mapOf("ETag" to etag))
        }
        // several requests at once (v0.3.16): a handler held on a latch must not keep the next request waiting —
        // the JDK server's default runs one exchange at a time, on the thread start() made
        server.executor = Executors.newCachedThreadPool { task -> Thread(task, "fake-gear-server").apply { isDaemon = true } }
        server.start()
    }

    private fun check(ok: Boolean, message: String) {
        if (!ok) {
            if (failure == null) failure = AssertionError(message)
            throw AssertionError(message)
        }
    }

    private fun record(exchange: HttpExchange): Seen {
        val body = exchange.requestBody.use { it.readBytes() }
        val headers = exchange.requestHeaders.entries.associate { (key, value) -> key.lowercase() to value.first() }
        return Seen(exchange.requestMethod, exchange.requestURI.path, headers, body).also { requests += it }
    }

    private fun reply(exchange: HttpExchange, status: Int, type: String, body: ByteArray, extra: Map<String, String> = emptyMap()) {
        exchange.responseHeaders.set("Content-Type", type)
        for ((key, value) in extra) exchange.responseHeaders.set(key, value)
        exchange.sendResponseHeaders(status, if (body.isEmpty()) -1 else body.size.toLong())
        exchange.responseBody.use { it.write(body) }
    }

    override fun close() = server.stop(0)

    class MemorySigners : GearSignerFactory {
        val keys = LinkedHashMap<String, GearSigner>()
        override fun open(alias: String): GearSigner? = keys[alias]
        override fun create(alias: String): GearSigner = InMemoryGearSigner.make().also { keys[alias] = it }
        override fun delete(alias: String) { keys -= alias }
    }

    class MemoryStore : GearRegistrationStore {
        var saved: GearRegistration? = null
        override fun load(): GearRegistration? = saved
        override fun save(value: GearRegistration) { saved = value }
        override fun clear() { saved = null }
    }
}

/** A key pair made in memory: ECDSA P-256, the public key as DER (SubjectPublicKeyInfo), the signature over SHA-256, DER. */
internal class InMemoryGearSigner private constructor(private val pair: KeyPair) : GearSigner {
    override val publicDer: ByteArray = pair.public.encoded
    override fun signDer(data: ByteArray): ByteArray =
        Signature.getInstance("SHA256withECDSA").apply { initSign(pair.private); update(data) }.sign()

    companion object {
        fun make(): InMemoryGearSigner = InMemoryGearSigner(
            KeyPairGenerator.getInstance("EC").apply { initialize(ECGenParameterSpec("secp256r1")) }.generateKeyPair())
    }
}

/** RFC 9421 verification for the tests' server: the signature base is rebuilt from the request's own headers. */
internal object Rfc9421 {
    fun verifies(headers: Map<String, String>, method: String, path: String, body: ByteArray, publicDer: ByteArray): Boolean {
        val headers = headers.entries.associate { it.key.lowercase() to it.value }
        val input = headers["signature-input"] ?: return false
        val signature = headers["signature"] ?: return false
        val params = input.substringAfter("=")
        val covered = params.substringAfter("(").substringBefore(")").split("\" \"").map { it.trim('"') }
        val lines = covered.map { component ->
            when (component) {
                "@method" -> "\"@method\": $method"
                "@path" -> "\"@path\": $path"
                else -> "\"$component\": ${headers[component]}"
            }
        } + "\"@signature-params\": $params"
        val base = lines.joinToString("\n").toByteArray(Charsets.US_ASCII)
        if (headers["content-digest"] != "sha-256=:${Base64.getEncoder().encodeToString(MessageDigest.getInstance("SHA-256").digest(body))}:") return false
        if (!signature.startsWith("eab=:") || !signature.endsWith(":")) return false
        val raw = Base64.getDecoder().decode(signature.removePrefix("eab=:").dropLast(1))
        if (raw.size != 64) return false
        val publicKey = KeyFactory.getInstance("EC").generatePublic(X509EncodedKeySpec(publicDer))
        return runCatching {
            Signature.getInstance("SHA256withECDSA").apply { initVerify(publicKey); update(base) }
                .verify(der(raw.copyOfRange(0, 32), raw.copyOfRange(32, 64)))
        }.getOrDefault(false)
    }

    /** A DER ECDSA signature from r and s as unsigned big-endian integers. */
    fun der(r: ByteArray, s: ByteArray): ByteArray {
        fun part(bytes: ByteArray): ByteArray {
            var value = bytes
            while (value.size > 1 && value[0] == 0.toByte() && value[1] >= 0) value = value.copyOfRange(1, value.size)
            if (value[0] < 0) value = byteArrayOf(0) + value
            return byteArrayOf(0x02, value.size.toByte()) + value
        }
        val body = part(r) + part(s)
        return byteArrayOf(0x30, body.size.toByte()) + body
    }

    /** RFC 9421 appendix B.2.4's key, base and signature — the verifier against a published vector. */
    fun rfcB24Verifies(): Boolean {
        val public = Base64.getDecoder().decode("MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEqIVYZVLCrPZHGHjP17CTW0/+D9Lfw0EkjqF7xB4FivAxzic30tMM4GF+hR6Dxh71Z50VGGdldkkDXZCnTNnoXQ==")
        val base = "\"@status\": 200\n\"content-type\": application/json\n\"content-digest\": sha-512=:mEWXIS7MaLRuGgxOBdODa3xqM1XdEvxoYhvlCFJ41QJgJc4GTsPp29l5oGX69wWdXymyU0rjJuahq4l5aGgfLQ==:\n\"content-length\": 23\n" +
            "\"@signature-params\": (\"@status\" \"content-type\" \"content-digest\" \"content-length\");created=1618884473;keyid=\"test-key-ecc-p256\""
        val signature = Base64.getDecoder().decode("wNmSUAhwb5LxtOtOpNa6W5xj067m5hFrj0XQ4fvpaCLx0NKocgPquLgyahnzDnDAUy5eCdlYUEkLIj+32oiasw==")
        val publicKey = KeyFactory.getInstance("EC").generatePublic(X509EncodedKeySpec(public))
        return Signature.getInstance("SHA256withECDSA").apply { initVerify(publicKey); update(base.toByteArray(Charsets.US_ASCII)) }
            .verify(der(signature.copyOfRange(0, 32), signature.copyOfRange(32, 64)))
    }
}
