package com.aliothmoon.maafw.gearopt

import com.aliothmoon.maafw.gearopt.TestGears.gear
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** v0.3.12: the request the gear tab writes for the agent, what the agent writes back, and the names e7gear gives
 *  things (its judgment is shown with its own words). The agent's side of the same files is in the Python tests. */
class GearJudgeTest {
    private val ring = gear("7", Slot.Ring, GearSet.Speed, StatType.AttackPercent to 60.0, StatType.Speed to 20.0, StatType.CriticalHitChancePercent to 15.0)
    private val boots = gear("b", Slot.Boots, GearSet.Health, StatType.Health to 2970.0)
    private val low = gear("low", Slot.Weapon, GearSet.Attack, StatType.Attack to 100.0).copy(level = 70, enhance = 9)

    private fun root(text: String): JsonObject = Json.parseToJsonElement(text).jsonObject

    private fun fingerprint(text: String): String = root(text)["fingerprint"]!!.jsonPrimitive.content

    private val progressText =
        """{"version": 1, "fingerprint": "abc", "grade": "warlord", "judged_on": "2026-12-13", "total": 600, "done": 123, "status": "running",
            "counts": {"keep": 100, "below_score": 3, "dispose": 20}}"""

    @Test
    fun onlyGearOfLevel85OrMoreIsAskedAbout() {
        assertEquals(listOf(ring, boots), GearJudge.judged(listOf(ring, low, boots)))
        assertEquals(listOf(low.copy(level = 85)), GearJudge.judged(listOf(low, low.copy(level = 85))))   // level 85 itself is judged
    }

    @Test
    fun theRequestIsWhatTheAgentReads() {
        val text = GearJudge.request(listOf(ring, low, boots), JudgeGrade.Emperor, fresh = false)
        val asked = root(text)
        assertEquals(listOf("version", "grade", "fingerprint", "items"), asked.keys.toList())   // nothing is sent of what was not asked
        assertEquals(1, asked["version"]!!.jsonPrimitive.int)
        assertEquals("emperor", asked["grade"]!!.jsonPrimitive.content)
        assertEquals(64, fingerprint(text).length)
        // an item is what the app writes into a file, the same text — so that the site, given the file, judges the same gear
        val items = asked["items"]!!.jsonArray
        val written = Json.parseToJsonElement(FribbelsFormat.write(Box(gears = listOf(ring, boots)))).jsonObject["items"]!!.jsonArray
        assertEquals(written, items)                                                        // the weapon under level 85 is not asked about
        assertEquals(fingerprint(text), GearJudge.fingerprint(items.map { it.jsonObject }))
    }

    @Test
    fun aGearChangedIsAnotherBoxAndTheGradeIsNoPartOfIt() {
        val box = listOf(ring, boots)
        val was = fingerprint(GearJudge.request(box, JudgeGrade.Warlord, fresh = false))
        assertEquals(was, fingerprint(GearJudge.request(box, JudgeGrade.Legend, fresh = false)))
        assertEquals(was, fingerprint(GearJudge.request(box, JudgeGrade.Warlord, fresh = true)))
        for (changed in listOf(
            listOf(ring.copy(enhance = 14), boots),
            listOf(ring, boots.copy(marks = GearMarks(locked = true))),
            listOf(ring.copy(substats = ring.substats.drop(1)), boots),
            listOf(boots, ring),
        )) {
            assertNotEquals(was, fingerprint(GearJudge.request(changed, JudgeGrade.Warlord, fresh = false)))
        }
    }

    @Test
    fun aRequestAskedToJudgeAgainSaysSo() {
        val asked = root(GearJudge.request(listOf(boots), JudgeGrade.Warlord, fresh = true))
        assertEquals(listOf("version", "grade", "fingerprint", "fresh", "items"), asked.keys.toList())
        assertEquals(true, asked["fresh"]!!.jsonPrimitive.content.toBoolean())
    }

    @Test
    fun aGearIsToldFromAnotherByEverythingTheAgentIsAskedOfIt() {
        val was = GearJudge.gearHash(ring)
        assertEquals(was, GearJudge.gearHash(ring.copy(equippedById = null)))
        assertNotEquals(was, GearJudge.gearHash(ring.copy(enhance = 14)))
        assertNotEquals(was, GearJudge.gearHash(ring.copy(equippedById = "hero-1")))
        assertNotEquals(was, GearJudge.gearHash(ring.copy(marks = GearMarks(locked = true))))
        assertNotEquals(was, GearJudge.gearHash(boots))
    }

