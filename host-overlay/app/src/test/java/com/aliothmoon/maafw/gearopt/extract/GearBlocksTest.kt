package com.aliothmoon.maafw.gearopt.extract

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.nio.ByteBuffer
import java.util.concurrent.CancellationException
import java.util.concurrent.atomic.AtomicBoolean

/** v0.3.14: what goes to the decode server and what comes back — the statistical screen that keeps unrelated data from
 *  leaving the device, the EAB1 body, and the answer's reading. The blocks are made here to pass or fail the screen. */
class GearBlocksTest {
    private val random = kotlin.random.Random(20261230)

    /** Byte-for-byte as different as the screen wants: one byte in sixteen at every period of 256, the rest noise. */
    private fun likely(size: Int) = ByteArray(size) { if (it % 256 % 16 == 0) 0x11 else random.nextInt(256).toByte() }
    private fun noise(size: Int) = ByteArray(size) { random.nextInt(256).toByte() }
    private fun length(n: Int): ByteArray = ByteBuffer.allocate(4).putInt(n).array()

    @Test
    fun theScreenTakesWhatLooksLikeAGameResponse() {
        assertTrue(GearBlocks.likelyGameResponse(likely(65536)))
        assertTrue(GearBlocks.likelyGameResponse(likely(16385)))                // the least the screen looks at
        assertTrue(GearBlocks.likelyGameResponse(likely(70000)))                // only the first 64 KB are looked at
    }

    @Test
    fun theScreenLeavesOutNoiseFillerAndPlainText() {
        assertFalse(GearBlocks.likelyGameResponse(noise(65536)))               // random noise matches nowhere
        assertFalse(GearBlocks.likelyGameResponse(likely(16384)))               // too short to look at
        assertFalse(GearBlocks.likelyGameResponse(ByteArray(0)))
        assertFalse(GearBlocks.likelyGameResponse(ByteArray(65536) { (it % 256).toByte() }))       // a pattern of period 256 everywhere
        assertFalse(GearBlocks.likelyGameResponse(ByteArray(65536) { (it % 255).toByte() }))       // a pattern of period 255
        assertFalse(GearBlocks.likelyGameResponse(ByteArray(65536) { (it % 512).toByte() }))       // a pattern of period 512
        assertFalse("plain text has too few different bytes",
            GearBlocks.likelyGameResponse("The quick brown fox jumps over the lazy dog. ".repeat(2000).toByteArray()))
        assertFalse(GearBlocks.likelyGameResponse(ByteArray(65536) { 0x55 }))
    }

    @Test
    fun theScreenIsCountedAtBothDistancesAgainstTheNeighbours() {
        // One byte in sixteen at period 256 only: taken. The same at period 255 instead: not — its 255 matches are the baseline.
        assertTrue(GearBlocks.likelyGameResponse(ByteArray(65536) { if (it % 256 % 16 == 0) 0x11 else random.nextInt(256).toByte() }))
        val period255 = ByteArray(65536) { if (it % 255 % 16 == 0) 0x11 else random.nextInt(256).toByte() }
        assertFalse(GearBlocks.likelyGameResponse(period255))
        // a single byte value everywhere matches at every distance, which is what the upper bound refuses
        assertFalse(GearBlocks.likelyGameResponse(ByteArray(65536) { if (it % 256 % 16 == 0) 0x11 else 0x22 }))
    }

    @Test
    fun theScreenWantsAtLeastTwoHundredTwentyFourDifferentBytes() {
        // the periodic signal of a game response, over as many different byte values as said: 224 is enough, 223 is not
        fun withValues(distinct: Int) = ByteArray(65536) { index ->
            if (index % 256 % 16 == 0) 0x11 else ((index * 7 + index / 256 * 13) % distinct).toByte()
        }
        assertTrue(GearBlocks.likelyGameResponse(withValues(224)))
        assertTrue(GearBlocks.likelyGameResponse(withValues(223 + 1)))
        assertFalse(GearBlocks.likelyGameResponse(withValues(223)))
        assertFalse(GearBlocks.likelyGameResponse(withValues(64)))
    }

