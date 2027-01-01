package com.aliothmoon.maafw.gearopt.extract

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import kotlinx.serialization.SerializationException
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files

/** v0.3.14: the parts of the device's door that are plain Kotlin — the game's restart as EAB judges it, the
 *  registration's file, the consent's marker. The keystore, the shells and the VPN connection are the emulator's. */
class GearGameRestartTest {
    @Test
    fun theCommandIsEabsOwnForTheGlobalGame() {
        assertEquals(
            "am start -S -n com.stove.epic7.google/kr.supercreative.epic7.AppActivity 2>&1; echo rc=\$?",
            GearGameRestart.command(listOf("com.other", GearGameRestart.GOOGLE)),
        )
        // another of the game's packages: its launcher asked of the package manager
        assertEquals(
            "am start -S -n \$(cmd package resolve-activity --brief com.stove.epic7.kr | tail -n 1) 2>&1; echo rc=\$?",
            GearGameRestart.command(listOf("com.stove.epic7.kr", GearGameRestart.GOOGLE + "x")),
        )
        // the global game is the one restarted when both are there
        assertTrue(GearGameRestart.command(listOf("com.stove.epic7.kr", GearGameRestart.GOOGLE))!!.contains("kr.supercreative"))
        assertNull(GearGameRestart.command(listOf("com.other")))
        assertNull(GearGameRestart.command(emptyList()))
        assertEquals(listOf("com.stove.epic7.google", "com.stove.epic7.kr"), GearGameRestart.PACKAGES)
    }

    @Test
    fun theAnswerIsJudgedAsEabJudgesIt() {
        assertTrue(GearGameRestart.succeeded(listOf("Stopping: com.stove.epic7.google", "Starting: Intent { cmp=com.stove.epic7.google/... }", "rc=0")))
        assertTrue(GearGameRestart.succeeded(listOf("Starting: Intent { }", "rc=0", "")))
        assertFalse(GearGameRestart.succeeded(listOf("Error: Activity class {com.stove.epic7.google/kr.supercreative.epic7.AppActivity} does not exist.", "rc=1")))
        assertFalse(GearGameRestart.succeeded(listOf("Error: Activity class {} does not exist.", "rc=0")))   // the shell's own Error, whatever the code
        assertFalse(GearGameRestart.succeeded(listOf("Starting: Intent { }", "rc=1")))                        // a failed exit
        assertFalse(GearGameRestart.succeeded(listOf("Starting: Intent { }")))                                 // no exit code came: nothing to trust
        assertFalse(GearGameRestart.succeeded(emptyList()))
    }

    @Test
    fun theRegistrationIsKeptWholeOrNotAtAll() {
        val folder = Files.createTempDirectory("eab-gear-kept").toFile()
        try {
            val file = File(folder, "gearopt/device.json")
            val store = FileRegistrationStore(file)
            assertNull(store.load())
            val value = GearRegistration("eab-" + "b".repeat(32), "EAB-gear-" + "a".repeat(32), "cGV0ZXI=")
            store.save(value)
            assertEquals(value, store.load())
            assertEquals("""{"device":"eab-${"b".repeat(32)}","keyAlias":"EAB-gear-${"a".repeat(32)}","publicKey":"cGV0ZXI="}""", file.readText())
            assertEquals(listOf("device.json"), File(folder, "gearopt").list()!!.toList())            // nothing half-written left beside
            // the device sees what is kept: with its key gone, or not of the server's shape, it is no registration
            val device = GearDevice(GearApi(baseUrl = "http://127.0.0.1:1"), store, object : GearSignerFactory {
                override fun open(alias: String): GearSigner? = null
                override fun create(alias: String): GearSigner = throw IllegalStateException("no keys here")
                override fun delete(alias: String) {}
            })
            assertNull(device.registered())
            file.writeText("""{"device":"eab-x","keyAlias":"EAB-gear-${"a".repeat(32)}","publicKey":"cGV0ZXI="}""")
            assertNull(device.registered())
            file.writeText("not json")
            assertThrows(SerializationException::class.java) { store.load() }
            assertNull(device.registered())
            store.clear()
            assertNull(store.load())
            assertFalse(file.exists())
        } finally {
            folder.deleteRecursively()
        }
    }

    @Test
    fun theConsentIsAMarkerThatIsThereWhileGiven() {
        val folder = Files.createTempDirectory("eab-gear-consent").toFile()
        try {
            val consent = FileConsent(File(folder, "gearopt/consent"))
            assertFalse(consent.given())
            consent.give()
            assertTrue(consent.given())
            consent.give()                                                       // again: still one marker
            assertEquals(1, File(folder, "gearopt").list()!!.size)
            File(folder, "gearopt/consent").delete()
            assertFalse(consent.given())
        } finally {
            folder.deleteRecursively()
        }
    }
}
