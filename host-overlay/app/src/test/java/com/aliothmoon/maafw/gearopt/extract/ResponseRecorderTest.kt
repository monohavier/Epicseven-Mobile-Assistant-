package com.aliothmoon.maafw.gearopt.extract

import com.aliothmoon.maafw.gearopt.extract.ResponseRecorder.Flow
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.concurrent.atomic.AtomicLong

/** v0.3.14: the capture's memory as EAB's `Responses` keeps it — by connection and by the client's frontier, in
 *  sequence order, a repeat counted once, a gap or a conflict refusing the response — with its limits and its two
 *  clocks. The clock is the test's. */
class ResponseRecorderTest {
    private val now = AtomicLong(1_000_000L)
    private val game = Flow("1.2.3.4", 3333, 40000)
    private val other = Flow("1.2.3.4", 5222, 40001)
    private fun bytes(text: String) = text.toByteArray()
    private fun bytes(size: Int, fill: Int) = ByteArray(size) { ((it * 7 + fill) and 0xFF).toByte() }

    private fun recorder(ports: Set<Int> = ResponseRecorder.PORTS) = ResponseRecorder(clock = now::get, ports = ports).also { it.begin() }

    @Test
    fun aResponseIsAssembledInSequenceOrderFromItsSegments() {
        val capture = recorder()
        capture.receive(game, ack = 100, seq = 111, bytes("third"))
        capture.receive(game, ack = 100, seq = 100, bytes("first"))
        capture.receive(game, ack = 100, seq = 105, bytes("second"))
        assertEquals("firstsecondthird", String(capture.assembled().single()))
    }

    @Test
    fun responsesAreToldApartByConnectionAndByTheClientsFrontier() {
        val capture = recorder()
        capture.receive(game, ack = 100, seq = 1, bytes("request one's answer"))
        capture.receive(game, ack = 100, seq = 21, bytes(" goes on"))
        capture.receive(game, ack = 500, seq = 1, bytes("request two's answer"))
        capture.receive(other, ack = 100, seq = 1, bytes("another connection"))
        assertEquals(listOf("request one's answer goes on", "request two's answer", "another connection"), capture.assembled().map { String(it) })
    }

    @Test
    fun aRepeatedAppearanceCountsOnceAndALongerOneReplacesIt() {
        val capture = recorder()
        capture.receive(game, 100, 10, bytes("hello"))
        capture.receive(game, 100, 10, bytes("hello"))
        capture.receive(game, 100, 10, bytes("hello there"))       // the same segment, longer
        capture.receive(game, 100, 10, bytes("hel"))                // and shorter again: nothing lost
        capture.receive(game, 100, 21, bytes(" world"))
        assertEquals("hello there world", String(capture.assembled().single()))
    }

    @Test
    fun aGapOrAConflictRefusesTheWholeResponse() {
        val gapped = recorder()
        gapped.receive(game, 100, 1, bytes("begin"))
        gapped.receive(game, 100, 100, bytes("end"))
        assertTrue(gapped.assembled().isEmpty())

        val conflicted = recorder()                                                       // whole but for the conflict: nothing else refuses it
        conflicted.receive(game, 100, 1, bytes("begin"))
        conflicted.receive(game, 100, 1, bytes("BEGIN"))
        conflicted.receive(game, 100, 6, bytes(" end"))
        assertTrue(conflicted.assembled().isEmpty())
        val otherPlace = recorder()                                                        // the same bytes against other bytes, across sequences
        otherPlace.receive(game, 100, 1, bytes("begin"))
        otherPlace.receive(game, 100, 4, bytes("GIN!"))
        assertTrue(otherPlace.assembled().isEmpty())
        // only that response: the next frontier on the same connection is whole
        conflicted.receive(game, 200, 1, bytes("fine"))
        assertEquals("fine", String(conflicted.assembled().single()))
    }

    @Test
    fun segmentsOverlappingEachOtherMustSayTheSameBytes() {
        val capture = recorder()
        capture.receive(game, 100, 1, bytes("hello"))
        capture.receive(game, 100, 3, bytes("llo!"))            // a later appearance of the same bytes, starting in the middle
        capture.receive(game, 100, 7, bytes(" world"))
        assertEquals("hello! world", String(capture.assembled().single()))
        val mixed = recorder()
        mixed.receive(game, 100, 1, bytes("hello"))
        mixed.receive(game, 100, 3, bytes("XYZ!"))
        assertTrue(mixed.assembled().isEmpty())
    }

    @Test
    fun theSequenceNumberWrapsAround() {
        val capture = recorder()
        val first = 0x100000000L - 8000                                              // eight thousand bytes to the wrap
        capture.receive(game, 100, first, bytes(8000, 1))
        capture.receive(game, 100, 0L, bytes(8000, 2))
        capture.receive(game, 100, 8000L, bytes(800, 3))
        assertArrayEquals(bytes(8000, 1) + bytes(8000, 2) + bytes(800, 3), capture.assembled().single())
        // the same reply with its middle lost is not a reply
        val torn = recorder()
        torn.receive(game, 100, first, bytes(8000, 1))
        torn.receive(game, 100, 4000L, bytes(8000, 2))
        assertTrue(torn.assembled().isEmpty())
        // and one response that begins before the wrap's halfway and one after are two responses
        capture.receive(game, 300, 0x7FFFFFF0L, bytes(20000, 4))
        capture.receive(game, 400, 0x80000010L, bytes(20000, 5))
        assertEquals(3, capture.blocks().size)
    }

