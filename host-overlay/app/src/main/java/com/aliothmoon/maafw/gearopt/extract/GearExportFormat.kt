package com.aliothmoon.maafw.gearopt.extract

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.put
import java.util.TreeMap
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min

/** v0.3.14. The decode server's answer as a file for the box (설계 §9.5) — EAB's `optimizer_export` and
 *  `summarize_skipped` written again from their rules. The heroes come without stats; every gear comes with its raw
 *  fields as the server gave them and what was read out of them beside. */
object GearExportFormat {
    /** A number as EAB's Python keeps it: an integer stays one through the sums, a float never becomes one. */
    private class Num(val value: Double, val integral: Boolean) {
        operator fun plus(other: Num) = Num(value + other.value, integral && other.integral)
        fun primitive(): JsonPrimitive = if (integral) JsonPrimitive(value.toLong()) else JsonPrimitive(value)
    }

    /** A number of the answer, or [IllegalArgumentException] when it is not a finite one — nothing else may go on. */
    private fun number(element: JsonElement?): Num {
        val primitive = element as? JsonPrimitive
        require(primitive != null && !primitive.isString && !primitive.isBooleanLiteral) { "invalid numeric value" }
        val value = primitive.doubleOrNull
        require(value != null && value.isFinite()) { "invalid numeric value" }
        return Num(value, primitive.intOrNull != null)
    }

    private val JsonPrimitive.isBooleanLiteral: Boolean get() = content == "true" || content == "false"

    private fun value(stat: String, amount: Num): Num =
        if (GearCatalog.STATS.getValue(stat).endsWith("Percent")) Num(floor(amount.value * 100 * 10 + 0.5) / 10, false) else amount

    private fun statOf(op: JsonElement?): String? =
        ((op as? JsonArray)?.firstOrNull() as? JsonPrimitive)?.takeIf { it.isString }?.content

    /** An option EAB's tables do not know: not an array, or one whose first field is not a known stat. */
    private fun unknown(op: JsonArray?): Boolean = op == null || statOf(op)?.let { it in GearCatalog.STATS } != true

    private fun JsonObject.text(key: String): String? = (this[key] as? JsonPrimitive)?.takeIf { it.isString }?.content

    private fun JsonObject.whole(key: String): Int? = (this[key] as? JsonPrimitive)?.takeUnless { it.isString || it.isBooleanLiteral }?.intOrNull

    /** The heroes' numbers as the gear rows name them under `p`, as text; a gear worn by nobody (`p` null) names
     *  nobody (v0.3.15: the null was kept as the text "null", which a unit without an id reads as too). */
    private fun equippedIds(rows: List<JsonObject>): Set<String> =
        rows.mapNotNull { row -> (row["p"] as? JsonPrimitive)?.takeUnless { it is JsonNull }?.content }.toSet()

