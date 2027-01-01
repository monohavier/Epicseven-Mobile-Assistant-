package com.aliothmoon.maafw.gearopt.extract

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.security.MessageDigest
import java.security.Signature
import java.security.spec.X509EncodedKeySpec
import java.util.Base64

/** v0.3.14: the RFC 9421 profile EAB's client sends with every gear request — three covered components, a key id that
 *  is the digest of the public key, a signature of 64 raw bytes over a base of four lines. */
class GearSigningTest {
    private val signer = InMemoryGearSigner.make()
    private val body = "hello".toByteArray()
    private val nonce = "ab".repeat(16)

    private fun sha256(data: ByteArray) = MessageDigest.getInstance("SHA-256").digest(data)
    private fun hex(data: ByteArray) = data.joinToString("") { "%02x".format(it) }

    @Test
    fun theHeadersAreAsEabsLibraryWritesThem() {
        val keyId = hex(sha256(signer.publicDer))
        val headers = GearRequestSigning.headers(signer, "/v1/gear", body, created = 1700000000L, nonce = nonce)
        assertEquals("application/octet-stream", headers["Content-Type"])
        assertEquals("sha-256=:LPJNul+wow4m6DsqxbninhsWHlwfp0JecwQzYpOLmCQ=:", headers["Content-Digest"])
        assertEquals("""eab=("@method" "@path" "content-digest");created=1700000000;keyid="$keyId";alg="ecdsa-p256-sha256";""" +
            """expires=1700000060;nonce="$nonce";tag="eab-v1"""", headers["Signature-Input"])
        assertNull(headers["X-EAB-Device"])                                          // the device's own header is the caller's to add
    }

    @Test
    fun theSignatureIsSixtyFourRawBytesOverTheFourLines() {
        val headers = GearRequestSigning.headers(signer, "/v1/gear", body, created = 1700000000L, nonce = nonce)
        val signature = headers["Signature"]!!
        assertTrue(signature, signature.startsWith("eab=:") && signature.endsWith(":"))
        val raw = Base64.getDecoder().decode(signature.removePrefix("eab=:").dropLast(1))
        assertEquals(64, raw.size)
        val keyId = hex(sha256(signer.publicDer))
        val base = "\"@method\": POST\n\"@path\": /v1/gear\n\"content-digest\": sha-256=:LPJNul+wow4m6DsqxbninhsWHlwfp0JecwQzYpOLmCQ=:\n" +
            "\"@signature-params\": (\"@method\" \"@path\" \"content-digest\");created=1700000000;keyid=\"$keyId\";alg=\"ecdsa-p256-sha256\";" +
            "expires=1700000060;nonce=\"$nonce\";tag=\"eab-v1\""
        val publicKey = java.security.KeyFactory.getInstance("EC").generatePublic(X509EncodedKeySpec(signer.publicDer))
        assertTrue(Signature.getInstance("SHA256withECDSA").apply { initVerify(publicKey); update(base.toByteArray(Charsets.US_ASCII)) }
            .verify(Rfc9421.der(raw.copyOfRange(0, 32), raw.copyOfRange(32, 64))))
        assertTrue(Rfc9421.verifies(headers, "POST", "/v1/gear", body, signer.publicDer))
    }

    @Test
    fun theVerifierItselfPassesTheRfcVector() {
        assertTrue(Rfc9421.rfcB24Verifies())                                         // RFC 9421 appendix B.2.4
    }

    @Test
    fun aTamperedBodyOrPathDoesNotVerify() {
        val headers = GearRequestSigning.headers(signer, "/v1/gear", body, created = 1700000000L, nonce = nonce)
        assertFalse(Rfc9421.verifies(headers, "POST", "/v1/gear", "hellp".toByteArray(), signer.publicDer))
        assertFalse(Rfc9421.verifies(headers, "POST", "/v1/catalog", body, signer.publicDer))
        assertFalse(Rfc9421.verifies(headers, "GET", "/v1/gear", body, signer.publicDer))
        val other = InMemoryGearSigner.make()
        assertFalse(Rfc9421.verifies(headers, "POST", "/v1/gear", body, other.publicDer))   // another device's key
    }

    @Test
    fun everyRequestIsSignedAnew() {
        val first = GearRequestSigning.headers(signer, "/v1/gear", body, 1700000000L, "00".repeat(16))
        val second = GearRequestSigning.headers(signer, "/v1/gear", body, 1700000001L, "11".repeat(16))
        assertNotEquals(first["Signature-Input"], second["Signature-Input"])
        assertNotEquals(first["Signature"], second["Signature"])
        val now = GearRequestSigning.headers(signer, "/v1/gear", body)
        val created = System.currentTimeMillis() / 1000
        val input = now["Signature-Input"]!!
        val shape = "eab=\\(\"@method\" \"@path\" \"content-digest\"\\);created=\\d+;keyid=\"${hex(sha256(signer.publicDer))}\";" +
            "alg=\"ecdsa-p256-sha256\";expires=\\d+;nonce=\"[0-9a-f]{32}\";tag=\"eab-v1\""
        assertTrue(input, Regex(shape).matches(input))
        val made = Regex("""created=(\d+)""").find(input)!!.groupValues[1].toLong()
        assertTrue(Math.abs(made - created) <= 2)
        assertEquals(made + 60, Regex("""expires=(\d+)""").find(input)!!.groupValues[1].toLong())
        assertTrue(Rfc9421.verifies(now, "POST", "/v1/gear", body, signer.publicDer))
    }

    @Test
    fun onlyTheGearEndpointIsSigned() {
        assertThrows(IllegalArgumentException::class.java) { GearRequestSigning.headers(signer, "/v1/register", body) }
    }

    @Test
    fun aSignatureGoesFromDerToRawAndBack() {
        // SEQUENCE { INTEGER 1, INTEGER 255 } → r = 1, s = 255, each as 32 bytes
        val raw = GearRequestSigning.derToRaw(byteArrayOf(0x30, 0x06, 0x02.toByte(), 0x01, 0x01, 0x02.toByte(), 0x02, 0x00, 0xFF.toByte()))
        assertEquals(64, raw.size)
        assertEquals(31, raw.indexOf(1.toByte()))
        assertEquals(63, raw.indexOf(0xFF.toByte()))
        // and a DER signature of ours is the same after the way there and back
        val der = signer.signDer(body)
        assertArrayEquals(der, GearRequestSigning.rawToDer(GearRequestSigning.derToRaw(der)))
    }

    @Test
    fun theKeyIdIsTheDigestOfThePublicKey() {
        assertEquals(hex(sha256(signer.publicDer)), GearRequestSigning.keyId(signer.publicDer))
    }
}
