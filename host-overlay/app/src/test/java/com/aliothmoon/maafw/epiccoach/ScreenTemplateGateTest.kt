package com.aliothmoon.maafw.epiccoach

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.cos
import kotlin.math.sin

class ScreenTemplateGateTest {

    private val width = 240
    private val height = 135

    @Test
    fun `without a registration every frame is read`() {
        val verdict = ScreenTemplateGate().evaluate(textured(1), width, height)

        assertEquals(ScreenVerdict.Open, verdict)
    }

    @Test
    fun `the registered frame is the draft screen`() {
        val gate = ScreenTemplateGate()
        val frame = textured(1)
        gate.register(frame, width, height)

        val verdict = gate.evaluate(frame.copyOf(), width, height)

        assertEquals(ScreenVerdict.DraftScreen(1.0f), verdict)
    }

    @Test
    fun `a frame that keeps its frame and changes the middle is still the draft screen`() {
        val gate = ScreenTemplateGate()
        val draft = textured(1)
        gate.register(draft, width, height)
        val ownTurn = withRegion(draft, 0.25f, 0.15f, 0.75f, 0.85f, seed = 7)

        val verdict = gate.evaluate(ownTurn, width, height)

        assertTrue("$verdict", verdict is ScreenVerdict.DraftScreen)
    }

    @Test
    fun `a frame that differs in most blocks is another screen`() {
        val gate = ScreenTemplateGate()
        val draft = textured(1)
        gate.register(draft, width, height)
        val lobby = withRegion(draft, 0f, 0f, 0.7f, 1f, seed = 7)

        val verdict = gate.evaluate(lobby, width, height)

        assertTrue("$verdict", verdict is ScreenVerdict.OtherScreen)
    }

    @Test
    fun `an unrelated frame is another screen`() {
        val gate = ScreenTemplateGate()
        gate.register(textured(1), width, height)

        val verdict = gate.evaluate(textured(2), width, height)

        assertTrue("$verdict", verdict is ScreenVerdict.OtherScreen)
        assertTrue((verdict as ScreenVerdict.OtherScreen).ratio < 0.1f)
    }

    @Test
    fun `a flat frame decides nothing`() {
        val gate = ScreenTemplateGate()
        gate.register(textured(1), width, height)

        val verdict = gate.evaluate(IntArray(width * height) { 0xFF000000.toInt() }, width, height)

        assertEquals(ScreenVerdict.Unclear, verdict)
    }

    @Test
    fun `each registered phase is recognised on its own`() {
        val gate = ScreenTemplateGate()
        val preban = textured(1)
        val ownTurn = withRegion(preban, 0.25f, 0.15f, 0.75f, 0.85f, seed = 7)
        val finalBan = withRegion(preban, 0.2f, 0.1f, 0.8f, 0.7f, seed = 9)
        val lobby = withRegion(preban, 0f, 0f, 0.7f, 1f, seed = 11)
        gate.register(preban, width, height)
        gate.register(ownTurn, width, height)
        gate.register(finalBan, width, height)

        assertEquals(3, gate.registered)
        assertTrue(gate.evaluate(preban, width, height) is ScreenVerdict.DraftScreen)
        assertTrue(gate.evaluate(ownTurn, width, height) is ScreenVerdict.DraftScreen)
        assertTrue(gate.evaluate(finalBan, width, height) is ScreenVerdict.DraftScreen)
        assertTrue(gate.evaluate(lobby, width, height) is ScreenVerdict.OtherScreen)
    }

    @Test
    fun `registering the same screen again replaces it instead of crowding out the oldest`() {
        val gate = ScreenTemplateGate()
        val first = textured(1)
        gate.register(first, width, height)
        gate.register(withRegion(first, 0.25f, 0.15f, 0.75f, 0.85f, seed = 7), width, height)
        val later = noisy(first, amplitude = 4, seed = 3)

        val registered = gate.register(later, width, height)

        assertEquals(2, registered)
        // The later frame is what is kept, so the older one is now only "like" it
        assertTrue(gate.evaluate(first, width, height) is ScreenVerdict.DraftScreen)
        assertTrue(gate.evaluate(later, width, height) is ScreenVerdict.DraftScreen)
    }

