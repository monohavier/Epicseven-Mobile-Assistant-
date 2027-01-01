package com.aliothmoon.maafw.gearopt.extract

import com.aliothmoon.maafw.gearopt.FribbelsFormat
import com.aliothmoon.maafw.gearopt.wearerOf
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

/** v0.3.14: the decode server's answer as a file for the box — EAB's own example first, then every rule of its
 *  conversion added up by hand: the +15 main, the enhance from the option count, substats merged by kind, what is left
 *  out and why, and the heroes that are kept. */
class GearExportFormatTest {
    @Before
    fun reset() { GearCatalog.setOverlay(null) }

    @After
    fun clean() { GearCatalog.setOverlay(null) }

    private fun json(text: String): JsonObject = Json.parseToJsonElement(text).jsonObject

    private fun doc(units: String, data: String, storage: Boolean = false) = GearDecoded(
        "SUCCESS", listOf(Json.parseToJsonElement(units).jsonArray.map { it.jsonObject }),
        Json.parseToJsonElement(data).jsonArray.map { it.jsonObject }, emptyList(), storage,
    )

    private fun JsonObject.text(key: String) = (this[key] as JsonPrimitive?)?.takeUnless { it.isString.not() }?.content
    private fun JsonObject.num(key: String) = (this[key] as JsonPrimitive).jsonPrimitive.content.toDouble()

    @Test
    fun eabsOwnExampleComesOutAsEabWritesIt() {
        val export = GearExportFormat.export(doc(
            """[{"code":"c1144","id":12,"g":5,"z":3}]""",
            """[{"code":"e1j6w","id":7,"g":5,"f":"set_speed","p":12,"op":[["att",95],["att_rate",0.08],["att_rate",0.04]]}]""",
        ))
        val hero = export["heroes"]!!.jsonArray.single().jsonObject
        assertEquals("Abigail", hero.text("name"))
        assertEquals("c1144", hero.text("code"))
        assertEquals("12", hero["id"]!!.jsonPrimitive.content)
        assertEquals(listOf("id", "code", "name", "g", "z", "stars", "awaken"), hero.keys.toList())
        assertEquals(5, hero["g"]!!.jsonPrimitive.int)
        assertEquals(3, hero["z"]!!.jsonPrimitive.int)
        assertEquals(5, hero["stars"]!!.jsonPrimitive.int)
        assertEquals(3, hero["awaken"]!!.jsonPrimitive.int)

        val gear = export["items"]!!.jsonArray.single().jsonObject
        assertEquals(setOf("code", "id", "g", "f", "op", "p", "storage", "name", "type", "gear", "level", "rank", "set", "enhance",
            "mainStatValue", "main", "substats", "ingameId", "ingameEquippedId"), gear.keys)
        assertEquals("e1j6w", gear.text("code"))
        assertEquals("7", gear["id"]!!.jsonPrimitive.content)
        assertEquals(5, gear["g"]!!.jsonPrimitive.int)
        assertEquals("set_speed", gear.text("f"))
        assertEquals(Json.parseToJsonElement("""[["att",95],["att_rate",0.08],["att_rate",0.04]]"""), gear["op"])   // as it came
        assertEquals(false, gear["storage"]!!.jsonPrimitive.booleanOrNull)
        assertEquals("Unknown", gear.text("name"))
        assertEquals("weapon", gear.text("type"))
        assertEquals("Weapon", gear.text("gear"))
        assertEquals(78, gear["level"]!!.jsonPrimitive.int)
        assertEquals("Epic", gear.text("rank"))
        assertEquals("SpeedSet", gear.text("set"))
        assertEquals(0, gear["enhance"]!!.jsonPrimitive.int)                                    // min(15, max(0, 3 − 5) × 3)
        assertEquals(475.0, gear.num("mainStatValue"), 0.0)                                      // the +15 projection: 95 × 5
        val main = gear["main"]!!.jsonObject
        assertEquals("Attack", main.text("type"))
        assertEquals(475.0, main.num("value"), 0.0)
        val sub = gear["substats"]!!.jsonArray.single().jsonObject
        assertEquals("AttackPercent", sub.text("type"))
        assertEquals(12.0, sub.num("value"), 0.0)                                                // 8.0 + 4.0, a tenth each
        assertEquals(2, sub["rolls"]!!.jsonPrimitive.int)
        assertNull(sub["modified"])
        assertEquals("7", gear["ingameId"]!!.jsonPrimitive.content)
        assertEquals("12", gear.text("ingameEquippedId"))
    }

