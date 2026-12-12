package com.aliothmoon.maafw.epiccoach

import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.DataInputStream
import java.io.DataOutputStream
import kotlinx.serialization.Serializable
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

/**
 * Where the pick cards of the RTA draft are on the virtual display, as shares of the frame height `H`.
 *
 * Measured (2026-12-03) on screenshots of the current draft screen found on the web (design §7): each side's five
 * picks are a column of wide cards along the edge, the ally ones blue and the enemy ones red, an empty slot dark grey
 * with the black gap between the rows above and below it. The rows are placed by height on every screen seen (16:9
 * and 19.5:9, within about 0.02 of the height); how far the columns sit from the edges is not, so the reader finds
 * each column from its empty slots rather than from a fixed rectangle (see [PickCardReader]).
 *
 * The pre-bans are small circular icons in a row at the bottom centre whose number (2 or 4) and place change; they
 * are not read from the screen.
 */
@Serializable
data class DraftLayoutConfig(
    val version: Int = 2,
    /** Top of the first card row, from the top of the frame. */
    val firstRowTop: Float = 0.167f,
    /** From the top of one row to the top of the next. */
    val rowPitch: Float = 0.139f,
    /** Height of a card. */
    val rowHeight: Float = 0.116f,
    val rows: Int = 5,
) {
    /**
     * Rows [index] of the pick columns, a little inside the card so that its frame and glow do not count: `y0..y1`.
     * Null for a row this layout does not have or that does not fit the frame.
     */
    fun rowBand(index: Int, height: Int): Pair<Int, Int>? {
        if (index !in 0 until rows || height <= 0) return null
        val top = ((firstRowTop + index * rowPitch + INSET) * height).roundToInt()
        val bottom = ((firstRowTop + index * rowPitch + rowHeight - INSET) * height).roundToInt()
        if (top < 0 || bottom > height || bottom <= top) return null
        return top to bottom
    }

    companion object {
        /**
         * Kept out of each band at the top and bottom. The slot that is picked next has a glowing frame about this
         * thick around it, which is not to count as a card.
         */
        const val INSET = 0.014f

        fun default(): DraftLayoutConfig = DraftLayoutConfig()
    }
}

/**
 * Reads the two pick columns of the draft screen off an ARGB frame: which rows hold a card, which an empty slot, and
 * whether this is the draft screen at all. Pure Kotlin. A side whose column is not known for the frame's size is
 * looked for twice at most on a frame ([find]); one that is known is read by it.
 *
 * The columns are found from their empty slots: a slot is a block of dark grey of the row's height that has the black
 * gap between the rows above or below it, and every empty row votes for where its slot is. A row whose gap is
 * covered — by the glow of the slot that is picked next, or by the art of the centre piece — joins the column once
 * a verified slot has placed it. The rows are then read inside the slot's extent — a filled card is not the
 * slot's grey and has a good deal of its side's colour (blue for the ally column, red for the enemy one), or is a
 * hero in white or grey and so mostly light — so that the hero art of the centre piece, which reaches past the
 * slots, and the ring's blue arc are never taken for a card.
 *
 * A side whose slots are all taken has nothing to vote with on that frame; it is read where its column was found
 * before, on a frame of the same size. What then still says this is the draft screen is the rows themselves: each is
 * a solid block with the black gap beside it, card or slot ([Reading.blocks]). A lobby, a hero list or a result
 * panel has no such gaps.
 *
 * Where a column is looked for on a frame of a size none was found on yet: where the layout has it, a single row
 * being enough there, or anywhere in the side's reach, two rows having to show it. The phone's own screen has both
 * columns against its edges; screenshots that also show a list beside the game, a helper program's window on a PC,
 * have the enemy one further in. Such a column counts only beside the other side's, found on the same frame or known
 * from before: on its own it may as well be a list at the edge of another screen.
 */
class PickCardReader(private val layout: DraftLayoutConfig = DraftLayoutConfig.default()) {

