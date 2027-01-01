package com.aliothmoon.maafw.gearopt.extract

import java.security.MessageDigest
import java.util.concurrent.CancellationException

/** v0.3.14. The decode server's proof of work, as EAB's client solves it (설계 §9.4): SHA-256 of "<seed>:<nonce>"
 *  with at least `difficulty` zero bits at the front, the nonce a counter in hexadecimal. Nothing here is EAB's code;
 *  the rule is read from its `gear_enrollment.py` and written again. */
object GearProofOfWork {
    private val NONCE = Regex("^[0-9A-Za-z._-]{1,64}$")

    /** The most that is solved. The server may ask for up to 32; beyond 28 the wait is not worth anyone's time. */
    const val MAX_DIFFICULTY = 28
    const val MAX_ITERATIONS = 1 shl 28

    private fun digest(seed: String, nonce: String): ByteArray =
        MessageDigest.getInstance("SHA-256").digest("$seed:$nonce".toByteArray(Charsets.US_ASCII))

    private fun leadingZeros(digest: ByteArray): Int {
        var zeros = 0
        for (byte in digest) {
            val value = byte.toInt() and 0xFF
            if (value == 0) {
                zeros += 8
                continue
            }
            var bit = 7
            while ((value shr bit) and 1 == 0) {
                zeros++
                bit--
            }
            break
        }
        return zeros
    }

    /** The server's rule and nothing else: the seed and the nonce as written, the difficulty within 1..32. */
    fun valid(seed: String, nonce: String, difficulty: Int): Boolean =
        difficulty in 1..32 && NONCE.matches(nonce) && leadingZeros(digest(seed, nonce)) >= difficulty

    /** The first counter whose hash passes. [CancellationException] when [cancelled] says so (asked every 4096 tries);
     *  [IllegalArgumentException] for a seed that is not ASCII or a difficulty outside 1..28, as EAB's solver refuses
     *  them; [IllegalStateException] when the counters run out. */
    fun solve(seed: String, difficulty: Int, cancelled: () -> Boolean = { false }): String {
        require(seed.all { it.code in 0..127 }) { "invalid pow seed" }
        require(difficulty in 1..MAX_DIFFICULTY) { "unsupported pow difficulty" }
        val prefix = "$seed:".toByteArray(Charsets.US_ASCII)
        val sha = MessageDigest.getInstance("SHA-256")
        var counter = 0L
        while (counter < MAX_ITERATIONS) {
            if (counter and 4095L == 0L && cancelled()) throw CancellationException("proof of work")
            val nonce = java.lang.Long.toHexString(counter)
            if (leadingZeros(sha.digest(prefix + nonce.toByteArray(Charsets.US_ASCII))) >= difficulty) return nonce
            counter++
        }
        throw IllegalStateException("pow exhausted")
    }
}
