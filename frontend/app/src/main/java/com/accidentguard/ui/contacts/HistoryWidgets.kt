package com.accidentguard.ui.contacts

import android.app.DatePickerDialog
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.accidentguard.ui.theme.LocalUserColors
import java.util.Calendar

internal class HistoryColors(dark: Boolean) {
    val header = Color(0xFF6417D4)
    val background = if (dark) Color(0xFF161320) else Color(0xFFF5F2FC)
    val surface = if (dark) Color(0xFF252033) else Color.White
    val selected = if (dark) Color(0xFF493066) else Color(0xFFE8D5FA)
    val purple = if (dark) Color(0xFFCEAEFF) else Color(0xFF6426B4)
    val text = if (dark) Color(0xFFF6F0FF) else Color(0xFF25212A)
    val muted = if (dark) Color(0xFFC4BBCE) else Color(0xFF756D7D)
    val success = if (dark) Color(0xFF83E0B0) else Color(0xFF198052)
    val missed = if (dark) Color(0xFFFF969F) else Color(0xFFB82D38)
    val call = if (dark) Color(0xFF173C32) else Color(0xFFE0F3E9)
    val divider = if (dark) Color(0xFF40384C) else Color(0xFFEAE7ED)
    val border = if (dark) Color(0xFF52475E) else Color(0xFFE1DDE8)
}

@Composable
internal fun historyColors(): HistoryColors {
    val dark = LocalUserColors.current.isDark
    return remember(dark) { HistoryColors(dark) }
}

@Composable
internal fun ContactsHeader(count: Int, history: Boolean, back: () -> Unit, add: () -> Unit, tab: (Boolean) -> Unit) {
    Column(Modifier.fillMaxWidth().background(historyColors().header).statusBarsPadding()) {
        Row(Modifier.fillMaxWidth().padding(horizontal = 4.dp, vertical = 9.dp),
            verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = back) { Icon(Icons.Rounded.ArrowBack, "Back", tint = Color.White) }
            Column(Modifier.weight(1f).padding(horizontal = 4.dp)) {
                Text("Emergency Contacts", color = Color.White, fontSize = 22.sp,
                    fontWeight = FontWeight.SemiBold, lineHeight = 27.sp)
                Text("$count trusted contact${if (count == 1) "" else "s"}", color = Color(0xFFE9DBFF),
                    fontSize = 13.sp, lineHeight = 19.sp)
            }
            IconButton(onClick = add) {
                Icon(Icons.Outlined.PersonAdd, "Add emergency contact", tint = Color.White, modifier = Modifier.size(26.dp))
            }
        }
        Row(Modifier.fillMaxWidth().selectableGroup()) {
            listOf("Contacts", "Call History").forEachIndexed { i, label ->
                val selected = history == (i == 1)
                Box(Modifier.weight(1f).heightIn(min = 48.dp)
                    .selectable(selected, role = Role.Tab, onClick = { tab(i == 1) }), contentAlignment = Alignment.Center) {
                    Text(label, modifier = Modifier.padding(vertical = 12.dp), fontSize = 17.sp,
                        fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                        color = if (selected) Color.White else Color(0xFFE2CDFC))
                    if (selected) Box(Modifier.align(Alignment.BottomCenter).fillMaxWidth(.86f)
                        .height(3.dp).background(Color.White, CircleShape))
                }
            }
        }
    }
}

@Composable
internal fun HistorySearchBar(value: String, placeholder: String, update: (String) -> Unit, filter: (() -> Unit)? = null) {
    val colors = historyColors()
    val focus = LocalFocusManager.current
    Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 16.dp, top = 14.dp)
        .heightIn(min = 50.dp).background(colors.surface, CircleShape)
        .border(1.dp, colors.border, CircleShape).padding(start = 16.dp, end = 4.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Icon(Icons.Rounded.Search, null, tint = colors.muted, modifier = Modifier.size(22.dp))
        BasicTextField(value, { update(it.take(100)) }, Modifier.weight(1f).padding(start = 10.dp),
            singleLine = true, keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
            keyboardActions = KeyboardActions(onSearch = { focus.clearFocus() }),
            textStyle = TextStyle(color = colors.text, fontSize = 15.sp),
            cursorBrush = SolidColor(colors.purple),
            decorationBox = { content ->
                Box(Modifier.heightIn(min = 48.dp).padding(vertical = 6.dp), contentAlignment = Alignment.CenterStart) {
                    if (value.isEmpty()) Text(placeholder, color = colors.muted, fontSize = 15.sp)
                    content()
                }
            })
        if (value.isNotEmpty()) IconButton(onClick = { update("") }) {
            Icon(Icons.Rounded.Close, "Clear search", tint = colors.muted, modifier = Modifier.size(20.dp))
        }
        if (filter != null) IconButton(onClick = { focus.clearFocus(); filter() }) {
            Icon(Icons.Outlined.Tune, "Filter call history", tint = colors.purple)
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun ChoiceChips(choices: Map<String, String>, selected: String, wrap: Boolean = false, choose: (String) -> Unit) {
    val c = historyColors()
    val chips: @Composable () -> Unit = {
        choices.forEach { (value, label) ->
            val chosen = value == selected
            Box(Modifier.heightIn(min = 48.dp).widthIn(min = 48.dp).clip(CircleShape)
                .selectable(chosen, role = Role.RadioButton, onClick = { choose(value) }),
                contentAlignment = Alignment.Center) {
                Surface(shape = CircleShape, color = if (chosen) c.selected else c.surface,
                    border = if (chosen) null else BorderStroke(1.dp, c.border)) {
                    Text(label, fontSize = 13.sp, lineHeight = 18.sp, color = c.purple,
                        fontWeight = if (chosen) FontWeight.SemiBold else FontWeight.Medium,
                        modifier = Modifier.padding(horizontal = 15.dp, vertical = 8.dp))
                }
            }
        }
    }
    if (wrap) {
        FlowRow(Modifier.fillMaxWidth().selectableGroup(), horizontalArrangement = Arrangement.spacedBy(7.dp)) { chips() }
    } else {
        Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).selectableGroup(),
            horizontalArrangement = Arrangement.spacedBy(7.dp)) { chips() }
    }
}

