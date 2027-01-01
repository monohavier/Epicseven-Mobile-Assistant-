package com.aliothmoon.maafw.gearopt.extract

import com.aliothmoon.maafw.gearopt.extract.FakeGearServer.MemorySigners
import com.aliothmoon.maafw.gearopt.extract.FakeGearServer.MemoryStore
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.util.concurrent.CancellationException
import java.util.concurrent.CountDownLatch
import java.util.concurrent.atomic.AtomicInteger

/** v0.3.14: the decode server's protocol as EAB's client speaks it — a challenge and a proof of work, a device registered
 *  with a signed proof, every gear request signed under the registered key. The server here is the tests' own, and it
 *  checks what EAB's server is asked to check. The real server is never contacted. */
class GearApiTest {
    private lateinit var server: FakeGearServer

    @Before
    fun start() { server = FakeGearServer() }

    @After
    fun stop() {
        assertNull(server.failure?.message, server.failure)
        server.close()
    }

    private class Rig(val store: MemoryStore = MemoryStore(), val signers: MemorySigners = MemorySigners()) {
        val device: GearDevice get() = GearDevice(GearApi(baseUrl), store, signers, random = { ByteArray(16) { (it + 1).toByte() } })
        var baseUrl: String = ""
    }

    private fun rig() = Rig().also { it.baseUrl = server.baseUrl }

    @Test
    fun aDeviceRegistersWithAProofOfWorkAndASignedProof() {
        val rig = rig()
        val statuses = ArrayList<String>()
        val device = GearDevice(GearApi(server.baseUrl), rig.store, rig.signers, random = { ByteArray(16) { (it + 1).toByte() } }, onStatus = { statuses += it })
        val ready = device.ensureRegistered()
        assertEquals("eab-" + "b".repeat(32), ready.registration.device)
        assertEquals("EAB-gear-" + "0102030405060708090a0b0c0d0e0f10", ready.registration.keyAlias)
        assertEquals(java.util.Base64.getEncoder().encodeToString(ready.signer.publicDer), ready.registration.publicKey)
        assertEquals(listOf("/v1/challenge", "/v1/register"), server.requests.map { it.path })
        assertEquals(listOf("registering"), statuses)

        val challenge = server.requests.elementAt(0)
        assertEquals("GET", challenge.method)
        assertEquals(0, challenge.body.size)
        assertNull(challenge.headers["authorization"])
        val register = server.requests.elementAt(1)
        assertEquals("POST", register.method)
        assertEquals("application/json", register.headers["content-type"])
        assertNull("registration is not signed", register.headers["signature-input"])
        // the body is EAB's encoder's: keys sorted, no space — and carries the challenge's token
        val text = register.body.decodeToString()
        assertTrue(text, text.startsWith("{\"nonce\":\"") && text.endsWith("\"token\":\"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\"}"))
        assertEquals(setOf("nonce", "proof", "public_key", "token"), Json.parseToJsonElement(text).jsonObject.keys)
        assertFalse(text.contains(" ") || text.contains("\n"))
        assertArrayEquals(server.registeredKeys.single(), ready.signer.publicDer)
        assertEquals(rig.store.saved, ready.registration)
    }

    @Test
    fun aRegisteredDeviceIsRememberedWithoutTheNetwork() {
        val rig = rig()
        val first = rig.device.ensureRegistered()
        val second = rig.device.ensureRegistered()
        assertEquals(first.registration, second.registration)
        assertEquals(2, server.requests.size)
        // a registration whose key is gone is worth nothing: the device registers again
        rig.signers.keys.clear()
        assertEquals("eab-" + "b".repeat(32), rig.device.ensureRegistered().registration.device)
        assertEquals(4, server.requests.size)
        assertEquals(2, server.registeredKeys.size)
    }

