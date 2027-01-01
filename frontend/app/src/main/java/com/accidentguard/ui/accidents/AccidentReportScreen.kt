package com.accidentguard.ui.accidents

import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.*
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.navigation.NavController
import com.accidentguard.data.model.*
import com.accidentguard.ui.components.rememberGestureMapView
import com.accidentguard.ui.contacts.*
import com.accidentguard.ui.navigation.Screen
import kotlinx.coroutines.delay
import org.osmdroid.util.GeoPoint
import org.osmdroid.views.overlay.Marker

private fun stamp(ms: Long?) = if (ms == null || ms <= 0L) "Time not recorded" else "${fullDate(ms)} · ${eventTime(ms)}"

@Composable
private fun Section(title: String, icon: ImageVector, collapsible: Boolean = false, body: @Composable () -> Unit) {
    val c = historyColors()
    var expanded by rememberSaveable(title) { mutableStateOf(!collapsible) }
    Surface(shape = RoundedCornerShape(16.dp), color = c.surface, contentColor = c.text) {
        Column(Modifier.fillMaxWidth()) {
            val toggle = if (collapsible) Modifier.clickable { expanded = !expanded }
                .semantics { stateDescription = if (expanded) "Expanded" else "Collapsed" } else Modifier
            Row(toggle.fillMaxWidth().heightIn(min = 56.dp).padding(horizontal = 15.dp, vertical = 13.dp),
                verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Icon(icon, null, tint = c.purple, modifier = Modifier.size(22.dp))
                Text(title, fontWeight = FontWeight.SemiBold, fontSize = 16.sp, lineHeight = 21.sp,
                    modifier = Modifier.weight(1f).semantics { heading() })
                if (collapsible) Icon(if (expanded) Icons.Rounded.ExpandLess else Icons.Rounded.ExpandMore, null, tint = c.muted)
            }
            if (expanded) Column(Modifier.fillMaxWidth().padding(start = 15.dp, end = 15.dp, bottom = 15.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp)) {
                HorizontalDivider(color = c.divider)
                body()
            }
        }
    }
}

@Composable
private fun Fact(name: String, value: String) {
    val c = historyColors()
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Text(name, Modifier.weight(.42f), color = c.muted, fontSize = 14.sp, lineHeight = 19.sp)
        Text(value.ifBlank { "Not recorded" }, Modifier.weight(.58f), color = c.text, textAlign = TextAlign.End,
            fontWeight = FontWeight.Medium, fontSize = 14.sp, lineHeight = 19.sp)
    }
}

@Composable
private fun Facts(rows: List<ReportFact>) {
    rows.forEach { fact -> Fact(fact.label, listOfNotNull(fact.value, fact.at?.let(::stamp)).joinToString("\n")) }
}

@Composable
private fun Outcome(r: AccidentRecord) {
    val c = historyColors()
    val ink = statusColor(r.outcome)
    val (icon, label) = when (r.outcome) {
        "resolved" -> Icons.Rounded.VerifiedUser to "Emergency resolved"
        "active" -> Icons.Rounded.Emergency to "Emergency in progress"
        "cancelled" -> Icons.Rounded.Cancel to "Emergency cancelled"
        "pending" -> Icons.Rounded.Schedule to "Assistance pending"
        "incomplete" -> Icons.Rounded.WarningAmber to "Response incomplete"
        else -> Icons.Rounded.HelpOutline to "Outcome unavailable"
    }
    Column(Modifier.fillMaxWidth().background(c.surface, RoundedCornerShape(16.dp)).padding(18.dp),
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Icon(icon, null, tint = ink, modifier = Modifier.size(47.dp))
        Text(label, color = ink, fontWeight = FontWeight.SemiBold, fontSize = 20.sp, textAlign = TextAlign.Center)
        Text(stamp(r.occurred), color = c.muted, fontSize = 14.sp, textAlign = TextAlign.Center)
    }
}

