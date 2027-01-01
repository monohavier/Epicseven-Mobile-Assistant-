package com.aliothmoon.maafw.gearopt.extract

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.io.File
import java.nio.file.Files

/** v0.3.14: how an item code becomes a slot and a level — the server's overlay, the static tables, the fourteen code
 *  families, and the main stat — and how a hero becomes a name. Expected values are EAB's own test vectors where it
 *  has them, the tables' entries, and the thresholds of its level table read one by one. */
class GearCatalogTest {
    private lateinit var cacheDir: File

    @Before
    fun reset() {
        GearCatalog.setOverlay(null)
        cacheDir = Files.createTempDirectory("gear-catalog").toFile()
    }

    @After
    fun clean() {
        GearCatalog.setOverlay(null)
        cacheDir.deleteRecursively()
    }

    private fun ops(vararg pairs: Pair<String, Double>) =
        JsonArray(pairs.map { JsonArray(listOf(JsonPrimitive(it.first), JsonPrimitive(it.second))) })

    private fun unit(code: String, id: Int? = null) = buildJsonObject { put("code", code); id?.let { put("id", it) } }

    @Test
    fun theTablesAreWhatEabHas() {
        assertEquals(460, GearTables.GEAR.size)
        assertEquals(396, GearTables.HEROES.size)
        assertEquals("Abigail", GearTables.HEROES["c1144"])
        assertEquals("Mercedes", GearTables.HEROES["c0002"])
    }

    @Test
    fun theOverlayAndTheTablesAnswerFirst() {
        assertNull(GearCatalog.resolveGear("ecs99w"))
        GearCatalog.setOverlay(GearCatalog.Overlay(gear = mapOf("ecs99w" to ("weapon" to 91))))
        assertEquals("weapon" to 91, GearCatalog.resolveGear("ecs99w"))
        assertEquals("weapon" to 78, GearCatalog.resolveGear("e1j6w"))             // the table under the overlay
        GearCatalog.setOverlay(null)
        assertEquals("weapon" to 78, GearCatalog.resolveGear("e1j6w"))
        assertEquals("boot" to 88, GearCatalog.resolveGear("eah33b"))
        assertEquals("neck" to 88, GearCatalog.resolveGear("ecs28n"))
        assertEquals("neck" to 78, GearCatalog.resolveGear("ecs1n"))
        assertEquals("ring" to 90, GearCatalog.resolveGear("espb_cd6r2_u"))
        assertEquals("armor" to 71, GearCatalog.resolveGear("eus5a"))
        assertNull(GearCatalog.resolveGear(null))
        assertNull(GearCatalog.resolveGear(""))
        // the table is asked even when a main stat is at hand
        assertEquals("weapon" to 78, GearCatalog.resolveGear("e1j6w", ops("att" to 105.0)))
    }

    @Test
    fun theCodeFamiliesGiveSlotAndLevel() {
        val cases = mapOf(
            "ecb6w_chaos_u" to ("weapon" to 90), "ecb6w_craft_u" to ("weapon" to 90), "ecd6a_chaos" to ("armor" to 85),
            "ecp6h_craft" to ("helm" to 85),
            "edg6r" to ("ring" to 85), "edw6b_u" to ("boot" to 90),
            "ecg5w" to ("weapon" to 70), "ecq5n" to ("neck" to 70),
            "ecb4w_craft" to ("weapon" to 55), "edg4a" to ("armor" to 55),
            "espb_cd6r2_u" to ("ring" to 90), "espb_cd6r" to ("ring" to 85), "espb_cd6r_craft_chaos" to ("ring" to 85),
            "eal85h" to ("helm" to 85), "eal85h_u" to ("helm" to 90),
            "eah35w" to ("weapon" to 88), "ela19b" to ("boot" to 88), "ees7r" to ("ring" to 88), "ewc12n" to ("neck" to 88),
            "eeu1a" to ("armor" to 80), "eeu2h" to ("helm" to 80),
            "evu6b" to ("boot" to 80), "eus5a" to ("armor" to 71), "eus6w" to ("weapon" to 85),
            "etu9b" to ("boot" to 70), "etu10r" to ("ring" to 70),
            "emp12_a" to ("armor" to 88), "ecep_h" to ("helm" to 88), "econfire_3a_s" to ("armor" to 88),
        )
        for ((code, expected) in cases) assertEquals(code, expected, GearCatalog.resolveGear(code))
        // what no family and no table knows is nothing without a main stat
        for (code in listOf("ecs99w", "enew6w", "ecb7w", "ecb6x", "ecb6w_chaos_u2_extra", "eal84h", "eah", "xah33b", "emp_a",
            "etu11b", "econ_fire_3a_s", "econ_fire_a_s", "euu1a", "evx6b", "ecb6w_craft_u2", "edw6b_chaos_craft")) {
            assertNull(code, GearCatalog.resolveGear(code))
        }
        // and with one, only what a slot allows
        for (code in listOf("ecb6x", "ecb6w_chaos_u2_extra", "eah", "xah33b", "econ_fire_a_s")) {
            assertNull(code, GearCatalog.resolveGear(code, ops("att" to 100.0)))
        }
    }

