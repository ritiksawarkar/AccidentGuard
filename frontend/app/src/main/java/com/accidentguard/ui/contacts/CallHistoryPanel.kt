package com.accidentguard.ui.contacts

import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.material3.pulltorefresh.PullToRefreshContainer
import androidx.compose.material3.pulltorefresh.rememberPullToRefreshState
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.input.nestedscroll.nestedScroll
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.repeatOnLifecycle
import androidx.navigation.NavController
import com.accidentguard.data.model.EmergencyHistoryEntry
import com.accidentguard.ui.navigation.Screen
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun CallHistoryPanel(nav: NavController, model: CallHistoryViewModel, scroll: LazyListState) {
    val context = LocalContext.current
    val owner = LocalLifecycleOwner.current
    val colors = historyColors()
    val scope = rememberCoroutineScope()
    val pull = rememberPullToRefreshState()
    var showFilters by remember { mutableStateOf(false) }
    var dialId by remember { mutableStateOf<Int?>(null) }
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    val today = dayStart(now)
    val groups = remember(model.rows, today) { groupedCalls(model.rows) }
    LaunchedEffect(owner, model) {
        owner.lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {
            model.resume()
            val manager = context.getSystemService(ConnectivityManager::class.java)
            val callback = object : ConnectivityManager.NetworkCallback() {
                override fun onCapabilitiesChanged(network: Network, capabilities: NetworkCapabilities) {
                    if (capabilities.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)) {
                        scope.launch { model.reconnect() }
                    }
                }
            }
            val registered = manager != null && runCatching { manager.registerDefaultNetworkCallback(callback) }.isSuccess
            try {
                while (true) {
                    val updated = System.currentTimeMillis()
                    if (dayStart(updated) != dayStart(now)) model.refresh()
                    now = updated
                    delay(30000)
                }
            } finally {
                if (registered) runCatching { manager?.unregisterNetworkCallback(callback) }
                model.pause()
            }
        }
    }
    LaunchedEffect(pull.isRefreshing) {
        if (pull.isRefreshing) {
            model.refresh()
            snapshotFlow { model.loading }.first { !it }
            pull.endRefresh()
        }
    }
    fun update(filters: HistoryFilters, text: String = model.query) {
        model.filter(filters, text)
        scope.launch { scroll.scrollToItem(0) }
    }
    val controls: @Composable () -> Unit = {
        Column {
            HistorySearchBar(model.query, "Search call history", { update(model.filters, it) }) { showFilters = true }
            Box(Modifier.padding(horizontal = 16.dp, vertical = 5.dp)) {
                ChoiceChips(directions, model.filters.direction) { update(model.filters.copy(direction = it)) }
            }
        }
    }
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val compact = maxHeight < 300.dp || LocalDensity.current.fontScale > 1.55f
        Column(Modifier.fillMaxSize()) {
            if (!compact) controls()
            Box(Modifier.weight(1f).clipToBounds().nestedScroll(pull.nestedScrollConnection)) {
                LazyColumn(modifier = Modifier.fillMaxSize(), state = scroll,
                    contentPadding = PaddingValues(bottom = 16.dp)) {
                    if (compact) item(key = "controls") { controls() }
                    if (model.loading && groups.isEmpty()) {
                        item(key = "loading") { LoadingCalls() }
                    }
                    if (model.error != null || model.offline && !model.loading) {
                        item(key = "error") {
                            Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp),
                                horizontalAlignment = Alignment.CenterHorizontally) {
                                val message = when {
                                    model.error == LIMITED -> LIMITED
                                    model.offline && model.syncedAt != null -> "Offline · Showing saved history (recent calls only)"
                                    else -> model.error ?: "Unable to load call history"
                                }
                                Text(message, color = colors.muted, textAlign = TextAlign.Center)
                                TextButton(onClick = model::retry, enabled = !model.loading && model.valid()) { Text("Retry") }
                            }
                        }
                    }
                    if (groups.isEmpty() && model.error == null && !model.loading) {
                        item(key = "empty") {
                            val filtered = model.query.isNotBlank() || model.filters.copy(direction = "ALL") != HistoryFilters()
                            val label = when {
                                filtered -> "No matching calls found"
                                model.filters.direction == "MISSED" -> "No missed calls"
                                model.filters.direction != "ALL" -> "No matching calls found"
                                else -> "No call history yet"
                            }
                            Column(Modifier.fillMaxWidth().padding(30.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                                Text(label, color = colors.text, fontWeight = FontWeight.SemiBold)
                                if (label == "No call history yet") Text("Your emergency calls and callbacks will appear here.",
                                    color = colors.muted, textAlign = TextAlign.Center, fontSize = 14.sp)
                                else TextButton(onClick = { update(HistoryFilters(), "") }) { Text("Clear filters") }
                            }
                        }
                    }
                    groups.forEach { (day, calls) ->
                        item(key = "day-$day", contentType = "date") {
                            Text(dateLabel(day, today), color = colors.purple, fontSize = 16.sp,
                                fontWeight = FontWeight.Medium,
                                modifier = Modifier.padding(start = 18.dp, top = if (day == groups.keys.first()) 2.dp else 18.dp, bottom = 9.dp))
                        }
                        // Contiguous lazy rows form one rounded surface, even across page boundaries.
                        itemsIndexed(calls, key = { _, call -> call.id }, contentType = { _, _ -> "call" }) { index, call ->
                            HistoryRow(call, index == 0, index == calls.lastIndex,
                                open = { nav.navigate(Screen.CallDetails.createRoute(call.id)) { launchSingleTop = true } },
                                dial = { dialId = call.id })
                        }
                    }
                    if (model.more && model.error == null) item(key = "page") {
                        LaunchedEffect(model.rows.lastOrNull()?.id, model.loading) { model.nextPage() }
                        Box(Modifier.fillMaxWidth().padding(10.dp), contentAlignment = Alignment.Center) {
                            CircularProgressIndicator(Modifier.size(22.dp), color = colors.purple, strokeWidth = 2.dp)
                        }
                    }
                    model.syncedAt?.let { synced ->
                        item(key = "synced") {
                            Text(syncLabel(synced, maxOf(now, synced)), color = colors.muted, fontSize = 13.sp,
                                textAlign = TextAlign.Center, modifier = Modifier.fillMaxWidth().padding(vertical = 18.dp))
                        }
                    }
                }
                if (pull.isRefreshing || pull.progress > 0f) PullToRefreshContainer(state = pull, modifier = Modifier.align(Alignment.TopCenter),
                    containerColor = colors.surface, contentColor = colors.purple)
            }
        }
    }
    if (showFilters) HistoryFilterSheet(model.filters, { showFilters = false }) {
        showFilters = false
        update(it)
    }
    dialId?.let { id ->
        CallOptions(nav, model, id, null) { dialId = null }
    }
}

