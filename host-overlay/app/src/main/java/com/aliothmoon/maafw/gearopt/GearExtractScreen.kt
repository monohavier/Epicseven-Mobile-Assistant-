package com.aliothmoon.maafw.gearopt

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import com.aliothmoon.maafw.theme.MaaDesignTokens
import com.aliothmoon.maafw.ui.components.MaaButton
import com.aliothmoon.maafw.ui.components.MaaOutlinedButton
import kotlinx.coroutines.delay

/**
 * v0.3.14: the **장비 추출** section at the top of the "장비" tab — EAB's gear extraction, in EAB's words of its own
 * course (설계 §9.3): a start, the two waits told as they run (two minutes for the game's first response, five
 * minutes of recording), 끝내기, and how it ended. The consent and the system's leave for the connection are asked
 * by the screen (GearOptimizerScreen); the file the extraction makes is offered to the box by the same dialog as a
 * picked file.
 */
@Composable
internal fun GearExtractSection(state: GearOptimizerUiState, viewModel: GearOptimizerViewModel) {
    val run = state.extractRun
    Section(
        title = "장비 추출",
        subtitle = if (state.extractRegistered) "기기 등록됨 · 게임에서 장비와 영웅을 읽어 파일로 만듭니다" else "게임에서 장비와 영웅을 읽어 파일로 만듭니다",
    ) {
        if (run == null) {
            Row(horizontalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.sm)) {
                MaaButton(onClick = viewModel::startExtraction, enabled = state.loaded) { Text("장비 추출 시작") }
                MaaOutlinedButton(onClick = viewModel::resetDevice, enabled = state.extractRegistered) { Text("기기 초기화") }
            }
            Note("시작하면 게임이 자동으로 다시 실행됩니다. 타이틀 화면을 눌러 로비까지 들어가고, 창고의 장비까지 얻으려면 창고를 열어 두세요. '끝내기'를 누르거나 5분이 지나면 끝납니다.")
            Note("게임 서버의 응답을 읽기만 하며 게임을 바꾸지 않습니다. 읽은 응답은 해석을 위해 gear.dpadpa.com으로 보내집니다.")
        } else {
            ExtractProgress(run)
            MaaButton(onClick = viewModel::stopExtraction) { Text(if (run.endsTheRecording) "끝내기" else "취소") }
            when {
                run.endsTheRecording -> Note("다 모이면 '끝내기'를 누르세요. 읽은 응답이 해석 서버로 보내져 장비 파일이 됩니다.")
                run is ExtractRun.Processing -> Note("취소하면 결과를 기다리지 않고 끝냅니다. 이미 보낸 응답은 되돌리지 못하고 파일은 만들지 않습니다.")
                else -> Note("해석 서버에 기기를 등록하고 게임 트래픽을 읽을 연결을 여는 중입니다.")
            }
        }
        state.extractNotice?.let { said ->
            Text(
                text = said,
                style = MaterialTheme.typography.bodySmall,
                color = if (state.extractNoticeBad) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}

/** The course's step in words, with the time that is left of each wait, counted as it runs. */
@Composable
private fun ExtractProgress(run: ExtractRun) {
    // the wall clock as the course reads it; ticking once a second only while a wait is on
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    val until = when (run) {
        is ExtractRun.Waiting -> run.until
        is ExtractRun.Recording -> run.until
        else -> null
    }
    LaunchedEffect(until) {
        if (until == null) return@LaunchedEffect
        while (true) {
            now = System.currentTimeMillis()
            delay(1_000)
        }
    }
    LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
    Text(
        text = when (run) {
            ExtractRun.Registering -> "기기 등록 중…"
            ExtractRun.Processing -> "읽은 응답을 보내 해석하는 중…"
            is ExtractRun.Waiting -> "게임 서버의 첫 응답을 기다리는 중… ${left(until ?: now, now)} 안에 로비까지 들어가 주세요."
            is ExtractRun.Recording -> "게임 응답을 기록하는 중… ${left(until ?: now, now)} 남음. 창고를 열어 두세요."
        },
        style = MaterialTheme.typography.bodySmall,
    )
}

/** How much of a wait is left, in seconds and minutes, never below zero. */
internal fun left(until: Long, now: Long): String {
    val seconds = ((until - now).coerceAtLeast(0L) + 999) / 1000
    return if (seconds >= 60) "${seconds / 60}분 ${seconds % 60}초" else "${seconds}초"
}