    /**
     * Where a side's column is on a frame of one size: its empty slots between their left and right edges, in pixels;
     * [votes] is how many rows showed a slot there.
     */
    data class Column(val left: Int, val right: Int, val votes: Int) {
        /** The edge the column is known by: the left one of the ally column, the right one of the enemy column. */
        fun edge(ally: Boolean): Int = if (ally) left else right

        /** Whether this column can be on a frame of [width]: inside it, with something in it. */
        fun fits(width: Int): Boolean = left >= 0 && right >= left && right < width
    }

    /** The columns found on earlier frames of one size. */
    data class Columns(val ally: Column? = null, val enemy: Column? = null) {
        val isEmpty: Boolean get() = ally == null && enemy == null

        /** These columns as far as they fit a frame of [width]; one that does not is left out. */
        fun fitting(width: Int): Columns = Columns(ally?.takeIf { it.fits(width) }, enemy?.takeIf { it.fits(width) })

        fun encode(): ByteArray {
            val bytes = ByteArrayOutputStream()
            DataOutputStream(bytes).use { out ->
                out.writeInt(MAGIC)
                out.writeInt(VERSION)
                writeColumn(out, ally)
                writeColumn(out, enemy)
            }
            return bytes.toByteArray()
        }

        companion object {
            val NONE = Columns()
            private const val MAGIC = 0x50434F4C // "PCOL"
            private const val VERSION = 1

            /** Past these a stored edge or vote count cannot be a column that was found on a screen. */
            private const val MAX_EDGE = 20_000
            private const val MAX_VOTES = 64

            private fun writeColumn(out: DataOutputStream, column: Column?) {
                if (column == null) {
                    out.writeBoolean(false)
                } else {
                    out.writeBoolean(true)
                    out.writeInt(column.left)
                    out.writeInt(column.right)
                    out.writeInt(column.votes)
                }
            }

            private fun readColumn(input: DataInputStream): Column? {
                if (!input.readBoolean()) return null
                val left = input.readInt()
                val right = input.readInt()
                val votes = input.readInt()
                // A frame no phone has (20,000 px wide) and more rows than a draft has are damaged bytes, not a column
                if (left < 0 || right < left || right > MAX_EDGE || votes !in 0..MAX_VOTES) error("invalid column")
                return Column(left, right, votes)
            }

            /** The stored columns, or null when the bytes are damaged or of another version. */
            fun decode(bytes: ByteArray): Columns? = runCatching {
                DataInputStream(ByteArrayInputStream(bytes)).use { input ->
                    if (input.readInt() != MAGIC) return null
                    if (input.readInt() != VERSION) return null
                    Columns(readColumn(input), readColumn(input))
                }
            }.getOrNull()
        }
    }

    class Reading internal constructor(
        private val rows: Int,
        /** The column found on this frame, from its empty slots; null when there were none. */
        val allyColumn: Column?,
        val enemyColumn: Column?,
        /** Whether each side was read on this frame, by its column of this frame or the one remembered. */
        val allyRead: Boolean,
        val enemyRead: Boolean,
        private val allyFilled: BooleanArray,
        private val enemyFilled: BooleanArray,
        private val allyEmpty: BooleanArray,
        private val enemyEmpty: BooleanArray,
        blocks: Int,
    ) {
        /** Rows with an empty slot seen on this frame: the draft screen's own signature when none was registered. */
        val slotsSeen: Int get() = (allyColumn?.votes ?: 0) + (enemyColumn?.votes ?: 0)

        /** Rows, both sides together, that hold a card on this frame — whether their hero is told or not. */
        val cardsSeen: Int get() = allyFilled.count { it } + enemyFilled.count { it }

        /**
         * Rows, both sides together, that are a card or an empty slot with the black gap between the rows beside
         * it. Up to ten on the draft screen once the columns are known, down to nothing where there are no such gaps.
         */
        val blocks: Int = blocks

        /** Whether both columns were there to read by on this frame. */
        val bothColumns: Boolean get() = allyRead && enemyRead

        fun filled(kind: DraftSlotKind, index: Int): Boolean = when (kind) {
            DraftSlotKind.ALLY_PICK -> allyFilled.getOrNull(index) == true
            DraftSlotKind.ENEMY_PICK -> enemyFilled.getOrNull(index) == true
            else -> false
        }

        fun empty(kind: DraftSlotKind, index: Int): Boolean = when (kind) {
            DraftSlotKind.ALLY_PICK -> allyEmpty.getOrNull(index) == true
            DraftSlotKind.ENEMY_PICK -> enemyEmpty.getOrNull(index) == true
            else -> false
        }

        /** The columns to read by on the next frame of this size. */
        fun columns(previous: Columns): Columns = Columns(allyColumn ?: previous.ally, enemyColumn ?: previous.enemy)
    }

