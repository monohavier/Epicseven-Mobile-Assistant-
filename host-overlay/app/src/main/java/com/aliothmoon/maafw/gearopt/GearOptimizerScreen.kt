package com.aliothmoon.maafw.gearopt

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedCard
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.aliothmoon.maafw.theme.MaaDesignTokens
import com.aliothmoon.maafw.ui.components.MaaButton
import com.aliothmoon.maafw.ui.components.MaaOutlinedButton
import kotlinx.coroutines.flow.filterNotNull
import org.koin.androidx.compose.koinViewModel

private val PICK_TYPES = arrayOf("application/json", "text/plain", "application/octet-stream", "*/*")
private const val EXPORT_NAME = "eab-gear-box.json"

/**
 * v0.3.10: the "장비" tab, one page that scrolls. Three sections one under another: the **보관함** (a Fribbels save file
 * in and out, a gear or a hero typed in), the **최적화** (the hero, what a stat is worth, the floors and the set), and
 * the **결과** (the best builds found, the best first). v0.3.12 puts **일괄 판별** between the first two: e7gear's
 * judgment of the box, run by the agent. v0.3.14 puts **장비 추출** first: EAB's gear extraction, which reads what
 * the game's server answers and makes a file of it — the one part of the page that has to do with the game, and it
 * only reads (design 9.1). Everything else works on what was typed or read from a file.
 */
@Composable
fun GearOptimizerScreen(modifier: Modifier = Modifier, viewModel: GearOptimizerViewModel = koinViewModel()) {
    val state by viewModel.uiState.collectAsStateWithLifecycle()
    val snackbar = remember { SnackbarHostState() }
    // What is said is taken out of the state as it is shown, and the showing is not keyed on it: an effect keyed on the
    // message would be cancelled the moment the message was taken out, and the snackbar with it, before it was seen.
    LaunchedEffect(viewModel) {
        snapshotFlow { state.message }.filterNotNull().collect { said ->
            viewModel.consumeMessage()
            snackbar.showSnackbar(said)
        }
    }
    val pickFile = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) viewModel.importFile(uri.toString())
    }
    val placeExport = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/json")) { uri ->
        if (uri != null) viewModel.exportTo(uri.toString())
    }
    // 일부 간소화된 ROM 은 시스템 파일 선택기를 지웠다: launch 가 바로 예외를 던진다
    fun launch(action: () -> Unit) {
        try {
            action()
        } catch (noPicker: Exception) {
            viewModel.noFilePicker()
        }
    }
    // v0.3.14: the system's leave for the connection that reads the game's traffic — asked when the tab says so, once
    val context = LocalContext.current
    val askVpn = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { answer ->
        viewModel.vpnAnswered(answer.resultCode == android.app.Activity.RESULT_OK)
    }
    LaunchedEffect(state.extractVpn) {
        if (!state.extractVpn) return@LaunchedEffect
        viewModel.vpnAsked()
        val ask = runCatching { android.net.VpnService.prepare(context) }.getOrNull()   // null: the leave was given before
        when {
            ask == null -> viewModel.vpnAnswered(true)
            else -> try {
                askVpn.launch(ask)
            } catch (noDialog: Exception) {
                viewModel.vpnAnswered(false)
            }
        }
    }
    var listing by remember { mutableStateOf(false) }
    var addingGear by remember { mutableStateOf(false) }
    var addingHero by remember { mutableStateOf(false) }

    Box(modifier = modifier.fillMaxSize()) {
        LazyColumn(
            modifier = Modifier.fillMaxSize(),
            contentPadding = PaddingValues(MaaDesignTokens.Spacing.md),
            verticalArrangement = androidx.compose.foundation.layout.Arrangement.spacedBy(MaaDesignTokens.Spacing.md),
        ) {
            item { GearExtractSection(state, viewModel) }
            item {
                BoxSection(
                    state = state,
                    onImport = { launch { pickFile.launch(PICK_TYPES) } },
                    onExport = { launch { placeExport.launch(EXPORT_NAME) } },
                    onList = { listing = true },
                    onAddGear = { addingGear = true },
                    onAddHero = { addingHero = true },
                )
            }
            item { JudgeSection(state, viewModel) }
            item { OptimizeSection(state, viewModel) }
            if (state.result != null) item { ResultSection(state) }
        }
        SnackbarHost(hostState = snackbar, modifier = Modifier.align(Alignment.BottomCenter))
    }

    state.pendingImport?.let { pending ->
        AlertDialog(
            onDismissRequest = viewModel::dismissImport,
            title = { Text("저장 파일을 읽었습니다") },
            text = { Text(pending.summary) },
            confirmButton = { TextButton(onClick = { viewModel.confirmImport(replace = false) }) { Text("보관함에 합치기") } },
            dismissButton = {
                Row {
                    TextButton(onClick = viewModel::dismissImport) { Text("취소") }
                    TextButton(onClick = { viewModel.confirmImport(replace = true) }) { Text("덮어쓰기") }
                }
            },
        )
    }
    // v0.3.14: the first extraction's consent — what is read, what is sent and where, and the connection it needs
    if (state.extractConsent) {
        AlertDialog(
            onDismissRequest = viewModel::refuseExtraction,
            title = { Text("장비 추출에 동의하시겠습니까?") },
            text = {
                Text(
                    "• 게임 서버가 앱으로 보내는 응답(로그인·창고)을 읽기만 합니다. 게임 앱은 바꾸거나 조작하지 않습니다.\n" +
                        "• 읽은 응답은 해석을 위해 https://gear.dpadpa.com 으로 보내집니다. 보내는 것은 응답과 기기 번호·공개 키이며, " +
                        "응답에는 게임 계정의 장비·영웅 정보가 들어 있습니다.\n" +
                        "• 읽기 위해 이 앱에 VPN 연결 권한을 요청합니다. 연결은 장비 추출 동안만 열리고, 게임 앱의 연결만 지나갑니다.",
                )
            },
            confirmButton = { TextButton(onClick = viewModel::agreeExtraction) { Text("동의합니다") } },
            dismissButton = { TextButton(onClick = viewModel::refuseExtraction) { Text("아니요") } },
        )
    }
    if (listing) {
        BoxListDialog(state, onDismiss = { listing = false }, onRemoveGear = viewModel::removeGear, onRemoveHero = viewModel::removeHero)
    }
    if (addingGear) {
        GearEditorDialog(heroes = state.heroes, onDismiss = { addingGear = false }, onAdd = { viewModel.addGear(it); addingGear = false })
    }
    if (addingHero) {
        HeroEditorDialog(onDismiss = { addingHero = false }, onAdd = { viewModel.addHero(it); addingHero = false })
    }
}

