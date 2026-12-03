package com.aliothmoon.maafw.epiccoach

import kotlin.math.cos
import kotlin.math.sin

/**
 * Deterministic fake hero portrait for matcher tests. Two seeds give two clearly different faces; the same seed
 * gives the same face at any size, so an icon indexed at 112 px is matched again from a 64 px screen slot.
 */
internal fun syntheticPortrait(seed: Int, size: Int = 64, brightnessDelta: Int = 0, borderNoise: Boolean = false): IntArray {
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