    @Test
    fun theEnhanceComesFromTheOptionCountAndTheGrade() {
        fun enhance(grade: Int, options: Int): Int {
            val ops = (0 until options).joinToString(",") { """["att",${10 + it}]""" }
            val export = GearExportFormat.export(doc("""[{"code":"c1144","id":1}]""", """[{"code":"e1j6w","id":2,"g":$grade,"f":"set_speed","op":[$ops]}]"""))
            return export["items"]!!.jsonArray.single().jsonObject["enhance"]!!.jsonPrimitive.int
        }
        assertEquals(0, enhance(1, 1)); assertEquals(9, enhance(2, 5)); assertEquals(0, enhance(5, 5)); assertEquals(0, enhance(5, 4))
        assertEquals(12, enhance(3, 7)); assertEquals(15, enhance(1, 8)); assertEquals(15, enhance(4, 9))
    }

    @Test
    fun theMainIsTheFirstOptionAtFiveTimesItsValueRoundedAsAPercent() {
        fun main(code: String, stat: String, base: Double): Pair<Double, Double> {
            val export = GearExportFormat.export(doc("""[{"code":"c1144","id":1}]""", """[{"code":"$code","id":2,"g":5,"f":"set_speed","op":[["$stat",$base]]}]"""))
            val gear = export["items"]!!.jsonArray.single().jsonObject
            return gear.num("mainStatValue") to gear["main"]!!.jsonObject.num("value")
        }
        assertEquals(500.0 to 500.0, main("e1j6w", "att", 100.0))
        assertEquals(2500.0 to 2500.0, main("eah33b", "max_hp", 500.0))
        val tenths = main("ecs28n", "max_hp_rate", 0.08)                                      // floor(400 + 0.5) / 10
        assertEquals(0.4, tenths.first, 1e-12); assertEquals(40.0, tenths.second, 1e-12)
        val half = main("ecs28n", "att_rate", 0.1)
        assertEquals(0.5, half.first, 1e-12); assertEquals(50.0, half.second, 1e-12)
        val sixth = main("ecs28n", "cri_dmg", 0.12)                                              // floor(600.0000000000005 + 0.5) / 10
        assertEquals(0.6, sixth.first, 1e-12); assertEquals(60.0, sixth.second, 1e-12)
    }