    @Test
    fun theMainStatGivesSlotAndLevelWhenNoFamilyDoes() {
        fun level(code: String, stat: String, base: Double) = GearCatalog.resolveGear(code, ops(stat to base))
        assertEquals("weapon" to 88, level("ecs99w", "att", 103.0))
        assertEquals("neck" to 88, level("ecs28n2", "max_hp_rate", 0.13))          // the code's letter and the main stat alone
        assertEquals("ring" to 90, level("enew6r_u", "att_rate", 0.13))
        assertEquals("helm" to 80, level("eevent7h", "max_hp", 513.0))
        assertEquals("armor" to 70, level("eboss5a", "def", 52.0))
        assertEquals("boot" to 85, level("evu6b2", "speed", 8.0))
        assertNull("a weapon's main stat is attack only", level("enew6w", "speed", 8.0))
        assertNull("a helm's main stat is health only", level("enew6h", "att", 100.0))
        assertNull("the letter of the slot is missing", level("efuture_99x", "att", 95.0))
        assertNull("no main stat at all", GearCatalog.resolveGear("enew6w", JsonArray(emptyList())))
        assertNull(GearCatalog.resolveGear("enew6w", null))
    }

    @Test
    fun theLevelComesFromTheMainStatAndWhetherItIsReforged() {
        fun level(code: String, stat: String, base: Double) = GearCatalog.resolveGear(code, ops(stat to base))!!.second
        // attack
        assertEquals(90, level("ex1w", "att", 105.0)); assertEquals(88, level("ex1w", "att", 104.0)); assertEquals(85, level("ex1w", "att", 100.0))
        assertEquals(80, level("ex1w", "att", 95.0)); assertEquals(75, level("ex1w", "att", 94.0)); assertEquals(75, level("ex1w", "att", 93.0))
        assertEquals(71, level("ex1w", "att", 90.0)); assertEquals(70, level("ex1w", "att", 89.0)); assertEquals(70, level("ex1w", "att", 88.0))
        assertEquals(67, level("ex1w", "att", 86.0)); assertEquals(67, level("ex1w", "att", 85.0)); assertEquals(71, level("ex1w", "att", 84.0))   // round(71.4)
        assertEquals(42, level("ex1w", "att", 50.0)); assertEquals(1, level("ex1w", "att", 0.5))                                            // round(42.5) to even; round(0.425) is 0, at least 1
        // health
        assertEquals(90, level("ex1h", "max_hp", 567.0)); assertEquals(88, level("ex1h", "max_hp", 566.0)); assertEquals(85, level("ex1h", "max_hp", 552.0))
        assertEquals(80, level("ex1h", "max_hp", 539.0)); assertEquals(75, level("ex1h", "max_hp", 512.0)); assertEquals(71, level("ex1h", "max_hp", 498.0))
        assertEquals(70, level("ex1h", "max_hp", 485.0)); assertEquals(67, level("ex1h", "max_hp", 471.0)); assertEquals(72, level("ex1h", "max_hp", 458.0))  // round(72.13)
        // defense: 62 and above is 90 only when reforged
        assertEquals(90, level("ex1a_u", "def", 62.0)); assertEquals(88, level("ex1a", "def", 62.0)); assertEquals(85, level("ex1a", "def", 61.0))
        assertEquals(80, level("ex1a", "def", 59.0)); assertEquals(75, level("ex1a", "def", 56.0)); assertEquals(70, level("ex1a", "def", 54.0))
        assertEquals(72, level("ex1a", "def", 51.0))                                                                             // round(72.25)
        // percents: 0.125 and above is 90 only when reforged
        for (stat in listOf("att_rate", "def_rate", "max_hp_rate", "acc", "res")) {
            assertEquals("$stat at 0.125", 88, level("ex1r", stat, 0.125))
            assertEquals("$stat at 0.124", 85, level("ex1r", stat, 0.124)); assertEquals("$stat at 0.115", 85, level("ex1r", stat, 0.115))
            assertEquals("$stat at 0.114", 71, level("ex1r", stat, 0.114)); assertEquals("$stat at 0.105", 71, level("ex1r", stat, 0.105))
            assertEquals("$stat at 0.104", 70, level("ex1r", stat, 0.104)); assertEquals("$stat at 0.095", 70, level("ex1r", stat, 0.095))
            assertEquals("$stat at 0.094", 57, level("ex1r", stat, 0.094)); assertEquals("$stat at 0.085", 57, level("ex1r", stat, 0.085))
            assertEquals("$stat below", 55, level("ex1r", stat, 0.01))
        }
        assertEquals(90, level("ex1r_u", "att_rate", 0.125))
        assertEquals(90, level("ex1n_u", "cri", 0.115)); assertEquals(88, level("ex1n", "cri", 0.115)); assertEquals(85, level("ex1n", "cri", 0.105))
        assertEquals(78, level("ex1n", "cri", 0.095)); assertEquals(70, level("ex1n", "cri", 0.05))
        assertEquals(90, level("ex1n_u", "cri_dmg", 0.135)); assertEquals(88, level("ex1n", "cri_dmg", 0.135)); assertEquals(85, level("ex1n", "cri_dmg", 0.125))
        assertEquals(78, level("ex1n", "cri_dmg", 0.115)); assertEquals(70, level("ex1n", "cri_dmg", 0.05))
        assertEquals(90, level("ex1b_u", "speed", 9.0)); assertEquals(88, level("ex1b", "speed", 9.0)); assertEquals(85, level("ex1b", "speed", 8.0))
        assertEquals(70, level("ex1b", "speed", 7.0)); assertEquals(55, level("ex1b", "speed", 5.0))
    }

