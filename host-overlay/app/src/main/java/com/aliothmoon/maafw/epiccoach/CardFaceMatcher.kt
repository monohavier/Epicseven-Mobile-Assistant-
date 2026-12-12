package com.aliothmoon.maafw.epiccoach

import kotlin.math.floor
import kotlin.math.ceil
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sqrt

/**
 * The face part of a draft card cut out of a frame: a rectangle of ARGB pixels with the card's outer edge on the right.
 *
 * An ally card is mirrored on its way out, which turns it into an enemy card as far as the art goes: the game draws the
 * art of the ally cards mirrored, and from here on one code serves both sides.
 */
class CardFaceZone(
    val pixels: IntArray,
    val width: Int,
    val height: Int,
    /** The card's outer edge, in pixels of the zone: a few pixels past the zone's right edge. */
    val cardOuterX: Float,
    /** The card's bottom, in pixels of the zone: a few pixels past the zone's bottom edge. */
    val cardBottom: Float,
    /** The card's height on the frame in pixels: the unit the art's scale and place are given in. */
    val cardHeight: Float,
) {
    companion object {
        /** The usual wide face art's size in pixels. The zone is laid out in shares of its width, scaled to the card's height. */
        const val ART_WIDTH = 222f
        const val ART_HEIGHT = 89f

        /** How far the zone reaches from the card's outer edge inward, as shares of the scaled art's width. */
        const val FROM_OUTER = 0.03f
        const val FROM_INNER = 0.64f

        /** Where the zone starts and ends over the card's height. */
        const val FROM_TOP = 0.04f
        const val FROM_BOTTOM = 0.96f

        /**
         * The lower inner corner of the zone is never compared: the row of rarity stars lies there. Measured on real
         * cards, its outer end is 0.50..0.72 of the scaled art's width in from the card's outer edge (closest on the
         * second row) and its points start at 0.80 of the card's height, while the zone reaches 0.64 inward. So all
         * inward of [STARS_FROM] below [STARS_BELOW] is left out; compared without that, the stars cost the true art up
         * to 0.05 of its score (design §10).
         */
        const val STARS_FROM = 0.48f
        const val STARS_BELOW = 0.80f

        /** Smaller zones are not read: there is not enough of a face in them. */
        const val MIN_WIDTH = 24
        const val MIN_HEIGHT = 12

        /**
         * The zone of the card in a pick row whose slot's outer edge is [slotOuterEdge] (the slot's left edge for the
         * ally column, its right edge for the enemy one). The row's card is [cardHeight] pixels tall with its top
         * [cardTop] pixels from the top of the frame. Null for a zone that does not fit the frame or is too small.
         */
        fun cut(
            pixels: IntArray,
            frameWidth: Int,
            frameHeight: Int,
            ally: Boolean,
            slotOuterEdge: Int,
            cardTop: Float,
            cardHeight: Float,
        ): CardFaceZone? {
            if (frameWidth <= 0 || frameHeight <= 0 || cardHeight <= 0f) return null
            if (pixels.size.toLong() < frameWidth.toLong() * frameHeight) return null
            val artWidth = ART_WIDTH / ART_HEIGHT * cardHeight
            val sign = if (ally) 1f else -1f
            val a = slotOuterEdge + sign * FROM_OUTER * artWidth
            val b = slotOuterEdge + sign * FROM_INNER * artWidth
            val left = min(a, b).roundToInt()
            val right = max(a, b).roundToInt()
            val top = (cardTop + FROM_TOP * cardHeight).roundToInt()
            val bottom = (cardTop + FROM_BOTTOM * cardHeight).roundToInt()
            val width = right - left
            val height = bottom - top
            if (left < 0 || top < 0 || right > frameWidth || bottom > frameHeight) return null
            if (width < MIN_WIDTH || height < MIN_HEIGHT) return null
            val out = IntArray(width * height)
            for (y in 0 until height) {
                val row = (top + y) * frameWidth + left
                if (ally) {
                    for (x in 0 until width) out[y * width + x] = pixels[row + width - 1 - x]
                } else {
                    System.arraycopy(pixels, row, out, y * width, width)
                }
            }
            return CardFaceZone(
                pixels = out,
                width = width,
                height = height,
                cardOuterX = if (ally) (width + (left - slotOuterEdge)).toFloat() else (slotOuterEdge - left).toFloat(),
                cardBottom = cardTop + cardHeight - top,
                cardHeight = cardHeight,
            )
        }

        /**
         * The top of the card of a pick row, read off the frame. The layout's rows are within a few pixels of the cards
         * on the screens measured, but a few pixels are between a card told and one not (design §10.7), so the card
         * itself is asked: along lines a little in from the card's outer edge the row above ends in the dark gap
         * between the rows, and the card is where it turns light; the middle answer of the lines is taken. Null when
         * no line shows dark where the row is expected to begin — [rowTop] less a share of [rowGap] — as under a glow
         * or a picture over the column, and when no line turns light within [LOOK_BELOW] below [rowTop]: the art of a
         * few heroes is dark right up to the card's top edge, and something light further down the card is not its top.
         * [rowTop] is then all there is to go by.
         */
        fun cardTop(
            pixels: IntArray,
            frameWidth: Int,
            frameHeight: Int,
            ally: Boolean,
            slotOuterEdge: Int,
            rowTop: Float,
            cardHeight: Float,
            rowGap: Float,
        ): Float? {
            if (frameWidth <= 0 || frameHeight <= 0 || cardHeight <= 0f) return null
            if (pixels.size.toLong() < frameWidth.toLong() * frameHeight) return null
            val sign = if (ally) 1 else -1
            val start = (rowTop - GAP_SHARE * rowGap).roundToInt()
            val latest = min(frameHeight - CARD_ROWS, (rowTop + LOOK_BELOW * cardHeight).roundToInt())
            if (start < 0 || latest < start) return null
            val tops = FloatArray(TOP_LINES.size)
            var found = 0
            for (reach in TOP_LINES) {
                val x = slotOuterEdge + sign * (reach * cardHeight).roundToInt()
                if (x < 1 || x > frameWidth - 2) continue
                // The gap, where the row is expected to begin
                if ((0 until GAP_ROWS).any { y -> light(pixels, frameWidth, x, start + y) >= GAP_DARK }) continue
                for (y in start..latest) {
                    if ((0 until CARD_ROWS).all { k -> light(pixels, frameWidth, x, y + k) > CARD_LIGHT }) {
                        tops[found++] = y.toFloat()
                        break
                    }
                }
            }
            if (found == 0) return null
            tops.sort(0, found)
            return tops[found / 2]
        }

        /** The light of the pixel (x, y) and of the one on either side of it: the brightest of its channels. */
        private fun light(pixels: IntArray, width: Int, x: Int, y: Int): Float {
            var total = 0
            for (dx in -1..1) {
                val p = pixels[y * width + x + dx]
                total += max((p ushr 16) and 0xFF, max((p ushr 8) and 0xFF, p and 0xFF))
            }
            return total / 3f
        }

        /** [cardTop]: the lines it reads, this many card heights in from the card's outer edge. */
        private val TOP_LINES = floatArrayOf(0.5f, 0.8f, 1.1f, 1.4f, 1.7f)

        /** [cardTop]: where the reading starts, this share of the gap between two rows above the row's place. */
        private const val GAP_SHARE = 0.45f
        private const val GAP_ROWS = 3

        /** [cardTop]: light at or below this is the gap, above [CARD_LIGHT] the card. */
        private const val GAP_DARK = 45f
        private const val CARD_LIGHT = 50f
        private const val CARD_ROWS = 3

        /**
         * [cardTop]: how far below the row's place the card's top is looked for, as a share of the card height (under
         * five pixels at the size the phone captures). The cards measured lie up to three pixels below the layout's rows.
         */
        private const val LOOK_BELOW = 0.07f
    }
}

