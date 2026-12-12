package com.aliothmoon.maafw.epiccoach

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.PhotoCamera
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.aliothmoon.maafw.privileged.WatchdogState
import com.aliothmoon.maafw.runner.DisplayResolution
import com.aliothmoon.maafw.theme.MaaDesignTokens
import com.aliothmoon.maafw.ui.tasks.LivePreview
import java.io.File
import java.util.Locale

/** How many of the site's recommendations the row has room for, whatever number was asked for. */
private const val SHOWN_RECOMMENDATIONS = 5

@Composable
fun EpicCoachScreen(
    controller: EpicCoachController,
    tasksBusy: Boolean,
    fallbackResolution: DisplayResolution?,
    previewContent: (@Composable () -> Unit)?,
    onEnterFullscreen: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val state by controller.uiState.collectAsStateWithLifecycle()
    var showOptions by rememberSaveable { mutableStateOf(false) }
    var showWebView by rememberSaveable { mutableStateOf(false) }
    var editingSlot by remember { mutableStateOf<SlotRef?>(null) }

    LaunchedEffect(Unit) {
        controller.ensureCatalogLoaded()
    }

    val stepInfo = state.draftState.inferStep()

    Column(
        modifier = modifier
            .fillMaxSize()
            .padding(horizontal = MaaDesignTokens.Spacing.md, vertical = MaaDesignTokens.Spacing.sm),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        // Shared virtual display preview (switches to native landscape resolution while EpicCoach is running)
        LivePreview(
            resolution = state.activeResolution ?: fallbackResolution,
            running = state.running,
            watchdogState = WatchdogState.IDLE,
            content = previewContent,
            onEnterFullscreen = onEnterFullscreen,
            modifier = Modifier
                .fillMaxWidth()
                .weight(3.5f),
        )

        // Primary action bar: Start/Stop (toggles native resolution <-> 720p), New Match, Options
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (state.running || (state.switchingDisplay && state.activeResolution != null)) {
                Button(
                    onClick = { controller.stop() },
                    enabled = !state.switchingDisplay,
                    colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error),
                    modifier = Modifier.weight(1.3f),
                ) {
                    Text(if (state.switchingDisplay) "720p 복귀 중…" else "중지 (720p 복귀)")
                }
            } else {
                Button(
                    onClick = { controller.start(isTasksBusy = tasksBusy) },
                    enabled = !state.switchingDisplay && !tasksBusy,
                    modifier = Modifier.weight(1.3f),
                ) {
                    Text(if (state.switchingDisplay) "해상도 전환 중…" else "시작 (원본 해상도)")
                }
            }
            OutlinedButton(
                onClick = { controller.newMatch() },
                modifier = Modifier.weight(0.8f),
            ) {
                Text("새 판")
            }
            // Keeps what the game shows now as "the draft screen"; other screens are not read after that
            IconButton(
                onClick = { controller.registerDraftScreen() },
                enabled = state.running && !state.switchingDisplay,
            ) {
                Icon(Icons.Outlined.PhotoCamera, contentDescription = "드래프트 화면 등록")
            }
            OutlinedButton(
                onClick = { showOptions = true },
            ) {
                Icon(Icons.Outlined.Settings, contentDescription = null, modifier = Modifier.size(16.dp))
                Spacer(Modifier.width(4.dp))
                Text("옵션")
            }
        }

        // Scrollable live draft + recommendation panel
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .weight(6.5f)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            // Status / Error banner (an error stays until it is read and closed, or until the next action)
            state.errorMessage?.let { err -> ErrorBanner(err) { controller.clearError() } }
            state.statusMessage?.let { msg ->
                Text(
                    text = msg,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            if (state.running) {
                // What the registered screens say about the one being shown, and how many empty pick slots it shows
                // where the draft has them; the share is what tells whether another phase of the draft still wants
                // registering
                val agreed = state.screenMatchRatio?.let { " (일치 ${Math.round(it * 100)}%)" }.orEmpty()
                // How many pick rows hold a card, named or not: says whether the cards are seen when their heroes are not told
                val slots = (if (state.emptySlotsSeen > 0) " · 빈 칸 ${state.emptySlotsSeen}개" else "") +
                    (if (state.onDraftScreen && state.cardsSeen > 0) " · 카드 ${state.cardsSeen}장" else "")
                val gateText = when {
                    !state.settings.autoRecognizeEnabled ->
                        "픽 칸 자동 인식 끔 — 칸을 탭해 직접 입력해 주세요"
                    state.screenTemplates == 0 && state.onDraftScreen ->
                        "빈 칸·카드 줄의 모양으로 판별한 드래프트 화면$slots — 열 자리가 안 잡히는 비율이면 카메라 단추로 등록해 주세요"
                    state.screenTemplates == 0 -> "드래프트 화면이 아님$slots — 읽지 않습니다. 드래프트 화면인데 이렇게 나오면 카메라 단추로 등록해 주세요"
                    state.onDraftScreen -> "드래프트 화면$agreed$slots · 등록 ${state.screenTemplates}개"
                    else -> "드래프트 화면이 아님$agreed — 픽 칸을 읽지 않습니다"
                }
                Text(
                    text = gateText,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                // Whether the game's input fields bring up the phone's keyboard (design §12)
                val keyboardText = when (state.gameKeyboard) {
                    true -> "게임 입력칸을 탭하면 키보드가 게임 화면 안에 뜨고 입력은 게임으로 갑니다 — 전체 화면에서 게임을 건드린 뒤의 뒤로 가기는 게임으로 가니 전체 화면은 ✕로 나갑니다"
                    false -> "게임 키보드를 켜지 못했습니다 — Android 14 이상에서, 최상위 포커스를 가질 수 있는 가상 화면이어야 합니다"
                    null -> null
                }
                keyboardText?.let {
                    Text(
                        text = it,
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                // Whether the cards can be read from their pictures (design §10)
                if (state.settings.autoRecognizeEnabled && state.heroes.isNotEmpty()) {
                    val faces = state.indexedFaceCount
                    val cardText = when {
                        !state.faceArtsReady -> "카드 그림 대조 준비 중${if (faces > 0) " ($faces/${state.heroes.size})" else ""} — 영웅 얼굴 그림을 받는 동안에도 받은 것으로 우선 채웁니다(? 표시) · 추천은 그림을 다 받은 뒤에 물습니다"
                        faces == 0 -> "카드 그림 대조를 쓸 수 없습니다 — 얼굴 그림을 내려받지 못했습니다. 실행 중에는 계속 다시 받습니다. 그동안 칸을 탭해 선택해 주세요"
                        faces < state.heroes.size -> "카드 그림 대조 $faces/${state.heroes.size} — 나머지는 실행 중에는 계속 다시 받습니다. 받지 못한 영웅의 카드는 다른 영웅으로 놓일 수 있으니 확인해 주세요(받는 동안에는 ? 표시)"
                        else -> "픽 카드는 그림으로 자동 인식됩니다 · 확신이 없는 카드도 가장 비슷한 영웅으로 우선 채웁니다(그림 위의 ? 표시) · 틀리면 탭해서 고르세요"
                    }
                    Text(
                        text = cardText,
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }

            // First/Second pick toggle + current phase + manual refresh
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                    FilterChip(
                        selected = state.draftState.myFirstPick,
                        onClick = { controller.setFirstPick(true) },
                        label = { Text("선픽") },
                    )
                    FilterChip(
                        selected = !state.draftState.myFirstPick,
                        onClick = { controller.setFirstPick(false) },
                        label = { Text("후픽") },
                    )
                    val phaseLabel = when (stepInfo.phase) {
                        DraftPhase.PREBAN -> "프리밴"
                        DraftPhase.PICK -> "${stepInfo.globalStep}픽 · ${if (stepInfo.actor == "me") "내 차례" else "상대 차례"}"
                        DraftPhase.FINAL_BAN -> "최종 밴"
                        DraftPhase.COMPLETE -> "드래프트 완료"
                    }
                    Surface(
                        color = MaterialTheme.colorScheme.secondaryContainer,
                        shape = RoundedCornerShape(8.dp),
                    ) {
                        Text(
                            text = phaseLabel,
                            style = MaterialTheme.typography.labelMedium,
                            color = MaterialTheme.colorScheme.onSecondaryContainer,
                            modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
                        )
                    }
                }
                // No use asking again while the answer to the last asking is waited for
                IconButton(onClick = { controller.requestRecommendationNow() }, enabled = !state.loadingRecommend) {
                    Icon(Icons.Outlined.Refresh, contentDescription = "추천 다시 요청")
                }
            }

            // Prebans (2 ally vs 2 enemy) + Final Bans (1 vs 1)
            Surface(
                tonalElevation = 1.dp,
                shape = MaterialTheme.shapes.medium,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(
                    modifier = Modifier.padding(10.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                            Text("아군 프리밴", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.primary)
                            for (i in 0 until 2) {
                                val ref = SlotRef(DraftSlotKind.ALLY_PREBAN, i)
                                SlotChip(
                                    ref = ref,
                                    code = state.draftState.slotValue(ref),
                                    locked = ref in state.draftState.lockedSlots,
                                    heroByCode = state.heroByCode,
                                    iconFileProvider = controller::heroIconFile,
                                    sizeDp = 36,
                                    iconVersion = state.indexedHeroCount,
                                    onClick = { editingSlot = ref },
                                )
                            }
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                            for (i in 0 until 2) {
                                val ref = SlotRef(DraftSlotKind.ENEMY_PREBAN, i)
                                SlotChip(
                                    ref = ref,
                                    code = state.draftState.slotValue(ref),
                                    locked = ref in state.draftState.lockedSlots,
                                    heroByCode = state.heroByCode,
                                    iconFileProvider = controller::heroIconFile,
                                    sizeDp = 36,
                                    iconVersion = state.indexedHeroCount,
                                    onClick = { editingSlot = ref },
                                )
                            }
                            Text("적 프리밴", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.error)
                        }
                    }

                    // Ally 5 picks
                    SlotRow(
                        label = "아군 픽 (탭해서 수정)",
                        labelColor = MaterialTheme.colorScheme.primary,
                        kind = DraftSlotKind.ALLY_PICK,
                        count = 5,
                        draftState = state.draftState,
                        heroByCode = state.heroByCode,
                        iconFileProvider = controller::heroIconFile,
                        iconVersion = state.indexedHeroCount,
                        autoFilled = state.autoFilledSlots,
                        guessed = state.guessedSlots,
                        onSlotClick = { editingSlot = it },
                    )

                    // Enemy 5 picks
                    SlotRow(
                        label = "적군 픽 (탭해서 수정)",
                        labelColor = MaterialTheme.colorScheme.error,
                        kind = DraftSlotKind.ENEMY_PICK,
                        count = 5,
                        draftState = state.draftState,
                        heroByCode = state.heroByCode,
                        iconFileProvider = controller::heroIconFile,
                        iconVersion = state.indexedHeroCount,
                        autoFilled = state.autoFilledSlots,
                        guessed = state.guessedSlots,
                        onSlotClick = { editingSlot = it },
                    )

                    // Final ban row (shown once picks are mostly filled or already set)
                    val totalPicks = state.draftState.allyPicks.count { it != null } + state.draftState.enemyPicks.count { it != null }
                    if (totalPicks >= 8 || state.draftState.allyFinalBan != null || state.draftState.enemyFinalBan != null) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                                Text("내가 밴", style = MaterialTheme.typography.labelSmall)
                                val ref = SlotRef(DraftSlotKind.ALLY_FINAL_BAN, 0)
                                SlotChip(
                                    ref = ref,
                                    code = state.draftState.slotValue(ref),
                                    locked = ref in state.draftState.lockedSlots,
                                    heroByCode = state.heroByCode,
                                    iconFileProvider = controller::heroIconFile,
                                    sizeDp = 36,
                                    iconVersion = state.indexedHeroCount,
                                    onClick = { editingSlot = ref },
                                )
                            }
                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                                Text("상대가 밴", style = MaterialTheme.typography.labelSmall)
                                val ref = SlotRef(DraftSlotKind.ENEMY_FINAL_BAN, 0)
                                SlotChip(
                                    ref = ref,
                                    code = state.draftState.slotValue(ref),
                                    locked = ref in state.draftState.lockedSlots,
                                    heroByCode = state.heroByCode,
                                    iconFileProvider = controller::heroIconFile,
                                    sizeDp = 36,
                                    iconVersion = state.indexedHeroCount,
                                    onClick = { editingSlot = ref },
                                )
                            }
                        }
                    }
                }
            }

            // Win probability card (shown when available)
            state.winProbability?.takeIf { it.available }?.normalizedAllyProbability?.let { prob ->
                Surface(
                    tonalElevation = 2.dp,
                    shape = MaterialTheme.shapes.medium,
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Column(
                        modifier = Modifier.padding(10.dp),
                        verticalArrangement = Arrangement.spacedBy(4.dp),
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Text(
                                text = String.format(Locale.US, "아군 예상 승률 %.1f%%", prob * 100f),
                                style = MaterialTheme.typography.labelLarge,
                                fontWeight = FontWeight.SemiBold,
                                color = MaterialTheme.colorScheme.primary,
                            )
                            Text(
                                text = String.format(Locale.US, "상대 %.1f%%", (1f - prob) * 100f),
                                style = MaterialTheme.typography.labelMedium,
                                color = MaterialTheme.colorScheme.error,
                            )
                        }
                        LinearProgressIndicator(
                            progress = { prob },
                            modifier = Modifier
                                .fillMaxWidth()
                                .height(8.dp)
                                .clip(RoundedCornerShape(4.dp)),
                        )
                    }
                }
            }

            // Recommendations Top 5
            Surface(
                tonalElevation = 1.dp,
                shape = MaterialTheme.shapes.medium,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(
                    modifier = Modifier.padding(10.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            // The number asked of the site, or as many as the row has room for: the heading is not to
                            // promise what is not shown
                            text = if (stepInfo.phase == DraftPhase.FINAL_BAN) {
                                "에픽코치 밴 추천 Top ${minOf(state.settings.recommendK, SHOWN_RECOMMENDATIONS)}"
                            } else {
                                "에픽코치 픽 추천 Top ${minOf(state.settings.recommendK, SHOWN_RECOMMENDATIONS)}"
                            },
                            style = MaterialTheme.typography.titleSmall,
                            fontWeight = FontWeight.SemiBold,
                        )
                        if (state.loadingRecommend) {
                            CircularProgressIndicator(strokeWidth = 2.dp, modifier = Modifier.size(16.dp))
                        }
                    }

                    if (state.recommendations.isEmpty()) {
                        Text(
                            text = "시작을 누르면 픽 카드에서 영웅을 읽어 에픽코치 추천이 표시됩니다. 위 슬롯을 탭해 직접 고를 수도 있습니다.",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    } else {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            state.recommendations.take(SHOWN_RECOMMENDATIONS).forEachIndexed { idx, rec ->
                                val hero = state.heroByCode[rec.code.lowercase()]
                                val name = rec.nameKo.ifBlank { hero?.displayName ?: rec.name.ifBlank { rec.code } }
                                Column(
                                    modifier = Modifier
                                        .weight(1f)
                                        .clip(MaterialTheme.shapes.small)
                                        .background(MaterialTheme.colorScheme.surface)
                                        .border(1.dp, MaterialTheme.colorScheme.outlineVariant, MaterialTheme.shapes.small)
                                        .padding(6.dp),
                                    horizontalAlignment = Alignment.CenterHorizontally,
                                ) {
                                    Text(
                                        text = "#${idx + 1}",
                                        style = MaterialTheme.typography.labelSmall,
                                        fontWeight = FontWeight.Bold,
                                        color = MaterialTheme.colorScheme.primary,
                                    )
                                    HeroAvatar(
                                        code = rec.code,
                                        displayName = name,
                                        iconFileProvider = controller::heroIconFile,
                                        size = 42.dp,
                                        iconVersion = state.indexedHeroCount,
                                    )
                                    Spacer(Modifier.height(3.dp))
                                    Text(
                                        text = name,
                                        style = MaterialTheme.typography.labelSmall,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis,
                                        textAlign = TextAlign.Center,
                                    )
                                    Text(
                                        text = String.format(Locale.US, "%.1f%%", rec.score * 100.0),
                                        style = MaterialTheme.typography.labelSmall,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    if (showOptions) {
        EpicCoachOptionsSheet(
            state = state,
            controller = controller,
            onOpenWebView = {
                showOptions = false
                showWebView = true
            },
            onDismiss = { showOptions = false },
        )
    }

    if (showWebView) {
        EpicCoachWebViewDialog(
            savedSessionToken = state.settings.sessionToken,
            clearExistingSiteToken = state.settings.clearSiteTokenOnOpen,
            onSiteTokenCleared = { controller.markWebViewTokenCleared() },
            onTokenSynced = { token -> controller.applySessionToken(token) },
            onDismiss = { showWebView = false },
        )
    }

    editingSlot?.let { slot ->
        val slotTitle = when (slot.kind) {
            DraftSlotKind.ALLY_PREBAN -> "아군 프리밴 ${slot.index + 1}"
            DraftSlotKind.ENEMY_PREBAN -> "적군 프리밴 ${slot.index + 1}"
            DraftSlotKind.ALLY_PICK -> "아군 ${slot.index + 1}픽"
            DraftSlotKind.ENEMY_PICK -> "적군 ${slot.index + 1}픽"
            DraftSlotKind.ALLY_FINAL_BAN -> "내가 밴한 적 영웅"
            DraftSlotKind.ENEMY_FINAL_BAN -> "상대가 밴한 아군 영웅"
        }
        HeroPickerSheet(
            title = slotTitle,
            heroes = state.heroes,
            isSlotLocked = slot in state.draftState.lockedSlots,
            iconFileProvider = controller::heroIconFile,
            onSelectHero = { code -> controller.setSlotManually(slot, code) },
            onUnlockSlot = { controller.clearSlotLock(slot) },
            onDismiss = { editingSlot = null },
            iconVersion = state.indexedHeroCount,
            // What the card's picture fit best, when it did not fit one hero for sure
            suggestions = state.cardSuggestions[slot].orEmpty().mapNotNull { state.heroByCode[it] },
        )
    }
}

/**
 * The error line: it stays until it is read and closed, or until the next action. On the page, and in the options
 * too — an error made while they are open (a login that did not go through) would be behind them otherwise.
 */
@Composable
internal fun ErrorBanner(message: String, onClose: () -> Unit) {
    Surface(
        color = MaterialTheme.colorScheme.errorContainer,
        shape = MaterialTheme.shapes.small,
        modifier = Modifier.fillMaxWidth(),
    ) {
        Row(
            modifier = Modifier.padding(start = 10.dp, end = 2.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = message,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onErrorContainer,
                modifier = Modifier
                    .weight(1f)
                    .padding(vertical = 6.dp),
            )
            IconButton(onClick = onClose) {
                Icon(Icons.Outlined.Close, contentDescription = "오류 닫기", modifier = Modifier.size(16.dp))
            }
        }
    }
}

@Composable
private fun SlotRow(
    label: String,
    labelColor: androidx.compose.ui.graphics.Color,
    kind: DraftSlotKind,
    count: Int,
    draftState: DraftState,
    heroByCode: Map<String, HeroInfo>,
    iconFileProvider: (String) -> File,
    iconVersion: Int,
    autoFilled: Set<SlotRef>,
    guessed: Set<SlotRef>,
    onSlotClick: (SlotRef) -> Unit,
) {
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text(text = label, style = MaterialTheme.typography.labelSmall, color = labelColor)
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            for (i in 0 until count) {
                val ref = SlotRef(kind, i)
                val code = draftState.slotValue(ref)
                val name = code?.let { heroByCode[it.lowercase()]?.displayName ?: it }.orEmpty()
                // A card the game put there whose hero is not entered yet
                val unknown = code == null && draftState.isUnknownPick(ref)
                Column(
                    modifier = Modifier
                        .weight(1f)
                        .clickable { onSlotClick(ref) },
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    SlotChip(
                        ref = ref,
                        code = code,
                        locked = ref in draftState.lockedSlots,
                        unknown = unknown,
                        heroByCode = heroByCode,
                        iconFileProvider = iconFileProvider,
                        sizeDp = 44,
                        iconVersion = iconVersion,
                        onClick = { onSlotClick(ref) },
                        // A hero the matcher guessed at is marked on the picture too: a long name cuts the mark below off
                        guessed = ref in guessed,
                    )
                    Text(
                        // A hero the matcher read off the card itself is marked as such, for the user to look twice
                        text = if (name.isNotEmpty()) {
                            when {
                                ref in guessed -> "$name · 추정"
                                ref in autoFilled -> "$name · 자동"
                                else -> name
                            }
                        } else if (unknown) {
                            "픽됨 · 탭해서 선택"
                        } else {
                            "${i + 1}픽"
                        },
                        style = MaterialTheme.typography.labelSmall,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        color = when {
                            name.isNotEmpty() -> MaterialTheme.colorScheme.onSurface
                            unknown -> MaterialTheme.colorScheme.tertiary
                            else -> MaterialTheme.colorScheme.onSurfaceVariant
                        },
                    )
                }
            }
        }
    }
}

@Composable
private fun SlotChip(
    ref: SlotRef,
    code: String?,
    locked: Boolean,
    heroByCode: Map<String, HeroInfo>,
    iconFileProvider: (String) -> File,
    sizeDp: Int,
    onClick: () -> Unit,
    unknown: Boolean = false,
    iconVersion: Int = 0,
    // Filled with the matcher's best guess, not a hero it is sure of: marked with a question sign
    guessed: Boolean = false,
) {
    val name = code?.let { heroByCode[it.lowercase()]?.displayName ?: it }.orEmpty()
    Box(
        modifier = Modifier
            .clickable(onClick = onClick)
            .then(
                if (unknown) {
                    Modifier
                        .border(2.dp, MaterialTheme.colorScheme.tertiary, CircleShape)
                        .padding(3.dp)
                } else {
                    Modifier
                },
            ),
        contentAlignment = Alignment.BottomEnd,
    ) {
        HeroAvatar(
            code = code,
            displayName = name,
            iconFileProvider = iconFileProvider,
            size = sizeDp.dp,
            iconVersion = iconVersion,
        )
        if (guessed) {
            Box(
                modifier = Modifier
                    .align(Alignment.TopEnd)
                    .size(16.dp)
                    .background(MaterialTheme.colorScheme.tertiary, CircleShape),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = "?",
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onTertiary,
                    textAlign = TextAlign.Center,
                )
            }
        }
        if (locked) {
            Icon(
                imageVector = Icons.Outlined.Lock,
                contentDescription = "수동 잠금",
                tint = MaterialTheme.colorScheme.primary,
                modifier = Modifier
                    .size(14.dp)
                    .background(MaterialTheme.colorScheme.surface, RoundedCornerShape(4.dp)),
            )
        }
    }
}
