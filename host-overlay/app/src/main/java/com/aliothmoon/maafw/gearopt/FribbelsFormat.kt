package com.aliothmoon.maafw.gearopt

import kotlinx.serialization.SerializationException
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.doubleOrNull
import kotlin.math.floor

/**
 * Fribbels' save file, the one every optimizer of this game reads and writes: `{ "heroes": [...], "items": [...] }`,
 * and its scanner's `gear.txt`, which is the same without the heroes. Read here field by field, so that what is not
 * known is passed over: an item with a slot, a set or a stat this app does not know is left out and counted, and
 * the rest still comes in. A gear's stats are read from its `main` and `substats` (their final values); what a
 * Fribbels file adds of its own (scores, mods, predictions) is neither read nor written.
 *
 * Only the format is taken from Fribbels (which has no license): no line of its code, none of its data files.
 */
object FribbelsFormat {
    private val json = Json { ignoreUnknownKeys = true; prettyPrint = true }

    class Imported(
        val box: Box,
        /** Items left out: an unknown slot, set or stat, or no main stat. */
        val skippedItems: Int,
        /** Heroes left out: no name, or without the three stats of their own that a flat is a percent of. */
        val skippedHeroes: Int,
        /** The first few reasons, for the message shown. */
        val notes: List<String>,
    )

    /** Reads a save file or a scanner's file. [SerializationException] when it is not JSON or not an object. */
    fun parse(text: String): Imported {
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
                "items" to JsonArray(box.gears.map(::write)),
            ),
        )
        return json.encodeToString(JsonObject.serializer(), root)
    }

    private fun note(notes: MutableList<String>, text: String) {
        if (notes.size < 3) notes.add(text)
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
        return StatValue(type, value)
    }

    private fun readHero(hero: JsonObject): Hero? {
        val name = hero.text("name")?.takeIf { it.isNotBlank() } ?: return null
        val atk = hero.number("atk") ?: return null
        val hp = hero.number("hp") ?: return null
        val def = hero.number("def") ?: return null
        // the three are what flats are a percent of: a hero without them, or with a zero, cannot be scored
        if (atk <= 0.0 || hp <= 0.0 || def <= 0.0) return null
        return Hero(
            id = hero.text("id") ?: "",
            name = name,
            atk = atk,
            hp = hp,
            def = def,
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
    }

    private fun write(gear: Gear): JsonObject {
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
        gear.id.toIntOrNull()?.let { fields["id"] = JsonPrimitive(it) } ?: run { fields["id"] = JsonPrimitive(gear.id) }
        gear.wornBy?.let { fields["equippedById"] = JsonPrimitive(it) }
        return JsonObject(fields)
    }

    private fun write(stat: StatValue): JsonObject = JsonObject(
        mapOf("type" to JsonPrimitive(stat.type.name), "value" to number(stat.value)),
    )

    private fun write(hero: Hero): JsonObject {
        val fields = LinkedHashMap<String, JsonElement>()
        fields["id"] = JsonPrimitive(hero.id)
        fields["name"] = JsonPrimitive(hero.name)
        // rarity is a number in Fribbels' files (a five-star hero is 5); one written as a word goes out as it is
        hero.rarity.trim().toDoubleOrNull()?.let { fields["rarity"] = number(it) }
            ?: hero.rarity.takeIf { it.isNotBlank() }?.let { fields["rarity"] = JsonPrimitive(it) }
        if (hero.attribute.isNotBlank()) fields["attribute"] = JsonPrimitive(hero.attribute)
        if (hero.role.isNotBlank()) fields["role"] = JsonPrimitive(hero.role)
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

    /** A whole number goes out without its `.0`, as the game's own files have it. */
    private fun number(value: Double): JsonPrimitive =
        if (value.isFinite() && value == floor(value) && kotlin.math.abs(value) < 9e15) JsonPrimitive(value.toLong()) else JsonPrimitive(value)

    private fun JsonObject.text(key: String): String? =
        (this[key] as? JsonPrimitive)?.takeUnless { it is JsonNull }?.content

    /** A number, or a number written as a string (`"85"`). */
    private fun JsonObject.number(key: String): Double? {
        val primitive = this[key] as? JsonPrimitive ?: return null
        if (primitive is JsonNull) return null
        return primitive.doubleOrNull ?: primitive.content.trim().toDoubleOrNull()
    }
}
