package com.aliothmoon.maafw.gearopt.extract

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** v0.3.14: one connection as the relay keeps it — the relay is the server's side towards the app's kernel. Hand-shake,
 *  in-order data both ways, acknowledgements, the app's window, retransmission, FIN and RST, each driven by hand with
 *  the test's clock. */
class TcpConnectionTest {
    private val app = byteArrayOf(10, 111, 222.toByte(), 1)
    private val server = byteArrayOf(1, 2, 3, 4)
    private var appIsn = 1000L
    private var now = 0L
    private val sent = ArrayList<Pair<Long, Int>>()                   // (ack, bytes) of every data segment sent

    private fun connection(iss: Long = 7000L) = TcpConnection(app, server, 3333, 40000, iss, { now }) { ack, _, data -> sent += ack to data.size }

    private fun fromApp(seq: Long, ack: Long = 0, flags: Int = Ip4.ACK, window: Int = 65535, payload: ByteArray = ByteArray(0)) =
        Ip4.Segment(app, server, Ip4.TCP, 40000, 3333, seq and 0xFFFFFFFFL, ack and 0xFFFFFFFFL, flags, window, payload)

    private fun TcpConnection.out(): List<Ip4.Segment> = toTun.map { Ip4.parse(it)!! }.also { toTun.clear() }

    private fun established(iss: Long = 7000L, window: Int = 65535): TcpConnection {
        val connection = connection(iss)
        connection.open(fromApp(appIsn, flags = Ip4.SYN), now)
        connection.connected(now)
        val synAck = connection.out().single()
        connection.onSegment(fromApp(appIsn + 1, ack = synAck.seq + 1, window = window), now)
        assertEquals(TcpConnection.Phase.ESTABLISHED, connection.phase)
        assertTrue(connection.out().isEmpty())
        return connection
    }

    private fun bytes(size: Int) = ByteArray(size) { (it % 251).toByte() }

    @Test
    fun theHandShakeWaitsForTheServerAndIsAnsweredAgainUntilTheAppTakesIt() {
        val connection = connection()
        connection.open(fromApp(appIsn, flags = Ip4.SYN), now)
        assertEquals(TcpConnection.Phase.CONNECTING, connection.phase)
        assertTrue(connection.out().isEmpty())                                         // nothing before the server took it
        connection.onSegment(fromApp(appIsn + 1, ack = 7001), now)
        assertEquals(TcpConnection.Phase.CONNECTING, connection.phase)

        connection.connected(now)
        val synAck = connection.out().single()
        assertEquals(7000L, synAck.seq)
        assertEquals(appIsn + 1, synAck.ack)
        assertEquals(Ip4.SYN or Ip4.ACK, synAck.flags)
        assertEquals(65535, synAck.window)
        assertEquals(0, synAck.payload.size)
        assertArrayEquals(server, synAck.source)
        assertArrayEquals(app, synAck.destination)
        assertEquals(3333, synAck.sourcePort)
        assertEquals(40000, synAck.destinationPort)

        now = 299
        assertTrue(connection.tick(now))
        assertTrue(connection.out().isEmpty())
        now = 300
        assertTrue(connection.tick(now))
        assertEquals(Ip4.SYN or Ip4.ACK, connection.out().single().flags)              // again after the first wait
        now = 900                                                                     // 300 + 600
        assertTrue(connection.tick(now))
        assertEquals(Ip4.SYN or Ip4.ACK, connection.out().single().flags)
        var wait = 1200L
        repeat(TcpConnection.MAX_RETRIES - 2) { now += wait; wait = minOf(wait * 2, TcpConnection.MAX_RTO); assertTrue(connection.tick(now)) }
        now += wait
        assertTrue(!connection.tick(now))
        assertEquals(TcpConnection.Phase.CLOSED, connection.phase)
    }