    @Test
    fun aRegistrationThatDoesNotMatchItsKeyIsNotTrusted() {
        val rig = rig()
        val saved = rig.device.ensureRegistered().registration
        // a registration of the wrong shape is not trusted, whatever key is under its alias
        for (bad in listOf(saved.copy(device = "eab-short"), saved.copy(device = saved.device.uppercase()),
            saved.copy(keyAlias = "other"), saved.copy(keyAlias = "eab-gear-" + saved.keyAlias.drop(9)), saved.copy(publicKey = ""))) {
            rig.store.saved = bad
            assertNull(bad.toString(), rig.device.registered())
        }
        rig.store.saved = saved
        assertEquals(saved, rig.device.registered()!!.registration)
        // another key under the alias: the saved public key no longer describes it
        rig.signers.keys[saved.keyAlias] = InMemoryGearSigner.make()
        assertNull(rig.device.registered())
    }

    @Test
    fun theGearRequestCarriesTheSignedBodyAndComesBackDecoded() {
        server.decoded = FakeGearServer.Decoded(
            units = listOf(listOf(buildJsonObject { put("code", "c1144"); put("id", 12) })),
            data = listOf(buildJsonObject { put("code", "e1j6w"); put("storage", false) }),
        )
        val rig = rig()
        val ready = rig.device.ensureRegistered()
        val body = "EAB1".toByteArray() + byteArrayOf(2) + byteArrayOf(0, 1, 0x00, 0x40) + ByteArray(65536) { 7 }
        val reply = rig.device.postGear(body)
        assertEquals(200, reply.status)
        val seen = server.requests.single { it.path == "/v1/gear" }
        assertEquals("POST", seen.method)
        assertArrayEquals(body, seen.body)
        assertEquals(ready.registration.device, seen.headers["x-eab-device"])
        assertEquals("application/octet-stream", seen.headers["content-type"])
        assertTrue(seen.headers["content-digest"]!!.startsWith("sha-256=:"))
        assertTrue(seen.headers["signature-input"]!!.startsWith("""eab=("@method" "@path" "content-digest");created="""))
        assertTrue(Rfc9421.verifies(seen.headers, "POST", "/v1/gear", body, ready.signer.publicDer))
        val decoded = GearBlocks.parseExportResponse(reply.status, reply.headers, reply.body, 2)
        assertEquals("SUCCESS", decoded.status)
        assertFalse(decoded.storageIncluded)
        assertEquals("c1144", (decoded.units[0][0]["code"] as JsonPrimitive).jsonPrimitive.content)
        assertEquals(1, decoded.data.size)
        assertEquals(0, decoded.exclusive.size)
    }

    @Test
    fun whatTheChallengeRefusesBecomesEabsCodes() {
        fun refusal(prepare: () -> Unit): Pair<String, Rig> {
            server.challengeStatus = 200; server.challengeBody = null; server.registerStatus = 200; server.registerBody = null
            prepare()
            val rig = rig()
            val code = try { rig.device.ensureRegistered(); "registered" } catch (e: GearApiException) { e.code }
            return code to rig
        }
        fun json(vararg pairs: Pair<String, String>) = JsonObject(pairs.associate { it.first to JsonPrimitive(it.second) }).toString()
        val cases = listOf<Pair<String, () -> Unit>>(
            "limit" to { server.challengeStatus = 429 },
            "server" to { server.challengeStatus = 500 },
            "server" to { server.challengeStatus = 302 },                                   // a redirect is not followed
            "server" to { server.challengeStatus = 204 },
            "server" to { server.challengeBody = "not json" },
            "server" to { server.challengeBody = json("token" to "t", "seed" to "s") },     // no difficulty
            "setup" to { server.challengeBody = json("token" to "t", "seed" to "s", "difficulty" to "many") },   // not a number: the solver refuses it
            "server" to { server.challengeBody = "x".repeat(5000) },                        // larger than 4 KB
            "setup" to { server.challengeBody = json("token" to "t", "seed" to "s", "difficulty" to "29") },
            "setup" to { server.challengeBody = json("token" to "t", "seed" to "씨드", "difficulty" to "4") },
        )
        for ((expected, prepare) in cases) {
            server.requests.clear()
            val (code, rig) = refusal(prepare)
            assertEquals(prepare.toString(), expected, code)
            assertTrue(rig.signers.keys.isEmpty())                                          // nothing was made to throw away
        }
    }

