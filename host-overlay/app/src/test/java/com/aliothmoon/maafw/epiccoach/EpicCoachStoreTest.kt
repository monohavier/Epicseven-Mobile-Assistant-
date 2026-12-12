package com.aliothmoon.maafw.epiccoach

import android.content.Context
import android.content.SharedPreferences
import io.mockk.every
import io.mockk.just
import io.mockk.mockk
import io.mockk.runs
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.util.concurrent.TimeUnit

class EpicCoachStoreTest {

    @get:Rule
    val tmp = TemporaryFolder()

    private class FakePrefs {
        val values = HashMap<String, Any>()
        val editor = mockk<SharedPreferences.Editor>(relaxed = true)
        val prefs = mockk<SharedPreferences>()

        init {
            every { prefs.edit() } returns editor
            every { prefs.getString(any(), any()) } answers { values[arg(0)] as? String ?: arg(1) }
            every { prefs.getBoolean(any(), any()) } answers { values[arg(0)] as? Boolean ?: arg(1) }
            every { prefs.getInt(any(), any()) } answers { values[arg(0)] as? Int ?: arg(1) }
            every { editor.putString(any(), any()) } answers {
                val value = arg<String?>(1)
                if (value == null) values.remove(arg(0)) else values[arg(0)] = value
                editor
            }
            every { editor.putBoolean(any(), any()) } answers { values[arg(0)] = arg<Boolean>(1); editor }
            every { editor.putInt(any(), any()) } answers { values[arg(0)] = arg<Int>(1); editor }
            every { editor.apply() } just runs
        }
    }

    /**
     * Reversible stand-in for the AndroidKeyStore cipher, which a JVM test has no provider for. Like the real one it
     * refuses anything that is not in its own format or has been altered.
     */
    private class FakeCipher(seal: (String) -> String?) {
        val seal: (String) -> String? = seal
        val open: (String) -> String? = { sealed ->
            val parts = sealed.split("|")
            if (!sealed.startsWith("v1:") || parts.size != 2) {
                null
            } else {
                parts[0].removePrefix("v1:").reversed().takeIf { it.length == parts[1].toIntOrNull() }
            }
        }
    }

    private fun newStore(
        prefs: FakePrefs = FakePrefs(),
        seal: (String) -> String? = { "v1:${it.reversed()}|${it.length}" },
    ): Pair<EpicCoachStore, FakePrefs> {
        val cipher = FakeCipher(seal)
        val context = mockk<Context>()
        every { context.filesDir } returns tmp.root
        every { context.getSharedPreferences(any(), any()) } returns prefs.prefs
        return EpicCoachStore(context, seal = cipher.seal, open = cipher.open) to prefs
    }

    @Test
    fun `session token is sealed before it is written and opened again on load`() {
        val (store, prefs) = newStore()

        store.saveSettings(EpicCoachSettings(sessionToken = "tok.secret", userLabel = "me@x", modelKey = "premium", rosterMode = "owned_only"))

        val raw = prefs.values["session_token"] as String
        assertTrue(raw.startsWith("v1:"))
        assertFalse(raw.contains("tok.secret"))
        val loaded = store.loadSettings()
        assertEquals("tok.secret", loaded.sessionToken)
        assertTrue(loaded.isLoggedIn)
        assertEquals("me@x", loaded.userLabel)
        assertEquals("premium", loaded.modelKey)
        assertEquals("owned_only", loaded.rosterMode)
    }

    @Test
    fun `a token that cannot be sealed is not written in plain text`() {
        val (store, prefs) = newStore(seal = { null })

        store.saveSettings(EpicCoachSettings(sessionToken = "tok.secret"))

        assertNull(prefs.values["session_token"])
        assertFalse(store.loadSettings().isLoggedIn)
    }

    @Test
    fun `an unknown or damaged stored token means logged out instead of a crash`() {
        val prefs = FakePrefs()
        prefs.values["session_token"] = "plaintext-legacy"
        assertFalse(newStore(prefs).first.loadSettings().isLoggedIn)

        prefs.values["session_token"] = "v1:broken"
        assertFalse(newStore(prefs).first.loadSettings().isLoggedIn)
    }

    @Test
    fun `logging out clears the sealed token`() {
        val (store, prefs) = newStore()
        store.saveSettings(EpicCoachSettings(sessionToken = "tok.secret"))
        store.saveSettings(EpicCoachSettings(sessionToken = ""))
        assertNull("logging out leaves no token stored", prefs.values["session_token"])
        assertFalse(store.loadSettings().isLoggedIn)
    }

