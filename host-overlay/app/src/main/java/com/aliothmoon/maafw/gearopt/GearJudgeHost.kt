package com.aliothmoon.maafw.gearopt

import android.content.Context
import com.aliothmoon.maafw.constant.AppFiles
import com.aliothmoon.maafw.constant.AppPaths
import com.aliothmoon.maafw.project.ProjectState
import com.aliothmoon.maafw.domain.DiagnosticSeverity
import com.aliothmoon.maafw.domain.ResolvedRunConfiguration
import com.aliothmoon.maafw.domain.RunConfigurationId
import com.aliothmoon.maafw.domain.RunMode
import com.aliothmoon.maafw.i18n.UiText
import com.aliothmoon.maafw.i18n.resolve
import com.aliothmoon.maafw.runner.ConfirmToken
import com.aliothmoon.maafw.runner.DisplayHazardPrecheck
import com.aliothmoon.maafw.runner.isBusy
import com.aliothmoon.maafw.session.SessionEffect
import com.aliothmoon.maafw.session.SessionIntent
import com.aliothmoon.maafw.session.SessionUiState
import com.aliothmoon.maafw.session.SessionViewModel
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.launchIn
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.mapNotNull
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.flow.stateIn
import org.koin.core.Koin
import timber.log.Timber
import java.io.File

/** v0.3.12: the judgment's files in their folder on the phone — the project's root's `e7gear/`, where the agent reads
 *  the request and writes the rest (`PI_USER_DATA_DIR/e7gear`, agent/eabmobile/e7gear/runner.py). The request is
 *  written whole, as the box is ([AndroidGearFiles.write]): the agent may read it the moment after. */
class FolderGearJudgeFiles(private val folder: File) : GearJudgeFiles {
    override fun write(text: String) = AndroidGearFiles.writeWhole(folder, REQUEST, text)

    override fun request(): String? = read(REQUEST)

    override fun progress(): String? = read("progress.json")

    override fun results(): String? = read("results.jsonl")

    private fun read(name: String): String? {
        val file = File(folder, name)
        return if (file.isFile) file.readText(Charsets.UTF_8) else null
    }

    companion object {
        const val FOLDER = "e7gear"
        const val REQUEST = "request.json"
    }
}

/** v0.3.12: what the host's run session says of the judgment, worked out from what it shows. Apart from the host's
 *  types there is nothing of the phone here, so it is asked of directly in the tests. */
object JudgeSessionRules {
    /** The project's preset the judgment's configuration is made from, and the one task it holds (`interface.json`). */
    const val PRESET = "ScriptGearJudge"
    const val TASK = "GearJudge"

    /** The judgment's task is the one going on: the runner is busy, and on a configuration that holds nothing else. */
    fun judges(busy: Boolean, tasks: List<String>?): Boolean = busy && tasks != null && tasks.isNotEmpty() && tasks.all { it == TASK }

    /** What keeps the judgment from starting, in a sentence for the tab; null when nothing does. What the session
     *  says itself (Shizuku not running, a permission) is not said here: it is shown as the session shows it. */
    fun blocked(busy: Boolean, judging: Boolean, foreground: Boolean, projectReady: Boolean, applicable: Boolean?): String? = when {
        judging -> null
        busy -> "다른 작업이 실행 중입니다. 그 작업이 끝나면 시작할 수 있습니다."
        !projectReady -> "리소스(프로젝트)를 읽는 동안은 기다려 주세요. 읽지 못했다면 설정 탭에서 다시 풀어 주세요."
        foreground -> "백그라운드 실행 모드에서만 판별할 수 있습니다. 설정 탭에서 실행 모드를 바꿔 주세요."
        applicable != true -> "이 기기에서는 일괄 판별을 실행할 수 없습니다."
        else -> null
    }

    /** What the host asks before any run is about the screen — settings of it that make recognition fail — and is
     *  answered for the judgment before it starts: the judgment neither looks at the screen nor touches anything on
     *  it (the pipeline's one node is hit without looking). A question of the host's left open would keep the
     *  judgment's configuration the active one for as long as it stands, and what is confirmed then runs whatever
     *  configuration is active. */
    val ANSWERED_BEFOREHAND: Set<ConfirmToken> = setOf(DisplayHazardPrecheck.ADB_INPUT, DisplayHazardPrecheck.SMART_RESOLUTION, DisplayHazardPrecheck.EYE_PROTECTION)

    /** What is asked of the session to start the judgment: from the app, as any task is started, with [ANSWERED_BEFOREHAND]. */
    fun start(): SessionIntent = SessionIntent.Start(acknowledged = ANSWERED_BEFOREHAND)

    /** What the session says that ends a start for good, for the tab to say too; null when the session said no such
     *  thing — a question asked before the run is waited for, not taken for an answer. */
    fun said(effect: SessionEffect, resolve: (UiText) -> String): String? = when (effect) {
        is SessionEffect.ShowMessage -> effect.message.takeIf { it != UiText.Empty }?.let(resolve)

        // what is wrong with the configuration the session shows as a list of its own: the tab says the first of what is an error
        is SessionEffect.ShowDiagnostics -> effect.diagnostics.firstOrNull { it.severity == DiagnosticSeverity.Error }
            ?.let { "판별을 시작하지 못했습니다: " + resolve(it.message) }

        else -> null
    }
}

/** v0.3.12: the configuration to give back once the judgment is done — the one that was active before the judgment's
 *  was — kept in a file of the app's own, so that it is still known after the app was closed while the judgment ran
 *  and the judgment's configuration stayed the active one. */
