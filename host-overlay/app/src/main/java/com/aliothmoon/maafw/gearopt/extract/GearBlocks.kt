package com.aliothmoon.maafw.gearopt.extract

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.jsonPrimitive
import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer

/** v0.3.14. A capture that cannot become a file, with the code EAB's gear management shows a message for (설계 §9.4). */
class Incomplete(val code: String, val retryAfter: Int? = null) : Exception(code)

/** The decode server's answer, checked whole: heroes (the first list), gear rows, the exclusive rows, and whether the
 *  equipment storage was among what was sent. */
class GearDecoded(
    val status: String,
    val units: List<List<JsonObject>>,
    val data: List<JsonObject>,
    val exclusive: List<JsonObject>,
    val storageIncluded: Boolean,
)

/** v0.3.14. What goes to the decode server and what comes back, as EAB's `gear_export.py` has it — written again from
 *  its rules, none of its lines: the statistical screen, the EAB1 body, and the answer's reading. */
object GearBlocks {
    /** The flag byte: 0 inventory only, 1 the storage is required, 2 the server tells whether it was there. EAB always
     *  sends 2, and so does the app. */
    const val INVENTORY_ONLY = 0
    const val REQUIRE_STORAGE = 1
    const val DETECT_STORAGE = 2

    const val SMALLEST_BLOCK = 16384
    const val LARGEST_BLOCK = 2097153
    const val SMALLEST_LOGIN = 65540
    const val MOST_BLOCKS = 6
    const val LARGEST_BODY = 3145728
    const val LARGEST_ANSWER = 8388608

    /** The server's own reasons when the login response it decoded is not one it can use. */
    val VALIDATION_ERRORS: Set<String> = setOf(
        "LOGIN_FRAME_INVALID", "LOGIN_DECOMPRESS_FAILED", "LOGIN_MSGPACK_INVALID", "LOGIN_MSGPACK_TRUNCATED", "LOGIN_MSGPACK_DEPTH",
        "LOGIN_MSGPACK_FLOAT", "LOGIN_MSGPACK_SIZE", "LOGIN_MSGPACK_KEY", "LOGIN_MSGPACK_TAG", "LOGIN_MSGPACK_TRAILING", "LOGIN_MSGPACK_UTF8",
        "LOGIN_MISSING", "LOGIN_FAILED", "ACCOUNT_MISSING", "ACCOUNT_UPDATE_ONLY", "HERO_EMPTY", "HERO_INVALID", "HERO_ID_MISMATCH",
        "GEAR_EMPTY", "GEAR_INVALID", "GEAR_ID_MISMATCH", "GEAR_OPTION_INVALID", "HERO_MISMATCH",
    )

    /** The screen that keeps unrelated data from leaving the device (EAB's `likely_game_response`): a statistical
     *  shape, not an authentication. The first 64 KB must have enough different bytes (not text), and more bytes equal
     *  256 and 512 apart than at the neighbouring offsets — but not everywhere equal (not filler). */
    fun likelyGameResponse(block: ByteArray): Boolean {
        val sample = if (block.size <= 65536) block else block.copyOf(65536)
        if (sample.size < 16385) return false
        val distinct = HashSet<Int>(256)
        for (byte in sample) distinct += byte.toInt() and 0xFF
        if (distinct.size < 224) return false

        fun matches(distance: Int): Int {
            var count = 0
            for (i in 0 until sample.size - distance) if (sample[i] == sample[i + distance]) count++
            return count
        }

        val baseline = maxOf(matches(255), matches(257))
        val low = maxOf(sample.size / 100, baseline * 2)
        val high = sample.size / 5
        for (distance in intArrayOf(256, 512)) {
            val count = matches(distance)
            if (!(count > low && count < high)) return false
        }
        return true
    }

    class Packed(val body: ByteArray, val sizes: List<Int>, val excludedUnverified: Boolean)