    @Test
    fun `the oldest screen gives way once the limit is reached`() {
        val gate = ScreenTemplateGate()
        val first = textured(1)
        gate.register(first, width, height)
        repeat(ScreenTemplateGate.MAX_TEMPLATES) { gate.register(textured(100 + it), width, height) }

        assertEquals(ScreenTemplateGate.MAX_TEMPLATES, gate.registered)
        assertTrue(gate.evaluate(first, width, height) is ScreenVerdict.OtherScreen)
        assertTrue(gate.evaluate(textured(107), width, height) is ScreenVerdict.DraftScreen)
    }

    @Test
    fun `a frame of another size is read without a gate`() {
        val gate = ScreenTemplateGate()
        gate.register(textured(1), width, height)

        val verdict = gate.evaluate(textured(1, 320, 180), 320, 180)

        assertEquals(ScreenVerdict.Open, verdict)
    }

    @Test
    fun `a screen of another size starts the registrations over`() {
        val gate = ScreenTemplateGate()
        gate.register(textured(1), width, height)

        val registered = gate.register(textured(2, 320, 180), 320, 180)

        assertEquals(1, registered)
        assertEquals(ScreenVerdict.Open, gate.evaluate(textured(2), width, height))
    }

    @Test
    fun `a frame that does not match its size is not registered`() {
        val gate = ScreenTemplateGate()
        gate.register(textured(1), width, height)

        assertEquals(1, gate.register(IntArray(10), width, height))
        assertEquals(1, gate.register(textured(1), 0, height))
    }

    @Test
    fun `cleared registrations open the gate again`() {
        val gate = ScreenTemplateGate()
        gate.register(textured(1), width, height)

        gate.clear()

        assertEquals(0, gate.registered)
        assertEquals(ScreenVerdict.Open, gate.evaluate(textured(1), width, height))
    }

    @Test
    fun `stored and read back it decides the same`() {
        val gate = ScreenTemplateGate()
        val preban = textured(1)
        gate.register(preban, width, height)
        gate.register(withRegion(preban, 0.25f, 0.15f, 0.75f, 0.85f, seed = 7), width, height)
        val restored = ScreenTemplateGate.decode(gate.encode())!!

        assertEquals(2, restored.registered)
        val frames = listOf(preban, withRegion(preban, 0f, 0f, 0.7f, 1f, seed = 11), textured(3))
        for (frame in frames) {
            assertEquals(gate.evaluate(frame, width, height), restored.evaluate(frame, width, height))
        }
    }

    @Test
    fun `a flat region survives being stored`() {
        val gate = ScreenTemplateGate()
        val frame = withRegion(textured(1), 0f, 0f, 0.5f, 1f, seed = -1)
        gate.register(frame, width, height)

        val restored = ScreenTemplateGate.decode(gate.encode())!!

        assertEquals(ScreenVerdict.DraftScreen(1.0f), restored.evaluate(frame, width, height))
    }

    @Test
    fun `damaged bytes read back as nothing`() {
        val gate = ScreenTemplateGate()
        gate.register(textured(1), width, height)
        val bytes = gate.encode()

        assertNull(ScreenTemplateGate.decode(bytes.copyOf(bytes.size / 2)))
        assertNull(ScreenTemplateGate.decode(ByteArray(bytes.size)))
        assertNull(ScreenTemplateGate.decode(byteArrayOf(1, 2, 3)))
    }

