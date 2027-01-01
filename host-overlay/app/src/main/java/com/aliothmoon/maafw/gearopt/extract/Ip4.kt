package com.aliothmoon.maafw.gearopt.extract

/** v0.3.14. IPv4 with a TCP or a UDP segment as bytes — what the relay reads from the tun and what it writes back
 *  (설계 §9.3). Only what the relay needs; nothing it does not understand is let through. */
object Ip4 {
    const val MTU = 1500

    /** The most a segment carries: the MTU less the two headers of twenty bytes. */
    const val MSS = MTU - 20 - 20
    const val TCP = 6
    const val UDP = 17
    const val FIN = 0x01
    const val SYN = 0x02
    const val RST = 0x04
    const val PSH = 0x08
    const val ACK = 0x10

    /** A segment as read from the tun. The numbers are as written: 32 bits, unsigned. */
    class Segment(
        val source: ByteArray,
        val destination: ByteArray,
        val protocol: Int,
        val sourcePort: Int,
        val destinationPort: Int,
        val seq: Long,
        val ack: Long,
        val flags: Int,
        val window: Int,
        val payload: ByteArray,
    )

    fun u16(bytes: ByteArray, at: Int): Int = ((bytes[at].toInt() and 0xFF) shl 8) or (bytes[at + 1].toInt() and 0xFF)

    fun u32(bytes: ByteArray, at: Int): Long =
        ((bytes[at].toLong() and 0xFF) shl 24) or ((bytes[at + 1].toLong() and 0xFF) shl 16) or
            ((bytes[at + 2].toLong() and 0xFF) shl 8) or (bytes[at + 3].toLong() and 0xFF)

    fun put16(bytes: ByteArray, at: Int, value: Int) {
        bytes[at] = (value shr 8).toByte()
        bytes[at + 1] = value.toByte()
    }

    fun put32(bytes: ByteArray, at: Int, value: Long) {
        for (i in 0 until 4) bytes[at + i] = (value shr (24 - 8 * i)).toByte()
    }

    /** The segment of an IPv4 packet from the app, or null: not IPv4, a fragment, a header that is not whole, a
     *  length that disagrees with the bytes, or a protocol the relay does not carry. */
    fun parse(packet: ByteArray): Segment? {
        if (packet.size < 20 || (packet[0].toInt() shr 4) != 4) return null
        val headerLength = (packet[0].toInt() and 0xF) * 4
        if (headerLength < 20) return null
        val totalLength = u16(packet, 2)
        if (totalLength < headerLength || totalLength > packet.size) return null
        if (u16(packet, 6) and 0x3FFF != 0) return null                                   // a fragment's offset or the more-fragments flag
        val protocol = packet[9].toInt() and 0xFF
        val source = packet.copyOfRange(12, 16)
        val destination = packet.copyOfRange(16, 20)
        return when (protocol) {
            TCP -> {
                if (totalLength < headerLength + 20) return null
                // the data offset is the high nibble: masked before the shift, for a byte of 0xA0 or more is negative
                val offset = ((packet[headerLength + 12].toInt() and 0xF0) shr 4) * 4
                if (offset < 20 || headerLength + offset > totalLength) return null
                Segment(source, destination, TCP, u16(packet, headerLength), u16(packet, headerLength + 2),
                    u32(packet, headerLength + 4), u32(packet, headerLength + 8), packet[headerLength + 13].toInt() and 0x3F,
                    u16(packet, headerLength + 14), packet.copyOfRange(headerLength + offset, totalLength))
            }
            UDP -> {
                if (totalLength < headerLength + 8) return null
                val length = u16(packet, headerLength + 4)
                val end = if (length >= 8 && length <= totalLength - headerLength) headerLength + length else totalLength
                Segment(source, destination, UDP, u16(packet, headerLength), u16(packet, headerLength + 2), 0, 0, 0, 0,
                    packet.copyOfRange(headerLength + 8, end))
            }
            else -> null
        }
    }

    private var identification = 0

    private fun header(packet: ByteArray, source: ByteArray, destination: ByteArray, protocol: Int) {
        packet[0] = 0x45
        put16(packet, 2, packet.size)
        put16(packet, 4, synchronized(Ip4) { identification = (identification + 1) and 0xFFFF; identification })
        put16(packet, 6, 0x4000)                                                          // do not fragment
        packet[8] = 64
        packet[9] = protocol.toByte()
        System.arraycopy(source, 0, packet, 12, 4)
        System.arraycopy(destination, 0, packet, 16, 4)
    }