    @Test
    fun theBaselineIsDoubledAndNoMore() {
        // A weaker signal at period 255 (one byte in sixty-four) beside a stronger one at 256 (one in twenty-four):
        // the stronger is about 2.3 times the weaker — over twice it, under three times it.
        fun twoSignals(share: Int) = ByteArray(65536) { index ->
            when {
                index % 256 % share == 0 -> 0x11                                 // one byte in twenty-four at 256
                index % 255 % 64 == 0 -> 0x22                                   // one in sixty-four at 255
                else -> ((index * 31 + index / 7) % 256).toByte()
            }
        }
        val block = twoSignals(24)
        assertTrue(GearBlocks.likelyGameResponse(block))
        // and the other way round: the weaker at 256, the stronger at 255, is refused
        fun reversed() = ByteArray(65536) { index ->
            when {
                index % 256 % 64 == 0 -> 0x11
                index % 255 % 16 == 0 -> 0x22
                else -> ((index * 31 + index / 7) % 256).toByte()
            }
        }
        assertFalse(GearBlocks.likelyGameResponse(reversed()))
    }

    @Test
    fun theBodyIsEab1AFlagAndLengthPrefixedBlocks() {
        val big = likely(70000)
        val small = likely(20000)
        val packed = GearBlocks.pack(listOf(big, likely(16384), noise(70000), small), includeStorage = 2, cancelled = { false })!!
        assertTrue(packed.excludedUnverified)                                   // the noise was left out as unverified
        assertEquals(listOf(70000, 20000), packed.sizes)
        val expected = "EAB1".toByteArray() + byteArrayOf(2) + length(70000) + big + length(20000) + small
        assertArrayEquals(expected, packed.body)
        assertEquals(5 + 8 + 90000, packed.body.size)
    }

    @Test
    fun sixBlocksAndThreeMegabytesAreTheMost() {
        val blocks = List(7) { likely(70000) }
        assertEquals("limit", assertThrows(Incomplete::class.java) {
            GearBlocks.pack(blocks, includeStorage = 2, cancelled = { false })
        }.code)
        assertEquals(listOf(70000, 70000, 70000, 70000, 70000, 70000), GearBlocks.pack(blocks.take(6), includeStorage = 2, cancelled = { false })!!.sizes)
        // 5 + 6 × (4 + 524288) is over 3,145,728: the sixth block is one too many
        val halfMegabyte = List(6) { likely(524288) }
        assertEquals("limit", assertThrows(Incomplete::class.java) { GearBlocks.pack(halfMegabyte, 2) { false } }.code)
        val fitting = List(6) { likely(520000) }
        assertEquals(6, GearBlocks.pack(fitting, 2) { false }!!.sizes.size)
    }

    @Test
    fun aLoginResponseMustBeAmongTheBlocks() {
        assertEquals("login", assertThrows(Incomplete::class.java) { GearBlocks.pack(listOf(likely(65539), likely(30000)), 2) { false } }.code)
        assertEquals("login", assertThrows(Incomplete::class.java) { GearBlocks.pack(listOf(likely(16384), noise(70000)), 2) { false } }.code)
        assertEquals("login", assertThrows(Incomplete::class.java) { GearBlocks.pack(emptyList(), 2) { false } }.code)
        assertEquals(listOf(65540, 30000), GearBlocks.pack(listOf(likely(65540), likely(30000)), 2) { false }!!.sizes)   // 65,540 is the first that counts
        assertEquals(listOf(65541), GearBlocks.pack(listOf(likely(65541)), 2) { false }!!.sizes)
    }

    @Test
    fun aBlockTooBigIsLeftOutAndTheEdgeIsKept() {
        assertEquals(listOf(2097153), GearBlocks.pack(listOf(likely(2097153), likely(2097154)), 2) { false }!!.sizes)
        assertEquals(2097153, GearBlocks.pack(listOf(likely(2097153)), 2) { false }!!.sizes.single())
    }

