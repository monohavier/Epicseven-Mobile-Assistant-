package com.aliothmoon.maafw.gearopt

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import com.aliothmoon.maafw.theme.MaaDesignTokens

/** One substat as it is typed: its type and its value as written. */
private data class TypedStat(val type: StatType, val value: String)

/** A main stat and up to four substats, each the value the game shows (enhance included). */
@Composable
internal fun GearEditorDialog(heroes: List<Hero>, onDismiss: () -> Unit, onAdd: (Gear) -> Unit) {
    var slot by remember { mutableStateOf(Slot.Weapon) }
    var set by remember { mutableStateOf(GearSet.Speed) }
    var mainType by remember { mutableStateOf(StatType.Attack) }
    var mainValue by remember { mutableStateOf("500") }
    val subs = remember { mutableStateListOf<TypedStat>() }
    var wornBy by remember { mutableStateOf<String?>(null) }

    // what the slot can carry (the game's rules): the main option of the slot's own kinds, the sub options the rest
    val mains = mainStatsOf(slot)
    val allowedSubs = subStatsOf(slot).filter { it != mainType }
    val numbers = listOf(mainValue) + subs.map { it.value }
    val everyNumber = numbers.all { text -> text.toDoubleOrNull()?.let { it > 0.0 } ?: false }
    val types = listOf(mainType) + subs.map { it.type }
    val twice = types.groupBy { it }.any { it.value.size > 1 }
    // a slot chosen after a sub option was typed may not carry it any more
    val misplaced = mainType !in mains || subs.any { it.type !in allowedSubs }
    val ready = everyNumber && !twice && !misplaced

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("장비 직접 추가") },
        text = {
            Column(
                modifier = Modifier.verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.sm),
            ) {
                ChoiceField(
                    label = "슬롯", options = Slot.entries, selected = slot, text = { it.label },
                    onPick = { picked ->
                        slot = picked
                        if (mainType !in mainStatsOf(picked)) {
                            mainType = mainStatsOf(picked).first()
                            mainValue = aTypical(mainType)
                        }
                    },
                )
                ChoiceField(label = "세트", options = GearSet.entries, selected = set, text = { "${it.label} (${it.pieces}피스)" }, onPick = { set = it })
                TypedLine(
                    label = "주 옵션",
                    type = mainType,
                    choices = mains,
                    value = mainValue,
                    onType = { mainType = it; mainValue = aTypical(it) },
                    onValue = { mainValue = it },
                )
                subs.forEachIndexed { index, sub ->
                    TypedLine(
                        label = "부옵션 ${index + 1}",
                        type = sub.type,
                        value = sub.value,
                        onType = { picked -> subs[index] = sub.copy(type = picked) },
                        onValue = { typed -> subs[index] = sub.copy(value = typed) },
                        onRemove = { subs.removeAt(index) },
                        choices = allowedSubs,
                    )
                }
                if (subs.size < 4) {
                    if (allowedSubs.any { it !in types }) {
                        TextButton(onClick = { subs.add(TypedStat(allowedSubs.first { it !in types }, "10")) }) { Text("부옵션 추가") }
                    }
                }
                if (heroes.isNotEmpty()) {
                    ChoiceField(
                        label = "착용 중인 영웅",
                        options = listOf<String?>(null) + heroes.map { it.id },
                        selected = wornBy,
                        text = { id -> heroes.firstOrNull { it.id == id }?.name ?: "없음" },
                        onPick = { wornBy = it },
                    )
                }
                if (twice) Note("같은 능력치가 두 번 있습니다. 주 옵션과 부옵션은 서로 달라야 합니다.")
                if (subs.any { it.type !in allowedSubs }) Note("이 부위에 있을 수 없는 부옵션이 있습니다. 지우거나 바꿔 주세요.")
                if (!everyNumber) Note("모든 값은 0 보다 큰 수여야 합니다.")
            }
        },
        confirmButton = {
            TextButton(
                enabled = ready,
                onClick = {
                    onAdd(
                        Gear(
                            id = "",
                            slot = slot,
                            set = set,
                            // no rank is asked for, and none is made up: the file gets no `rank` for a gear made here
                            level = 85,
                            enhance = 15,
                            main = StatValue(mainType, mainValue.toDouble()),
                            substats = subs.map { StatValue(it.type, it.value.toDouble()) },
                            equippedById = wornBy,
                        ),
                    )
                },
            ) { Text("추가") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("취소") } },
    )
}