@Composable
private fun HistoryRow(row: EmergencyHistoryEntry, first: Boolean, last: Boolean, open: () -> Unit, dial: () -> Unit) {
    val colors = historyColors()
    val accent = when {
        row.missed -> colors.missed
        row.verified -> colors.success
        else -> colors.muted
    }
    val top = if (first) 16.dp else 0.dp
    val bottom = if (last) 16.dp else 0.dp
    val name = if (row.isGroup) "Emergency contacts" else row.peerName
    val incoming = row.direction == "INCOMING"
    val label = if (row.missed) "Missed" else directions[row.direction] ?: "Unknown direction"
    val icon = when {
        row.missed -> Icons.Rounded.CallMissed
        incoming -> Icons.Rounded.SouthWest
        else -> Icons.Rounded.NorthEast
    }
    Column(Modifier.padding(horizontal = 16.dp).fillMaxWidth()
        .background(colors.surface, RoundedCornerShape(top, top, bottom, bottom))) {
        Row(Modifier.fillMaxWidth().heightIn(min = 86.dp).clickable(onClickLabel = "View call details", onClick = open)
            .padding(start = 12.dp, end = 8.dp, top = 10.dp, bottom = 10.dp),
            verticalAlignment = Alignment.CenterVertically) {
            ContactAvatar(name, row.isGroup, row.missed)
            Column(Modifier.padding(start = 12.dp, end = 4.dp).weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(name, color = if (row.missed) colors.missed else colors.text,
                        fontSize = 16.sp, lineHeight = 21.sp, fontWeight = FontWeight.SemiBold,
                        maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f, fill = false))
                    if (row.unread) Box(Modifier.padding(start = 7.dp).size(7.dp)
                        .background(colors.missed, CircleShape).semantics { contentDescription = "Unread" })
                }
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                    Icon(icon, null, tint = accent, modifier = Modifier.size(16.dp))
                    Text("$label · ${localTime(row.createdAtMs)}", color = accent,
                        fontSize = 14.sp, lineHeight = 18.sp, fontWeight = FontWeight.Medium)
                }
                Text(row.metadata(), color = colors.muted, fontSize = 13.sp, lineHeight = 17.sp)
            }
            if (!row.isGroup && row.canCall) PhoneButton("Call $name", dial)
            else Box(Modifier.size(48.dp), contentAlignment = Alignment.Center) {
                Icon(Icons.Rounded.ChevronRight, null, tint = colors.muted)
            }
        }
        if (!last) HorizontalDivider(Modifier.padding(start = 12.dp, end = 12.dp), thickness = 1.dp, color = colors.divider)
    }
}

@Composable
private fun LoadingCalls() {
    val c = historyColors()
    Column(Modifier.padding(horizontal = 16.dp, vertical = 8.dp).fillMaxWidth()
        .background(c.surface, RoundedCornerShape(16.dp)).semantics { contentDescription = "Loading call history" }) {
        repeat(3) {
            Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(46.dp).background(c.divider, CircleShape))
                Column(Modifier.padding(start = 12.dp), verticalArrangement = Arrangement.spacedBy(7.dp)) {
                    Box(Modifier.fillMaxWidth(.60f).height(14.dp).background(c.divider, CircleShape))
                    Box(Modifier.fillMaxWidth(.45f).height(12.dp).background(c.divider, CircleShape))
                    Box(Modifier.fillMaxWidth(.30f).height(10.dp).background(c.divider, CircleShape))
                }
            }
        }
    }
}