    fun read(pixels: IntArray, width: Int, height: Int, known: Columns = Columns.NONE): Reading {
        val rows = layout.rows.coerceAtLeast(0)
        val allyFilled = BooleanArray(rows)
        val enemyFilled = BooleanArray(rows)
        val allyEmpty = BooleanArray(rows)
        val enemyEmpty = BooleanArray(rows)
        if (rows == 0 || width <= 0 || height <= 0 || pixels.size.toLong() < width.toLong() * height.toLong()) {
            return Reading(rows, null, null, false, false, allyFilled, enemyFilled, allyEmpty, enemyEmpty, 0)
        }
        // A remembered column is pixels of a frame; one that lies outside this frame is nothing to read by
        val known = known.fitting(width)
        val h = height.toFloat()
        val edgeTolPx = (EDGE_TOLERANCE * h).roundToInt()
        // Where a column was found before on a frame of this size stands in for the layout's guess at it, and the
        // search window stretches to keep that column inside it when it was learned from an unseen aspect
        val allyRightReach = max(
            (ALLY_SEARCH_REACH * h).roundToInt(),
            known.ally?.let { it.right + edgeTolPx + 1 } ?: 0,
        ).coerceIn(1, width)
        val enemyLeftReach = min(
            (ENEMY_SEARCH_START * width).roundToInt(),
            known.enemy?.let { it.left - edgeTolPx } ?: width,
        ).coerceIn(0, width - 1)
        val ally = Side(
            rule = ALLY,
            x0 = 0,
            x1 = allyRightReach,
            expected = known.ally?.edge(true)?.toFloat() ?: (ALLY_EDGE_SLOPE * (width / h) + ALLY_EDGE_OFFSET) * h,
        )
        val enemy = Side(
            rule = ENEMY,
            x0 = enemyLeftReach,
            x1 = width,
            expected = known.enemy?.edge(false)?.toFloat() ?: (width - ENEMY_EDGE_FROM_RIGHT * h),
        )
        val allyFound = find(ally, pixels, width, height, learned = known.ally != null)
        val enemyFound = find(enemy, pixels, width, height, learned = known.enemy != null)
        // A column found on a frame of a size none was found on yet is the draft's only beside the other side's column,
        // found on this frame or known from before: on its own it may as well be a panel of another screen
        val allyColumn = allyFound?.takeIf { known.ally != null || enemyFound != null || known.enemy != null }
        val enemyColumn = enemyFound?.takeIf { known.enemy != null || allyFound != null || known.ally != null }
        // A side with no empty slot left on this frame is read where its column was found before
        val allyBy = allyColumn ?: known.ally
        val enemyBy = enemyColumn ?: known.enemy
        val blocks = evaluate(ally, allyBy, pixels, width, height, allyFilled, allyEmpty) +
            evaluate(enemy, enemyBy, pixels, width, height, enemyFilled, enemyEmpty)
        return Reading(rows, allyColumn, enemyColumn, allyBy != null, enemyBy != null, allyFilled, enemyFilled, allyEmpty, enemyEmpty, blocks)
    }