class JudgeReturn(private val files: GearFiles) {
    fun remember(id: String?) {
        id?.let { files.write(GearFiles.RETURN, it) }
    }

    fun take(): String? = try {
        files.read(GearFiles.RETURN)?.trim()?.takeIf { it.isNotEmpty() }
    } catch (failed: Exception) {
        Timber.w(failed, "the configuration to give back could not be read")
        null
    }

    fun forget() {
        try {
            files.write(GearFiles.RETURN, "")
        } catch (failed: Exception) {
            Timber.w(failed, "the configuration to give back could not be forgotten")
        }
    }
}

/** v0.3.12: [GearJudgeSession] over the host's run session. The judgment is one task of the project, run as any
 *  script of the 작업 tab runs one: its configuration is made once from the preset ([JudgeSessionRules.PRESET]) and
 *  selected each time after, and [SessionIntent.Start] is asked of the session — with what the host would ask about
 *  the screen answered ([JudgeSessionRules.ANSWERED_BEFOREHAND]), for the judgment does not look at it. The
 *  configuration that was active before is given back once the tab stops waiting for the task (a start refused, a run
 *  ended) — not while a question may still be open, for a start that comes then runs whatever configuration is active. */
class SessionGearJudge(
    private val session: SessionViewModel,
    context: Context,
    private val remembered: JudgeReturn,
    scope: CoroutineScope,
) : GearJudgeSession {
    private val state: StateFlow<SessionUiState> get() = session.uiState

    private fun judges(state: SessionUiState): Boolean = JudgeSessionRules.judges(state.runner.phase.isBusy, state.activeConfiguration?.tasks?.map { it.taskName })

    override val judging: StateFlow<Boolean> = state.map(::judges).distinctUntilChanged().stateIn(scope, SharingStarted.Eagerly, judges(state.value))

    override val blocked: StateFlow<String?> = state.map { it.judgeBlocked() }.distinctUntilChanged().stateIn(scope, SharingStarted.Eagerly, state.value.judgeBlocked())

    override val notices: Flow<String> = session.effects.mapNotNull { JudgeSessionRules.said(it) { said -> said.resolve(context) } }

    /** The configuration to give back, once known. */
    private var returnTo: String? = null

    /** False from a start until the tab stops waiting for the task. */
    private var settled = true

    init {
        state.onEach(::giveBack).launchIn(scope)
    }

    override fun start() {
        val now = state.value
        val template = now.templates.firstOrNull { it.template.name == JudgeSessionRules.PRESET } ?: return
        val mine = now.configurationList.firstOrNull { it.judges }
        if (mine == null) {
            session.onIntent(SessionIntent.CreateFromTemplate(templateName = JudgeSessionRules.PRESET, configurationName = template.template.label))
        } else if (!mine.isActive) {
            session.onIntent(SessionIntent.SelectConfiguration(mine.id))
        }
        // the configuration's tasks are checkboxes the 작업 tab does not show: one left off before is put on again
        mine?.tasks?.filter { !it.enabled }?.forEach { session.onIntent(SessionIntent.ToggleTask(mine.id, it.instanceId, true)) }
        now.activeConfiguration?.id?.value?.let { active -> if (active != mine?.id?.value) returnTo = active }
        try {
            remembered.remember(returnTo)
        } catch (failed: Exception) {
            Timber.w(failed, "the configuration to give back could not be kept")
        }
        settled = false
        session.onIntent(JudgeSessionRules.start())
    }

    override fun stop() = session.onIntent(SessionIntent.Stop)

    override fun settle() {
        settled = true
        giveBack(state.value)
    }

    private fun giveBack(state: SessionUiState) {
        if (!settled || state.runner.phase.isBusy) return
        val id = returnTo ?: remembered.take()?.also { returnTo = it } ?: return
        // the configurations are not read yet: nothing can be said of the one to give back
        if (state.configurationList.isEmpty()) return
        val active = state.activeConfiguration?.id?.value
        if (active != id && state.configurationList.any { it.id.value == id }) {
            session.onIntent(SessionIntent.SelectConfiguration(RunConfigurationId(id)))
        }
        returnTo = null
        remembered.forget()
    }

    private fun SessionUiState.judgeBlocked(): String? = JudgeSessionRules.blocked(
        busy = runner.phase.isBusy,
        judging = judges(this),
        foreground = runMode == RunMode.FOREGROUND,
        projectReady = projectState is ProjectState.Ready,
        applicable = templates.firstOrNull { it.template.name == JudgeSessionRules.PRESET }?.applicable,
    )

    private val ResolvedRunConfiguration.judges: Boolean get() = JudgeSessionRules.judges(true, tasks.map { it.taskName })
}

/** v0.3.12: makes the judgment's door for the tab — the agent's folder under the project's root, and the run session.
 *  Declared for the application (patch 0008) and asked for only when a judgment is, so that the tab opens without
 *  the session's being made for it. */
class GearJudgeDoors(private val koin: Koin, private val context: Context, private val files: GearFiles) {
    fun open(scope: CoroutineScope): GearJudgeDoor = GearJudgeDoor(
        files = FolderGearJudgeFiles(File(File(AppPaths.ROOT, AppFiles.PI_DIR), FolderGearJudgeFiles.FOLDER)),
        session = SessionGearJudge(session = koin.get(), context = context, remembered = JudgeReturn(files), scope = scope),
    )
}
