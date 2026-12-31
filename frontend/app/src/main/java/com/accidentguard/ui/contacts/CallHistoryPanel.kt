package com.accidentguard.ui.contacts

import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import androidx.compose.foundation.clickable
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import com.accidentguard.data.model.HistoryCallbackRequest
import com.accidentguard.data.model.HistoryCallbackTarget
import com.accidentguard.data.service.CallRuntime
import java.util.UUID
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import com.accidentguard.data.api.RetrofitClient
import com.accidentguard.data.local.TokenManager
import com.accidentguard.data.local.EmergencyHistoryCache
import com.accidentguard.data.local.HistoryCachePolicy
import com.accidentguard.data.model.EmergencyHistoryEntry
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import java.text.DateFormat
import java.util.Date

private fun displayTime(ms: Long?): String = ms?.let { DateFormat.getDateTimeInstance().format(Date(it)) } ?: "Unknown"

@Composable
internal fun CallHistoryPanel(onCallback: (Int) -> Unit) {
    val context = LocalContext.current
    val owner = LocalLifecycleOwner.current
    val tokens = remember(context) { TokenManager(context) }
    val login = tokens.loginInstance()
    val server = tokens.getServerUrl()
    val scope = rememberCoroutineScope()
    val auth = tokens.getAuthToken()
    val userId = tokens.getUserId()
    val cacheScope = if (tokens.isHospital()) null else auth?.let { HistoryCachePolicy.scope(login, server, userId, it) }
    var cached by remember(login, server, auth) { mutableStateOf(false) }
    var rows by remember(login, server, auth) { mutableStateOf(emptyList<EmergencyHistoryEntry>()) }
    var loading by remember(login, server, auth) { mutableStateOf(false) }
    var error by remember(login, server, auth) { mutableStateOf<String?>(null) }
    var more by remember(login, server, auth) { mutableStateOf(false) }
    var missedOnly by remember(login, server, auth) { mutableStateOf(false) }
    var selected by remember(login, server, auth) { mutableStateOf<EmergencyHistoryEntry?>(null) }
    var detailError by remember(login, server, auth) { mutableStateOf<String?>(null) }
    var callbackBusy by remember(login, server, auth) { mutableStateOf(false) }
    val callbackKeys = remember(login, server, auth) { mutableMapOf<Pair<Int, Int>, String>() }
    var callbackConfirm by remember(login, server, auth) { mutableStateOf<HistoryCallbackTarget?>(null) }
    var syncedAt by remember(login, server, auth) { mutableStateOf<Long?>(null) }
    fun valid(token: String) = !tokens.isHospital() && tokens.loginInstance() == login && tokens.getServerUrl() == server && tokens.getUserId() == userId && tokens.getAuthToken() == token && token == auth
    suspend fun load(append: Boolean) {
        if (loading) return
        val token = tokens.getAuthToken() ?: return
        if (!valid(token)) return
        val filter = missedOnly
        loading = true
        error = null
        try {
            val response = RetrofitClient.apiService.getEmergencyHistory("Bearer $token", if (append) rows.lastOrNull()?.id else null, filter)
            if (!valid(token)) { rows = emptyList(); selected = null; return }
            if (filter != missedOnly) return
            if (!response.isSuccessful) {
                if (response.code() == 401 || response.code() == 403) {
                    EmergencyHistoryCache.clear(context)
                    rows = emptyList(); selected = null; cached = false; more = false; syncedAt = null
                }
                if (rows.isNotEmpty()) { cached = true; selected = null }
                error = "History unavailable (${response.code()})"; return
            }
            val page = response.body().orEmpty()
            rows = ((if (append) rows else emptyList()) + page).distinctBy { it.id }
            more = page.size == 50
            val now = System.currentTimeMillis()
            syncedAt = now
            cached = false
            if (!append && valid(token)) cacheScope?.let { EmergencyHistoryCache.write(context, it, filter, rows, now) }
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { if (rows.isNotEmpty()) { cached = true; selected = null }; error = "Could not load history. Check your connection." }
        finally { loading = false }
    }
    suspend fun open(row: EmergencyHistoryEntry) {
        val token = tokens.getAuthToken() ?: return
        if (!valid(token)) return
        callbackConfirm = null
        selected = row.copy(accidentId = null, callbackTargets = null) // Require fresh authorization before displaying incident reference.
        if (cached) {
            detailError = "Cached summary. Connect and refresh for current details."
            return
        }
        detailError = null
        try {
            val response = RetrofitClient.apiService.getEmergencyHistoryDetail("Bearer $token", row.id)
            if (!valid(token) || selected?.id != row.id) return
            val entry = response.body()
            if (!response.isSuccessful || entry == null) {
                selected = null; error = "Call details unavailable"
                if (response.code() == 401 || response.code() == 403) {
                    EmergencyHistoryCache.clear(context)
                    rows = emptyList(); cached = false; more = false; syncedAt = null
                }
                return
            }
            selected = entry
            if (entry.unread) {
                val read = RetrofitClient.apiService.markEmergencyHistoryRead("Bearer $token", row.id)
                if (!valid(token)) return
                if (read.isSuccessful && read.body()?.read == true) {
                    rows = rows.map { if (it.id == row.id) it.copy(unread = false) else it }
                    if (selected?.id == row.id) selected = entry.copy(unread = false)
                    // Invalidate both cached filters to prevent a read record reappearing as unread.
                    EmergencyHistoryCache.clear(context)
                    syncedAt?.let { at -> cacheScope?.let { EmergencyHistoryCache.write(context, it, missedOnly, rows, at) } }
                } else if (selected?.id == row.id) detailError = "Could not mark as read."
            }
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { if (selected?.id == row.id) detailError = "Could not synchronize details." }
    }
    suspend fun startCallback(row: EmergencyHistoryEntry, target: HistoryCallbackTarget) {
        val token = tokens.getAuthToken() ?: return
        if (!valid(token) || cached || callbackBusy || selected?.id != row.id) return
        callbackBusy = true
        detailError = null
        val key = callbackKeys.getOrPut(row.id to target.userId) { UUID.randomUUID().toString() }
        try {
            val response = RetrofitClient.apiService.startHistoryCallback("Bearer $token", row.id, HistoryCallbackRequest(target.userId, key))
            if (!valid(token)) return
            val call = response.body()
            if (response.isSuccessful && call != null) {
                callbackKeys.remove(row.id to target.userId)
                if (call.status in setOf("RINGING", "CONNECTING", "CONNECTED") && call.victimUserId.toLong() == userId.toLong()) {
                    CallRuntime.remember(call.id)
                    selected = null
                    onCallback(call.id)
                } else { detailError = "Contact unavailable. Callback recorded in history."; load(false) }
            } else {
                detailError = when (response.code()) {
                    403, 404 -> "Callback authorization unavailable. Refresh history."
                    409 -> "An active call or conflicting request exists."
                    429 -> "Wait 60 seconds before another callback."
                    else -> "Callback could not be confirmed. Retry after checking the connection."
                }
            }
        } catch (e: CancellationException) { throw e }
        catch (_: Exception) { if (valid(token)) detailError = "Callback not confirmed. Retry to check the same request." }
        finally { callbackBusy = false; callbackConfirm = null }
    }
    LaunchedEffect(login, server, auth, missedOnly) {
        rows = emptyList(); more = false; selected = null; syncedAt = null; cached = false
        if (auth != null && valid(auth)) {
            cacheScope?.let { EmergencyHistoryCache.read(context, it, missedOnly) }?.let { snapshot ->
                rows = snapshot.rows; syncedAt = snapshot.savedAt; cached = true
            }
        }
        load(false)
    }
    DisposableEffect(owner, login, server, auth, missedOnly) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) scope.launch { load(false) }
        }
        owner.lifecycle.addObserver(observer)
        onDispose { owner.lifecycle.removeObserver(observer) }
    }
    DisposableEffect(owner, login, server, auth, missedOnly) {
        val manager = context.getSystemService(ConnectivityManager::class.java)
        val callback = object : ConnectivityManager.NetworkCallback() {
            override fun onCapabilitiesChanged(network: Network, capabilities: NetworkCapabilities) {
                if (capabilities.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)) {
                    scope.launch {
                        if (owner.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) load(false)
                    }
                }
            }
        }
        val registered = manager != null && runCatching { manager.registerDefaultNetworkCallback(callback) }.isSuccess
        onDispose { if (registered) runCatching { manager?.unregisterNetworkCallback(callback) } }
    }
    Column(Modifier.fillMaxSize().padding(16.dp)) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(selected = !missedOnly, enabled = !loading, onClick = { missedOnly = false }, label = { Text("All calls") })
            FilterChip(selected = missedOnly, enabled = !loading, onClick = { missedOnly = true }, label = { Text("Missed") })
            TextButton(enabled = !loading, onClick = { scope.launch { load(false) } }) { Text("Refresh") }
        }
        syncedAt?.let { Text("Last synced: ${displayTime(it)}", style = MaterialTheme.typography.bodySmall) }
        if (cached) Text("Offline snapshot · first page only · may be outdated", style = MaterialTheme.typography.bodySmall)
        if (loading) LinearProgressIndicator(Modifier.fillMaxWidth())
        error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        if (!loading && rows.isEmpty()) Text(if (error == null) "No calls found" else "No history available")
        LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            val groups = rows.groupBy { it.workflowRootId ?: it.id }
            groups.forEach { (groupId, attempts) ->
                if (attempts.size > 1) item(key = "workflow.$groupId") {
                    Text("Emergency workflow #$groupId · ${attempts.size} visible attempts", style = MaterialTheme.typography.titleSmall)
                }
                items(attempts, key = { it.id }) { row ->
                    Card(Modifier.fillMaxWidth().clickable { scope.launch { open(row) } }) {
                        Column(Modifier.padding(14.dp)) {
                            Text(row.peerName, style = MaterialTheme.typography.titleMedium)
                            Text("${row.direction.lowercase().replaceFirstChar { it.uppercase() }} · ${row.outcome.replace('_', ' ')}")
                            if (row.unread) Text("New missed call", color = MaterialTheme.colorScheme.error)
                            Text(displayTime(row.createdAtMs))
                            Text(if (row.callKind == "CALLBACK") "Callback · View details" else "Emergency attempt ${row.attemptNumber ?: 1} · View details", style = MaterialTheme.typography.bodySmall)
                        }
                    }
                }
            }
            if (more) item { TextButton(enabled = !loading, onClick = { scope.launch { load(true) } }) { Text("Load more") } }
        }
    }
    selected?.let { row ->
        AlertDialog(onDismissRequest = { if (!callbackBusy) { selected = null; callbackConfirm = null } }, title = { Text(row.peerName) }, text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text("${row.direction} · ${row.outcome.replace('_', ' ')}")
                Text(if (row.callKind == "CALLBACK") "Callback #${row.id}" else "Emergency attempt ${row.attemptNumber ?: 1} · Call #${row.id}")
                Text("Started: ${displayTime(row.createdAtMs)}")
                Text("Accepted: ${displayTime(row.acceptedAtMs)}")
                Text("Connected: ${displayTime(row.connectedAtMs)}")
                Text("Ended: ${displayTime(row.endedAtMs)}")
                Text(row.observedSpanSeconds?.let { "Observed connection span: ${it}s (not audio duration)" } ?: "Connected duration unavailable")
                if (!cached && row.accidentId != null) {
                    key(row.id) {
                        HistoryAccidentSummary(row.id, row.accidentId, auth, ::valid)
                    }
                }
                if (!cached && !row.callbackTargets.isNullOrEmpty()) {
                    Text("Call a currently authorized contact")
                    row.callbackTargets.orEmpty().forEach { target ->
                        TextButton(enabled = !callbackBusy, onClick = { callbackConfirm = target }) { Text("Call ${target.name}") }
                    }
                    callbackConfirm?.let { target ->
                        Text("Start a new voice call to ${target.name}?")
                        Button(enabled = !callbackBusy, onClick = { scope.launch { startCallback(row, target) } }) { Text("Confirm callback") }
                        TextButton(enabled = !callbackBusy, onClick = { callbackConfirm = null }) { Text("Cancel") }
                    }
                    if (callbackBusy) LinearProgressIndicator(Modifier.fillMaxWidth())
                }
                detailError?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            }
        }, confirmButton = { TextButton(enabled = !callbackBusy, onClick = { selected = null; callbackConfirm = null }) { Text("Close") } })
    }
}
