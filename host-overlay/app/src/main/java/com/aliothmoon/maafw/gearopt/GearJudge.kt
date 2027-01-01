package com.aliothmoon.maafw.gearopt

import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import java.security.MessageDigest

/** v0.3.12: e7gear's "보유 장비 일괄 판별" as the app runs it. The engine sits in the agent (agent/eabmobile/e7gear/) and is
 *  talked to through three files under the project's root: the tab writes `request.json`, the agent answers with
 *  `progress.json` and `results.jsonl`. This is the tab's side — the request, what comes back, and the words e7gear
 *  gives things (a judgment is shown with its own words, not with the ones the optimizer of this tab uses). */

/** The league the engine judges for: the site's `목표 실레나 등급`. */
enum class JudgeGrade(val key: String, val label: String) {
    Warlord("warlord", "워로드"), Emperor("emperor", "엠페러"), Legend("legend", "레전드");
}

/** The three tabs the engine's five kinds come out as. */
enum class JudgeTab(val key: String, val label: String) {
    Keep("keep", "보관할 장비"), BelowScore("below_score", "점수 미달 장비"), Dispose("dispose", "처분할 장비");
}

enum class JudgeSort(val key: String, val label: String) {
    Default("default", "판별 결과순"), Enhance("enhance", "강화 단계"), Rank("rank", "등급"), Substat("substat", "보조 능력치"),
    Level("level", "레벨"), Set("set", "세트"), Score("score", "장비 점수");
}

/** A hero the engine judged the gear good for. [attainment] in percent, null when it said none. */
@Serializable
data class JudgedHero(
    val name: String,
    val build: String = "",
    val action: String = "",
    val sets: String = "",
    val reason: String = "",
    val attainment: Double? = null,
)

/** What the agent answered of one gear, after the site's own sorting into the three tabs. [gear] tells the gear it was
 *  asked of from another with the same id (v0.3.12): a gear changed since is not the one that was judged. [category]
 *  null: the engine did not answer, and the gear is in none of the tabs, as on the site. */
@Serializable
data class JudgedGear(
    val id: String,
    val gear: String = "",
    val category: String? = null,
    val action: String = "",
    val tone: String = "",
    val classification: String? = null,
    val reason: String = "",
    val heroes: List<JudgedHero> = emptyList(),
    val nextStage: Int? = null,
    val growthAttainment: Double? = null,
)

/** The agent's `progress.json`: how far a judgment got. [status] is running, done, cancelled or failed. */
data class JudgeProgress(
    val fingerprint: String,
    val grade: String,
    /** The day the agent judges by: Korea's. */
    val judgedOn: String,
    val total: Int,
    val done: Int,
    val status: String,
    val keep: Int,
    val belowScore: Int,
    val dispose: Int,
    /** Why it failed, in its words. */
    val message: String? = null,
    /** The agent's `run`: which judgment wrote it. What stood in the file before a judgment was asked for was written
     *  by an earlier one, and is told by it. */
    val run: String? = null,
)

/** A judgment as the tab keeps it: what is on disk beside the request, in the app's own file. */
@Serializable
data class Judgment(
    val grade: String,
    val fingerprint: String,
    val judgedOn: String,
    val status: String,
    val total: Int,
    val done: Int,
    val message: String? = null,
    val results: List<JudgedGear> = emptyList(),
)

/** e7gear's name of a set. */
val GearSet.judged: String
    get() = when (this) {
        GearSet.Health -> "체력"
        GearSet.Defense -> "방어"
        GearSet.Attack -> "공격"
        GearSet.Speed -> "속도"
        GearSet.Critical -> "치명"
        GearSet.Hit -> "적중"
        GearSet.Destruction -> "파멸"
        GearSet.Lifesteal -> "흡혈"
        GearSet.Counter -> "반격"
        GearSet.Resist -> "저항"
        GearSet.Unity -> "협공"
        GearSet.Rage -> "분노"
        GearSet.Immunity -> "면역"
        GearSet.Penetration -> "관통"
        GearSet.Revenge -> "복수"
        GearSet.Injury -> "상처"
        GearSet.Protection -> "수호"
        GearSet.Torrent -> "격류"
        GearSet.Reversal -> "역습"
        GearSet.Riposte -> "응수"
        GearSet.Warfare -> "개전"
        GearSet.Pursuit -> "추격"
        GearSet.Weakening -> "약화"
        GearSet.Fervor -> "혼신"
    }

