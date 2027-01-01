package com.aliothmoon.maafw.gearopt

import kotlinx.serialization.SerializationException
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlin.math.floor

/**
 * Fribbels' save file, the one every optimizer of this game reads and writes: `{ "heroes": [...], "items": [...] }`,
 * and its scanner's `gear.txt`, which is the same without the heroes. Read here field by field, so that what is not
 * known is passed over: an item with a slot, a set or a stat this app does not know is left out and counted, and
 * the rest still comes in. A gear's stats are read from its `main` and `substats` (their final values); what a
 * Fribbels file adds of its own (scores, mods, predictions) is neither read nor written.
 *
 * v0.3.12: what a file says of a gear that only e7gear's judgment reads — a lock, the score its tool gave it, a
 * modification, an owner in another name — is kept too ([GearMarks]), to be asked of the engine as the site asks of the
 * same file.
 *
 * Only the format is taken from Fribbels (which has no license): no line of its code, none of its data files.
 */
object FribbelsFormat {
    private val json = Json { ignoreUnknownKeys = true; prettyPrint = true }

    class Imported(
        val box: Box,
        /** Items left out: an unknown slot, set or stat, a stat with no finite number, or no main stat. */
        val skippedItems: Int,
        /** Heroes left out: no name, without the three stats of their own that a flat is a percent of, or with a number
         *  that is not a finite one. */
        val skippedHeroes: Int,
        /** The first few reasons, for the message shown. */
        val notes: List<String>,
    )

    /** The most a document may be nested. Fribbels' files are five deep at most; the reader goes through arrays by
     *  recursion, so a document nested far deeper than any file would overflow the stack before it could be refused. */
    private const val MOST_NESTING = 200

    /** Reads a save file or a scanner's file. [SerializationException] when it is not JSON or not an object, or when it
     *  is nested deeper than any save file is. */
    fun parse(text: String): Imported {
        refuseWhatIsNestedTooDeeply(text)
        val root = json.parseToJsonElement(text) as? JsonObject
            ?: throw SerializationException("저장 파일이 JSON 객체가 아닙니다.")
        val notes = ArrayList<String>()
        var skippedItems = 0
        var skippedHeroes = 0

        val items = (root["items"] as? JsonArray)?.mapNotNull { entry ->
            val item = entry as? JsonObject
            val gear = item?.let { readItem(it, notes) }   // says itself, in `notes`, what it could not read
            if (gear == null) {
                skippedItems++
                if (item == null) note(notes, "장비: 항목이 객체가 아닙니다")
            }
            gear
        } ?: emptyList()

        val heroes = (root["heroes"] as? JsonArray)?.mapNotNull { entry ->
            val hero = (entry as? JsonObject)?.let { readHero(it) }
            if (hero == null) skippedHeroes++
            hero
        } ?: emptyList()

        val known = HashSet<String>()
        val gears = items.map { gear ->
            val id = if (gear.id.isBlank() || !known.add(gear.id)) {
                var next = items.size
                while (!known.add(next.toString())) next++
                next.toString()
            } else gear.id
            if (gear.id == id) gear else gear.copy(id = id)
        }
        val seenHeroes = HashSet<String>()
        val named = heroes.map { hero ->
            val id = if (hero.id.isBlank() || !seenHeroes.add(hero.id)) {
                var next = heroes.size
                while (!seenHeroes.add("hero$next")) next++
                "hero$next"
            } else hero.id
            if (hero.id == id) hero else hero.copy(id = id)
        }
        return Imported(Box(named, gears), skippedItems, skippedHeroes, notes)
    }

    /** The file as Fribbels writes it. A gear's id that is a number goes out as a number. */
    fun write(box: Box): String {
        val root: JsonObject = JsonObject(
            mapOf(
                "heroes" to JsonArray(box.heroes.map(::write)),
                "items" to JsonArray(box.gears.map(::item)),
            ),
        )
        return json.encodeToString(JsonObject.serializer(), root)
    }

