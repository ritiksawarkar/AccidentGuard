package com.accidentguard.ui.call

import android.Manifest
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Call
import androidx.compose.material.icons.filled.CallEnd
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.accidentguard.data.service.CallService
import com.accidentguard.ui.notification.NotificationHelper
import com.accidentguard.ui.theme.ErrorRed
import com.accidentguard.ui.theme.SuccessGreen
import kotlinx.coroutines.delay

@Composable
fun IncomingCallScreen(sessionId: Int, autoAccept: Boolean, viewModel: CallViewModel,
                       onJoin: () -> Unit, onClose: () -> Unit) {
    val context = LocalContext.current
    val state by viewModel.uiState.collectAsStateWithLifecycle()
    var used by rememberSaveable(sessionId) { mutableStateOf(false) }
    var denied by rememberSaveable(sessionId) { mutableStateOf(false) }
    val ask = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
        denied = !it
        if (it) viewModel.decide(sessionId, true)
    }
    fun accept() {
        if (CallService.permitted(context)) viewModel.decide(sessionId,true)
        else ask.launch(Manifest.permission.RECORD_AUDIO)
    }
    DisposableEffect(sessionId) {
        NotificationHelper(context).cancelCallNotification(sessionId)
        val monitor = viewModel.watch(sessionId)
        onDispose { monitor.cancel() }
    }
    LaunchedEffect(state) {
        if (state.closed) { delay(1200); onClose() }
        else if (state.joining) onJoin()
        else if (state.ready && autoAccept && !used) { used = true; accept() }
    }
    Surface(Modifier.fillMaxSize(), color = Color(0xFF121212), contentColor = Color.White) {
        Column(Modifier.systemBarsPadding().verticalScroll(rememberScrollState()).padding(24.dp),
            horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(24.dp)) {
            Text("Emergency voice call", style = MaterialTheme.typography.headlineMedium)
            Text(state.name, style = MaterialTheme.typography.headlineSmall)
            Text(if (denied) "Allow microphone access to answer" else state.message)
            Row(horizontalArrangement = Arrangement.spacedBy(48.dp)) {
                FilledIconButton(onClick = { viewModel.decide(sessionId,false) }, enabled = state.ready,
                    modifier = Modifier.size(72.dp), colors = IconButtonDefaults.filledIconButtonColors(containerColor = ErrorRed)) {
                    Icon(Icons.Default.CallEnd, "Reject invitation")
                }
                FilledIconButton(onClick = { accept() }, enabled = state.ready,
                    modifier = Modifier.size(72.dp), colors = IconButtonDefaults.filledIconButtonColors(containerColor = SuccessGreen)) {
                    Icon(Icons.Default.Call, "Accept invitation")
                }
            }
            TextButton(onClick = onClose) { Text("Close") }
        }
    }
}