/** e7gear's name of a stat; null for one a gear cannot carry there. */
val StatType.judged: String?
    get() = when (this) {
        StatType.Attack -> "공격력"
        StatType.AttackPercent -> "공격력%"
        StatType.Health -> "생명력"
        StatType.HealthPercent -> "생명력%"
        StatType.Defense -> "방어력"
        StatType.DefensePercent -> "방어력%"
        StatType.Speed -> "속도"
        StatType.CriticalHitChancePercent -> "치명확률%"
        StatType.CriticalHitDamagePercent -> "치명피해%"
        StatType.EffectivenessPercent -> "효과적중%"
        StatType.EffectResistancePercent -> "효과저항%"
        StatType.Dac -> null
    }

object GearJudge {
    /** The app asks for at most this many gears at a time, as the agent takes. */
    const val MOST_ITEMS = 20_000
    /** The site judges gear of level 85 or more only. */
    const val LEAST_LEVEL = 85

    private val json = Json
    private val RANKS = mapOf("Normal" to "일반", "Good" to "고급", "Rare" to "희귀", "Heroic" to "영웅", "Epic" to "전설")

    /** The gears that are judged, in the order of the box. */
    fun judged(gears: List<Gear>): List<Gear> = gears.filter { it.level >= LEAST_LEVEL }

    /** One gear as the agent is asked of it: what the app writes into a file. */
    fun item(gear: Gear): JsonObject = FribbelsFormat.item(gear)

    fun items(gears: List<Gear>): List<JsonObject> = gears.map(::item)

    fun text(item: JsonObject): String = json.encodeToString(JsonObject.serializer(), item)

    /** e7gear's name of a rank; one it has no name for is shown as the file says it, and none at all is said so. */
    fun rankLabel(rank: String): String = RANKS[rank] ?: rank.ifBlank { "등급 정보 없음" }

    fun sha256(text: String): String = hex(MessageDigest.getInstance("SHA-256").digest(text.toByteArray(Charsets.UTF_8)))

    private fun hex(bytes: ByteArray): String = bytes.joinToString("") { "%02x".format(it) }

    /** What tells the gear asked of from another with the same id. */
    fun gearHash(gear: Gear): String = sha256(text(item(gear)))

    /** What tells the gears of a box apart ([byGear], by id) and the box from another ([box]). */
    class Told(val byGear: Map<String, String>, val box: String)

    /** [Told] of the gears that would be judged of [gears]. It takes a moment for a large box: it is made off the main
     *  thread. */
    fun told(gears: List<Gear>): Told {
        val judged = judged(gears)
        val items = items(judged)
        return Told(judged.mapIndexed { index, gear -> gear.id to sha256(text(items[index])) }.toMap(), fingerprint(items))
    }

    /** What tells one box from another: the gears asked of, all of them. Neither the grade nor asking to judge again
     *  is any part of it — those make the agent judge the same box again, not another box. */
    fun fingerprint(items: List<JsonObject>): String {
        val digest = MessageDigest.getInstance("SHA-256")
        for (item in items) {
            digest.update(text(item).toByteArray(Charsets.UTF_8))
            digest.update(byteArrayOf('\n'.code.toByte()))
        }
        return hex(digest.digest())
    }

    /** The request the agent reads (`read_request` of agent/eabmobile/e7gear/runner.py): `{"version": 1, "grade",
     *  "fingerprint", "items": [...]}`, and `fresh` when the box is to be judged again rather than given back what was
     *  judged today. */
    fun request(gears: List<Gear>, grade: JudgeGrade, fresh: Boolean): String {
        val asked = items(judged(gears))
        val fields = LinkedHashMap<String, JsonElement>()
        fields["version"] = JsonPrimitive(1)
        fields["grade"] = JsonPrimitive(grade.key)
        fields["fingerprint"] = JsonPrimitive(fingerprint(asked))
        if (fresh) fields["fresh"] = JsonPrimitive(true)
        fields["items"] = JsonArray(asked)
        return json.encodeToString(JsonObject.serializer(), JsonObject(fields))
    }