/** What the matcher made of one card. */
data class CardFaceMatch(
    /** The art that fits the card best. */
    val code: String,
    /** How well it fits, 0..2: 2 is the same picture. */
    val score: Float,
    /** How well the second best fits. */
    val runnerUp: Float,
    /**
     * Whether [score] and its lead over [runnerUp] are enough for the hero to be entered as the matcher's own rather
     * than as a guess (design §15): from [CardFaceMatcher.MIN_SCORE] with a lead of [CardFaceMatcher.MIN_MARGIN], or
     * from [CardFaceMatcher.MIN_SCORE_ALONE] with a lead of [CardFaceMatcher.MIN_MARGIN_ALONE].
     */
    val confident: Boolean,
    /** The best arts in order with their scores: for the picker to offer, and for the first one the catalog has to be entered. */
    val candidates: List<Pair<String, Float>>,
)

/** The part of [CardFaceMatcher] the controller works with; a fake stands in for it in its tests. */
interface CardFaceMatching {
    fun indexedCount(): Int

    fun isIndexed(code: String): Boolean

    /**
     * Indexes the wide face art of [code]: [width] x [height] ARGB pixels, transparent where the card shows its own
     * colour. False, and nothing indexed, for what is not one: no code, no size, a picture too large to be an art.
     */
    fun indexArt(code: String, width: Int, height: Int, argb: IntArray): Boolean

    /**
     * Tells the hero on the card whose face zone [zone] is, among the indexed arts other than [excluded]. Null when
     * nothing is indexed, when the zone is too small, or when no art can be placed on the card.
     */
    fun match(zone: CardFaceZone, excluded: Set<String>): CardFaceMatch?
}

