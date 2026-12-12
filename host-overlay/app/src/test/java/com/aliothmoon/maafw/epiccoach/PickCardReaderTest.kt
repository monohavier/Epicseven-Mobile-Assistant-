package com.aliothmoon.maafw.epiccoach

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.roundToInt

/** [PickCardReader] on synthetic frames of the draft screen drawn the way the game draws it (see [draftFrame]). */
class PickCardReaderTest {

    private val reader = PickCardReader()
    private val ally = DraftSlotKind.ALLY_PICK
    private val enemy = DraftSlotKind.ENEMY_PICK

    private fun reads(frame: DecodedFrame, known: PickCardReader.Columns = PickCardReader.Columns.NONE) =
        reader.read(frame.pixels, frame.width, frame.height, known)

    @Test
    fun `cards and empty slots are told apart on a 20 to 9 frame`() {
        // The reference screens: three ally cards over two empty slots, two enemy cards over three
        val frame = draftFrame(
            1280, 576,
            ally = listOf(RowState.CARD, RowState.CARD, RowState.CARD, RowState.EMPTY, RowState.EMPTY),
            enemy = listOf(RowState.CARD, RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
        )

        val reading = reads(frame)

        for (row in 0..2) {
            assertTrue("ally row $row", reading.filled(ally, row))
            assertFalse("ally row $row", reading.empty(ally, row))
        }
        for (row in 3..4) {
            assertTrue("ally row $row", reading.empty(ally, row))
            assertFalse("ally row $row", reading.filled(ally, row))
        }
        for (row in 0..1) assertTrue("enemy row $row", reading.filled(enemy, row))
        for (row in 2..4) assertTrue("enemy row $row", reading.empty(enemy, row))

        // One vote per empty row that has the black gap above or below it
        assertEquals(5, reading.slotsSeen)
        // Three ally cards and two enemy ones
        assertEquals(5, reading.cardsSeen)
        // The columns are the slots between their edges
        val geometry = DraftGeometry(1280, 576, DraftGeometry.expectedAllyInnerLeft(1280, 576))
        assertEquals(geometry.innerLeft(ally).roundToInt(), reading.allyColumn?.left)
        assertEquals(geometry.innerRight(ally).roundToInt() - 1, reading.allyColumn?.right)
        assertEquals(geometry.innerLeft(enemy).roundToInt(), reading.enemyColumn?.left)
        assertEquals(geometry.innerRight(enemy).roundToInt() - 1, reading.enemyColumn?.right)
    }

    @Test
    fun `the same on a 16 to 9 frame, where the ally column is close to the edge`() {
        val frame = draftFrame(
            960, 540,
            ally = listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
            enemy = listOf(RowState.CARD, RowState.CARD, RowState.CARD, RowState.CARD, RowState.EMPTY),
        )

        val reading = reads(frame)

        assertTrue(reading.filled(ally, 0))
        for (row in 1..4) assertTrue("ally row $row", reading.empty(ally, row))
        for (row in 0..3) assertTrue("enemy row $row", reading.filled(enemy, row))
        assertTrue(reading.empty(enemy, 4))
        assertEquals(5, reading.slotsSeen)
    }

    @Test
    fun `the ring and the hero art next to the slots are never cards`() {
        val frame = draftFrame(
            1280, 576,
            ally = List(5) { RowState.EMPTY },
            enemy = List(5) { RowState.EMPTY },
        )

        val reading = reads(frame)

        for (row in 0 until 5) {
            assertFalse("ally row $row", reading.filled(ally, row))
            assertFalse("enemy row $row", reading.filled(enemy, row))
        }
        assertEquals("every empty row votes", 10, reading.slotsSeen)
    }

    @Test
    fun `the glowing frame of the slot that is picked next is not a card`() {
        val frame = draftFrame(
            1280, 576,
            ally = listOf(RowState.CARD, RowState.GLOW, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
            enemy = listOf(RowState.EMPTY, RowState.EMPTY, RowState.GLOW, RowState.EMPTY, RowState.EMPTY),
        )

        val reading = reads(frame)

        assertTrue(reading.filled(ally, 0))
        for (row in 1..4) {
            assertTrue("ally row $row", reading.empty(ally, row))
            assertFalse("ally row $row", reading.filled(ally, row))
        }
        for (row in 0 until 5) assertFalse("enemy row $row", reading.filled(enemy, row))
        // Every empty row is found, glowing or not: a glowing slot is an empty slot, with the gap still beside it
        assertTrue("slots seen ${reading.slotsSeen}", reading.slotsSeen >= 9)
    }

    @Test
    fun `a greyed card still counts while it keeps part of its colour, and a pale one while it stays light`() {
        val frame = draftFrame(
            1280, 576,
            ally = listOf(RowState.GREYED, RowState.PALE, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
            enemy = listOf(RowState.GREYED, RowState.PALE, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
        )

        val reading = reads(frame)

        for (kind in listOf(ally, enemy)) {
            assertTrue(reading.filled(kind, 0))
            assertFalse(reading.empty(kind, 0))
            // A fifth of the colour and greys for a picture: mostly light, which an empty slot never is
            assertTrue(reading.filled(kind, 1))
            assertFalse(reading.empty(kind, 1))
        }
    }

    @Test
    fun `a hero drawn in white and silver is a card with next to none of the side's colour`() {
        // As on 004: two of the ally's four cards keep 14 and 5 percent of the column blue, and are 76 and 74 light
        val height = 576
        val geometry = DraftGeometry(1280, height, DraftGeometry.expectedAllyInnerLeft(1280, height))
        val frame = draftFrame(
            1280, height,
            ally = listOf(RowState.CARD, RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
            enemy = listOf(RowState.CARD, RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
        )
        val silvers = intArrayOf(rgb(236, 236, 240), rgb(200, 200, 206), rgb(150, 150, 156), rgb(60, 60, 66))
        for (kind in listOf(ally, enemy)) {
            for (row in 0..1) {
                val top = geometry.rowTop[row]
                frame.pixels.paint(geometry.cardLeft(kind), top, geometry.cardRight(kind), top + geometry.cardHeight, height) { x, y ->
                    silvers[(x / 6 + y / 6) % silvers.size]
                }
            }
            // A dark violet block — not the slot's grey, not light, not the side's colour — is nothing to go by
            frame.pixels.paint(geometry.innerLeft(kind), geometry.rowTop[2], geometry.innerRight(kind), geometry.rowTop[2] + geometry.cardHeight, height) { _, _ -> rgb(40, 20, 60) }
        }

        val reading = reads(frame)

        for (kind in listOf(ally, enemy)) {
            for (row in 0..1) {
                assertTrue("${if (kind == ally) "ally" else "enemy"} row $row", reading.filled(kind, row))
                assertFalse("row $row", reading.empty(kind, row))
            }
            assertFalse(reading.filled(kind, 2))
            assertFalse(reading.empty(kind, 2))
            for (row in 3..4) assertTrue("row $row", reading.empty(kind, row))
        }
        // The two slots vote; the cards and the dark block keep their gaps, so they are blocks
        assertEquals(4, reading.slotsSeen)
        assertEquals(10, reading.blocks)
    }

    @Test
    fun `a column is taken where its empty slots are, not where the layout would have it`() {
        val height = 576
        val expected = DraftGeometry.expectedAllyInnerLeft(1280, height)
        // a twelfth of the height further in than the layout's two screens say
        val frame = draftFrame(
            1280, height,
            ally = listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
            enemy = List(5) { RowState.EMPTY },
            allyInnerLeft = expected + 0.08f * height,
        )

        val reading = reads(frame)

        assertTrue(reading.filled(ally, 0))
        assertEquals((expected + 0.08f * height).roundToInt(), reading.allyColumn?.left)
    }

    @Test
    fun `a column far from where the layout has it is the draft's only beside the other side's`() {
        val height = 576
        val allyLeft = DraftGeometry.expectedAllyInnerLeft(1280, height) + 0.3f * height
        val ally = listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY)

        // With the enemy column on the same frame, this far in is where the draft has it on this screen
        val beside = reads(draftFrame(1280, height, ally, List(5) { RowState.EMPTY }, allyInnerLeft = allyLeft))
        assertEquals(allyLeft.roundToInt(), beside.allyColumn?.left)
        assertTrue(beside.filled(DraftSlotKind.ALLY_PICK, 0))
        assertEquals(9, beside.slotsSeen)

        // On its own it may as well be a panel of another screen: no rows are more than two verified, so it is not taken
        val alone = reads(draftFrame(1280, height, ally, List(5) { RowState.CARD }, allyInnerLeft = allyLeft))
        assertNull(alone.allyColumn)
        assertFalse(alone.filled(DraftSlotKind.ALLY_PICK, 0))
        assertEquals(0, alone.slotsSeen)
    }

    @Test
    fun `with a list beside the game the enemy column is further in, and is found beside the ally column`() {
        val width = 1280
        val height = 576
        // The game's window with a helper program's list to the right of it: the enemy column ends 0.425 heights from
        // the right edge, where no phone has it
        val frame = draftFrame(
            width, height,
            ally = listOf(RowState.CARD, RowState.CARD, RowState.CARD, RowState.EMPTY, RowState.EMPTY),
            enemy = listOf(RowState.CARD, RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
            friendList = true,
            enemyInnerRight = width - 0.425f * height,
        )

        val reading = reads(frame)

        assertEquals((width - 0.425f * height - 0.29f * height).roundToInt(), reading.enemyColumn?.left)
        assertEquals((width - 0.425f * height).roundToInt() - 1, reading.enemyColumn?.right)
        for (row in 0..1) assertTrue("enemy row $row", reading.filled(enemy, row))
        for (row in 2..4) assertTrue("enemy row $row", reading.empty(enemy, row))
        assertEquals(5, reading.slotsSeen)
    }

    @Test
    fun `a panel with one slot where the layout has the enemy column does not hide the column found elsewhere`() {
        val width = 1280
        val height = 576
        // The enemy column a third of the height further in than the layout looks, three of its slots empty
        val furtherIn = width - 0.36f * height
        val frame = draftFrame(
            width, height,
            ally = listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
            enemy = listOf(RowState.CARD, RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
            enemyInnerRight = furtherIn,
        )
        // A dark panel a slot wide where the layout has the column, in the first row only
        val geometry = DraftGeometry(width, height, DraftGeometry.expectedAllyInnerLeft(width, height), enemyInnerRight = furtherIn)
        val layoutRight = (width - PickCardReader.ENEMY_EDGE_FROM_RIGHT * height).roundToInt()
        frame.pixels.paint(layoutRight - geometry.slotWidth, geometry.rowTop[0], layoutRight.toFloat(), geometry.rowTop[0] + geometry.cardHeight, height) { _, _ -> rgb(34, 34, 38) }

        val reading = reads(frame)

        // The place most rows show, not the one at the layout's place
        assertEquals((furtherIn - geometry.slotWidth).roundToInt(), reading.enemyColumn?.left)
        assertEquals(furtherIn.roundToInt() - 1, reading.enemyColumn?.right)
        for (row in 0..1) assertTrue("enemy row $row", reading.filled(enemy, row))
        for (row in 2..4) assertTrue("enemy row $row", reading.empty(enemy, row))
    }

    @Test
    fun `one empty slot does not make a column away from the layout's place`() {
        val width = 1280
        val height = 576

        // The enemy column a third of the height further in than the layout looks, with one row to show it. The ally
        // column is known from an earlier frame
        val frame = draftFrame(
            width, height,
            ally = listOf(RowState.CARD, RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
            enemy = listOf(RowState.CARD, RowState.CARD, RowState.CARD, RowState.CARD, RowState.EMPTY),
            enemyInnerRight = width - 0.36f * height,
        )
        val known = PickCardReader.Columns(ally = reader.locateColumns(frame.pixels, width, height).ally)

        assertNull(reads(frame, known).enemyColumn)
    }

    @Test
    fun `a column found for the first time counts only beside the other side's`() {
        val ally = List(5) { RowState.CARD }
        val oneEmpty = listOf(RowState.CARD, RowState.CARD, RowState.CARD, RowState.CARD, RowState.EMPTY)

        // One empty slot left on the enemy side, and nothing to show a draft on the ally side: a list at the edge of
        // the lobby's menus looks the same
        assertNull(reads(draftFrame(1280, 576, ally, oneEmpty)).enemyColumn)
        // Nor do several rows make a column of it on their own
        val twoEmpty = listOf(RowState.CARD, RowState.CARD, RowState.CARD, RowState.EMPTY, RowState.EMPTY)
        assertNull(reads(draftFrame(1280, 576, ally, twoEmpty)).enemyColumn)

        // With an empty ally slot on the same frame it is the draft's
        val beside = reads(
            draftFrame(1280, 576, listOf(RowState.CARD, RowState.EMPTY, RowState.CARD, RowState.CARD, RowState.CARD), oneEmpty),
        )
        assertNotNull(beside.allyColumn)
        assertNotNull(beside.enemyColumn)
        assertTrue(beside.empty(enemy, 4))
        assertTrue(beside.filled(enemy, 0))

        // Once found, it is read by on later frames on its own too
        val later = reads(draftFrame(1280, 576, ally, oneEmpty), known = beside.columns(PickCardReader.Columns.NONE))
        assertNotNull(later.enemyColumn)
        assertEquals(1, later.slotsSeen)
    }

    @Test
    fun `rows that sit a little lower are read the same`() {
        val frame = draftFrame(
            1280, 576,
            ally = listOf(RowState.CARD, RowState.CARD, RowState.CARD, RowState.EMPTY, RowState.EMPTY),
            enemy = listOf(RowState.CARD, RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
            shiftY = 0.02f,
        )

        val reading = reads(frame)

        for (row in 0..2) assertTrue("ally row $row", reading.filled(ally, row))
        for (row in 3..4) assertTrue("ally row $row", reading.empty(ally, row))
        for (row in 0..1) assertTrue("enemy row $row", reading.filled(enemy, row))
        for (row in 2..4) assertTrue("enemy row $row", reading.empty(enemy, row))
    }

    @Test
    fun `a side whose slots are all taken is read by the column found before`() {
        val first = reads(
            draftFrame(
                1280, 576,
                ally = listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
                enemy = listOf(RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
            ),
        )
        assertNotNull(first.allyColumn)

        val later = reads(
            draftFrame(1280, 576, List(5) { RowState.CARD }, List(5) { RowState.CARD }),
            known = first.columns(PickCardReader.Columns.NONE),
        )

        // nothing votes on this frame, so no column is found; the one from before still reads the rows
        assertNull(later.allyColumn)
        assertNull(later.enemyColumn)
        assertEquals(0, later.slotsSeen)
        for (row in 0 until 5) {
            assertTrue("ally row $row", later.filled(ally, row))
            assertTrue("enemy row $row", later.filled(enemy, row))
        }

        // Without a column from before there is nothing to read a full column by
        val blind = reads(draftFrame(1280, 576, List(5) { RowState.CARD }, List(5) { RowState.CARD }))
        for (row in 0 until 5) assertFalse(blind.filled(ally, row))
    }

    @Test
    fun `rows whose gap is covered still vote when their slots begin at the same place`() {
        val height = 576
        val geometry = DraftGeometry(1280, height, DraftGeometry.expectedAllyInnerLeft(1280, height))
        // Art from the centre piece lies over the gaps beside the two lowest ally rows, as hair does on the game's
        // screen; the third row still has its black gap above it, under the second card
        val frame = draftFrame(
            1280, height,
            ally = listOf(RowState.CARD, RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
            enemy = List(5) { RowState.CARD },
            centreArt = false,
        )
        for (row in 3..4) frame.coverGaps(geometry, DraftSlotKind.ALLY_PICK, row)
        // The enemy column, known from before: a column found for the first time counts only beside the other side's
        val allEmpty = draftFrame(1280, height, List(5) { RowState.EMPTY }, List(5) { RowState.EMPTY })
        val enemyKnown = PickCardReader.Columns(enemy = reader.locateColumns(allEmpty.pixels, allEmpty.width, allEmpty.height).enemy)
        assertNull(reads(frame).allyColumn)

        val reading = reads(frame, enemyKnown)

        // The verified third row places the column; the two covered rows join it and are read as the empty slots they are
        assertNotNull(reading.allyColumn)
        assertEquals(3, reading.allyColumn?.votes)
        assertEquals(3, reading.slotsSeen)
        assertTrue(reading.filled(ally, 0))
        assertTrue(reading.filled(ally, 1))
        for (row in 2..4) assertTrue("ally row $row", reading.empty(ally, row))

        // With no verified slot beside them, covered rows make no column: a draft is not known by them
        val pair = draftFrame(
            1280, height,
            ally = listOf(RowState.CARD, RowState.CARD, RowState.CARD, RowState.EMPTY, RowState.EMPTY),
            enemy = List(5) { RowState.CARD },
            centreArt = false,
        )
        for (row in 3..4) pair.coverGaps(geometry, DraftSlotKind.ALLY_PICK, row)
        assertNull(reads(pair, enemyKnown).allyColumn)

        // ...and read where the column was found before
        val before = reads(
            draftFrame(
                1280, height,
                ally = listOf(RowState.CARD, RowState.CARD, RowState.CARD, RowState.EMPTY, RowState.EMPTY),
                enemy = List(5) { RowState.CARD },
                centreArt = false,
            ),
            enemyKnown,
        )
        val remembered = reads(pair, known = before.columns(PickCardReader.Columns.NONE))
        assertNull(remembered.allyColumn)
        assertTrue(remembered.empty(ally, 3))
        assertTrue(remembered.empty(ally, 4))
    }

    @Test
    fun `a draft with every slot taken is known by its rows of blocks once the columns are known`() {
        val first = reads(
            draftFrame(
                1280, 576,
                ally = listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
                enemy = List(5) { RowState.EMPTY },
            ),
        )
        val known = first.columns(PickCardReader.Columns.NONE)

        val full = reads(draftFrame(1280, 576, List(5) { RowState.CARD }, List(5) { RowState.CARD }), known)

        // Nothing votes; the ten rows are cards with the black gaps between them
        assertEquals(0, full.slotsSeen)
        assertTrue(full.bothColumns)
        assertEquals(10, full.blocks)

        // A slot glows where the last pick goes: it is a block too, and empty
        val last = reads(
            draftFrame(1280, 576, List(5) { RowState.CARD }, listOf(RowState.CARD, RowState.CARD, RowState.CARD, RowState.CARD, RowState.GLOW)),
            known,
        )
        assertTrue(last.blocks >= 9)
        assertTrue(last.empty(enemy, 4))

        // The lobby shows no such rows where the columns are, with or without cards in them
        assertEquals(0, reads(lobbyFrame(1280, 576), known).blocks)
        assertEquals(0, reads(lobbyWithCards(1280, 576), known).blocks)

        // Without the columns there is nothing to find the rows by
        assertEquals(0, reads(draftFrame(1280, 576, List(5) { RowState.CARD }, List(5) { RowState.CARD })).blocks)
    }

    @Test
    fun `on a frame the user registered, the columns are found wherever they are`() {
        val width = 1280
        val height = 576
        // A screen of a shape no measurement has seen: both columns further in than the layout's guess, by more
        // than the guess's tolerance
        val allyLeft = DraftGeometry.expectedAllyInnerLeft(width, height) + 0.30f * height
        val enemyRight = width - 0.60f * height
        val frame = draftFrame(
            width, height,
            ally = listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
            enemy = listOf(RowState.EMPTY, RowState.EMPTY, RowState.CARD, RowState.EMPTY, RowState.EMPTY),
            allyInnerLeft = allyLeft,
            enemyInnerRight = enemyRight,
        )

        // Neither column is where the layout has it; as both show on the frame, the reader finds them there by itself
        val guessed = reads(frame)
        assertEquals(allyLeft.roundToInt(), guessed.allyColumn?.left)
        assertEquals(enemyRight.roundToInt() - 1, guessed.enemyColumn?.right)
        assertEquals(8, guessed.slotsSeen)

        // As does a look that expects nothing, which is what registering the screen remembers
        val found = reader.locateColumns(frame.pixels, frame.width, frame.height)
        assertEquals(allyLeft.roundToInt(), found.ally?.left)
        assertEquals(enemyRight.roundToInt() - 1, found.enemy?.right)

        // With them remembered, the rows vote and are read there
        val reading = reads(frame, found)
        assertEquals(8, reading.slotsSeen)
        assertTrue(reading.filled(ally, 0))
        assertTrue(reading.filled(enemy, 2))
        for (row in 1..4) assertTrue("ally row $row", reading.empty(ally, row))
        for (row in listOf(0, 1, 3, 4)) assertTrue("enemy row $row", reading.empty(enemy, row))

        // One empty row is not enough to go by, and the lobby has none to go by
        val oneEach = draftFrame(
            width, height,
            ally = listOf(RowState.CARD, RowState.CARD, RowState.CARD, RowState.CARD, RowState.EMPTY),
            enemy = listOf(RowState.CARD, RowState.CARD, RowState.CARD, RowState.CARD, RowState.EMPTY),
        )
        assertEquals(PickCardReader.Columns.NONE, reader.locateColumns(oneEach.pixels, width, height))
        assertEquals(PickCardReader.Columns.NONE, reader.locateColumns(lobbyFrame(width, height).pixels, width, height))

        // Encoded columns round-trip and reject damaged bytes
        val encoded = found.encode()
        assertEquals(found, PickCardReader.Columns.decode(encoded))
        assertEquals(PickCardReader.Columns.NONE, PickCardReader.Columns.decode(PickCardReader.Columns.NONE.encode()))
        assertNull(PickCardReader.Columns.decode(byteArrayOf(1, 2, 3)))
        // A column no screen could have (a frame 20,000 px wide is past any phone) is damaged bytes too
        val absurd = PickCardReader.Columns(ally = PickCardReader.Column(10, 500_000, 3))
        assertNull(PickCardReader.Columns.decode(absurd.encode()))
        val absurdVotes = PickCardReader.Columns(ally = PickCardReader.Column(10, 200, 5_000))
        assertNull(PickCardReader.Columns.decode(absurdVotes.encode()))
    }

    @Test
    fun `a remembered column that does not fit the frame is not read, and never throws`() {
        // No empty slot on this frame, so the remembered column is what the rows are read by
        val width = 640
        val height = 360
        val frame = draftFrame(width, height, List(5) { RowState.CARD }, List(5) { RowState.CARD })

        // A column reaching past the frame: dropped as nothing there, never an exception and never a pick
        for (right in listOf(width, width * 2, width * 8, width * 400, 1_000_000)) {
            val past = PickCardReader.Columns(
                ally = PickCardReader.Column(width - 5, right, 3),
                enemy = PickCardReader.Column(width - 2, right, 3),
            )
            val reading = reads(frame, past)
            assertFalse("ally right $right", reading.allyRead)
            assertFalse("enemy right $right", reading.enemyRead)
            assertFalse("ally right $right", reading.filled(ally, 0))
            assertFalse("enemy right $right", reading.filled(enemy, 0))
            assertEquals("right $right: nothing is a block of the column", 0, reading.blocks)
        }

        // A column that fits the frame is read as before: the cards are found, and counted as blocks
        val fitting = PickCardReader.Columns(
            ally = PickCardReader.Column(width - 5 - 160, width - 5, 3),
            enemy = PickCardReader.Column(5, 9 + 120, 3),
        )
        val reading = reads(frame, fitting)
        assertTrue(reading.bothColumns)
    }

    @Test
    fun `dimensions whose product overflows 32-bit int and non-positive row counts are safely ignored`() {
        val tiny = IntArray(4)
        // 65536 * 65536 overflows 32-bit Int to 0; must not bypass the buffer-size check
        val overflowRead = reader.read(tiny, 65536, 65536)
        assertEquals(0, overflowRead.slotsSeen)
        assertEquals(0, overflowRead.blocks)
        assertEquals(PickCardReader.Columns.NONE, reader.locateColumns(tiny, 65536, 65536))

        val zeroRowReader = PickCardReader(DraftLayoutConfig(rows = 0))
        assertEquals(0, zeroRowReader.read(tiny, 2, 2).slotsSeen)
        assertEquals(PickCardReader.Columns.NONE, zeroRowReader.locateColumns(tiny, 2, 2))
        val negRowReader = PickCardReader(DraftLayoutConfig(rows = -3))
        assertEquals(0, negRowReader.read(tiny, 2, 2).slotsSeen)
    }

    @Test
    fun `a stray verified grey patch on row 0 does not beat a multi-row column, and wide learned columns stay searchable`() {
        val width = 1440
        val height = 576
        // Ally column placed past ALLY_SEARCH_REACH (0.60H = 346px) so default read() window would clip it without stretching
        val allyLeft = 0.42f * height
        val enemyRight = width - 0.50f * height
        val frame = draftFrame(
            width, height,
            ally = listOf(RowState.CARD, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
            enemy = listOf(RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY, RowState.EMPTY),
            allyInnerLeft = allyLeft,
            enemyInnerRight = enemyRight,
            centreArt = false,
        )
        // Paint a stray verified grey slot-sized patch on ally row 0 near the left edge (x=20..140) with black gaps
        val g = DraftGeometry(width, height, allyLeft, enemyInnerRight = enemyRight)
        val top0 = g.rowTop[0].roundToInt()
        val bot0 = (g.rowTop[0] + g.cardHeight).roundToInt()
        for (y in top0 until bot0) {
            for (x in 20 until 140) frame.pixels[y * width + x] = 0xFF222226.toInt()
        }

        // locateColumns must pick the 4-row real column (at allyLeft), NOT the 1-row stray patch on row 0
        val found = reader.locateColumns(frame.pixels, width, height)
        assertEquals(allyLeft.roundToInt(), found.ally?.left)
        assertEquals(4, found.ally?.votes)
        assertEquals(enemyRight.roundToInt() - 1, found.enemy?.right)
        assertEquals(5, found.enemy?.votes)

        // read() with the learned column stretches its search window past ALLY_SEARCH_REACH and still finds all 4 rows
        val reading = reads(frame, found)
        assertEquals(9, reading.slotsSeen)
        assertTrue(reading.filled(ally, 0))
        for (row in 1..4) assertTrue("ally row $row", reading.empty(ally, row))
    }

    @Test
    fun `the lobby, a dark panel where the columns would be, shows no slot`() {
        val reading = reads(lobbyFrame(1280, 576))

        assertNull(reading.allyColumn)
        assertNull(reading.enemyColumn)
        assertEquals(0, reading.slotsSeen)
    }

    @Test
    fun `hero art reaching over an empty slot does not make it a card`() {
        val height = 576
        val geometry = DraftGeometry(1280, height, DraftGeometry.expectedAllyInnerLeft(1280, height))
        val frame = draftFrame(1280, height, List(5) { RowState.EMPTY }, List(5) { RowState.EMPTY }, centreArt = false)

        // Hair from the centre piece lies over the right 30% of the last ally slot
        val hairLeft = geometry.innerRight(ally) - 0.30f * geometry.slotWidth
        frame.pixels.overwrite(hairLeft, geometry.rowTop[4], geometry.innerRight(ally), geometry.rowTop[4] + geometry.cardHeight, height)
        val covered = reads(frame)
        assertTrue(covered.empty(ally, 4))
        assertFalse(covered.filled(ally, 4))

        // Over 70% of it: no longer an empty slot, and still no card
        val hairFrom = geometry.innerRight(ally) - 0.70f * geometry.slotWidth
        frame.pixels.overwrite(hairFrom, geometry.rowTop[4], geometry.innerRight(ally), geometry.rowTop[4] + geometry.cardHeight, height)
        val hidden = reads(frame)
        assertFalse(hidden.empty(ally, 4))
        assertFalse(hidden.filled(ally, 4))
    }

    @Test
    fun `a frame that cannot be read gives nothing`() {
        val empty = reader.read(IntArray(0), 0, 0)
        assertEquals(0, empty.slotsSeen)
        assertNull(empty.allyColumn)
        assertFalse(empty.filled(ally, 0))

        val short = reader.read(IntArray(10), 8, 8)
        assertEquals(0, short.slotsSeen)
        assertFalse(short.filled(enemy, 4))
    }

    /** Lays the centre piece's art over the gaps above and below one pick row, so that no black is left beside it. */
    private fun DecodedFrame.coverGaps(geometry: DraftGeometry, kind: DraftSlotKind, row: Int) {
        val reach = 0.053f * geometry.height
        val top = geometry.rowTop[row]
        pixels.overwrite(geometry.cardLeft(kind), top - reach, geometry.cardRight(kind), top, geometry.height)
        pixels.overwrite(geometry.cardLeft(kind), top + geometry.cardHeight, geometry.cardRight(kind), top + geometry.cardHeight + reach, geometry.height)
    }

    /** Paints the centre piece's art over a rectangle of the frame. */
    private fun IntArray.overwrite(x0: Float, y0: Float, x1: Float, y1: Float, height: Int) {
        paint(x0, y0, x1, y1, height) { x, y -> ART_COLORS[(x / 6 + y / 6) % ART_COLORS.size] }
    }

    private fun IntArray.paint(x0: Float, y0: Float, x1: Float, y1: Float, height: Int, color: (x: Int, y: Int) -> Int) {
        val width = size / height
        for (y in y0.roundToInt() until y1.roundToInt()) {
            for (x in x0.roundToInt() until x1.roundToInt()) this[y * width + x] = color(x, y)
        }
    }

    private val ART_COLORS = intArrayOf(rgb(235, 190, 160), rgb(90, 60, 40), rgb(240, 240, 240), rgb(24, 20, 40))
}