    /** The agent's progress; null when there is none, when it is not whole, or when it is of another version. */
    fun readProgress(text: String?): JudgeProgress? {
        val root = readObject(text) ?: return null
        if (root.int("version") != 1) return null
        val fingerprint = root.string("fingerprint")?.takeIf { it.isNotBlank() } ?: return null
        val counts = root["counts"] as? JsonObject
        return JudgeProgress(
            fingerprint = fingerprint,
            grade = root.string("grade") ?: return null,
            judgedOn = root.string("judged_on") ?: "",
            total = root.int("total") ?: return null,
            done = root.int("done") ?: return null,
            status = root.string("status") ?: return null,
            keep = counts.int("keep") ?: 0,
            belowScore = counts.int("below_score") ?: 0,
            dispose = counts.int("dispose") ?: 0,
            message = root.string("message"),
            run = root.word("run"),
        )
    }

    /** The agent's results, a line a gear. [items] are the gears asked of: each line gets what tells its gear. A line
     *  cut off half way (the agent dying as it wrote) ends them, and so does anything that is not a gear's line. */
    fun readResults(text: String?, items: List<JsonObject>): List<JudgedGear> {
        val asked = HashMap<String, String>()
        for (item in items) item.string("id")?.let { asked.putIfAbsent(it, sha256(text(item))) }
        val results = ArrayList<JudgedGear>()
        for (line in text.orEmpty().split('\n')) {
            val root = readObject(line) ?: break
            val id = root.string("id") ?: break
            results.add(
                JudgedGear(
                    id = id,
                    gear = asked[id] ?: "",
                    category = root.string("category"),
                    action = root.string("action") ?: "",
                    tone = root.string("tone") ?: "",
                    classification = root.string("classification"),
                    reason = root.string("reason") ?: "",
                    heroes = (root["heroes"] as? JsonArray)?.mapNotNull { it as? JsonObject }?.map {
                        JudgedHero(it.string("name") ?: "", it.string("build") ?: "", it.string("action") ?: "", it.string("sets") ?: "",
                                   it.string("reason") ?: "", it.number("attainment"))
                    } ?: emptyList(),
                    nextStage = root.int("next_stage"),
                    growthAttainment = root.number("growth_attainment"),
                ),
            )
        }
        return results
    }

    /** What is on disk, as one judgment. Null without a progress. The results are read with the gears of the request
     *  they lie beside only when that request is the one the progress tells of, and no further than the progress says
     *  the judgment got. */
    fun read(request: String?, progress: String?, results: String?): Judgment? = of(request, readProgress(progress), results)

    /** The same, of a progress that was read already. */
    fun of(request: String?, progress: JudgeProgress?, results: String?): Judgment? {
        val state = progress ?: return null
        val asked = readObject(request)
        if (asked?.string("fingerprint") != state.fingerprint) return null
        val items = (asked["items"] as? JsonArray)?.mapNotNull { it as? JsonObject } ?: emptyList()
        return judgment(state, readResults(results, items).take(state.done.coerceAtLeast(0)))
    }

    fun judgment(progress: JudgeProgress, results: List<JudgedGear>): Judgment =
        Judgment(progress.grade, progress.fingerprint, progress.judgedOn, progress.status, progress.total, progress.done, progress.message, results)

    /** A whole JSON object, or null. */
    private fun readObject(text: String?): JsonObject? =
        text?.takeIf { it.isNotBlank() }?.let { runCatching { json.parseToJsonElement(it) }.getOrNull() } as? JsonObject

    private fun JsonObject?.int(key: String): Int? = (this?.get(key) as? JsonPrimitive)?.takeUnless { it is JsonNull || it.isString }?.intOrNull

    private fun JsonObject?.number(key: String): Double? = (this?.get(key) as? JsonPrimitive)?.takeUnless { it is JsonNull || it.isString }?.doubleOrNull

    private fun JsonObject?.string(key: String): String? = (this?.get(key) as? JsonPrimitive)?.takeUnless { it is JsonNull }?.content

    /** What a file says in a word — a string that is not empty; anything else is nothing said. */
    private fun JsonObject?.word(key: String): String? = (this?.get(key) as? JsonPrimitive)?.takeIf { it.isString }?.content?.takeIf { it.isNotEmpty() }
}
