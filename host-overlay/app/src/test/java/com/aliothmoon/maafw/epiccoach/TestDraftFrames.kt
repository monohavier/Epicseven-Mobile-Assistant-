package com.aliothmoon.maafw.epiccoach

import kotlin.math.roundToInt
import kotlin.math.sin

/** What one row of a pick column shows on a synthetic draft frame. */
internal enum class RowState {
    /** A dark grey slot with nothing in it. */
    EMPTY,

    /** An empty slot with the bright frame of the one that is picked next around it. */
    GLOW,

    /** A card: the hero's picture on the left, the side's colour around and right of it. */
    CARD,

    /** A card whose picture and lettering have gone grey, as a banned one does; it keeps part of the colour. */
    GREYED,

    /** A card that lost nearly all of its colour but stayed light: a card by its lightness (2026-12-05). */
    PALE,
}

/** Where the rows and columns of a draft frame are, following the measurements in design §7. */
internal class DraftGeometry(
    val width: Int,
    val height: Int,
    allyInnerLeft: Float,
    shiftY: Float = 0f,
    enemyInnerRight: Float = width - PickCardReader.ENEMY_EDGE_FROM_RIGHT * height,
) {
    val rows = 5
    val rowTop = Array(rows) { (0.167f + 0.139f * it + shiftY) * height }
    val cardHeight = 0.116f * height
    val slotWidth = 0.29f * height
    val cardWidth = 0.372f * height
    val allyLeft = allyInnerLeft
    val enemyRight = enemyInnerRight
    val enemyLeft = enemyRight - slotWidth

    fun innerLeft(kind: DraftSlotKind): Float = if (kind == DraftSlotKind.ALLY_PICK) allyLeft else enemyLeft

    fun innerRight(kind: DraftSlotKind): Float = if (kind == DraftSlotKind.ALLY_PICK) allyLeft + slotWidth else enemyRight

    /** The card of a row: wider than the slot, towards the centre. */
    fun cardLeft(kind: DraftSlotKind): Float = if (kind == DraftSlotKind.ALLY_PICK) allyLeft - 0.012f * height else enemyRight - cardWidth

    fun cardRight(kind: DraftSlotKind): Float = if (kind == DraftSlotKind.ALLY_PICK) allyLeft + cardWidth else enemyRight + 0.012f * height

    companion object {
        /** The ally column's inner left edge where the reader expects it on a screen of this shape. */
        fun expectedAllyInnerLeft(width: Int, height: Int): Float =
            (PickCardReader.ALLY_EDGE_SLOPE * (width.toFloat() / height) + PickCardReader.ALLY_EDGE_OFFSET) * height
    }
}

private const val BLACK = 0xFF040404.toInt()
private const val SLOT = 0xFF222226.toInt()
private const val GLOW = 0xFF8CD2FF.toInt()
private const val GLOW_CORE = 0xFFFFFFFF.toInt()
private val NAVY = rgb(28, 30, 37)
private val LIGHT = rgb(205, 205, 210)

private val ALLY_CARD_TOP = rgb(40, 120, 230)
private val ALLY_CARD_BOTTOM = rgb(18, 70, 170)
private val ENEMY_CARD_TOP = rgb(215, 35, 35)
private val ENEMY_CARD_BOTTOM = rgb(170, 25, 45)
private val ENEMY_ORANGE = rgb(225, 110, 50)
private val LETTERING = rgb(255, 180, 40)
private val STARS = rgb(255, 210, 60)

/**
 * A frame of the draft screen the way the game draws it (design §7): black, a column of five rows on each side with
 * the black gaps between them, and between the columns the centre piece — a blue ring at the ally side's inner
 * edge, a red one at the enemy side's, and the hovered hero's art. With [friendList] a list takes the right of the
 * frame, the way a helper program's window sits beside the game on a PC: then the enemy column is further in.
 *
 * [allyInnerLeft] is where the ally column's slots begin and [enemyInnerRight] where the enemy column's end, in pixels;
 * by default where the reader expects them on a phone's screen: both columns against its edges.
 */
