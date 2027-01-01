package com.aliothmoon.maafw.gearopt.extract

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.security.MessageDigest
import java.util.concurrent.CancellationException
import java.util.concurrent.atomic.AtomicBoolean

/** v0.3.14: the decode server's proof of work as EAB's client solves it — SHA-256 of "<seed>:<nonce>" with the front
 *  `difficulty` bits zero, the nonce a counter in hex. The rule is added up here by hand. */
class GearProofOfWorkTest {
    private fun hex(counter: Long) = java.lang.Long.toHexString(counter)

    private fun leadingZeros(seed: String, nonce: String): Int {
        val digest = MessageDigest.getInstance("SHA-256").digest("$seed:$nonce".toByteArray(Charsets.US_ASCII))
        var zeros = 0
        outer@ for (byte in digest) for (bit in 7 downTo 0) {
            if ((byte.toInt() shr bit) and 1 == 1) break@outer
            zeros++
        }
        return zeros
    }

    @Test
    fun theFirstCounterWhoseHashStartsWithZerosIsTheNonce() {
        for ((seed, difficulty) in listOf("feedbeef" to 1, "feedbeef" to 4, "feedbeef" to 9, "feedbeef" to 12, "other" to 11, "s" to 10)) {
            var counter = 0L
            while (leadingZeros(seed, hex(counter)) < difficulty) counter++
            val nonce = GearProofOfWork.solve(seed, difficulty)
            assertEquals("$seed at $difficulty", hex(counter), nonce)                // hexadecimal, whatever the counter
            assertTrue(Regex("^[0-9A-Za-z._-]{1,64}$").matches(nonce))
        }
        // the counter is not written in decimal: 4775 is "12a7", and 12a7 is the first to pass at twelve bits
        assertEquals("12a7", GearProofOfWork.solve("feedbeef", 12))
    }

    @Test
    fun theRuleIsTheServersAndNothingElse() {
        var clear = 0L
        while (leadingZeros("seed", hex(clear)) < 1) clear++
        var set = 0L
        while (leadingZeros("seed", hex(set)) > 0) set++
        assertTrue(GearProofOfWork.valid("seed", hex(clear), 1))
        assertFalse(GearProofOfWork.valid("seed", hex(set), 1))                // the top bit is set
        assertEquals(leadingZeros("other", hex(clear)) >= 1, GearProofOfWork.valid("other", hex(clear), 1))   // the seed is part of the hash
        assertFalse(GearProofOfWork.valid("seed", hex(clear), 0))              // outside 1..32
        assertFalse(GearProofOfWork.valid("seed", hex(clear), 33))

        var three = 0L                                                              // exactly three zero bits at the front
        while (leadingZeros("seed", hex(three)) != 3) three++
        assertTrue(GearProofOfWork.valid("seed", hex(three), 3))
        assertFalse(GearProofOfWork.valid("seed", hex(three), 4))

        for (bad in listOf("", "has space", "한글", "x".repeat(65), "a:b")) assertFalse("nonce $bad", GearProofOfWork.valid("seed", bad, 1))
        val longest = "x".repeat(64)                                                // the greatest length that is taken
        assertEquals(leadingZeros("seed", longest) >= 1, GearProofOfWork.valid("seed", longest, 1))
    }

    @Test
    fun whatCannotBeAskedIsRefused() {
        assertThrows(IllegalArgumentException::class.java) { GearProofOfWork.solve("씨드", 4) }   // the seed must be ASCII
        assertThrows(IllegalArgumentException::class.java) { GearProofOfWork.solve("s", 0) }
        assertThrows(IllegalArgumentException::class.java) { GearProofOfWork.solve("s", 29) }
        val stop = AtomicBoolean(true)
        assertThrows(CancellationException::class.java) { GearProofOfWork.solve("feedbeef", 4, stop::get) }
        val goOn = AtomicBoolean(false)
        assertEquals(GearProofOfWork.solve("feedbeef", 4), GearProofOfWork.solve("feedbeef", 4, goOn::get))
    }
}