/** A stat's type and its value on one line, with what takes a substat out. */
@Composable
private fun TypedLine(
    label: String,
    type: StatType,
    choices: List<StatType>,
    value: String,
    onType: (StatType) -> Unit,
    onValue: (String) -> Unit,
    onRemove: (() -> Unit)? = null,
) {
    Row(horizontalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.sm), verticalAlignment = Alignment.CenterVertically) {
        androidx.compose.foundation.layout.Box(modifier = Modifier.weight(3f)) {
            // what was typed stays shown when the slot chosen since does not carry it, so that it can be taken out
            ChoiceField(label = "$label 능력치", options = if (type in choices) choices else listOf(type) + choices, selected = type, text = { it.label }, onPick = onType)
        }
        androidx.compose.foundation.layout.Box(modifier = Modifier.weight(2f)) {
            // nothing typed shows as nothing, not as a zero that is not there
            // "값" alone: the field is narrow, and the line's other field says which option it is
            ValueField(label = if (label.startsWith("부옵션")) "값" else "$label 값", value = value.toDoubleOrNull() ?: 0.0,
                       onValue = { onValue(it?.toString() ?: "") }, modifier = Modifier.fillMaxWidth(), zeroIsEmpty = true)
        }
        if (onRemove != null) TextButton(onClick = onRemove) { Text("지움") }
    }
}

/** What the game gives an option of the kind at level 85, at +15, roughly: what the field starts from. */
private fun aTypical(type: StatType): String = when (type) {
    StatType.Attack -> "500"
    StatType.Health -> "3000"
    StatType.Defense -> "250"
    StatType.Speed -> "40"
    else -> "50"
}

/** A hero's stats at max level, awake, without gear. */
@Composable
internal fun HeroEditorDialog(onDismiss: () -> Unit, onAdd: (Hero) -> Unit) {
    var name by remember { mutableStateOf("") }
    // 공격력, 생명력, 방어력, 속도, 치명타 확률, 치명타 피해, 적중, 효과 저항, 연속 공격
    val values = remember { mutableStateListOf("1000", "6000", "500", "100", "15", "150", "0", "0", "3") }
    // the three combat stats (the first three) are what flats are a percent of, so they are above zero; the rest may be
    // 0, and a field left empty is one
    val ready = name.isNotBlank() && values.indices.all { index ->
        (values[index].toDoubleOrNull() ?: if (index >= 3) 0.0 else null)?.let { if (index < 3) it > 0.0 else it >= 0.0 } ?: false
    }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("영웅 직접 추가") },
        text = {
            Column(
                modifier = Modifier.verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.sm),
            ) {
                androidx.compose.material3.OutlinedTextField(
                    value = name,
                    onValueChange = { name = it.take(40) },
                    label = { Text("이름") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                for (index in values.indices step 2) {
                    FieldLine(
                        first = { HeroNumber(values, index) },
                        second = { if (index + 1 < values.size) HeroNumber(values, index + 1) },
                    )
                }
                Note("각성·최고 레벨의 능력치를, 장비를 빼고 적어 주세요. 저장 파일을 가져오면 이렇게 적지 않아도 됩니다.")
            }
        },
        confirmButton = {
            TextButton(
                enabled = ready,
                onClick = {
                    val number = { index: Int -> values[index].toDoubleOrNull() ?: 0.0 }
                    onAdd(
                        Hero(
                            id = "", name = name.trim(),
                            atk = number(0), hp = number(1), def = number(2), speed = number(3),
                            critChance = number(4), critDamage = number(5), effectiveness = number(6),
                            effectResistance = number(7), dualAttack = number(8),
                        ),
                    )
                },
            ) { Text("추가") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("취소") } },
    )
}

private val HERO_LABELS = listOf("공격력", "생명력", "방어력", "속도", "치명타 확률 (%)", "치명타 피해 (%)", "적중 (%)", "효과 저항 (%)", "연속 공격 (%)")

@Composable
private fun HeroNumber(values: MutableList<String>, index: Int) {
    ValueField(
        label = HERO_LABELS[index],
        value = values[index].toDoubleOrNull() ?: 0.0,
        onValue = { values[index] = it?.toString() ?: "" },
        modifier = Modifier.fillMaxWidth(),
        zeroIsEmpty = true,      // nothing typed shows as nothing, not as a zero that is not there
    )
}