    /** One gear as it goes into a file. The judgment asks the agent of a gear in this same form (v0.3.12), so that a
     *  file written out from here and a judgment made in the app are of the very same gear. */
    fun item(gear: Gear): JsonObject {
        // a file's gear always has a main stat: one made here without gets its first substat as the main
        val main = gear.main ?: gear.substats.firstOrNull() ?: StatValue(StatType.Attack, 0.0)
        val subs = if (gear.main == null) gear.substats.drop(1) else gear.substats
        val fields = LinkedHashMap<String, JsonElement>()
        fields["gear"] = JsonPrimitive(gear.slot.name)
        if (gear.rank.isNotBlank()) fields["rank"] = JsonPrimitive(gear.rank)
        fields["set"] = JsonPrimitive(gear.set.name + "Set")
        fields["level"] = JsonPrimitive(gear.level)
        fields["enhance"] = JsonPrimitive(gear.enhance)
        fields["main"] = write(main)
        fields["substats"] = JsonArray(subs.map(::write))
        // a number goes out as a number, as the game's own files have it; an id that only looks like one ("007") stays what it is
        val number = gear.id.toLongOrNull()?.takeIf { it.toString() == gear.id }
        fields["id"] = if (number != null) JsonPrimitive(number) else JsonPrimitive(gear.id)
        gear.wornBy?.let { fields["equippedById"] = JsonPrimitive(it) }
        // v0.3.12: what the judgment reads, each under the name the site reads, and only where there is something to say
        val marks = gear.marks
        marks.ownerId?.let { fields["ownerId"] = JsonPrimitive(it) }
        marks.equippedBy?.let { fields["equippedBy"] = JsonPrimitive(it) }
        marks.inGameEquippedId?.let { fields["ingameEquippedId"] = JsonPrimitive(it) }
        marks.equippedByName?.let { fields["equippedByName"] = JsonPrimitive(it) }
        if (marks.ownerUnresolved) fields["ownerUnresolved"] = JsonPrimitive(true)
        if (marks.locked) fields["locked"] = JsonPrimitive(true)
        if (marks.inStorage) fields["storage"] = JsonPrimitive(true)                  // v0.3.14: EAB's mark of the equipment storage
        marks.gearScore?.let { fields["gear_score"] = number(it) }
        marks.modificationState?.let { fields["modification_state"] = JsonPrimitive(it) }
        return JsonObject(fields)
    }

    private fun note(notes: MutableList<String>, text: String) {
        if (notes.size < 3) notes.add(text)
    }

    private fun refuseWhatIsNestedTooDeeply(text: String) {
        var depth = 0
        var quoted = false
        var index = 0
        while (index < text.length) {
            when (text[index]) {
                '\\' -> if (quoted) index++            // what follows a backslash inside quotes is not a quote of its own
                '"' -> quoted = !quoted
                '[', '{' -> if (!quoted && ++depth > MOST_NESTING) throw SerializationException("저장 파일이 너무 깊이 묶여 있어 읽지 않습니다.")
                ']', '}' -> if (!quoted) depth--
            }
            index++
        }
    }

    private fun readItem(item: JsonObject, notes: MutableList<String>): Gear? {
        val slotName = item.text("gear")
        val slot = slotName?.let { Slot.fromJson(it) } ?: run {
            note(notes, "장비: 모르는 슬롯 ${slotName ?: "(없음)"}")
            return null
        }
        val setName = item.text("set")
        val set = setName?.let { GearSet.fromJson(it) } ?: run {
            note(notes, "장비: 모르는 세트 ${setName ?: "(없음)"}")
            return null
        }
        val main = (item["main"] as? JsonObject)?.let { readStat(it, notes) } ?: return null
        val subs = (item["substats"] as? JsonArray)?.map { element -> readStat(element as? JsonObject ?: return null, notes) ?: return null }
            ?: emptyList()
        return Gear(
            id = item.text("id") ?: "",
            slot = slot,
            set = set,
            rank = item.text("rank") ?: "",
            level = item.number("level")?.toInt() ?: 85,
            enhance = item.number("enhance")?.toInt() ?: 0,
            main = main,
            substats = subs,
            equippedById = item.text("equippedById")?.takeIf { it.isNotBlank() },
            marks = readMarks(item),
        )
    }

    /** One stat of a gear; null, with the reason said, when its type is not known here or it has no number. */
    private fun readStat(stat: JsonObject, notes: MutableList<String>): StatValue? {
        val name = stat.text("type")
        val type = name?.let { StatType.fromJson(it) } ?: run {
            note(notes, "장비: 모르는 능력치 ${name ?: "(없음)"}")
            return null
        }
        val value = stat.number("value") ?: run {
            note(notes, "장비: 능력치 ${type.name}의 값이 없음")
            return null
        }
        // what the site sends of a modification is a yes or a no and nothing else
        return StatValue(type, value, modified = (stat["modified"] as? JsonPrimitive)?.takeUnless { it is JsonNull || it.isString }?.booleanOrNull)
    }