    @Test
    fun theSlotIsReadFromTheCodeWithItsSuffixesTakenOff() {
        fun slot(code: String, stat: String = "att") = GearCatalog.resolveGear(code, ops(stat to 100.0))?.first
        assertEquals("weapon", slot("ex6w")); assertEquals("weapon", slot("ex6w_craft")); assertEquals("weapon", slot("ex6w_chaos_u"))
        assertEquals("weapon", slot("ex6w_u2")); assertEquals("weapon", slot("e6w"))
        assertNull(slot("exw")); assertNull(slot("exw_extra")); assertNull(slot("ex6wx")); assertNull(slot("ex6w_extra"))
        assertNull(slot("xx6w")); assertNull(slot("6w")); assertNull(slot("ea")); assertNull(slot("e"))
        assertEquals("helm", slot("ex6h3", "max_hp")); assertEquals("armor", slot("ex6a", "def")); assertEquals("neck", slot("ex6n", "max_hp"))
        assertEquals("ring", slot("ex6r2")); assertEquals("boot", slot("ex6b", "speed"))
        assertEquals("armor", slot("econ_blood_3a_s", "def"))                                     // the constellation's own ending
        assertNull(slot("econ_blood_3a_x", "def"))
    }

    @Test
    fun theMainStatMustBeANumberAndAllowedOnTheSlot() {
        fun level(code: String, vararg op: JsonArray) = GearCatalog.resolveGear(code, JsonArray(op.toList()))
        assertNull(level("ex1w", JsonArray(listOf(JsonPrimitive("att"), JsonPrimitive("100")))))       // a number in quotes is not a number
        val flagged = JsonArray(listOf(JsonPrimitive("att"), JsonPrimitive(100.0), JsonPrimitive("c")))
        assertEquals("weapon" to 85, level("ex1w", flagged))                                          // flags after the value are fine
        assertNull(level("ex1w", JsonArray(listOf(JsonPrimitive("att")))))
        assertNull(level("ex1w", JsonArray(listOf(JsonPrimitive("att"), JsonPrimitive(-1.0)))))
        val infinity = Json.parseToJsonElement("""[["att", 1e999]]""") as JsonArray
        assertNull(GearCatalog.resolveGear("ex1w", infinity))
        assertNull(level("ex1w", JsonArray(listOf(JsonPrimitive("def"), JsonPrimitive(60.0)))))        // defense is not a weapon's main stat
    }