    @Test
    fun substatsAreMergedByKindWithRollsAndModifications() {
        fun subs(vararg ops: String): List<JsonObject> {
            val export = GearExportFormat.export(doc("""[{"code":"c1144","id":1}]""",
                """[{"code":"e1j6w","id":2,"g":1,"f":"set_speed","op":[["att",100],${ops.joinToString(",")}]}]"""))
            return export["items"]!!.jsonArray.single().jsonObject["substats"]!!.jsonArray.map { it.jsonObject }
        }
        val two = subs("""["speed",5]""", """["speed",3]""").single()
        assertEquals("Speed", two.text("type")); assertEquals(8.0, two.num("value"), 0.0); assertEquals(2, two["rolls"]!!.jsonPrimitive.int); assertNull(two["modified"])
        val modified = subs("""["att_rate",0.05,"c"]""", """["att_rate",0.04,"c"]""").single()
        assertEquals(9.0, modified.num("value"), 0.0); assertEquals(1, modified["rolls"]!!.jsonPrimitive.int)   // a "c" flag marks the change and is no roll
        assertEquals(true, modified["modified"]!!.jsonPrimitive.booleanOrNull)
        val firstFlagIgnored = subs("""["att_rate",0.05,"c"]""").single()                        // the first of a kind carries no roll to mark
        assertEquals(1, firstFlagIgnored["rolls"]!!.jsonPrimitive.int); assertNull(firstFlagIgnored["modified"])
        val notARoll = subs("""["att_rate",0.05]""", """["att_rate",0.04,"u"]""").single()      // "u": added, but not a roll
        assertEquals(1, notARoll["rolls"]!!.jsonPrimitive.int); assertEquals(9.0, notARoll["value"]!!.jsonPrimitive.content.toDouble(), 0.0)
        val otherFlag = subs("""["att_rate",0.05]""", """["att_rate",0.04,"x"]""").single()
        assertEquals(2, otherFlag["rolls"]!!.jsonPrimitive.int); assertNull(otherFlag["modified"])
        val tenths = subs("""["att_rate",0.045]""", """["def_rate",0.12345]""", """["cri",1.0]""")
        assertEquals(4.5, tenths[0].num("value"), 0.0); assertEquals(12.3, tenths[1].num("value"), 0.0); assertEquals(100.0, tenths[2].num("value"), 0.0)
        assertEquals(listOf("AttackPercent", "DefensePercent", "CriticalHitChancePercent"), tenths.map { it.text("type") })
        val halfUp = subs("""["att_rate",0.0455]""", """["def_rate",0.04549]""")                 // 45.5 rounds up to 46, 45.49 stays
        assertEquals(4.6, halfUp[0].num("value"), 0.0); assertEquals(4.5, halfUp[1].num("value"), 0.0)
        val flats = subs("""["att",20]""", """["max_hp",300.5]""")
        assertEquals(20.0, flats[0].num("value"), 0.0); assertEquals(300.5, flats[1].num("value"), 0.0)
        assertEquals(setOf("type", "value", "rolls"), flats[0].keys)
    }

    @Test
    fun anItemWithSomethingUnknownIsLeftOutAndCounted() {
        val data = Json.parseToJsonElement("""[
            {"code":"zzz9","id":1,"g":5,"f":"set_speed","op":[["att",100]]},
            {"code":"zzz9","id":2,"g":5,"f":"set_nope","op":[["att",100]],"storage":true},
            {"code":"e1j6w","id":3,"g":6,"f":"set_speed","op":[["att",100]]},
            {"code":"e1j6w","id":4,"g":0,"f":"set_speed","op":[["luck",5]]},
            {"code":"e1j6w","id":5,"g":5,"f":"set_speed","op":[["att",100]],"p":22}]""").jsonArray.map { it.jsonObject }
        val units = Json.parseToJsonElement("""[{"code":"c1144","id":12},{"code":"s0001","id":21},{"code":"s0002","id":22},{"code":"x1","id":23}]""").jsonArray.map { it.jsonObject }
        val decoded = GearDecoded("SUCCESS", listOf(units), data, emptyList(), false)

        val export = GearExportFormat.export(decoded)
        assertEquals(listOf("5"), export["items"]!!.jsonArray.map { it.jsonObject["id"]!!.jsonPrimitive.content })
        assertEquals(listOf("Abigail", "s0002"), export["heroes"]!!.jsonArray.map { it.jsonObject.text("name") })

        val skipped = GearExportFormat.summarizeSkipped(decoded)
        assertEquals(4, skipped["skipped_items_total"]!!.jsonPrimitive.int)
        assertEquals(listOf("invalid_grade", "unknown_code", "unknown_set", "unknown_stat"), skipped["by_reason"]!!.jsonObject.keys.toList())
        assertEquals(2, skipped["by_reason"]!!.jsonObject["unknown_code"]!!.jsonPrimitive.int)
        assertEquals(2, skipped["by_reason"]!!.jsonObject["invalid_grade"]!!.jsonPrimitive.int)
        assertEquals(1, skipped["by_reason"]!!.jsonObject["unknown_set"]!!.jsonPrimitive.int)
        assertEquals(1, skipped["by_reason"]!!.jsonObject["unknown_stat"]!!.jsonPrimitive.int)
        val groups = skipped["items"]!!.jsonArray.map { it.jsonObject }
        // the most first, then by code and set
        assertEquals(listOf("e1j6w" to "set_speed", "e1j6w" to "set_speed", "zzz9" to "set_nope", "zzz9" to "set_speed"),
            groups.map { it.text("code") to it.text("set") })
        assertEquals(Json.parseToJsonElement("""{"code":"zzz9","set":"set_nope","grade":5,"main_stat":"att","main_base":100,
            "reasons":["unknown_code","unknown_set"],"count":1,"inventory_count":0,"storage_count":1}"""), groups[2])
        assertEquals(Json.parseToJsonElement("""{"code":"e1j6w","set":"set_speed","grade":0,"main_stat":"luck","main_base":5,
            "reasons":["invalid_grade","unknown_stat"],"count":1,"inventory_count":1,"storage_count":0,"unknown_stats":["luck"]}"""), groups[1])
        assertEquals(1, skipped["skipped_heroes_total"]!!.jsonPrimitive.int)                     // x1 only: the guardian is no hero to miss
        assertEquals(Json.parseToJsonElement("""{"x1":1}"""), skipped["hero_codes"])
        assertEquals(listOf("skipped_items_total", "by_reason", "items", "skipped_heroes_total", "hero_codes"), skipped.keys.toList())
    }

