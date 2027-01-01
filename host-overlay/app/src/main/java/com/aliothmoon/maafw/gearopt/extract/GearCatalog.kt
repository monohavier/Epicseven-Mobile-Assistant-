package com.aliothmoon.maafw.gearopt.extract

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.put
import java.io.File
import java.io.FileOutputStream
import java.lang.Math.rint
import java.nio.file.Files
import java.nio.file.StandardCopyOption

/** v0.3.14. How an item code becomes a slot and a level, and a hero a name (설계 §9.5) — the server's catalog overlay
 *  first, then the static tables ([GearTables]), then fourteen code families, then the main stat; written again from
 *  EAB's `gear_format.py` and `gear_catalog_sync.py`. */
object GearCatalog {
    data class HeroName(val en: String, val ko: String?)

    data class SetName(val en: String, val ko: String)

    /** What the server's `/v1/catalog` adds: put before the static tables wherever a code is asked for. */
    data class Overlay(
        val heroes: Map<String, HeroName> = emptyMap(),
        val gear: Map<String, Pair<String, Int>> = emptyMap(),
        val sets: Map<String, SetName> = emptyMap(),
    ) {
        companion object { val EMPTY = Overlay() }
    }

    val SLOTS = linkedMapOf("weapon" to "Weapon", "helm" to "Helmet", "armor" to "Armor", "neck" to "Necklace", "ring" to "Ring", "boot" to "Boots")
    private val SLOT_LETTERS = mapOf('w' to "weapon", 'h' to "helm", 'a' to "armor", 'n' to "neck", 'r' to "ring", 'b' to "boot")
    val RANKS = listOf("Normal", "Good", "Rare", "Heroic", "Epic")
    val STATS = linkedMapOf(
        "att" to "Attack", "def" to "Defense", "max_hp" to "Health", "speed" to "Speed",
        "att_rate" to "AttackPercent", "def_rate" to "DefensePercent", "max_hp_rate" to "HealthPercent",
        "res" to "EffectResistancePercent", "acc" to "EffectivenessPercent",
        "cri" to "CriticalHitChancePercent", "cri_dmg" to "CriticalHitDamagePercent",
        "coop" to "DualAttackChancePercent",
    )

    /** The set codes the decode server names → the Fribbels set names, as the box knows them. */
    val SETS: Map<String, String> = linkedMapOf(
        "set_acc" to "HitSet", "set_att" to "AttackSet", "set_coop" to "UnitySet", "set_counter" to "CounterSet",
        "set_cri_dmg" to "DestructionSet", "set_cri" to "CriticalSet", "set_immune" to "ImmunitySet", "set_max_hp" to "HealthSet",
        "set_penetrate" to "PenetrationSet", "set_rage" to "RageSet", "set_res" to "ResistSet", "set_revenge" to "RevengeSet",
        "set_scar" to "InjurySet", "set_speed" to "SpeedSet", "set_vampire" to "LifestealSet", "set_shield" to "ProtectionSet",
        "set_torrent" to "TorrentSet", "set_revenant" to "ReversalSet", "set_riposte" to "RiposteSet", "set_chase" to "PursuitSet",
        "set_opener" to "WarfareSet", "set_weak" to "WeakeningSet", "set_might" to "FervorSet", "set_def" to "DefenseSet",
    )

    private val ALLOWED_MAIN = mapOf(
        "weapon" to setOf("att"),
        "helm" to setOf("max_hp"),
        "armor" to setOf("def"),
        "neck" to setOf("att", "att_rate", "def", "def_rate", "max_hp", "max_hp_rate", "cri", "cri_dmg"),
        "ring" to setOf("att", "att_rate", "def", "def_rate", "max_hp", "max_hp_rate", "acc", "res"),
        "boot" to setOf("att", "att_rate", "def", "def_rate", "max_hp", "max_hp_rate", "speed"),
    )

    private fun family(regex: String, level: (reforged: Boolean) -> Int) =
        Regex(regex) to { match: MatchResult -> slotOf(match) to level(match.groupValues[2].isNotEmpty()) }

    private fun slotOf(match: MatchResult): String = SLOT_LETTERS.getValue(match.groupValues[1][0])