    @Test
    fun aHeroIsNamedFromTheOverlayTheTablesOrItsOwnCode() {
        GearCatalog.setOverlay(GearCatalog.Overlay(heroes = mapOf("c1001" to GearCatalog.HeroName("Rasacle", "라스"))))
        assertEquals("Rasacle", GearCatalog.resolveHeroName(unit("c1001"), emptySet()))
        assertEquals("Mercedes", GearCatalog.resolveHeroName(unit("c0002"), emptySet()))
        assertEquals("c4242", GearCatalog.resolveHeroName(unit("c4242"), emptySet()))              // a code that starts with c is taken as is
        assertEquals("s0001", GearCatalog.resolveHeroName(unit("s0001", 5), setOf("5")))           // or when it wears something
        assertNull(GearCatalog.resolveHeroName(unit("s0001"), emptySet()))                          // a guardian, unequipped
        assertNull(GearCatalog.resolveHeroName(unit("x1"), emptySet()))
        assertNull(GearCatalog.resolveHeroName(unit(""), emptySet()))
        assertNull(GearCatalog.resolveHeroName(buildJsonObject { put("code", 7) }, emptySet()))
        assertFalse(GearCatalog.isGuardianUnit(unit("c4242"), emptySet()))
        assertTrue(GearCatalog.isGuardianUnit(unit("s0001"), emptySet()))
        assertFalse(GearCatalog.isGuardianUnit(unit("s0001", 9), setOf("9")))
        assertFalse(GearCatalog.isGuardianUnit(unit("s0002", 9), setOf("9")))
        GearCatalog.setOverlay(GearCatalog.Overlay(heroes = mapOf("s0003" to GearCatalog.HeroName("Named", null))))
        assertFalse(GearCatalog.isGuardianUnit(unit("s0003"), emptySet()))
    }

    @Test
    fun theSetsAreTheFribbelsNamesAndTheOverlayAddsYours() {
        assertEquals("SpeedSet", GearCatalog.activeSets()["set_speed"])
        assertEquals("ReversalSet", GearCatalog.activeSets()["set_revenant"])
        assertEquals("DefenseSet", GearCatalog.activeSets()["set_def"])
        assertEquals(24, GearCatalog.activeSets().size)
        GearCatalog.setOverlay(GearCatalog.Overlay(sets = mapOf("set_new_thing" to GearCatalog.SetName("NewThingSet", "새것"))))
        assertEquals("NewThingSet", GearCatalog.activeSets()["set_new_thing"])
        assertEquals(25, GearCatalog.activeSets().size)
        assertEquals(listOf("Normal", "Good", "Rare", "Heroic", "Epic"), GearCatalog.RANKS)
        assertEquals("Boots", GearCatalog.SLOTS["boot"])
        assertEquals("AttackPercent", GearCatalog.STATS["att_rate"])
        assertEquals("DualAttackChancePercent", GearCatalog.STATS["coop"])
    }

