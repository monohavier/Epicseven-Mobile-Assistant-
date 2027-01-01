package com.aliothmoon.maafw.gearopt.extract

import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.util.concurrent.CompletableFuture
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicLong
import kotlin.concurrent.thread

/** v0.3.14: the relay end to end on the JVM — a fake tun, the app's kernel played by the test, and real sockets on the
 *  loopback for the server. What the server sends must reach the app byte for byte, what the app sends must reach the
 *  server, and the recorder must hold the server's answer as EAB's capture would. */
class TunRelayTest {
    private val app = byteArrayOf(10, 111, 222.toByte(), 1)
    private val loopback = byteArrayOf(127, 0, 0, 1)
    private val tun = FakeTun()
    private val now = AtomicLong(0)
    private val states = ArrayList<ResponseRecorder.State>()
    private val relays = ArrayList<TunRelay>()
    private val peers = ArrayList<AutoCloseable>()
    private val sockets = object : Sockets {
        override fun stream(host: ByteArray, port: Int): Upstream = SocketUpstream(host, port) {}
        override fun datagram(): DatagramSocket = DatagramSocket()
    }

    @After
    fun stop() {
        for (relay in relays) relay.close()
        tun.close()
        for (peer in peers.reversed()) peer.close()
    }

    private class FakeTun : Tun {
        val fromApp = LinkedBlockingQueue<ByteArray>()
        val toApp = LinkedBlockingQueue<ByteArray>()
        val written = java.util.concurrent.CopyOnWriteArrayList<ByteArray>()
        @Volatile
        var closed = false

        override fun read(): ByteArray? {
            val packet = fromApp.take()
            return if (closed) null else packet
        }

        override fun write(packet: ByteArray) {
            written += packet
            toApp.put(packet)
        }

        fun close() {
            closed = true
            fromApp.put(ByteArray(0))
        }
    }

    /** The app's kernel, as far as the relay can tell: it opens, sends, acknowledges and closes. */
    private inner class FakeApp(val port: Int, val serverPort: Int) {
        private var sndNxt = 100_000L + port
        private var rcvNxt = 0L
        val received = ByteArrayOutputStream()
        @Volatile
        var reset = false
        @Volatile
        var finished = false
        @Volatile
        var synAck: Ip4.Segment? = null

        fun syn() {
            tun.fromApp.put(Ip4.tcp(app, loopback, port, serverPort, sndNxt, 0, Ip4.SYN, 65535, ByteArray(0)))
            sndNxt += 1
        }

        fun send(data: ByteArray) {
            tun.fromApp.put(Ip4.tcp(app, loopback, port, serverPort, sndNxt, rcvNxt, Ip4.PSH or Ip4.ACK, 65535, data))
            sndNxt += data.size
        }

        fun fin() {
            tun.fromApp.put(Ip4.tcp(app, loopback, port, serverPort, sndNxt, rcvNxt, Ip4.FIN or Ip4.ACK, 65535, ByteArray(0)))
            sndNxt += 1
        }

        private fun acknowledge() = tun.fromApp.put(Ip4.tcp(app, loopback, port, serverPort, sndNxt, rcvNxt, Ip4.ACK, 65535, ByteArray(0)))

        /** Answers everything the relay wrote to this app's port, as a kernel would. What it answered is returned. */
        fun step(): List<Ip4.Segment> {
            val seen = ArrayList<Ip4.Segment>()
            while (true) {
                val packet = tun.toApp.poll() ?: break
                val segment = Ip4.parse(packet)!!
                if (segment.destinationPort != port) continue                               // another app's
                seen += segment
                when {
                    segment.flags and Ip4.RST != 0 -> reset = true
                    segment.flags and Ip4.SYN != 0 -> {
                        synAck = segment
                        rcvNxt = segment.seq + 1
                        acknowledge()
                    }
                    segment.flags and Ip4.FIN != 0 -> {
                        received.write(segment.payload)
                        rcvNxt = segment.seq + segment.payload.size + 1
                        finished = true
                        acknowledge()
                    }
                    segment.payload.isNotEmpty() -> {
                        received.write(segment.payload)
                        rcvNxt = segment.seq + segment.payload.size
                        acknowledge()
                    }
                }
            }
            return seen
        }

        fun receive(count: Int): ByteArray {
            await("the app got $count bytes, has ${received.size()}") { step(); received.size() >= count }
            return received.toByteArray()
        }

        val established get() = synAck != null
    }

