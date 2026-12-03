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
    fun `a damaged catalog cache reads as absent`() {
        val (store, _) = newStore()
        val root = File(tmp.root, "epiccoach")
        assertTrue(root.mkdirs())
        File(root, "bootstrap.json").writeText("{not json")

        assertNull(store.loadBootstrapCache())
    }
}
