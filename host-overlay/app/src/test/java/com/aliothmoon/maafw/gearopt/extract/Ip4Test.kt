package com.aliothmoon.maafw.gearopt.extract

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** v0.3.14: IPv4, TCP and UDP as bytes — the relay's reading of the app's packets and its own writing, with both
 *  checksums added up here. */
class Ip4Test {
    private val app = byteArrayOf(10, 111, 222.toByte(), 1)
    private val server = byteArrayOf(1, 2, 3, 4)
    private val payload = "hello".toByteArray()

    @Test
    fun aTcpPacketGoesOutWholeAndComesBackTheSame() {
        val packet = Ip4.tcp(server, app, 3333, 40000, 0xFFFFFFFEL, 123L, Ip4.PSH or Ip4.ACK, 65535, payload)
        assertEquals(45, packet.size)
        assertEquals(4, packet[0].toInt() shr 4)
        assertEquals(5, packet[0].toInt() and 0xF)
        assertEquals(45, Ip4.u16(packet, 2))
        assertEquals(0x4000, Ip4.u16(packet, 6))
        assertEquals(64, packet[8].toInt())
        assertEquals(6, packet[9].toInt())
        assertArrayEquals(server, packet.copyOfRange(12, 16))
        assertArrayEquals(app, packet.copyOfRange(16, 20))
        assertTrue(Ip4.ipChecksumHolds(packet))
        assertTrue(Ip4.tcpChecksumHolds(packet))
        val segment = Ip4.parse(packet)!!
        assertEquals(Ip4.TCP, segment.protocol)
        assertArrayEquals(server, segment.source)
        assertArrayEquals(app, segment.destination)
        assertEquals(3333, segment.sourcePort)
        assertEquals(40000, segment.destinationPort)
        assertEquals(0xFFFFFFFEL, segment.seq)
        assertEquals(123L, segment.ack)
        assertEquals(Ip4.PSH or Ip4.ACK, segment.flags)
        assertEquals(65535, segment.window)
        assertArrayEquals(payload, segment.payload)
    }

    @Test
    fun theChecksumsAreTheOnesComplementSums() {
        // Wikipedia's example header: 45 00 00 73 00 00 40 00 40 11 b8 61 c0 a8 00 01 c0 a8 00 c7
        val header = byteArrayOf(0x45, 0x00, 0x00, 0x73, 0x00, 0x00, 0x40, 0x00, 0x40, 0x11, 0x00, 0x00,
            0xC0.toByte(), 0xA8.toByte(), 0x00, 0x01, 0xC0.toByte(), 0xA8.toByte(), 0x00, 0xC7.toByte())
        assertEquals(0xB861, Ip4.checksum(header))
        assertEquals(0x0000, Ip4.checksum(byteArrayOf(0xFF.toByte(), 0xFF.toByte(), 0xFF.toByte(), 0xFF.toByte())))   // a sum of ones needs nothing
        assertEquals(0xFFFF, Ip4.checksum(byteArrayOf(0)))
        assertEquals(0xFFFF, Ip4.checksum(byteArrayOf(0, 0, 0)))
        assertEquals(0xFFFE, Ip4.checksum(byteArrayOf(0, 1)))
        // a changed byte in what went out no longer holds
        val packet = Ip4.tcp(server, app, 3333, 40000, 1, 2, Ip4.ACK, 1000, payload)
        packet[44] = (packet[44] + 1).toByte()
        assertFalse(Ip4.tcpChecksumHolds(packet))
        packet[8] = 10
        assertFalse(Ip4.ipChecksumHolds(packet))
    }

    @Test
    fun aSynWithTheKernelSOptionsIsRead() {
        // as an emulator's kernel sent it (the first 48 bytes as they came out of the tun): DF set, and twenty bytes
        // of options, which put the data offset at ten, so the offset's byte is 0xA0, negative
        // as a Kotlin byte. Read signed, it threw every real SYN away, and nothing was ever relayed (emulator, v0.3.14)
        val syn = byteArrayOf(0x45, 0x00, 0x00, 0x3c, 0xe6.toByte(), 0xcc.toByte(), 0x40, 0x00, 0x40, 0x06, 0x5f, 0x7d,
            0x0a, 0x6f, 0xde.toByte(), 0x01, 0x0a, 0x00, 0x02, 0x02, 0xc3.toByte(), 0x50, 0x0d, 0x05, 0xfa.toByte(), 0x02, 0x45, 0x2e,
            0x00, 0x00, 0x00, 0x00, 0xa0.toByte(), 0x02, 0xff.toByte(), 0xff.toByte(), 0x41, 0xe5.toByte(), 0x00, 0x00,
            0x02, 0x04, 0x05, 0xb4.toByte(), 0x04, 0x02, 0x08, 0x0a, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00,
            0x01, 0x03, 0x03, 0x07)                                                     // MSS, SACK, timestamps, NOP, window scale: twenty bytes
        val segment = Ip4.parse(syn)
        assertNotNull(segment)
        assertEquals(Ip4.TCP, segment!!.protocol)
        assertEquals(50000, segment.sourcePort)
        assertEquals(3333, segment.destinationPort)
        assertEquals(Ip4.SYN, segment.flags)
        assertEquals(65535, segment.window)
        assertEquals(0, segment.payload.size)
        assertArrayEquals(app, segment.source)
        assertArrayEquals(byteArrayOf(10, 0, 2, 2), segment.destination)
        // data after such options, and a header that says more than the packet holds
        val withData = (syn + payload).also { Ip4.put16(it, 2, syn.size + payload.size) }
        assertArrayEquals(payload, Ip4.parse(withData)!!.payload)
        assertNull(Ip4.parse(syn.copyOf().also { it[32] = 0xf0.toByte() }))            // sixty bytes of header: not whole
    }

