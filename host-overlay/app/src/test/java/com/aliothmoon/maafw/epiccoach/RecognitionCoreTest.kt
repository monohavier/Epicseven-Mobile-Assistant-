package com.aliothmoon.maafw.epiccoach

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.cos
import kotlin.math.sin

class RecognitionCoreTest {

    private fun syntheticPortrait(seed: Int, size: Int = 64, brightnessDelta: Int = 0, borderNoise: Boolean = false): IntArray {
        val pixels = IntArray(size * size)
        val cx = size / 2.0
        val cy = size / 2.0
        val rMax = size * 0.44
        val freqX = 0.14 + (seed % 7) * 0.05
        val freqY = 0.17 + ((seed / 7) % 7) * 0.05
        val phase = seed * 1.13
        for (y in 0 until size) {
            for (x in 0 until size) {
                val dx = x - cx
                val dy = y - cy
                val dist = kotlin.math.sqrt(dx * dx + dy * dy)
                if (dist > rMax) {
                    pixels[y * size + x] = if (borderNoise) (0xFF000000.toInt() or (((x * 31 + y * 17) and 0xFFFFFF))) else 0xFF000000.toInt()
                    continue
                }
                val nx = x * 64.0 / size
                val ny = y * 64.0 / size
                val r = (128 + 90 * sin(nx * freqX + phase) + brightnessDelta).toInt().coerceIn(0, 255)
                val g = (128 + 90 * cos(ny * freqY - phase * 0.7) + brightnessDelta).toInt().coerceIn(0, 255)
                val b = (128 + 90 * sin((nx + ny) * 0.11 + phase * 1.5) + brightnessDelta).toInt().coerceIn(0, 255)
                pixels[y * size + x] = (0xFF shl 24) or (r shl 16) or (g shl 8) or b
            }
        }
        return pixels
    }

    @Test
    fun `layout config scales by height and anchors left, center, and right across 16_9 and 20_9 screens`() {
        val config = DraftLayoutConfig.default()
        val slots16x9 = config.resolveSlots(1920, 1080)
        val slots20x9 = config.resolveSlots(2400, 1080)

        assertEquals(14, slots16x9.size)
        assertEquals(14, slots20x9.size)

        val ally0_16 = slots16x9.getValue(SlotRef(DraftSlotKind.ALLY_PICK, 0))
        val ally0_20 = slots20x9.getValue(SlotRef(DraftSlotKind.ALLY_PICK, 0))
        // Height is identical (1080), so slot size and left-anchor offset stay identical
        assertEquals(ally0_16.width, ally0_20.width)
        assertEquals(ally0_16.height, ally0_20.height)
        assertEquals(ally0_16.left, ally0_20.left)

        // Center-anchored preban shifts with width / 2 (+240px when width increases by 480px)
        val preban16 = slots16x9.getValue(SlotRef(DraftSlotKind.ALLY_PREBAN, 0))
        val preban20 = slots20x9.getValue(SlotRef(DraftSlotKind.ALLY_PREBAN, 0))
        assertEquals(240, preban20.left - preban16.left)

        // Right-anchored enemy pick shifts with full width (+480px)
        val enemy0_16 = slots16x9.getValue(SlotRef(DraftSlotKind.ENEMY_PICK, 0))
        val enemy0_20 = slots20x9.getValue(SlotRef(DraftSlotKind.ENEMY_PICK, 0))
        assertEquals(480, enemy0_20.left - enemy0_16.left)

        // Every resolved slot fits inside the screen bounds
        slots20x9.values.forEach { rect ->
            assertTrue("rect $rect out of bounds", rect.left >= 0 && rect.top >= 0 && rect.right <= 2400 && rect.bottom <= 1080)
            assertTrue("rect $rect non-empty", rect.width > 0 && rect.height > 0)
        }
    }

    @Test
    fun `portrait matcher distinguishes indexed heroes under brightness shift and border noise and rejects empty slots`() {
        val matcher = PortraitMatcher()
        for (i in 0 until 25) {
            val icon = syntheticPortrait(seed = i, size = 112)
            val vec = matcher.extractVector(icon, 112, 112)
            assertNotNull("hero $i vector should be valid", vec)
            matcher.indexHero("c${1000 + i}", vec!!)
        }
        assertEquals(25, matcher.indexedCount())

        // Match hero #11 from a smaller 64x64 slot crop with brightness shift + noisy frame border
        val query = syntheticPortrait(seed = 11, size = 64, brightnessDelta = 18, borderNoise = true)
        val hit = matcher.match(query, 64, 64)
        assertNotNull(hit)
        assertEquals("c1011", hit!!.code)
        assertTrue("expected high score, got ${hit.score}", hit.score >= 0.85f)

        // Uniform dark empty slot must return null
        val emptySlot = IntArray(64 * 64) { 0xFF1A1E24.toInt() }
        assertNull(matcher.match(emptySlot, 64, 64))
    }

    @Test
    fun `draft stabilizer requires two consecutive frames and never overwrites manually locked slots`() {
        val stabilizer = DraftStabilizer(requiredFrames = 2)
        val slot0 = SlotRef(DraftSlotKind.ALLY_PICK, 0)
        val slot1 = SlotRef(DraftSlotKind.ENEMY_PICK, 0)

        var state = DraftState(myFirstPick = true)
            .withSlot(slot1, "c9999", lock = true) // user manually locked enemy pick 0

        // Frame 1: sees c1001 on slot0 and c2222 on locked slot1 -> neither changes yet
        state = stabilizer.observe(mapOf(slot0 to "c1001", slot1 to "c2222"), state)
        assertNull(state.slotValue(slot0))
        assertEquals("c9999", state.slotValue(slot1))

        // Frame 2: same observation -> slot0 stabilizes to c1001, locked slot1 stays c9999
        state = stabilizer.observe(mapOf(slot0 to "c1001", slot1 to "c2222"), state)
        assertEquals("c1001", state.slotValue(slot0))
        assertEquals("c9999", state.slotValue(slot1))

        // Single-frame flicker to c3333 on slot0 does not overwrite
        state = stabilizer.observe(mapOf(slot0 to "c3333"), state)
        assertEquals("c1001", state.slotValue(slot0))
    }
}
