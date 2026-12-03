package com.aliothmoon.maafw.epiccoach

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

class PortraitMatcherIndexTest {

    @Test
    fun `isIndexed reports what the matcher can match and a hero indexed later is matchable without any reset`() {
        val matcher = PortraitMatcher()
        assertFalse(matcher.isIndexed("c1001"))

        matcher.indexHero("c1001", matcher.extractVector(syntheticPortrait(1, 112), 112, 112)!!)
        assertTrue(matcher.isIndexed("c1001"))
        assertFalse(matcher.isIndexed("c1002"))
        assertEquals("c1001", matcher.match(syntheticPortrait(1, 64), 64, 64)!!.code)

        // Icons finish indexing while the capture loop may already be matching: no stale index snapshot
        matcher.indexHero("c1002", matcher.extractVector(syntheticPortrait(2, 112), 112, 112)!!)
        assertTrue(matcher.isIndexed("c1002"))
        assertEquals("c1002", matcher.match(syntheticPortrait(2, 64), 64, 64)!!.code)

        matcher.clear()
        assertEquals(0, matcher.indexedCount())
        assertFalse(matcher.isIndexed("c1001"))
        assertNull(matcher.match(syntheticPortrait(1, 64), 64, 64))
    }
}

class ReusableFrameBuffersTest {

    @Test
    fun `pixel buffer grows once and is then handed out unchanged`() {
        val buffers = ReusableFrameBuffers()
        val first = buffers.pixelsFor(16 * 16)
        assertEquals(256, first.size)
        assertSame(first, buffers.pixelsFor(16 * 16))
        assertSame(first, buffers.pixelsFor(8 * 8))
        val grown = buffers.pixelsFor(1920 * 1080)
        assertEquals(1920 * 1080, grown.size)
        assertSame(grown, buffers.pixelsFor(1280 * 720))
    }

    @Test
    fun `clear releases the buffer so a stopped helper holds no frame memory`() {
        val buffers = ReusableFrameBuffers()
        val big = buffers.pixelsFor(2400 * 1080)
        assertEquals(2400 * 1080, big.size)
        buffers.clear()
        assertEquals(0, buffers.retainedPixelCount())
    }
}
