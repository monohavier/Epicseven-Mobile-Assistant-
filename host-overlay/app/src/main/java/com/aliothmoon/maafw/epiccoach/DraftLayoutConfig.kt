package com.aliothmoon.maafw.epiccoach

import kotlinx.serialization.Serializable
import kotlin.math.roundToInt

@Serializable
enum class AnchorMode {
    LEFT,
    CENTER,
    RIGHT,
}

@Serializable
data class SlotSpec(
    val ref: SlotRef,
    val anchor: AnchorMode,
    /**
     * Horizontal offset relative to screen height `H`:
     * - LEFT: distance from left edge (`left = offsetXRatioH * H`)
     * - CENTER: signed offset from horizontal center (`centerX = W / 2 + offsetXRatioH * H`)
     * - RIGHT: distance from right edge to slot's right edge (`right = W - offsetXRatioH * H`)
     */
    val offsetXRatioH: Float,
    /** Vertical top offset relative to screen height `H` (`top = yRatioH * H`). */
    val yRatioH: Float,
    /** Square portrait ROI size relative to screen height `H` (`size = sizeRatioH * H`). */
    val sizeRatioH: Float,
)

data class PixelRect(
    val left: Int,
    val top: Int,
    val right: Int,
    val bottom: Int,
) {
    val width: Int get() = (right - left).coerceAtLeast(0)
    val height: Int get() = (bottom - top).coerceAtLeast(0)
}

/**
 * Height-scaled + edge/center-anchored RTA draft slot layout.
 *
 * Works across arbitrary landscape aspect ratios (16:9, 19.5:9, 20:9, 21:9) because Epic Seven anchors
 * the ally pick column to the left edge, the preban strip to horizontal center, and the enemy pick column
 * to the right edge while scaling UI elements linearly with viewport height `H`.
 *
 * Phase 1 ships baseline ratios calibrated to standard Epic Seven RTA proportions; Phase 2 refines the
 * JSON ratios against real device screenshots without changing recognition code.
 */
@Serializable
data class DraftLayoutConfig(
    val version: Int = 1,
    val slots: List<SlotSpec>,
) {
    fun resolveSlots(width: Int, height: Int): Map<SlotRef, PixelRect> {
        if (width <= 0 || height <= 0) return emptyMap()
        val h = height.toFloat()
        val out = LinkedHashMap<SlotRef, PixelRect>(slots.size)
        for (spec in slots) {
            val size = (spec.sizeRatioH * h).roundToInt().coerceIn(16, minOf(width, height))
            val rawLeft = when (spec.anchor) {
                AnchorMode.LEFT -> (spec.offsetXRatioH * h).roundToInt()
                AnchorMode.CENTER -> (width / 2f + spec.offsetXRatioH * h - size / 2f).roundToInt()
                AnchorMode.RIGHT -> (width - spec.offsetXRatioH * h - size).roundToInt()
            }
            val left = rawLeft.coerceIn(0, (width - size).coerceAtLeast(0))
            val top = (spec.yRatioH * h).roundToInt().coerceIn(0, (height - size).coerceAtLeast(0))
            out[spec.ref] = PixelRect(left, top, left + size, top + size)
        }
        return out
    }

    companion object {
        fun default(): DraftLayoutConfig {
            val pickSize = 0.118f
            val pickStartY = 0.165f
            val pickStepY = 0.155f
            val sideEdgeOffset = 0.055f
            val prebanSize = 0.078f
            val prebanY = 0.042f

            val specs = buildList {
                // Center-anchored prebans (2 ally left of center, 2 enemy right of center)
                add(SlotSpec(SlotRef(DraftSlotKind.ALLY_PREBAN, 0), AnchorMode.CENTER, -0.220f, prebanY, prebanSize))
                add(SlotSpec(SlotRef(DraftSlotKind.ALLY_PREBAN, 1), AnchorMode.CENTER, -0.125f, prebanY, prebanSize))
                add(SlotSpec(SlotRef(DraftSlotKind.ENEMY_PREBAN, 0), AnchorMode.CENTER, 0.125f, prebanY, prebanSize))
                add(SlotSpec(SlotRef(DraftSlotKind.ENEMY_PREBAN, 1), AnchorMode.CENTER, 0.220f, prebanY, prebanSize))
                // Left-anchored ally pick slots 1..5
                for (i in 0 until 5) {
                    add(
                        SlotSpec(
                            ref = SlotRef(DraftSlotKind.ALLY_PICK, i),
                            anchor = AnchorMode.LEFT,
                            offsetXRatioH = sideEdgeOffset,
                            yRatioH = pickStartY + i * pickStepY,
                            sizeRatioH = pickSize,
                        ),
                    )
                }
                // Right-anchored enemy pick slots 1..5
                for (i in 0 until 5) {
                    add(
                        SlotSpec(
                            ref = SlotRef(DraftSlotKind.ENEMY_PICK, i),
                            anchor = AnchorMode.RIGHT,
                            offsetXRatioH = sideEdgeOffset,
                            yRatioH = pickStartY + i * pickStepY,
                            sizeRatioH = pickSize,
                        ),
                    )
                }
            }
            return DraftLayoutConfig(version = 1, slots = specs)
        }
    }
}
