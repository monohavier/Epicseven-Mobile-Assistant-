package com.aliothmoon.maafw.gearopt

import com.aliothmoon.maafw.domain.Diagnostic
import com.aliothmoon.maafw.i18n.UiText
import com.aliothmoon.maafw.runner.DisplayHazardPrecheck
import com.aliothmoon.maafw.session.SessionEffect
import com.aliothmoon.maafw.session.SessionIntent
import com.aliothmoon.maafw.session.TaskSurface
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.IOException

/** v0.3.12: the judgment's files in a folder of the phone, what the session's state says of it, and the configuration
 *  that is to be given back. */
class GearJudgeHostTest {
    @get:Rule
    val temporary = TemporaryFolder()

    @Test
    fun theRequestIsWrittenWholeAndReadBackAndNothingsThereBefore() {
        val folder = temporary.newFolder("pi", "e7gear")
        val files = FolderGearJudgeFiles(folder)
        assertNull(files.request())
        assertNull(files.progress())
        assertNull(files.results())
        files.write("""{"version": 1}""")
        assertEquals("""{"version": 1}""", files.request())
        files.write("""{"version": 1, "again": true}""")
        assertEquals("""{"version": 1, "again": true}""", files.request())
        assertEquals(listOf("request.json"), folder.list()!!.toList())   // nothing of the writing is left beside it
        // the agent's files are read as they are
        folder.resolve("progress.json").writeText("{\"done\": 3}")
        folder.resolve("results.jsonl").writeText("{\"id\": \"7\"}\n")
        assertEquals("{\"done\": 3}", files.progress())
        assertEquals("{\"id\": \"7\"}\n", files.results())
    }

    @Test
    fun whatAWriteCutOffLeftBehindGoesAndTheFolderIsMade() {
        val folder = temporary.newFolder("pi")
        val files = FolderGearJudgeFiles(java.io.File(folder, "e7gear"))
        folder.resolve("e7gear").mkdirs()
        folder.resolve("e7gear/request.json.123.tmp").writeText("half")
        files.write("whole")
        assertEquals(listOf("request.json"), folder.resolve("e7gear").list()!!.toList())
        assertEquals("whole", files.request())
        FolderGearJudgeFiles(java.io.File(folder, "made/later/e7gear")).write("here")
        assertEquals("here", FolderGearJudgeFiles(java.io.File(folder, "made/later/e7gear")).request())
    }

    @Test
    fun aFolderThatCannotBeWrittenToIsSaidByAnExceptionAndNothingIsLeft() {
        val file = temporary.newFile("not-a-folder")
        try {
            FolderGearJudgeFiles(file).write("x")
            throw AssertionError("written into a file")
        } catch (expected: IOException) {
            // the caller says it
        } catch (expected: IllegalStateException) {
            // the caller says it
        }
    }

    @Test
    fun theJudgmentIsWhatGoesOnWhenTheRunnerIsBusyOnItsOwnConfiguration() {
        assertTrue(JudgeSessionRules.judges(busy = true, tasks = listOf("GearJudge")))
        assertTrue(JudgeSessionRules.judges(busy = true, tasks = listOf("GearJudge", "GearJudge")))
        assertFalse(JudgeSessionRules.judges(busy = false, tasks = listOf("GearJudge")))
        assertFalse(JudgeSessionRules.judges(busy = true, tasks = listOf("GearJudge", "SecretShop")))
        assertFalse(JudgeSessionRules.judges(busy = true, tasks = emptyList()))
        assertFalse(JudgeSessionRules.judges(busy = true, tasks = null))
    }

