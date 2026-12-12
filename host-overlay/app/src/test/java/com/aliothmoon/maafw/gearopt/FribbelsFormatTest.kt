package com.aliothmoon.maafw.gearopt

import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class FribbelsFormatTest {
    /** A save as Fribbels writes one: its own fields mixed with what is read here, a numeric id and a text one. */
    private val save = """
        {"heroes":[{"id":"clorina","name":"클로린","rarity":4,"attribute":"earth","role":"ranger","atk":1170,"hp":5734,"def":537,
                   "cr":15,"cd":150,"eff":0,"res":0,"dac":5,"spd":125,"bonusAtk":0,"bonusHp":0,"bonusAtkPercent":10,"somethingElse":[1,2]},
                  {"name":"이름만"},
                  {"id":"x1","name":"숫자 없는","atk":"abc","hp":1},
                  {"id":"x2","name":"방어력 없는","atk":1000,"hp":6000},
                  {"id":"x3","name":"공격력 0","atk":0,"hp":6000,"def":500}],
         "items":[{"gear":"Weapon","rank":"Heroic","set":"HealthSet","level":85,"enhance":15,"main":{"type":"Attack","value":500},
                   "substats":[{"type":"EffectivenessPercent","value":4},{"type":"HealthPercent","value":27}],
                   "name":"DarkSteelSaber","augmentedStats":{"mainType":"Attack","mainValue":500},"id":0},
                  {"gear":"Necklace","rank":"Epic","set":"SpeedSet","level":88,"enhance":15,"main":{"type":"CriticalHitChancePercent","value":25},
                   "substats":[{"type":"Speed","value":9}],"id":"abc-1","equippedById":"clorina","locked":false},
                  {"gear":"Boots","rank":"Epic","set":"FutureSet","level":85,"enhance":0,"main":{"type":"Speed","value":40},"substats":[],"id":2},
                  {"gear":"Ring","rank":"Epic","set":"AttackSet","level":85,"enhance":0,"main":{"type":"FutureStat","value":40},"substats":[],"id":3},
                  {"gear":"ring","rank":5,"set":"attackset","level":"85","enhance":"0","main":{"type":"AttackPercent","value":60},"substats":[],"id":0,"equippedById":""},
                  "글자가 아니라 항목"],
         "settings":{"keepLocked":true}}
    """.trimIndent()

    @Test
    fun aSaveFileComesInFieldByFieldAndWhatIsUnknownIsLeftOutAndCounted() {
        val imported = FribbelsFormat.parse(save)
        assertEquals(4, imported.skippedHeroes)                                                // no stats, a stat that is not a number, no defense, an attack of 0
        assertEquals(listOf("클로린"), imported.box.heroes.map { it.name })
        val hero = imported.box.heroes.single()
        assertEquals("clorina", hero.id)
        assertEquals("4", hero.rarity)
        assertEquals(1170.0, hero.atk, 0.0)
        assertEquals(10.0, hero.bonusAtkPercent, 0.0)

        assertEquals(3, imported.skippedItems)
        assertEquals(listOf("장비: 모르는 세트 FutureSet", "장비: 모르는 능력치 FutureStat", "장비: 항목이 객체가 아닙니다"), imported.notes)
        assertEquals(listOf("0", "abc-1", "3"), imported.box.gears.map { it.id })   // a second "0" gets an id of its own
        val (weapon, necklace, ring) = imported.box.gears
        assertEquals(Gear("0", Slot.Weapon, GearSet.Health, rank = "Heroic", level = 85, enhance = 15, main = StatValue(StatType.Attack, 500.0),
                          substats = listOf(StatValue(StatType.EffectivenessPercent, 4.0), StatValue(StatType.HealthPercent, 27.0))), weapon)
        assertEquals(Slot.Necklace, necklace.slot)
        assertEquals("clorina", necklace.wornBy)
        assertNull(ring.wornBy)
        assertEquals("5", ring.rank)                                                    // a number read as text
        assertEquals(GearSet.Attack, ring.set)                                          // whatever its case, and with or without "Set"
        assertEquals(StatValue(StatType.AttackPercent, 60.0), ring.main)
    }

    @Test
    fun aScannersFileIsTheSameWithoutTheHeroes() {
        val imported = FribbelsFormat.parse("""{"items":[{"gear":"Helmet","set":"DestructionSet","main":{"type":"DefensePercent","value":60},"substats":[{"type":"Speed","value":5}],"id":17}]}""")
        assertEquals(listOf("17"), imported.box.gears.map { it.id })
        assertTrue(imported.box.heroes.isEmpty())
        assertEquals(0, imported.skippedItems)
    }

    @Test
    fun whatIsWrittenReadsBackTheSame() {
        val imported = FribbelsFormat.parse(save)
        val text = FribbelsFormat.write(imported.box)
        assertEquals(imported.box, FribbelsFormat.parse(text).box)
        assertEquals(0, FribbelsFormat.parse(text).skippedItems)
        assertTrue(text.contains("\"id\": 0"))                                           // a numeric id goes out as a number
        assertTrue(text.contains("\"id\": \"abc-1\""))
        assertTrue(text.contains("\"set\": \"SpeedSet\""))
        assertTrue(text.contains("\"type\": \"CriticalHitChancePercent\""))
        assertTrue(text.contains("\"value\": 25"))                                       // whole numbers without ".0"
        assertFalse(text.contains("25.0"))
        assertTrue(text.contains("\"equippedById\": \"clorina\""))
        assertTrue(text.contains("\"rarity\": 4"))                                      // a number in Fribbels' files, so a number here
        assertFalse(text.contains("\"rarity\": \"4\""))
    }

    @Test
    fun aHerosRarityGoesOutAsTheNumberFribbelsWritesIt() {
        val heroes = listOf(
            TestGears.hero.copy(id = "five", name = "별 다섯", rarity = "5"),
            TestGears.hero.copy(id = "word", name = "글자", rarity = "Moonlight"),
            TestGears.hero.copy(id = "none", name = "비움"),
        )
        val text = FribbelsFormat.write(Box(heroes = heroes))
        assertFalse(text.contains("\"rarity\": \"5\""))
        val written = Json.parseToJsonElement(text).jsonObject["heroes"]!!.jsonArray.associateBy { it.jsonObject["id"]!!.jsonPrimitive.content }
        assertEquals(JsonPrimitive(5), written.getValue("five").jsonObject["rarity"])
        assertEquals(JsonPrimitive("Moonlight"), written.getValue("word").jsonObject["rarity"])   // a word is left a word
        assertNull(written.getValue("none").jsonObject["rarity"])                                 // nothing is made up for a blank
        assertEquals(heroes, FribbelsFormat.parse(text).box.heroes)
    }

    @Test
    fun aGearMadeHereWithoutAMainStatGetsItsFirstSubstatAsTheMainWhenWritten() {
        val box = Box(gears = listOf(
            Gear("new-1", Slot.Boots, GearSet.Speed, substats = listOf(StatValue(StatType.Speed, 25.0), StatValue(StatType.Health, 200.0))),
        ))
        val read = FribbelsFormat.parse(FribbelsFormat.write(box)).box.gears.single()
        assertEquals(StatValue(StatType.Speed, 25.0), read.main)
        assertEquals(listOf(StatValue(StatType.Health, 200.0)), read.substats)
        assertFalse(FribbelsFormat.write(box).contains("\"rank\""))               // a gear made here has no rank, and none is made up
    }

    @Test
    fun aFileThatIsNotAnObjectIsRefused() {
        for (text in listOf("", "[]", "{not json", "3")) {
            try {
                FribbelsFormat.parse(text)
                throw AssertionError("accepted: $text")
            } catch (expected: SerializationException) {
                // the caller shows it
            }
        }
    }

    @Test
    fun theNamesAreFribbels() {
        assertEquals(Slot.Necklace, Slot.fromJson("necklace"))
        assertNull(Slot.fromJson("Belt"))
        assertEquals(StatType.EffectResistancePercent, StatType.fromJson("EffectResistancePercent"))
        assertNull(StatType.fromJson("Resist"))
        for (set in GearSet.entries) assertEquals(set, GearSet.fromJson(set.name + "Set"))
        assertEquals(24, GearSet.entries.size)
        assertEquals(13, GearSet.entries.count { it.pieces == 4 })
    }
}
