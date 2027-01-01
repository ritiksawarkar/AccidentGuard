package com.accidentguard.ui.accidents

import android.app.DatePickerDialog
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.*
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.material3.pulltorefresh.PullToRefreshContainer
import androidx.compose.material3.pulltorefresh.rememberPullToRefreshState
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.nestedscroll.nestedScroll
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.semantics.*
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.navigation.NavController
import com.accidentguard.data.model.*
import com.accidentguard.ui.components.UserBottomNavigation
import com.accidentguard.ui.contacts.*
import com.accidentguard.ui.navigation.Screen
import com.accidentguard.ui.theme.LocalUserColors
import java.util.Calendar
import java.util.TimeZone
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.launch

@Composable
internal fun statusColor(outcome: String): Color {
    val c = historyColors()
    val dark = LocalUserColors.current.isDark
    return when (outcome) {
        "resolved", "done" -> c.success
        "active", "failed" -> c.missed
        "pending", "cancelled", "incomplete" -> if (dark) Color(0xFFFFCE85) else Color(0xFF965107)
        else -> c.muted
    }
}

@Composable
internal fun RecordBar(title: String, nav: NavController, refresh: (() -> Unit)? = null, busy: Boolean = false) {
    Row(Modifier.fillMaxWidth().background(historyColors().header).statusBarsPadding()
        .padding(horizontal = 4.dp, vertical = 9.dp), verticalAlignment = Alignment.CenterVertically) {
        IconButton(onClick = { if (!nav.popBackStack()) nav.navigate(Screen.Dashboard.route) }) {
            Icon(Icons.Rounded.ArrowBack, "Back", tint = Color.White)
        }
        Column(Modifier.weight(1f).padding(horizontal = 5.dp)) {
            Text(title, fontSize = 22.sp, lineHeight = 27.sp, fontWeight = FontWeight.SemiBold, color = Color.White)
            if (refresh != null) Text("Your past accidents and emergencies", color = Color(0xFFE9DBFF),
                fontSize = 13.sp, lineHeight = 18.sp)
        }
        if (refresh != null) IconButton(onClick = refresh, enabled = !busy) {
            Icon(Icons.Rounded.Refresh, "Refresh emergency history", tint = Color.White)
        }
    }
}

@Composable
internal fun RecordNotice(message: String, retry: () -> Unit) {
    val c = historyColors()
    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 5.dp),
        horizontalAlignment = Alignment.CenterHorizontally) {
        Text(message, color = c.muted, textAlign = TextAlign.Center,
            modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
        TextButton(onClick = retry) { Text("Retry", color = c.purple) }
    }
}

@Composable
private fun SearchControls(model: RecordViewModel, filters: () -> Unit, change: (RecordFilters, String) -> Unit) {
    val c = historyColors()
    val focus = LocalFocusManager.current
    val label = "Search location, vehicle or date"
    Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 16.dp, top = 14.dp)
        .background(c.surface, CircleShape).border(1.dp, c.border, CircleShape)
        .heightIn(min = 50.dp).padding(start = 15.dp, end = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Icon(Icons.Rounded.Search, null, tint = c.muted)
        BasicTextField(model.text, { change(model.filters, it) },
            Modifier.weight(1f).padding(horizontal = 7.dp).semantics { contentDescription = label },
            singleLine = true, textStyle = TextStyle(fontSize = 14.sp, color = c.text),
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
            keyboardActions = KeyboardActions(onSearch = { focus.clearFocus() }),
            decorationBox = { field ->
                Box(Modifier.heightIn(min = 48.dp).padding(vertical = 7.dp), contentAlignment = Alignment.CenterStart) {
                    if (model.text.isEmpty()) Text(label, color = c.muted, fontSize = 14.sp, lineHeight = 17.sp)
                    field()
                }
            })
        if (model.text.isNotEmpty()) IconButton(onClick = { change(model.filters, "") }) {
            Icon(Icons.Rounded.Close, "Clear search", tint = c.muted)
        }
        val advanced = model.filters.advanced
        IconButton(onClick = { focus.clearFocus(); filters() },
            modifier = Modifier.background(if (advanced) c.selected else Color.Transparent, CircleShape)) {
            Icon(Icons.Rounded.Tune, if (advanced) "Edit active filters" else "Filter emergency history", tint = c.purple)
        }
    }
    Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp)
        .horizontalScroll(rememberScrollState()).selectableGroup(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        for ((code, labelText) in listOf("all" to "All", "accident" to "Accidents", "manual_sos" to "SOS", "cancelled" to "Cancelled")) {
            val selected = model.filters.quick == code
            Box(Modifier.sizeIn(minWidth = 48.dp, minHeight = 48.dp).clip(CircleShape)
                .selectable(selected, role = Role.RadioButton) { change(model.filters.select(code), model.text) },
                contentAlignment = Alignment.Center) {
                Surface(shape = CircleShape, color = if (selected) c.selected else c.surface,
                    border = if (selected) null else BorderStroke(1.dp, c.border)) {
                    Text(labelText, Modifier.padding(horizontal = 11.dp, vertical = 8.dp), color = c.purple,
                        fontSize = 13.sp, lineHeight = 18.sp, fontWeight = FontWeight.Medium)
                }
            }
        }
    }
}