    /** The file: `{"items", "heroes"}`. [IllegalArgumentException] when no gear could be read — EAB's "no supported
     *  equipment", which the caller shows as `format`. */
    fun export(doc: GearDecoded): JsonObject {
        val equippedIds = equippedIds(doc.data)
        val heroes = ArrayList<JsonObject>()
        for (unit in doc.units.firstOrNull() ?: emptyList()) {
            val name = GearCatalog.resolveHeroName(unit, equippedIds) ?: continue
            val g = unit["g"] ?: JsonNull
            val z = unit["z"] ?: JsonNull
            heroes += buildJsonObject {
                put("id", unit["id"] ?: JsonNull)
                put("code", unit["code"] ?: JsonNull)
                put("name", name)
                put("g", g)
                put("z", z)
                put("stars", g)
                put("awaken", z)
            }
        }

        val sets = GearCatalog.activeSets()
        val items = ArrayList<JsonObject>()
        for (row in doc.data) {
            val code = row.text("code")
            val setCode = row.text("f")
            val grade = row.whole("g")
            val ops = (row["op"] as? JsonArray)?.map { it as? JsonArray }
            val meta = GearCatalog.resolveGear(code, row["op"] as? JsonArray)
            // no options at all is no gear of the game's either (v0.3.15): the row is left out, not read to a crash
            if (meta == null || setCode == null || setCode !in sets || grade == null || grade !in 1..5 || ops.isNullOrEmpty() || ops.any { unknown(it) }) continue
            val (slot, level) = meta
            val main = ops.first()!!
            val kind = statOf(main)!!
            // a scanner's file reports the +15 projection even of a gear that is not enhanced
            val maximum = number(main.getOrNull(1)).let { Num(it.value * 5, it.integral) }
            val fields = LinkedHashMap<String, JsonElement>()
            for (key in listOf("code", "id", "g", "f", "op", "e", "l", "p")) row[key]?.let { fields[key] = it }
            fields["storage"] = JsonPrimitive(GearBlocks.truthy(row["storage"]))
            fields["name"] = JsonPrimitive("Unknown")
            fields["type"] = JsonPrimitive(slot)
            fields["gear"] = JsonPrimitive(GearCatalog.SLOTS.getValue(slot))
            fields["level"] = JsonPrimitive(level)
            fields["rank"] = JsonPrimitive(GearCatalog.RANKS[grade - 1])
            fields["set"] = JsonPrimitive(sets.getValue(setCode))
            fields["enhance"] = JsonPrimitive(min(15, max(0, ops.size - grade) * 3))
            fields["mainStatValue"] = maximum.primitive()
            fields["main"] = buildJsonObject {
                put("type", GearCatalog.STATS.getValue(kind))
                put("value", value(kind, maximum).primitive())
            }
            fields["substats"] = substats(ops.drop(1))
            fields["ingameId"] = row["id"] ?: JsonNull
            // as EAB's `str(row.get("p", "undefined"))`: the game's number of the wearer, "None" for none, "undefined" when unsaid
            fields["ingameEquippedId"] = JsonPrimitive(row["p"]?.let { if (it is JsonNull) "None" else (it as? JsonPrimitive)?.content } ?: "undefined")
            items += JsonObject(fields)
        }
        if (items.isEmpty()) throw IllegalArgumentException("no supported equipment")
        return buildJsonObject {
            put("items", JsonArray(items))
            put("heroes", JsonArray(heroes))
        }
    }

    private class Substat(var amount: Num, var rolls: Int = 1, var modified: Boolean = false)

    /** The options after the first, merged by kind: the values added, a roll counted for each but the first (a `u` flag
     *  is an addition that was no roll), a `c` flag marking a modification. */
    private fun substats(ops: List<JsonArray?>): JsonArray {
        val merged = LinkedHashMap<String, Substat>()
        for (op in ops) {
            val kind = statOf(op) ?: continue
            val amount = value(kind, number(op!!.getOrNull(1)))
            val existing = merged[kind]
            if (existing == null) {
                merged[kind] = Substat(amount)
                continue
            }
            existing.amount += amount
            val tag = (op.getOrNull(2) as? JsonPrimitive)?.takeIf { it.isString }?.content
            if (tag == "c") existing.modified = true else if (tag != "u") existing.rolls++
        }
        return JsonArray(merged.map { (kind, sub) ->
            buildJsonObject {
                put("type", GearCatalog.STATS.getValue(kind))
                put("value", sub.amount.primitive())
                put("rolls", sub.rolls)
                if (sub.modified) put("modified", true)
            }
        })
    }

    private class Group(val code: String?, val set: String?, val grade: Int?, val mainStat: String?, val mainBase: JsonElement?,
                        val reasons: List<String>, val unknownStats: List<String>) {
        var count = 0
        var inventory = 0
        var storage = 0
    }