    @Test
    fun `constructing the store and asking for icon paths does no disk work`() {
        val (store, _) = newStore()
        val root = File(tmp.root, "epiccoach")

        val icons = File(root, "icons")
        assertEquals(File(icons, "c1144.png"), store.iconFile("c1144"))
        assertEquals(File(icons, "evilc1144.png"), store.iconFile("../evil/c1144"))
        assertFalse(root.exists())
    }

    @Test
    fun `icons and the catalog are written whole and read back`() {
        val (store, _) = newStore()
        val root = File(tmp.root, "epiccoach")
        val icons = File(root, "icons")

        store.writeIconBytes("c1", byteArrayOf(1, 2, 3))

        assertTrue(icons.isDirectory)
        assertEquals(listOf("c1.png"), icons.list()!!.toList())
        assertArrayEquals(byteArrayOf(1, 2, 3), store.readIconBytes("c1"))
        assertNull(store.readIconBytes("missing"))

        val catalog = BootstrapResponse(heroes = listOf(HeroInfo(code = "c1", name = "Abigail")))
        store.saveBootstrapCache(catalog)
        assertEquals(catalog, store.loadBootstrapCache())
    }

    @Test
    fun `the face arts are kept apart from the icons, written whole and read back`() {
        val (store, _) = newStore()
        val root = File(tmp.root, "epiccoach")
        val faces = File(root, "faces")

        // asking is no disk work, and a code cannot name a file outside the arts' own folder
        assertEquals(File(faces, "c1144.png"), store.faceFile("c1144"))
        assertEquals(File(faces, "evilc1144.png"), store.faceFile("../evil/c1144"))
        assertNull(store.readFaceBytes("c1144"))
        assertFalse(root.exists())

        store.writeFaceBytes("c1144", byteArrayOf(1, 2, 3))
        store.writeIconBytes("c1144", byteArrayOf(9))

        assertEquals(listOf("c1144.png"), faces.list()!!.toList())
        assertArrayEquals(byteArrayOf(1, 2, 3), store.readFaceBytes("c1144"))
        assertArrayEquals(byteArrayOf(9), store.readIconBytes("c1144"))
        assertNull(store.readFaceBytes("missing"))

        // a file with nothing in it, or one that cannot be read, is as good as none
        File(faces, "empty.png").writeBytes(byteArrayOf())
        assertNull(store.readFaceBytes("empty"))
    }

    @Test
    fun `a kept icon or face art is dropped, to be fetched again`() {
        val (store, _) = newStore()
        store.writeIconBytes("c1", byteArrayOf(1))
        store.writeFaceBytes("c1", byteArrayOf(2))
        store.writeFaceBytes("c2", byteArrayOf(3))

        // What was never kept is dropped all the same, and nothing else is touched
        store.dropIconBytes("c9")
        store.dropFaceBytes("c9")
        store.dropIconBytes("c1")
        store.dropFaceBytes("c1")

        assertNull(store.readIconBytes("c1"))
        assertNull(store.readFaceBytes("c1"))
        assertArrayEquals(byteArrayOf(3), store.readFaceBytes("c2"))
        assertEquals(listOf("c2.png"), File(tmp.root, "epiccoach/faces").list()!!.toList())
        assertNull("dropping does not make a folder", File(tmp.root, "epiccoach/does-not-exist").list())
    }

    @Test
    fun `a damaged catalog cache reads as absent`() {
        val (store, _) = newStore()
        val root = File(tmp.root, "epiccoach")
        assertTrue(root.mkdirs())
        File(root, "bootstrap.json").writeText("{not json")

        assertNull(store.loadBootstrapCache())
    }

    @Test
    fun `the display switch setting round-trips and is on by default`() {
        val (store, _) = newStore()
        assertTrue(store.loadSettings().resizeWithoutRestart)

        store.saveSettings(EpicCoachSettings(resizeWithoutRestart = false))

        assertFalse(store.loadSettings().resizeWithoutRestart)
    }

    @Test
    fun `the game keyboard setting round-trips and is on by default`() {
        val (store, _) = newStore()
        assertTrue(store.loadSettings().gameKeyboard)

        store.saveSettings(EpicCoachSettings(gameKeyboard = false))

        assertFalse(store.loadSettings().gameKeyboard)
    }