internal fun draftFrame(
    width: Int,
    height: Int,
    ally: List<RowState>,
    enemy: List<RowState>,
    allyInnerLeft: Float = DraftGeometry.expectedAllyInnerLeft(width, height),
    shiftY: Float = 0f,
    centreArt: Boolean = true,
    friendList: Boolean = false,
    enemyInnerRight: Float = width - PickCardReader.ENEMY_EDGE_FROM_RIGHT * height,
): DecodedFrame {
    val pixels = IntArray(width * height) { BLACK }
    val g = DraftGeometry(width, height, allyInnerLeft, shiftY, enemyInnerRight)
    for (row in 0 until g.rows) {
        drawRow(pixels, g, DraftSlotKind.ALLY_PICK, row, ally[row])
        drawRow(pixels, g, DraftSlotKind.ENEMY_PICK, row, enemy[row])
    }
    if (centreArt) drawCentre(pixels, g)
    if (friendList) {
        val panelLeft = (width - 0.14f * width).roundToInt()
        fill(pixels, width, height, panelLeft.toFloat(), 0f, width.toFloat(), height.toFloat()) { _, _ -> rgb(10, 14, 24) }
        // Small vivid portraits in the list: not cards
        for (i in 0 until 6) {
            val y0 = (0.18f + 0.12f * i) * height
            fill(pixels, width, height, panelLeft + 0.015f * width, y0, panelLeft + 0.015f * width + 0.07f * height, y0 + 0.07f * height) { _, _ ->
                if (i % 2 == 0) ALLY_CARD_TOP else ENEMY_CARD_TOP
            }
        }
    }
    return DecodedFrame(width, height, pixels)
}

/**
 * The World Arena lobby, as far as the reader is concerned: a dark navy panel over the whole frame, with slot-sized
 * pieces of it exactly where the columns would be — but no black gap above or below any of them.
 */
internal fun lobbyFrame(width: Int, height: Int): DecodedFrame {
    val pixels = IntArray(width * height) { NAVY }
    val g = DraftGeometry(width, height, DraftGeometry.expectedAllyInnerLeft(width, height))
    val top = g.rowTop.first()
    val bottom = g.rowTop.last() + g.cardHeight
    // the emblem left of the ally column, and a banner right of the enemy one
    fill(pixels, width, height, 0.03f * height, top, g.allyLeft, bottom) { _, _ -> GLOW }
    fill(pixels, width, height, g.enemyRight + 0.01f * height, top, width - 0.02f * height, bottom) { _, _ -> ENEMY_ORANGE }
    // lettering across the middle, so that the navy is only slot-wide
    fill(pixels, width, height, g.innerRight(DraftSlotKind.ALLY_PICK), top, g.innerLeft(DraftSlotKind.ENEMY_PICK), bottom) { _, _ -> LIGHT }
    return DecodedFrame(width, height, pixels)
}

/** The lobby with cards painted where the ally column is: a screen that would read as picks, were it read. */
internal fun lobbyWithCards(width: Int, height: Int): DecodedFrame {
    val frame = lobbyFrame(width, height)
    val g = DraftGeometry(width, height, DraftGeometry.expectedAllyInnerLeft(width, height))
    for (row in 0 until g.rows) drawRow(frame.pixels, g, DraftSlotKind.ALLY_PICK, row, RowState.CARD)
    return frame
}

/** The draft screen under a strong light-and-shadow pattern: another screen as far as a registered one is concerned. */
internal fun patterned(frame: DecodedFrame, seed: Int): DecodedFrame {
    val out = IntArray(frame.pixels.size)
    for (i in out.indices) {
        val x = i % frame.width
        val y = i / frame.width
        val p = frame.pixels[i]
        val scale = 0.55f + 0.45f * (0.5f + 0.5f * sin(x * 0.21f + seed) * sin(y * 0.17f + seed * 2f))
        out[i] = rgb(
            (((p ushr 16) and 0xFF) * scale).roundToInt(),
            (((p ushr 8) and 0xFF) * scale).roundToInt(),
            ((p and 0xFF) * scale).roundToInt(),
        )
    }
    return DecodedFrame(frame.width, frame.height, out)
}