    @Test
    fun aCatalogIsTakenOnlyInItsWholeShape() {
        val good = Json.parseToJsonElement("""{"schema_version":1,"heroes":{"c1001":{"en":"Ras","ko":"라스"},"bad":{"en":"x"},"c12":{"en":"short"},
            "c1234":{"en":"  "},"c12345":{"en":"Trimmed","ko":"  다듬 "},"c1234567":{"en":"too long"},"c123":{"en":"three digits"},"c123456":{"en":"Six"}},"gear":{"e1j6w":["weapon",78],"x":["boot",101],"y":["boot","9"],"z":"weapon","":["boot",9],"w":["boot",100]},
            "sets":{"set_speed":{"en":"SpeedSet","ko":"속도"},"set_Bad":{"en":"XSet","ko":"나쁨"},"set_ok":{"en":"NoSuffix","ko":"x"},"set_ok2":{"en":"EndsSet","ko":"  "}}}""") as JsonObject
        val overlay = GearCatalog.validateCatalog(good)!!
        assertEquals(mapOf("c1001" to GearCatalog.HeroName("Ras", "라스"), "c12345" to GearCatalog.HeroName("Trimmed", "다듬"),
            "c123456" to GearCatalog.HeroName("Six", null)), overlay.heroes)
        assertEquals(mapOf("e1j6w" to ("weapon" to 78), "w" to ("boot" to 100)), overlay.gear)
        assertEquals(mapOf("set_speed" to GearCatalog.SetName("SpeedSet", "속도")), overlay.sets)
        for (bad in listOf(
            """{"schema_version":2,"heroes":{"c1001":{"en":"Ras"}}}""", """{"schema_version":"1","heroes":{"c1001":{"en":"Ras"}}}""",
            """{"heroes":{"c1001":{"en":"Ras"}}}""", """{"schema_version":1}""", """{"schema_version":1,"heroes":[]}""",
            """{"schema_version":1,"heroes":[1]}""", """{"schema_version":1,"heroes":{"c1001":{"en":"Ras"}},"gear":[]}""",
            """{"schema_version":1,"heroes":{"c1001":{"en":"Ras"}},"sets":[]}""", """[]""", """{"schema_version":1,"heroes":{},"gear":{},"sets":{}}""", """{"schema_version":1,"gear":{"e1j6w":["weapon",78]}}""",
            """{"schema_version":1,"sets":{"set_speed":{"en":"SpeedSet","ko":"속도"}}}""", """{"schema_version":1.5,"heroes":{"c1001":{"en":"Ras"}}}""")) {
            assertNull(bad, GearCatalog.validateCatalog(Json.parseToJsonElement(bad)))
        }
        assertNull(GearCatalog.validateCatalog(null))
        assertEquals(mapOf("c1001" to GearCatalog.HeroName("Ras", null)), GearCatalog.validateCatalog(Json.parseToJsonElement("""{"schema_version":1.0,"heroes":{"c1001":{"en":"Ras"}}}"""))!!.heroes)
        // heroes are a must in the document, the other two may be absent
        val noGear = Json.parseToJsonElement("""{"schema_version":1,"heroes":{"c1001":{"en":"Ras"}}}""")
        val overlayOf = GearCatalog.validateCatalog(noGear)!!
        assertEquals(mapOf("c1001" to GearCatalog.HeroName("Ras", null)), overlayOf.heroes)
        assertEquals(0, overlayOf.gear.size)
        assertEquals(0, overlayOf.sets.size)
    }