@Composable
private fun Overview(report: AccidentReport, model: RecordViewModel) {
    val c = historyColors()
    val r = report.record
    var choose by remember { mutableStateOf(false) }
    Section("Accident overview", Icons.Rounded.Description) {
        Fact("Event", r.title)
        Fact("Vehicle", r.vehicle?.takeIf { it.isNotBlank() } ?: "Vehicle unavailable")
        r.registration?.takeIf { it.isNotBlank() }?.let { Fact("Registration", it) }
        Fact("Location", r.place(model.places))
        Fact("Reported cause", causes[report.cause] ?: "Cause not reported")
        Fact("Detection", when (report.eventType) {
            "manual_sos" -> "Manual SOS"
            "automatic" -> "Automatic"
            "test" -> "Test emergency"
            else -> "Detection method unavailable"
        })
        Fact("Confirmation", when {
            r.kind == "false_alarm" -> "False alarm reported by you"
            report.eventType == "confirmed_accident" -> "Accident confirmed"
            else -> "Confirmation not recorded"
        })
        if (report.editable && !model.reportOffline && model.reportError == null) {
            TextButton(onClick = { choose = true }, enabled = !model.saving) {
                Text(if (model.saving) "Saving…" else "Update your report", color = c.purple)
            }
        }
    }
    if (choose) HistorySheet({ choose = false }) {
        Column(Modifier.fillMaxWidth().navigationBarsPadding().verticalScroll(rememberScrollState()).padding(16.dp)) {
            Text("Reported cause", color = c.text, fontSize = 18.sp, fontWeight = FontWeight.SemiBold)
            Text("Optional. This changes only your account of the event.", color = c.muted)
            val options = causes.filterKeys { it != "false_alarm" || r.outcome == "cancelled" }
            var selected by remember { mutableStateOf(if (r.kind == "false_alarm") "false_alarm" else report.cause ?: "unspecified") }
            ChoiceChips(options, selected, wrap = true) { selected = it }
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                TextButton(onClick = { choose = false }) { Text("Cancel") }
                Button(onClick = { choose = false; model.saveCause(selected) }) { Text("Save report") }
            }
        }
    }
}

@Composable
private fun LocationMap(lat: Double, lon: Double, modifier: Modifier) {
    val map = rememberGestureMapView()
    val c = historyColors()
    LaunchedEffect(map, lat, lon) {
        val spot = GeoPoint(lat, lon)
        map.overlays.clear()
        map.overlays.add(Marker(map).apply {
            title = "Recorded accident location"
            position = spot
            setAnchor(Marker.ANCHOR_CENTER, Marker.ANCHOR_BOTTOM)
        })
        map.controller.setZoom(16.0)
        map.controller.setCenter(spot)
        map.invalidate()
    }
    Box(modifier.clip(RoundedCornerShape(12.dp))) {
        AndroidView(factory = { map }, modifier = Modifier.fillMaxSize().semantics {
            contentDescription = "Map with a marker at the recorded accident location"
        })
        Text("© OpenStreetMap contributors", color = c.text, fontSize = 11.sp,
            modifier = Modifier.align(Alignment.BottomEnd).background(c.surface).padding(horizontal = 5.dp))
    }
}

