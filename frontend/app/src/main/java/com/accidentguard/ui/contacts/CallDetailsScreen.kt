package com.accidentguard.ui.contacts

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.ArrowBack
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.repeatOnLifecycle
import androidx.navigation.NavController
import com.accidentguard.data.model.EmergencyHistoryEntry
import com.accidentguard.data.service.CallRuntime
import com.accidentguard.ui.navigation.Screen
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.launch

internal fun openDialer(context: Context, phone: String) {
    val number = phone.filter { it in '0'..'9' || it == '+' }
    if (!Regex("\\+?[0-9]{7,15}").matches(number) || runCatching {
            context.startActivity(Intent(Intent.ACTION_DIAL, Uri.fromParts("tel", number, null)))
        }.isFailure) {
        Toast.makeText(context, "Unable to open the phone dialer.", Toast.LENGTH_SHORT).show()
    }
}

// Keep numbers, participant lists and available actions only while the destination is resumed.
@Composable
private fun AuthorizedDetails(
    id: Int, model: CallHistoryViewModel, mark: Boolean,
    content: @Composable (EmergencyHistoryEntry) -> Unit
) {
    val owner = LocalLifecycleOwner.current
    val colors = historyColors()
    var row by remember(id) { mutableStateOf<EmergencyHistoryEntry?>(null) }
    var error by remember(id) { mutableStateOf<String?>(null) }
    var retry by remember(id) { mutableIntStateOf(0) }
    LaunchedEffect(owner, model, id, retry) {
        owner.lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {
            try {
                error = null
                val result = model.details(id, mark)
                row = result.first
                error = result.second
                awaitCancellation()
            } finally {
                row = null
            }
        }
    }
    if (!model.valid()) {
        Text("Sign in again to view call history.", color = colors.muted)
        return
    }
    error?.let {
        Text(it, color = colors.muted)
        TextButton(onClick = { retry++ }) { Text("Retry", color = colors.purple) }
    }
    if (row == null && error == null) LinearProgressIndicator(Modifier.fillMaxWidth(), color = colors.purple)
    row?.let { content(it) }
}

@Composable
internal fun CallDetailsScreen(nav: NavController, id: Int, model: CallHistoryViewModel) {
    val c = historyColors()
    val login = remember(model) { CallRuntime.login() }
    var target by remember(id) { mutableStateOf<Int?>(null) }
    Scaffold(containerColor = c.background, topBar = {
        Row(Modifier.fillMaxWidth().background(c.header).statusBarsPadding().padding(6.dp),
            verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = { nav.popBackStack() }) {
                Icon(Icons.Rounded.ArrowBack, "Back", tint = Color.White)
            }
            Text("Call Details", fontSize = 22.sp, fontWeight = FontWeight.SemiBold, color = Color.White)
        }
    }) { insets ->
        Column(Modifier.fillMaxSize().padding(insets).verticalScroll(rememberScrollState()).padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)) {
            AuthorizedDetails(id, model, mark = true) { row ->
                Surface(shape = RoundedCornerShape(16.dp), color = c.surface, contentColor = c.text) {
                    Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                            ContactAvatar(row.peerName, row.isGroup, row.missed)
                            Text(row.peerName, fontSize = 18.sp, fontWeight = FontWeight.SemiBold)
                        }
                        Text("${directions[row.direction] ?: "Direction unavailable"} · ${row.statusLabel()}",
                            color = when { row.missed -> c.missed; row.verified -> c.success; else -> c.muted })
                        Text("${fullDate(row.createdAtMs)} · ${localTime(row.createdAtMs)}")
                        Text(when {
                            row.callKind == "CALLBACK" -> "Callback"
                            (row.attemptNumber ?: 0) > 1 -> "${attemptLabel(row.attemptNumber)} · Automatic retry"
                            else -> attemptLabel(row.attemptNumber)
                        })
                        if (row.verified) {
                            Text("Connection verified", color = c.success)
                            row.spanLabel()?.let { Text("Observed connection span · $it", color = c.muted) }
                        }
                        row.accidentId?.let { accident ->
                            HistoryAccidentSummary(id, accident, login?.auth?.removePrefix("Bearer ")) {
                                model.valid() && login?.valid() == true && login.auth == "Bearer $it"
                            }
                        }
                    }
                }
                if (row.attempts.orEmpty().isNotEmpty()) {
                    Text("Emergency attempts", color = c.purple, fontWeight = FontWeight.Medium)
                    Column(Modifier.fillMaxWidth().background(c.surface, RoundedCornerShape(16.dp)).padding(16.dp),
                        verticalArrangement = Arrangement.spacedBy(5.dp)) {
                        row.attempts.orEmpty().forEachIndexed { index, attempt ->
                            if (index > 0) HorizontalDivider(color = c.divider)
                            Text("${attemptLabel(attempt.attemptNumber)} · ${callStatus(attempt.outcome)}", color = c.text)
                            Text("${fullDate(attempt.createdAtMs)} · ${localTime(attempt.createdAtMs)}", color = c.muted, fontSize = 13.sp)
                        }
                    }
                }
                Text(if (row.isGroup) "Paired participants" else "Contact", color = c.purple, fontWeight = FontWeight.Medium)
                if (row.participants.isNullOrEmpty()) Text("No paired contact available for this call.", color = c.muted)
                row.participants.orEmpty().forEach { person ->
                    Column(Modifier.fillMaxWidth().background(c.surface, RoundedCornerShape(16.dp)).padding(12.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text(person.name, color = c.text, fontWeight = FontWeight.SemiBold)
                                Text("Paired", color = c.success, fontSize = 13.sp)
                                person.phone?.let { Text(it, color = c.muted) }
                            }
                            if (person.phone != null || row.callbackTargets.orEmpty().any { it.userId == person.userId }) {
                                PhoneButton("Call ${person.name}") { target = person.userId }
                            }
                        }
                        person.contactId?.let { contactId ->
                            TextButton(onClick = {
                                if (model.valid()) {
                                    nav.previousBackStackEntry?.savedStateHandle?.set("manage_contact", contactId)
                                    nav.popBackStack()
                                }
                            }) { Text("Manage emergency contact", color = c.purple) }
                        }
                    }
                }
            }
        }
    }
    target?.let { CallOptions(nav, model, id, it) { target = null } }
}

