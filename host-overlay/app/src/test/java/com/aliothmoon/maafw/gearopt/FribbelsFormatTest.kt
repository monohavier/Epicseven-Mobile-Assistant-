package com.aliothmoon.maafw.gearopt

import com.aliothmoon.maafw.gearopt.TestGears.gear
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
        // v0.3.14: a hero with a name is kept though it cannot be scored — EAB's gear management writes its heroes
        // without stats (no stats, a stat that is not a number, no defense, an attack of 0): only a number that is not
        // finite leaves a hero out (below)
        assertEquals(0, imported.skippedHeroes)
        assertEquals(listOf("클로린", "이름만", "숫자 없는", "방어력 없는", "공격력 0"), imported.box.heroes.map { it.name })
        val hero = imported.box.heroes.first()
        assertEquals("clorina", hero.id)
        assertEquals("4", hero.rarity)
        assertEquals(1170.0, hero.atk, 0.0)
        assertEquals(10.0, hero.bonusAtkPercent, 0.0)
        assertEquals(listOf(true, false, false, false, false), imported.box.heroes.map { StatCalculator.canScore(it) })
        assertEquals(TestGears.hero.copy(id = "x1", name = "숫자 없는", atk = 0.0, hp = 1.0, def = 0.0, critChance = 0.0, effectiveness = 0.0, effectResistance = 0.0, dualAttack = 0.0, speed = 0.0, bonusAtkPercent = 0.0), imported.box.heroes[2])   // a stat that is not a number is nothing; what is there stays
        assertEquals(1000.0, imported.box.heroes[3].atk, 0.0)                           // what is there is kept as it is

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

    /** What EAB's gear management (v1.9) writes, made here by hand from its shape: the scanner's fields beside the game's
     *  own short keys, a lock under `l`, a storage mark, and heroes without stats whose ids are the game's hero numbers —
     *  the number a gear's `ingameEquippedId` names. None of EAB's files is used. */
    private val eabExport = """
        {"items":[
            {"code":"ecdw6w","id":880001,"g":5,"f":"speed","op":[["att",100],["speed",4],["cri",0.05],["att_rate",0.08],["hp",150]],"e":0,"l":true,"p":null,
             "storage":false,"name":"Unknown","type":"weapon","gear":"Weapon","level":85,"rank":"Epic","set":"SpeedSet","enhance":9,"mainStatValue":500,
             "main":{"type":"Attack","value":500},
             "substats":[{"type":"Speed","value":4,"rolls":1},{"type":"CriticalHitChancePercent","value":5,"rolls":1},{"type":"AttackPercent","value":8,"rolls":1},{"type":"Health","value":150,"rolls":1}],
             "ingameId":880001,"ingameEquippedId":"undefined"},
            {"code":"echs6r","id":880002,"g":5,"f":"attack","op":[["att_rate",0.2],["spd",5,"c"],["hp_rate",0.1]],"e":0,"l":0,"p":111,
             "storage":true,"name":"Unknown","type":"ring","gear":"Ring","level":85,"rank":"Epic","set":"AttackSet","enhance":6,"mainStatValue":100,
             "main":{"type":"AttackPercent","value":100},
             "substats":[{"type":"Speed","value":5,"rolls":1,"modified":true},{"type":"HealthPercent","value":10,"rolls":1}],
             "ingameId":880002,"ingameEquippedId":"111"},
            {"code":"ecb6h","id":880003,"g":4,"f":"health","op":[["max_hp",500],["def",20]],"l":1,"p":333,"storage":true,"gear":"Helmet","level":85,"rank":"Heroic",
             "set":"HealthSet","enhance":3,"mainStatValue":3000,"main":{"type":"Health","value":3000},"substats":[{"type":"Defense","value":20,"rolls":1}],
             "ingameId":880003,"ingameEquippedId":"333"}],
         "heroes":[{"id":111,"code":"c1001","name":"Ras","g":5,"z":1,"stars":5,"awaken":1},
                   {"id":222,"code":"c1002","name":"Ainos","g":3,"z":0,"stars":3,"awaken":0}]}
    """.trimIndent()

    @Test
    fun anExportOfEabsGearManagementComesInWholeAndGoesOutWhole() {
        val imported = FribbelsFormat.parse(eabExport)
        assertEquals(0, imported.skippedHeroes + imported.skippedItems)
        assertEquals(listOf("880001", "880002", "880003"), imported.box.gears.map { it.id })
        val (weapon, ring, helmet) = imported.box.gears
        assertTrue(weapon.marks.locked)                                                  // EAB's lock is under `l`
        assertFalse(weapon.marks.inStorage)
        assertFalse(ring.marks.locked)                                                   // a zero under `l` is no lock
        assertTrue(ring.marks.inStorage)                                                 // the game's equipment storage
        assertTrue(helmet.marks.locked)                                                  // a one under `l`
        assertEquals(StatValue(StatType.Speed, 5.0, modified = true), ring.substats.first())
        assertEquals(listOf("Ras", "Ainos"), imported.box.heroes.map { it.name })         // kept, though none can be scored
        assertFalse(imported.box.heroes.any { StatCalculator.canScore(it) })
        assertNull(ring.wornBy)                                                          // the file named the wearer by the game's hero number only
        assertEquals("111", ring.marks.inGameEquippedId)
        assertNull(weapon.marks.inGameEquippedId)                                        // "undefined" says there is none
        assertEquals("333", helmet.marks.inGameEquippedId)                               // a hero the file does not have
        // and goes out whole: the storage mark, the lock, and a hero without the stats it never had
        val text = FribbelsFormat.write(imported.box)
        assertEquals(2, Regex("\"storage\": true").findAll(text).count())
        assertFalse(text.contains("\"storage\": false"))
        assertTrue(text.contains("\"locked\": true"))
        val heroes = Json.parseToJsonElement(text).jsonObject["heroes"]!!.jsonArray
        assertEquals(listOf("id", "name"), heroes[0].jsonObject.keys.toList())            // no stats are made up for it
        assertEquals(imported.box, FribbelsFormat.parse(text).box)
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
    fun aNumberThatIsNotAFiniteNumberIsLeftOutAndCounted() {
        // 1e999 overflows a double, and "NaN"/"Infinity" are what Java's number reader takes as words
        val imported = FribbelsFormat.parse("""{"items":[
            {"gear":"Weapon","set":"HealthSet","main":{"type":"Attack","value":1e999},"id":0},
            {"gear":"Weapon","set":"HealthSet","main":{"type":"Attack","value":500},"substats":[{"type":"Speed","value":"NaN"}],"id":1},
            {"gear":"Weapon","set":"HealthSet","main":{"type":"Attack","value":500},"substats":[{"type":"Speed","value":"-Infinity"}],"id":2},
            {"gear":"Weapon","set":"HealthSet","main":{"type":"Attack","value":500},"substats":[{"type":"Speed","value":9}],"id":3}],
            "heroes":[{"id":"a","name":"공격력이 무한","atk":1e999,"hp":6000,"def":500},
                      {"id":"b","name":"속도가 숫자가 아님","atk":1000,"hp":6000,"def":500,"spd":"Infinity"},
                      {"id":"c","name":"괜찮음","atk":1000,"hp":6000,"def":500}]}""")
        assertEquals(3, imported.skippedItems)
        assertEquals(listOf("3"), imported.box.gears.map { it.id })
        assertEquals(2, imported.skippedHeroes)
        assertEquals(listOf("괜찮음"), imported.box.heroes.map { it.name })
        // what came in goes out again as a file that every reader can read
        val text = FribbelsFormat.write(imported.box)
        assertFalse(text.contains("Infinity"))
        assertFalse(text.contains("NaN"))
        assertEquals(imported.box, FribbelsFormat.parse(text).box)
    }

    @Test
    fun aDocumentNestedTooDeepIsRefusedAsOneThatIsNotJson() {
        val depth = 100_000
        for (deep in listOf(
            "{\"items\":" + "[".repeat(depth) + "]".repeat(depth) + "}",                       // arrays are read recursively
            "{\"items\":" + "{\"a\":".repeat(depth) + "1" + "}".repeat(depth) + "}",
            "[".repeat(depth) + "]".repeat(depth),
        )) {
            try {
                FribbelsFormat.parse(deep)
                throw AssertionError("accepted a document nested ${depth} deep")
            } catch (expected: SerializationException) {
                // the caller shows it
            }
        }
    }

    @Test
    fun anIdThatOnlyLooksLikeANumberStaysWhatItIs() {
        val box = Box(gears = listOf(
            gear("007", Slot.Weapon, GearSet.Speed, StatType.Attack to 100.0),
            gear("7", Slot.Weapon, GearSet.Speed, StatType.Attack to 100.0),
        ))
        assertEquals(listOf("007", "7"), FribbelsFormat.parse(FribbelsFormat.write(box)).box.gears.map { it.id })
    }

    /** v0.3.12: what e7gear's judgment reads of a file and nothing else here does — kept as the file said it, to be asked
     *  of the engine as the site would ask of the same file, and written out again. */
    @Test
    fun whatOnlyTheJudgmentReadsComesInAndGoesOutAgain() {
        val imported = FribbelsFormat.parse("""{"items":[
            {"gear":"Weapon","rank":"Epic","set":"AttackSet","level":85,"enhance":15,"main":{"type":"Attack","value":500},
             "substats":[{"type":"Speed","value":20,"modified":true},{"type":"CriticalHitChancePercent","value":15,"modified":false}],
             "id":1,"locked":true,"gear_score":88.5,"modification_state":"modified","equippedById":"c1","equippedByName":"클로린"},
            {"gear":"Ring","rank":"Heroic","set":"SpeedSet","level":85,"enhance":0,"main":{"type":"AttackPercent","value":50},"substats":[],
             "id":2,"lock":1,"ownerId":"someone","ingameEquippedId":" 123456 ","ownerUnresolved":true,"gear_score":0,"modification_state":"unmodified"},
            {"gear":"Ring","rank":"Heroic","set":"SpeedSet","level":85,"enhance":0,"main":{"type":"AttackPercent","value":50},"substats":[],
             "id":3,"locked":false,"lock":"","equippedByName":"","ingameEquippedId":"0","gear_score":-3,"modification_state":7,"ownerUnresolved":"yes"},
            {"gear":"Ring","rank":"Heroic","set":"SpeedSet","level":85,"enhance":0,"main":{"type":"AttackPercent","value":50},
             "substats":[{"type":"Speed","value":5,"modified":"yes"},{"type":"HealthPercent","value":8}],
             "id":4,"equippedById":" ","equippedByName":"미확인","ingameEquippedId":"undefined"},
            {"gear":"Ring","rank":"Heroic","set":"SpeedSet","level":85,"enhance":0,"main":{"type":"AttackPercent","value":50},"substats":[],
             "id":5,"equippedByName":"unknown"}]}""")
        assertEquals(0, imported.skippedItems)
        val (locked, worn, plain, untouched, nameless) = imported.box.gears
        assertEquals(GearMarks(locked = true, gearScore = 88.5, modificationState = "modified", equippedByName = "클로린"), locked.marks)
        assertEquals(listOf(StatValue(StatType.Speed, 20.0, modified = true), StatValue(StatType.CriticalHitChancePercent, 15.0, modified = false)), locked.substats)
        assertEquals(GearMarks(locked = true, ownerId = "someone", inGameEquippedId = "123456", ownerUnresolved = true, modificationState = "unmodified"), worn.marks)
        assertNull(worn.wornBy)
        assertTrue(worn.worn)                                                         // an owner the file names in another way
        assertFalse(plain.worn)
        assertEquals(GearMarks(), plain.marks)                     // a lock that says no, a score that is not one, a state that is not a word
        // worn by somebody unknown, as the site reads it: a name that only says "unknown"
        assertEquals(GearMarks(ownerUnresolved = true), untouched.marks)
        assertTrue(untouched.worn)
        assertEquals(listOf(StatValue(StatType.Speed, 5.0), StatValue(StatType.HealthPercent, 8.0)), untouched.substats)   // a modified that is not yes or no
        assertEquals(GearMarks(ownerUnresolved = true), nameless.marks)   // the site's own word for it

        // it goes out again under the names the site reads, and only where there is something to say
        val items = Json.parseToJsonElement(FribbelsFormat.write(imported.box)).jsonObject["items"]!!.jsonArray.map { it.jsonObject }
        assertEquals(listOf("equippedById", "equippedByName", "locked", "gear_score", "modification_state"), items[0].keys.filter { it !in GEAR_FIELDS })
        assertEquals(listOf("ownerId", "ingameEquippedId", "ownerUnresolved", "locked", "modification_state"), items[1].keys.filter { it !in GEAR_FIELDS })
        assertFalse(items[1].containsKey("gear_score"))                                 // a score that is nothing is not written as one
        assertEquals(JsonPrimitive(true), items[1]["locked"])                           // under the site's own name, whichever of the two the file used
        assertFalse(items[1].containsKey("lock"))
        assertFalse(items[2].keys.any { it !in GEAR_FIELDS })
        assertEquals(listOf("modified"), items[0]["substats"]!!.jsonArray[0].jsonObject.keys.toList() - setOf("type", "value"))
        assertEquals(setOf("type", "value"), items[3]["substats"]!!.jsonArray[0].jsonObject.keys)
        assertEquals(listOf("ownerUnresolved"), items[3].keys.filter { it !in GEAR_FIELDS })
        assertEquals(listOf("ownerUnresolved"), items[4].keys.filter { it !in GEAR_FIELDS })
        assertEquals(imported.box, FribbelsFormat.parse(FribbelsFormat.write(imported.box)).box)
    }

    private val GEAR_FIELDS = setOf("gear", "rank", "set", "level", "enhance", "main", "substats", "id")

    @Test
    fun aGearThatWasEditedKeepsOnlyTheMarksThatStillHold() {
        // the marks belong to the gear as the file had it: one typed in has none
        assertEquals(GearMarks(), gear("x", Slot.Weapon, GearSet.Speed, StatType.Attack to 100.0).marks)
        // taking the wearer out of the box takes the gear off everybody
        val worn = gear("x", Slot.Weapon, GearSet.Speed, StatType.Attack to 100.0, wornBy = "hero-1")
            .copy(marks = GearMarks(ownerId = "hero-1", equippedByName = "영웅", locked = true))
        val freed = worn.withoutOwner()
        assertNull(freed.wornBy)
        assertFalse(freed.worn)
        assertEquals(GearMarks(locked = true), freed.marks)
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