    private class Side(val rule: Int, val x0: Int, val x1: Int, val expected: Float) {
        fun isColor(p: Int): Boolean {
            val r = (p ushr 16) and 0xFF
            val g = (p ushr 8) and 0xFF
            val b = p and 0xFF
            val top = max(r, max(g, b))
            val d = top - min(r, min(g, b))
            if (top < VIVID_VALUE || d * 100 < top * VIVID_SATURATION_PERCENT) return false
            return if (rule == ALLY) {
                // blue to cyan, hue 180..260: blue on top, red not far above green
                b == top && (r - g) * 3 <= d
            } else {
                // red, hue -30..40: red on top, green about level with blue
                r == top && (g - b) * 3 < 2 * d && (g - b) * 2 > -d
            }
        }
    }

    private class Candidate(val edge: Int, val left: Int, val right: Int, val gap: Boolean)

    /** A column as [locate] found it: [verified] rows vouch for it by their gap, at about [anchor]. */
    private class Located(val column: Column, val anchor: Int, val verified: Int)

    /**
     * Finds both columns wherever they are on a frame the user says is the draft screen — for a screen whose shape no
     * measurement has seen, where the layout's guess at the columns may be off. At least two rows must show a slot
     * with the black gap beside it at one place; a side with no such rows is null.
     */
    fun locateColumns(pixels: IntArray, width: Int, height: Int): Columns {
        if (layout.rows <= 0 || width <= 0 || height <= 0 || pixels.size.toLong() < width.toLong() * height.toLong()) {
            return Columns.NONE
        }
        val h = height.toFloat()
        // Keep each side within its half of a narrow screen, while reaching far enough in on wide ones
        val reach = min((width * 0.55f).roundToInt(), (FREE_SEARCH_REACH * h).roundToInt()).coerceIn(1, width)
        val ally = Side(ALLY, 0, reach, (ALLY_EDGE_SLOPE * (width / h) + ALLY_EDGE_OFFSET) * h)
        val enemy = Side(ENEMY, (width - reach).coerceIn(0, width - 1), width, width - ENEMY_EDGE_FROM_RIGHT * h)
        return Columns(
            ally = locate(ally, pixels, width, height, expected = false, minRows = FREE_MIN_ROWS)?.column,
            enemy = locate(enemy, pixels, width, height, expected = false, minRows = FREE_MIN_ROWS)?.column,
        )
    }

    /**
     * The column of [side] on this frame. With [learned] it is where it was found before on a frame of this size.
     * Otherwise there are two looks: where the layout has it, a single row being enough, and anywhere in the side's
     * reach, [FREE_MIN_ROWS] having to show it. Of the two, the one with more rows verified is kept, the layout's on a
     * tie: a panel at the layout's place must not hide the column found elsewhere.
     */
    private fun find(side: Side, pixels: IntArray, width: Int, height: Int, learned: Boolean): Column? {
        if (learned) {
            return locate(side, pixels, width, height, expected = true, minRows = 1)?.column
        }
        val atLayout = locate(side, pixels, width, height, expected = true, minRows = 1)
        val anywhere = locate(side, pixels, width, height, expected = false, minRows = FREE_MIN_ROWS)
        return when {
            anywhere == null -> atLayout
            atLayout == null || anywhere.verified > atLayout.verified -> anywhere
            else -> atLayout
        }?.column
    }

