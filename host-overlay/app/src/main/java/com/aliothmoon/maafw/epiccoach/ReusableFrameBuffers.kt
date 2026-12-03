package com.aliothmoon.maafw.epiccoach

import android.graphics.Bitmap

/**
 * Frame-sized buffers handed out again on every capture tick. A draft session takes about two frames a second for as
 * long as it lasts; without this each tick left a multi-megapixel array for the collector.
 *
 * Only the capture coroutine uses it, so nothing here is synchronised. The [DecodedFrame] a decode produces is valid
 * until the next decode: whatever keeps pixels copies them out, as [EpicCoachController] does for each slot.
 */
class ReusableFrameBuffers {
    private var pixels = IntArray(0)

    /** A pixel array with room for `size` ints: the same array whenever it is already large enough. */
    fun pixelsFor(size: Int): IntArray {
        if (pixels.size < size) pixels = IntArray(size)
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