    @Test
    fun whatKeepsTheJudgmentFromStartingIsSaidInOneSentence() {
        fun blocked(judging: Boolean = false, busy: Boolean = judging, foreground: Boolean = false, projectReady: Boolean = true, applicable: Boolean? = true) =
            JudgeSessionRules.blocked(busy, judging, foreground, projectReady, applicable)
        assertNull(blocked())
        assertNull(blocked(judging = true))
        assertEquals("다른 작업이 실행 중입니다. 그 작업이 끝나면 시작할 수 있습니다.", blocked(busy = true))
        assertEquals("리소스(프로젝트)를 읽는 동안은 기다려 주세요. 읽지 못했다면 설정 탭에서 다시 풀어 주세요.", blocked(projectReady = false))
        assertEquals("백그라운드 실행 모드에서만 판별할 수 있습니다. 설정 탭에서 실행 모드를 바꿔 주세요.", blocked(foreground = true))
        assertEquals("이 기기에서는 일괄 판별을 실행할 수 없습니다.", blocked(applicable = false))
        assertEquals("이 기기에서는 일괄 판별을 실행할 수 없습니다.", blocked(applicable = null))
        // what comes first is said first: another task going on, then a project not read
        assertEquals("다른 작업이 실행 중입니다. 그 작업이 끝나면 시작할 수 있습니다.", blocked(busy = true, projectReady = false, foreground = true))
        assertEquals("리소스(프로젝트)를 읽는 동안은 기다려 주세요. 읽지 못했다면 설정 탭에서 다시 풀어 주세요.", blocked(projectReady = false, foreground = true))
    }

    @Test
    fun whatTheSessionSaysOfAStartThatWillNotBeginIsSaidForTheTab() {
        val resolve: (UiText) -> String = { (it as UiText.Verbatim).value }
        assertEquals("다른 작업이 실행 중입니다.", JudgeSessionRules.said(SessionEffect.ShowMessage(UiText.Verbatim("다른 작업이 실행 중입니다.")), resolve))
        assertNull(JudgeSessionRules.said(SessionEffect.ShowMessage(UiText.Empty), resolve))             // nothing said
        // what is wrong with the configuration the session shows as a list of its own; the tab says the first of what is an error
        assertEquals(
            "판별을 시작하지 못했습니다: 작업 GearJudge를 찾을 수 없습니다",
            JudgeSessionRules.said(
                SessionEffect.ShowDiagnostics(listOf(
                    Diagnostic.warning("plan", UiText.Verbatim("알림")),
                    Diagnostic.error("plan", UiText.Verbatim("작업 GearJudge를 찾을 수 없습니다")),
                )),
                resolve,
            ),
        )
        assertNull(JudgeSessionRules.said(SessionEffect.ShowDiagnostics(listOf(Diagnostic.warning("plan", UiText.Verbatim("알림")))), resolve))
        // a question asked before the run is not an answer to the start: it is waited for
        assertNull(JudgeSessionRules.said(SessionEffect.ConfirmStart(prompt = UiText.Verbatim("그래도 시작할까요?"), acknowledged = emptySet()), resolve))
        assertNull(JudgeSessionRules.said(SessionEffect.ShowRunLog(TaskSurface.InApp), resolve))
    }

    @Test
    fun theQuestionsAboutTheScreenAreAnsweredForTheJudgmentBeforeItStarts() {
        // the judgment does not look at the screen and touches nothing on it: what the host asks about the screen before
        // a run cannot touch it, and a question left open would keep the judgment's configuration the active one
        assertEquals(
            setOf(DisplayHazardPrecheck.ADB_INPUT, DisplayHazardPrecheck.SMART_RESOLUTION, DisplayHazardPrecheck.EYE_PROTECTION),
            JudgeSessionRules.ANSWERED_BEFOREHAND,
        )
        // asked of the session as a task is started from the app: nothing else is set
        val start = JudgeSessionRules.start() as SessionIntent.Start
        assertEquals(JudgeSessionRules.ANSWERED_BEFOREHAND, start.acknowledged)
        assertEquals(TaskSurface.InApp, start.surface)
        assertNull(start.startFromInstanceId)
    }

    @Test
    fun theConfigurationToGiveBackIsKeptUntilItIsGivenBack() {
        val files = MemoryGearFiles()
        val remembered = JudgeReturn(files)
        assertNull(remembered.take())
        remembered.remember("cfg-1")
        assertEquals("cfg-1", remembered.take())
        assertEquals("cfg-1", remembered.take())                                       // kept until it is forgotten
        remembered.remember(null)
        assertEquals("cfg-1", remembered.take())                                       // nothing new said: what was said stays
        remembered.forget()
        assertNull(remembered.take())
        // a file that cannot be read is nothing kept
        files.unreadable = "cannot read"
        assertNull(JudgeReturn(files).take())
        files.unreadable = null
        files.files[GearFiles.RETURN] = "   "
        assertNull(remembered.take())
    }
}