    @Test
    fun progressIsReadAndAnythingElseIsNothing() {
        val progress = GearJudge.readProgress(progressText)!!
        assertEquals(JudgeProgress("abc", "warlord", "2026-12-13", 600, 123, "running", 100, 3, 20, null), progress)
        val failed = GearJudge.readProgress(
            """{"version": 1, "fingerprint": "abc", "grade": "warlord", "judged_on": "2026-12-13", "total": 4, "done": 0, "status": "failed",
                "counts": {"keep": 0, "below_score": 0, "dispose": 0}, "message": "메모리가 부족해 판별을 시작하지 못했습니다."}""",
        )!!
        assertEquals("메모리가 부족해 판별을 시작하지 못했습니다.", failed.message)
        for (nothing in listOf(null, "", "{half", "[]", """{"version": 2, "fingerprint": "abc"}""", """{"total": 4}""")) {
            assertNull(nothing, GearJudge.readProgress(nothing))
        }
        // which judgment wrote it: a word; anything else says nothing
        assertNull(progress.run)
        assertEquals("run-7", GearJudge.readProgress(progressText.dropLast(1) + ", \"run\": \"run-7\"}")!!.run)
        assertNull(GearJudge.readProgress(progressText.dropLast(1) + ", \"run\": 7}")!!.run)
        assertNull(GearJudge.readProgress(progressText.dropLast(1) + ", \"run\": \"\"}")!!.run)
    }

    @Test
    fun aProgressOfAnotherVersionIsNothingHoweverWholeItIs() {
        val asked = GearJudge.request(listOf(ring, boots), JudgeGrade.Warlord, fresh = false)
        val ofThatVersion = """, "fingerprint": "${fingerprint(asked)}", "grade": "warlord", "judged_on": "2026-12-13", "total": 2, "done": 2, "status": "done",
            "counts": {"keep": 2, "below_score": 0, "dispose": 0}}"""
        val results = """{"id": "7", "category": "keep"}""" + "\n" + """{"id": "b", "category": "keep"}""" + "\n"
        assertNull(GearJudge.readProgress("""{"version": 2$ofThatVersion"""))
        assertNull(GearJudge.read(asked, """{"version": 2$ofThatVersion""", results))            // what says it is another version's is not gone by
        assertEquals(2, GearJudge.read(asked, """{"version": 1$ofThatVersion""", results)!!.results.size)
    }

    @Test
    fun noMoreResultsAreTakenThanTheProgressSaysWereJudged() {
        val asked = GearJudge.request(listOf(ring, boots), JudgeGrade.Warlord, fresh = false)
        val half = """{"version": 1, "fingerprint": "${fingerprint(asked)}", "grade": "warlord", "judged_on": "2026-12-13", "total": 2, "done": 1, "status": "cancelled",
            "counts": {"keep": 1, "below_score": 0, "dispose": 0}}"""
        val writtenOn = """{"id": "7", "category": "keep"}""" + "\n" + """{"id": "b", "category": "dispose"}""" + "\n"   // written on past where the judgment is said to have got
        val judgment = GearJudge.read(asked, half, writtenOn)!!
        assertEquals(listOf("7"), judgment.results.map { it.id })
    }

    @Test
    fun resultsAreReadALineAGearAndAHalfWrittenLineEndsThem() {
        val hero = """{"name": "혼돈의 로자리아", "build": "반격 탱커", "action": "보관 추천", "sets": "반격+생명", "reason": "이유", "attainment": 71.5}"""
        val text = listOf(
            """{"id": "7", "category": "keep", "action": "보관 추천", "tone": "keep", "classification": "recommend", "reason": "근거", "heroes": [$hero], "next_stage": 12, "gap": -3.5}""",
            """{"id": "b", "category": "dispose", "action": "처분 후보", "tone": "stop", "reason": "공통 유효옵 기준 미달", "heroes": [{"name": "에스텔", "build": "", "action": "보류", "sets": "", "reason": "", "attainment": null}]}""",
            """{"id": "x", "skipped": true}""",
            """{"id": "half", "categ""",                                            // cut off as it was written
            """{"id": "9", "category": "keep"}""",                                // what came after it is not to be trusted either
        ).joinToString("\n")
        val items = GearJudge.items(listOf(ring, boots))
        val results = GearJudge.readResults(text, items)
        assertEquals(listOf("7", "b", "x"), results.map { it.id })
        assertEquals(
            JudgedGear("7", GearJudge.gearHash(ring), "keep", "보관 추천", "keep", "recommend", "근거",
                       listOf(JudgedHero("혼돈의 로자리아", "반격 탱커", "보관 추천", "반격+생명", "이유", 71.5)), nextStage = 12),
            results[0],
        )
        assertEquals(GearJudge.gearHash(boots), results[1].gear)
        assertEquals(JudgedHero("에스텔", "", "보류", "", "", null), results[1].heroes.single())
        assertNull(results[2].category)                                     // the engine did not answer: in none of the tabs
        assertEquals("", results[2].gear)                                    // and it was not among the gears asked about
        assertEquals(emptyList<JudgedGear>(), GearJudge.readResults(null, items))
    }

