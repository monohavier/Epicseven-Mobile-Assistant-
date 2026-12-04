package com.aliothmoon.maafw.epiccoach

import kotlin.math.abs
import kotlin.math.sqrt

data class PortraitMatchResult(
    val code: String,
    val score: Float,
    val margin: Float,
)

/**
 * Pure-Kotlin hero portrait matcher operating on ARGB pixel buffers.
 *
 * Each 112x112 circular portrait icon (and each cropped screen slot) is downsampled to 32x32,
 * masked to the inner disk (`r <= 0.42 * 32`, excluding circular frames and corner badges),
 * normalized per-channel for brightness/contrast invariance, combined with inner Sobel gradient
 * magnitude, and L2-normalized. Matching 1 slot against 394 heroes takes < 1 ms on ARM64.
 */
class PortraitMatcher(
    private val minScore: Float = 0.72f,
    private val strongScore: Float = 0.85f,
    private val minMargin: Float = 0.04f,
    private val minLumaStdDev: Float = 10.0f,
) {
    private val vectors = LinkedHashMap<String, FloatArray>()

    /**
     * Every indexed vector in one contiguous array, so that a match reads its way through memory once instead of
     * chasing a few hundred small arrays. Built on the first match after the index changed: icons still being indexed
     * while the capture loop already runs cost at most one rebuild each, never one per icon.
     */
    private class FlatIndex(val codes: List<String>, val flat: FloatArray, val dim: Int)

    @Volatile
    private var index: FlatIndex? = null

    @Synchronized
    fun clear() {
        vectors.clear()
        index = null
    }

    @Synchronized
    fun indexHero(code: String, vector: FloatArray) {
        vectors[code] = vector
        index = null
    }

    @Synchronized
    fun indexedCount(): Int = vectors.size

    @Synchronized
    fun isIndexed(code: String): Boolean = vectors.containsKey(code)

    fun extractVector(argb: IntArray, width: Int, height: Int): FloatArray? {
        if (width <= 0 || height <= 0 || argb.size.toLong() < width.toLong() * height.toLong()) return null
        val rBuf = FloatArray(GRID_PIXELS)
        val gBuf = FloatArray(GRID_PIXELS)
        val bBuf = FloatArray(GRID_PIXELS)
        val luma = FloatArray(GRID_PIXELS)

        val scaleX = width.toFloat() / GRID
        val scaleY = height.toFloat() / GRID
        for (gy in 0 until GRID) {
            val sy = ((gy + 0.5f) * scaleY - 0.5f).coerceIn(0f, (height - 1).toFloat())
            val y0 = sy.toInt()
            val y1 = (y0 + 1).coerceAtMost(height - 1)
            val wy = sy - y0
            val row0 = y0 * width
            val row1 = y1 * width
            for (gx in 0 until GRID) {
                val sx = ((gx + 0.5f) * scaleX - 0.5f).coerceIn(0f, (width - 1).toFloat())
                val x0 = sx.toInt()
                val x1 = (x0 + 1).coerceAtMost(width - 1)
                val wx = sx - x0

                val p00 = argb[row0 + x0]
                val p10 = argb[row0 + x1]
                val p01 = argb[row1 + x0]
                val p11 = argb[row1 + x1]

                val w00 = (1f - wx) * (1f - wy)
                val w10 = wx * (1f - wy)
                val w01 = (1f - wx) * wy
                val w11 = wx * wy

                val r = ((p00 ushr 16) and 0xFF) * w00 + ((p10 ushr 16) and 0xFF) * w10 +
                    ((p01 ushr 16) and 0xFF) * w01 + ((p11 ushr 16) and 0xFF) * w11
                val g = ((p00 ushr 8) and 0xFF) * w00 + ((p10 ushr 8) and 0xFF) * w10 +
                    ((p01 ushr 8) and 0xFF) * w01 + ((p11 ushr 8) and 0xFF) * w11
                val b = (p00 and 0xFF) * w00 + (p10 and 0xFF) * w10 +
                    (p01 and 0xFF) * w01 + (p11 and 0xFF) * w11

                val idx = gy * GRID + gx
                rBuf[idx] = r
                gBuf[idx] = g
                bBuf[idx] = b
                luma[idx] = 0.299f * r + 0.587f * g + 0.114f * b
            }
        }

        // Check inner-disk luminance variance to reject empty/solid slots immediately
        var lumaSum = 0.0
        for (i in MASK_INDICES) lumaSum += luma[i]
        val lumaMean = (lumaSum / MASK_COUNT).toFloat()
        var lumaVar = 0.0
        for (i in MASK_INDICES) {
            val d = luma[i] - lumaMean
            lumaVar += d * d
        }
        if (sqrt(lumaVar / MASK_COUNT).toFloat() < minLumaStdDev) return null

        val out = FloatArray(MASK_COUNT * 4)
        // Per-channel zero-mean unit-variance RGB inside the circular mask
        fillNormalizedChannel(rBuf, out, 0)
        fillNormalizedChannel(gBuf, out, MASK_COUNT)
        fillNormalizedChannel(bBuf, out, MASK_COUNT * 2)

        // Sobel gradient magnitude on luminance inside the circular mask
        var edgeSq = 0.0
        val edgeOffset = MASK_COUNT * 3
        for (k in 0 until MASK_COUNT) {
            val idx = MASK_INDICES[k]
            val x = idx % GRID
            val y = idx / GRID
            val xm = (x - 1).coerceAtLeast(0)
            val xp = (x + 1).coerceAtMost(GRID - 1)
            val ym = (y - 1).coerceAtLeast(0)
            val yp = (y + 1).coerceAtMost(GRID - 1)
            val gx = luma[y * GRID + xp] - luma[y * GRID + xm]
            val gy = luma[yp * GRID + x] - luma[ym * GRID + x]
            val mag = abs(gx) + abs(gy)
            out[edgeOffset + k] = mag
            edgeSq += mag * mag
        }
        val edgeNorm = sqrt(edgeSq).toFloat()
        if (edgeNorm > 1e-4f) {
            val scale = EDGE_WEIGHT / edgeNorm
            for (k in 0 until MASK_COUNT) out[edgeOffset + k] *= scale
        }

        // Final L2 normalization so dot product == cosine similarity
        var totalSq = 0.0
        for (v in out) totalSq += v * v
        val totalNorm = sqrt(totalSq).toFloat()
        if (totalNorm < 1e-5f) return null
        val inv = 1f / totalNorm
        for (i in out.indices) out[i] *= inv
        return out
    }

    fun match(argb: IntArray, width: Int, height: Int): PortraitMatchResult? {
        val query = extractVector(argb, width, height) ?: return null
        val index = flatIndex(query.size) ?: return null
        val dim = index.dim
        val flat = index.flat
        var bestCode: String? = null
        var bestScore = Float.NEGATIVE_INFINITY
        var secondScore = Float.NEGATIVE_INFINITY
        for (i in index.codes.indices) {
            val base = i * dim
            var dot = 0f
            for (k in 0 until dim) dot += query[k] * flat[base + k]
            if (dot > bestScore) {
                secondScore = bestScore
                bestScore = dot
                bestCode = index.codes[i]
            } else if (dot > secondScore) {
                secondScore = dot
            }
        }
        val winner = bestCode ?: return null
        val margin = if (secondScore.isFinite()) bestScore - secondScore else bestScore
        if (bestScore < minScore) return null
        if (bestScore < strongScore && margin < minMargin) return null
        return PortraitMatchResult(winner, bestScore, margin)
    }

    /** The flat index for vectors of `dim` floats, built now when the index changed since it was last used. */
    private fun flatIndex(dim: Int): FlatIndex? {
        index?.let {
            if (it.dim == dim) return it
        }
        return synchronized(this) {
            index?.takeIf { it.dim == dim }?.let { return it }
            val sized = vectors.entries.filter { it.value.size == dim }
            if (sized.isEmpty()) return null
            val flat = FloatArray(sized.size * dim)
            val codes = ArrayList<String>(sized.size)
            sized.forEachIndexed { i, entry ->
                entry.value.copyInto(flat, i * dim)
                codes += entry.key
            }
            FlatIndex(codes, flat, dim).also { index = it }
        }
    }

    private fun fillNormalizedChannel(buf: FloatArray, out: FloatArray, offset: Int) {
        var sum = 0.0
        for (idx in MASK_INDICES) sum += buf[idx]
        val mean = (sum / MASK_COUNT).toFloat()
        var sq = 0.0
        for (k in 0 until MASK_COUNT) {
            val d = buf[MASK_INDICES[k]] - mean
            out[offset + k] = d
            sq += d * d
        }
        val norm = sqrt(sq).toFloat()
        if (norm > 1e-4f) {
            val inv = 1f / norm
            for (k in 0 until MASK_COUNT) out[offset + k] *= inv
        } else {
            for (k in 0 until MASK_COUNT) out[offset + k] = 0f
        }
    }

    companion object {
        private const val GRID = 32
        private const val GRID_PIXELS = GRID * GRID
        private const val EDGE_WEIGHT = 0.5f

        private val MASK_INDICES: IntArray = buildList {
            val center = (GRID - 1) / 2f
            val rMax = GRID * 0.42f
            val rMaxSq = rMax * rMax
            for (y in 0 until GRID) {
                for (x in 0 until GRID) {
                    val dx = x - center
                    val dy = y - center
                    if (dx * dx + dy * dy <= rMaxSq) add(y * GRID + x)
                }
            }
        }.toIntArray()

        private val MASK_COUNT: Int = MASK_INDICES.size
    }
}