@Composable
private fun BoxSection(
    state: GearOptimizerUiState,
    onImport: () -> Unit,
    onExport: () -> Unit,
    onList: () -> Unit,
    onAddGear: () -> Unit,
    onAddHero: () -> Unit,
) {
    val perSlot = Slot.entries.joinToString(" · ") { "${it.label} ${state.gears.count { gear -> gear.slot == it }}" }
    Section(
        title = "보관함",
        subtitle = "영웅 ${state.heroes.size}명 · 장비 ${state.gears.size}개 ($perSlot)",
    ) {
        if (state.problem != null) {
            Text(state.problem, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
        }
        Row(horizontalArrangement = androidx.compose.foundation.layout.Arrangement.spacedBy(MaaDesignTokens.Spacing.sm)) {
            MaaButton(onClick = onImport, enabled = state.loaded) { Text("가져오기") }
            MaaOutlinedButton(onClick = onExport, enabled = state.loaded && (state.heroes.isNotEmpty() || state.gears.isNotEmpty())) { Text("내보내기") }
            TextButton(onClick = onList, enabled = state.heroes.isNotEmpty() || state.gears.isNotEmpty()) { Text("목록") }
        }
        Row(horizontalArrangement = androidx.compose.foundation.layout.Arrangement.spacedBy(MaaDesignTokens.Spacing.sm)) {
            MaaOutlinedButton(onClick = onAddGear, enabled = state.loaded) { Text("장비 직접 추가") }
            MaaOutlinedButton(onClick = onAddHero, enabled = state.loaded) { Text("영웅 직접 추가") }
        }
        Note("가져오기: Fribbels 저장 파일(.json)이나 장비 스캐너의 gear.txt. 내보내기는 같은 꼴이라 다른 도구에서 열 수 있습니다.")
    }
}

@Composable
private fun OptimizeSection(state: GearOptimizerUiState, viewModel: GearOptimizerViewModel) {
    var weightsOpen by rememberSaveable { mutableStateOf(false) }
    Section(title = "최적화") {
        LineLabel("영웅")
        if (state.heroes.isEmpty()) {
            Note("영웅이 없습니다. 저장 파일을 가져오거나 영웅을 직접 추가해 주세요.")
        } else {
            ChoiceField(label = "영웅", options = state.heroes, selected = state.hero, text = { if (StatCalculator.canScore(it)) it.name else "${it.name} (능력치 없음)" }, onPick = { viewModel.chooseHero(it.id) })
        }

        LineLabel("목표 (능력치 가중치)")
        Row(modifier = Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = androidx.compose.foundation.layout.Arrangement.spacedBy(MaaDesignTokens.Spacing.xs)) {
            for (preset in Preset.entries) {
                FilterChip(selected = state.preset == preset, onClick = { viewModel.applyPreset(preset) }, label = { Text(preset.label) })
            }
            FilterChip(selected = state.preset == null, onClick = {}, label = { Text("직접") })
        }
        state.preset?.let { Note(it.note) }
        TextButton(onClick = { weightsOpen = !weightsOpen }) { Text(if (weightsOpen) "가중치 숨기기" else "가중치 직접 정하기") }
        if (weightsOpen) {
            // 능력치 하나에 가중치 하나. 단위는 % (고정값은 영웅 기본값의 % 로 센다), 속도는 속도 1
            Note("1단위당 점수입니다. 고정값은 영웅 기본 능력치의 1% 와 같게 셉니다. 치명타 확률과 효과 저항은 100% 까지만 셉니다. 비워 두면 0입니다.")
            val types = StatType.entries
            for (row in 0 until types.size step 2) {
                FieldLine(
                    // a weight of 0 is no weight: the field shows nothing, as a floor does, so that a number typed into it is
                    // not written after a zero that was only the place it started from
                    first = { ValueField(types[row].label, state.weights[types[row]], { viewModel.setWeight(types[row], it ?: 0.0) }, Modifier.fillMaxWidth(), zeroIsEmpty = true) },
                    second = { ValueField(types[row + 1].label, state.weights[types[row + 1]], { viewModel.setWeight(types[row + 1], it ?: 0.0) }, Modifier.fillMaxWidth(), zeroIsEmpty = true) },
                )
            }
        }

        LineLabel("제약 (비워 두면 없음)")
        val minimums = state.minimums
        FieldLine(first = { Floor(StatType.Speed, minimums, viewModel::setMinimum) }, second = { Floor(StatType.CriticalHitChancePercent, minimums, viewModel::setMinimum) })
        FieldLine(first = { Floor(StatType.CriticalHitDamagePercent, minimums, viewModel::setMinimum) }, second = { Floor(StatType.EffectivenessPercent, minimums, viewModel::setMinimum) })
        FieldLine(first = { Floor(StatType.EffectResistancePercent, minimums, viewModel::setMinimum) }, second = { Floor(StatType.Attack, minimums, viewModel::setMinimum) })
        FieldLine(first = { Floor(StatType.Health, minimums, viewModel::setMinimum) }, second = { Floor(StatType.Defense, minimums, viewModel::setMinimum) })
        ChoiceField(
            label = "필수 4세트",
            options = listOf<GearSet?>(null) + GearSet.entries.filter { it.pieces == 4 },
            selected = state.requiredSet,
            text = { it?.label ?: "없음" },
            onPick = { viewModel.setRequiredSet(it) },
        )
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("다른 영웅이 착용 중인 장비 제외", modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
            Switch(checked = state.excludeEquipped, onCheckedChange = { viewModel.setExcludeEquipped(it) })
        }
        LineLabel("결과 수")
        Row(horizontalArrangement = androidx.compose.foundation.layout.Arrangement.spacedBy(MaaDesignTokens.Spacing.xs)) {
            for (count in GearOptimizerViewModel.COUNTS) {
                FilterChip(selected = state.count == count, onClick = { viewModel.setCount(count) }, label = { Text("${count}개") })
            }
        }

        if (state.phase == Phase.Running) {
            LinearProgressIndicator(progress = { state.progress }, modifier = Modifier.fillMaxWidth())
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    text = "세트 조합을 살피는 중… ${(state.progress * 100).toInt()}%",
                    modifier = Modifier.weight(1f),
                    style = MaterialTheme.typography.bodySmall,
                )
                MaaButton(onClick = viewModel::cancel) { Text("중지") }
            }
        } else {
            MaaButton(
                onClick = viewModel::optimize,
                enabled = state.loaded && state.hero != null && state.gears.isNotEmpty(),
                modifier = Modifier.fillMaxWidth(),
            ) { Text(if (state.result == null) "최적화" else "다시 최적화") }
        }
    }
}

