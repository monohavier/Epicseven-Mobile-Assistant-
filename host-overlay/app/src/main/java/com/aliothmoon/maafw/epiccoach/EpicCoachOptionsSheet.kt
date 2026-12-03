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
                            CircularProgressIndicator(strokeWidth = 2.dp, modifier = Modifier.height(18.dp))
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
                    Text("화면 자동 인식", style = MaterialTheme.typography.bodyMedium)
                    Text(
                        "가상 화면에서 프리밴·픽 슬롯을 자동으로 읽습니다 (수동 수정한 칸은 잠금 유지)",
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
