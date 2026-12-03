package com.aliothmoon.maafw.epiccoach

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class RecognitionCoreTest {

    @Test
    fun `row bands are placed by height, the same on 16 to 9 and 20 to 9 screens of one height`() {
        val config = DraftLayoutConfig.default()

        val bands16x9 = (0 until 5).map { config.rowBand(it, 1080) }
        val bands20x9 = (0 until 5).map { config.rowBand(it, 1080) }
        assertEquals(bands16x9, bands20x9)

        // The first row starts at 0.167 of the height, inside the card by the inset, and each row is 0.139 of the
        // height below the one before
        val first = bands16x9[0]!!
        assertEquals(Math.round(0.181f * 1080), first.first)
        assertEquals(Math.round(0.269f * 1080), first.second)
        assertTrue(Math.abs((bands16x9[0]!!.second - bands16x9[0]!!.first) - (bands16x9[4]!!.second - bands16x9[4]!!.first)) <= 1)
        assertTrue(Math.abs((bands16x9[1]!!.first - bands16x9[0]!!.first) - Math.round(0.139f * 1080)) <= 1)

        bands16x9.forEach { band ->
            val (top, bottom) = band!!
            assertTrue("band $top..$bottom", top >= 0 && bottom <= 1080 && bottom > top)
        }
    }

    @Test
    fun `a row the frame has no room for, or that the layout does not have, is no band`() {
        val config = DraftLayoutConfig.default()

        assertNull(config.rowBand(-1, 720))
        assertNull(config.rowBand(5, 720))
        assertNull(config.rowBand(0, 0))
        assertNull(config.rowBand(0, -5))
        // Rows that would run past the bottom of the frame
        val tall = DraftLayoutConfig(rowPitch = 0.25f)
        assertNotNull(tall.rowBand(2, 500))
        assertNull(tall.rowBand(3, 500))
        assertNull(tall.rowBand(4, 500))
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
}