@Composable
private fun ResultSection(state: GearOptimizerUiState) {
    val result = state.result ?: return
    val builds = result.builds
    val subtitle = "영웅 ${state.resultHero?.name ?: ""} · 상위 ${builds.size}개 · ${GearFormat.seconds(result.nanos)} · 조합 ${result.nodes}개 봄"
    Section(title = "결과", subtitle = subtitle) {
        if (state.stale) {
            Text("선택이 바뀌어 이 결과는 옛것입니다. 다시 최적화해 주세요.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
        }
        // 다 끝내지 못한 채 멈췄다면 그 사정을 말한다 (결과는 그때까지 찾은 것까지다)
        val stopped = result.stoppedFor
        if (!result.complete && stopped != null) {
            Note(
                when (stopped) {
                    Stop.TIME -> "시간(20초)이 다 되어 멈췄습니다. 아래는 찾은 것까지이고, 더 좋은 조합이 남아 있을 수 있습니다. 장비를 줄이거나 제약을 걸면 끝까지 찾습니다."
                    Stop.NODES -> "살펴 본 조합의 수가 한도에 닿아 멈췄습니다. 더 좋은 조합이 남아 있을 수 있습니다."
                    Stop.CANCELLED -> "중지되었습니다. 더 좋은 조합이 남아 있을 수 있습니다."
                },
            )
        }
        if (builds.isEmpty()) {
            val empty = Slot.entries.filter { result.candidates[it.ordinal] == 0 }
            Note(
                if (empty.isNotEmpty()) {
                    "쓸 수 있는 장비가 없는 슬롯이 있습니다: ${empty.joinToString(", ") { it.label }}. (보관함에 없거나 다른 영웅이 착용 중입니다)"
                } else {
                    "제약을 지키는 조합이 없습니다. 제약을 낮춰 보세요."
                },
            )
        }
        for ((index, build) in builds.withIndex()) {
            BuildCard(rank = index + 1, build = build)
        }
    }
}

/** The least a stat may be; empty is no floor. */
@Composable
private fun Floor(type: StatType, minimums: Map<StatType, Double>, onValue: (StatType, Double?) -> Unit) {
    ValueField(
        label = "${type.label} 이상",
        value = minimums[type] ?: 0.0,
        onValue = { onValue(type, it) },
        modifier = Modifier.fillMaxWidth(),
        zeroIsEmpty = true,
    )
}

/** One build: its place, its score, its sets and its stats; its six gears open under it. */
@Composable
private fun BuildCard(rank: Int, build: Build) {
    var open by rememberSaveable(rank) { mutableStateOf(rank == 1) }
    OutlinedCard(modifier = Modifier.fillMaxWidth()) {
        androidx.compose.foundation.layout.Column(
            modifier = Modifier.padding(MaaDesignTokens.Spacing.lg),
            verticalArrangement = androidx.compose.foundation.layout.Arrangement.spacedBy(MaaDesignTokens.Spacing.xs),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("#$rank", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.width(MaaDesignTokens.Spacing.md))
                Text("점수 ${GearFormat.number(build.score)}", style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
                TextButton(onClick = { open = !open }) { Text(if (open) "장비 접기" else "장비 보기") }
            }
            Note(GearFormat.sets(build.sets))
            Text(GearFormat.stats(build.stats), style = MaterialTheme.typography.bodySmall)
            if (open) {
                for (gear in build.gears) {
                    HorizontalDivider()
                    Text(GearFormat.gear(gear), style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(vertical = MaaDesignTokens.Spacing.xxsLg))
                }
            }
        }
    }
}

/** Everything in the box, slot by slot, with what takes a gear or a hero out. */
@Composable
private fun BoxListDialog(
    state: GearOptimizerUiState,
    onDismiss: () -> Unit,
    onRemoveGear: (String) -> Unit,
    onRemoveHero: (String) -> Unit,
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("보관함 목록") },
        text = {
            LazyColumn(modifier = Modifier.heightIn(max = 420.dp)) {
                if (state.heroes.isNotEmpty()) {
                    item { LineLabel("영웅") }
                    items(state.heroes, key = { "hero-" + it.id }) { hero ->
                        GearLine(text = if (StatCalculator.canScore(hero)) "${hero.name} · 공격력 ${GearFormat.number(hero.atk)} · 속도 ${GearFormat.number(hero.speed)}" else "${hero.name} · 능력치 없음 ('영웅 직접 추가'로 능력치를 넣으면 순위를 매길 수 있습니다)",
                            onRemove = { onRemoveHero(hero.id) })
                    }
                }
                for (slot in Slot.entries) {
                    val gears = state.gears.filter { it.slot == slot }
                    if (gears.isEmpty()) continue
                    item(key = "slot-$slot") { LineLabel(slot.label) }
                    items(gears, key = { "gear-" + it.id }) { gear ->
                        GearLine(text = GearFormat.gear(gear) + (wearerOf(gear, state.heroes)?.let { " · 착용: ${it.name}" } ?: gear.wornBy?.let { " · 착용: $it" } ?: "") +
                            (if (gear.marks.inStorage) " · 창고" else ""), onRemove = { onRemoveGear(gear.id) })
                    }
                }
            }
        },
        confirmButton = { TextButton(onClick = onDismiss) { Text("닫기") } },
    )
}

@Composable
private fun GearLine(text: String, onRemove: () -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(text, style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(1f).padding(vertical = MaaDesignTokens.Spacing.xxsLg))
        TextButton(onClick = onRemove) { Text("삭제") }
    }
}