    /**
     * The column of [side] on this frame, from the rows that show an empty slot; null when fewer than [minRows] do.
     * With [expected], the column must be where [Side.expected] has it, within [EDGE_TOLERANCE].
     */
    private fun locate(side: Side, pixels: IntArray, width: Int, height: Int, expected: Boolean, minRows: Int): Located? {
        val h = height.toFloat()
        val minRun = (MIN_INNER_WIDTH * h).roundToInt()
        val maxRun = (MAX_INNER_WIDTH * h).roundToInt()
        val edgeTolerance = (EDGE_TOLERANCE * h).roundToInt()
        val voteTolerance = (VOTE_TOLERANCE * h).roundToInt()
        val greyColumns = IntArray(side.x1 - side.x0)
        val candidates = ArrayList<Candidate>()
        for (row in 0 until layout.rows) {
            val band = layout.rowBand(row, height) ?: continue
            val (y0, y1) = band
            val bandHeight = y1 - y0
            java.util.Arrays.fill(greyColumns, 0)
            for (y in y0 until y1) {
                val base = y * width
                for (x in side.x0 until side.x1) {
                    if (isGrey(pixels[base + x])) greyColumns[x - side.x0]++
                }
            }
            val greyNeeded = max(3, (bandHeight * COLUMN_FRACTION).roundToInt())
            var x = 0
            while (x < greyColumns.size) {
                if (greyColumns[x] < greyNeeded) {
                    x++
                    continue
                }
                val runStart = x
                while (x < greyColumns.size && greyColumns[x] >= greyNeeded) x++
                val runWidth = x - runStart
                if (runWidth < minRun || runWidth > maxRun) continue
                val left = side.x0 + runStart
                val right = side.x0 + x - 1
                if (share(pixels, width, left, right + 1, y0, y1) { isGrey(it) } < SLOT_GREY_SHARE) continue
                val edge = if (side.rule == ALLY) left else right
                if (expected && abs(edge - side.expected) > edgeTolerance) continue
                candidates.add(Candidate(edge, left, right, hasDarkGap(pixels, width, height, left, right + 1, y0, y1)))
            }
        }
        // A slot counts for where the column is only with the black gap beside it: a dark panel elsewhere in the
        // game has no such gap, however many of them line up
        val verified = candidates.filter { it.gap }
        if (verified.isEmpty()) return null
        // The place most rows agree on; of two places with the same number of rows, the one nearer the layout's
        var chosen: List<Candidate> = emptyList()
        var chosenAnchor = 0
        var chosenDistance = Float.MAX_VALUE
        for (reference in verified) {
            val group = verified.filter { abs(it.edge - reference.edge) <= voteTolerance }
            val distance = abs(reference.edge - side.expected)
            if (group.size > chosen.size || (group.size == chosen.size && distance < chosenDistance)) {
                chosen = group
                chosenAnchor = reference.edge
                chosenDistance = distance
            }
        }
        if (chosen.size < minRows) return null
        // A row whose gap is covered — the glow of the slot picked next, the art of the centre piece — joins the
        // column when its slot's edge is where the verified ones' are
        val group = candidates.filter { abs(it.edge - chosenAnchor) <= voteTolerance }
        return Located(Column(group.minOf { it.left }, group.maxOf { it.right }, group.size), chosenAnchor, chosen.size)
    }

    /**
     * Sorts every row of [side] inside [column] into filled or empty; a row that is neither is left as both false.
     * Returns how many rows are a solid block with the black gap beside them (a card or a slot); 0 without a column.
     */
    private fun evaluate(
        side: Side,
        column: Column?,
        pixels: IntArray,
        width: Int,
        height: Int,
        filled: BooleanArray,
        empty: BooleanArray,
    ): Int {
        if (column == null || !column.fits(width)) return 0
        val extra = (CARD_EXTRA * height).roundToInt()
        val columnWidth = column.right + 1 - column.left
        // The gap of a block is looked for over the outer 60% of the column: its inner side neighbours the ring
        val outerWidth = (BLOCK_GAP_WIDTH * columnWidth).roundToInt().coerceAtLeast(1)
        val gapX0 = if (side.rule == ALLY) column.left else column.right + 1 - outerWidth
        val gapX1 = gapX0 + outerWidth
        var blocks = 0
        for (row in 0 until layout.rows) {
            val band = layout.rowBand(row, height) ?: continue
            val (y0, y1) = band
            val grey = share(pixels, width, column.left, column.right + 1, y0, y1) { isGrey(it) }
            val isEmpty = grey >= EMPTY_GREY_SHARE
            // A card is wider than the empty slot it lands in, towards the centre
            val cardX0 = if (side.rule == ALLY) column.left else max(0, column.left - extra)
            val cardX1 = if (side.rule == ALLY) min(width, column.right + 1 + extra) else column.right + 1
            val color = share(pixels, width, cardX0, cardX1, y0, y1) { side.isColor(it) }
            empty[row] = isEmpty
            // A hero drawn in white or silver keeps almost none of the column's colour (a twentieth of it seen on
            // 004): the card is still mostly light, where an empty slot is dark, its glow and shield icon included
            filled[row] = !isEmpty && (color >= FILL_COLOR_SHARE ||
                share(pixels, width, column.left, column.right + 1, y0, y1) { isBright(it) } >= FILL_BRIGHT_SHARE)
            // A card is a solid block; a slot is known as grey: either with the black gap beside it is a row of the column
            val solid = share(pixels, width, column.left, column.right + 1, y0, y1) { !isBlack(it) } >= BLOCK_SOLID_SHARE
            if ((solid || isEmpty) && hasDarkGap(pixels, width, height, gapX0, gapX1, y0, y1)) blocks++
        }
        return blocks
    }