    @Test
    fun whenStorageIsRequiredASmallResponseMustBeAmongThem() {
        assertEquals("storage", assertThrows(Incomplete::class.java) { GearBlocks.pack(listOf(likely(70000), likely(80000), likely(65540)), 1) { false } }.code)
        val packed = GearBlocks.pack(listOf(likely(70000), likely(20000)), 1) { false }!!
        assertEquals(listOf(70000, 20000), packed.sizes)
        assertEquals(1, packed.body[4].toInt())
        // the server told to detect storage (2) does not need the small one
        assertEquals(2, GearBlocks.pack(listOf(likely(70000), likely(80000)), 2) { false }!!.body[4].toInt())
    }

    @Test
    fun inventoryOnlyLeavesTheSmallBlocksOut() {
        val packed = GearBlocks.pack(listOf(likely(70000), likely(20000), likely(65539), likely(65540)), 0) { false }!!
        assertEquals(listOf(70000, 65540), packed.sizes)
        assertEquals(0, packed.body[4].toInt())
        assertFalse(packed.excludedUnverified)
    }

    @Test
    fun cancellingStopsWithoutABody() {
        assertNull(GearBlocks.pack(listOf(likely(70000)), 2) { true })
        // and in the middle: the first block taken, the second not — nothing goes out
        val seen = AtomicBoolean(false)
        assertNull(GearBlocks.pack(listOf(likely(70000), likely(70000)), 2) { seen.getAndSet(true) })
    }

    private fun headers(type: String? = "application/json", retryAfter: String? = null): Map<String, String> =
        (if (type == null) emptyMap() else mapOf("content-type" to type)) + (if (retryAfter == null) emptyMap() else mapOf("retry-after" to retryAfter))

    private val good = """{"status":"SUCCESS","units":[[{"id":1,"code":"c0001"}]],"data":[{"code":"e1j6w","storage":false}],"exclusive":[],"storageIncluded":false}"""

    private fun refuse(status: Int, raw: String, headers: Map<String, String> = headers(), includeStorage: Int? = 2): Incomplete =
        assertThrows(Incomplete::class.java) { GearBlocks.parseExportResponse(status, headers, raw.toByteArray(), includeStorage) }

    @Test
    fun aGoodAnswerIsReadWhole() {
        val decoded = GearBlocks.parseExportResponse(200, headers("application/json; charset=utf-8"), good.toByteArray(), 2)
        assertEquals("SUCCESS", decoded.status)
        assertFalse(decoded.storageIncluded)
        assertEquals(1, decoded.units.size)
        assertEquals("c0001", (decoded.units[0][0]["code"] as kotlinx.serialization.json.JsonPrimitive).content)
        assertEquals(1, decoded.data.size)
        assertEquals(0, decoded.exclusive.size)
        // the flag the request went out with is checked against the answer
        assertEquals(1, GearBlocks.parseExportResponse(200, headers(), good.toByteArray(), 0).data.size)
        assertEquals(1, GearBlocks.parseExportResponse(200, headers(), good.toByteArray(), null).data.size)
    }

    @Test
    fun whatTheServerRefusesBecomesEabsCodes() {
        assertEquals("signature", refuse(401, "{}").code)
        assertEquals("signature", refuse(409, "{}").code)
        assertEquals("setup", refuse(403, "{}").code)
        val limited = refuse(429, "{}", headers(retryAfter = "7"))
        assertEquals("limit", limited.code)
        assertEquals(7, limited.retryAfter)
        assertEquals(1, refuse(503, "{}", headers(retryAfter = "0")).retryAfter)            // never less than a second
        assertEquals(5, refuse(429, "{}", headers(retryAfter = "5")).retryAfter)
        assertNull(refuse(429, "{}").retryAfter)
        assertNull(refuse(429, "{}", headers(retryAfter = "123456")).retryAfter)             // too long to be seconds
        assertNull(refuse(429, "{}", headers(retryAfter = "soon")).retryAfter)
        assertNull(refuse(429, "{}", headers(retryAfter = " 7")).retryAfter)
        assertEquals("LOGIN_FAILED", refuse(422, """{"error":"login","reason":"LOGIN_FAILED"}""").code)
        assertEquals("storage", refuse(422, """{"error":"storage","reason":"SOMETHING_NEW"}""").code)
        assertEquals("storage", refuse(422, """{"error":"storage","reason":5}""").code)
        assertEquals("mixed", refuse(422, """{"error":"mixed"}""").code)
        assertEquals("server", refuse(422, """{"error":"other"}""").code)                    // not one of the three
        assertEquals("server", refuse(500, "{}").code)
        assertEquals("server", refuse(302, "{}").code)
    }