    @Test
    fun aKnownCodeWithAnUnknownSetIsLeftOutForTheSetAlone() {
        val decoded = doc("""[{"code":"c1144","id":12}]""", """[
            {"code":"e1j6w","id":1,"g":5,"f":"set_nope","op":[["att",100]]},
            {"code":"e1j6w","id":2,"g":5,"f":"set_speed","op":[["att",100],["luck",1]]},
            {"code":"e1j6w","id":3,"g":5,"f":"set_speed","op":[["att",100]]}]""")
        assertEquals(listOf("3"), GearExportFormat.export(decoded)["items"]!!.jsonArray.map { it.jsonObject["id"]!!.jsonPrimitive.content })
        val skipped = GearExportFormat.summarizeSkipped(decoded)
        assertEquals(Json.parseToJsonElement("""{"unknown_set":1,"unknown_stat":1}"""), skipped["by_reason"])
        assertEquals(listOf("set_nope" to 1, "set_speed" to 1), skipped["items"]!!.jsonArray.map { it.jsonObject.text("set") to it.jsonObject["count"]!!.jsonPrimitive.int })
        assertEquals(listOf("100", "100"), skipped["items"]!!.jsonArray.map { it.jsonObject["main_base"]!!.jsonPrimitive.content })
        assertEquals(listOf(null, "luck"), skipped["items"]!!.jsonArray.map { entry -> entry.jsonObject["unknown_stats"]?.let { (it as JsonArray)[0].jsonPrimitive.content } })
        assertNull(skipped["items"]!!.jsonArray[0].jsonObject["unknown_stats"])
    }