    @Test
    fun whatTheRegistrationRefusesBecomesEabsCodesAndTheKeyIsThrownAway() {
        fun refusal(prepare: () -> Unit): Pair<String, Rig> {
            server.challengeStatus = 200; server.challengeBody = null; server.registerStatus = 200; server.registerBody = null
            prepare()
            val rig = rig()
            val code = try { rig.device.ensureRegistered(); "registered" } catch (e: GearApiException) { e.code }
            return code to rig
        }
        val cases = listOf<Pair<String, () -> Unit>>(
            "register_limit" to { server.registerStatus = 503 },
            "limit" to { server.registerStatus = 429 },
            "setup" to { server.registerStatus = 403 },
            "server" to { server.registerStatus = 500 },
            "server" to { server.registerStatus = 302 },
            "server" to { server.registerBody = "not json" },
            "server" to { server.registerBody = """{"status":"active"}""" },
            "server" to { server.registerBody = """{"device":"not-a-device"}""" },
            "server" to { server.registerBody = "x".repeat(5000) },
        )
        for ((expected, prepare) in cases) {
            server.requests.clear()
            val (code, rig) = refusal(prepare)
            assertEquals(prepare.toString(), expected, code)
            assertTrue(rig.signers.keys.isEmpty())                                          // the key made for nothing is deleted
            assertNull(rig.store.saved)
        }
    }

    @Test
    fun aServerThatCannotBeReachedIsTheServer() {
        server.close()
        val rig = rig()
        assertEquals("server", assertThrows(GearApiException::class.java) { rig.device.ensureRegistered() }.code)
        assertEquals("server", assertThrows(GearApiException::class.java) { GearApi(server.baseUrl).fetchCatalog(null) }.code)
        assertTrue(rig.signers.keys.isEmpty())
        server = FakeGearServer()                                                           // for @After
    }

    @Test
    fun cancellingAsksNothing() {
        val rig = rig()
        assertThrows(CancellationException::class.java) { rig.device.ensureRegistered { true } }
        assertTrue(server.requests.isEmpty())
        assertTrue(rig.signers.keys.isEmpty())
    }

    @Test
    fun resetRemovesTheKeyAndTheRegistration() {
        val rig = rig()
        assertFalse(rig.device.reset())                                                    // nothing to remove yet
        rig.device.ensureRegistered()
        assertTrue(rig.device.reset())
        assertNull(rig.store.saved)
        assertTrue(rig.signers.keys.isEmpty())
        assertFalse(rig.device.reset())
        assertEquals(1, server.registeredKeys.size)
        rig.device.ensureRegistered()                                                       // and a new device is made next time
        assertEquals(2, server.registeredKeys.size)
    }

    @Test
    fun theCatalogComesBackWithItsEtag() {
        server.catalog = """{"schema_version":1,"heroes":{},"gear":{},"sets":{}}"""
        val api = GearApi(server.baseUrl)
        val first = api.fetchCatalog(null)
        assertEquals(200, first.status)
        assertEquals("\"v1\"", first.etag)
        assertEquals(server.catalog, first.raw!!.decodeToString())
        assertNull(server.requests.single { it.path == "/v1/catalog" }.headers["if-none-match"])
        val again = api.fetchCatalog("\"v1\"")
        assertEquals(304, again.status)
        assertEquals("\"v1\"", again.etag)
        assertNull(again.raw)
        assertEquals("\"v1\"", server.requests.last().headers["if-none-match"])
    }

    @Test
    fun answersTooLargeAreRefused() {
        val rig = rig()
        server.gearBody = " ".repeat(8388609)
        rig.device.ensureRegistered()
        assertEquals("server", assertThrows(GearApiException::class.java) { rig.device.postGear("EAB1".toByteArray()) }.code)
        server.catalog = " ".repeat(2 * 1024 * 1024 + 1)
        assertEquals("server", assertThrows(GearApiException::class.java) { GearApi(server.baseUrl).fetchCatalog(null) }.code)
    }