/** The picture on a card: skin, hair, cloth — nothing in either side's colour, nor the grey of an empty slot. */
private val ART = intArrayOf(
    rgb(235, 190, 160), rgb(90, 60, 40), rgb(70, 130, 80), rgb(240, 240, 240), rgb(70, 40, 60),
    rgb(150, 110, 140), rgb(200, 170, 120), rgb(24, 20, 40),
)

private fun artColor(x: Int, y: Int): Int = ART[((x ushr 3) * 7 + (y ushr 3) * 13) % ART.size]

/** Whether [pixel] is one of the colours of the picture on a card. */
internal fun isDraftArt(pixel: Int): Boolean = ART.contains(pixel)

/** Whether [pixel] is the black of the frame: the gap between the rows. */
internal fun isDraftBackground(pixel: Int): Boolean = pixel == BLACK

/** A greyed card's picture: greys of a value the reader also sees in an empty slot. */
private fun greyArtColor(x: Int, y: Int): Int {
    val v = 50 + (((x ushr 3) * 7 + (y ushr 3) * 13) % 5) * 14
    return rgb(v, v, v + 2)
}

private fun drawRow(pixels: IntArray, g: DraftGeometry, kind: DraftSlotKind, row: Int, state: RowState) {
    val top = g.rowTop[row]
    val bottom = top + g.cardHeight
    val ally = kind == DraftSlotKind.ALLY_PICK
    when (state) {
        RowState.EMPTY, RowState.GLOW -> {
            val x0 = g.innerLeft(kind)
            val x1 = g.innerRight(kind)
            fill(pixels, g.width, g.height, x0, top, x1, bottom) { _, _ -> SLOT }
            if (state == RowState.GLOW) {
                val t = 0.012f * g.height
                fill(pixels, g.width, g.height, x0 - t, top - t, x1 + t, top) { _, _ -> GLOW }
                fill(pixels, g.width, g.height, x0 - t, bottom, x1 + t, bottom + t) { _, _ -> GLOW }
                fill(pixels, g.width, g.height, x0 - t, top - t, x0, bottom + t) { _, _ -> GLOW }
                fill(pixels, g.width, g.height, x1, top - t, x1 + t, bottom + t) { _, _ -> GLOW }
                fill(pixels, g.width, g.height, x0, top, x0 + 0.003f * g.height, bottom) { _, _ -> GLOW_CORE }
                fill(pixels, g.width, g.height, x1 - 0.003f * g.height, top, x1, bottom) { _, _ -> GLOW_CORE }
            }
        }

        RowState.CARD -> {
            val x0 = g.cardLeft(kind)
            val x1 = g.cardRight(kind)
            val width = x1 - x0
            val artShare = if (ally) 0.52f else 0.48f
            val artLeft = if (ally) x0 else x1 - width * artShare
            val artRight = if (ally) x0 + width * artShare else x1
            fill(pixels, g.width, g.height, x0, top, x1, bottom) { x, _ -> sideColor(ally, (x - x0) / width, 1f) }
            fill(pixels, g.width, g.height, artLeft, top, artRight, bottom) { x, y -> artColor(x, y) }
            // "Lv. 60" and the stars, in the colour part
            val colourLeft = if (ally) artRight else x0
            val textLeft = colourLeft + width * 0.04f
            fill(pixels, g.width, g.height, textLeft, top + g.cardHeight * 0.25f, textLeft + width * 0.3f, top + g.cardHeight * 0.5f) { _, _ -> LETTERING }
            fill(pixels, g.width, g.height, textLeft, top + g.cardHeight * 0.68f, textLeft + width * 0.28f, top + g.cardHeight * 0.84f) { _, _ -> STARS }
            if (!ally) {
                // the red card's colour runs into orange towards its lower edge
                fill(pixels, g.width, g.height, x0, bottom - g.cardHeight * 0.2f, artLeft, bottom) { _, _ -> ENEMY_ORANGE }
            }
        }

        RowState.GREYED, RowState.PALE -> {
            val x0 = g.cardLeft(kind)
            val x1 = g.cardRight(kind)
            val width = x1 - x0
            val artShare = 0.5f
            val artLeft = if (ally) x0 else x1 - width * artShare
            val artRight = if (ally) x0 + width * artShare else x1
            val tint = if (state == RowState.GREYED) 0.6f else 0.2f
            fill(pixels, g.width, g.height, x0, top, x1, bottom) { x, _ -> sideColor(ally, (x - x0) / width, tint) }
            fill(pixels, g.width, g.height, artLeft, top, artRight, bottom) { x, y -> greyArtColor(x, y) }
        }
    }
}