    @Test
    fun theJudgmentOfAProgressAndItsResultsSaysHowFarItGot() {
        val progress = GearJudge.readProgress(
            """{"version": 1, "fingerprint": "abc", "grade": "legend", "judged_on": "2026-12-14", "total": 3, "done": 2, "status": "cancelled",
                "counts": {"keep": 1, "below_score": 0, "dispose": 1}}""",
        )!!
        val results = GearJudge.readResults("""{"id": "7", "category": "keep"}""" + "\n" + """{"id": "b", "category": "dispose"}""" + "\n", GearJudge.items(listOf(ring, boots)))
        val judgment = GearJudge.judgment(progress, results)
        assertEquals(Judgment("legend", "abc", "2026-12-14", "cancelled", 3, 2, null, results), judgment)
        // what came back from the agent's files goes into the app's own file and back
        val kept = Json { encodeDefaults = true }.encodeToString(Judgment.serializer(), judgment)
        assertEquals(judgment, Json.decodeFromString(Judgment.serializer(), kept))
    }

    @Test
    fun whatIsOnDiskIsOneJudgmentOnlyWhenTheRequestTheProgressAndTheResultsAgree() {
        val request = GearJudge.request(listOf(ring, boots), JudgeGrade.Warlord, fresh = false)
        val fingerprint = fingerprint(request)
        val progress = """{"version": 1, "fingerprint": "$fingerprint", "grade": "warlord", "judged_on": "2026-12-13", "total": 2, "done": 2, "status": "done",
            "counts": {"keep": 1, "below_score": 0, "dispose": 1}}"""
        val results = """{"id": "7", "category": "keep"}""" + "\n" + """{"id": "b", "category": "dispose"}""" + "\n"
        val judgment = GearJudge.read(request, progress, results)!!
        assertEquals(Judgment("warlord", fingerprint, "2026-12-13", "done", 2, 2, null, judgment.results), judgment)
        assertEquals(GearJudge.gearHash(ring), judgment.results[0].gear)
        // the results are of the request they lie beside; a line of a gear that was not asked about has no gear
        val stranger = GearJudge.read(request, progress, """{"id": "7", "category": "keep"}""" + "\n" + """{"id": "zz", "category": "keep"}""")!!
        assertEquals(listOf("7", "zz"), stranger.results.map { it.id })
        assertEquals("", stranger.results[1].gear)
        // a progress of another request is not this request's, and no progress is no judgment
        assertNull(GearJudge.read(request, progress.replace(fingerprint, "f".repeat(64)), results))
        assertNull(GearJudge.read(request, null, results))
        assertNull(GearJudge.read(null, null, null))
    }

    @Test
    fun theNamesAreE7gears() {
        for (set in GearSet.entries) assertTrue(set.name, set.judged.isNotBlank())
        assertEquals("체력", GearSet.Health.judged)
        assertEquals("파멸", GearSet.Destruction.judged)
        assertEquals("혼신", GearSet.Fervor.judged)
        assertEquals(24, GearSet.entries.map { it.judged }.toSet().size)
        assertEquals("공격력%", StatType.AttackPercent.judged)
        assertEquals("치명확률%", StatType.CriticalHitChancePercent.judged)
        assertEquals("효과적중%", StatType.EffectivenessPercent.judged)
        assertEquals("속도", StatType.Speed.judged)
        assertNull(StatType.Dac.judged)                                     // not a stat of a gear there
        assertEquals("전설", GearJudge.rankLabel("Epic"))
        assertEquals("영웅", GearJudge.rankLabel("Heroic"))
        assertEquals("일반", GearJudge.rankLabel("Normal"))
        assertEquals("Moonlight", GearJudge.rankLabel("Moonlight"))           // one it has no name for is shown as the file says it
        assertEquals("등급 정보 없음", GearJudge.rankLabel(""))
        assertEquals("워로드", JudgeGrade.Warlord.label)
        assertEquals("점수 미달 장비", JudgeTab.BelowScore.label)
        assertEquals("판별 결과순", JudgeSort.Default.label)
    }
}