@Composable
private fun Location(report: AccidentReport, model: RecordViewModel) {
    val r = report.record
    val c = historyColors()
    val lat = report.latitude
    val lon = report.longitude
    var full by remember { mutableStateOf(false) }
    Section("Accident location", Icons.Rounded.LocationOn) {
        if (lat == null || lon == null || !coordinatesValid(lat, lon)) {
            Text("Location unavailable", color = c.muted)
        } else {
            LocationMap(lat, lon, Modifier.fillMaxWidth().height(172.dp))
            val place = model.places[r.id]
            var now by remember(place) { mutableLongStateOf(System.currentTimeMillis()) }
            LaunchedEffect(place) {
                while (place != null && place.label == null && !place.canTry(now) && place.failures < 3) {
                    delay(10000)
                    now = System.currentTimeMillis()
                }
            }
            if (place?.label != null && place.fresh(now)) {
                Text(place.label, fontWeight = FontWeight.SemiBold)
                Text("Approximate mapped location", color = c.muted, fontSize = 13.sp)
            } else {
                Text("Location recorded", fontWeight = FontWeight.SemiBold)
                if (!model.reportOffline) {
                    Text(when {
                        place == null -> "Address lookup shares this location with your device’s geocoding service."
                        place.failures >= 3 -> "Address unavailable. Try again tomorrow."
                        else -> "Address unavailable. You can retry after a short wait."
                    }, color = c.muted, fontSize = 13.sp, lineHeight = 18.sp)
                    OutlinedButton(onClick = { model.resolve(report) },
                        enabled = !model.resolving && place?.canTry(now) != false) {
                        Text(if (model.resolving) "Looking up address…" else "Find approximate address")
                    }
                }
            }
            TextButton(onClick = { full = true }) { Text("View location on map", color = c.purple) }
            if (full) Dialog(onDismissRequest = { full = false }, properties = DialogProperties(usePlatformDefaultWidth = false)) {
                Column(Modifier.fillMaxSize().background(c.surface).systemBarsPadding()) {
                    TextButton(onClick = { full = false }) {
                        Icon(Icons.Rounded.Close, null)
                        Text("Close map")
                    }
                    LocationMap(lat, lon, Modifier.fillMaxWidth().weight(1f))
                }
            }
        }
    }
}

@Composable
private fun Timeline(events: List<ReportEvent>) {
    val c = historyColors()
    Section("Complete rescue timeline", Icons.Rounded.Timeline) {
        if (events.isEmpty() || events.any { it.at == null && it.state != "pending" } || events.size <= 1)
            Text("Some historical response information was not recorded.", color = c.muted, fontSize = 13.sp)
        Column {
            events.forEachIndexed { index, e ->
                val color = statusColor(e.state)
                val (icon, status) = when (e.state) {
                    "done" -> Icons.Rounded.Check to "Recorded"
                    "failed" -> Icons.Rounded.PriorityHigh to "Failed"
                    "pending" -> Icons.Rounded.Schedule to "Pending"
                    "cancelled" -> Icons.Rounded.Close to "Cancelled"
                    else -> Icons.Rounded.HelpOutline to "Unverified"
                }
                Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min)) {
                    Column(Modifier.width(30.dp).fillMaxHeight(), horizontalAlignment = Alignment.CenterHorizontally) {
                        Icon(icon, status, tint = color, modifier = Modifier.size(27.dp)
                            .background(color.copy(alpha = .12f), CircleShape).padding(4.dp))
                        if (index != events.lastIndex) Box(Modifier.width(2.dp).weight(1f).background(c.divider))
                    }
                    Column(Modifier.weight(1f).padding(start = 10.dp, bottom = 15.dp)) {
                        Text(e.title, fontSize = 15.sp, lineHeight = 20.sp, fontWeight = FontWeight.SemiBold)
                        e.note?.let { Text(it, color = c.muted, fontSize = 13.sp, lineHeight = 18.sp) }
                        Text(if (e.at == null && e.state == "pending") "Pending" else stamp(e.at),
                            color = c.muted, fontSize = 13.sp, lineHeight = 18.sp)
                    }
                }
            }
        }
    }
}