    @Test
    fun theAppsBytesGoToTheServerInOrderAndAreAcknowledged() {
        val connection = established()
        connection.onSegment(fromApp(appIsn + 1, ack = 7001, flags = Ip4.PSH or Ip4.ACK, payload = "hello".toByteArray()), now)
        assertEquals(listOf("hello".toByteArray().toList()), connection.appData.map { it.toList() })
        val ack = connection.out().single()
        assertEquals(7001L, ack.seq)
        assertEquals(appIsn + 6, ack.ack)
        assertEquals(Ip4.ACK, ack.flags)
        assertEquals(0, ack.payload.size)

        connection.onSegment(fromApp(appIsn + 20, ack = 7001, flags = Ip4.PSH or Ip4.ACK, payload = "later".toByteArray()), now)
        assertEquals(1, connection.appData.size)                                        // out of order: not taken
        assertEquals(appIsn + 6, connection.out().single().ack)                         // and told so, for the kernel to send it again

        connection.onSegment(fromApp(appIsn + 1, ack = 7001, flags = Ip4.PSH or Ip4.ACK, payload = "hello".toByteArray()), now)
        assertEquals(1, connection.appData.size)                                        // all of it taken before
        assertEquals(appIsn + 6, connection.out().single().ack)

        connection.onSegment(fromApp(appIsn + 6, ack = 7001, flags = Ip4.PSH or Ip4.ACK, payload = "!!".toByteArray()), now)
        assertEquals(2, connection.appData.size)
        assertEquals(appIsn + 8, connection.out().single().ack)

        connection.onSegment(fromApp(appIsn + 6, ack = 7001, flags = Ip4.PSH or Ip4.ACK, payload = "!!!".toByteArray()), now)
        assertEquals("!", String(connection.appData.last()))                            // only the part not taken yet
        assertEquals(appIsn + 9, connection.out().single().ack)

        // the window told to the app is what the relay still holds for the server, and never more than one window
        connection.taken(8)                                                             // what was taken above
        var offset = 0L
        repeat(3) {
            connection.onSegment(fromApp(appIsn + 9 + offset, ack = 7001, flags = Ip4.PSH or Ip4.ACK, payload = bytes(46667)), now)
            offset += 46667
        }
        assertEquals(3 * 46667, connection.appData.takeLast(3).sumOf { it.size })
        assertEquals(TcpConnection.RECEIVE_CAPACITY - 3 * 46667, connection.out().last().window)
        connection.taken(100000)
        connection.onSegment(fromApp(appIsn + 9 + offset, ack = 7001, flags = Ip4.PSH or Ip4.ACK, payload = "!".toByteArray()), now)
        val afterBang = connection.out().single()
        assertEquals(65535, afterBang.window)
        assertEquals(appIsn + 10 + offset, afterBang.ack)
        // more than the relay holds is not taken, and the app is told where it stands
        connection.taken(40002)
        connection.onSegment(fromApp(appIsn + 10 + offset, ack = 7001, flags = Ip4.PSH or Ip4.ACK, payload = bytes(TcpConnection.RECEIVE_CAPACITY + 1)), now)
        val refused = connection.out().single()
        assertEquals(appIsn + 10 + offset, refused.ack)
        assertEquals(65535, refused.window)
        connection.onSegment(fromApp(appIsn + 10 + offset, ack = 7001, flags = Ip4.PSH or Ip4.ACK, payload = bytes(TcpConnection.RECEIVE_CAPACITY)), now)
        val full = connection.out().single()
        assertEquals(appIsn + 10 + offset + TcpConnection.RECEIVE_CAPACITY, full.ack)                 // the whole of it is taken
        assertEquals(0, full.window)
    }

    @Test
    fun theServersBytesGoToTheAppWithinItsWindow() {
        val connection = established(window = 2000)
        val data = bytes(5000)
        connection.offer(data, now)
        var segments = connection.out()
        assertEquals(listOf(1460, 540), segments.map { it.payload.size })              // what the app's window allowed
        assertEquals(listOf(7001L, 7001L + 1460), segments.map { it.seq })
        assertTrue(segments.all { it.flags == Ip4.PSH or Ip4.ACK && it.ack == appIsn + 1 })
        assertEquals(listOf(appIsn + 1 to 1460, appIsn + 1 to 540), sent)
        // the first part taken, and a window of a thousand from there: 460 more go out at once
        connection.onSegment(fromApp(appIsn + 1, ack = 7001 + 1460, window = 1000), now)
        assertEquals(listOf(460), connection.out().map { it.payload.size })
        // all of it taken and the window shut: nothing, and then a probe of one byte after a second
        connection.onSegment(fromApp(appIsn + 1, ack = 7001 + 2000 + 460, window = 0), now)
        connection.offer(bytes(100), now)
        assertTrue(connection.out().isEmpty())
        now = 999
        assertTrue(connection.tick(now))
        assertTrue(connection.out().isEmpty())
        now = 1000
        assertTrue(connection.tick(now))
        val probe = connection.out().single()
        assertEquals(7001L + 2460, probe.seq)                                 // the next byte to go out
        assertEquals(1, probe.payload.size)
        assertEquals(65535, probe.window)
        // open again: the rest goes out, every byte in order
        connection.onSegment(fromApp(appIsn + 1, ack = 7001 + 2460, window = 65535), now)
        segments = connection.out()
        assertEquals(listOf(1460, 1180), segments.map { it.payload.size })            // 5000 + 100 − 2000 − 460
        assertArrayEquals((data + bytes(100)).copyOfRange(2460, 5100), segments.flatMap { it.payload.toList() }.toByteArray())
    }