    @Test
    fun anAnswerThatIsNotWholeIsTheServer() {
        assertEquals("server", refuse(200, good, headers("text/html")).code)
        assertEquals("server", refuse(200, good, headers("Application/JSON")).code)          // not lower-cased by EAB either
        assertEquals("server", refuse(200, good, headers("application/jsonx")).code)         // the type exactly, not its start
        assertEquals("server", refuse(200, good, headers(null)).code)
        assertEquals("server", refuse(200, "", headers()).code)
        assertEquals("server", refuse(200, " ".repeat(8388609), headers()).code)
        // the edge itself: a whole answer of exactly 8,388,608 bytes is read, one byte more is the server's fault
        val head = good.dropLast(1) + ""","pad":""""
        val tail = "\"}"
        val padded = { size: Int -> head + " ".repeat(size - head.length - tail.length) + tail }
        assertEquals(8388608, padded(8388608).length)
        assertEquals(1, GearBlocks.parseExportResponse(200, headers(), padded(8388608).toByteArray(), 2).data.size)
        assertEquals("server", refuse(200, padded(8388609), headers()).code)
        assertEquals("server", refuse(200, "not json", headers()).code)
        assertEquals("server", refuse(200, "[1,2]", headers()).code)
        assertEquals("server", refuse(200, good.replace("SUCCESS", "PARTIAL"), headers()).code)
        assertEquals("server", refuse(200, good.replace(""""storageIncluded":false""", """"storageIncluded":"false"""")).code)
        assertEquals("server", refuse(200, good.replace(""""units":[[""", """"units":[]"""), headers()).code)           // no first list
        assertEquals("server", refuse(200, good.replace(""""units":[[{"id":1,"code":"c0001"}]]""", """"units":[[]]"""), headers()).code)
        assertEquals("server", refuse(200, good.replace(""""data":[{"code":"e1j6w","storage":false}]""", """"data":[]"""), headers()).code)
        assertEquals("server", refuse(200, good.replace(""""exclusive":[],""", ""), headers()).code)       // no exclusive list
        assertEquals("server", refuse(200, good.replace(""""exclusive":[]""", """"exclusive":{}"""), headers()).code)
        assertEquals("server", refuse(200, good.replace(""""storage":false""", """"storage":true"""), headers()).code) // rows and flag disagree
        // the flag the request went out with must be what the answer says
        assertEquals("server", refuse(200, good, headers(), includeStorage = 1).code)
        val stored = good.replace(""""storage":false""", """"storage":true""").replace(""""storageIncluded":false""", """"storageIncluded":true""")
        assertEquals("server", refuse(200, stored, headers(), includeStorage = 0).code)
        assertEquals(true, GearBlocks.parseExportResponse(200, headers(), stored.toByteArray(), 1).storageIncluded)
        assertEquals(true, GearBlocks.parseExportResponse(200, headers(), stored.toByteArray(), 2).storageIncluded)
    }

    @Test
    fun everyValidationErrorTheServerNamesIsKnown() {
        assertEquals(23, GearBlocks.VALIDATION_ERRORS.size)
        for (code in listOf("LOGIN_FRAME_INVALID", "LOGIN_MSGPACK_DEPTH", "ACCOUNT_UPDATE_ONLY", "HERO_ID_MISMATCH", "GEAR_OPTION_INVALID", "HERO_MISMATCH"))
            assertTrue(code, code in GearBlocks.VALIDATION_ERRORS)
    }
}
