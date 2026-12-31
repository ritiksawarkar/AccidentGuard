package com.accidentguard.ui.contacts

import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import com.accidentguard.data.api.RetrofitClient
import com.accidentguard.data.model.EmergencyHistoryAccident
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import java.text.DateFormat
import java.util.Date

/** Incident information is fetched on demand and never saved to the history cache. */
@Composable
internal fun HistoryAccidentSummary(sessionId: Int, accidentId: Int, auth: String?, valid: (String) -> Boolean) {
    val scope = rememberCoroutineScope()
    val owner = LocalLifecycleOwner.current
    val currentValid by rememberUpdatedState(valid)
    var incident by remember(sessionId, auth) { mutableStateOf<EmergencyHistoryAccident?>(null) }
    var error by remember(sessionId, auth) { mutableStateOf<String?>(null) }
    var loading by remember(sessionId, auth) { mutableStateOf(false) }
    var job by remember(sessionId, auth) { mutableStateOf<Job?>(null) }
    DisposableEffect(owner, sessionId, auth) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_PAUSE) {
                job?.cancel(); incident = null; error = null; loading = false
            }
        }
        owner.lifecycle.addObserver(observer)
        onDispose { owner.lifecycle.removeObserver(observer); job?.cancel() }
    }
    TextButton(enabled = !loading && auth != null, onClick = {
        val token = auth
        if (token != null && currentValid(token)) {
            loading = true; incident = null; error = null
            job = scope.launch {
                try {
                    val response = RetrofitClient.apiService.getEmergencyHistoryAccident("Bearer $token", sessionId)
                    if (!currentValid(token)) return@launch
                    val body = response.body()
                    if (response.isSuccessful && body != null && body.accidentId == accidentId) incident = body
                    else error = "Accident details are no longer available."
                } catch (e: CancellationException) { throw e }
                catch (e: Exception) { error = "Could not load accident details. Check your connection." }
                finally { loading = false }
            }
        }
    }) { Text(if (incident == null) "View accident details" else "Refresh accident details") }
    if (loading) LinearProgressIndicator(Modifier.fillMaxWidth())
    error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    incident?.let { entry ->
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text("Accident #${entry.accidentId}", style = MaterialTheme.typography.titleSmall)
            Text("Status: ${entry.status.replace('_', ' ')}")
            Text("Occurred: ${entry.occurredAtMs?.let { DateFormat.getDateTimeInstance().format(Date(it)) } ?: "Unknown"}")
            entry.impactG?.let { Text("Reported impact: $it g") }
            entry.locationSource?.let { Text("Location source: $it") }
        }
    }
}
