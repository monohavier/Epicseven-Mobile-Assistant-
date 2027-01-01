package com.aliothmoon.maafw.gearopt.extract

/** v0.3.14. What the game's server sent to the app, kept as EAB's capture keeps it (설계 §9.3): only the two service
 *  ports, grouped by connection and by the client's frontier — the ack of each server segment — and reassembled in
 *  order, a repeated appearance counted once, a gap or a conflict refusing the whole response. Nothing is written
 *  anywhere: it lives in memory until it is sent or dropped. Open, so that a test can stand in for one that refuses. */
open class ResponseRecorder(
    private val clock: () -> Long = { System.nanoTime() / 1_000_000 },
    private val ports: Set<Int> = PORTS,
) {
    companion object {
        val PORTS = setOf(3333, 5222)
        const val WAIT_MILLIS = 120_000L
        const val RECORD_MILLIS = 300_000L
        const val MAX_PARTS = 32768
        const val MAX_GROUPS = 4096
        const val MOST_BYTES = 16 * 1024 * 1024
        const val SMALLEST_BLOCK = 16384
    }

    /** More than the capture keeps; EAB's own words for each. */
    class Overflow(message: String) : Exception(message)

    /** Which connection a segment belongs to: the server's address and port, and the app's port. */
    class Flow(val server: String, val port: Int, val clientPort: Int)

    enum class State { WAITING, RECORDING, TIMED_OUT, NO_PACKETS }

    private class Bytes {
        var data = ByteArray(4096)
        var size = 0

        fun add(more: ByteArray, from: Int, to: Int) {
            if (size + (to - from) > data.size) data = data.copyOf(maxOf(data.size * 2, size + to - from))
            System.arraycopy(more, from, data, size, to - from)
            size += to - from
        }

        fun same(at: Int, other: ByteArray, length: Int): Boolean {
            if (at + length > size) return false
            for (i in 0 until length) if (data[at + i] != other[i]) return false
            return true
        }
    }

    private val parts = LinkedHashMap<String, LinkedHashMap<Long, ByteArray>>()
    private val conflicts = HashSet<String>()
    private var segments = 0
    private var total = 0L
    private var startedAt = 0L
    var firstAt: Long? = null
        private set
    var timedOut = false
        private set
    var sawWatched = false
        private set
    var mostConnections = 0
        private set

    fun begin() {
        startedAt = clock()
    }

    /** The app made a connection: kept for the report, nothing more. */
    fun sawConnection(count: Int) {
        mostConnections = maxOf(mostConnections, count)
    }

    /** A segment the server sent. The first one on a watched port starts the recording; all are kept for five
     *  minutes after it. [Overflow] in EAB's words when there is more than the capture keeps. */
    open fun receive(flow: Flow, ack: Long, seq: Long, data: ByteArray) {
        if (flow.port !in ports || data.isEmpty()) return
        val now = clock()
        val first = firstAt
        if (first == null) {
            if (now >= startedAt + WAIT_MILLIS) return
            firstAt = now
        } else if (now >= first + RECORD_MILLIS) return
        sawWatched = true
        val key = "${flow.server}:${flow.port}:${flow.clientPort}|$ack"
        if (!parts.containsKey(key) && parts.size >= MAX_GROUPS) throw Overflow("too many responses")
        val group = parts.getOrPut(key) { LinkedHashMap() }
        if (!group.containsKey(seq)) {
            segments++
            if (segments > MAX_PARTS) throw Overflow("too many segments")
        }
        val old = group[seq] ?: EMPTY
        if (!startsWith(data, old) && !startsWith(old, data)) conflicts += key
        if (data.size > old.size) {
            total += data.size - old.size
            if (total > MOST_BYTES) throw Overflow("session size limit")
            group[seq] = data
        }
    }

    /** Where the capture stands: waiting for the first response (two minutes), recording (five minutes), or done. */
    fun state(now: Long = clock()): State {
        val first = firstAt
        return when {
            first == null && now >= startedAt + WAIT_MILLIS -> State.NO_PACKETS
            first != null && now >= first + RECORD_MILLIS -> State.TIMED_OUT.also { timedOut = true }
            first != null -> State.RECORDING
            else -> State.WAITING
        }
    }

    /** How long the recording has left by the recorder's own clock (v0.3.15; a length, never below zero, so that no
     *  reading of this clock reaches a caller on another); null while no response has come. */
    fun recordingLeft(now: Long = clock()): Long? = firstAt?.let { (it + RECORD_MILLIS - now).coerceAtLeast(0L) }

    /** Every response that is whole, in the order first seen, whatever its size. */
    fun assembled(): List<ByteArray> = parts.filter { it.key !in conflicts }.mapNotNull { join(it.value) }

    /** The responses as EAB's `blocks()` gives them: [assembled], over 16,384 bytes. */
    fun blocks(): List<ByteArray> = assembled().filter { it.size > SMALLEST_BLOCK }

    /** The segments of one response in sequence order, each after the last; null for a gap or a conflict. */
    private fun join(group: Map<Long, ByteArray>): ByteArray? {
        if (group.isEmpty()) return null
        var origin = group.keys.minOrNull()!!
        if (group.keys.maxOrNull()!! - origin > Seq.SPACE / 2) origin = group.keys.filter { it >= Seq.SPACE / 2 }.minOrNull()!!
        val out = Bytes()
        for ((seq, data) in group.entries.sortedBy { (it.key - origin) and 0xFFFFFFFFL }) {
            val offset = ((seq - origin) and 0xFFFFFFFFL).toInt()
            if (offset > out.size) return null
            val overlap = minOf(out.size - offset, data.size)
            if (!out.same(offset, data, overlap)) return null
            out.add(data, overlap, data.size)
        }
        return out.data.copyOf(out.size)
    }

    private fun startsWith(data: ByteArray, prefix: ByteArray): Boolean {
        if (prefix.size > data.size) return false
        for (i in prefix.indices) if (data[i] != prefix[i]) return false
        return true
    }

    private val EMPTY = ByteArray(0)
}