@Composable
private fun ResponseTimes(report: AccidentReport) {
    val c = historyColors()
    Section("Response summary", Icons.Rounded.Timer) {
        val metrics = listOf("Ambulance arrival" to report.arrival,
            if (report.total == null && report.hospitalTime != null) "Time to hospital" to report.hospitalTime
            else "Total response" to report.total)
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(9.dp)) {
            metrics.forEach { (label, value) ->
                Column(Modifier.weight(1f).background(c.background, RoundedCornerShape(12.dp)).padding(10.dp),
                    horizontalAlignment = Alignment.CenterHorizontally) {
                    Text(formatElapsed(value), fontWeight = FontWeight.SemiBold, fontSize = 17.sp,
                        color = c.purple, textAlign = TextAlign.Center)
                    Text(label, color = c.muted, fontSize = 13.sp, lineHeight = 18.sp, textAlign = TextAlign.Center)
                }
            }
        }
        Text("Measured from emergency registration.", color = c.muted, fontSize = 13.sp)
    }
}

@Composable
private fun Communication(report: AccidentReport, nav: NavController, model: RecordViewModel) {
    val c = historyColors()
    Section("Emergency call activity", Icons.Rounded.Call, true) {
        Facts(report.notices)
        if (model.reportOffline) Text("Connect to view call details.", color = c.muted)
        else if (report.calls.isEmpty()) Text("No completed call records available.", color = c.muted)
        else report.calls.forEach { call ->
            Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).clickable(onClickLabel = "View call details") {
                if (model.valid() && nav.currentDestination?.route == Screen.AccidentReport.route)
                    nav.navigate(Screen.CallDetails.createRoute(call.id)) { launchSingleTop = true }
            }.padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                ContactAvatar(call.peerName, call.isGroup, call.missed)
                Column(Modifier.weight(1f).padding(horizontal = 10.dp)) {
                    Text(call.peerName, fontWeight = FontWeight.SemiBold)
                    Text("${directions[call.direction] ?: "Direction unavailable"} · ${call.statusLabel()}",
                        color = if (call.missed) c.missed else c.muted, fontSize = 13.sp)
                    Text(if (call.callKind == "CALLBACK") "Callback" else attemptLabel(call.attemptNumber),
                        color = c.muted, fontSize = 13.sp)
                    Text(stamp(call.createdAtMs), color = c.muted, fontSize = 13.sp)
                    call.spanLabel()?.let { Text("Observed connection · $it", color = c.muted, fontSize = 13.sp) }
                }
                Icon(Icons.Rounded.ChevronRight, null, tint = c.muted)
            }
        }
    }
}

@Composable
internal fun AccidentReportScreen(nav: NavController, id: Long, model: RecordViewModel) {
    val c = historyColors()
    val report = model.report?.takeIf { it.record.id == id && model.valid() }
    val scroll = rememberScrollState()
    DisposableEffect(id, model) {
        model.open(id)
        onDispose { model.closeReport(id) }
    }
    Scaffold(topBar = { RecordBar("Accident Report", nav) }, containerColor = c.background) { insets ->
        Column(Modifier.fillMaxSize().padding(insets).verticalScroll(scroll).padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(13.dp)) {
            if (model.reportLoading) LinearProgressIndicator(Modifier.fillMaxWidth(), color = c.purple)
            model.reportError?.let { message -> RecordNotice(message) { model.open(id, true) } }
            if (report != null) {
                Outcome(report.record)
                Overview(report, model)
                Location(report, model)
                Timeline(report.events)
                ResponseTimes(report)
                Section("Hospital details", Icons.Rounded.LocalHospital, true) { Facts(report.hospitals) }
                Section("Ambulance details", Icons.Rounded.LocalShipping, true) { Facts(report.trips) }
                Communication(report, nav, model)
                Section("Technical information", Icons.Rounded.Tune, true) {
                    Fact("Incident ID", id.toString())
                    report.latitude?.let { Fact("Latitude", it.toString()) }
                    report.longitude?.let { Fact("Longitude", it.toString()) }
                    report.source?.let { Fact("Location source", it) }
                    report.impact?.let { Fact("Recorded impact", "$it g") }
                    report.eventType?.let { Fact("Event type", it) }
                    report.record.occurred?.let { Fact("Registered", stamp(it)) }
                }
            }
        }
    }
}