    private fun await(what: String, timeout: Long = 15_000, condition: () -> Boolean) {
        val deadline = System.currentTimeMillis() + timeout
        while (!condition()) {
            if (System.currentTimeMillis() > deadline) throw AssertionError("timed out waiting for $what")
            Thread.sleep(5)
        }
    }

    private fun relay(recorder: ResponseRecorder, clock: () -> Long = { System.nanoTime() / 1_000_000 }) =
        TunRelay(tun, sockets, recorder, random = { 0x1234_5678L + relays.size }, clock = clock, onState = { states += it }).also { relays += it }

    private fun app(port: Int) = FakeApp(40_000 + (peers.size * 7) + 3, port)

    /** A server on the loopback that answers however [serve] says. */
    private fun peer(serve: (Socket) -> Unit): Int {
        val server = ServerSocket(0, 8, InetAddress.getByAddress(loopback))
        peers += server
        thread(isDaemon = true) { runCatching { server.accept().use(serve) } }
        return server.localPort
    }

    private fun readFully(input: InputStream, count: Int): ByteArray {
        val out = ByteArray(count)
        var at = 0
        while (at < count) {
            val read = input.read(out, at, count - at)
            if (read < 0) throw AssertionError("the server saw the end after $at of $count bytes")
            at += read
        }
        return out
    }

    private fun answer(size: Int) = ByteArray(size) { ((it * 7 + it / 256 * 13) and 0xFF).toByte() }

    @Test
    fun aConnectionIsRelayedWholeAndTheServersAnswerIsRecorded() {
        val request = ByteArray(70000)
        val seenRequest = CompletableFuture<ByteArray>()
        val port = peer { socket ->
            seenRequest.complete(readFully(socket.getInputStream(), 8))
            socket.getOutputStream().use { it.write(request); it.flush() }
        }
        val recorder = ResponseRecorder(ports = setOf(port))
        val relay = relay(recorder)
        relay.start()
        val app = app(port)
        app.syn()
        await("the hand-shake") { app.step(); app.established }
        val synAck = app.synAck!!
        assertEquals(Ip4.SYN or Ip4.ACK, synAck.flags)
        assertArrayEquals(loopback, synAck.source)
        assertArrayEquals(this.app, synAck.destination)
        app.send("give me!".toByteArray())
        assertArrayEquals("give me!".toByteArray(), seenRequest.get(15, TimeUnit.SECONDS))
        assertArrayEquals(request, app.receive(70000))
        await("the app seeing the server's end") { app.step(); app.finished }
        await("the recorder's block") { recorder.blocks().size == 1 }
        assertArrayEquals(request, recorder.blocks().single())
        assertFalse(recorder.timedOut)
        // every packet the relay wrote was a whole IPv4 packet with both checksums right
        relay.close()
        assertTrue(tun.written.size > 50)
        for (packet in tun.written) {
            assertTrue(Ip4.ipChecksumHolds(packet))
            assertTrue(Ip4.tcpChecksumHolds(packet))
            assertEquals(packet.size, Ip4.u16(packet, 2))
        }
    }

    @Test
    fun aServerOnAnotherPortIsRelayedButNotRecorded() {
        val port = peer { socket ->
            readFully(socket.getInputStream(), 2)
            socket.getOutputStream().use { it.write(answer(20000)) }
        }
        val recorder = ResponseRecorder()
        val relay = relay(recorder)
        relay.start()
        val app = app(port)
        app.syn()
        await("the hand-shake") { app.step(); app.established }
        app.send("hi".toByteArray())
        assertArrayEquals(answer(20000), app.receive(20000))
        await("the end") { app.step(); app.finished }
        assertTrue(recorder.blocks().isEmpty())
        assertNull(recorder.firstAt)
        assertFalse(recorder.sawWatched)
    }

