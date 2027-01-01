package com.aliothmoon.maafw.gearopt

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ExposedDropdownMenuAnchorType
import androidx.compose.material3.ExposedDropdownMenuBox
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedCard
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.aliothmoon.maafw.theme.MaaDesignTokens

/** A titled card of the tab: a title, a line under it, the content. */
@Composable
internal fun Section(title: String, subtitle: String? = null, content: @Composable () -> Unit) {
    OutlinedCard(modifier = Modifier.fillMaxWidth()) {
        Column(
            modifier = Modifier.padding(MaaDesignTokens.Spacing.lg),
            verticalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.md),
        ) {
            Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            if (subtitle != null) {
                Text(subtitle, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            content()
        }
    }
}

/** The name of a line of inputs. */
@Composable
internal fun LineLabel(text: String) {
    Text(text, style = MaterialTheme.typography.labelLarge)
}

/** A line of smaller, quieter text. */
@Composable
internal fun Note(text: String) {
    Text(text, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
}

/** A gap across the line. */
@Composable
internal fun Gap(width: Dp = MaaDesignTokens.Spacing.sm) = Spacer(Modifier.width(width))

private val TYPED = Regex("\\d{0,6}(\\.\\d{0,2})?")

/** What the field says for a value: nothing for a zero that means "none", and never a grouping comma — what the field
 *  shows is what a digit typed at its end is added to. */
internal fun fieldText(value: Double, zeroIsEmpty: Boolean): String =
    if (zeroIsEmpty && value == 0.0) "" else GearFormat.number(value, grouped = false)

/** What the field takes of what is typed into it: without the grouping commas of a number pasted in. Null when it is
 *  not one of its numbers (six digits at most, two decimals at most, nothing below zero). */
internal fun taken(what: String): String? = what.replace(",", "").takeIf(TYPED::matches)

/** Whether the field showing [text] does not say [value] — a preset was chosen, a file came in — and is to be made to.
 *  What was typed and says the value it sent out is left as typed: writing it again took the dot just typed away and
 *  moved the cursor. */
internal fun saysOtherwise(text: String, value: Double): Boolean = text.toDoubleOrNull() != value

/** What a number field shows while a number is typed into it: what was typed, as typed, until a value from outside —
 *  a preset chosen, a file come in — says something else. */
internal class FieldText(first: String, private val zeroIsEmpty: Boolean) {
    var text: String by mutableStateOf(first)
        private set

    /** What was typed into it. False when it is none of its numbers: the field keeps what it had. */
    fun typed(what: String): Boolean {
        val plain = taken(what) ?: return false
        text = plain
        return true
    }

    /** The value the field is given changed — it heard what was typed, or something else came. */
    fun follows(value: Double) {
        if (saysOtherwise(text, value)) text = fieldText(value, zeroIsEmpty)
    }
}

/**
 * A number typed in. What is typed goes out as soon as it parses (null while it is empty or not a number), and when
 * the value from outside is not what the field says — a preset was chosen, a file came in — the field follows it.
 */
@Composable
internal fun ValueField(
    label: String,
    value: Double,
    onValue: (Double?) -> Unit,
    modifier: Modifier = Modifier,
    zeroIsEmpty: Boolean = false,
) {
    val field = remember(label) { FieldText(fieldText(value, zeroIsEmpty), zeroIsEmpty) }
    LaunchedEffect(value) { field.follows(value) }
    OutlinedTextField(
        value = field.text,
        onValueChange = { typed -> if (field.typed(typed)) onValue(field.text.toDoubleOrNull()) },
        label = { Text(label) },
        singleLine = true,
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
        modifier = modifier.widthIn(min = 112.dp),
    )
}

/** More choices than this do not open in the menu under the field, which makes all of them at once: they open in a
 *  window of their own, made as they come into view. */
private const val MADE_AT_ONCE = 30

/** One of a few, picked from a list that opens under the field; of many, from a window of their own. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun <T> ChoiceField(
    label: String,
    options: List<T>,
    selected: T?,
    text: (T) -> String,
    onPick: (T) -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
) {
    var open by remember { mutableStateOf(false) }
    var picking by remember { mutableStateOf(false) }
    val many = options.size > MADE_AT_ONCE
    // the menu's own content cannot hold a list that makes its rows as they are seen: the menu asks for the width
    // its content would take at its most, and such a list cannot say (the app would stop). A window can.
    ExposedDropdownMenuBox(expanded = open && !many, onExpandedChange = { if (enabled) { if (many) picking = it else open = it } }, modifier = modifier) {
        OutlinedTextField(
            value = selected?.let(text) ?: "",
            onValueChange = {},
            readOnly = true,
            enabled = enabled,
            label = { Text(label) },
            singleLine = true,
            modifier = Modifier.fillMaxWidth().menuAnchor(ExposedDropdownMenuAnchorType.PrimaryNotEditable),
        )
        if (!many) {
            ExposedDropdownMenu(expanded = open, onDismissRequest = { open = false }) {
                for (option in options) {
                    DropdownMenuItem(text = { Text(text(option)) }, onClick = { onPick(option); open = false })
                }
            }
        }
    }
    if (picking) {
        LongChoiceDialog(title = label, options = options, selected = selected, text = text, onPick = { onPick(it); picking = false }, onDismiss = { picking = false })
    }
}

/** The choices of a long list: found by what is typed, opened on the one chosen, and made as they come into view. */
@Composable
private fun <T> LongChoiceDialog(
    title: String,
    options: List<T>,
    selected: T?,
    text: (T) -> String,
    onPick: (T) -> Unit,
    onDismiss: () -> Unit,
) {
    var lookingFor by rememberSaveable { mutableStateOf("") }
    val wanted = lookingFor.trim()
    val shown = remember(options, wanted) { if (wanted.isEmpty()) options else options.filter { text(it).contains(wanted, ignoreCase = true) } }
    val list = rememberLazyListState(initialFirstVisibleItemIndex = selected?.let(options::indexOf)?.coerceAtLeast(0) ?: 0)
    // typed after a long scroll, the first of what is found is shown, not wherever the scroll had stopped
    LaunchedEffect(wanted) { if (wanted.isNotEmpty()) list.scrollToItem(0) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = {
            Column {
                OutlinedTextField(
                    value = lookingFor,
                    onValueChange = { lookingFor = it },
                    label = { Text("찾기") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                LazyColumn(state = list, modifier = Modifier.heightIn(max = 420.dp)) {
                    items(shown.size) { index ->
                        val option = shown[index]
                        DropdownMenuItem(text = { Text(text(option)) }, onClick = { onPick(option) })
                    }
                }
            }
        },
        confirmButton = { TextButton(onClick = onDismiss) { Text("닫기") } },
    )
}

/** Two fields on one line. */
@Composable
internal fun FieldLine(first: @Composable () -> Unit, second: @Composable () -> Unit) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.md),
    ) {
        androidx.compose.foundation.layout.Box(modifier = Modifier.weight(1f)) { first() }
        androidx.compose.foundation.layout.Box(modifier = Modifier.weight(1f)) { second() }
    }
}
