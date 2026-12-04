package com.aliothmoon.maafw.epiccoach

import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.DataInputStream
import java.io.DataOutputStream
import kotlin.math.sqrt

/** What [ScreenTemplateGate] makes of one captured frame. */
sealed class ScreenVerdict {
    /** No screen is registered for this frame size: every frame is read, as it was before there was a gate. */
    object Open : ScreenVerdict()

    data class DraftScreen(val ratio: Float) : ScreenVerdict()
    data class OtherScreen(val ratio: Float) : ScreenVerdict()

    /** The frame and the registered screens have too little texture in common to compare. */
    object Unclear : ScreenVerdict()
}

/**
 * Tells the draft screen from every other screen of the game by comparing a frame with screens the user registered
 * while the draft was on.
 *
 * A frame is cut into a fixed grid of blocks. Each block is reduced to a small brightness-normalized luma patch, or
 * to "flat" when nothing is drawn there. The frame is the registered screen when at least [minMatchRatio] of the
 * blocks textured on both sides agree. What changes while a draft runs (the hero grid, the portraits, the timer)
 * only lowers that share, so one registration covers a phase; registering the other phases adds a screen each.
 *
 * Pure Kotlin on ARGB buffers, like [PortraitMatcher]: 84 blocks of 8x8 samples take well under a millisecond.
 */