/**
 * Tells the hero on a draft card from the picture on it, by comparing it with every hero's wide face art (the
 * `assets/face/<code>_l.png` of the collection the site falls back to for its icons). Pure Kotlin on ARGB buffers.
 *
 * The card shows the art at a scale and a place of the hero's own — measured on real cards: 0.90..1.04 of the card's
 * height per art height, the art's outer edge from 2 px inside to 8 px past the card's outer edge, its bottom from the
 * card's bottom to 10 px below it (design §10) — so every art is tried over a grid of such framings, with the art's
 * outer edge at the zone's right and its bottom at the zone's bottom:
 *
 * 1. every art at the zone's coarse resolution (16x9): colour only, one coarse pixel either way; the best
 *    [KEEP_STAGE_A] go on;
 * 2. those at half the zone's resolution over the whole grid: colour first, and where colour fits best ([REFINE] a
 *    scale) two band-pass features of the picture. Every feature is a normalised correlation (−1..1) over the pixels
 *    where the art is opaque and the zone is not under the stars; the score is the sum of the two bands (2 is the same
 *    picture).
 *
 * On the real cards it was measured on (design §10), read at the size the phone captures, the right art scored 1.84..1.92
 * on seven of nine and 1.61..1.63 on the other two — pictures of fine detail, which that size loses — while the best
 * wrong art scored 1.59. So a slot is filled from a score of [minScore] with a lead of [minMargin]: nothing wrong was
 * ever filled there; the cards below are left to the user with the best arts offered.
 *
 * Where the art sits on the card is not one thing (design §14). On the enemy cards of a capture of a real draft the
 * art's outer edge lay 0.07 to 0.22 card heights past the edge the reader gives the slot, where the ally cards of the
 * same capture had theirs at that edge: [OUTER_EDGES] reaches to 0.228 for them. And a right art that stands alone —
 * the next one far behind — is taken from [minScoreAlone] with a lead of [minMarginAlone]: on that capture the right
 * arts scored 1.10 to 1.74 and the best wrong ones at most 1.43, each a twentieth ahead of its own runner-up.
 *
 * The art's blurs are taken inside its opaque pixels only: a blur that ran past the outline would make every outline
 * look alike, and scored the first matcher no better than colour alone (design §10).
 *
 * Measured on a desktop JVM (2026-12): one card against the 394 arts of the catalog takes about 120 ms at the size
 * the phone captures (1280x576, a zone of 102x61) and 180 ms from a 1560x720 frame.
 *
 * [match] works in scratch buffers of its own, so it is not to be called from two threads at once.
 */