    /**
     * Whether there is a run of black rows beside the row — above it or below it, wherever the gap between the rows
     * sits on this screen — in which most of the slot's columns are black: the gap between two rows of the column. A
     * dark background has no such run; the strip is looked for over a window, so rows that sit a little higher or
     * lower than the layout has them still vote.
     */
    private fun hasDarkGap(pixels: IntArray, width: Int, height: Int, x0: Int, x1: Int, y0: Int, y1: Int): Boolean {
        val near = (GAP_NEAR * height).roundToInt()
        val far = (GAP_FAR * height).roundToInt()
        val needed = (GAP_MIN_RUN * height).roundToInt().coerceAtLeast(2)
        return blackRun(pixels, width, height, x0, x1, y0 - far, y0 - near) >= needed ||
            blackRun(pixels, width, height, x0, x1, y1 + near, y1 + far) >= needed
    }

    /** The most rows in a row of the clipped rectangle in which [GAP_ROW_BLACK_SHARE] of its columns are black. */
    private fun blackRun(pixels: IntArray, width: Int, height: Int, x0: Int, x1: Int, y0: Int, y1: Int): Int {
        val left = x0.coerceAtLeast(0)
        val right = min(x1, width)
        val top = y0.coerceAtLeast(0)
        val bottom = min(y1, height)
        if (right <= left || bottom <= top) return 0
        val needed = ceil((right - left) * GAP_ROW_BLACK_SHARE)
        var best = 0
        var run = 0
        for (y in top until bottom) {
            var dark = 0
            val base = y * width
            for (x in left until right) {
                if (isBlack(pixels[base + x])) dark++
            }
            if (dark >= needed) {
                run++
                if (run > best) best = run
            } else {
                run = 0
            }
        }
        return best
    }

    /** The share of the pixels of the rectangle [x0, x1) × [y0, y1) for which [test] holds. */
    private inline fun share(
        pixels: IntArray,
        width: Int,
        x0: Int,
        x1: Int,
        y0: Int,
        y1: Int,
        test: (Int) -> Boolean,
    ): Float {
        if (x1 <= x0 || y1 <= y0) return 0f
        var hits = 0
        for (y in y0 until y1) {
            val base = y * width
            for (x in x0 until x1) {
                if (test(pixels[base + x])) hits++
            }
        }
        return hits.toFloat() / ((x1 - x0).toFloat() * (y1 - y0).toFloat())
    }

    /** Light: over an empty slot's grey ([GREY_HIGH_VALUE]). */
    private fun isBright(p: Int): Boolean =
        max((p ushr 16) and 0xFF, max((p ushr 8) and 0xFF, p and 0xFF)) > GREY_HIGH_VALUE

    /** Black, and everything as dark: below a ninth of the range. */
    private fun isBlack(p: Int): Boolean =
        max((p ushr 16) and 0xFF, max((p ushr 8) and 0xFF, p and 0xFF)) < BLACK_VALUE