    @Test
    fun aCatalogAnswerIsKeptWithItsEtagAndAskedAgainWithIt() {
        val cache = File(cacheDir, "catalog-cache.json")
        assertNull(GearCatalog.readCache(cache).first)
        assertNull(GearCatalog.readCache(cache).second)
        val catalog = Json.parseToJsonElement("""{"schema_version":1,"heroes":{"c1001":{"en":"Ras"}}}""")
        GearCatalog.writeCache(cache, "\"abc\"", catalog)
        assertEquals("\"abc\"" to GearCatalog.Overlay(heroes = mapOf("c1001" to GearCatalog.HeroName("Ras", null))), GearCatalog.readCache(cache))
        val text = cache.readText()
        assertEquals("\"abc\"", ((Json.parseToJsonElement(text) as JsonObject)["etag"] as JsonPrimitive).content)
        assertFalse("compact, as EAB writes it: $text", text.contains(": ") || text.contains(", "))
        // a broken or foreign cache is nothing
        for (bad in listOf("not json", "[1]", "", "{\"catalog\": 5}")) {
            cache.writeText(bad)
            assertNull(bad, GearCatalog.readCache(cache).second)
        }
        cache.writeText("""{"etag":5,"catalog":{"schema_version":1,"heroes":{"c1001":{"en":"Ras"}}}}""")
        assertNull(GearCatalog.readCache(cache).first)
        assertEquals("Ras", GearCatalog.readCache(cache).second!!.heroes["c1001"]!!.en)
        assertEquals(1, cacheDir.listFiles()!!.size)                                              // no temp file left behind
    }

    @Test
    fun theCatalogIsRefreshedBestEffortAndNeverRaises() {
        val cache = File(cacheDir, "catalog-cache.json")
        val first = """{"schema_version":1,"heroes":{"c1001":{"en":"Ras"}}}"""
        // 200: kept, used
        var asked: String? = "unset"
        assertTrue(GearCatalog.refresh({ etag -> asked = etag; CatalogFetch(200, "\"v1\"", first.toByteArray()) }, cache))
        assertNull(asked)
        assertEquals("Ras", GearCatalog.overlay.heroes["c1001"]!!.en)
        assertEquals("\"v1\"", GearCatalog.readCache(cache).first)
        // 304: the kept one stays in use
        assertTrue(GearCatalog.refresh({ etag -> asked = etag; CatalogFetch(304, "\"v1\"", null) }, cache))
        assertEquals("\"v1\"", asked)
        assertEquals("Ras", GearCatalog.overlay.heroes["c1001"]!!.en)
        // 200 with a catalog that is not one: the kept one is used, nothing written
        assertFalse(GearCatalog.refresh({ CatalogFetch(200, "\"v2\"", """{"schema_version":9}""".toByteArray()) }, cache))
        assertEquals("Ras", GearCatalog.overlay.heroes["c1001"]!!.en)
        assertEquals("\"v1\"", GearCatalog.readCache(cache).first)
        // 500, a broken answer, an empty answer, an exception: nothing raises, the kept one stays
        for (bad in listOf(CatalogFetch(500, null, "{}".toByteArray()), CatalogFetch(200, null, "not json".toByteArray()),
            CatalogFetch(200, "\"v3\"", ByteArray(0)), CatalogFetch(200, null, " ".repeat(10).toByteArray()))) {
            assertFalse(GearCatalog.refresh({ bad }, cache))
            assertEquals("Ras", GearCatalog.overlay.heroes["c1001"]!!.en)
        }
        assertFalse(GearCatalog.refresh({ throw GearApiException("server") }, cache))
        assertEquals("Ras", GearCatalog.overlay.heroes["c1001"]!!.en)
        assertEquals("\"v1\"", GearCatalog.readCache(cache).first)
        // nothing kept and nothing answered: empty, not an error
        GearCatalog.setOverlay(null)
        cache.delete()
        assertFalse(GearCatalog.refresh({ CatalogFetch(304, null, null) }, cache))
        assertEquals(GearCatalog.Overlay.EMPTY, GearCatalog.overlay)
        // a new one replaces the old
        assertTrue(GearCatalog.refresh({ CatalogFetch(200, "\"v9\"", """{"schema_version":1,"heroes":{"c0002":{"en":"Benz"}}}""".toByteArray()) }, cache))
        assertEquals("Benz", GearCatalog.overlay.heroes["c0002"]!!.en)
        assertEquals("\"v9\"", GearCatalog.readCache(cache).first)
        // without a cache file the catalog is still used
        assertTrue(GearCatalog.refresh({ CatalogFetch(200, "\"v10\"", first.toByteArray()) }, null))
        assertEquals("Ras", GearCatalog.overlay.heroes["c1001"]!!.en)
    }
}