/** The side's colour along the card, mixed towards grey so that [tint] of the colour is left. */
private fun sideColor(ally: Boolean, t: Float, tint: Float): Int {
    val top = if (ally) ALLY_CARD_TOP else ENEMY_CARD_TOP
    val bottom = if (ally) ALLY_CARD_BOTTOM else ENEMY_CARD_BOTTOM
    fun channel(shift: Int): Int {
        val a = (top shr shift) and 0xFF
        val b = (bottom shr shift) and 0xFF
        return (a + (b - a) * t).roundToInt()
    }
    val r = channel(16)
    val g = channel(8)
    val b = channel(0)
    if (tint >= 1f) return rgb(r, g, b)
    val luma = (r * 0.3f + g * 0.59f + b * 0.11f).roundToInt()
    return rgb(
        luma + ((r - luma) * tint).roundToInt(),
        luma + ((g - luma) * tint).roundToInt(),
        luma + ((b - luma) * tint).roundToInt(),
    )
}

/** The ring and the hero art between the columns: vivid blue on the ally side, red on the enemy side. */
private fun drawCentre(pixels: IntArray, g: DraftGeometry) {
    val allyArcX = g.allyLeft + g.cardWidth + 0.02f * g.height
    val enemyArcX = g.enemyRight - g.cardWidth - 0.02f * g.height
    fill(pixels, g.width, g.height, allyArcX, 0.12f * g.height, allyArcX + 0.025f * g.height, 0.92f * g.height) { _, _ -> ALLY_CARD_TOP }
    fill(pixels, g.width, g.height, enemyArcX - 0.025f * g.height, 0.12f * g.height, enemyArcX, 0.92f * g.height) { _, _ -> ENEMY_CARD_TOP }
    // the hovered hero's art, a block of mixed colours, reaching a little over the ally column's inner edge
    val artLeft = allyArcX - 0.05f * g.height
    val artRight = enemyArcX + 0.05f * g.height
    fill(pixels, g.width, g.height, artLeft, 0.2f * g.height, artRight, 0.8f * g.height) { x, y -> artColor(x, y) }
}

internal fun rgb(r: Int, g: Int, b: Int): Int =
    (0xFF shl 24) or (r.coerceIn(0, 255) shl 16) or (g.coerceIn(0, 255) shl 8) or b.coerceIn(0, 255)

/** Paints the rectangle given in floats, clipped to the frame, with what [color] says for each pixel. */
private inline fun fill(
    pixels: IntArray,
    width: Int,
    height: Int,
    x0: Float,
    y0: Float,
    x1: Float,
    y1: Float,
    color: (Int, Int) -> Int,
) {
    val left = x0.roundToInt().coerceIn(0, width)
    val right = x1.roundToInt().coerceIn(0, width)
    val top = y0.roundToInt().coerceIn(0, height)
    val bottom = y1.roundToInt().coerceIn(0, height)
    for (y in top until bottom) {
        val base = y * width
        for (x in left until right) pixels[base + x] = color(x, y)
    }
}