    @Test
    fun `registered screens are kept per frame size, read back whole, and gone once deleted`() {
        val (store, _) = newStore()
        val screens = File(tmp.root, "epiccoach/screens")
        assertNull(store.readScreenTemplates(2400, 1080))

        store.writeScreenTemplates(2400, 1080, byteArrayOf(1, 2, 3))
        store.writeScreenTemplates(1280, 720, byteArrayOf(9))

        assertEquals(listOf("1280x720.bin", "2400x1080.bin"), screens.list()!!.sorted())
        assertArrayEquals(byteArrayOf(1, 2, 3), store.readScreenTemplates(2400, 1080))
        assertArrayEquals(byteArrayOf(9), store.readScreenTemplates(1280, 720))

        store.deleteScreenTemplates()

        assertNull(store.readScreenTemplates(2400, 1080))
        assertNull(store.readScreenTemplates(1280, 720))
    }

    @Test
    fun `registered columns are kept per frame size and cleared with the screens`() {
        val (store, _) = newStore()
        val cols = PickCardReader.Columns(
            ally = PickCardReader.Column(100, 280, 4),
            enemy = PickCardReader.Column(1800, 1980, 3),
        )
        assertNull(store.readRegisteredColumns(2400, 1080))

        store.writeRegisteredColumns(2400, 1080, cols.encode())
        store.writeScreenTemplates(2400, 1080, byteArrayOf(7))

        assertEquals(cols, PickCardReader.Columns.decode(store.readRegisteredColumns(2400, 1080)!!))
        assertNull(store.readRegisteredColumns(1280, 720))

        store.deleteScreenTemplates()

        assertNull(store.readRegisteredColumns(2400, 1080))
        assertNull(store.readScreenTemplates(2400, 1080))
    }

    @Test
    fun `the logout owed to the site is kept with the settings, and is off to begin with`() {
        val (store, _) = newStore()
        assertFalse(store.loadSettings().clearSiteTokenOnOpen)

        store.saveSettings(EpicCoachSettings(sessionToken = "", clearSiteTokenOnOpen = true))
        assertTrue(store.loadSettings().clearSiteTokenOnOpen)
        store.saveSettings(store.loadSettings().copy(clearSiteTokenOnOpen = false))
        assertFalse(store.loadSettings().clearSiteTokenOnOpen)
    }

    @Test
    fun `a cached catalog keeps a hero's missing rarity and reads back`() {
        val (store, _) = newStore()
        val catalog = BootstrapResponse(
            heroCount = 2,
            heroes = listOf(HeroInfo(code = "m0063", name = "Mighty Scout"), HeroInfo(code = "c1144", name = "Abigail", star = 5)),
        )

        store.saveBootstrapCache(catalog)

        assertEquals(catalog, store.loadBootstrapCache())
    }

    @Test
    fun `a write that cannot be finished leaves no temporary file behind`() {
        val (store, _) = newStore()
        // The target exists and is a directory with something in it: no file can be renamed onto it
        val blocked = store.iconFile("blocked")
        blocked.mkdirs()
        File(blocked, "x").writeText("x")

        store.writeIconBytes("blocked", byteArrayOf(1, 2, 3))

        val icons = blocked.parentFile!!
        assertEquals("only the directory itself is there: ${icons.listFiles()?.map { it.name }}", listOf("blocked.png"), icons.listFiles()?.map { it.name })
    }

    @Test
    fun `writes of the same file from several threads leave whole files and no temporary ones`() {
        val (store, _) = newStore()
        val big = ByteArray(100_000) { 'A'.code.toByte() }
        val small = ByteArray(1_000) { 'B'.code.toByte() }
        // Two threads give the same icon different contents; two write icons of their own
        val writers = listOf("shared" to big, "shared" to small, "own1" to big, "own2" to small).map { (code, bytes) ->
            Thread { repeat(150) { store.writeIconBytes(code, bytes) } }
        }
        writers.forEach { it.start() }
        writers.forEach { it.join(TimeUnit.SECONDS.toMillis(60)) }
        assertTrue(writers.none { it.isAlive })

        val shared = store.readIconBytes("shared")
        assertTrue(
            "the shared icon is one of the two, whole: ${shared?.size} bytes",
            java.util.Arrays.equals(big, shared) || java.util.Arrays.equals(small, shared),
        )
        assertTrue(java.util.Arrays.equals(big, store.readIconBytes("own1")))
        assertTrue(java.util.Arrays.equals(small, store.readIconBytes("own2")))
        val icons = store.iconFile("shared").parentFile!!
        assertEquals("no temporary file is left: ${icons.listFiles()?.map { it.name }}", 3, icons.listFiles()?.size)
    }
}