    @Test
    fun aRefusedServerIsAnsweredWithTheHandShakeAndThenAReset() {
        val free = ServerSocket(0, 1, InetAddress.getByAddress(loopback))
        val port = free.localPort
        free.close()
        val relay = relay(ResponseRecorder())
        relay.start()
        val app = app(port)
        app.syn()
        await("the hand-shake") { app.step(); app.established }
        await("the reset") { app.step(); app.reset }
        await("the connection dropped") { relay.connectionCount == 0 }
        assertEquals(0, app.received.size())
    }

    @Test
    fun theAppsCloseAndTheServersCloseAreBothCarried() {
        val seenEnd = CompletableFuture<Long>()
        val port = peer { socket ->
            val input = socket.getInputStream()
            assertEquals("bye", String(readFully(input, 3)))
            var at = 0L
            while (input.read() >= 0) at++                                                  // the app's FIN, carried through
            seenEnd.complete(at)
            socket.getOutputStream().use { it.write("ok".toByteArray()) }
        }
        val relay = relay(ResponseRecorder())
        relay.start()
        val app = app(port)
        app.syn()
        await("the hand-shake") { app.step(); app.established }
        app.send("bye".toByteArray())
        app.fin()
        assertArrayEquals("ok".toByteArray(), app.receive(2))
        await("the app seeing the server's end") { app.step(); app.finished }
        assertEquals(0L, seenEnd.get(15, TimeUnit.SECONDS))
        await("the relay letting go") { relay.connectionCount == 0 }
    }

    @Test
    fun datagramsGoBothWaysAndQuicsPortDoesNot() {
        val dns = DatagramSocket(0, InetAddress.getByAddress(loopback))
        peers += dns
        val got = CompletableFuture<String>()
        thread(isDaemon = true) {
            val buffer = ByteArray(100)
            val packet = DatagramPacket(buffer, buffer.size)
            dns.receive(packet)
            got.complete(String(buffer, 0, packet.length))
            dns.send(DatagramPacket("answer".toByteArray(), 6, packet.socketAddress))
        }
        val relay = relay(ResponseRecorder())
        relay.start()
        tun.fromApp.put(Ip4.udp(app, loopback, 40_123, dns.localPort, "query".toByteArray()))
        assertEquals("query", got.get(15, TimeUnit.SECONDS))
        var reply: Ip4.Segment? = null
        await("the datagram's answer") {
            val packet = tun.toApp.poll() ?: return@await false
            reply = Ip4.parse(packet)!!
            true
        }
        assertEquals(Ip4.UDP, reply!!.protocol)
        assertEquals("answer", String(reply!!.payload))
        assertEquals(40_123, reply!!.destinationPort)
        assertEquals(dns.localPort, reply!!.sourcePort)
        assertArrayEquals(loopback, reply!!.source)
        assertArrayEquals(app, reply!!.destination)
        // QUIC's port is not carried: nothing comes back, and no flow is kept
        await("the first flow kept") { relay.flowCount == 1 }
        tun.fromApp.put(Ip4.udp(app, loopback, 40_124, 443, "quic".toByteArray()))
        assertNull(tun.toApp.poll(400, TimeUnit.MILLISECONDS))
        Thread.sleep(100)
        assertEquals("only the DNS flow", 1, relay.flowCount)
        assertEquals(0, relay.connectionCount)
    }

