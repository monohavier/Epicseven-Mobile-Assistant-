package com.aliothmoon.maafw.gearopt

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Checkbox
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedCard
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.listSaver
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.aliothmoon.maafw.theme.MaaDesignTokens
import com.aliothmoon.maafw.ui.components.MaaButton
import com.aliothmoon.maafw.ui.components.MaaOutlinedButton
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * v0.3.12: e7gear's judgment on the 장비 tab — a section that starts it and follows it, and the results in a page of
 * their own with e7gear's three tabs, search, filters, sorts and pages. The section is placed after the 보관함: it
 * judges what is in the box. Nothing here touches the game.
 */
@Composable
internal fun JudgeSection(state: GearOptimizerUiState, viewModel: GearOptimizerViewModel) {
    var showing by rememberSaveable { mutableStateOf(false) }
    val judged = GearJudge.judged(state.gears).size
    val judgment = state.judgment
    val counts = GearJudgeList.counts(state.judgeLines)
    Section(title = "일괄 판별", subtitle = "85레벨 이상 장비 ${judged}개 · e7gear") {
        Note("e7gear 사이트의 보유 장비 일괄 판별과 같은 엔진, 같은 기준으로 보관·점수 미달·처분으로 나눕니다. 잠금했거나 착용 중인 장비는 처분 목록에 들지 않고, 강화하지 않은 전설·영웅 장비는 유효 부옵 기준(3개, 롤 합 2.5)도 넘어야 합니다. 속도 부옵이 있는 장비는 이 기준을 따지지 않습니다.")
        Note("실행에는 Shizuku(또는 루트) 연결과 백그라운드 실행 모드가 필요합니다. 게임은 없어도 됩니다(게임을 건드리지 않습니다). 실제 강화와 판매는 게임에서 직접 정하세요.")
        LineLabel("목표 실레나 등급")
        Row(modifier = Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.xs)) {
            for (grade in JudgeGrade.entries) {
                FilterChip(selected = state.judgeGrade == grade, onClick = { viewModel.chooseJudgeGrade(grade) }, label = { Text(grade.label) }, enabled = state.judgeRun == null)
            }
        }
        when (val run = state.judgeRun) {
            JudgeRun.Starting -> {
                LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
                Note("판별을 시작하는 중… 권한을 묻는 창이 뜨면 먼저 답해 주세요.")
            }
            JudgeRun.Going -> {
                val done = judgment?.done ?: 0
                val total = judgment?.total?.takeIf { it > 0 } ?: judged
                LinearProgressIndicator(progress = { if (total == 0) 0f else done.toFloat() / total }, modifier = Modifier.fillMaxWidth())
                Text("장비 판별 중… $done/$total", style = MaterialTheme.typography.bodyMedium)
                Text("보관 ${counts.keep} · 점수 미달 ${counts.belowScore} · 처분 ${counts.dispose}", style = MaterialTheme.typography.bodySmall)
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.sm)) {
                    MaaOutlinedButton(onClick = viewModel::stopJudgment, modifier = Modifier.weight(1f)) { Text("중지") }
                    MaaOutlinedButton(onClick = { showing = true }, enabled = counts.keep + counts.belowScore + counts.dispose > 0, modifier = Modifier.weight(1f)) { Text("지금까지 결과 보기") }
                }
                Note("멈추면 판별한 곳까지가 남고, '이어서 판별'로 그곳부터 이어 갑니다. 다른 화면으로 나가도 판별은 계속됩니다.")
            }
            null -> {
                state.judgeBlocked?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error) }
                if (judged == 0) Note("판별할 85레벨 이상 장비가 없습니다.")
                MaaButton(
                    onClick = viewModel::startJudgment,
                    enabled = state.loaded && judged > 0 && state.judgeBlocked == null,
                    modifier = Modifier.fillMaxWidth(),
                ) { Text(state.judgeButton.label) }
                state.judgeNotice?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
                if (judgment != null && judgment.results.isNotEmpty()) {
                    val lines = state.judgeLines
                    if (lines.isNotEmpty()) {
                        val listed = GearJudgeList.counts(lines)
                        Text(
                            "${judgedOn(judgment.judgedOn)} · ${gradeLabel(judgment.grade)} 기준 · 보관 ${listed.keep} · 점수 미달 ${listed.belowScore} · 처분 ${listed.dispose}" +
                                (if (judgment.status != "done") " (${judgment.done}/${judgment.total}개까지)" else ""),
                            style = MaterialTheme.typography.bodyMedium,
                        )
                        if (state.judgeMissing > 0) Note("보관함에서 바뀌었거나 사라진 장비 ${state.judgeMissing}개의 결과는 보이지 않습니다. 다시 판별하면 새 보관함을 판별합니다.")
                        MaaOutlinedButton(onClick = { showing = true }, modifier = Modifier.fillMaxWidth()) { Text("결과 보기") }
                    }
                }
            }
        }
    }
    if (showing) JudgeResultsDialog(state = state, onDismiss = { showing = false })
}

