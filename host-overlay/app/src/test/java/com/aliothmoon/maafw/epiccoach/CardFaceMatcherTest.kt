package com.aliothmoon.maafw.epiccoach

import java.util.Locale
import kotlin.math.PI
import kotlin.math.atan2
import kotlin.math.ceil
import kotlin.math.exp
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.math.sqrt
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CardFaceMatcherTest {

    @Test
    fun `the zone is cut where the card shows the face, an ally card mirrored`() {
        val frame = IntArray(FRAME_WIDTH * FRAME_HEIGHT) { it } // every pixel its own number: where a zone's pixel came from is readable
        val artWidth = scaledArtWidth()
        fun leftOf(zone: CardFaceZone) = zone.pixels[0] % FRAME_WIDTH
        fun topOf(zone: CardFaceZone) = zone.pixels[0] / FRAME_WIDTH

        val enemy = CardFaceZone.cut(frame, FRAME_WIDTH, FRAME_HEIGHT, ally = false, slotOuterEdge = 1000, cardTop = 100f, cardHeight = CARD_HEIGHT)!!
        // from 64 % of the scaled art's width in from the slot's right edge to 3 % of it, over the card's height less a margin
        val enemyLeft = (1000 - CardFaceZone.FROM_INNER * artWidth).roundToInt()
        assertEquals(enemyLeft, leftOf(enemy))
        assertEquals((1000 - CardFaceZone.FROM_OUTER * artWidth).roundToInt() - enemyLeft, enemy.width)
        assertEquals((100f + CardFaceZone.FROM_TOP * CARD_HEIGHT).roundToInt(), topOf(enemy))
        assertEquals((100f + CardFaceZone.FROM_BOTTOM * CARD_HEIGHT).roundToInt() - topOf(enemy), enemy.height)
        assertEquals(1000 - enemyLeft.toFloat(), enemy.cardOuterX, 0f)
        assertEquals(100f + CARD_HEIGHT - topOf(enemy), enemy.cardBottom, 0f)
        assertEquals(CARD_HEIGHT, enemy.cardHeight, 0f)
        assertEquals(frame[topOf(enemy) * FRAME_WIDTH + enemyLeft + 7], enemy.pixels[7])

        val ally = CardFaceZone.cut(frame, FRAME_WIDTH, FRAME_HEIGHT, ally = true, slotOuterEdge = 280, cardTop = 100f, cardHeight = CARD_HEIGHT)!!
        val allyLeft = (280 + CardFaceZone.FROM_OUTER * artWidth).roundToInt()
        assertEquals(enemy.width, ally.width)
        assertEquals(enemy.height, ally.height)
        // mirrored: the card's outermost column is the zone's last, its innermost the first
        assertEquals(frame[topOf(ally) * FRAME_WIDTH + allyLeft], ally.pixels[ally.width - 1])
        assertEquals(frame[topOf(ally) * FRAME_WIDTH + allyLeft + ally.width - 1], ally.pixels[0])
        assertEquals(ally.width + (allyLeft - 280).toFloat(), ally.cardOuterX, 0f)

        // off the frame: nothing
        assertNull(CardFaceZone.cut(frame, FRAME_WIDTH, FRAME_HEIGHT, ally = false, slotOuterEdge = 20, cardTop = 100f, cardHeight = CARD_HEIGHT))
        assertNull(CardFaceZone.cut(frame, FRAME_WIDTH, FRAME_HEIGHT, ally = true, slotOuterEdge = FRAME_WIDTH - 20, cardTop = 100f, cardHeight = CARD_HEIGHT))
        // a card too small to show a face: nothing
        assertNull(CardFaceZone.cut(frame, FRAME_WIDTH, FRAME_HEIGHT, ally = false, slotOuterEdge = 1000, cardTop = 100f, cardHeight = 10f))
        assertNull(CardFaceZone.cut(frame, 100, FRAME_HEIGHT, ally = false, slotOuterEdge = 1000, cardTop = 100f, cardHeight = CARD_HEIGHT))
    }

    @Test
    fun `a card's top is read off the frame where the dark gap above it ends`() {
        // A pick row on a dark frame: the card's bright rectangle from its slot's edge inward, the black gap above it
        val rowTop = 100f
        val rowGap = (0.139f - 0.116f) * FRAME_HEIGHT
        fun edge(ally: Boolean) = if (ally) 60 else FRAME_WIDTH - 60
        fun frameWithCard(cardTop: Int, ally: Boolean, paint: (IntArray) -> Unit = {}): IntArray {
            val frame = IntArray(FRAME_WIDTH * FRAME_HEIGHT) { 0xFF030303.toInt() }
            for (y in cardTop until cardTop + CARD_HEIGHT.toInt()) {
                for (x in 0 until (CARD_HEIGHT * 4).toInt()) {
                    val at = if (ally) edge(true) + x else edge(false) - x
                    frame[y * FRAME_WIDTH + at] = rgb(40, 120, 230)
                }
            }
            paint(frame)
            return frame
        }
        fun top(frame: IntArray, ally: Boolean): Float? =
            CardFaceZone.cardTop(frame, FRAME_WIDTH, FRAME_HEIGHT, ally, edge(ally), rowTop, CARD_HEIGHT, rowGap)

        // Where the layout has the row, and a few pixels either way: the card's own top
        val lookedBelow = (0.07f * CARD_HEIGHT).roundToInt()
        for (ally in listOf(true, false)) {
            for (offset in -2..lookedBelow) {
                assertEquals("card $offset px off the layout's row", rowTop + offset, top(frameWithCard(100 + offset, ally), ally)!!, 0f)
            }
            // Further down than that is not looked at
            for (offset in lookedBelow + 1..lookedBelow + 3) {
                assertNull("card $offset px off the layout's row", top(frameWithCard(100 + offset, ally), ally))
            }
        }

        // A glow over the gap above the card: nothing dark to start from, and the layout's row is all there is to go by
        val glowing = frameWithCard(100, ally = true) { frame ->
            for (y in 94 until 100) for (x in 50 until 300) frame[y * FRAME_WIDTH + x] = rgb(140, 210, 255)
        }
        assertNull(top(glowing, ally = true))
        // No card at all
        assertNull(top(IntArray(FRAME_WIDTH * FRAME_HEIGHT) { 0xFF030303.toInt() }, ally = true))

        // One line misled by a speck just over the card: the other lines' answer stands
        val specked = frameWithCard(100, ally = false)
        val line = edge(false) - (1.1f * CARD_HEIGHT).roundToInt()
        for (y in 97 until 100) for (x in line - 1..line + 1) specked[y * FRAME_WIDTH + x] = rgb(200, 200, 200)
        assertEquals(rowTop, top(specked, ally = false)!!, 0f)

        // The art dark right up to the card's top edge, as a few heroes' is: nothing turns light where the card begins,
        // and the card is not "found" further down its own art — the layout's row is nearer than that
        fun darkBrim(rows: Int): IntArray = frameWithCard(100, ally = false) { frame ->
            for (y in 100 until 100 + rows) for (x in 0 until (CARD_HEIGHT * 2).toInt()) frame[y * FRAME_WIDTH + edge(false) - x] = rgb(20, 16, 24)
        }
        assertNull(top(darkBrim(rows = 9), ally = false))
        // Dark for two rows only: the answer is two rows low, which is no further off than the rows are
        assertEquals(rowTop + 2, top(darkBrim(rows = 2), ally = false)!!, 0f)
    }

    @Test
    fun `a card is told from its art at each of the framings the game uses`() {
        val matcher = matcherWith(ARTS)
        // From the cards the framings were measured on: the art about the card's height, its outer edge from a
        // little inside the card's to well past it, its bottom from the card's bottom to a little below. The last
        // two lie between the matcher's grid points, as a real card's does.
        val framings = listOf(
            Framing(0.96f, -0.024f, 0f),
            Framing(1.04f, 0.12f, 0.036f),
            Framing(1f, 0.048f, 0.036f),
            Framing(1.08f, 0.156f, 0.12f),
            Framing(0.96f, 0.084f, -0.024f),
            Framing(0.98f, 0.03f, 0.018f),
            Framing(1.02f, 0.066f, 0.018f),
        )
        for (framing in framings) {
            val zone = cutCard(art(17), artWidth(17), 89, ally = false, framing)
            val match = matcher.match(zone, emptySet())
            assertNotNull("nothing matched at $framing", match)
            assertTrue("not sure at $framing: $match", match!!.confident)
            assertEquals("another hero at $framing", "h0017", match.code)
            assertTrue(match.score > 1.7f)
        }
    }

    @Test
    fun `an art whose outer edge lies well past the card's outer edge is told all the same`() {
        // Without the finer search, which would find the place from where the grid got: the grid itself must reach it
        val matcher = CardFaceMatcher(refine = false)
        for (i in 1..ARTS) matcher.indexArt("h%04d".format(Locale.ROOT, i), artWidth(i), 89, art(i))
        // As on the enemy cards of a capture of a real draft: the art's outer edge 0.19 to 0.22 card heights past the
        // edge the reader gives the slot, where the grid used to end at 0.156 (design §14)
        for (edge in listOf(0.192f, 0.21f, 0.228f)) {
            val zone = cutCard(art(17), artWidth(17), 89, ally = false, Framing(1f, edge, 0.036f))
            val match = matcher.match(zone, emptySet())!!
            assertEquals("another hero at edge $edge", "h0017", match.code)
            assertTrue("not sure at edge $edge: $match", match.confident)
        }
        // The grid itself: out to where those arts lie, in steps of about two pixels of the zone
        assertTrue("the grid ends at ${CardFaceMatcher.OUTER_EDGES.last()}", CardFaceMatcher.OUTER_EDGES.last() >= 0.228f)
        val steps = CardFaceMatcher.OUTER_EDGES.asList().zipWithNext { a, b -> b - a }
        assertTrue("steps of ${steps.joinToString()}", steps.all { it <= 0.04f })
    }

    @Test
    fun `a card the grid's points miss is told by the finer search around where its art fitted best`() {
        val quick = CardFaceMatcher(refine = false)
        val fine = CardFaceMatcher()
        for (i in 1..ARTS) {
            quick.indexArt("h%04d".format(Locale.ROOT, i), artWidth(i), 89, art(i))
            fine.indexArt("h%04d".format(Locale.ROOT, i), artWidth(i), 89, art(i))
        }
        // Between the grid's points, as a real card's art lies: a hundredth of the art's height more than a grid
        // scale, a third of a step off a grid place — there the grid alone reads the art a tenth lower
        val zone = cutCard(art(23), artWidth(23), 89, ally = false, Framing(1.01f, 0.03f, 0.09f))
        val coarse = quick.match(zone, emptySet())!!
        val refined = fine.match(zone, emptySet())!!
        assertEquals("h0023", refined.code)
        assertTrue(refined.confident)
        assertTrue("the finer search found the art better: $coarse vs $refined", refined.score > coarse.score + 0.05f)
        // With the art already on a grid point there is nothing to find: the same answer
        val onGrid = cutCard(art(23), artWidth(23), 89, ally = false, Framing(1f, 0.048f, 0.036f))
        assertEquals(quick.match(onGrid, emptySet())!!.code, fine.match(onGrid, emptySet())!!.code)
        assertTrue(fine.match(onGrid, emptySet())!!.confident)
    }

    @Test
    fun `a right art that stands alone is taken from a lower score, but only with a wide lead`() {
        val zone = cutCard(art(17), artWidth(17), 89, ally = false, Framing(1f, 0f, 0f))
        // The first rule shut for any card: what is taken is taken by the second alone
        fun aloneRule(marginAlone: Float): CardFaceMatch {
            val matcher = CardFaceMatcher(minScore = 3f, minScoreAlone = CardFaceMatcher.MIN_SCORE_ALONE, minMarginAlone = marginAlone)
            for (i in 1..ARTS) matcher.indexArt("h%04d".format(Locale.ROOT, i), artWidth(i), 89, art(i))
            return matcher.match(zone, emptySet())!!
        }
        val taken = aloneRule(CardFaceMatcher.MIN_MARGIN_ALONE)
        assertEquals("h0017", taken.code)
        assertTrue("the art stands alone: $taken", taken.score - taken.runnerUp >= CardFaceMatcher.MIN_MARGIN_ALONE)
        assertTrue(taken.confident)
        // A lead that rule does not accept: not taken by it, and the first rule is shut
        assertFalse(aloneRule(taken.score - taken.runnerUp + 0.01f).confident)
        // Nor from a score under the rule's floor
        val floored = CardFaceMatcher(minScore = 3f, minScoreAlone = taken.score + 0.01f, minMarginAlone = CardFaceMatcher.MIN_MARGIN_ALONE)
        for (i in 1..ARTS) floored.indexArt("h%04d".format(Locale.ROOT, i), artWidth(i), 89, art(i))
        assertFalse(floored.match(zone, emptySet())!!.confident)
    }

    @Test
    fun `an ally card shows the art mirrored and is told the same way`() {
        val matcher = matcherWith(ARTS)
        for (ally in listOf(false, true)) {
            val zone = cutCard(art(42), artWidth(42), 89, ally, Framing(1f, 0.048f, 0.036f))
            val match = matcher.match(zone, emptySet())!!
            assertTrue(match.confident)
            assertEquals("h0042", match.code)
        }
    }

    @Test
    fun `a card whose art is not indexed is left to the user`() {
        val matcher = matcherWith(ARTS)
        val zone = cutCard(syntheticArt(9999, 222), 222, 89, ally = false, Framing(1f, 0f, 0f))
        val match = matcher.match(zone, emptySet())
        assertNotNull(match)
        assertFalse(match!!.confident)
        assertTrue(match.score < CardFaceMatcher.MIN_SCORE || match.score - match.runnerUp < CardFaceMatcher.MIN_MARGIN)
        assertTrue(match.score < CardFaceMatcher.MIN_SCORE_ALONE || match.score - match.runnerUp < CardFaceMatcher.MIN_MARGIN_ALONE)
    }

    @Test
    fun `two arts that are nearly the same picture leave the slot to the user`() {
        val matcher = CardFaceMatcher()
        matcher.indexArt("same-a", 222, 89, syntheticArt(5, 222))
        matcher.indexArt("same-b", 222, 89, syntheticArt(5, 222, tint = 3))
        matcher.indexArt("other", 222, 89, syntheticArt(6, 222))
        val match = matcher.match(cutCard(syntheticArt(5, 222), 222, 89, ally = false, Framing(1f, 0f, 0f)), emptySet())!!
        // both fit, and a card that shows one of them does not tell them apart
        assertEquals(setOf("same-a", "same-b"), match.candidates.take(2).map { it.first }.toSet())
        assertTrue("two arts fit alike: $match", match.score - match.runnerUp < CardFaceMatcher.MIN_MARGIN)
        assertTrue("not by the rule for an art that stands alone either", match.score - match.runnerUp < CardFaceMatcher.MIN_MARGIN_ALONE)
        assertFalse(match.confident)
    }

    @Test
    fun `heroes already in the draft are not offered for a card`() {
        val matcher = matcherWith(ARTS)
        val zone = cutCard(art(17), artWidth(17), 89, ally = false, Framing(1f, 0f, 0.036f))
        assertEquals("h0017", matcher.match(zone, emptySet())!!.code)
        val without = matcher.match(zone, setOf("h0017", "h0002"))!!
        assertNotEquals("h0017", without.code)
        assertNotEquals("h0002", without.code)
        assertFalse(without.confident)
    }

    @Test
    fun `the stars on a card are not compared`() {
        val matcher = matcherWith(ARTS)
        val art = art(23)
        val artWidth = artWidth(23)
        val framing = Framing(1f, 0f, 0f)
        val plain = cutCard(art, artWidth, 89, ally = false, framing)
        val starred = cutCard(art, artWidth, 89, ally = false, framing, stars = true)
        // the stars did land in the zone, on its opaque part, and all of them where the matcher leaves the card alone
        val artWidthOnCard = scaledArtWidth()
        val starTop = starred.cardBottom - (1f - CardFaceZone.STARS_BELOW) * starred.cardHeight
        var starPixels = 0
        var starPixelsCompared = 0
        for (y in 0 until starred.height) {
            for (x in 0 until starred.width) {
                if (starred.pixels[y * starred.width + x] == STAR) {
                    starPixels++
                    val leftAlone = starred.cardOuterX - (x + 0.5f) > CardFaceZone.STARS_FROM * artWidthOnCard && y + 0.5f >= starTop
                    if (!leftAlone) starPixelsCompared++
                }
            }
        }
        assertTrue("the test's stars missed the zone: $starPixels px", starPixels > 50)
        assertEquals("the test's stars landed where the card is compared", 0, starPixelsCompared)
        val a = matcher.match(plain, emptySet())!!
        val b = matcher.match(starred, emptySet())!!
        println("CardFaceMatcher: stars on the card moved the score of ${a.code} from ${a.score} to ${b.score}")
        assertEquals("h0023", a.code)
        assertTrue(a.confident)
        // the same answer as without them; the stars' own pixels are not compared, only the blur of the kept pixels
        // next to the row runs over them: 0.001 of the score. Compared with the row in, they cost this card 0.03 —
        // and the true art of a real card up to 0.05
        assertEquals(b.code, a.code)
        assertTrue(b.confident)
        assertTrue("the stars moved the score: $a vs $b", kotlin.math.abs(a.score - b.score) < 0.01f)
    }

    @Test
    fun `nothing indexed, nothing matched`() {
        val matcher = CardFaceMatcher()
        assertNull(matcher.match(cutCard(syntheticArt(1, 222), 222, 89, ally = false, Framing(1f, 0f, 0f)), emptySet()))
        assertEquals(0, matcher.indexedCount())
        assertFalse(matcher.isIndexed("h0001"))

        // No code, no size, fewer pixels than it says, or a picture too large to be a face art: refused, nothing indexed
        assertFalse(matcher.indexArt("h0001", 0, 89, IntArray(89)))
        assertFalse(matcher.indexArt("h0001", 10, 10, IntArray(50)))
        assertFalse(matcher.indexArt("", 10, 10, IntArray(100)))
        assertFalse(matcher.indexArt("h0001", 2000, 600, IntArray(2000 * 600)))
        assertEquals(0, matcher.indexedCount())

        val art = syntheticArt(1, 222)
        assertTrue(matcher.indexArt("h0001", 222, 89, art))
        assertTrue(matcher.isIndexed("h0001"))
        assertEquals(1, matcher.indexedCount())
        assertEquals("h0001", matcher.match(cutCard(art, 222, 89, ally = false, Framing(1f, 0f, 0f)), emptySet())!!.code)
        // indexed again under the same name: one art, the new one
        matcher.indexArt("h0001", 222, 89, syntheticArt(2, 222))
        assertEquals(1, matcher.indexedCount())
        assertEquals("h0001", matcher.match(cutCard(syntheticArt(2, 222), 222, 89, ally = false, Framing(1f, 0f, 0f)), emptySet())!!.code)

        matcher.clear()
        assertEquals(0, matcher.indexedCount())
        assertFalse(matcher.isIndexed("h0001"))
    }

    @Test
    fun `a zone too small to show a face is not matched`() {
        val matcher = matcherWith(ARTS)
        val zone = cutCard(art(17), artWidth(17), 89, ally = false, Framing(1f, 0f, 0f))
        assertNull(matcher.match(CardFaceZone(zone.pixels, 10, 8, zone.cardOuterX, zone.cardBottom, zone.cardHeight), emptySet()))
    }

    @Test
    fun `one card against all the arts of the catalog`() {
        val matcher = CardFaceMatcher()
        val widths = intArrayOf(222, 204, 189, 222, 222, 163, 222, 146)
        for (i in 0 until 394) {
            val width = widths[i % widths.size]
            matcher.indexArt("c%04d".format(Locale.ROOT, i), width, 89, syntheticArt(i + 1, width))
        }
        val zone = cutCard(syntheticArt(210, 204), 204, 89, ally = true, Framing(1.02f, 0.066f, 0.054f))
        // warm-up (buffers, JIT), then what one card costs
        repeat(3) { matcher.match(zone, emptySet()) }
        val started = System.nanoTime()
        val match = matcher.match(zone, emptySet())
        val millis = (System.nanoTime() - started) / 1e6
        println("CardFaceMatcher: one card against ${matcher.indexedCount()} arts took ${"%.1f".format(Locale.ROOT, millis)} ms on this JVM")
        assertEquals("c0209", match!!.code)
        assertTrue(match.confident)
    }

    // ---- made-up arts and cards -------------------------------------------------------------------------------------------

    private companion object {
        const val FRAME_WIDTH = 1280
        const val FRAME_HEIGHT = 576
        const val CARD_HEIGHT = 0.116f * FRAME_HEIGHT
        const val CARD_TOP = 100f
        val ALLY_BACKGROUND = rgb(30, 80, 190)
        val ENEMY_BACKGROUND = rgb(180, 36, 40)
        val STAR = rgb(255, 204, 48)
        val ARTS = 80

        /** A star's notches reach this share of its points. */
        const val NOTCH = 0.45f

        fun rgb(r: Int, g: Int, b: Int): Int = (0xFF shl 24) or (r shl 16) or (g shl 8) or b

        fun scaledArtWidth(): Float = CardFaceZone.ART_WIDTH / CardFaceZone.ART_HEIGHT * CARD_HEIGHT

        /** How the game puts an art on a card, in shares of the card's height: its scale, how far past the card's outer edge, its bottom. */
        class Framing(val scale: Float, val edge: Float, val bottom: Float) {
            override fun toString(): String = "scale $scale edge $edge bottom $bottom"
        }

        fun matcherWith(count: Int): CardFaceMatcher {
            val matcher = CardFaceMatcher()
            for (i in 1..count) {
                matcher.indexArt("h%04d".format(Locale.ROOT, i), artWidth(i), 89, art(i))
            }
            return matcher
        }

        /** The made-up arts come in the widths the real ones have. */
        fun artWidth(i: Int): Int = intArrayOf(222, 204, 189)[i % 3]

        fun art(i: Int, tint: Int = 0): IntArray = syntheticArt(i, artWidth(i), tint = tint)

        /**
         * The frame with one card on it showing [art]: the art drawn the way the game draws it, the card's own colour
         * behind it and, with [stars], a row of stars over the card's inner half. The card sits in a pick row at
         * [CARD_TOP]; the enemy one has its slot's right edge 60 px from the frame's right, the ally one its left edge
         * 60 px from the frame's left.
         */
        fun cardFrame(art: IntArray, artWidth: Int, artHeight: Int, ally: Boolean, framing: Framing, stars: Boolean): IntArray {
            val frame = IntArray(FRAME_WIDTH * FRAME_HEIGHT) { if (ally) ALLY_BACKGROUND else ENEMY_BACKGROUND }
            val scale = framing.scale * CARD_HEIGHT / CardFaceZone.ART_HEIGHT
            val edge = framing.edge * CARD_HEIGHT
            val slotOuter = if (ally) 60 else FRAME_WIDTH - 60
            val outer = slotOuter + if (ally) -edge else edge
            val artBottom = CARD_TOP + CARD_HEIGHT + framing.bottom * CARD_HEIGHT
            val left = if (ally) outer else outer - artWidth * scale
            val top = artBottom - artHeight * scale
            for (y in max(0, floor(top).toInt()) until min(FRAME_HEIGHT, ceil(artBottom).toInt())) {
                for (x in max(0, floor(left).toInt()) until min(FRAME_WIDTH, ceil(left + artWidth * scale).toInt())) {
                    var u = (x + 0.5f - left) / scale
                    if (ally) u = artWidth - u
                    val v = (y + 0.5f - top) / scale
                    val sx = u.coerceIn(0f, artWidth - 1.001f)
                    val sy = v.coerceIn(0f, artHeight - 1.001f)
                    val x0 = sx.toInt()
                    val y0 = sy.toInt()
                    val wx = sx - x0
                    val wy = sy - y0
                    var r = 0f
                    var g = 0f
                    var b = 0f
                    var a = 0f
                    for ((dx, dy, wgt) in listOf(Triple(0, 0, (1 - wx) * (1 - wy)), Triple(1, 0, wx * (1 - wy)), Triple(0, 1, (1 - wx) * wy), Triple(1, 1, wx * wy))) {
                        val p = art[(y0 + dy) * artWidth + x0 + dx]
                        val opacity = ((p ushr 24) and 0xFF) / 255f * wgt
                        a += opacity
                        r += opacity * ((p ushr 16) and 0xFF)
                        g += opacity * ((p ushr 8) and 0xFF)
                        b += opacity * (p and 0xFF)
                    }
                    val at = y * FRAME_WIDTH + x
                    val background = frame[at]
                    frame[at] = rgb(
                        (r + (1 - a) * ((background ushr 16) and 0xFF)).toInt(),
                        (g + (1 - a) * ((background ushr 8) and 0xFF)).toInt(),
                        (b + (1 - a) * (background and 0xFF)).toInt(),
                    )
                }
            }
            if (stars) {
                // A row of five-pointed stars as the game draws it on the cards where it comes closest to the face:
                // from 0.50 art widths in from the outer edge, each 0.074 art widths wide, over the lower fifth of the
                // card
                val artWidthOnCard = scaledArtWidth()
                val step = 0.074f * artWidthOnCard
                val reachX = step / 2
                val reachY = 0.075f * CARD_HEIGHT
                val cy = CARD_TOP + 0.88f * CARD_HEIGHT
                var centre = (CardFaceZone.STARS_FROM + 0.02f) * artWidthOnCard + step / 2
                while (centre - reachX < (CardFaceZone.FROM_INNER - 0.02f) * artWidthOnCard) {
                    val cx = if (ally) slotOuter + centre else slotOuter - centre
                    for (y in floor(cy - reachY - 1).toInt() until ceil(cy + reachY + 1).toInt()) {
                        for (x in floor(cx - reachX - 1).toInt() until ceil(cx + reachX + 1).toInt()) {
                            if (onStar(x, y, cx, cy, reachX, reachY)) frame[y * FRAME_WIDTH + x] = STAR
                        }
                    }
                    centre += step
                }
            }
            return frame
        }

        /** Whether the centre of pixel (x, y) is on a five-pointed star of the reaches [rx] and [ry] centred at (cx, cy). */
        fun onStar(x: Int, y: Int, cx: Float, cy: Float, rx: Float, ry: Float): Boolean {
            val dx = (x + 0.5f - cx) / rx
            val dy = (y + 0.5f - cy) / ry
            val distance = sqrt(dx * dx + dy * dy)
            if (distance >= 1f) return false
            // The star's points are 72 degrees apart, its notches between them: which of the ten edges the pixel lies by
            val turn = PI.toFloat() / 5
            var angle = atan2(dy, dx) + PI.toFloat() / 2
            angle -= floor(angle / (2 * turn)) * 2 * turn
            val edge = (angle / turn).toInt()
            val along = angle - edge * turn
            val (from, to) = if (edge % 2 == 0) 1f to NOTCH else NOTCH to 1f
            // A straight edge between a point and the next notch: how far out it is at this angle
            val limit = sin(turn) / (sin(turn - along) / from + sin(along) / to)
            return distance <= limit
        }

        fun cutCard(art: IntArray, artWidth: Int, artHeight: Int, ally: Boolean, framing: Framing, stars: Boolean = false): CardFaceZone =
            CardFaceZone.cut(cardFrame(art, artWidth, artHeight, ally, framing, stars), FRAME_WIDTH, FRAME_HEIGHT, ally, if (ally) 60 else FRAME_WIDTH - 60, CARD_TOP, CARD_HEIGHT)!!

        /**
         * A made-up face art for the tests, with what a real one has at the resolution the matcher works at: an opaque
         * field the size and place of a hero on the real arts (a wide ellipse), broad coloured masses, a dozen small
         * hard-edged shapes (a real art's eyes, hair strands, armour — where its edges are) and a fine pattern. The
         * same [seed] gives the same art; [tint] shifts its colours.
         */
        fun syntheticArt(seed: Int, width: Int, height: Int = 89, tint: Int = 0): IntArray {
            val random = java.util.Random(seed.toLong() * 7919L)
            fun channel() = (random.nextInt(256) + tint).coerceIn(0, 255)
            val masses = Array(5) {
                Blob(
                    cx = random.nextDouble() * width,
                    cy = random.nextDouble() * height,
                    rx = 16.0 + random.nextDouble() * 36.0,
                    ry = 14.0 + random.nextDouble() * 30.0,
                    r = channel(),
                    g = channel(),
                    b = channel(),
                )
            }
            // five to fourteen pixels across at the art's own size: two to five once the card is read at half resolution
            val edges = Array(16) {
                Blob(
                    cx = random.nextDouble() * width,
                    cy = random.nextDouble() * height,
                    rx = 5.0 + random.nextDouble() * 9.0,
                    ry = 4.0 + random.nextDouble() * 8.0,
                    r = channel(),
                    g = channel(),
                    b = channel(),
                )
            }
            val out = IntArray(width * height)
            for (y in 0 until height) {
                for (x in 0 until width) {
                    val ex = (x - 0.45 * width) / (0.40 * width)
                    val ey = (y - 0.5 * height) / (0.46 * height)
                    if (ex * ex + ey * ey > 1.0) continue
                    var weight = 0.0
                    var r = 0.0
                    var g = 0.0
                    var b = 0.0
                    for (mass in masses) {
                        val dx = (x - mass.cx) / mass.rx
                        val dy = (y - mass.cy) / mass.ry
                        val w = exp(-(dx * dx + dy * dy) * 1.6)
                        weight += w
                        r += w * mass.r
                        g += w * mass.g
                        b += w * mass.b
                    }
                    for (edge in edges) {
                        val dx = (x - edge.cx) / edge.rx
                        val dy = (y - edge.cy) / edge.ry
                        // its outline one pixel soft, as a drawn one is
                        val cover = ((1.0 - sqrt(dx * dx + dy * dy)) * min(edge.rx, edge.ry)).coerceIn(0.0, 1.0)
                        r += cover * (edge.r - r)
                        g += cover * (edge.g - g)
                        b += cover * (edge.b - b)
                    }
                    val pattern = 16 * sin(x * 0.37 + seed) * sin(y * 0.29 + seed * 0.7)
                    out[y * width + x] = rgb(
                        (r / (if (weight > 0.0) weight else 1.0) + pattern).toInt().coerceIn(0, 255),
                        (g / (if (weight > 0.0) weight else 1.0) + pattern * 0.6).toInt().coerceIn(0, 255),
                        (b / (if (weight > 0.0) weight else 1.0) + pattern * 0.8).toInt().coerceIn(0, 255),
                    )
                }
            }
            return out
        }

        class Blob(val cx: Double, val cy: Double, val rx: Double, val ry: Double, val r: Int, val g: Int, val b: Int)
    }
}