    /** v0.3.12. What is not what the site would take is not kept: a lock that is not true, a score that is not a number
     *  above zero, a modification that is not a word, an owner that only says there is none. v0.3.14: EAB's gear
     *  management says a lock under `l` (a boolean, or 0 and 1) and the equipment storage under `storage`. */
    private fun readMarks(item: JsonObject): GearMarks {
        val saidName = item.text("equippedByName")?.takeIf { it.isNotBlank() }
        val name = saidName?.let(::aName)
        // as the site reads a file: an owner it names — by an id that says nothing, by a name that is no name — that
        // its heroes cannot answer for leaves the wearer unknown
        val saidId = item.text("equippedById")
        val byId = saidId?.takeIf { it.isNotBlank() }
        val unknown = (item["ownerUnresolved"] as? JsonPrimitive)?.takeUnless { it.isString }?.booleanOrNull == true ||
            (saidId != null && byId == null) || (name == null && saidName != null && byId == null)
        return GearMarks(
            locked = truthy(item["locked"]) || truthy(item["lock"]) || truthy(item["l"]),
            gearScore = item.number("gear_score")?.takeIf { it > 0.0 },
            modificationState = (item["modification_state"] as? JsonPrimitive)?.takeUnless { it is JsonNull || !it.isString }?.content,
            ownerId = item.named("ownerId"),
            equippedBy = item.named("equippedBy"),
            inGameEquippedId = item.named("ingameEquippedId")?.trim()?.takeUnless { NO_OWNER.matches(it) },
            equippedByName = name,
            ownerUnresolved = unknown,
            inStorage = truthy(item["storage"]),
        )
    }

    /** The site's "undefined", "null", "none" or "0" written where an owner goes: no owner. */
    private val NO_OWNER = Regex("(?i)^(?:undefined|null|none|0)$")

    private val NOT_A_NAME = Regex("""^(?:unknown(?:\b|[_-])|null$|undefined$|none$|n/?a$|미확인$|알\s*수\s*없음$|이름\s*없음$|[-?]+$)""", RegexOption.IGNORE_CASE)
    private val ONLY_DIGITS = Regex("""^[\d\s.,+-]+$""")
    private val AN_ID = Regex("""^[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12}$""", RegexOption.IGNORE_CASE)
    private val AN_ITEM_NUMBER = Regex("""^(?:장비|item|equipment)(?:\s*(?:id|번호))?\s*[:#-]?\s*[\da-f][\da-f-]*$""", RegexOption.IGNORE_CASE)

    /** The site's `Mr`: a name, or null for what only says there is none or that it is not known — a placeholder, digits
     *  alone, an id, "장비 123". */
    private fun aName(text: String): String? {
        val trimmed = text.trim()
        val nothing = NOT_A_NAME.matches(trimmed) || ONLY_DIGITS.matches(trimmed) || AN_ID.matches(trimmed) || AN_ITEM_NUMBER.matches(trimmed)
        return if (nothing) null else trimmed
    }

    /** JavaScript's truth of a JSON value: a word, a list or an object is true; 0, "" and null are not. */
    private fun truthy(value: JsonElement?): Boolean = when (value) {
        null, is JsonNull -> false
        is JsonPrimitive -> if (value.isString) value.content.isNotEmpty() else value.booleanOrNull == true || (value.doubleOrNull ?: 0.0) != 0.0
        else -> true
    }

    /** A value that is a primitive and says something, as the site's `Sr` takes it; null otherwise. */
    private fun JsonObject.named(key: String): String? =
        (this[key] as? JsonPrimitive)?.takeUnless { it is JsonNull }?.content?.takeIf { it.isNotBlank() }

    /** A hero is kept by its name (v0.3.14): EAB's gear management writes its heroes without any stats, and before
     *  that they were all left out. What the file has is kept as it is, and what it has not is nothing — such a hero
     *  cannot be scored (`StatCalculator.canScore`) until its stats are put in by hand. A number that is not a finite
     *  one is read as absent, which would make another hero of this one: so the hero is left out. */
    private fun readHero(hero: JsonObject): Hero? {
        val name = hero.text("name")?.takeIf { it.isNotBlank() } ?: return null
        if (HERO_NUMBERS.any { hero.rawNumber(it)?.let { number -> !number.isFinite() } == true }) return null
        val read = Hero(
            id = hero.text("id") ?: "",
            name = name,
            atk = hero.number("atk") ?: 0.0,
            hp = hero.number("hp") ?: 0.0,
            def = hero.number("def") ?: 0.0,
            critChance = hero.number("cr") ?: 0.0,
            critDamage = hero.number("cd") ?: 150.0,
            effectiveness = hero.number("eff") ?: 0.0,
            effectResistance = hero.number("res") ?: 0.0,
            dualAttack = hero.number("dac") ?: 0.0,
            speed = hero.number("spd") ?: 0.0,
            rarity = hero.text("rarity") ?: "",
            attribute = hero.text("attribute") ?: "",
            role = hero.text("role") ?: "",
            bonusAtk = hero.number("bonusAtk") ?: 0.0,
            bonusHp = hero.number("bonusHp") ?: 0.0,
            bonusAtkPercent = hero.number("bonusAtkPercent") ?: 0.0,
            bonusHpPercent = hero.number("bonusHpPercent") ?: 0.0,
        )
        return read
    }