    /** The fourteen families of item codes EAB knows: (slot letter, level). */
    private val FAMILIES: List<Pair<Regex, (MatchResult) -> Pair<String, Int>>> = listOf(
        family("^e(?:c[bdgpqw]|d[bdgw])6([whanrb])(?:_craft)?(?:_chaos)?(_u)?$") { if (it) 90 else 85 },
        Regex("^e(?:c[bdgpqw]|d[bdgw])5([whanrb])(?:_craft)?(?:_chaos)?$") to { m -> slotOf(m) to 70 },
        Regex("^e(?:c[bdgpqw]|d[bdgw])4([whanrb])(?:_craft)?$") to { m -> slotOf(m) to 55 },
        family("^esp[a-z]+(?:_[a-z]+)?6([whanrb])\\d*(?:_craft)?(?:_chaos)?(_u)?$") { if (it) 90 else 85 },
        family("^eal85([whanrb])(_u)?$") { if (it) 90 else 85 },
        Regex("^(?:eah|ela|ees|ewc)\\d+([whanrb])$") to { m -> slotOf(m) to 88 },
        Regex("^eeu[12]([whanrb])$") to { m -> slotOf(m) to 80 },
        Regex("^evu6([whanrb])$") to { m -> slotOf(m) to 80 },
        Regex("^eus5([whanrb])$") to { m -> slotOf(m) to 71 },
        Regex("^eus6([whanrb])$") to { m -> slotOf(m) to 85 },
        Regex("^etu(?:9|10)([whanrb])$") to { m -> slotOf(m) to 70 },
        Regex("^emp\\d+_([whanrb])$") to { m -> slotOf(m) to 88 },
        Regex("^ecep_([whanrb])$") to { m -> slotOf(m) to 88 },
        Regex("^econ[a-z]+_\\d+([whanrb])_[as]$") to { m -> slotOf(m) to 88 },
    )

    private val SUFFIX = Regex("(?:_(?:craft|chaos|u\\d*))+$")
    private val CONSTELLATION_END = Regex("\\d[whanrb]_[as]$")
    private val SLOT_END = Regex("[\\d_]([whanrb])\\d?$")

    @Volatile
    private var active: Overlay? = null

    /** The overlay in use; empty until one is put. */
    fun setOverlay(overlay: Overlay?) { active = overlay ?: Overlay.EMPTY }

    val overlay: Overlay get() = active ?: Overlay.EMPTY

    /** Slot and level of an item: the overlay, the table, a family, or — when the gear's `op` array is given — the
     *  code's letter and the main stat (its first option). Null when nothing knows the code. */
    fun resolveGear(code: String?, ops: JsonArray? = null): Pair<String, Int>? {
        if (code != null) {
            overlay.gear[code]?.let { return it }
            GearTables.GEAR[code]?.let { return it }
            for ((pattern, resolve) in FAMILIES) pattern.matchAt(code, 0)?.let { return resolve(it) }
        }
        if (ops != null) return fromMainStat(code, ops)
        return null
    }

    private fun slotFromCode(code: String?): String? {
        if (code == null || !code.startsWith("e") || code.length < 3) return null
        var text = SUFFIX.replace(code, "")
        if (CONSTELLATION_END.containsMatchIn(text)) text = text.dropLast(2)
        return SLOT_END.find(text)?.let { SLOT_LETTERS[it.groupValues[1][0]] }
    }

    private fun fromMainStat(code: String?, ops: JsonArray): Pair<String, Int>? {
        val slot = slotFromCode(code) ?: return null
        val main = ops.firstOrNull() as? JsonArray ?: return null
        if (main.size < 2) return null
        val stat = (main[0] as? JsonPrimitive)?.takeIf { it.isString }?.content ?: return null
        if (stat !in ALLOWED_MAIN.getValue(slot)) return null
        val base = (main[1] as? JsonPrimitive)?.takeIf { !it.isString }?.doubleOrNull?.takeIf { it.isFinite() && it > 0 } ?: return null
        return levelFromMain(code, stat, base)?.let { slot to it }
    }