    @Test
    fun postingStopsWhenCancelledBeforeSending() {
        val rig = rig()
        rig.device.ensureRegistered()
        assertThrows(CancellationException::class.java) { rig.device.postGear("EAB1".toByteArray()) { true } }
        assertEquals(2, server.requests.size)
    }

    /** v0.3.16. A request whose course was cancelled while the server thinks is not waited for: the blocked read is
     *  ended at once from beside and said as the server's failure — and the one who ended it does not stay behind. */
    @Test
    fun aRequestWhoseCourseWasGivenUpIsEndedAtOnce() {
        val gate = CountDownLatch(1)
        server.holdChallenge = gate
        try {
            val began = System.nanoTime()
            val failed = assertThrows(GearApiException::class.java) { GearApi(server.baseUrl).challenge { System.nanoTime() - began > 300_000_000L } }
            assertEquals("server", failed.code)
            assertTrue("the request lasted ${(System.nanoTime() - began) / 1_000_000} ms", System.nanoTime() - began < 4_000_000_000L)
            Thread.sleep(300)
            assertEquals("a watcher stayed behind", 0, watchers())
        } finally {
            gate.countDown()
        }
    }

    /** v0.3.16. A request whose course goes on is answered as before, and its watcher leaves with it. */
    @Test
    fun aRequestWhoseCourseGoesOnIsAnsweredAndItsWatcherLeaves() {
        assertEquals(304, GearApi(server.baseUrl).fetchCatalog(null) { false }.status)
        Thread.sleep(300)
        assertEquals("a watcher stayed behind", 0, watchers())
    }

    /** v0.3.16 (검토 I1). The drop is not one call: taken before the connection exists it is for nothing, so the watcher
     *  keeps dropping while the course stays given up — and stops for good once it is stopped. */
    @Test
    fun aWatcherKeepsDroppingWhileTheCourseIsGivenUp() {
        val drops = AtomicInteger()
        val watcher = RequestWatcher({ true }) { drops.incrementAndGet() }
        try {
            Thread.sleep(450)
            assertTrue("dropped ${drops.get()} times", drops.get() >= 3)
        } finally {
            watcher.stop()
        }
        Thread.sleep(300)
        val after = drops.get()
        Thread.sleep(250)
        assertEquals("it dropped again after being stopped", after, drops.get())
    }

    private fun watchers() = Thread.getAllStackTraces().keys.count { it.name == "gear-http-abandon" }

    @Test
    fun onlyHttpsOrTheLoopbackIsSpokenTo() {
        assertEquals("https://gear.dpadpa.com", GearApi.checkedBaseUrl("https://gear.dpadpa.com"))
        assertEquals("https://gear.dpadpa.com", GearApi.checkedBaseUrl("https://gear.dpadpa.com/"))
        assertEquals("http://127.0.0.1:19443", GearApi.checkedBaseUrl("http://127.0.0.1:19443"))
        assertEquals("http://localhost", GearApi.checkedBaseUrl("http://localhost:80"))
        assertEquals("https://gear.dpadpa.com:8443", GearApi.checkedBaseUrl("HTTPS://Gear.Dpadpa.Com:8443"))
        assertEquals("http://127.0.0.1", GearApi.checkedBaseUrl("http://127.0.0.1"))
        for (bad in listOf("http://gear.dpadpa.com", "ftp://gear.dpadpa.com", "https://gear.dpadpa.com/prefix", "https://gear.dpadpa.com?x=1",
            "https://gear.dpadpa.com#x", "", "https://", "gear.dpadpa.com", "http://127.0.0.1.evil.com", "http://localhost.evil.com",
            "https://user@gear.dpadpa.com", "http://[::1]:8080", "https://gear.dpadpa.com//"))
            assertThrows(bad, IllegalArgumentException::class.java) { GearApi.checkedBaseUrl(bad) }
        assertEquals("https://gear.dpadpa.com", GearApi.checkedBaseUrl(GearApi.DEFAULT_BASE_URL))
    }
}