    /** The numbers a hero's file entry carries. */
    private val HERO_NUMBERS = listOf("atk", "hp", "def", "cr", "cd", "eff", "res", "dac", "spd", "bonusAtk", "bonusHp", "bonusAtkPercent", "bonusHpPercent")

    private fun write(stat: StatValue): JsonObject {
        val fields = LinkedHashMap<String, JsonElement>()
        fields["type"] = JsonPrimitive(stat.type.name)
        fields["value"] = number(stat.value)
        stat.modified?.let { fields["modified"] = JsonPrimitive(it) }
        return JsonObject(fields)
    }

    private fun write(hero: Hero): JsonObject {
        val fields = LinkedHashMap<String, JsonElement>()
        fields["id"] = JsonPrimitive(hero.id)
        fields["name"] = JsonPrimitive(hero.name)
        // rarity is a number in Fribbels' files (a five-star hero is 5); one written as a word goes out as it is
        hero.rarity.trim().toDoubleOrNull()?.let { fields["rarity"] = number(it) }
            ?: hero.rarity.takeIf { it.isNotBlank() }?.let { fields["rarity"] = JsonPrimitive(it) }
        if (hero.attribute.isNotBlank()) fields["attribute"] = JsonPrimitive(hero.attribute)
        if (hero.role.isNotBlank()) fields["role"] = JsonPrimitive(hero.role)
        // v0.3.14: a hero that brought no stats at all goes out without any — EAB's files have them so, and the
        // optimizer tools fill them in from their own tables. What stats there are, whole or in part, go out as they are
        if (!hero.hasStats()) return JsonObject(fields)
        fields["atk"] = number(hero.atk)
        fields["hp"] = number(hero.hp)
        fields["def"] = number(hero.def)
        fields["cr"] = number(hero.critChance)
        fields["cd"] = number(hero.critDamage)
        fields["eff"] = number(hero.effectiveness)
        fields["res"] = number(hero.effectResistance)
        fields["dac"] = number(hero.dualAttack)
        fields["spd"] = number(hero.speed)
        fields["bonusAtk"] = number(hero.bonusAtk)
        fields["bonusHp"] = number(hero.bonusHp)
        fields["bonusAtkPercent"] = number(hero.bonusAtkPercent)
        fields["bonusHpPercent"] = number(hero.bonusHpPercent)
        return JsonObject(fields)
    }

    /** Whether a hero says anything of its stats: any of them but the empty hero's (three flats of 0, nothing else, a
     *  crit damage of 150 as the reader's standing default). */
    private fun Hero.hasStats(): Boolean =
        atk != 0.0 || hp != 0.0 || def != 0.0 || critChance != 0.0 || critDamage != 150.0 || effectiveness != 0.0 ||
            effectResistance != 0.0 || dualAttack != 0.0 || speed != 0.0 || bonusAtk != 0.0 || bonusHp != 0.0 || bonusAtkPercent != 0.0 || bonusHpPercent != 0.0

    /** A whole number goes out without its `.0`, as the game's own files have it. */
    private fun number(value: Double): JsonPrimitive =
        if (value.isFinite() && value == floor(value) && kotlin.math.abs(value) < 9e15) JsonPrimitive(value.toLong()) else JsonPrimitive(value)

    private fun JsonObject.text(key: String): String? =
        (this[key] as? JsonPrimitive)?.takeUnless { it is JsonNull }?.content

    /** The number as the file has it, finite or not; null when there is none. */
    private fun JsonObject.rawNumber(key: String): Double? {
        val primitive = this[key] as? JsonPrimitive ?: return null
        if (primitive is JsonNull) return null
        return primitive.doubleOrNull ?: primitive.content.trim().toDoubleOrNull()
    }

    /** A number, or a number written as a string (`"85"`); null when there is none or when it is not a finite one. A file
     *  may carry `1e999`, and "NaN" and "Infinity" are words Java's reader of numbers takes: a score summed from such a
     *  one is nothing, and it cannot go back into a file that other tools read. */
    private fun JsonObject.number(key: String): Double? = rawNumber(key)?.takeIf { it.isFinite() }
}
