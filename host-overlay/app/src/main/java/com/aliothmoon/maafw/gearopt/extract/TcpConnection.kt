package com.aliothmoon.maafw.gearopt.extract

import kotlin.math.max
import kotlin.math.min

/** v0.3.14. One TCP connection as the relay keeps it (설계 §9.3): the app's kernel on one side and the relay acting as
 *  the server's side towards it — hand-shake, in-order data, acknowledgements, the app's window, retransmission, FIN
 *  and RST. No window scaling, no SACK, no timestamps: the window is at most 64 KB, enough for the game's answers and
 *  only while an extraction runs. Everything here runs on the relay's one thread; the server's bytes and its end come
 *  in through [offer] and [endOfStream], and what goes to the app waits in [toTun] for the engine. */
class TcpConnection(
    private val client: ByteArray,
    private val server: ByteArray,
    private val serverPort: Int,
    private val clientPort: Int,
    private val iss: Long,
    private val clock: () -> Long,
    private val onSent: (ack: Long, seq: Long, data: ByteArray) -> Unit = { _, _, _ -> },
) {
    companion object {
        /** What the relay holds for the server before the app must wait: more than a window, so a full window is always open. */
        const val RECEIVE_CAPACITY = 192 * 1024
        const val MOST_WINDOW = 65535
        const val RTO = 300L
        const val MAX_RTO = 8_000L
        const val MAX_RETRIES = 10
        const val PERSIST = 1_000L
        const val IDLE = 120_000L
        const val LINGER = 4_000L
        private val EMPTY = ByteArray(0)
    }

    enum class Phase { CONNECTING, SYN_RECEIVED, ESTABLISHED, ENDED, CLOSED }

    var phase = Phase.CONNECTING
        private set

    /** App bytes for the engine to hand the server, in order; [shutdown] after the app's own FIN. */
    val appData = ArrayDeque<ByteArray>()
    var shutdown = false
        private set

    /** Packets for the engine to write to the tun, in order; emptied by the engine. */
    val toTun = ArrayList<ByteArray>()

    private var refused = false
    private var rcvNxt = 0L
    private var sndUna = 0L
    private var sndNxt = 0L
    private var peerWindowEnd = 0L
    private val chunks = ArrayDeque<ByteArray>()
    private var headStart = 0
    private var buffered = 0L
    private var queued = 0
    private var eof = false
    private var finSent = false
    private var appFin = false
    private var finAcked = false
    private var lingerUntil = 0L
    private var timerOn = false
    private var timerAt = 0L
    private var rto = RTO
    private var retries = 0
    private var probing = false
    private var persistAt = 0L
    private var lastActive = 0L

    private val unsent: Long get() = buffered - (sndNxt - sndUna)
    private val window: Long get() = max(0L, peerWindowEnd - sndNxt)
    private val advertised: Int get() = (RECEIVE_CAPACITY - queued).coerceIn(0, MOST_WINDOW)

    /** The app's SYN: remembered. The SYN-ACK waits until the server took the connection. */
    fun open(syn: Ip4.Segment, now: Long) {
        rcvNxt = syn.seq + 1
        sndUna = iss + 1
        sndNxt = iss + 1
        lastActive = now
    }

    /** The server took the connection: the SYN-ACK goes out. */
    fun connected(now: Long) {
        if (phase != Phase.CONNECTING) return
        phase = Phase.SYN_RECEIVED
        retries = 0
        rto = RTO
        lastActive = now
        emit(iss, rcvNxt, Ip4.SYN or Ip4.ACK, MOST_WINDOW, EMPTY, now)
        timerAt = now + rto
    }

    /** The server did not take it: the hand-shake is still answered and then reset, which the app takes for a refusal. */
    fun notConnected(now: Long) {
        if (phase != Phase.CONNECTING) return
        refused = true
        connected(now)
    }

    /** A segment from the app. */
    fun onSegment(segment: Ip4.Segment, now: Long) {
        if (phase == Phase.ENDED || phase == Phase.CLOSED) {
            // after the end the app may ask again: its FIN is answered while the connection lingers, so its kernel does not wait
            if (segment.flags and Ip4.RST == 0 && segment.flags and Ip4.FIN != 0 && now < lingerUntil) acknowledge(now)
            return
        }
        if (segment.flags and Ip4.RST != 0) {
            close()
            return
        }
        if (phase == Phase.CONNECTING) return
        val seq = Seq.unwrap(segment.seq, rcvNxt)
        val ack = Seq.unwrap(segment.ack, sndNxt)
        if (segment.flags and Ip4.SYN != 0) return
        if (phase == Phase.SYN_RECEIVED) {
            if (segment.flags and Ip4.ACK == 0 || ack != sndNxt) return
            phase = Phase.ESTABLISHED
            retries = 0
            rto = RTO
            if (refused) {
                reset(now)
                return
            }
        }
        lastActive = now
        // what the app acknowledges goes first, whatever the segment's own place in the sequence: an acknowledgement
        // is worth as much in a repeat as in order
        if (segment.flags and Ip4.ACK != 0) {
            if (ack > sndUna && ack <= sndNxt) {
                dropAcked(ack - sndUna)
                sndUna = ack
                retries = 0
                rto = RTO
                if (finSent && ack == sndNxt) finAcked = true
                if (ack == sndNxt) timerOn = false else timerAt = now + rto
            }
            peerWindowEnd = max(peerWindowEnd, ack + segment.window)
        }
        val length = segment.payload.size
        val fin = segment.flags and Ip4.FIN != 0
        if (length > 0 || fin) {
            val end = seq + length + (if (fin) 1 else 0)
            if (end <= rcvNxt) {
                acknowledge(now)                                     // all of it taken before: a repeat, or a keep-alive's probe
            } else if (seq > rcvNxt) {
                acknowledge(now)                                     // out of order: the app's kernel will send it again
            } else {
                val offset = (rcvNxt - seq).coerceAtLeast(0)
                val data = segment.payload.copyOfRange(offset.toInt(), length)
                if (queued + data.size > RECEIVE_CAPACITY) {
                    acknowledge(now)
                } else {
                    if (data.isNotEmpty()) {                                           // the FIN on its own brings nothing
                        appData.addLast(data)
                        queued += data.size
                        rcvNxt += data.size
                    }
                    if (fin && seq + length == rcvNxt) {
                        rcvNxt += 1
                        appFin = true
                        shutdown = true
                    }
                    acknowledge(now)
                }
            }
        }
        if (appFin && finAcked) finish(now) else flush(now)
    }

    /** The engine handed [count] app bytes to the server. */
    fun taken(count: Int) {
        queued -= count
    }

    /** Bytes the server sent, in order. */
    fun offer(data: ByteArray, now: Long) {
        if (phase != Phase.ESTABLISHED || eof || data.isEmpty()) return
        chunks.addLast(data)
        buffered += data.size
        flush(now)
    }

    /** The server will send nothing more: a FIN after what it sent. */
    fun endOfStream(now: Long) {
        if (phase != Phase.ESTABLISHED || eof) return
        eof = true
        flush(now)
    }

    /** The engine's clock: retransmissions, window probes, and whether the connection is still worth keeping. */
    fun tick(now: Long): Boolean {
        when (phase) {
            Phase.CLOSED -> return false
            Phase.CONNECTING -> return now - lastActive < IDLE
            Phase.SYN_RECEIVED -> {
                if (now < timerAt) return true
                if (++retries > MAX_RETRIES) {
                    close()
                    return false
                }
                emit(iss, rcvNxt, Ip4.SYN or Ip4.ACK, MOST_WINDOW, EMPTY, now)
                timerAt = now + rto
                rto = min(rto * 2, MAX_RTO)
                return true
            }
            Phase.ENDED -> return now < lingerUntil
            Phase.ESTABLISHED -> {}
        }
        if (sndNxt > sndUna) {
            if (timerOn && now >= timerAt) {
                if (retries >= MAX_RETRIES) {
                    reset(now)
                    return false
                }
                retransmit(now)
            }
        } else if (unsent > 0 && window <= 0L) {
            if (probing && now >= persistAt) {
                probe(now)
                persistAt = now + PERSIST
            }
        }
        if (now - lastActive >= IDLE) {
            reset(now)
            return false
        }
        return true
    }

    private fun flush(now: Long) {
        var room = window
        while (unsent > 0 && room > 0) {
            val count = min(min(Ip4.MSS.toLong(), unsent), room).toInt()
            val finHere = eof && count.toLong() == unsent                   // the end rides on the last of the bytes
            transmit(sndNxt, count, Ip4.PSH or Ip4.ACK or (if (finHere) Ip4.FIN else 0), now)
            sndNxt += count
            room -= count
            if (finHere) {
                finSent = true
                sndNxt += 1
            }
        }
        if (unsent == 0L && eof && !finSent) {
            finSent = true
            emit(sndNxt, rcvNxt, Ip4.FIN or Ip4.ACK, advertised, EMPTY, now)
            sndNxt += 1
            if (!timerOn) {
                timerOn = true
                timerAt = now + rto
            }
        }
        // waiting behind a shut window: asked about again every second, until it opens
        if (unsent > 0 && window <= 0L) {
            if (!probing) {
                probing = true
                persistAt = now + PERSIST
            }
        } else probing = false
    }

    private fun transmit(seq: Long, count: Int, flags: Int, now: Long) {
        val payload = gather(seq - sndUna, count)
        emit(seq, rcvNxt, flags, advertised, payload, now)
        if (!timerOn) {
            timerOn = true
            timerAt = now + rto
        }
    }

    /** The oldest unacknowledged bytes again, and a longer wait next time. */
    private fun retransmit(now: Long) {
        val outstanding = sndNxt - sndUna
        val count = min(min(Ip4.MSS.toLong(), outstanding), buffered).toInt()
        if (count > 0) {
            val end = count.toLong() == outstanding
            emit(sndUna, rcvNxt, Ip4.PSH or Ip4.ACK or (if (end && finSent) Ip4.FIN else 0), advertised, gather(0, count), now)
        } else if (finSent) {
            emit(sndUna, rcvNxt, Ip4.FIN or Ip4.ACK, advertised, EMPTY, now)
        }
        timerAt = now + rto
        rto = min(rto * 2, MAX_RTO)
        retries++
    }

    /** The window is shut: one byte of what is waiting again, to be told when it opens. */
    private fun probe(now: Long) {
        if (buffered > 0) emit(sndNxt, rcvNxt, Ip4.PSH or Ip4.ACK, advertised, gather(sndNxt - sndUna, 1), now)
        else emit(sndUna - 1, rcvNxt, Ip4.ACK, advertised, EMPTY, now)
    }

    private fun acknowledge(now: Long) = emit(sndNxt, rcvNxt, Ip4.ACK, advertised, EMPTY, now)

    private fun reset(now: Long) {
        emit(sndNxt, rcvNxt, Ip4.RST or Ip4.ACK, 0, EMPTY, now)
        close()
    }

    private fun finish(now: Long) {
        phase = Phase.ENDED
        lingerUntil = now + LINGER
    }

    private fun close() {
        phase = Phase.CLOSED
    }

    private fun emit(seq: Long, ack: Long, flags: Int, window: Int, data: ByteArray, now: Long) {
        toTun.add(Ip4.tcp(server, client, serverPort, clientPort, Seq.wrap(seq), Seq.wrap(ack), flags, window, data))
        if (data.isNotEmpty()) onSent(Seq.wrap(ack), Seq.wrap(seq), data)
    }

    private fun dropAcked(count: Long) {
        var left = count
        while (left > 0 && chunks.isNotEmpty()) {
            val available = (chunks.first().size - headStart).toLong()
            if (left < available) {
                headStart += left.toInt()
                left = 0
            } else {
                left -= available
                chunks.removeFirst()
                headStart = 0
            }
        }
        buffered -= count
    }

    /** [count] bytes of what is buffered, [at] bytes after the first unacknowledged one. */
    private fun gather(at: Long, count: Int): ByteArray {
        val out = ByteArray(count)
        var skip = at.toInt()
        var done = 0
        var index = 0
        var start = headStart
        while (done < count && index < chunks.size) {
            val chunk = chunks[index]
            val available = chunk.size - start
            if (skip >= available) {
                skip -= available
                index++
                start = 0
                continue
            }
            val take = min(count - done, available - skip)
            System.arraycopy(chunk, start + skip, out, done, take)
            done += take
            skip = 0
            index++
            start = 0
        }
        return out
    }
}