@Composable
private fun RangeButton(label: String, value: Long?, set: (Long) -> Unit) {
    val context = LocalContext.current
    var shown by remember { mutableStateOf(false) }
    TextButton(onClick = { shown = true }) { Text(if (value == null) label else "$label · ${fullDate(value)}") }
    if (shown) DisposableEffect(context) {
        val date = Calendar.getInstance().apply { value?.let { timeInMillis = it } }
        val picker = DatePickerDialog(context, { _, y, m, d ->
            date.set(y, m, d)
            set(dayStart(date.timeInMillis))
        }, date.get(Calendar.YEAR), date.get(Calendar.MONTH), date.get(Calendar.DAY_OF_MONTH))
        picker.datePicker.minDate = 0L
        picker.setOnDismissListener { shown = false }
        picker.show()
        onDispose { picker.dismiss() }
    }
}

@Composable
private fun RecordSheet(model: RecordViewModel, close: () -> Unit, apply: (RecordFilters) -> Unit) {
    val c = historyColors()
    var draft by remember { mutableStateOf(model.filters) }
    HistorySheet(close) {
        Column(Modifier.fillMaxWidth().navigationBarsPadding().padding(horizontal = 16.dp)) {
            Text("Filter emergency history", color = c.text, fontSize = 20.sp, fontWeight = FontWeight.SemiBold)
            Column(Modifier.weight(1f, false).verticalScroll(rememberScrollState()).padding(top = 12.dp)) {
                Text("Emergency type", color = c.text)
                ChoiceChips(recordTypes, draft.kind, wrap = true) { draft = draft.copy(kind = it) }
                Text("Outcome", color = c.text)
                ChoiceChips(recordOutcomes, draft.outcome, wrap = true) { draft = draft.copy(outcome = it) }
                Text("Vehicle", color = c.text)
                val vehicles = linkedMapOf("all" to "All vehicles")
                model.vehicles.forEach { v ->
                    vehicles[v.id.toString()] = listOfNotNull(v.name, v.registration).joinToString(" · ").ifBlank { "Vehicle unavailable" }
                }
                ChoiceChips(vehicles, draft.vehicle?.toString() ?: "all", wrap = true) { draft = draft.copy(vehicle = it.toLongOrNull()) }
                Text("Date range", color = c.text)
                ChoiceChips(ranges.mapKeys { it.key.toString() }, draft.days.toString(), wrap = true) {
                    draft = draft.copy(days = it.toInt())
                }
                if (draft.days == -1) {
                    RangeButton("Start date", draft.from) { draft = draft.copy(from = it) }
                    RangeButton("End date", draft.through) { draft = draft.copy(through = it) }
                    if (!draft.valid) Text("Choose an end date on or after the start date.", color = c.muted)
                }
            }
            Row(Modifier.fillMaxWidth().padding(vertical = 10.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                TextButton(onClick = { draft = RecordFilters() }) { Text("Reset", color = c.purple) }
                Button(onClick = { apply(draft) }, enabled = draft.valid,
                    colors = ButtonDefaults.buttonColors(containerColor = c.header)) { Text("Apply filters") }
            }
        }
    }
}

@Composable
private fun RecordRow(record: AccidentRecord, address: String, first: Boolean, last: Boolean, open: () -> Unit) {
    val c = historyColors()
    val tint = statusColor(record.outcome)
    val icon = when (record.kind) {
        "manual_sos" -> Icons.Rounded.Sos
        "accident" -> Icons.Rounded.DirectionsCar
        "false_alarm" -> Icons.Rounded.NotificationsOff
        "test" -> Icons.Rounded.Science
        else -> Icons.Rounded.HealthAndSafety
    }
    val top = if (first) 16.dp else 0.dp
    val bottom = if (last) 16.dp else 0.dp
    val scale = LocalDensity.current.fontScale
    Column(Modifier.padding(horizontal = 16.dp).fillMaxWidth()
        .clip(RoundedCornerShape(top, top, bottom, bottom)).background(c.surface)) {
        Row(Modifier.fillMaxWidth().clickable(onClickLabel = "Open accident report", onClick = open)
            .padding(start = 12.dp, end = 8.dp, top = 13.dp, bottom = 13.dp)) {
            Box(Modifier.size(40.dp).background(c.selected, CircleShape), contentAlignment = Alignment.Center) {
                Icon(icon, null, tint = c.purple, modifier = Modifier.size(23.dp))
            }
            BoxWithConstraints(Modifier.weight(1f).padding(start = 11.dp)) {
                val stacked = maxWidth < 250.dp || scale > 1.15f
                Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.Top) {
                        Text(record.title, color = c.text, fontWeight = FontWeight.SemiBold, fontSize = 16.sp,
                            lineHeight = 20.sp, modifier = Modifier.weight(1f).padding(end = 5.dp))
                        if (!stacked) Text(record.label, color = tint, fontWeight = FontWeight.SemiBold, fontSize = 12.sp,
                            lineHeight = 19.sp, modifier = Modifier.widthIn(max = 100.dp))
                    }
                    if (stacked) Text(record.label, color = tint, fontWeight = FontWeight.SemiBold, fontSize = 13.sp)
                    Text(address, color = c.text, fontSize = 14.sp, lineHeight = 18.sp)
                    Text(listOfNotNull(eventTime(record.occurred), record.vehicle?.takeIf { it.isNotBlank() })
                        .joinToString(" · "), color = c.muted, fontSize = 13.sp, lineHeight = 17.sp)
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(record.response, color = c.muted, fontSize = 13.sp, lineHeight = 17.sp, modifier = Modifier.weight(1f))
                        Icon(Icons.Rounded.ChevronRight, null, tint = c.muted, modifier = Modifier.size(18.dp))
                    }
                }
            }
        }
        if (!last) HorizontalDivider(Modifier.padding(horizontal = 12.dp), color = c.divider)
    }
}

