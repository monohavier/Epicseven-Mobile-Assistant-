package com.aliothmoon.maafw.ui.tasks

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import com.aliothmoon.maafw.runner.isBusy
import com.aliothmoon.maafw.session.SessionIntent
import com.aliothmoon.maafw.session.SessionUiState
import com.aliothmoon.maafw.theme.MaaDesignTokens

/**
 * EAB 전용 패널: 스크립트(PI `preset[]`)마다 실행/중지 버튼 하나를 둔다.
 *
 * 구성은 템플릿과 같은 이름으로 한 번만 만들고, 이미 있으면 선택만 바꾼다.
 * 선택·만들기와 시작은 같은 순서로 처리되고 [SessionIntent.Start] 는 구성 저장소를 읽으므로,
 * 버튼 하나로 누른 스크립트 하나만 실행된다. 다른 스크립트가 실행 중일 때는 그 스크립트의 중지만 누를 수 있다.
 *
 * 설정이 있는 스크립트에는 옵션 버튼을 둔다. 누르면 그 스크립트의 구성을 활성화하고
 * [onOptions] 로 호스트의 옵션 편집 창을 요청한다. 순서는 "옵션을 정하고 실행"이다.
 */
private val SCRIPTS_WITH_OPTIONS = setOf("ScriptSecretShop", "ScriptPenguin", "ScriptExploration", "ScriptEvent")
/** v0.3.12: a preset that is no script of this list. The gear judgment has a preset because a configuration is made
 *  from one, but it is started from the gear tab alone (it judges what is in the box there), so it gets no row. */
private val HIDDEN = setOf("ScriptGearJudge")
/** v0.2.21 (user): these scripts start from their options — 실행 makes or picks the configuration and opens the
 *  options sheet, whose "여기서부터 실행" starts the run — so the heroes are chosen before anything is pressed in
 *  the game. The row of such a script has no 옵션 button of its own. */
private val SCRIPTS_OPTIONS_FIRST = setOf("ScriptExploration")
/** What a script's row says under its name while it is not running (user: people mistook where to press, and that
 *  the heroes chosen must be in the game's list). */
private val SCRIPT_NOTES = mapOf(
    "ScriptExploration" to "'탐사 시작' 버튼이 보이는 화면에서 실행하세요. 실행을 누르면 옵션 창이 먼저 열립니다.",
    // v0.3.10: the minigame event starts on its own main screen, as in EAB (nothing is pressed on the way in)
    "ScriptEvent" to "미니게임 메인 화면에서 실행하세요. 옵션으로 확인 주기와 자동 사용을 정하세요.",
)
@Composable
fun EabScriptLauncher(
    state: SessionUiState,
    onIntent: (SessionIntent) -> Unit,
    onOptions: (configurationName: String) -> Unit,
    modifier: Modifier = Modifier,
) {
    val busy = state.runner.phase.isBusy
    val runningId = state.activeConfiguration?.id?.takeIf { busy }
    // 구성 만들기를 요청한 뒤 목록에 반영되기 전에 같은 버튼을 다시 누르는 것을 막는다
    var requested by remember { mutableStateOf(setOf<String>()) }
    LaunchedEffect(state.configurationList) { if (requested.isNotEmpty()) requested = emptySet() }

    Column(
        modifier = modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.xs),
    ) {
        Text(
            text = "스크립트",
            style = MaterialTheme.typography.titleSmall,
            fontWeight = FontWeight.SemiBold,
        )
        state.templates.filter { it.template.name !in HIDDEN }.forEach { item ->
            val template = item.template
            val configuration = state.configurationList.firstOrNull { it.name == template.label }
            val mine = configuration != null && configuration.id == runningId
            val waiting = template.name in requested
            val optionsFirst = template.name in SCRIPTS_OPTIONS_FIRST
            EabScriptRow(
                title = template.label,
                note = when {
                    mine -> "실행 중"
                    !item.applicable -> "이 기기에서는 실행할 수 없습니다"
                    SCRIPT_NOTES[template.name] != null -> SCRIPT_NOTES[template.name]
                    configuration == null -> "처음 실행할 때 구성을 만듭니다"
                    else -> null
                },
                running = mine,
                primaryEnabled = !waiting && (mine || (!busy && item.applicable)),
                onOptions = if (template.name in SCRIPTS_WITH_OPTIONS && template.name !in SCRIPTS_OPTIONS_FIRST) {
                    {
                        when {
                            configuration == null -> onIntent(
                                SessionIntent.CreateFromTemplate(
                                    templateName = template.name,
                                    configurationName = template.label,
                                ),
                            )
                            !configuration.isActive -> onIntent(SessionIntent.SelectConfiguration(configuration.id))
                        }
                        onOptions(template.label)
                    }
                } else {
                    null
                },
                onPrimary = {
                    if (mine) {
                        onIntent(SessionIntent.Stop)
                        return@EabScriptRow
                    }
                    when {
                        configuration == null -> {
                            requested = requested + template.name
                            onIntent(
                                SessionIntent.CreateFromTemplate(
                                    templateName = template.name,
                                    configurationName = template.label,
                                ),
                            )
                        }
                        !configuration.isActive -> onIntent(SessionIntent.SelectConfiguration(configuration.id))
                    }
                    if (optionsFirst) {
                        // v0.2.21: the options first. The sheet's "여기서부터 실행" starts the run with what was chosen there.
                        onOptions(template.label)
                        return@EabScriptRow
                    }
                    // 구성의 작업 목록(체크박스)은 보이지 않으므로 다시 켤 곳이 없다: 전에 꺼 둔 작업이 있으면 켜고 시작한다.
                    configuration?.tasks?.filter { !it.enabled }?.forEach {
                        onIntent(SessionIntent.ToggleTask(configuration.id, it.instanceId, true))
                    }
                    onIntent(SessionIntent.Start())
                },
            )
        }
    }
}

@Composable
private fun EabScriptRow(
    title: String,
    note: String?,
    running: Boolean,
    primaryEnabled: Boolean,
    onPrimary: () -> Unit,
    onOptions: (() -> Unit)? = null,
) {
    Row(
        modifier = Modifier.fillMaxWidth().padding(vertical = MaaDesignTokens.Spacing.xxs),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.md),
    ) {
        Column(modifier = Modifier.weight(1f)) {
            Text(text = title, style = MaterialTheme.typography.bodyLarge)
            if (note != null) {
                Text(
                    text = note,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
        if (onOptions != null) {
            TextButton(onClick = onOptions, enabled = !running) { Text("옵션") }
        }
        if (running) {
            Button(onClick = onPrimary, enabled = primaryEnabled) { Text("중지") }
        } else {
            OutlinedButton(onClick = onPrimary, enabled = primaryEnabled) { Text("실행") }
        }
    }
}
