package com.aliothmoon.maafw.epiccoach

import android.graphics.Bitmap

/**
 * Frame-sized buffers handed out again on every capture tick. A draft session takes about two frames a second for as
 * long as it lasts; without this each tick left a multi-megapixel array for the collector.
 *
 * Only the capture coroutine uses it, so nothing here is synchronised; callers cancel and join that coroutine before
 * clearing the pool. The [DecodedFrame] a decode produces is valid until the next decode.
 */
class ReusableFrameBuffers {
    private var pixels = IntArray(0)

    /** A pixel array with room for `size` ints: the same array whenever it is already large enough. */
    fun pixelsFor(size: Int): IntArray {
        val needed = size.coerceAtLeast(0)
        if (pixels.size < needed) pixels = IntArray(needed)
        return pixels
    }

    /** The bitmap of the last frame, given back to the decoder so it decodes into the same memory. */
    var reusableBitmap: Bitmap? = null

    fun clear() {
        // Not recycled: on current Android that does nothing, and a bitmap nobody draws is simply collected
        reusableBitmap = null
        pixels = IntArray(0)
    }

    fun retainedPixelCount(): Int = pixels.size
}