    @Test
    fun `compression noise does not hide the registered screen`() {
        val gate = ScreenTemplateGate()
        val draft = textured(1)
        gate.register(draft, width, height)

        val verdict = gate.evaluate(noisy(draft, amplitude = 6, seed = 5), width, height)

        assertTrue("$verdict", verdict is ScreenVerdict.DraftScreen)
    }

    @Test
    fun `a screen with too little texture in common with the draft says nothing`() {
        val gate = ScreenTemplateGate()
        val draft = textured(1)
        gate.register(draft, width, height)
        val mostlyBlank = withRegion(draft, 0f, 0f, 1f, 0.85f, seed = -1)

        val verdict = gate.evaluate(mostlyBlank, width, height)

        assertEquals(ScreenVerdict.Unclear, verdict)
    }

    @Test
    fun `replaceWith self preserves templates, decode rejects non-finite floats, and overflow sizes are ignored`() {
        val gate = ScreenTemplateGate()
        val draft = textured(1)
        gate.register(draft, width, height)

        // Self-replacement must not wipe its own templates
        gate.replaceWith(gate)
        assertEquals(1, gate.registered)
        assertTrue(gate.evaluate(draft, width, height) is ScreenVerdict.DraftScreen)

        // Hostile dimensions whose Int product overflows to 0 must not throw
        assertEquals(1, gate.register(IntArray(4), 65536, 65536))
        assertEquals(ScreenVerdict.Open, gate.evaluate(IntArray(4), 65536, 65536))

        // Corrupt a float inside encoded template to NaN -> decode must reject it
        val bytes = gate.encode()
        // Header is 5 ints (20 bytes) + 1 boolean (1 byte) before the first block's floats
        val nanBits = java.lang.Float.floatToRawIntBits(Float.NaN)
        // Find the first true boolean after the 20-byte header and overwrite its first float with NaN
        var pos = 20
        while (pos < bytes.size && bytes[pos].toInt() == 0) pos++
        assertTrue(pos + 4 < bytes.size)
        bytes[pos + 1] = ((nanBits ushr 24) and 0xFF).toByte()
        bytes[pos + 2] = ((nanBits ushr 16) and 0xFF).toByte()
        bytes[pos + 3] = ((nanBits ushr 8) and 0xFF).toByte()
        bytes[pos + 4] = (nanBits and 0xFF).toByte()
        assertNull(ScreenTemplateGate.decode(bytes))
    }

    /** A frame of one deterministic texture per seed; grayscale, so that luma is the whole of it. */
    private fun textured(seed: Int, w: Int = width, h: Int = height): IntArray = IntArray(w * h) { i ->
        val x = i % w
        val y = i / w
        val v = (128f +
            90f * sin(x * 0.37f + seed * 1.3f) * cos(y * 0.53f + seed * 0.7f) +
            35f * sin((x + y) * 0.91f + seed * 2.1f)).toInt().coerceIn(0, 255)
        0xFF shl 24 or (v shl 16) or (v shl 8) or v
    }

    /** [base] with the rectangle given in fractions of the frame drawn over; seed -1 paints it flat. */
    private fun withRegion(base: IntArray, x0: Float, y0: Float, x1: Float, y1: Float, seed: Int): IntArray {
        val out = base.copyOf()
        val over = if (seed >= 0) textured(seed) else null
        for (y in (y0 * height).toInt() until (y1 * height).toInt()) {
            for (x in (x0 * width).toInt() until (x1 * width).toInt()) {
                out[y * width + x] = over?.get(y * width + x) ?: 0xFF202020.toInt()
            }
        }
        return out
    }

    private fun noisy(base: IntArray, amplitude: Int, seed: Int): IntArray {
        var state = seed * 2654435761L
        return IntArray(base.size) { i ->
            state = state * 1103515245L + 12345L
            val n = ((state ushr 16) % (2 * amplitude + 1) - amplitude).toInt()
            val v = (base[i] and 0xFF) + n
            0xFF shl 24 or (v shl 16) or (v shl 8) or v
        }
    }
}