/** "12월 13일 판별" of the day the agent writes ("2026-12-13", Korea's); nothing of no day. */
internal fun judgedOn(day: String): String {
    val parts = day.split('-')
    val month = parts.getOrNull(1)?.trimStart('0')?.toIntOrNull()
    val date = parts.getOrNull(2)?.trimStart('0')?.toIntOrNull()
    if (parts.size != 3 || month == null || date == null) return if (day.isBlank()) "" else "$day 판별"
    return "${month}월 ${date}일 판별"
}

private fun gradeLabel(key: String): String = JudgeGrade.entries.firstOrNull { it.key == key }?.label ?: key

/** The results as e7gear lists them, on a page of their own. What takes a moment for a long list is worked out off the
 *  main thread. */
@Composable
internal fun JudgeResultsDialog(state: GearOptimizerUiState, onDismiss: () -> Unit) {
    var tab by rememberSaveable { mutableStateOf(JudgeTab.Keep) }
    var query by rememberSaveable { mutableStateOf("") }
    var filtersOpen by rememberSaveable { mutableStateOf(false) }
    var page by rememberSaveable { mutableStateOf(0) }
    var filter by rememberSaveable(stateSaver = FilterSaver) { mutableStateOf(JudgeFilter()) }
    val lines = state.judgeLines
    val heroes = state.heroes
    val counts = GearJudgeList.counts(lines)
    val texts by produceState(emptyList<String>(), lines, heroes) { value = withContext(Dispatchers.Default) { GearJudgeList.searchTexts(lines, heroes) } }
    val shown by produceState(emptyList<Judged>(), texts, tab, query, filter) {
        value = if (texts.size != lines.size) emptyList() else withContext(Dispatchers.Default) { GearJudgeList.shown(lines, texts, tab, query, filter) }
    }
    val alike by produceState(emptyMap<Judged, Int>(), lines) { value = withContext(Dispatchers.Default) { GearJudgeList.alike(lines) } }
    val pages = GearJudgeList.pages(shown)
    val at = page.coerceIn(0, pages - 1)
    val narrowed = query.isNotBlank() || filter.any
    val list = rememberLazyListState()
    // left alone, the list keeps to the card it shows when other cards come: the panel, put in front of them, would
    // open out of sight above it, and a page turned to would begin where the old one ended. So the list is turned back
    // to its start when the panel opens or closes, when the tab or the search changes, and to the first card when the
    // page is turned — not when a filter puts the page back to its first, for then the panel is where the user is
    val firstCard = (if (filtersOpen) 1 else 0) + (if (narrowed && lines.isNotEmpty()) 1 else 0)
    LaunchedEffect(filtersOpen, tab, query) { list.scrollToItem(0) }
    LaunchedEffect(page) { if (!(page == 0 && filtersOpen)) list.scrollToItem(firstCard) }
    val judgment = state.judgment
    val subtitle = listOfNotNull(
        judgment?.judgedOn?.let(::judgedOn)?.takeIf { it.isNotEmpty() },
        judgment?.let { "${gradeLabel(it.grade)} 기준" },
        when {
            state.judgeRun != null -> "판별 중" + (judgment?.let { " (${it.done}/${it.total})" } ?: "")
            judgment != null && judgment.status != "done" -> "${judgment.done}/${judgment.total}개까지"
            else -> null
        },
    ).joinToString(" · ")

    Dialog(onDismissRequest = onDismiss, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(modifier = Modifier.fillMaxSize()) {
            Column(modifier = Modifier.fillMaxSize()) {
                Row(modifier = Modifier.fillMaxWidth().padding(MaaDesignTokens.Spacing.md), verticalAlignment = Alignment.CenterVertically) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("판별 결과", style = MaterialTheme.typography.titleLarge)
                        if (subtitle.isNotEmpty()) Text(subtitle, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    TextButton(onClick = onDismiss) { Text("닫기") }
                }
                Row(modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(horizontal = MaaDesignTokens.Spacing.md),
                    horizontalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.xs)) {
                    for (it in JudgeTab.entries) {
                        FilterChip(selected = tab == it, onClick = { tab = it; page = 0 }, label = { Text("${it.label} ${counts.of(it)}") })
                    }
                }
                Row(modifier = Modifier.fillMaxWidth().padding(MaaDesignTokens.Spacing.md), verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.sm)) {
                    OutlinedTextField(
                        value = query,
                        onValueChange = { query = it; page = 0 },
                        label = { Text("결과 검색") },
                        placeholder = { Text("부위·세트·영웅·장비 ID") },
                        singleLine = true,
                        modifier = Modifier.weight(1f),
                    )
                    MaaOutlinedButton(onClick = { filtersOpen = !filtersOpen }) { Text(if (filter.any) "필터 · 적용 중" else "장비 필터") }
                }
                if (state.judgeMissing > 0) {
                    Text(
                        "보관함에서 바뀌었거나 사라진 장비 ${state.judgeMissing}개는 보이지 않습니다.",
                        modifier = Modifier.padding(horizontal = MaaDesignTokens.Spacing.md), style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                if (shown.isEmpty() && texts.size == lines.size) {
                    Text(
                        if (narrowed) "필터·검색 조건에 맞는 장비가 없습니다." else if (lines.isEmpty()) "아직 판별된 장비가 없습니다." else "${tab.label}가 없습니다.",
                        modifier = Modifier.padding(MaaDesignTokens.Spacing.lg), style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                LazyColumn(state = list, modifier = Modifier.weight(1f), contentPadding = PaddingValues(MaaDesignTokens.Spacing.md),
                    verticalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.sm)) {
                    if (filtersOpen) item(key = "filters") { JudgeFilterPanel(filter) { filter = it; page = 0 } }
                    if (narrowed && shown.isNotEmpty()) item(key = "count") { Text("조건에 맞는 장비 ${shown.size}개", style = MaterialTheme.typography.bodySmall) }
                    itemsIndexed(GearJudgeList.page(shown, at), key = { index, line -> "$at-${tab.key}-$index-${line.gear.id}" }) { _, line ->
                        JudgeResultCard(line, heroes, alike = alike[line] ?: 1)
                    }
                    if (pages > 1) item(key = "pager") {
                        Row(modifier = Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                            Text("${shown.size}개 · ${at + 1} / $pages}쪽", modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodySmall)
                            TextButton(enabled = at > 0, onClick = { page = at - 1 }) { Text("이전") }
                            TextButton(enabled = at + 1 < pages, onClick = { page = at + 1 }) { Text("다음") }
                        }
                    }
                }
            }
        }
    }
}

/** One gear and what was judged of it, as e7gear's card: what it is, what to do with it, who it is for, and — opened —
 *  why. */
@Composable
private fun JudgeResultCard(line: Judged, heroes: List<Hero>, alike: Int) {
    val gear = line.gear
    val result = line.result
    val card = remember(gear, heroes) { JudgeCard.of(gear, heroes) }
    var open by rememberSaveable(card.gearId + result.reason) { mutableStateOf(false) }
    OutlinedCard(modifier = Modifier.fillMaxWidth()) {
        Column(modifier = Modifier.padding(MaaDesignTokens.Spacing.lg), verticalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.xs)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(card.heading, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
                    Text(card.meta, style = MaterialTheme.typography.bodySmall)
                }
                val tone = toneOf(result.tone)
                Surface(shape = RoundedCornerShape(MaaDesignTokens.Spacing.xs), color = tone.copy(alpha = 0.14f)) {
                    Text(result.action, modifier = Modifier.padding(horizontal = MaaDesignTokens.Spacing.sm, vertical = MaaDesignTokens.Spacing.xxsLg),
                         style = MaterialTheme.typography.labelLarge, color = tone)
                }
            }
            val growth = result.heroes.firstOrNull()?.attainment ?: result.growthAttainment
            if (result.nextStage != null) {
                Text("+${result.nextStage}까지 강화 추천" + (growth?.let { " · ${if (result.heroes.firstOrNull()?.attainment != null) "영웅 목표" else "성장 기준"} ${GearFormat.number(it, decimals = 12)}%" } ?: ""),
                     style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
            }
            HorizontalDivider()
            Text(card.mainText, style = MaterialTheme.typography.bodyLarge)
            if (card.substatTexts.isNotEmpty()) Text(card.substatTexts.joinToString(" · "), style = MaterialTheme.typography.bodyMedium)
            if (card.owner.equipped || card.locked || card.stored) {
                Row(horizontalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.xs)) {
                    if (card.owner.equipped) Said(card.owner.said)
                    if (card.locked) Said("잠금")
                    if (card.stored) Said("창고")
                }
            }
            if (result.heroes.isNotEmpty()) Text(result.heroes.joinToString(" · ") { it.name }, style = MaterialTheme.typography.bodySmall)
            TextButton(onClick = { open = !open }, contentPadding = PaddingValues(horizontal = 0.dp)) {
                Text(if (open) "판별 근거 · 장비 찾기 접기" else "판별 근거 · 장비 찾기")
            }
            if (open) {
                Text(result.reason, style = MaterialTheme.typography.bodySmall)
                for (hero in result.heroes) {
                    Column(modifier = Modifier.padding(start = MaaDesignTokens.Spacing.sm), verticalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.xxs)) {
                        Text("${hero.name} · ${hero.action}", style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
                        Text(hero.sets + (hero.attainment?.let { " · 달성도 ${GearFormat.number(it, decimals = 12)}%" } ?: ""), style = MaterialTheme.typography.bodySmall)
                        if (hero.reason.isNotEmpty()) Text(hero.reason, style = MaterialTheme.typography.bodySmall)
                    }
                }
                Text(card.searchHint + (if (alike > 1) " 동일한 옵션의 장비 ${alike}개가 있어 착용자와 잠금 상태도 대조하세요." else ""),
                     style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Text("${card.name} · 장비 ID ${card.gearId}", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
}

/** "착용 · 이름", "착용 중", "잠금": what keeps a gear from being got rid of. */
@Composable
private fun Said(text: String) {
    Surface(shape = RoundedCornerShape(MaaDesignTokens.Spacing.xs), color = MaterialTheme.colorScheme.secondaryContainer) {
        Text(text, modifier = Modifier.padding(horizontal = MaaDesignTokens.Spacing.sm, vertical = MaaDesignTokens.Spacing.xxs),
             style = MaterialTheme.typography.labelMedium)
    }
}

@Composable
private fun toneOf(tone: String): Color = when (tone) {
    "keep" -> MaterialTheme.colorScheme.primary
    "stop" -> MaterialTheme.colorScheme.error
    else -> MaterialTheme.colorScheme.onSurfaceVariant
}

/** The filters and the sorts of e7gear's page. */
@Composable
private fun JudgeFilterPanel(filter: JudgeFilter, onChange: (JudgeFilter) -> Unit) {
    var picking by remember { mutableStateOf<String?>(null) }
    val stats = StatType.entries.filter { it.judged != null }
    Column(verticalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.sm)) {
        LineLabel("부위")
        Row(modifier = Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.xs)) {
            for (slot in Slot.entries) {
                FilterChip(selected = slot in filter.slots, onClick = { onChange(filter.copy(slots = if (slot in filter.slots) filter.slots - slot else filter.slots + slot)) }, label = { Text(slot.label) })
            }
        }
        FieldLine(
            first = { PickField("세트", GearSet.entries, filter.sets, { it.judged }) { picking = "sets" } },
            second = { PickField("주 능력치", stats, filter.mains, { it.judged.orEmpty() }) { picking = "mains" } },
        )
        FieldLine(
            first = { PickField("보조 능력치", stats, filter.subs, { it.judged.orEmpty() }) { picking = "subs" } },
            second = {
                if (filter.subs.isNotEmpty()) {
                    ChoiceField(
                        label = "그 가운데",
                        options = (1..minOf(4, filter.subs.size)).toList(),
                        selected = filter.minSubs.coerceIn(1, minOf(4, filter.subs.size)),
                        text = { "${it}개 이상 포함" },
                        onPick = { onChange(filter.copy(minSubs = it)) },
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
            },
        )
        RowOfSwitch("사용 중인 장비 숨김", filter.hideEquipped) { onChange(filter.copy(hideEquipped = it)) }
        RowOfSwitch("최대 강화 장비 숨김", filter.hideMax) { onChange(filter.copy(hideMax = it)) }
        val sorts = JudgeSort.entries                                                // v0.3.14: the score is always there — the file's or the estimate
        FieldLine(
            first = {
                ChoiceField(
                    label = "정렬",
                    options = sorts,
                    selected = filter.sort.takeIf { it in sorts } ?: JudgeSort.Default,
                    text = { it.label },
                    onPick = { onChange(filter.copy(sort = it)) },
                    modifier = Modifier.fillMaxWidth(),
                )
            },
            second = {
                when {
                    filter.sort == JudgeSort.Substat -> ChoiceField("정렬할 보조 능력치", stats, filter.sortStat, { it.judged.orEmpty() }, { onChange(filter.copy(sortStat = it)) })
                    filter.sort != JudgeSort.Default -> ChoiceField("순서", listOf(true, false), filter.descending, { if (it) "내림차순" else "오름차순" }, { onChange(filter.copy(descending = it)) })
                }
            },
        )
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.sm), verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = { onChange(JudgeFilter()) }) { Text("필터 초기화") }
        }
    }
    when (picking) {
        "sets" -> PickMany("세트", GearSet.entries, filter.sets, { it.judged }, { onChange(filter.copy(sets = it)) }) { picking = null }
        "mains" -> PickMany("주 능력치", stats, filter.mains, { it.judged.orEmpty() }, { onChange(filter.copy(mains = it)) }) { picking = null }
        "subs" -> PickMany("보조 능력치", stats, filter.subs, { it.judged.orEmpty() }, { onChange(filter.copy(subs = it, minSubs = filter.minSubs.coerceAtMost(minOf(4, it.size).coerceAtLeast(1)))) }) { picking = null }
    }
}

@Composable
private fun RowOfSwitch(text: String, on: Boolean, onChange: (Boolean) -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(text, modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
        Switch(checked = on, onCheckedChange = onChange)
    }
}

/** A field that says what is chosen of many ("전체" when nothing is) and opens their list. */
@Composable
private fun <T> PickField(label: String, options: List<T>, chosen: Set<T>, text: (T) -> String, onOpen: () -> Unit) {
    Column {
        LineLabel(label)
        MaaOutlinedButton(onClick = onOpen, modifier = Modifier.fillMaxWidth()) {
            Text(
                if (chosen.isEmpty()) "전체" else options.filter { it in chosen }.joinToString(", ", transform = text),
                maxLines = 1, overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

/** Many picked of a list, each on or off. */
@Composable
private fun <T> PickMany(title: String, options: List<T>, chosen: Set<T>, text: (T) -> String, onChange: (Set<T>) -> Unit, onDismiss: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = {
            LazyColumn(modifier = Modifier.heightIn(max = 420.dp)) {
                items(options.size) { index ->
                    val option = options[index]
                    Row(
                        modifier = Modifier.fillMaxWidth().toggleable(value = option in chosen, role = Role.Checkbox, onValueChange = { on -> onChange(if (on) chosen + option else chosen - option) }),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Checkbox(checked = option in chosen, onCheckedChange = null)
                        Spacer(Modifier.width(MaaDesignTokens.Spacing.sm))
                        Text(text(option), style = MaterialTheme.typography.bodyMedium)
                    }
                }
            }
        },
        confirmButton = { TextButton(onClick = onDismiss) { Text("닫기") } },
        dismissButton = { TextButton(onClick = { onChange(emptySet()) }, enabled = chosen.isNotEmpty()) { Text("전체 해제") } },
    )
}

/** The filters kept over the page's being made again: what is chosen, in the order of [JudgeFilter]'s fields. */
private val FilterSaver = listSaver<JudgeFilter, Any>(
    save = { filter ->
        listOf(
            filter.slots.joinToString(",") { it.name }, filter.sets.joinToString(",") { it.name }, filter.mains.joinToString(",") { it.name },
            filter.subs.joinToString(",") { it.name }, filter.minSubs, filter.hideEquipped, filter.hideMax, filter.sort.key, filter.descending, filter.sortStat.name,
        )
    },
    restore = { saved ->
        fun words(at: Int) = (saved.getOrNull(at) as? String).orEmpty().split(',').filter { it.isNotEmpty() }
        fun <T : Enum<T>> of(names: List<String>, entries: List<T>) = names.mapNotNull { name -> entries.firstOrNull { it.name == name } }.toSet()
        JudgeFilter(
            slots = of(words(0), Slot.entries), sets = of(words(1), GearSet.entries), mains = of(words(2), StatType.entries), subs = of(words(3), StatType.entries),
            minSubs = (saved.getOrNull(4) as? Int) ?: 1,
            hideEquipped = saved.getOrNull(5) == true, hideMax = saved.getOrNull(6) == true,
            sort = JudgeSort.entries.firstOrNull { it.key == saved.getOrNull(7) } ?: JudgeSort.Default,
            descending = saved.getOrNull(8) != false,
            sortStat = StatType.entries.firstOrNull { it.name == saved.getOrNull(9) } ?: StatType.Speed,
        )
    },
)