    /** An IPv4 packet with a TCP segment from [source] to [destination]: twenty bytes of IP, twenty of TCP, and the
     *  payload. Both checksums are written. */
    fun tcp(source: ByteArray, destination: ByteArray, sourcePort: Int, destinationPort: Int,
            seq: Long, ack: Long, flags: Int, window: Int, payload: ByteArray): ByteArray {
        val packet = ByteArray(40 + payload.size)
        header(packet, source, destination, TCP)
        put16(packet, 20, sourcePort)
        put16(packet, 22, destinationPort)
        put32(packet, 24, seq)
        put32(packet, 28, ack)
        packet[32] = (5 shl 4).toByte()
        packet[33] = flags.toByte()
        put16(packet, 34, window)
        System.arraycopy(payload, 0, packet, 40, payload.size)
        // the TCP checksum over a pseudo header of the addresses, the protocol and the segment's length
        val sum = onesComplement(source, 0, 4) + onesComplement(destination, 0, 4) + TCP + (20 + payload.size) +
            onesComplement(packet, 20, packet.size)
        val folded = fold(sum)
        put16(packet, 36, folded.inv() and 0xFFFF)
        put16(packet, 10, fold(onesComplement(packet, 0, 20)).inv() and 0xFFFF)
        return packet
    }

    /** An IPv4 packet with a UDP datagram from [source] to [destination], its checksum written. */
    fun udp(source: ByteArray, destination: ByteArray, sourcePort: Int, destinationPort: Int, payload: ByteArray): ByteArray {
        val packet = ByteArray(28 + payload.size)
        header(packet, source, destination, UDP)
        put16(packet, 20, sourcePort)
        put16(packet, 22, destinationPort)
        put16(packet, 24, 8 + payload.size)
        System.arraycopy(payload, 0, packet, 28, payload.size)
        val sum = onesComplement(source, 0, 4) + onesComplement(destination, 0, 4) + UDP + (8 + payload.size) +
            onesComplement(packet, 20, packet.size)
        val check = fold(sum).inv() and 0xFFFF
        put16(packet, 26, if (check == 0) 0xFFFF else check)
        put16(packet, 10, fold(onesComplement(packet, 0, 20)).inv() and 0xFFFF)
        return packet
    }

    /** The one's complement sum of [from, to) as it stands, not folded. */
    private fun onesComplement(bytes: ByteArray, from: Int, to: Int): Long {
        var sum = 0L
        var at = from
        while (at + 1 < to) {
            sum += u16(bytes, at)
            at += 2
        }
        if (at < to) sum += (bytes[at].toLong() and 0xFF) shl 8
        return sum
    }

    private fun fold(sum: Long): Int {
        var value = sum
        while (value shr 16 != 0L) value = (value and 0xFFFF) + (value shr 16)
        return value.toInt()
    }

    /** The one's complement checksum of [from, to) of [bytes], as a packet carries it. */
    fun checksum(bytes: ByteArray, from: Int = 0, to: Int = bytes.size): Int = fold(onesComplement(bytes, from, to)).inv() and 0xFFFF

    /** Whether the TCP checksum of a whole IPv4/TCP packet [bytes] is what it says. */
    fun tcpChecksumHolds(bytes: ByteArray): Boolean {
        val headerLength = (bytes[0].toInt() and 0xF) * 4
        val sum = onesComplement(bytes, 12, 20) + TCP + (bytes.size - headerLength) + onesComplement(bytes, headerLength, bytes.size)
        return fold(sum) == 0xFFFF
    }

    /** The one's complement checksum of the IP header of [bytes], as it should read when verified. */
    fun ipChecksumHolds(bytes: ByteArray): Boolean = checksum(bytes, 0, (bytes[0].toInt() and 0xF) * 4) == 0
}

/** Sequence numbers: 32 bits on the wire, plain longs inside a connection. */
object Seq {
    const val SPACE = 1L shl 32

    fun wrap(value: Long): Long = value and 0xFFFFFFFFL

    /** [value] as written (32 bits) moved next to [reference], the number the connection is at. */
    fun unwrap(value: Long, reference: Long): Long {
        var distance = (value - reference) and 0xFFFFFFFFL
        if (distance >= SPACE / 2) distance -= SPACE
        return reference + distance
    }
}
