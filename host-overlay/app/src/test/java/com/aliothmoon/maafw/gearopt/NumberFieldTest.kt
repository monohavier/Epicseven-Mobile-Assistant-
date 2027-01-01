package com.aliothmoon.maafw.gearopt

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The text of a number field while a number is typed into it. Seen on the emulator with the v0.3.10 build: a field
 *  that showed "1,000" (the hero editor's attack) took neither a digit nor a backspace, because its own grouping comma
 *  was not allowed in what is typed; and a fourth digit turned "1002" into "1,002", locked the same way. So no hero
 *  could be given five digits of health. */
class NumberFieldTest {
    /** [ValueField] around the real [FieldText]: what the callers make of what goes out, and that the field follows
     *  the value only when it changed. */
    private class Field(var value: Double, zeroIsEmpty: Boolean = false) {
        private val shown = FieldText(fieldText(value, zeroIsEmpty), zeroIsEmpty)
        var sent: Double? = value
            private set
        private var followed = value
        val text: String get() = shown.text

        fun type(digit: String) = keep(text + digit)

        /** Typed over what was there (all of it chosen). */
        fun choose(what: String) = keep(what)

        fun backspace() = keep(text.dropLast(1))

        /** A preset was chosen, a file came in. */
        fun fromOutside(other: Double) {
            value = other
            follow()
        }

        private fun keep(what: String) {
            if (!shown.typed(what)) return
            sent = text.toDoubleOrNull()
            value = sent ?: 0.0        // what every caller makes of nothing: a weight stays at 0, a floor is none
            follow()
        }

        private fun follow() {
            if (value != followed) {
                followed = value
                shown.follows(value)
            }
        }
    }

    @Test
    fun aFieldNeverShowsAGroupingComma() {
        assertEquals("1000", fieldText(1000.0, zeroIsEmpty = false))
        assertEquals("12345.5", fieldText(12345.5, zeroIsEmpty = false))
        assertEquals("0.5", fieldText(0.5, zeroIsEmpty = false))
        assertEquals("0", fieldText(0.0, zeroIsEmpty = false))
        assertEquals("", fieldText(0.0, zeroIsEmpty = true))
        assertEquals("3000", fieldText(3000.0, zeroIsEmpty = true))
    }

    @Test
    fun whatIsTypedIsTakenWithoutTheCommasOfANumberPastedIn() {
        assertEquals("10005", taken("1,0005"))
        assertEquals("1234", taken("1,234"))
        assertEquals("1000", taken("1000"))
        assertEquals("1.", taken("1."))
        assertEquals("", taken(""))            // cleared is taken: nothing goes out
        assertNull(taken("twelve"))
        assertNull(taken("1234567"))           // seven digits
        assertNull(taken("1.234"))             // three decimals
        assertNull(taken("-5"))                // nothing below zero
    }

    @Test
    fun aFieldFollowsAValueOnlyWhenItsTextSaysSomethingElse() {
        assertFalse(saysOtherwise("10005", 10005.0))
        assertFalse(saysOtherwise("1.", 1.0))
        assertFalse(saysOtherwise("1.50", 1.5))
        assertTrue(saysOtherwise("1000", 2000.0))
        assertTrue(saysOtherwise("", 0.0))
    }

    @Test
    fun fiveDigitsTypedOneAfterAnotherStayAsTyped() {
        val field = Field(10.0)
        for (digit in "2345") field.type(digit.toString())
        assertEquals("102345", field.text)
        assertEquals(102345.0, field.sent!!, 0.0)
        field.type("6")                   // a seventh digit is one too many: the six stay as they are
        assertEquals("102345", field.text)
    }

    @Test
    fun aDigitAfterAThousandIsTakenAndSoIsABackspace() {
        val field = Field(1000.0)
        field.type("5")
        assertEquals("10005", field.text)
        field.backspace()
        assertEquals("1000", field.text)
        field.backspace()
        assertEquals("100", field.text)
    }

    @Test
    fun aDotTypedOverAnotherValueIsNotTakenAway() {
        val field = Field(5.0)
        field.choose("3.")
        assertEquals("3.", field.text)
        field.type("5")
        assertEquals("3.5", field.text)
    }

    @Test
    fun aValueFromOutsideIsFollowedAndNothingTypedIsReplacedByTheValueItSent() {
        val field = Field(100.0)
        field.type("0")
        assertEquals("1000", field.text)
        field.fromOutside(2500.0)
        assertEquals("2500", field.text)
    }

    @Test
    fun aFloorClearedShowsNothingAndOneTypedShowsWhatWasTyped() {
        val field = Field(2500.0, zeroIsEmpty = true)
        repeat(4) { field.backspace() }
        assertEquals("", field.text)
        assertNull(field.sent)
        field.type("3")
        assertEquals("3", field.text)
    }
}