    @Test
    fun whatIsNotAcknowledgedIsSentAgainWithALongerWaitEachTime() {
        val connection = established()
        connection.offer(bytes(2000), now)
        assertEquals(listOf(1460, 540), connection.out().map { it.payload.size })
        now = 299
        assertTrue(connection.tick(now))
        assertTrue(connection.out().isEmpty())
        now = 300
        assertTrue(connection.tick(now))
        assertEquals(listOf(1460), connection.out().map { it.payload.size })           // the oldest again
        now = 599
        assertTrue(connection.tick(now))
        assertTrue(connection.out().isEmpty())
        now = 600                                                                     // 300 + 600
        assertTrue(connection.tick(now))
        assertEquals(listOf(1460), connection.out().map { it.payload.size })
        // the first part acknowledged: the rest is what is sent again, after 300 more
        connection.onSegment(fromApp(appIsn + 1, ack = 7001 + 1460), now)
        now = 900
        assertTrue(connection.tick(now))
        val again = connection.out()
        assertEquals(listOf(540), again.map { it.payload.size })
        assertEquals(7001L + 1460, again.single().seq)
        // ten times without an answer in all: given up with a reset
        var wait = 600L
        repeat(9) { now += wait; wait = minOf(wait * 2, TcpConnection.MAX_RTO); assertTrue("at $now", connection.tick(now)); connection.out() }
        now += wait
        assertTrue(!connection.tick(now))
        val reset = connection.out().single()
        assertEquals(Ip4.RST or Ip4.ACK, reset.flags)
        assertEquals(TcpConnection.Phase.CLOSED, connection.phase)
    }

    @Test
    fun theAppsEndIsAShutdownAndTheServersEndIsAFin() {
        val connection = established()
        connection.onSegment(fromApp(appIsn + 1, ack = 7001, flags = Ip4.PSH or Ip4.FIN or Ip4.ACK, payload = "q".toByteArray()), now)
        assertTrue(connection.shutdown)
        assertEquals("q", String(connection.appData.single()))
        assertEquals(appIsn + 3, connection.out().single().ack)                         // one byte and the FIN

        connection.offer("answer".toByteArray(), now)
        val data = connection.out().single()
        assertEquals(Ip4.PSH or Ip4.ACK, data.flags)
        assertEquals(appIsn + 3, data.ack)

        connection.endOfStream(now)
        val fin = connection.out().single()
        assertEquals(Ip4.FIN or Ip4.ACK, fin.flags)
        assertEquals(7001L + 6, fin.seq)
        assertEquals(0, fin.payload.size)
        connection.onSegment(fromApp(appIsn + 3, ack = 7001 + 7), now)                  // the app takes data and FIN
        assertEquals(TcpConnection.Phase.ENDED, connection.phase)
        connection.onSegment(fromApp(appIsn + 3, ack = 7001 + 7, flags = Ip4.FIN or Ip4.ACK), now)
        assertEquals(appIsn + 3, connection.out().single().ack)                         // its FIN again, answered while lingering
        now = TcpConnection.LINGER - 1
        assertTrue(connection.tick(now))
        now = TcpConnection.LINGER
        assertTrue(!connection.tick(now))
    }

    @Test
    fun theAppsFinOnItsOwnIsAShutdownToo() {
        val connection = established()
        connection.onSegment(fromApp(appIsn + 1, ack = 7001, flags = Ip4.FIN or Ip4.ACK), now)
        assertTrue(connection.shutdown)
        assertTrue(connection.appData.isEmpty())                                         // the FIN alone brings no bytes
        val ack = connection.out().single()
        assertEquals(appIsn + 2, ack.ack)                                               // the FIN is one number
        assertEquals(Ip4.ACK, ack.flags)
        connection.onSegment(fromApp(appIsn + 1, ack = 7001, flags = Ip4.FIN or Ip4.ACK), now)  // again: answered again
        assertEquals(appIsn + 2, connection.out().single().ack)
        connection.offer("late".toByteArray(), now)                                    // the server may still answer
        assertArrayEquals("late".toByteArray(), connection.out().single().payload)
    }