@Composable
internal fun CallOptions(nav: NavController, model: CallHistoryViewModel, id: Int, targetId: Int?, close: () -> Unit) {
    val c = historyColors()
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var message by remember(id, targetId) { mutableStateOf<String?>(null) }
    HistorySheet(close = { if (!model.calling) close() }) {
        Column(Modifier.fillMaxWidth().navigationBarsPadding().verticalScroll(rememberScrollState())
            .heightIn(min = 240.dp).padding(18.dp),
            horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp)) {
            AuthorizedDetails(id, model, mark = false) { row ->
                val peer = if (targetId == null) row.participants.orEmpty().singleOrNull()?.takeUnless { row.isGroup }
                    else row.participants.orEmpty().singleOrNull { it.userId == targetId }
                val internet = row.callbackTargets.orEmpty().singleOrNull { it.userId == peer?.userId }
                if (peer == null || (internet == null && peer.phone.isNullOrBlank())) {
                    Text("Calling is unavailable for this contact.", color = c.muted)
                } else {
                    Text("Call ${peer.name}", color = c.text, fontWeight = FontWeight.SemiBold, fontSize = 20.sp)
                    if (internet != null) {
                        Button(modifier = Modifier.fillMaxWidth(), enabled = !model.calling,
                            colors = ButtonDefaults.buttonColors(containerColor = c.header),
                            onClick = {
                                if (!model.calling) scope.launch {
                                    message = model.callback(id, internet) { callId ->
                                        close()
                                        nav.navigate(Screen.ActiveCall.createRoute(callId)) { launchSingleTop = true }
                                    }
                                }
                            }) { Text("AccidentGuard Internet Call") }
                    }
                    peer.phone?.takeIf { it.isNotBlank() }?.let { phone ->
                        OutlinedButton(modifier = Modifier.fillMaxWidth(), enabled = !model.calling,
                            onClick = { if (model.valid()) { close(); openDialer(context, phone) } }) {
                            Text("Normal Phone Call", color = c.purple)
                        }
                    }
                }
            }
            if (model.calling) LinearProgressIndicator(Modifier.fillMaxWidth(), color = c.purple)
            message?.let { Text(it, color = c.muted) }
            TextButton(onClick = close, enabled = !model.calling) { Text("Cancel", color = c.purple) }
        }
    }
}