    @Test
    fun theSameItemsAreCountedTogether() {
        val data = Json.parseToJsonElement("""[
            {"code":"zzz9","id":1,"g":5,"f":"set_speed","op":[["att",100]]},
            {"code":"zzz9","id":2,"g":5,"f":"set_speed","op":[["att",100]]},
            {"code":"zzz9","id":3,"g":5,"f":"set_speed","op":[["att",101]]},
            {"code":"e1j6w","id":4,"g":5,"f":"set_nope","op":[["att",100]]},
            {"code":"e1j6w","id":5,"g":5,"f":"set_nope","op":[["att",100]],"storage":true}]""").jsonArray.map { it.jsonObject }
        val decoded = GearDecoded("SUCCESS", listOf(emptyList()), data, emptyList(), false)
        val skipped = GearExportFormat.summarizeSkipped(decoded)
        val groups = skipped["items"]!!.jsonArray.map { it.jsonObject }
        assertEquals(listOf(2, 2, 1), groups.map { it["count"]!!.jsonPrimitive.int })
        assertEquals(listOf("set_nope" to "e1j6w", "set_speed" to "zzz9", "set_speed" to "zzz9"), groups.map { it.text("set") to it.text("code") })
        assertEquals(1, groups[0]["inventory_count"]!!.jsonPrimitive.int); assertEquals(1, groups[0]["storage_count"]!!.jsonPrimitive.int)
        assertEquals("100", groups[1]["main_base"]!!.jsonPrimitive.content)
        assertEquals("101", groups[2]["main_base"]!!.jsonPrimitive.content)
        assertEquals(0, skipped["skipped_heroes_total"]!!.jsonPrimitive.int)
        assertEquals(Json.parseToJsonElement("{}"), skipped["hero_codes"])
        assertThrows(IllegalArgumentException::class.java) { GearExportFormat.export(decoded) }  // nothing that can be used
    }

    @Test
    fun heroesAreKeptWhenTheyHaveAName() {
        GearCatalog.setOverlay(GearCatalog.Overlay(heroes = mapOf("c0002" to GearCatalog.HeroName("Benz", "벤츠"))))
        val export = GearExportFormat.export(doc(
            """[{"code":"c0002","id":2},{"code":"c3210","id":3},{"code":"s0001","id":21},{"code":"s0002","id":22},{"code":"x1","id":23},
                {"code":"c1144","id":12},{"code":"c3211","id":30,"g":4},{"code":"c1111","id":31}]""",
            """[{"code":"e1j6w","id":7,"g":5,"f":"set_speed","p":22,"op":[["att",95]]},{"code":"e1j6w","id":8,"g":5,"f":"set_speed","p":30,"op":[["att",95]]}]""",
        ))
        val heroes = export["heroes"]!!.jsonArray.map { it.jsonObject }
        assertEquals(listOf("Benz", "c3210", "s0002", "Abigail", "c3211", "Eda"), heroes.map { it.text("name") })
        assertEquals(Json.parseToJsonElement("""{"id":3,"code":"c3210","name":"c3210","g":null,"z":null,"stars":null,"awaken":null}"""), heroes[1])
        assertEquals(Json.parseToJsonElement("""{"id":30,"code":"c3211","name":"c3211","g":4,"z":null,"stars":4,"awaken":null}"""), heroes[4])
        assertEquals(Json.parseToJsonElement("""{"id":31,"code":"c1111","name":"Eda","g":null,"z":null,"stars":null,"awaken":null}"""), heroes[5])
        assertEquals("22", heroes[2]["id"]!!.jsonPrimitive.content)
    }

    @Test
    fun storageLocksAndWearersGoThroughAsTheyCame() {
        val export = GearExportFormat.export(doc("""[{"code":"c1144","id":12}]""", Json.parseToJsonElement("""[
            {"code":"e1j6w","id":1,"g":5,"f":"set_speed","op":[["att",95]],"l":true,"e":3,"p":null,"storage":true},
            {"code":"e1j6w","id":2,"g":5,"f":"set_speed","op":[["att",95]],"l":0},
            {"code":"e1j6w","id":3,"g":5,"f":"set_speed","op":[["att",95]],"p":"abc"},
            {"code":"e1j6w","id":4,"g":5,"f":"set_speed","op":[["att",95]],"p":12,"storage":false}]""").toString(), storage = true))
        val items = export["items"]!!.jsonArray.map { it.jsonObject }
        assertEquals(listOf("None", "undefined", "abc", "12"), items.map { it.text("ingameEquippedId") })
        assertEquals(listOf(true, false, false, false), items.map { it["storage"]!!.jsonPrimitive.booleanOrNull })
        assertEquals(true, items[0]["l"]!!.jsonPrimitive.booleanOrNull)
        assertEquals(0, items[1]["l"]!!.jsonPrimitive.int)
        assertEquals(3, items[0]["e"]!!.jsonPrimitive.int)
        assertNull(items[1]["e"]); assertNull(items[2]["l"]); assertNull(items[3]["e"]); assertNull(items[1]["p"])
    }