@Composable
private fun SkeletonRecords() {
    val c = historyColors()
    Column(Modifier.padding(horizontal = 16.dp).fillMaxWidth().background(c.surface, RoundedCornerShape(16.dp))
        .semantics { contentDescription = "Loading emergency history" }) {
        repeat(3) {
            Row(Modifier.padding(16.dp)) {
                Box(Modifier.size(40.dp).background(c.divider, CircleShape))
                Column(Modifier.weight(1f).padding(start = 12.dp), verticalArrangement = Arrangement.spacedBy(9.dp)) {
                    listOf(.7f, .9f, .55f).forEach { width ->
                        Box(Modifier.fillMaxWidth(width).height(14.dp).background(c.divider, CircleShape))
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun AccidentHistoryScreen(nav: NavController, model: RecordViewModel) {
    val c = historyColors()
    val scroll = rememberLazyListState()
    val scope = rememberCoroutineScope()
    val pull = rememberPullToRefreshState()
    var sheet by remember { mutableStateOf(false) }
    val context = LocalContext.current
    var today by remember { mutableLongStateOf(dayStart(System.currentTimeMillis())) }
    var zone by remember { mutableStateOf(TimeZone.getDefault().id) }
    val groups = remember(model.rows, today, zone) { recordGroups(model.rows) }
    DisposableEffect(context) {
        val receiver = object : BroadcastReceiver() {
            override fun onReceive(context: Context?, intent: Intent?) {
                today = dayStart(System.currentTimeMillis())
                zone = TimeZone.getDefault().id
                model.start()
            }
        }
        ContextCompat.registerReceiver(context, receiver, IntentFilter().apply {
            addAction(Intent.ACTION_DATE_CHANGED)
            addAction(Intent.ACTION_TIMEZONE_CHANGED)
            addAction(Intent.ACTION_TIME_CHANGED)
        }, ContextCompat.RECEIVER_NOT_EXPORTED)
        onDispose { context.unregisterReceiver(receiver) }
    }
    DisposableEffect(model) {
        model.setHistoryVisible(true)
        onDispose { model.setHistoryVisible(false) }
    }

    LaunchedEffect(model, scroll) {
        snapshotFlow {
            scroll.layoutInfo.visibleItemsInfo
                .mapNotNull { it.key as? Long }
        }.collect { ids ->
            model.prioritizeAddresses(ids)
        }
    }

    LaunchedEffect(model) { model.start() }
    LaunchedEffect(pull.isRefreshing) {
        if (pull.isRefreshing) {
            model.refresh()
            snapshotFlow { model.loading }.first { !it }
            pull.endRefresh()
        }
    }
    fun update(filters: RecordFilters, query: String) {
        model.change(filters, query)
        scope.launch { scroll.scrollToItem(0) }
    }
    Scaffold(containerColor = c.background,
        topBar = { RecordBar("Emergency History", nav, model::refresh, model.loading) },
        bottomBar = { UserBottomNavigation(nav) }) { insets ->
        BoxWithConstraints(Modifier.fillMaxSize().padding(insets)) {
            val compact = maxHeight < 300.dp || LocalDensity.current.fontScale > 1.6f
            Column(Modifier.fillMaxSize()) {
                if (!compact) {
                    SearchControls(model, { sheet = true }, ::update)
                    // Inserting an item above a keyed visible row would leave the notice offscreen.
                    model.error?.let { RecordNotice(it, model::retry) }
                } else {
                    // On short screens keep both the notice and the controls scrollable.
                    LaunchedEffect(model.error) {
                        if (model.error != null) scroll.scrollToItem(1)
                    }
                }
                Box(Modifier.weight(1f).clipToBounds().nestedScroll(pull.nestedScrollConnection)) {
                    LazyColumn(Modifier.fillMaxSize(), state = scroll, contentPadding = PaddingValues(bottom = 20.dp)) {
                        if (compact) item("search") { SearchControls(model, { sheet = true }, ::update) }
                        if (model.loading && groups.isEmpty()) item("loading") { SkeletonRecords() }
                        if (compact) model.error?.let { message ->
                            item("error") { RecordNotice(message, model::retry) }
                        }
                        if (groups.isEmpty() && !model.loading && model.error == null) item("empty") {
                            val filtered = model.filters != RecordFilters() || model.text.isNotBlank()
                            Column(Modifier.fillMaxWidth().padding(25.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                                Text(if (filtered) "No matching emergency records" else "No emergency history yet",
                                    color = c.text, fontWeight = FontWeight.SemiBold, textAlign = TextAlign.Center)
                                if (filtered) TextButton(onClick = { update(RecordFilters(), "") }) {
                                    Text("Clear search or change filters", color = c.purple)
                                } else Text("Your accidents and emergency activity will appear here.",
                                    color = c.muted, textAlign = TextAlign.Center)
                            }
                        }
                        groups.forEach { (day, records) ->
                            item("date-$day", contentType = "date") {
                                Text(dateLabel(day, today), fontSize = 16.sp, fontWeight = FontWeight.Medium,
                                    color = c.purple, modifier = Modifier.padding(start = 18.dp,
                                        top = if (day == groups.keys.first()) 2.dp else 16.dp, bottom = 9.dp).semantics { heading() })
                            }
                            itemsIndexed(records, key = { _, r -> r.id }, contentType = { _, _ -> "emergency" }) { index, r ->
                                RecordRow(r, r.place(model.places), index == 0, index == records.lastIndex) {
                                    if (model.valid() && nav.currentDestination?.route == Screen.AccidentHistory.route)
                                        nav.navigate(Screen.AccidentReport.createRoute(r.id)) { launchSingleTop = true }
                                }
                            }
                        }
                        if (model.more && model.error == null) item("next") {
                            LaunchedEffect(model.rows.lastOrNull()?.id, model.loading) { model.next() }
                            LinearProgressIndicator(Modifier.fillMaxWidth(), color = c.purple)
                        }
                    }
                    if (pull.isRefreshing || pull.progress > 0f) PullToRefreshContainer(pull,
                        Modifier.align(Alignment.TopCenter), containerColor = c.surface, contentColor = c.purple)
                }
            }
        }
    }
    if (sheet) RecordSheet(model, { sheet = false }) { sheet = false; update(it, model.text) }
}
