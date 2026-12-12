package com.aliothmoon.maafw.gearopt

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ExposedDropdownMenuAnchorType
import androidx.compose.material3.ExposedDropdownMenuBox
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedCard
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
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

/** What the field says for a value: nothing for a zero that means "none". */
private fun shown(value: Double, zeroIsEmpty: Boolean): String = if (zeroIsEmpty && value == 0.0) "" else GearFormat.number(value)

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
    var text by remember(label) { mutableStateOf(shown(value, zeroIsEmpty)) }
    LaunchedEffect(value) { text = shown(value, zeroIsEmpty) }
    OutlinedTextField(
        value = text,
        onValueChange = { typed ->
            if (TYPED.matches(typed)) {
                text = typed
                onValue(typed.toDoubleOrNull())
            }
        },
        label = { Text(label) },
        singleLine = true,
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
        modifier = modifier.widthIn(min = 112.dp),
    )
}

/** One of a few, picked from a list that opens under the field. */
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
    ExposedDropdownMenuBox(expanded = open, onExpandedChange = { if (enabled) open = it }, modifier = modifier) {
        OutlinedTextField(
            value = selected?.let(text) ?: "",
            onValueChange = {},
            readOnly = true,
            enabled = enabled,
            label = { Text(label) },
            singleLine = true,
            modifier = Modifier.fillMaxWidth().menuAnchor(ExposedDropdownMenuAnchorType.PrimaryNotEditable),
        )
        ExposedDropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            for (option in options) {
                DropdownMenuItem(text = { Text(text(option)) }, onClick = { onPick(option); open = false })
            }
        }
    }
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
