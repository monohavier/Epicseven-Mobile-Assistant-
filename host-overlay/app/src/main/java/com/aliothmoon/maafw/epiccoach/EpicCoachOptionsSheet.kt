package com.aliothmoon.maafw.epiccoach

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
internal fun EpicCoachOptionsSheet(
    state: EpicCoachUiState,
    controller: EpicCoachController,
    onOpenWebView: () -> Unit,
    onDismiss: () -> Unit,
) {
    val context = LocalContext.current
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    var email by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var manualToken by remember { mutableStateOf("") }
    var showTokenInput by remember { mutableStateOf(false) }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = sheetState,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp)
                .padding(bottom = 28.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text(
                text = "에픽코치 옵션 · 로그인",
                style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.SemiBold,
            )
            // An error made while the options are open — a login that did not go through, a sync that failed — is
            // seen from here: the page's own line is behind the options
            state.errorMessage?.let { err -> ErrorBanner(err) { controller.clearError() } }

            // Account status summary
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = if (state.settings.isLoggedIn) {
                            "로그인됨: ${state.settings.userLabel.ifBlank { "계정 연동" }}"
                        } else {
                            "게스트 모드 (일일 추천 ${state.quota?.dailyLimit ?: 3}회 제한)"
                        },
                        style = MaterialTheme.typography.bodyMedium,
                        fontWeight = FontWeight.Medium,
                    )
                    val quotaText = state.quota?.let { q ->
                        if (q.dailyLimit != null && q.remainingToday != null) {
                            "등급: ${state.effectiveTier} · 오늘 남은 추천 ${q.remainingToday}/${q.dailyLimit}회"
                        } else {
                            "등급: ${state.effectiveTier}"
                        }
                    } ?: "등급: ${state.effectiveTier}"
                    Text(
                        text = quotaText,
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                if (state.settings.isLoggedIn) {
                    TextButton(onClick = { controller.logout() }) {
                        Text("로그아웃")
                    }
                }
            }

            // Hybrid official webview button (Google login, Patreon, roster, preban presets)
            Button(
                onClick = onOpenWebView,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text("공식 사이트 열기 (Google 로그인 · 로스터 · 프리밴 세팅)")
            }

            // Native Email login form
            if (!state.settings.isLoggedIn || state.authExpired) {
                Text(
                    text = "이메일 로그인",
                    style = MaterialTheme.typography.labelLarge,
                    fontWeight = FontWeight.SemiBold,
                )
                OutlinedTextField(
                    value = email,
                    onValueChange = { email = it },
                    label = { Text("이메일") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = password,
                    onValueChange = { password = it },
                    label = { Text("비밀번호") },
                    singleLine = true,
                    visualTransformation = PasswordVisualTransformation(),
                    modifier = Modifier.fillMaxWidth(),
                )
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    OutlinedButton(
                        onClick = { controller.loginWithEmail(email, password) },
                        enabled = !state.loggingIn,
                        modifier = Modifier.weight(1f),
                    ) {
                        if (state.loggingIn) {
                            CircularProgressIndicator(strokeWidth = 2.dp, modifier = Modifier.size(18.dp))
                        } else {
                            Text("이메일로 로그인")
                        }
                    }
                    TextButton(onClick = { showTokenInput = !showTokenInput }) {
                        Text(if (showTokenInput) "토큰 접기" else "토큰 직접 연동")
                    }
                }
                if (showTokenInput) {
                    Text(
                        text = "Android WebView에서 Google 로그인이 차단될 경우, Chrome에서 epic7coach.com에 로그인한 뒤 세션 토큰(e7_google_session_token)을 붙여 넣을 수 있습니다.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    OutlinedTextField(
                        value = manualToken,
                        onValueChange = { manualToken = it },
                        label = { Text("세션 토큰") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(onClick = {
                            runCatching {
                                context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://epic7coach.com/")))
                            }
                        }) {
                            Text("Chrome 열기")
                        }
                        Button(
                            onClick = {
                                controller.applySessionToken(manualToken)
                                manualToken = ""
                            },
                            enabled = manualToken.isNotBlank(),
                        ) {
                            Text("토큰 적용")
                        }
                    }
                }
            }

            HorizontalDivider()

            // Model selector
            Text(
                text = "추천 모델",
                style = MaterialTheme.typography.labelLarge,
                fontWeight = FontWeight.SemiBold,
            )
            val models = state.availableModels.ifEmpty {
                listOf(ModelInfo(key = "free", label = "Standard", available = true))
            }
            FlowRow(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                models.forEach { model ->
                    FilterChip(
                        selected = state.settings.modelKey == model.key,
                        enabled = model.available,
                        onClick = {
                            controller.updateSettings { it.copy(modelKey = model.key) }
                        },
                        label = { Text(model.displayLabel) },
                    )
                }
            }

            // Roster mode
            Text(
                text = "영웅 보유 필터",
                style = MaterialTheme.typography.labelLarge,
                fontWeight = FontWeight.SemiBold,
            )
            val rosterOptions = listOf(
                "all" to "전체 영웅",
                "prioritize_owned" to "보유 우선",
                "owned_only" to "보유만",
            )
            FlowRow(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                rosterOptions.forEach { (key, label) ->
                    FilterChip(
                        selected = state.settings.rosterMode == key,
                        onClick = { controller.updateSettings { it.copy(rosterMode = key) } },
                        label = { Text(label) },
                    )
                }
            }

            // Switches
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text("픽 칸 자동 인식", style = MaterialTheme.typography.bodyMedium)
                    Text(
                        "가상 화면에서 픽 카드를 읽어 그림에 그려진 영웅으로 칸을 채웁니다 — 확신이 없으면 가장 비슷한 영웅을 " +
                            "? 표시로 놓습니다. 직접 고른 칸은 화면이 바뀌어도 유지됩니다",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                Switch(
                    checked = state.settings.autoRecognizeEnabled,
                    onCheckedChange = { enabled ->
                        controller.updateSettings { it.copy(autoRecognizeEnabled = enabled) }
                    },
                )
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text("프리밴 추천 사용", style = MaterialTheme.typography.bodyMedium)
                    Text(
                        "에픽코치의 프리밴 추천 설정을 요청에 포함합니다",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                Switch(
                    checked = state.settings.prebanRecommendationEnabled,
                    onCheckedChange = { enabled ->
                        controller.updateSettings { it.copy(prebanRecommendationEnabled = enabled) }
                    },
                )
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text("해상도 전환 시 게임 재시작 방지", style = MaterialTheme.typography.bodyMedium)
                    Text(
                        "가상 화면을 지웠다 다시 만들지 않고 크기만 바꿉니다. 게임이 제목 화면으로 돌아가지 않습니다",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                Switch(
                    checked = state.settings.resizeWithoutRestart,
                    onCheckedChange = { enabled ->
                        controller.updateSettings { it.copy(resizeWithoutRestart = enabled) }
                    },
                )
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text("게임 입력칸에 키보드로 입력", style = MaterialTheme.typography.bodyMedium)
                    Text(
                        "실행 중에 게임의 입력칸(채팅·검색)을 탭하면 키보드가 게임 화면 안에 뜨고 입력은 게임으로 갑니다(Android 14 이상). " +
                            "전체 화면 미리보기에서 게임을 건드린 뒤의 뒤로 가기는 게임으로 가니 전체 화면은 ✕로 나갑니다. " +
                            "키보드는 게임 안에서 입력을 끝내면 닫힙니다. " +
                            "게임 화면이 이미 떠 있는 중에 이 옵션을 켜면 화면을 한 번 다시 만들어 게임이 처음부터 시작됩니다 — " +
                            "드래프트 중에는 켜지 마세요(끄는 것은 화면을 그대로 둡니다)",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                Switch(
                    checked = state.settings.gameKeyboard,
                    onCheckedChange = { enabled ->
                        controller.updateSettings { it.copy(gameKeyboard = enabled) }
                    },
                )
            }

            HorizontalDivider()

            // Draft screen recognition: only frames like the registered screens, or frames that show the draft's
            // empty slots, move the picks
            Text(
                text = "드래프트 화면 판별",
                style = MaterialTheme.typography.labelLarge,
                fontWeight = FontWeight.SemiBold,
            )
            Text(
                text = "등록한 화면이 없어도 빈 칸이 둘 이상 보이는 화면을 읽고, 열 자리를 한 번 찾으면 그 뒤에는 빈 칸이 " +
                    "다 찬 화면도 읽습니다(카드 줄 사이의 검은 틈으로). 도우미를 드래프트 중간에 켜서 처음부터 카드가 " +
                    "가득하면 읽지 못하니 그때는 직접 입력해 주세요.\n" +
                    "20:9처럼 기본 추정이 어긋나는 비율이라면, 양쪽 빈 칸이 둘 이상 보이는 드래프트 화면에서 아래 버튼을 " +
                    "한 번 눌러 주세요. 그 화면과 픽 열 자리를 함께 기억해 다음 판·재시작 뒤에도 그대로 읽습니다 " +
                    "(화면 최대 ${ScreenTemplateGate.MAX_TEMPLATES}개).",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            val agreed = state.screenMatchRatio?.let { "${Math.round(it * 100)}%" } ?: "측정 전"
            Text(
                text = if (state.screenTemplates == 0) {
                    "등록한 화면 없음 · 마지막 프레임의 빈 칸 ${state.emptySlotsSeen}개 (빈 칸이 둘 이상이거나 열이 잡힌 드래프트 화면을 읽습니다)"
                } else {
                    "등록한 화면 ${state.screenTemplates}개 · 마지막 일치율 $agreed · 빈 칸 ${state.emptySlotsSeen}개"
                },
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Button(
                    onClick = { controller.registerDraftScreen() },
                    enabled = state.running && !state.switchingDisplay,
                ) {
                    Text("지금 화면을 드래프트 화면으로 등록")
                }
                OutlinedButton(
                    onClick = { controller.clearDraftScreens() },
                    enabled = state.screenTemplates > 0 || !state.running,
                ) {
                    Text("지우기")
                }
            }

            HorizontalDivider()

            // Hero catalog cache status
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = "영웅 초상화 캐시",
                        style = MaterialTheme.typography.bodyMedium,
                        fontWeight = FontWeight.Medium,
                    )
                    Text(
                        text = if (state.catalogSyncing) {
                            "동기화 중… (${state.indexedHeroCount}/${state.heroes.size})"
                        } else {
                            "카탈로그 ${state.heroes.size}명 · 초상화 색인 ${state.indexedHeroCount}명"
                        },
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                OutlinedButton(
                    onClick = { controller.refreshCatalog(forceIcons = false) },
                    enabled = !state.catalogSyncing,
                ) {
                    Text("갱신")
                }
            }

            Spacer(Modifier.height(4.dp))
        }
    }
}