class CardFaceMatcher(
    private val minScore: Float = MIN_SCORE,
    private val minMargin: Float = MIN_MARGIN,
    private val minScoreAlone: Float = MIN_SCORE_ALONE,
    private val minMarginAlone: Float = MIN_MARGIN_ALONE,
    /** Whether the best arts are tried once more over a finer grid around where each fitted best (stage 3). */
    private val refine: Boolean = true,
) : CardFaceMatching {

    private class Art(val code: String, val width: Int, val height: Int, val argb: IntArray)

    private class Scored(val score: Float, val index: Int)

    /** Published whole on every change, so that a match in progress reads one consistent set. */
    @Volatile
    private var arts: List<Art> = emptyList()

    /** Scratch of the coarse and of the half resolution; grown when an art needs more. */
    private val coarse = Scaled()
    private val fine = Scaled()

    @Synchronized
    fun clear() {
        arts = emptyList()
    }

    @Synchronized
    override fun indexArt(code: String, width: Int, height: Int, argb: IntArray): Boolean {
        val pixels = width.toLong() * height
        if (code.isBlank() || width <= 0 || height <= 0 || pixels > MAX_ART_PIXELS || argb.size < pixels) return false
        arts = arts.filterNot { it.code == code } + Art(code, width, height, argb)
        return true
    }

    override fun indexedCount(): Int = arts.size

    override fun isIndexed(code: String): Boolean = arts.any { it.code == code }

    override fun match(zone: CardFaceZone, excluded: Set<String>): CardFaceMatch? {
        val snapshot = if (excluded.isEmpty()) arts else arts.filterNot { it.code in excluded }
        if (snapshot.isEmpty()) return null
        if (zone.width < CardFaceZone.MIN_WIDTH || zone.height < CardFaceZone.MIN_HEIGHT) return null
        val view = View(zone)
        if (view.half.n == 0) return null

        val ranked = ArrayList<Scored>(snapshot.size)
        for ((index, art) in snapshot.withIndex()) {
            val score = coarseScore(view, art) ?: continue
            ranked.add(Scored(score, index))
        }
        if (ranked.isEmpty()) return null
        ranked.sortByDescending { it.score }

        val finals = ArrayList<Scored>(min(KEEP_STAGE_A, ranked.size))
        for (candidate in ranked.take(KEEP_STAGE_A)) {
            val score = fineScore(view, snapshot[candidate.index]) ?: continue
            finals.add(Scored(score, candidate.index))
        }
        if (finals.isEmpty()) return null
        finals.sortByDescending { it.score }
        if (refine) {
            // Where each art fitted best is kept by its code while the coarse grid is gone over
            for (slot in 0 until min(REFINED_ARTS, finals.size)) {
                val candidate = finals[slot]
                val art = snapshot[candidate.index]
                val at = fitted[art.code] ?: continue
                val finer = finerScore(view, art, at)
                if (finer != null && finer > candidate.score) finals[slot] = Scored(finer, candidate.index)
            }
            finals.sortByDescending { it.score }
        }
        val best = finals[0]
        val runnerUp = finals.getOrNull(1)?.score ?: 0f
        return CardFaceMatch(
            code = snapshot[best.index].code,
            score = best.score,
            runnerUp = runnerUp,
            confident = (best.score >= minScore && best.score - runnerUp >= minMargin) ||
                (best.score >= minScoreAlone && best.score - runnerUp >= minMarginAlone),
            candidates = finals.take(CANDIDATES).map { snapshot[it.index].code to it.score },
        )
    }

    // ---- the zone, the art and their features ----------------------------------------------------------------------------

    /** [planes] float planes of [n] pixels laid out one after another: 3 of colour, then (the half resolution) 3 of each band. */
    private class Planes(val width: Int, val height: Int, planes: Int) {
        val n = width * height
        val values = FloatArray(planes * n)

        /** 1 where the pixel may be compared, else 0 (an art's opaque interior; a zone's pixels outside the star row). */
        val keep = FloatArray(n)
    }

    /** The zone as it is compared: at the coarse and at the half resolution, with the card's measures each stage needs. */
    private inner class View(val zone: CardFaceZone) {
        val coarse: Planes = Planes(COARSE_WIDTH, COARSE_HEIGHT, 3)
        val half: Planes = Planes(zone.width / 2, zone.height / 2, 9)

        init {
            val stars = starRow(zone)
            reduce(zone, coarse, stars)
            reduce(zone, half, stars)
            bands(half)
        }
    }

    /**
     * An art scaled down for one resolution: its colour and band planes, and the working space the features need.
     * Reused from one art to the next and grown when an art needs more.
     */
    private class Scaled {
        var width = 1
            private set
        var height = 1
            private set
        var n = 1
            private set
        var planes = FloatArray(9)
        var alpha = FloatArray(1)
        var mask = FloatArray(1)
        var inside = FloatArray(1)
        var blurred = FloatArray(1)
        var spread = FloatArray(1)
        var first = FloatArray(1)
        var second = FloatArray(1)
        var small = FloatArray(1)
        var large = FloatArray(1)

        fun resize(width: Int, height: Int) {
            this.width = width
            this.height = height
            n = width * height
            if (alpha.size < n) {
                planes = FloatArray(9 * n)
                alpha = FloatArray(n)
                mask = FloatArray(n)
                inside = FloatArray(n)
                blurred = FloatArray(n)
                spread = FloatArray(n)
                first = FloatArray(n)
                second = FloatArray(n)
                small = FloatArray(n)
                large = FloatArray(n)
            }
        }
    }

    /**
     * 1 where the star row can reach the zone and 0 elsewhere. The stars sit on the card's inner half at its bottom; on
     * the zone, whose outer edge is on the right, that is the lower left.
     */
    private fun starRow(zone: CardFaceZone): ByteArray {
        val artWidth = CardFaceZone.ART_WIDTH / CardFaceZone.ART_HEIGHT * zone.cardHeight
        val starTop = zone.cardBottom - (1f - CardFaceZone.STARS_BELOW) * zone.cardHeight
        val stars = ByteArray(zone.width * zone.height)
        for (y in 0 until zone.height) {
            if (y + 0.5f >= starTop) {
                for (x in 0 until zone.width) {
                    if (zone.cardOuterX - (x + 0.5f) > CardFaceZone.STARS_FROM * artWidth) stars[y * zone.width + x] = 1
                }
            }
        }
        return stars
    }

    /**
     * The source pixels under each pixel of a reduction and how much of each lies under it: those of output pixel `i`
     * are [index] from [start][i] up to [start][i + 1], the last of them only partly.
     */
    private class Spans(source: Int, target: Int) {
        val start = IntArray(target + 1)
        val index = IntArray(source + target)
        val weight = FloatArray(source + target)

        init {
            val step = source.toFloat() / target
            var count = 0
            for (i in 0 until target) {
                start[i] = count
                val from = i * step
                val to = from + step
                for (s in floor(from).toInt() until min(source, ceil(to).toInt())) {
                    val under = overlap(s.toFloat(), s + 1f, from, to)
                    if (under > 0f) {
                        index[count] = s
                        weight[count] = under
                        count++
                    }
                }
            }
            start[target] = count
        }
    }

    /**
     * The zone's pixels averaged into [into]: a pixel of [into] is the average, by overlap, of the pixels of the zone
     * under it; it is kept only where none of those lies in [stars].
     */
    private fun reduce(zone: CardFaceZone, into: Planes, stars: ByteArray) {
        val n = into.n
        val v = into.values
        val columns = Spans(zone.width, into.width)
        val rows = Spans(zone.height, into.height)
        for (y in 0 until into.height) {
            for (x in 0 until into.width) {
                var sumR = 0.0
                var sumG = 0.0
                var sumB = 0.0
                var under = 0.0
                var clear = true
                for (r in rows.start[y] until rows.start[y + 1]) {
                    val sourceRow = rows.index[r] * zone.width
                    val rowUnder = rows.weight[r].toDouble()
                    for (c in columns.start[x] until columns.start[x + 1]) {
                        val sourceColumn = columns.index[c]
                        if (stars[sourceRow + sourceColumn].toInt() != 0) clear = false
                        val weight = rowUnder * columns.weight[c]
                        val pixel = zone.pixels[sourceRow + sourceColumn]
                        sumR += weight * ((pixel ushr 16) and 0xFF)
                        sumG += weight * ((pixel ushr 8) and 0xFF)
                        sumB += weight * (pixel and 0xFF)
                        under += weight
                    }
                }
                val t = y * into.width + x
                v[t] = (sumR / under).toFloat()
                v[n + t] = (sumG / under).toFloat()
                v[2 * n + t] = (sumB / under).toFloat()
                into.keep[t] = if (clear) 1f else 0f
            }
        }
    }

    /** Planes 3..5 (band A) and 6..8 (band B) of [image] from its colour planes: a blur of radius 1 minus one of 4, and of 2 minus 8. */
    private fun bands(image: Planes) {
        val n = image.n
        val small = FloatArray(n)
        val large = FloatArray(n)
        val first = FloatArray(n)
        val second = FloatArray(n)
        for (plane in 0 until 3) {
            val o = plane * n
            tent(image.values, o, small, 0, first, second, image.width, image.height, 1)
            tent(image.values, o, large, 0, first, second, image.width, image.height, 4)
            for (i in 0 until n) image.values[o + 3 * n + i] = small[i] - large[i]
            tent(image.values, o, small, 0, first, second, image.width, image.height, 2)
            tent(image.values, o, large, 0, first, second, image.width, image.height, 8)
            for (i in 0 until n) image.values[o + 6 * n + i] = small[i] - large[i]
        }
    }

    /**
     * Scales [art] to [width] x [height] in [into]: every pixel is the average of the art under it, counted by opacity,
     * so that a transparent pixel adds no colour; [Scaled.alpha] is how much of the pixel the art covers.
     */
    private fun scale(art: Art, width: Int, height: Int, into: Scaled) {
        into.resize(width, height)
        val stepX = art.width.toFloat() / width
        val stepY = art.height.toFloat() / height
        val area = (stepX * stepY).toDouble()
        val n = into.n
        val v = into.planes
        for (y in 0 until height) {
            val fy0 = y * stepY
            val fy1 = fy0 + stepY
            val sy1 = min(art.height, floor(fy1).toInt() + 1)
            for (x in 0 until width) {
                val fx0 = x * stepX
                val fx1 = fx0 + stepX
                val sx1 = min(art.width, floor(fx1).toInt() + 1)
                var sumR = 0.0
                var sumG = 0.0
                var sumB = 0.0
                var cover = 0.0
                for (sy in floor(fy0).toInt() until sy1) {
                    val wy = overlap(sy.toFloat(), sy + 1f, fy0, fy1).toDouble()
                    val row = sy * art.width
                    for (sx in floor(fx0).toInt() until sx1) {
                        val under = overlap(sx.toFloat(), sx + 1f, fx0, fx1).toDouble() * wy
                        val p = art.argb[row + sx]
                        val opacity = ((p ushr 24) and 0xFF) / 255.0 * under
                        if (opacity <= 0.0) continue
                        cover += opacity
                        sumR += opacity * ((p ushr 16) and 0xFF)
                        sumG += opacity * ((p ushr 8) and 0xFF)
                        sumB += opacity * (p and 0xFF)
                    }
                }
                val t = y * width + x
                if (cover > 1e-9) {
                    v[t] = (sumR / cover).toFloat()
                    v[n + t] = (sumG / cover).toFloat()
                    v[2 * n + t] = (sumB / cover).toFloat()
                } else {
                    v[t] = 0f
                    v[n + t] = 0f
                    v[2 * n + t] = 0f
                }
                into.alpha[t] = (cover / area).toFloat()
            }
        }
    }

    /**
     * [Scaled.mask]: 1 where the scaled art is opaque all through. With [erode], one pixel in from its outline as well:
     * the card shows the outline against its own colour, which the art does not have.
     */
    private fun outlineMask(into: Scaled, erode: Boolean) {
        val w = into.width
        val h = into.height
        val n = into.n
        val mask = into.mask
        for (i in 0 until n) mask[i] = if (into.alpha[i] > OPAQUE) 1f else 0f
        if (!erode) return
        val rows = into.first
        val columns = into.small
        System.arraycopy(mask, 0, rows, 0, n)
        for (y in 1 until h - 1) {
            val at = y * w
            for (i in at until at + w) rows[i] = min(rows[i], min(mask[i - w], mask[i + w]))
        }
        System.arraycopy(rows, 0, columns, 0, n)
        for (y in 0 until h) {
            val at = y * w
            columns[at] = 0f
            for (x in 1 until w - 1) columns[at + x] = min(columns[at + x], min(rows[at + x - 1], rows[at + x + 1]))
            columns[at + w - 1] = 0f
        }
        System.arraycopy(columns, 0, mask, 0, n)
    }

    /**
     * Planes 3..5 and 6..8 of the scaled art: the zone's two bands, every blur taken inside the mask — a blur divided
     * by the mask blurred the same way — so that what lies beyond the outline has no effect.
     */
    private fun artBands(into: Scaled) {
        val n = into.n
        val v = into.planes
        val mask = into.mask
        val inside = into.inside
        val blurred = into.blurred
        val spread = into.spread
        val small = into.small
        val large = into.large
        for (plane in 0 until 3) {
            val o = plane * n
            for (i in 0 until n) inside[i] = v[o + i] * mask[i]
            for (band in BANDS) {
                blurInside(into, band.near, blurred, small)
                blurInside(into, band.far, blurred, large)
                for (i in 0 until n) v[o + band.plane * n + i] = small[i] - large[i]
            }
        }
    }

    /** [Scaled.inside] blurred inside the mask by radius [radius], into [out]; [blurred] and [Scaled.spread] are working space. */
    private fun blurInside(into: Scaled, radius: Int, blurred: FloatArray, out: FloatArray) {
        tent(into.inside, 0, blurred, 0, into.first, into.second, into.width, into.height, radius)
        tent(into.mask, 0, into.spread, 0, into.first, into.second, into.width, into.height, radius)
        for (i in 0 until into.n) out[i] = blurred[i] / max(into.spread[i], 1e-3f)
    }

    /** Two radii of one band-pass feature: a blur of [near] minus a blur of [far], kept in plane [plane]. */
    private class Band(val plane: Int, val near: Int, val far: Int)

    /**
     * Both axes of a plane laid out [w] to a row: a box of [radius] twice, the edges held fixed. The plane is read at
     * [srcAt] of [src] and written to [dstAt] of [dst]; [first] and [second] are working space and are neither [src] nor [dst].
     */
    private fun tent(
        src: FloatArray,
        srcAt: Int,
        dst: FloatArray,
        dstAt: Int,
        first: FloatArray,
        second: FloatArray,
        w: Int,
        h: Int,
        radius: Int,
    ) {
        boxBlur(src, srcAt, first, 0, second, 0, w, h, radius)
        boxBlur(first, 0, dst, dstAt, second, 0, w, h, radius)
    }

    /** One axis after the other: into [row] along the rows, from [row] into [dst] along the columns; past an edge the edge pixel stands. */
    private fun boxBlur(src: FloatArray, srcAt: Int, dst: FloatArray, dstAt: Int, row: FloatArray, rowAt: Int, w: Int, h: Int, radius: Int) {
        val window = (2 * radius + 1).toFloat() // one axis' worth; a pixel's box has window squared of them
        val lastX = w - 1
        for (y in 0 until h) {
            val at = srcAt + y * w
            var sum = 0f
            for (k in -radius..radius) sum += src[at + min(max(k, 0), lastX)]
            for (x in 0 until w) {
                row[rowAt + y * w + x] = sum
                sum += src[at + min(x + radius + 1, lastX)] - src[at + max(x - radius, 0)]
            }
        }
        val lastY = h - 1
        for (x in 0 until w) {
            var sum = 0f
            for (k in -radius..radius) sum += row[rowAt + min(max(k, 0), lastY) * w + x]
            for (y in 0 until h) {
                dst[dstAt + y * w + x] = sum / (window * window)
                sum += row[rowAt + min(y + radius + 1, lastY) * w + x] - row[rowAt + max(y - radius, 0) * w + x]
            }
        }
    }

    // ---- the two stages --------------------------------------------------------------------------------------------------

    /** Where the pixels compared at one placement are, in the zone and in the art; grown as needed. */
    private var keptImage = IntArray(0)
    private var keptArt = IntArray(0)

    private fun ensureKept(n: Int) {
        if (keptImage.size < n) {
            keptImage = IntArray(n)
            keptArt = IntArray(n)
        }
    }

    /** Stage 1: the art at the zone's coarse resolution, colour only, the nominal framing one coarse pixel either way. */
    private fun coarseScore(view: View, art: Art): Float? {
        val image = view.coarse
        val nominal = view.zone.cardHeight / CardFaceZone.ART_HEIGHT
        val width = max(1, (art.width * nominal * image.width / view.zone.width).roundToInt())
        val height = max(1, (art.height * nominal * image.height / view.zone.height).roundToInt())
        scale(art, width, height, coarse)
        outlineMask(coarse, erode = false)
        var best = Float.NEGATIVE_INFINITY
        for (dy in -1..1) {
            for (dx in -1..1) {
                val x0 = (view.zone.cardOuterX * image.width / view.zone.width + dx).roundToInt() - width
                val y0 = (view.zone.cardBottom * image.height / view.zone.height + dy).roundToInt() - height
                val score = correlate(image, coarse, x0, y0, 0, 3) ?: continue
                if (score > best) best = score
            }
        }
        return if (best == Float.NEGATIVE_INFINITY) null else best
    }

    /** Art code -> (scale, outer edge, bottom) the art fitted best at on the coarse grid; of the card matched last. */
    private val fitted = HashMap<String, FloatArray>()

    /**
     * Stage 2: the art at half the zone's resolution over the whole framing grid — colour at every placement, the two
     * bands where colour fits best. The score is the sum of the bands' correlations.
     */
    private fun fineScore(view: View, art: Art): Float? {
        val image = view.half
        val nominal = view.zone.cardHeight / CardFaceZone.ART_HEIGHT / 2f
        val placements = OUTER_EDGES.size * BOTTOMS.size
        val colours = FloatArray(placements)
        val lefts = IntArray(placements)
        val tops = IntArray(placements)
        val edges = FloatArray(placements)
        val bottoms = FloatArray(placements)
        var best = Float.NEGATIVE_INFINITY
        var bestScale = 0f
        var bestEdge = 0f
        var bestBottom = 0f
        for (scale in SCALES) {
            val width = max(1, (art.width * scale * nominal).roundToInt())
            val height = max(1, (art.height * scale * nominal).roundToInt())
            scale(art, width, height, fine)
            outlineMask(fine, erode = true)
            var opaque = 0
            for (i in 0 until fine.n) opaque += if (fine.mask[i] != 0f) 1 else 0
            if (opaque < MIN_COVER * image.n) continue
            artBands(fine)
            // The placements colour likes best, least first: at most [REFINE] of them. A new one that belongs there
            // (it is better than the smallest, or the list is not full) pushes the smallest out
            var kept = 0
            for (bottom in BOTTOMS) {
                for (edge in OUTER_EDGES) {
                    val x0 = ((view.zone.cardOuterX + edge * view.zone.cardHeight) / 2f).roundToInt() - width
                    val y0 = ((view.zone.cardBottom + bottom * view.zone.cardHeight) / 2f).roundToInt() - height
                    val colour = correlate(image, fine, x0, y0, 0, 3) ?: continue
                    if (kept == REFINE) {
                        if (colour <= colours[0]) continue
                        for (i in 0 until REFINE - 1) {
                            colours[i] = colours[i + 1]
                            lefts[i] = lefts[i + 1]
                            tops[i] = tops[i + 1]
                            edges[i] = edges[i + 1]
                            bottoms[i] = bottoms[i + 1]
                        }
                        kept = REFINE - 1
                    }
                    var at = kept++
                    while (at > 0 && colours[at - 1] > colour) {
                        colours[at] = colours[at - 1]
                        lefts[at] = lefts[at - 1]
                        tops[at] = tops[at - 1]
                        edges[at] = edges[at - 1]
                        bottoms[at] = bottoms[at - 1]
                        at--
                    }
                    colours[at] = colour
                    lefts[at] = x0
                    tops[at] = y0
                    edges[at] = edge
                    bottoms[at] = bottom
                }
            }
            for (k in 0 until kept) {
                val bands = correlate(image, fine, lefts[k], tops[k], 3, 6) ?: continue
                val score = 2f * bands
                if (score > best) {
                    best = score
                    bestScale = scale
                    bestEdge = edges[k]
                    bestBottom = bottoms[k]
                }
            }
        }
        if (best == Float.NEGATIVE_INFINITY) return null
        fitted[art.code] = floatArrayOf(bestScale, bestEdge, bestBottom)
        return best
    }

    /**
     * Stage 3: [art] once more around [at] = (scale, outer edge, bottom), where it fitted best on the coarse grid —
     * over [FINE_SCALES] scales either side a hundredth of the art's height apart, and at every edge and bottom
     * [FINE_SHIFTS] steps of [FINE_SHIFT_STEP] either side — the bands at every placement, nothing picked by colour
     * first. The coarse grid's steps are a fortieth to a fiftieth of the art's height and two pixels of the zone, and
     * the score falls by a third a step away from where the art really sits (design §14).
     */
    private fun finerScore(view: View, art: Art, at: FloatArray): Float? {
        val image = view.half
        val nominal = view.zone.cardHeight / CardFaceZone.ART_HEIGHT / 2f
        var best = Float.NEGATIVE_INFINITY
        for (ds in -FINE_SCALES..FINE_SCALES) {
            val scale = at[0] + ds * FINE_SCALE_STEP
            val width = max(1, (art.width * scale * nominal).roundToInt())
            val height = max(1, (art.height * scale * nominal).roundToInt())
            scale(art, width, height, fine)
            outlineMask(fine, erode = true)
            var opaque = 0
            for (i in 0 until fine.n) opaque += if (fine.mask[i] != 0f) 1 else 0
            if (opaque < MIN_COVER * image.n) continue
            artBands(fine)
            for (db in -FINE_SHIFTS..FINE_SHIFTS) {
                for (de in -FINE_SHIFTS..FINE_SHIFTS) {
                    val edge = at[1] + de * FINE_SHIFT_STEP
                    val bottom = at[2] + db * FINE_SHIFT_STEP
                    val x0 = ((view.zone.cardOuterX + edge * view.zone.cardHeight) / 2f).roundToInt() - width
                    val y0 = ((view.zone.cardBottom + bottom * view.zone.cardHeight) / 2f).roundToInt() - height
                    val bands = correlate(image, fine, x0, y0, 3, 6) ?: continue
                    if (2f * bands > best) best = 2f * bands
                }
            }
        }
        return if (best == Float.NEGATIVE_INFINITY) null else best
    }

    /**
     * The mean over [planeCount] planes from [firstPlane] of the normalised correlation of [image] with the art placed
     * with its top-left corner at (x0, y0) in pixels of [image], over the pixels where the art is opaque and the image
     * kept. Null when the art does not reach over the whole image or too little of it is there to compare.
     */
    private fun correlate(image: Planes, art: Scaled, x0: Int, y0: Int, firstPlane: Int, planeCount: Int): Float? {
        val w = image.width
        val h = image.height
        // (x0, y0) mostly lies outside the zone, past its top-left corner: the image must lie wholly in the art
        val sx = -x0
        val sy = -y0
        if (sx < 0 || sy < 0 || sx + w > art.width || sy + h > art.height) return null
        val n = image.n
        ensureKept(n)
        val imageKept = keptImage
        val artKept = keptArt
        var count = 0
        for (y in 0 until h) {
            val artRow = (sy + y) * art.width + sx
            val imageRow = y * w
            for (x in 0 until w) {
                if (art.mask[artRow + x] != 0f && image.keep[imageRow + x] != 0f) {
                    imageKept[count] = imageRow + x
                    artKept[count] = artRow + x
                    count++
                }
            }
        }
        if (count < MIN_COVER * n) return null
        val an = art.n
        val imageValues = image.values
        val artValues = art.planes
        var total = 0.0
        for (p in firstPlane until firstPlane + planeCount) {
            val imageAt = p * n
            val artAt = p * an
            var artSum = 0.0
            var imageSum = 0.0
            var artSquares = 0.0
            var imageSquares = 0.0
            var product = 0.0
            for (k in 0 until count) {
                val a = artValues[artAt + artKept[k]]
                val b = imageValues[imageAt + imageKept[k]]
                artSum += a.toDouble()
                imageSum += b.toDouble()
                artSquares += a.toDouble() * a
                imageSquares += b.toDouble() * b
                product += a.toDouble() * b
            }
            val share = 1.0 / count
            val covariance = product - artSum * imageSum * share
            val artVariance = artSquares - artSum * artSum * share
            val imageVariance = imageSquares - imageSum * imageSum * share
            if (artVariance > 1e-9 && imageVariance > 1e-9) total += covariance / sqrt(artVariance * imageVariance)
        }
        return (total / planeCount).toFloat()
    }

    companion object {
        /** How much of [a0, a1) lies in [b0, b1). */
        private fun overlap(a0: Float, a1: Float, b0: Float, b1: Float): Float = max(0f, min(a1, b1) - max(a0, b0))

        const val MIN_SCORE = 1.65f
        const val MIN_MARGIN = 0.25f

        /** The same for a right art that stands alone, the next one far behind: taken from this score with this lead. */
        const val MIN_SCORE_ALONE = 1.50f
        const val MIN_MARGIN_ALONE = 0.40f
        const val COARSE_WIDTH = 16
        const val COARSE_HEIGHT = 9
        const val KEEP_STAGE_A = 48
        const val REFINE = 12

        /** Stage 3: the best arts tried over the finer grid, and that grid's reach. */
        const val REFINED_ARTS = 4
        const val FINE_SCALES = 2
        const val FINE_SCALE_STEP = 0.01f
        const val FINE_SHIFTS = 3
        const val FINE_SHIFT_STEP = 0.012f
        const val CANDIDATES = 3
        const val MIN_COVER = 0.4f
        const val OPAQUE = 0.98f

        /** More pixels than this is not a face art (they are 89 px tall and a few hundred wide), whatever decoded to it. */
        private const val MAX_ART_PIXELS = 1_048_576L
        val SCALES = floatArrayOf(0.88f, 0.92f, 0.96f, 1f, 1.04f, 1.08f)

        /**
         * Where the art's outer edge lies, in card heights from the outer edge the zone was cut by: inside it
         * (negative) or past it. Past it by a fifth lies the art of enemy cards whose outer edge is the empty slot's,
         * as the reader gives it: on a capture of a real draft 0.19 to 0.22, where the ally cards had theirs at the
         * card's own edge (design §14).
         */
        val OUTER_EDGES = floatArrayOf(-0.024f, 0.012f, 0.048f, 0.084f, 0.12f, 0.156f, 0.192f, 0.228f)
        val BOTTOMS = floatArrayOf(-0.024f, 0f, 0.036f, 0.072f, 0.108f, 0.144f)
        private val BANDS = arrayOf(Band(3, 1, 4), Band(6, 2, 8))
    }
}