    /** An empty slot's fill: dark grey, a little more than black. */
    private fun isGrey(p: Int): Boolean {
        val top = max((p ushr 16) and 0xFF, max((p ushr 8) and 0xFF, p and 0xFF))
        if (top < GREY_LOW_VALUE || top > GREY_HIGH_VALUE) return false
        val low = min((p ushr 16) and 0xFF, min((p ushr 8) and 0xFF, p and 0xFF))
        return (top - low) * 100 < top * GREY_SATURATION_PERCENT
    }

    companion object {
        private const val ALLY = 0
        private const val ENEMY = 1

        /** How far from the left edge the ally column is looked for. */
        const val ALLY_SEARCH_REACH = 0.60f
        /** From where of the width the enemy column is looked for. */
        const val ENEMY_SEARCH_START = 0.45f
        /** How far from each edge the columns are looked for on a frame the user registered, in heights. */
        const val FREE_SEARCH_REACH = 0.80f

        /** Where the ally column's inner left edge is, in heights, on a screen of a given aspect (two screens seen). */
        const val ALLY_EDGE_SLOPE = 0.214f
        const val ALLY_EDGE_OFFSET = -0.364f
        /**
         * Where the enemy column's inner right edge is from the right edge of the frame, in heights: against the edge
         * on the game's own screen, phones and recordings of them (0.016 to 0.047 seen). The 0.425 of screenshots that
         * show a list beside the game is that list's doing, a helper program's window next to the game's on a PC; such
         * a column is found by the second look the reader takes (see the class comment).
         */
        const val ENEMY_EDGE_FROM_RIGHT = 0.03f
        /** How far from that place a column may be found. */
        const val EDGE_TOLERANCE = 0.12f
        /** Rows that must vouch for a column found anywhere but the layout's place; at the layout's place one is enough. */
        const val FREE_MIN_ROWS = 2

        /** Width of an empty slot, in heights. */
        const val MIN_INNER_WIDTH = 0.15f
        const val MAX_INNER_WIDTH = 0.42f
        /** A column of a row band is the slot's when this share of the band is grey in it. */
        const val COLUMN_FRACTION = 0.20f
        /** Grey inside such a run for the row to be an empty slot. */
        const val SLOT_GREY_SHARE = 0.50f
        /** Rows vote for the same column when their slots' edges are this close. */
        const val VOTE_TOLERANCE = 0.04f

        /** Beside a row band, from [GAP_NEAR] to [GAP_FAR] of the height out, the black gap between the rows is looked for. */
        const val GAP_NEAR = 0.004f
        const val GAP_FAR = 0.050f
        /** The shortest run of black rows that is the gap; and how much of the slot's width is black in each of its rows. */
        const val GAP_MIN_RUN = 0.008f
        const val GAP_ROW_BLACK_SHARE = 0.80f
        private const val BLACK_VALUE = 28            // 0.11 of 255

        /** A card is wider than the empty slot by this much, in heights. */
        const val CARD_EXTRA = 0.08f
        /** Grey inside a row for it to be an empty slot. */
        const val EMPTY_GREY_SHARE = 0.50f
        /** Colour of its side inside a row for it to be a card, when it is not an empty slot. */
        const val FILL_COLOR_SHARE = 0.15f
        /**
         * Light inside the column for a row with little of its side's colour to be a card all the same. On the frames
         * of 2026-12-05 cards are 57 to 98 percent light, empty slots at most 33 with a glow and the shield icon.
         */
        const val FILL_BRIGHT_SHARE = 0.45f

        /**
         * A row is a block — a card or a slot — when this share of the column is more than black in it, and the black
         * gap between the rows is found over [BLOCK_GAP_WIDTH] of the column's width, counted from the outer edge.
         */
        const val BLOCK_SOLID_SHARE = 0.90f
        const val BLOCK_GAP_WIDTH = 0.60f

        private const val GREY_LOW_VALUE = 18         // 0.07 of 255
        private const val GREY_HIGH_VALUE = 92        // 0.36 of 255
        private const val GREY_SATURATION_PERCENT = 35
        private const val VIVID_VALUE = 102           // 0.40 of 255
        private const val VIVID_SATURATION_PERCENT = 45
    }
}