    @Test
    fun aSegmentOfAConnectionTheRelayDoesNotKeepIsRefused() {
        val free = ServerSocket(0, 1, InetAddress.getByAddress(loopback))
        val port = free.localPort
        free.close()
        val relay = relay(ResponseRecorder())
        relay.start()
        // data for a connection that was never opened through the relay, or that it let go already
        tun.fromApp.put(Ip4.tcp(app, loopback, 40_777, port, 5000, 6000, Ip4.PSH or Ip4.ACK, 65535, "orphan".toByteArray()))
        val reply = ArrayList<Ip4.Segment>()
        await("the reset") {
            val packet = tun.toApp.poll() ?: return@await false
            reply += Ip4.parse(packet)!!
            true
        }
        val reset = reply.single()
        assertEquals(Ip4.RST or Ip4.ACK, reset.flags)
        assertEquals(6000L, reset.seq)                                                 // what the app expected of the other side
        assertEquals(5000L + "orphan".length, reset.ack)
        assertEquals(port, reset.sourcePort)
        assertEquals(40_777, reset.destinationPort)
        // and a reset of its own is not answered
        tun.fromApp.put(Ip4.tcp(app, loopback, 40_777, port, 5000, 6000, Ip4.RST, 0, ByteArray(0)))
        assertNull(tun.toApp.poll(300, TimeUnit.MILLISECONDS))
        assertEquals(0, relay.connectionCount)
    }

    @Test
    fun nothingOnTheServicePortsForTwoMinutesEndsTheCapture() {
        val recorder = ResponseRecorder(clock = now::get, ports = setOf(3333))
        val relay = relay(recorder, clock = now::get)
        relay.start()
        val app = app(3333)
        app.syn()                                                                           // a connection the game made
        await("the hand-shake's answer or its refusal") { app.step(); app.established || app.reset }
        now.set(119_999)
        Thread.sleep(60)
        assertTrue(relay.running)
        now.set(120_000)
        await("the capture's end") { states.isNotEmpty() }
        assertEquals(listOf(ResponseRecorder.State.NO_PACKETS), states)
        assertFalse(relay.running)
        assertTrue(recorder.blocks().isEmpty())
    }

    @Test
    fun aRecorderThatRefusesEndsTheCaptureAndSaysSo() {
        val port = peer { socket ->
            readFully(socket.getInputStream(), 1)
            socket.getOutputStream().use { it.write(answer(20000)) }
        }
        val refusing = object : ResponseRecorder(ports = setOf(port)) {
            override fun receive(flow: ResponseRecorder.Flow, ack: Long, seq: Long, data: ByteArray): Unit = throw ResponseRecorder.Overflow("too many segments")
        }
        val failures = ArrayList<Throwable>()
        val relay = TunRelay(tun, sockets, refusing, random = { 0x1234_5678L }, clock = { System.nanoTime() / 1_000_000 },
            onState = { states += it }, onFailed = { failures += it })
        relays += relay
        relay.start()
        val app = app(port)
        app.syn()
        await("the hand-shake") { app.step(); app.established }
        app.send("x".toByteArray())
        await("the failure told") { failures.isNotEmpty() }
        assertEquals("too many segments", failures.single().message)
        assertFalse(relay.running)
        assertTrue(states.isEmpty())                                                     // not an ending by time
        // and an end by hand is no failure
        val quiet = ArrayList<Throwable>()
        val stopped = TunRelay(tun, sockets, ResponseRecorder(), onFailed = { quiet += it })
        relays += stopped
        stopped.start()
        stopped.close()
        Thread.sleep(100)
        assertTrue(quiet.isEmpty())
    }

    @Test
    fun theCaptureEndsItselfFiveMinutesAfterTheFirstResponse() {
        val port = peer { socket ->
            readFully(socket.getInputStream(), 1)
            socket.getOutputStream().use { it.write(answer(40000)) }
        }
        val recorder = ResponseRecorder(clock = now::get, ports = setOf(port))
        val relay = relay(recorder, clock = now::get)
        relay.start()
        val app = app(port)
        app.syn()
        await("the hand-shake") { app.step(); app.established }
        app.send("x".toByteArray())
        app.receive(40000)
        await("the recorder's block") { recorder.blocks().size == 1 }
        assertEquals(ResponseRecorder.State.RECORDING, recorder.state())
        now.set(recorder.firstAt!! + 300_000)
        await("the capture's end") { states.isNotEmpty() }
        assertEquals(listOf(ResponseRecorder.State.TIMED_OUT), states)
        assertTrue(recorder.timedOut)
        assertFalse(relay.running)
        // what was recorded is still there for the sending
        assertArrayEquals(answer(40000), recorder.blocks().single())
    }
}