    /** What was left out and why — sizes and reasons only, nothing that could tell a gear or a hero apart
     *  (`summarize_skipped`). */
    fun summarizeSkipped(doc: GearDecoded): JsonObject {
        val sets = GearCatalog.activeSets()
        val equippedIds = equippedIds(doc.data)
        val heroCounts = LinkedHashMap<String, Int>()
        for (unit in doc.units.firstOrNull() ?: emptyList()) {
            if (GearCatalog.isGuardianUnit(unit, equippedIds)) continue
            if (GearCatalog.resolveHeroName(unit, equippedIds) == null) {
                val code = (unit["code"] as? JsonPrimitive)?.content ?: "null"
                heroCounts[code] = (heroCounts[code] ?: 0) + 1
            }
        }

        val reasonCounts = TreeMap<String, Int>()
        val groups = LinkedHashMap<List<String>, Group>()
        var total = 0
        for (row in doc.data) {
            val code = row.text("code")
            val setCode = row.text("f")
            val grade = row.whole("g")
            val ops = (row["op"] as? JsonArray)?.map { it as? JsonArray }
            val reasons = ArrayList<String>()
            if (GearCatalog.resolveGear(code, row["op"] as? JsonArray) == null) reasons += "unknown_code"
            if (setCode == null || setCode !in sets) reasons += "unknown_set"
            if (grade == null || grade !in 1..5) reasons += "invalid_grade"
            val known = GearCatalog.STATS.keys
            val unknownStats = ops?.mapNotNull { statOf(it) }?.filter { it !in known }?.distinct()?.sorted() ?: emptyList()
            if (ops == null || ops.any { unknown(it) }) reasons += "unknown_stat"
            if (reasons.isEmpty()) continue
            total++
            for (reason in reasons) reasonCounts[reason] = (reasonCounts[reason] ?: 0) + 1
            val main = ops?.firstOrNull()
            val mainStat = main?.firstOrNull()?.let { (it as? JsonPrimitive)?.content }
            val mainBase = main?.getOrNull(1)
            val key = listOf(code, setCode, grade?.toString(), mainStat, mainBase?.let { (it as? JsonPrimitive)?.content },
                reasons.joinToString(","), unknownStats.joinToString(",")).map { it ?: "\u0000" }
            val group = groups.getOrPut(key) { Group(code, setCode, grade, mainStat, mainBase, reasons, unknownStats) }
            group.count++
            if (GearBlocks.truthy(row["storage"])) group.storage++ else group.inventory++
        }

        val items = groups.values.sortedWith(compareByDescending<Group> { it.count }.thenBy { it.code ?: "None" }.thenBy { it.set ?: "None" })
        val heroCodes = heroCounts.entries.sortedWith(compareByDescending<Map.Entry<String, Int>> { it.value }.thenBy { it.key })
        return buildJsonObject {
            put("skipped_items_total", total)
            put("by_reason", JsonObject(reasonCounts.entries.associate { it.key to JsonPrimitive(it.value) }))
            put("items", JsonArray(items.map { group ->
                buildJsonObject {
                    put("code", group.code?.let { JsonPrimitive(it) } ?: JsonNull)
                    put("set", group.set?.let { JsonPrimitive(it) } ?: JsonNull)
                    put("grade", group.grade?.let { JsonPrimitive(it) } ?: JsonNull)
                    put("main_stat", group.mainStat?.let { JsonPrimitive(it) } ?: JsonNull)
                    put("main_base", group.mainBase ?: JsonNull)
                    put("reasons", JsonArray(group.reasons.map { JsonPrimitive(it) }))
                    put("count", group.count)
                    put("inventory_count", group.inventory)
                    put("storage_count", group.storage)
                    if (group.unknownStats.isNotEmpty()) put("unknown_stats", JsonArray(group.unknownStats.map { JsonPrimitive(it) }))
                }
            }))
            put("skipped_heroes_total", heroCounts.values.sum())
            put("hero_codes", JsonObject(heroCodes.associate { it.key to JsonPrimitive(it.value) }))
        }
    }
}