@Composable
internal fun ContactAvatar(name: String, group: Boolean = false, missed: Boolean = false) {
    val ink = Color(0xFF6426B4)
    val fill = when {
        group -> Color(0xFFE8DFF6)
        missed -> Color(0xFFFBE4E8)
        else -> Color(0xFFDFD1F8)
    }
    val initials = remember(name) { name.initials() }
    Box(Modifier.size(46.dp).background(fill, CircleShape), contentAlignment = Alignment.Center) {
        when {
            group -> Icon(Icons.Rounded.Groups, "Group call", tint = ink, modifier = Modifier.size(27.dp))
            initials.isBlank() -> Icon(Icons.Rounded.Person, null, tint = ink)
            else -> Text(initials, color = ink, fontSize = 16.sp, fontWeight = FontWeight.SemiBold, maxLines = 1)
        }
    }
}

@Composable
internal fun PhoneButton(description: String, onCall: () -> Unit) {
    val c = historyColors()
    IconButton(onClick = onCall, modifier = Modifier.size(48.dp)) {
        Box(Modifier.size(38.dp).background(c.call, CircleShape), contentAlignment = Alignment.Center) {
            Icon(Icons.Outlined.Phone, description, tint = c.success, modifier = Modifier.size(21.dp))
        }
    }
}

@Composable
private fun DateChoice(title: String, value: Long?, update: (Long) -> Unit) {
    val context = LocalContext.current
    var picking by remember { mutableStateOf(false) }
    OutlinedButton(onClick = { picking = true }) { Text(if (value == null) title else fullDate(value)) }
    if (picking) DisposableEffect(context) {
        val calendar = Calendar.getInstance().apply { value?.let { timeInMillis = it } }
        val picker = DatePickerDialog(context, { _, year, month, day ->
            calendar.set(year, month, day)
            update(dayStart(calendar.timeInMillis))
        }, calendar.get(Calendar.YEAR), calendar.get(Calendar.MONTH), calendar.get(Calendar.DAY_OF_MONTH))
        picker.setOnDismissListener { picking = false }
        picker.show()
        onDispose { picker.dismiss() }
    }
}

// Both authorization and custom dates can change the content size after the sheet opens.
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun HistorySheet(close: () -> Unit, content: @Composable () -> Unit) {
    val sheet = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    var height by remember { mutableIntStateOf(0) }
    ModalBottomSheet(onDismissRequest = close, containerColor = historyColors().surface, sheetState = sheet) {
        Box(Modifier.fillMaxWidth().onSizeChanged { height = it.height }) { content() }
        LaunchedEffect(height) {
            if (height > 0 && sheet.isVisible) sheet.expand()
        }
    }
}

@Composable
internal fun HistoryFilterSheet(applied: HistoryFilters, close: () -> Unit, apply: (HistoryFilters) -> Unit) {
    val c = historyColors()
    var draft by remember { mutableStateOf(applied) }
    val valid = draft.range != RangeChoice.CUSTOM || (draft.from ?: Long.MAX_VALUE) <= (draft.through ?: -1L)
    HistorySheet(close) {
        Column(Modifier.fillMaxWidth().navigationBarsPadding().padding(horizontal = 18.dp)) {
            Text("Filter call history", fontWeight = FontWeight.SemiBold, fontSize = 20.sp, color = c.text)
            Column(Modifier.weight(1f, fill = false).verticalScroll(rememberScrollState()).padding(top = 12.dp)) {
                Text("Call direction", color = c.text, fontWeight = FontWeight.Medium)
                ChoiceChips(directions, draft.direction, wrap = true) { draft = draft.copy(direction = it) }
                Text("Date range", color = c.text, fontWeight = FontWeight.Medium)
                ChoiceChips(RangeChoice.values().associate { it.name to it.label }, draft.range.name, wrap = true) {
                    draft = draft.copy(range = RangeChoice.valueOf(it))
                }
                if (draft.range == RangeChoice.CUSTOM) {
                    DateChoice("Start date", draft.from) { draft = draft.copy(from = it) }
                    DateChoice("End date", draft.through) { draft = draft.copy(through = it) }
                    if (!valid) Text("Choose a start date and an end date on or after it.", color = c.muted)
                }
                Text("Call type", color = c.text, fontWeight = FontWeight.Medium)
                ChoiceChips(callTypes, draft.kind, wrap = true) { draft = draft.copy(kind = it) }
                Text("Call status", color = c.text, fontWeight = FontWeight.Medium)
                ChoiceChips(outcomes, draft.status, wrap = true) { draft = draft.copy(status = it) }
            }
            Row(Modifier.fillMaxWidth().padding(vertical = 12.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                TextButton(onClick = { draft = HistoryFilters() }) { Text("Reset") }
                Button(enabled = valid, onClick = { apply(draft) },
                    colors = ButtonDefaults.buttonColors(containerColor = c.header)) { Text("Apply Filters") }
            }
        }
    }
}
