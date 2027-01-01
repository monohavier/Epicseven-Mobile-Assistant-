package com.aliothmoon.maafw.gearopt

import android.content.Context
import io.mockk.every
import io.mockk.mockk
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.ByteArrayInputStream
import java.io.File
import java.io.InputStream
import java.util.concurrent.CountDownLatch
import java.util.concurrent.atomic.AtomicInteger

/** The files on the phone's own storage, on a real disk: a whole file after every write, whoever writes at once. */
class AndroidGearFilesTest {
    @get:Rule
    val folder = TemporaryFolder()

    private fun files(): Pair<AndroidGearFiles, File> {
        val own = folder.newFolder("files")
        return AndroidGearFiles(mockk<Context> { every { filesDir } returns own }) to File(own, "gearopt")
    }

    @Test
    fun twoWritersAtOnceLeaveAWholeFileEveryTime() {
        val (files, directory) = files()
        val first = "a".repeat(40_000)
        val second = "b".repeat(300)
        val failures = ArrayList<Throwable>()
        val torn = AtomicInteger()
        val stop = AtomicInteger()
        val go = CountDownLatch(1)
        val reader = Thread {
            while (stop.get() == 0) {
                val kept = File(directory, GearFiles.BOX).takeIf { it.isFile }?.readText()
                if (kept != null && kept != first && kept != second) torn.incrementAndGet()
            }
        }.apply { start() }
        val writers = (1..2).map { round ->
            Thread {
                go.await()
                try {
                    repeat(200) { files.write(GearFiles.BOX, if (round == 1) first else second) }
                } catch (failed: Throwable) {
                    synchronized(failures) { failures.add(failed) }
                }
            }.apply { start() }
        }
        go.countDown()
        writers.forEach { it.join(60_000) }
        stop.set(1)
        reader.join(60_000)
        assertTrue("a write failed: $failures", failures.isEmpty())
        assertEquals("a read between two writes got pieces of more than one", 0, torn.get())
        val kept = File(directory, GearFiles.BOX).readText()
        assertTrue("the file holds pieces of two writes (${kept.length} characters)", kept == first || kept == second)
    }

    @Test
    fun aPickedFileBiggerThanAnyGearFileIsRefusedWithoutBeingHeld() {
        // four times the most, made as it is read: nothing of it is held by the test itself
        var left = 16 * 1024 * 1024
        val huge = object : InputStream() {
            override fun read(): Int = if (left-- > 0) 0 else -1
            override fun read(into: ByteArray, at: Int, most: Int): Int {
                val given = minOf(most, left)
                if (given <= 0) return -1
                java.util.Arrays.fill(into, at, at + given, 0)
                left -= given
                return given
            }
        }
        try {
            AndroidGearFiles.readWhole(huge, most = 4 * 1024 * 1024)
            fail("read all of what is far more than the most")
        } catch (expected: FileTooLargeException) {
            assertEquals(4 * 1024 * 1024, expected.mostBytes)
        }
        assertEquals("장비 {}", AndroidGearFiles.readWhole(ByteArrayInputStream("장비 {}".toByteArray())))
    }

    @Test
    fun whatIsWrittenIsReadBackAndAGearFileHasNoOtherFilesBesideIt() {
        val (files, directory) = files()
        assertEquals(null, files.read(GearFiles.BOX))
        files.write(GearFiles.BOX, "{\"items\": []}")
        files.write(GearFiles.SETTINGS, "{\"count\": 25}")
        files.write(GearFiles.BOX, "{\"items\": [], \"heroes\": []}")
        assertEquals("{\"items\": [], \"heroes\": []}", files.read(GearFiles.BOX))
        assertEquals("{\"count\": 25}", files.read(GearFiles.SETTINGS))
        assertEquals(listOf("box.json", "settings.json"), directory.list()!!.sorted())
    }
}