    @Test
    fun whatIsNotAWholeIpv4TcpOrUdpPacketIsNotRead() {
        val good = Ip4.tcp(server, app, 3333, 40000, 1, 2, Ip4.ACK, 1000, payload)
        assertNull(Ip4.parse(good.copyOf(19)))
        assertNull(Ip4.parse(ByteArray(0)))
        assertNull(Ip4.parse(ByteArray(20)))
        for ((at, value) in listOf(0 to 0x64, 6 to 0x20, 7 to 0x01, 2 to 0x27, 3 to 0x11, 3 to 0x25, 0 to 0x44, 9 to 1, 32 to 0x40)) {
            val bad = good.copyOf().also { it[at] = value.toByte() }
            assertNull("byte $at set to $value", Ip4.parse(bad))
        }
        // a fragment by offset, and one by the more-fragments flag
        assertNull(Ip4.parse(good.copyOf().also { it[7] = 0x01 }))
        assertNull(Ip4.parse(good.copyOf().also { it[6] = 0x20 }))
        // the length may be shorter than the bytes (padding), never longer
        assertNull(Ip4.parse(good.copyOf().also { Ip4.put16(it, 2, 46) }))
        assertNotNull(Ip4.parse(padded()))
    }

    private fun padded() = Ip4.tcp(server, app, 3333, 40000, 1, 2, Ip4.ACK, 1000, payload) + ByteArray(4)

    @Test
    fun ipOptionsAreSteppedOver() {
        val plain = Ip4.tcp(server, app, 3333, 40000, 1, 2, Ip4.ACK, 1000, payload)
        val withOptions = ByteArray(plain.size + 4)
        System.arraycopy(plain, 0, withOptions, 0, 20)
        System.arraycopy(plain, 20, withOptions, 24, plain.size - 20)
        withOptions[0] = 0x46
        withOptions[20] = 0x01; withOptions[21] = 0x01; withOptions[22] = 0x01; withOptions[23] = 0x01   // NOPs
        Ip4.put16(withOptions, 2, withOptions.size)
        val segment = Ip4.parse(withOptions)!!
        assertArrayEquals(payload, segment.payload)
        assertEquals(1L, segment.seq)
    }

    @Test
    fun aUdpDatagramGoesOutAndBack() {
        val packet = Ip4.udp(server, app, 53, 40000, payload)
        assertEquals(33, packet.size)
        assertEquals(Ip4.UDP, packet[9].toInt())
        assertEquals(53, Ip4.u16(packet, 20))
        assertEquals(40000, Ip4.u16(packet, 22))
        assertEquals(13, Ip4.u16(packet, 24))
        assertTrue(Ip4.ipChecksumHolds(packet))
        assertNotEquals(0, Ip4.u16(packet, 26))
        val segment = Ip4.parse(packet)!!
        assertEquals(Ip4.UDP, segment.protocol)
        assertEquals(53, segment.sourcePort)
        assertEquals(40000, segment.destinationPort)
        assertArrayEquals(payload, segment.payload)
        // a datagram shorter than its packet: the datagram's own length wins
        val padded = packet + ByteArray(4)
        Ip4.put16(padded, 2, padded.size)
        assertArrayEquals(payload, Ip4.parse(padded)!!.payload)
        // and one that says less than a header is read to the packet's end
        val odd = packet.copyOf().also { Ip4.put16(it, 24, 4) }
        assertArrayEquals(payload, Ip4.parse(odd)!!.payload)
        assertNull(Ip4.parse(packet.copyOf().also { Ip4.put16(it, 2, 26) }))
    }

    @Test
    fun sequenceNumbersUnwrapNextToWhereTheConnectionIs() {
        assertEquals(0xFFFFFFFDL, Seq.wrap(-3))
        assertEquals(5L, Seq.unwrap(5, 100))
        assertEquals(-2L, Seq.unwrap(0xFFFFFFFEL, 5))                                  // two before five
        assertEquals(0x100000003L, Seq.unwrap(3, 0xFFFFFFFEL))                         // five after it, past the wrap
        assertEquals(0x7FFFFFFFL, Seq.unwrap(0x7FFFFFFFL, 0))                          // as far ahead as a distance can say
        assertEquals(-0x80000000L, Seq.unwrap(0x80000000L, 0))                         // and behind
    }
}
