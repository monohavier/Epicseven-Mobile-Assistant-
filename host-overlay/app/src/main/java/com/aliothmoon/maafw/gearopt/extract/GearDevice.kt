package com.aliothmoon.maafw.gearopt.extract

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.security.SecureRandom
import java.util.Base64
import java.util.concurrent.CancellationException

/** What is kept of a registration (설계 §9.4): the device the server gave, the key's alias, the public key as base64 DER.
 *  The private key is not here and nowhere else. */
data class GearRegistration(val device: String, val keyAlias: String, val publicKey: String)

interface GearRegistrationStore {
    fun load(): GearRegistration?

    fun save(value: GearRegistration)

    fun clear()
}

/** v0.3.14. This device's registration with the decode server, as EAB's `ensure_registered` does it: remembered when
 *  the key is still there and still the one that registered; otherwise a challenge, a proof of work, a new key and a
 *  proof over it. Nothing is sent but the challenge's token, the nonce and the public key. */
class GearDevice(
    private val api: GearApi,
    private val store: GearRegistrationStore,
    private val signers: GearSignerFactory,
    private val random: () -> ByteArray = { ByteArray(16).also { SECURE.nextBytes(it) } },
    private val onStatus: (String) -> Unit = {},
) {
    class Ready(val registration: GearRegistration, val signer: GearSigner)

    /** The registration when it can still be used: of the right shape, and the key under its alias is the one whose
     *  public key was saved. Null otherwise — and then the device registers again. */
    @Synchronized
    fun registered(): Ready? {
        val saved = runCatching { store.load() }.getOrNull() ?: return null
        if (!DEVICE.matches(saved.device) || !KEY_ALIAS.matches(saved.keyAlias) || saved.publicKey.isEmpty()) return null
        val signer = runCatching { signers.open(saved.keyAlias) }.getOrNull() ?: return null
        return if (GearRequestSigning.base64(signer.publicDer) == saved.publicKey) Ready(saved, signer) else null
    }

    /** The registration, made when there is none. [CancellationException] when [cancelled] says so before anything is
     *  asked, or while the question was out (v0.3.16: the question is dropped at once; the registration's own request
     *  is waited for and kept); a [GearApiException] in EAB's words for every refusal. A key made for a registration
     *  that failed is deleted again. */
    @Synchronized
    fun ensureRegistered(cancelled: () -> Boolean = { false }): Ready {
        registered()?.let { return it }
        if (cancelled()) throw CancellationException("cancelled")
        onStatus("registering")
        val challenge = api.challenge(cancelled)
        val nonce = try {
            GearProofOfWork.solve(challenge.seed ?: throw IllegalArgumentException("invalid pow seed"), challenge.difficulty ?: 0, cancelled)
        } catch (e: CancellationException) {
            throw e
        } catch (e: IllegalArgumentException) {
            throw GearApiException("setup")
        } catch (e: IllegalStateException) {
            throw GearApiException("setup")
        }
        val alias = ALIAS_PREFIX + GearRequestSigning.hex(random())
        if (!KEY_ALIAS.matches(alias)) throw GearApiException("setup")
        val signer = try { signers.create(alias) } catch (e: Exception) { throw GearApiException("setup") }
        try {
            val publicKey = GearRequestSigning.base64(signer.publicDer)
            // the proof is over the very JSON that is then sent with it: three fields, sorted, without a space
            val token = challenge.token?.let { JsonPrimitive(it) } ?: JsonNull
            val payload = encode(buildJsonObject {
                put("nonce", nonce)
                put("public_key", publicKey)
                put("token", token)
            })
            val proof = GearRequestSigning.base64(signer.signDer(payload))
            // v0.3.16: this one request is not dropped when the course is cancelled — the server may have made the
            // device by then, and a device forgotten here would be registered again next time (the registration limit)
            val reply = api.register(encode(buildJsonObject {
                put("nonce", nonce)
                put("proof", proof)
                put("public_key", publicKey)
                put("token", token)
            }))
            when (reply.status) {
                503 -> throw GearApiException("register_limit")
                429 -> throw GearApiException("limit")
                403 -> throw GearApiException("setup")
            }
            if (reply.status != 200) throw GearApiException("server")
            val body = runCatching { Json.parseToJsonElement(reply.body.decodeToString()) as? JsonObject }.getOrNull()
            val device = (body?.get("device") as? JsonPrimitive)?.takeIf { it.isString }?.content ?: throw GearApiException("server")
            if (!DEVICE.matches(device)) throw GearApiException("server")
            val registration = GearRegistration(device, alias, publicKey)
            try { store.save(registration) } catch (e: Exception) { throw GearApiException("server") }
            return Ready(registration, signer)
        } catch (e: GearApiException) {
            forget(alias)
            throw e
        } catch (e: CancellationException) {
            forget(alias)
            throw e
        } catch (e: Exception) {
            forget(alias)
            throw GearApiException("server")
        }
    }

    /** `POST /v1/gear` as EAB's `post_gear`: signed with the registered key, under the registered device. */
    @Synchronized
    fun postGear(body: ByteArray, cancelled: () -> Boolean = { false }): GearHttp.Reply {
        if (cancelled()) throw CancellationException("cancelled")
        val ready = registered() ?: ensureRegistered(cancelled)
        // a key that will not sign any more (invalidated, the keystore locked) is the registration's refusal, as EAB's ValueError
        val headers = try {
            LinkedHashMap(GearRequestSigning.headers(ready.signer, "/v1/gear", body))
        } catch (e: Exception) {
            throw GearApiException("setup")
        }
        headers["X-EAB-Device"] = ready.registration.device
        if (cancelled()) throw CancellationException("cancelled")
        return api.postGear(headers, body, cancelled)
    }

    /** "기기 초기화": the key and the registration are removed, and the next extraction registers anew. Whether
     *  there was something to remove. */
    @Synchronized
    fun reset(): Boolean {
        val saved = runCatching { store.load() }.getOrNull() ?: return false
        if (KEY_ALIAS.matches(saved.keyAlias)) runCatching { signers.delete(saved.keyAlias) }
        store.clear()
        return true
    }

    private fun forget(alias: String) {
        runCatching { signers.delete(alias) }
    }

    private fun encode(body: JsonObject): ByteArray = Json.encodeToString(JsonObject.serializer(), body).toByteArray(Charsets.UTF_8)

    private companion object {
        val DEVICE = Regex("^eab-[0-9a-f]{32}$")
        val KEY_ALIAS = Regex("^EAB-gear-[0-9a-f]{32}$")
        const val ALIAS_PREFIX = "EAB-gear-"
        val SECURE = SecureRandom()
    }
}