    /** The level the main stat's base value says: the thresholds of EAB's table, each read from its source. */
    private fun levelFromMain(code: String?, stat: String, base: Double): Int? {
        val reforged = code?.endsWith("_u") == true
        val top = if (reforged) 90 else 88
        return when (stat) {
            "att" -> threshold(base, 105.0 to 90, 103.0 to 88, 100.0 to 85, 95.0 to 80, 93.0 to 75, 90.0 to 71, 88.0 to 70, 85.0 to 67) { scaled(base, 100.0) }
            "max_hp" -> threshold(base, 567.0 to 90, 553.0 to 88, 540.0 to 85, 513.0 to 80, 499.0 to 75, 486.0 to 71, 472.0 to 70, 459.0 to 67) { scaled(base, 540.0) }
            "def" -> threshold(base, 62.0 to top, 60.0 to 85, 57.0 to 80, 55.0 to 75, 52.0 to 70) { scaled(base, 60.0) }
            "att_rate", "def_rate", "max_hp_rate", "acc", "res" -> threshold(base, 0.125 to top, 0.115 to 85, 0.105 to 71, 0.095 to 70, 0.085 to 57) { 55 }
            "cri" -> threshold(base, 0.115 to top, 0.105 to 85, 0.095 to 78) { 70 }
            "cri_dmg" -> threshold(base, 0.135 to top, 0.125 to 85, 0.115 to 78) { 70 }
            "speed" -> threshold(base, 9.0 to top, 8.0 to 85, 7.0 to 70) { 55 }
            else -> null
        }
    }

    private inline fun threshold(base: Double, vararg steps: Pair<Double, Int>, below: () -> Int): Int {
        for ((limit, level) in steps) if (base >= limit) return level
        return below()
    }

    /** Below the lowest threshold: the base's share of the level-85 base, as a whole number (a half to the even). */
    private fun scaled(base: Double, full: Double): Int = rint(base * 85 / full).toInt().coerceIn(1, 85)

    /** The catalog's English name of a hero; or its own code when the code says it is playable (`c…`) or it wears
     *  something; null when it is nothing the file should keep — a unit with no code has no name (v0.3.15: one that
     *  wore something was written under an empty one; EAB's `code and …` refuses it). */
    fun resolveHeroName(unit: JsonObject, equippedIds: Set<String>): String? {
        val code = unit.text("code")
        if (code != null && code.isNotEmpty()) {
            overlay.heroes[code]?.let { return it.en }
            GearTables.HEROES[code]?.let { return it }
            if (code.startsWith("c") || unit.idText() in equippedIds) return code
        }
        return null
    }

    /** A Guardian (a code starting with `s` that no table knows) that wears nothing: not a hero, and not one to miss. */
    fun isGuardianUnit(unit: JsonObject, equippedIds: Set<String>): Boolean {
        val code = unit.text("code") ?: return false
        return code.startsWith("s") && !GearTables.HEROES.containsKey(code) && !overlay.heroes.containsKey(code) && unit.idText() !in equippedIds
    }

    /** The set codes the server may name → the Fribbels set names, the overlay's before the table's. */
    fun activeSets(): Map<String, String> {
        val merged = LinkedHashMap(SETS)
        for ((key, meta) in overlay.sets) merged[key] = meta.en
        return merged
    }

    private val HERO_CODE = Regex("^c[0-9]{4,6}$")
    private val SET_CODE = Regex("^set_[a-z0-9_]+$")