    @Test
    fun aHeroOfTheServerThatOurReaderTakesWhole() {
        val export = GearExportFormat.export(doc(
            """[{"code":"c1144","id":12,"g":5,"z":3}]""",
            """[{"code":"e1j6w","id":7,"g":5,"f":"set_speed","p":12,"l":true,"op":[["att",95],["att_rate",0.08],["speed",4]]}]""",
        ))
        val imported = FribbelsFormat.parse(export.toString())
        assertEquals(0, imported.skippedItems)
        assertEquals(0, imported.skippedHeroes)
        val gear = imported.box.gears.single()
        assertEquals("7", gear.id)
        assertEquals(true, gear.marks.locked)
        assertEquals("12", gear.marks.inGameEquippedId)
        assertNull(gear.wornBy)
        assertEquals("Abigail", wearerOf(gear, imported.box.heroes)?.name)
        assertEquals(8.0, gear.substats[0].value, 0.0)
        assertEquals(4.0, gear.substats[1].value, 0.0)
        assertEquals(475.0, gear.main!!.value, 0.0)
        assertEquals(78, gear.level)
        assertEquals(0, gear.enhance)
        // and what goes out of the box again reads the same
        val again = FribbelsFormat.parse(FribbelsFormat.write(imported.box))
        assertEquals(imported.box.gears, again.box.gears)
        assertEquals(imported.box.heroes, again.box.heroes)
    }

    /** v0.3.15. A row the tables know but whose options are empty is no gear of the game's: left out as one with
     *  unknown options is, not a crash out of the conversion (v0.3.14: such a row, alone, ended as a nameless
     *  failure instead of EAB's `format`). */
    @Test
    fun aRowWithNoOptionsIsLeftOutNotACrash() {
        val good = """{"code":"e1j6w","id":8,"g":5,"f":"set_speed","p":12,"op":[["att",95],["att_rate",0.08],["att_rate",0.04]]}"""
        val none = """{"code":"e1j6w","id":7,"g":5,"f":"set_speed","p":12,"op":[]}"""
        val alone = assertThrows(IllegalArgumentException::class.java) { GearExportFormat.export(doc("[]", "[$none]")) }
        assertEquals("no supported equipment", alone.message)
        val beside = GearExportFormat.export(doc("""[{"code":"c1144","id":12,"g":5,"z":3}]""", "[$none,$good]"))
        assertEquals(1, beside["items"]!!.jsonArray.size)
        assertEquals(8, beside["items"]!!.jsonArray.single().jsonObject["id"]!!.jsonPrimitive.int)
    }

    /** v0.3.15. As EAB: a unit with no code has no name — left out, not written under an empty one — and a gear worn
     *  by nobody (`p` null) makes nobody a wearer (v0.3.14 kept the null as the text "null", which a unit without an
     *  id reads as too). */
    @Test
    fun aUnitWithNoCodeIsLeftOutAndAGearWornByNobodyNamesNoWearer() {
        val export = GearExportFormat.export(doc(
            """[{"code":"","id":12,"g":5,"z":3},{"code":"x99","id":null,"g":5,"z":3},{"code":"c1144","id":13,"g":5,"z":3}]""",
            """[{"code":"e1j6w","id":7,"g":5,"f":"set_speed","p":12,"op":[["att",95],["att_rate",0.08],["att_rate",0.04]]},
                {"code":"e1j6w","id":8,"g":5,"f":"set_speed","p":null,"op":[["att",95],["att_rate",0.08],["att_rate",0.04]]}]""",
        ))
        assertEquals(listOf("Abigail"), export["heroes"]!!.jsonArray.map { it.jsonObject.text("name") })
    }
}