class ScreenTemplateGate(
    private val blockCos: Float = BLOCK_COS,
    private val minMatchRatio: Float = MIN_MATCH_RATIO,
    private val minComparableBlocks: Int = MIN_COMPARABLE_BLOCKS,
) {
    private class Template(val blocks: Array<FloatArray?>)

    private var frameWidth = 0
    private var frameHeight = 0
    private val templates = ArrayList<Template>()

    /** Reused from frame to frame; both entry points are synchronized on this gate. */
    private val scratch = arrayOfNulls<FloatArray>(COLS * ROWS)

    /** How many screens are registered for the frame size seen last. */
    val registered: Int get() = synchronized(this) { templates.size }

    /**
     * Adds the frame as a draft screen. A frame that already is one of the registered screens replaces that one
     * (it is the same screen, maybe a moment later), so that the oldest one is not crowded out for nothing.
     * Returns how many are registered now.
     */
    fun register(pixels: IntArray, width: Int, height: Int): Int = synchronized(this) {
        if (width <= 0 || height <= 0 || pixels.size.toLong() < width.toLong() * height.toLong()) return templates.size
        if (width != frameWidth || height != frameHeight) {
            // Screens of another size cannot be compared with these: they start over
            templates.clear()
            frameWidth = width
            frameHeight = height
        }
        val blocks = blocksOf(pixels, width, height)
        val existing = templates.indexOfFirst { agrees(blocks, it, SAME_SCREEN_RATIO) }
        val template = Template(blocks.map { it?.copyOf() }.toTypedArray())
        if (existing >= 0) {
            templates[existing] = template
        } else {
            if (templates.size >= MAX_TEMPLATES) templates.removeAt(0)
            templates += template
        }
        templates.size
    }

    fun clear(): Unit = synchronized(this) {
        templates.clear()
    }

    /** Takes the registrations of [other] in place of its own without nested locking. */
    fun replaceWith(other: ScreenTemplateGate) {
        if (this === other) return
        val (otherW, otherH, copies) = synchronized(other) {
            Triple(
                other.frameWidth,
                other.frameHeight,
                other.templates.map { Template(it.blocks.map { block -> block?.copyOf() }.toTypedArray()) },
            )
        }
        synchronized(this) {
            templates.clear()
            frameWidth = otherW
            frameHeight = otherH
            templates.addAll(copies)
        }
    }

    fun evaluate(pixels: IntArray, width: Int, height: Int): ScreenVerdict = synchronized(this) {
        if (templates.isEmpty() || width != frameWidth || height != frameHeight || pixels.size.toLong() < width.toLong() * height.toLong()) {
            return ScreenVerdict.Open
        }
        val blocks = blocksOf(pixels, width, height)
        var bestRatio = Float.NEGATIVE_INFINITY
        for (template in templates) {
            val ratio = agreement(blocks, template)
            if (ratio == null) continue
            bestRatio = maxOf(bestRatio, ratio)
        }
        return when {
            bestRatio == Float.NEGATIVE_INFINITY -> ScreenVerdict.Unclear
            bestRatio >= minMatchRatio -> ScreenVerdict.DraftScreen(bestRatio)
            else -> ScreenVerdict.OtherScreen(bestRatio)
        }
    }

    /** Whether the frame agrees with [template] in at least [ratio] of the blocks that can be compared. */
    private fun agrees(blocks: Array<FloatArray?>, template: Template, ratio: Float): Boolean =
        agreement(blocks, template)?.let { it >= ratio } == true

    fun encode(): ByteArray = synchronized(this) {
        val bytes = ByteArrayOutputStream()
        DataOutputStream(bytes).use { out ->
            out.writeInt(MAGIC)
            out.writeInt(VERSION)
            out.writeInt(frameWidth)
            out.writeInt(frameHeight)
            out.writeInt(templates.size)
            for (template in templates) {
                for (block in template.blocks) {
                    if (block == null) {
                        out.writeBoolean(false)
                    } else {
                        out.writeBoolean(true)
                        for (v in block) out.writeFloat(v)
                    }
                }
            }
        }
        bytes.toByteArray()
    }

    /** The blocks of [pixels] that have something drawn in them, in [scratch]; flat ones are null. */
    private fun blocksOf(pixels: IntArray, width: Int, height: Int): Array<FloatArray?> {
        val cellW = width.toFloat() / COLS
        val cellH = height.toFloat() / ROWS
        // The middle of the cell, so that a border between two pieces of UI does not land in two blocks
        val padX = cellW * 0.1f
        val padY = cellH * 0.1f
        for (row in 0 until ROWS) {
            val top = row * cellH + padY
            val bottom = (row + 1) * cellH - padY
            for (col in 0 until COLS) {
                scratch[row * COLS + col] = block(
                    pixels, width, height,
                    col * cellW + padX, top, (col + 1) * cellW - padX, bottom,
                )
            }
        }
        return scratch
    }

    /** [SAMPLE]x[SAMPLE] luma samples of one region, zero-mean and unit-variance; null when the region is flat. */
    private fun block(
        pixels: IntArray,
        width: Int,
        height: Int,
        x0: Float,
        y0: Float,
        x1: Float,
        y1: Float,
    ): FloatArray? {
        val out = FloatArray(SAMPLE * SAMPLE)
        var sum = 0.0
        for (sy in 0 until SAMPLE) {
            val fy = (y0 + (sy + 0.5f) * (y1 - y0) / SAMPLE - 0.5f).coerceIn(0f, (height - 1).toFloat())
            val yA = fy.toInt()
            val yB = (yA + 1).coerceAtMost(height - 1)
            val wy = fy - yA
            for (sx in 0 until SAMPLE) {
                val fx = (x0 + (sx + 0.5f) * (x1 - x0) / SAMPLE - 0.5f).coerceIn(0f, (width - 1).toFloat())
                val xA = fx.toInt()
                val xB = (xA + 1).coerceAtMost(width - 1)
                val wx = fx - xA
                val top = (1f - wx) * luma(pixels[yA * width + xA]) + wx * luma(pixels[yA * width + xB])
                val bottom = (1f - wx) * luma(pixels[yB * width + xA]) + wx * luma(pixels[yB * width + xB])
                out[sy * SAMPLE + sx] = (1f - wy) * top + wy * bottom
                sum += out[sy * SAMPLE + sx]
            }
        }
        val mean = (sum / out.size).toFloat()
        var sq = 0.0
        for (i in out.indices) {
            val d = out[i] - mean
            out[i] = d
            sq += d * d
        }
        val norm = sqrt(sq).toFloat()
        if (norm / sqrt(out.size.toFloat()) < FLAT_STD_DEV) return null
        val inv = 1f / norm
        for (i in out.indices) out[i] *= inv
        return out
    }

    private fun luma(argb: Int): Float =
        0.299f * ((argb ushr 16) and 0xFF) + 0.587f * ((argb ushr 8) and 0xFF) + 0.114f * (argb and 0xFF)

    /**
     * The share of blocks textured on both sides that agree; null when there are too few of them to compare, so that
     * a frame which is mostly blank never passes for a screen (nor fails for one).
     */
    private fun agreement(blocks: Array<FloatArray?>, template: Template): Float? {
        var comparable = 0
        var agreeing = 0
        for (i in blocks.indices) {
            val a = blocks[i] ?: continue
            val b = template.blocks[i] ?: continue
            comparable++
            var dot = 0f
            for (k in a.indices) dot += a[k] * b[k]
            if (dot >= blockCos) agreeing++
        }
        return if (comparable < minComparableBlocks) null else agreeing.toFloat() / comparable
    }

    companion object {
        /** The frame is 12x7 blocks: fine enough that the slot columns count on their own, coarse enough to be quick. */
        const val COLS = 12
        const val ROWS = 7
        const val SAMPLE = 8

        /** Cosine similarity from which a block is "the same". Identical pixels give about 0.97 after JPEG. */
        const val BLOCK_COS = 0.85f

        /** The share of agreeing blocks from which the frame is the registered screen. */
        const val MIN_MATCH_RATIO = 0.5f

        /** Fewer textured blocks in common than this says nothing either way. */
        const val MIN_COMPARABLE_BLOCKS = 16

        /** Luma standard deviation in 0..255 below which a block has nothing drawn in it. */
        const val FLAT_STD_DEV = 6.0f

        const val MAX_TEMPLATES = 8
        private const val SAME_SCREEN_RATIO = 0.8f
        private const val MAGIC = 0x53544350 // "STCP"
        private const val VERSION = 1

        /** The gate as it was stored, or null when the bytes are damaged or of another version. */
        fun decode(bytes: ByteArray): ScreenTemplateGate? {
            return try {
                DataInputStream(ByteArrayInputStream(bytes)).use { input ->
                    val gate = ScreenTemplateGate()
                    if (input.readInt() != MAGIC) return null
                    if (input.readInt() != VERSION) return null
                    gate.frameWidth = input.readInt()
                    gate.frameHeight = input.readInt()
                    val count = input.readInt()
                    if (gate.frameWidth <= 0 || gate.frameHeight <= 0 || count !in 0..MAX_TEMPLATES) return null
                    repeat(count) {
                        val blocks = arrayOfNulls<FloatArray>(COLS * ROWS)
                        for (i in blocks.indices) {
                            blocks[i] = if (input.readBoolean()) {
                                FloatArray(SAMPLE * SAMPLE).also { vector ->
                                    for (k in vector.indices) {
                                        val v = input.readFloat()
                                        if (!v.isFinite()) return null
                                        vector[k] = v
                                    }
                                }
                            } else {
                                null
                            }
                        }
                        gate.templates += Template(blocks)
                    }
                    gate
                }
            } catch (e: Exception) {
                null
            }
        }
    }
}