    /** The catalog document as an overlay — every entry taken only in its whole shape; null when the document is not
     *  one (`schema_version` 1 and a `heroes` object) or says nothing at all. */
    fun validateCatalog(data: JsonElement?): Overlay? {
        val root = data as? JsonObject ?: return null
        if ((root["schema_version"] as? JsonPrimitive)?.takeIf { !it.isString }?.doubleOrNull != 1.0) return null
        val rawHeroes = root["heroes"] as? JsonObject ?: return null
        val heroes = LinkedHashMap<String, HeroName>()
        for ((code, entry) in rawHeroes) {
            val meta = entry as? JsonObject ?: continue
            if (!HERO_CODE.matches(code)) continue
            val en = meta.text("en")?.trim()?.takeIf { it.isNotEmpty() } ?: continue
            heroes[code] = HeroName(en, meta.text("ko")?.trim()?.takeIf { it.isNotEmpty() })
        }
        val gear = LinkedHashMap<String, Pair<String, Int>>()
        val rawGear = root["gear"]
        if (rawGear != null && rawGear !is JsonNull) {
            val entries = rawGear as? JsonObject ?: return null
            for ((code, meta) in entries) {
                val pair = meta as? JsonArray ?: continue
                if (code.isEmpty() || pair.size != 2) continue
                val slot = (pair[0] as? JsonPrimitive)?.takeIf { it.isString }?.content ?: continue
                val level = (pair[1] as? JsonPrimitive)?.takeUnless { it.isString }?.intOrNull ?: continue
                if (slot in SLOT_LETTERS.values && level in 1..100) gear[code] = slot to level
            }
        }
        val sets = LinkedHashMap<String, SetName>()
        val rawSets = root["sets"]
        if (rawSets != null && rawSets !is JsonNull) {
            val entries = rawSets as? JsonObject ?: return null
            for ((key, meta) in entries) {
                val entry = meta as? JsonObject ?: continue
                if (!SET_CODE.matches(key)) continue
                val en = entry.text("en")?.takeIf { it.endsWith("Set") }?.trim() ?: continue
                val ko = entry.text("ko")?.trim()?.takeIf { it.isNotEmpty() } ?: continue
                sets[key] = SetName(en, ko)
            }
        }
        if (heroes.isEmpty() && gear.isEmpty() && sets.isEmpty()) return null
        return Overlay(heroes, gear, sets)
    }

    private fun JsonObject.text(key: String): String? = (this[key] as? JsonPrimitive)?.takeIf { it.isString }?.content

    /** The game's own number of a unit, as text — `str(unit.get("id"))` in EAB: a missing one reads "None". */
    private fun JsonObject.idText(): String = (this["id"] as? JsonPrimitive)?.content ?: "None"

    // ---- the overlay's cache: what the server answered last, kept with its ETag (EAB's `catalog-cache.json`) ----

    /** The kept catalog and its ETag; both null when there is none or it is not one. */
    fun readCache(file: File): Pair<String?, Overlay?> {
        val root = try { Json.parseToJsonElement(file.readText()) as? JsonObject } catch (e: Exception) { null } ?: return null to null
        val etag = (root["etag"] as? JsonPrimitive)?.takeIf { it.isString }?.content
        return etag to validateCatalog(root["catalog"])
    }

    /** The catalog as it came, with its ETag, in place of whatever was there — written beside and moved over. */
    fun writeCache(file: File, etag: String?, catalog: JsonElement) {
        val folder = file.absoluteFile.parentFile
        folder?.mkdirs()
        val payload = Json.encodeToString(JsonObject.serializer(), buildJsonObject {
            put("etag", etag?.let { JsonPrimitive(it) } ?: JsonNull)
            put("catalog", catalog)
        }).toByteArray(Charsets.UTF_8)
        val temp = File.createTempFile("catalog-", ".tmp", folder)
        try {
            FileOutputStream(temp).use { stream ->
                stream.write(payload)
                stream.fd.sync()
            }
            Files.move(temp.toPath(), file.toPath(), StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE)
        } finally {
            temp.delete()
        }
    }

    /** Asks for the catalog with the ETag of what is kept (a 304 keeps it, a 200 replaces it when it is a catalog), and
     *  puts the kept one in use when the answer is nothing usable. Never raises, as EAB's refresh never does. Whether
     *  an overlay is in use. */
    fun refresh(fetch: (etag: String?) -> CatalogFetch, cacheFile: File?): Boolean {
        val (etag, cached) = if (cacheFile == null) null to null else readCache(cacheFile)
        try {
            val answer = fetch(etag)
            if (answer.status == 304 && cached != null) {
                setOverlay(cached)
                return true
            }
            if (answer.status == 200 && answer.raw != null && answer.raw.isNotEmpty()) {
                val parsed = Json.parseToJsonElement(answer.raw.decodeToString())
                val validated = validateCatalog(parsed)
                if (validated != null) {
                    cacheFile?.let { writeCache(it, answer.etag, parsed) }
                    setOverlay(validated)
                    return true
                }
            }
        } catch (e: Exception) {
            // the best effort: what is kept is used below
        }
        cached?.let { setOverlay(it) }
        return false
    }
}