    @Test
    fun theServersFinRidesOnItsLastBytesWhenTheWindowLetsThem() {
        val connection = established(window = 0)
        connection.offer("xy".toByteArray(), now)
        connection.endOfStream(now)
        assertTrue(connection.out().isEmpty())                                          // the window is shut: it waits
        connection.onSegment(fromApp(appIsn + 1, ack = 7001, window = 65535), now)
        val last = connection.out().single()
        assertEquals(Ip4.PSH or Ip4.FIN or Ip4.ACK, last.flags)
        assertEquals("xy", String(last.payload))
        // already sent when the end comes: the FIN goes on its own
        val second = established()
        second.offer("xy".toByteArray(), now)
        second.endOfStream(now)
        assertEquals(listOf(Ip4.PSH or Ip4.ACK, Ip4.FIN or Ip4.ACK), second.out().map { it.flags })
        second.onSegment(fromApp(appIsn + 1, ack = 7001 + 3), now)
        assertTrue(second.out().isEmpty())
        second.onSegment(fromApp(appIsn + 1, ack = 7001 + 3, flags = Ip4.FIN or Ip4.ACK), now)
        val lastAck = second.out().single()
        assertEquals(Ip4.ACK, lastAck.flags)
        assertEquals(appIsn + 2, lastAck.ack)
        assertEquals(TcpConnection.Phase.ENDED, second.phase)
    }

    @Test
    fun aFinThatIsNotAcknowledgedIsSentAgain() {
        val connection = established()
        connection.endOfStream(now)
        assertEquals(Ip4.FIN or Ip4.ACK, connection.out().single().flags)
        now = 300
        assertTrue(connection.tick(now))
        assertEquals(Ip4.FIN or Ip4.ACK, connection.out().single().flags)
        connection.onSegment(fromApp(appIsn + 1, ack = 7002), now)
        now += 10_000
        assertTrue(connection.tick(now))
        assertTrue(connection.out().isEmpty())                                          // taken: nothing more to send
    }

    @Test
    fun aRefusedServerResetsAfterTheHandShakeAndAResetCloses() {
        val connection = connection()
        connection.open(fromApp(appIsn, flags = Ip4.SYN), now)
        connection.notConnected(now)
        assertEquals(Ip4.SYN or Ip4.ACK, connection.out().single().flags)              // answered, so the app comes along
        connection.onSegment(fromApp(appIsn + 1, ack = 7001), now)
        val reset = connection.out().single()
        assertEquals(Ip4.RST or Ip4.ACK, reset.flags)
        assertEquals(7001L, reset.seq)
        assertEquals(appIsn + 1, reset.ack)
        assertEquals(TcpConnection.Phase.CLOSED, connection.phase)
        assertTrue(!connection.tick(now))
        // and an established connection the app resets is gone without a word
        val second = established()
        second.offer(bytes(10), now)
        second.out()
        second.onSegment(fromApp(appIsn + 1, ack = 7001, flags = Ip4.RST), now)
        assertEquals(TcpConnection.Phase.CLOSED, second.phase)
        assertTrue(second.toTun.isEmpty())
        second.offer(bytes(10), now)
        assertTrue(second.toTun.isEmpty())
    }

    @Test
    fun sequenceNumbersWrapWithoutHarm() {
        val iss = Seq.SPACE - 500                                       // both ends' numbers wrap inside this exchange
        appIsn = Seq.SPACE - 100
        val connection = established(iss = iss)
        connection.onSegment(fromApp(appIsn + 1, ack = iss + 1, flags = Ip4.PSH or Ip4.ACK, payload = bytes(600)), now)
        assertEquals(0x1F5L, connection.out().single().ack)                            // appIsn + 601 is 501 on the wire
        connection.offer(bytes(700), now)
        assertEquals(iss + 1, connection.out().single().seq)
        connection.offer(bytes(700), now)
        assertEquals(0xC9L, connection.out().single().seq)                             // iss + 701
        connection.onSegment(fromApp(appIsn + 601, ack = 0xC9L), now)                   // the app's numbers, past the wrap
        connection.offer(bytes(700), now)
        assertEquals(0x385L, connection.out().single().seq)                            // iss + 1401: what is sent goes on from where it stopped
        connection.offer(bytes(100), now)
        assertEquals(0x641L, connection.out().single().seq)                            // 0x385 + 700
    }

    @Test
    fun anIdleConnectionIsReset() {
        val connection = established()
        now = TcpConnection.IDLE - 1
        assertTrue(connection.tick(now))
        assertTrue(connection.out().isEmpty())
        now = TcpConnection.IDLE
        assertTrue(!connection.tick(now))
        assertEquals(Ip4.RST or Ip4.ACK, connection.out().single().flags)
        // a hand-shake the server never answers is left after as long
        val waiting = connection()
        waiting.open(fromApp(appIsn, flags = Ip4.SYN), 0)
        now = TcpConnection.IDLE - 1
        assertTrue(waiting.tick(now))
        now = TcpConnection.IDLE
        assertTrue(!waiting.tick(now))
    }
}