    @Test
    fun onlyTheServicePortsAndOnlyWhatIsBigEnoughIsKept() {
        val capture = recorder()
        capture.receive(Flow("1.2.3.4", 443, 40000), 100, 1, bytes(20000, 1))
        capture.receive(Flow("1.2.3.4", 3333, 40000), 100, 1, bytes(16384, 2))
        capture.receive(Flow("1.2.3.4", 5222, 40000), 100, 1, bytes(16385, 3))
        capture.receive(game, 100, 1, ByteArray(0))
        val blocks = capture.blocks()
        assertEquals(1, blocks.size)
        assertArrayEquals(bytes(16385, 3), blocks[0])
        assertTrue(capture.sawWatched)
        val custom = recorder(ports = setOf(443))
        custom.receive(Flow("1.2.3.4", 443, 40000), 100, 1, bytes(20000, 1))
        assertEquals(1, custom.blocks().size)
        assertEquals(setOf(3333, 5222), ResponseRecorder.PORTS)
    }

    @Test
    fun theFirstSegmentStartsTheRecordingAndFiveMinutesEndIt() {
        val capture = recorder()
        assertEquals(ResponseRecorder.State.WAITING, capture.state())
        now.set(1_000_000L + 119_999)
        assertEquals(ResponseRecorder.State.WAITING, capture.state())
        capture.receive(game, 100, 1, bytes(20000, 1))
        assertEquals(now.get(), capture.firstAt)
        assertEquals(ResponseRecorder.State.RECORDING, capture.state())
        now.set(capture.firstAt!! + 299_999)
        capture.receive(game, 200, 1, bytes(20000, 2))
        assertEquals(ResponseRecorder.State.RECORDING, capture.state())
        now.set(capture.firstAt!! + 300_000)
        capture.receive(game, 300, 1, bytes(20000, 3))
        assertEquals(ResponseRecorder.State.TIMED_OUT, capture.state())
        assertTrue(capture.timedOut)
        assertEquals(2, capture.blocks().size)
    }

    @Test
    fun twoMinutesWithoutAResponseIsNoPackets() {
        val capture = recorder()
        now.set(1_000_000L + 119_999)
        assertEquals(ResponseRecorder.State.WAITING, capture.state())
        now.set(1_000_000L + 120_000)
        capture.receive(game, 100, 1, bytes(20000, 1))                             // too late: nothing is kept
        assertEquals(ResponseRecorder.State.NO_PACKETS, capture.state())
        assertTrue(capture.blocks().isEmpty())
        assertFalse(capture.sawWatched)
        assertNull(capture.firstAt)
    }

    /** v0.3.15: a length by the recorder's own clock — null before the first response, five minutes from it, never
     *  below zero — so that the course, on the wall clock, never subtracts one clock from the other. */
    @Test
    fun howLongTheRecordingHasLeftIsALengthOfTheRecordersOwnClock() {
        val capture = recorder()
        assertNull(capture.recordingLeft())
        capture.receive(game, 100, 1, bytes("answer"))
        assertEquals(ResponseRecorder.RECORD_MILLIS, capture.recordingLeft())
        now.addAndGet(120_000)
        assertEquals(180_000L, capture.recordingLeft())
        now.addAndGet(600_000)
        assertEquals(0L, capture.recordingLeft())
        assertEquals(ResponseRecorder.State.TIMED_OUT, capture.state())
    }

    @Test
    fun moreThanTheCaptureKeepsIsRefusedInEabsWords() {
        val responses = recorder()
        repeat(ResponseRecorder.MAX_GROUPS) { i -> responses.receive(game, ack = i.toLong(), seq = 1, bytes("x")) }
        assertEquals(ResponseRecorder.MAX_GROUPS, responses.assembled().size)                // the most is kept, all of it
        assertThrows(ResponseRecorder.Overflow::class.java) { responses.receive(game, ack = ResponseRecorder.MAX_GROUPS.toLong(), seq = 1, bytes("x")) }
            .let { assertEquals("too many responses", it.message) }
        val segments = recorder()
        repeat(ResponseRecorder.MAX_PARTS) { i -> segments.receive(game, 100, i + 1L, bytes("x")) }
        assertEquals(ResponseRecorder.MAX_PARTS, segments.assembled().single().size)
        assertThrows(ResponseRecorder.Overflow::class.java) { segments.receive(game, 100, ResponseRecorder.MAX_PARTS + 1L, bytes("x")) }
            .let { assertEquals("too many segments", it.message) }
        val size = recorder()
        val fourMegabytes = bytes(4 * 1024 * 1024, 9)
        size.receive(game, 100, 1, fourMegabytes)
        size.receive(game, 200, 1, fourMegabytes)
        size.receive(game, 300, 1, fourMegabytes)
        size.receive(game, 300, 1, fourMegabytes)                                   // the same again: no more bytes
        size.receive(game, 400, 1, fourMegabytes)                                   // sixteen megabytes: the limit itself is kept
        assertEquals(4, size.blocks().size)
        assertThrows(ResponseRecorder.Overflow::class.java) { size.receive(game, 500, 1, fourMegabytes) }
            .let { assertEquals("session size limit", it.message) }
    }
}
