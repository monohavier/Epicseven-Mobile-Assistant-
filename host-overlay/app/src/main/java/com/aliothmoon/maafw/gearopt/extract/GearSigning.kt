package com.aliothmoon.maafw.gearopt.extract

import java.math.BigInteger
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64

/** v0.3.14. A device's signing key: ECDSA P-256, the public key as DER (SubjectPublicKeyInfo), the signature over
 *  SHA-256. In the app the key is the Android Keystore's and its private half never leaves it; in the tests it is a
 *  pair in memory. */
interface GearSigner {
    val publicDer: ByteArray

    /** A DER signature of [data]. */
    fun signDer(data: ByteArray): ByteArray
}

/** Where the keys live. The app's keeps them in the Android Keystore under the alias; the tests' in a map. */
interface GearSignerFactory {
    /** The key under [alias], or null when there is none. */
    fun open(alias: String): GearSigner?

    /** A new key under an alias nothing has used. */
    fun create(alias: String): GearSigner

    fun delete(alias: String)
}

/** v0.3.14. RFC 9421 as EAB's client writes it (설계 §9.4): `@method`, `@path` and `content-digest` covered, the label
 *  `eab`, the tag `eab-v1`, a nonce, sixty seconds to live, and the signature as 64 raw bytes. The base is the four
 *  lines the library EAB pins builds — read from its source (`http_message_signatures` 3.1.1, `prepare`/`apply`),
 *  not taken. */
object GearRequestSigning {
    private val COVERED = listOf("@method", "@path", "content-digest")
    private const val LABEL = "eab"
    private const val ALGORITHM = "ecdsa-p256-sha256"
    private const val TAG = "eab-v1"
    private const val LIFETIME_SECONDS = 60L
    private const val GEAR_PATH = "/v1/gear"
    private val random = SecureRandom()

    fun sha256(data: ByteArray): ByteArray = MessageDigest.getInstance("SHA-256").digest(data)

    /** The key id: the digest of the public key, in hex. */
    fun keyId(publicDer: ByteArray): String = hex(sha256(publicDer))

    fun contentDigest(body: ByteArray): String = "sha-256=:${base64(sha256(body))}:"

    private fun params(created: Long, keyId: String, nonce: String): String =
        "(${COVERED.joinToString(" ") { "\"$it\"" }});created=$created;keyid=\"$keyId\";alg=\"$ALGORITHM\";" +
            "expires=${created + LIFETIME_SECONDS};nonce=\"$nonce\";tag=\"$TAG\""

    private fun signatureBase(method: String, path: String, digest: String, params: String): ByteArray =
        "\"@method\": $method\n\"@path\": $path\n\"content-digest\": $digest\n\"@signature-params\": $params"
            .toByteArray(Charsets.US_ASCII)

    /** The headers of a signed `POST /v1/gear`: the content type, the digest, the signature input and the signature.
     *  The device's own header (`X-EAB-Device`) is the caller's to add. */
    fun headers(
        signer: GearSigner,
        path: String,
        body: ByteArray,
        created: Long = System.currentTimeMillis() / 1000,
        nonce: String = nonce(),
    ): Map<String, String> {
        require(path == GEAR_PATH) { "unexpected endpoint" }
        val digest = contentDigest(body)
        val params = params(created, keyId(signer.publicDer), nonce)
        val raw = derToRaw(signer.signDer(signatureBase("POST", path, digest, params)))
        return linkedMapOf(
            "Content-Type" to "application/octet-stream",
            "Content-Digest" to digest,
            "Signature-Input" to "$LABEL=$params",
            "Signature" to "$LABEL=:${base64(raw)}:",
        )
    }

    /** Sixteen bytes of the secure random, in hex: a nonce for one request. */
    fun nonce(): String = hex(ByteArray(16).also(random::nextBytes))

    /** A DER ECDSA signature (SEQUENCE of two INTEGERs) as the 64 raw bytes `r ‖ s`, each left-padded to 32. */
    fun derToRaw(der: ByteArray): ByteArray {
        require(der.size >= 8 && der[0] == 0x30.toByte()) { "not a DER signature" }
        var at = 2
        val raw = ByteArray(64)
        for (part in 0..1) {
            require(der[at] == 0x02.toByte()) { "not a DER signature" }
            val length = der[at + 1].toInt() and 0xFF
            val integer = BigInteger(1, der, at + 2, length).toByteArray()
            require(integer.size <= 33) { "a signature integer too long" }
            val from = if (integer.size > 32) integer.size - 32 else 0
            System.arraycopy(integer, from, raw, part * 32 + (32 - (integer.size - from)), integer.size - from)
            at += 2 + length
        }
        return raw
    }

    /** The 64 raw bytes `r ‖ s` back as a DER signature. */
    fun rawToDer(raw: ByteArray): ByteArray {
        require(raw.size == 64) { "not 64 raw bytes" }
        fun integer(bytes: ByteArray): ByteArray {
            val value = BigInteger(1, bytes).toByteArray()
            return byteArrayOf(0x02, value.size.toByte()) + value
        }
        val body = integer(raw.copyOfRange(0, 32)) + integer(raw.copyOfRange(32, 64))
        return byteArrayOf(0x30, body.size.toByte()) + body
    }

    fun base64(data: ByteArray): String = Base64.getEncoder().encodeToString(data)

    fun hex(data: ByteArray): String = data.joinToString("") { "%02x".format(it) }
}
