package com.aliothmoon.maafw.gearopt.extract

import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.security.SecureRandom
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import timber.log.Timber
import kotlin.concurrent.thread

/** v0.3.14. The tun as the relay sees it: packets come out of [read], packets the app is to receive go into [write]. */
interface Tun {
    /** The next packet from the app, or null when the tun is closed. Blocks until there is one. */
    fun read(): ByteArray?

    fun write(packet: ByteArray)
}

/** v0.3.14. The local relay between the app's tun and the network (설계 §9.3). One thread reads the tun and hands
 *  packets to the engine; the engine keeps every connection, feeds it the server's bytes, writes what it asks for
 *  back into the tun, and asks the recorder what the server sent on the two service ports. Only IPv4, only TCP and
 *  UDP; nothing is changed on the way. */
class TunRelay(
    private val tun: Tun,
    private val sockets: Sockets,
    val recorder: ResponseRecorder = ResponseRecorder(),
    private val random: () -> Long = { SECURE.nextLong() },
    private val clock: () -> Long = { System.nanoTime() / 1_000_000 },
    private val onState: (ResponseRecorder.State) -> Unit = {},
    /** The engine's own end — the recorder's limits, a socket's failure — which is nobody's doing by time or by hand. */
    private val onFailed: (Exception) -> Unit = {},
) : AutoCloseable {
    companion object {
        const val MOST_CONNECTIONS = 64
        const val MOST_FLOWS = 64
        const val UDP_IDLE = 30_000L

        /** QUIC's port: not carried, so the app falls back to TCP, which the relay reads. */
        const val BLOCKED_DATAGRAM_PORT = 443
        private const val POLL = 20L
        private const val JOIN_MILLIS = 2_000L
        private val SECURE = SecureRandom()
        private val EMPTY = ByteArray(0)
    }

    private class Entry(val connection: TcpConnection, val upstream: Upstream, var shutdownSent: Boolean = false, var closed: Boolean = false)

    private class Flow(val socket: DatagramSocket, val app: ByteArray, val appPort: Int, val server: ByteArray, val serverPort: Int, var lastUsed: Long)

    private val fromTun = LinkedBlockingQueue<ByteArray>()
    private val connections = LinkedHashMap<String, Entry>()
    private val flows = LinkedHashMap<String, Flow>()
    @Volatile
    var running = false
        private set
    private var stateSent: ResponseRecorder.State? = null
    private var engine: Thread? = null
    private var closed = false

    val connectionCount: Int get() = connections.size

    /** The UDP flows kept at the moment. */
    val flowCount: Int get() = flows.size

    /** Starts the two threads. [onState] is told when the capture is over by time. */
    fun start() {
        check(!running)
        closed = false
        running = true
        recorder.begin()
        thread(name = "eab-gear-tun-read", isDaemon = true) {
            try {
                while (running) fromTun.put(tun.read() ?: break)
            } catch (e: Exception) {
                // the tun's end — said, for a reader that ends at its start is otherwise invisible
                Timber.w(e, "the gear capture's reader ended")
            }
        }
        engine = thread(name = "eab-gear-relay", isDaemon = true) { loop() }
    }

    private fun loop() {
        try {
            while (running) {
                val now = clock()
                fromTun.poll(POLL, TimeUnit.MILLISECONDS)?.let { handle(it, now) }
                service(now)
                val state = recorder.state(now)
                if (state != stateSent && (state == ResponseRecorder.State.TIMED_OUT || state == ResponseRecorder.State.NO_PACKETS)) {
                    stateSent = state
                    onState(state)
                    return
                }
            }
        } catch (e: Exception) {
            if (running) onFailed(e)              // told, never swallowed: the capture is over and nothing was sent
        } finally {
            shut()
        }
    }

    private fun handle(packet: ByteArray, now: Long) {
        val segment = Ip4.parse(packet) ?: return
        if (segment.protocol == Ip4.UDP) {
            datagram(segment, now)
            return
        }
        if (segment.protocol != Ip4.TCP) return
        val key = "${segment.sourcePort}>${address(segment.destination)}:${segment.destinationPort}"
        val entry = connections[key]
        if (segment.flags and Ip4.SYN != 0 && segment.flags and Ip4.ACK == 0) {
            if (entry != null) return                                                   // the SYN again: the connection's own timer answers
            if (connections.size >= MOST_CONNECTIONS) {
                tun.write(Ip4.tcp(segment.destination, segment.source, segment.destinationPort, segment.sourcePort, segment.ack,
                    Seq.wrap(segment.seq + 1), Ip4.RST or Ip4.ACK, 0, EMPTY))
                return
            }
            val flow = ResponseRecorder.Flow(address(segment.destination), segment.destinationPort, segment.sourcePort)
            val connection = TcpConnection(segment.source, segment.destination, segment.destinationPort, segment.sourcePort,
                Seq.wrap(random()), clock) { ack, seq, data -> recorder.receive(flow, ack, seq, data) }
            connection.open(segment, now)
            connections[key] = Entry(connection, sockets.stream(segment.destination, segment.destinationPort))
            recorder.sawConnection(connections.size)
            return
        }
        if (entry == null) {
            // a connection the relay does not keep: refused at once, so the app's kernel does not wait for an answer
            if (segment.flags and Ip4.RST == 0) {
                val length = segment.payload.size + if (segment.flags and Ip4.FIN != 0) 1 else 0
                tun.write(Ip4.tcp(segment.destination, segment.source, segment.destinationPort, segment.sourcePort, segment.ack,
                    Seq.wrap(segment.seq + length), Ip4.RST or Ip4.ACK, 0, EMPTY))
            }
            return
        }
        entry.connection.onSegment(segment, now)
    }

    private fun service(now: Long) {
        val iterator = connections.entries.iterator()
        while (iterator.hasNext()) {
            val entry = iterator.next().value
            val connection = entry.connection
            val upstream = entry.upstream
            if (connection.phase == TcpConnection.Phase.CONNECTING) {
                when {
                    upstream.refused -> connection.notConnected(now)
                    upstream.connected -> connection.connected(now)
                }
            }
            if (upstream.connected) {
                while (true) {
                    val data = connection.appData.removeFirstOrNull() ?: break
                    upstream.send(data)
                    connection.taken(data.size)
                }
                if (connection.shutdown && connection.appData.isEmpty() && !entry.shutdownSent) {
                    upstream.shutdownOutput()
                    entry.shutdownSent = true
                }
                while (true) {
                    val data = upstream.received.poll() ?: break
                    connection.offer(data, now)
                }
                if (upstream.ended) connection.endOfStream(now)
            }
            val keep = connection.tick(now)
            for (sent in connection.toTun) tun.write(sent)
            connection.toTun.clear()
            val phase = connection.phase
            if (phase == TcpConnection.Phase.CLOSED || !keep && phase != TcpConnection.Phase.ENDED) {
                upstream.close()
                iterator.remove()
            } else if (phase == TcpConnection.Phase.ENDED) {
                if (!entry.closed) {
                    upstream.close()
                    entry.closed = true
                }
                if (!keep) iterator.remove()
            }
        }
        val reap = flows.entries.iterator()
        while (reap.hasNext()) {
            val flow = reap.next().value
            if (now - flow.lastUsed >= UDP_IDLE) {
                flow.socket.close()
                reap.remove()
            }
        }
    }

    private fun datagram(segment: Ip4.Segment, now: Long) {
        if (segment.destinationPort == BLOCKED_DATAGRAM_PORT) return
        val key = "${segment.sourcePort}>${address(segment.destination)}:${segment.destinationPort}"
        var flow = flows[key]
        if (flow == null) {
            if (flows.size >= MOST_FLOWS) return
            val socket = sockets.datagram()
            try {
                socket.connect(InetAddress.getByAddress(segment.destination), segment.destinationPort)
            } catch (e: Exception) {
                socket.close()
                return
            }
            flow = Flow(socket, segment.source, segment.sourcePort, segment.destination, segment.destinationPort, now)
            flows[key] = flow
            val made = flow
            thread(name = "eab-gear-datagram", isDaemon = true) {
                val buffer = ByteArray(65_507)
                try {
                    while (!made.socket.isClosed) {
                        val packet = DatagramPacket(buffer, buffer.size)
                        made.socket.receive(packet)
                        if (packet.length > 0) tun.write(Ip4.udp(made.server, made.app, made.serverPort, made.appPort, buffer.copyOf(packet.length)))
                    }
                } catch (e: Exception) {
                    // the flow's end
                }
            }
        }
        flow.lastUsed = now
        try {
            flow.socket.send(DatagramPacket(segment.payload, segment.payload.size, InetAddress.getByAddress(segment.destination), segment.destinationPort))
        } catch (e: Exception) {
            // a datagram is allowed to be lost
        }
    }

    /** Stops the engine and closes every socket, and has stopped by the time it returns: nothing touches the recorder
     *  after it, so what was recorded may be read. Called a second time, or by the engine itself, it does no more. */
    override fun close() {
        shut()
        // the engine is waited for here unless it is the one calling
        engine?.let { if (it !== Thread.currentThread()) it.join(JOIN_MILLIS) }
    }

    @Synchronized
    private fun shut() {
        if (closed) return
        closed = true
        running = false
        for (entry in connections.values) entry.upstream.close()
        connections.clear()
        for (flow in flows.values) flow.socket.close()
        flows.clear()
    }

    private fun address(bytes: ByteArray): String = bytes.joinToString(".") { (it.toInt() and 0xFF).toString() }
}