    /** The EAB1 body from the recorded blocks: `"EAB1"`, the flag, and each block behind its length as four bytes big
     *  endian. Blocks that are too small or too large are left out without a word; a block that does not pass the
     *  screen is left out as unverified. [Incomplete] with `limit`, `login` or `storage` as EAB says it; null when
     *  cancelled — and then nothing is returned to send. */
    fun pack(blocks: List<ByteArray>, includeStorage: Int = DETECT_STORAGE, cancelled: () -> Boolean = { false }): Packed? {
        val body = ByteArrayOutputStream()
        body.write("EAB1".toByteArray(Charsets.US_ASCII))
        body.write(includeStorage)
        val sizes = ArrayList<Int>()
        var excludedUnverified = false
        for (block in blocks) {
            if (cancelled()) return null
            val n = block.size
            if (n <= SMALLEST_BLOCK || n > LARGEST_BLOCK || (includeStorage == INVENTORY_ONLY && n < SMALLEST_LOGIN)) continue
            if (!likelyGameResponse(block)) {
                excludedUnverified = true
                continue
            }
            if (sizes.size >= MOST_BLOCKS || body.size() + 4 + n > LARGEST_BODY) throw Incomplete("limit")
            body.write(ByteBuffer.allocate(4).putInt(n).array())
            body.write(block)
            sizes += n
        }
        if (sizes.isEmpty() || sizes.maxOf { it } < SMALLEST_LOGIN) throw Incomplete("login")
        if (includeStorage == REQUIRE_STORAGE && sizes.minOf { it } >= SMALLEST_LOGIN) throw Incomplete("storage")
        if (cancelled()) return null
        return Packed(body.toByteArray(), sizes, excludedUnverified)
    }

    /** The answer of `POST /v1/gear`, read as EAB reads it: every refusal in its words, and a 200 only when it is whole
     *  and agrees with the flag the request went out with. [Incomplete] with `server` for anything else. */
    fun parseExportResponse(status: Int, headers: Map<String, String>, raw: ByteArray, includeStorage: Int?): GearDecoded {
        try {
            if (status == 401 || status == 409) throw Incomplete("signature")
            if (status == 403) throw Incomplete("setup")
            if (status == 429 || status == 503) {
                val delay = headers["retry-after"]
                val seconds = delay?.takeIf { it.length in 1..5 && it.all { ch -> ch in '0'..'9' } }?.toInt()
                throw Incomplete("limit", seconds?.coerceAtLeast(1))
            }
            val type = (headers["content-type"] ?: "").substringBefore(';').trim()
            if ((status != 200 && status != 422) || type != "application/json") throw Incomplete("server")
            if (raw.isEmpty() || raw.size > LARGEST_ANSWER) throw Incomplete("server")
            val doc = Json.parseToJsonElement(raw.decodeToString()) as? JsonObject ?: throw Incomplete("server")
            if (status == 422) {
                val error = doc.text("error")
                if (error == "mixed" || error == "storage" || error == "login") {
                    val reason = doc.text("reason")
                    throw Incomplete(if (reason != null && reason in VALIDATION_ERRORS) reason else error)
                }
                throw Incomplete("server")
            }
            val storageIncluded = (doc["storageIncluded"] as? JsonPrimitive)?.takeIf { !it.isString }?.booleanOrNull
                ?: throw Incomplete("server")
            val units = doc["units"] as? JsonArray ?: throw Incomplete("server")
            val first = units.firstOrNull() as? JsonArray ?: throw Incomplete("server")
            val data = doc["data"] as? JsonArray ?: throw Incomplete("server")
            val exclusive = doc["exclusive"] as? JsonArray ?: throw Incomplete("server")
            if (doc.text("status") != "SUCCESS" || first.isEmpty() || data.isEmpty()) throw Incomplete("server")
            // the flag the request went out with (0 or 1) must be what the answer says; with 2 the server says what it found
            if (includeStorage != null && includeStorage != DETECT_STORAGE && storageIncluded != (includeStorage == REQUIRE_STORAGE)) throw Incomplete("server")
            val rows = data.map { it as? JsonObject ?: throw Incomplete("server") }
            if (rows.any { truthy(it["storage"]) } != storageIncluded) throw Incomplete("server")
            return GearDecoded("SUCCESS", listOf(first.map { it as? JsonObject ?: throw Incomplete("server") }), rows, exclusive.map { it as? JsonObject ?: throw Incomplete("server") }, storageIncluded)
        } catch (e: Incomplete) {
            throw e
        } catch (e: Exception) {
            throw Incomplete("server")
        }
    }

    private fun JsonObject.text(key: String): String? = (this[key] as? JsonPrimitive)?.takeIf { it.isString }?.jsonPrimitive?.content

    /** What Python's `bool` makes of a JSON value: true, a number that is not zero, a text that is not empty. */
    fun truthy(value: JsonElement?): Boolean = when (value) {
        null, is JsonNull -> false
        is JsonPrimitive -> when {
            value.isString -> value.content.isNotEmpty()
            else -> value.booleanOrNull ?: ((value.content.toDoubleOrNull() ?: 0.0) != 0.0)
        }
        else -> true
    }
}
