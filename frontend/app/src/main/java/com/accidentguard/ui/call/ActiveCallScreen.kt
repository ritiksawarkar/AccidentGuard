package com.accidentguard.ui.call

import android.Manifest
import android.os.Build
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.repeatOnLifecycle
import com.accidentguard.data.manager.Media
import com.accidentguard.data.service.*
import com.accidentguard.ui.theme.ErrorRed
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow

@Composable
fun ActiveCallScreen(sessionId: Int, onClose: () -> Unit) {
    val context = LocalContext.current
    val owner = LocalLifecycleOwner.current
    val service by CallRuntime.service.collectAsStateWithLifecycle()
    val account = remember(sessionId) { CallRuntime.login() }
    val active = service?.takeIf { it.sessionId == sessionId }
    val manager by (active?.manager ?: remember { MutableStateFlow(null) }).collectAsStateWithLifecycle()
    val media by (manager?.state ?: remember { MutableStateFlow(Media()) }).collectAsStateWithLifecycle()
    val name by (active?.name ?: remember { MutableStateFlow("Emergency voice call") }).collectAsStateWithLifecycle()
    val reconnecting by (active?.reconnecting ?: remember { MutableStateFlow(false) }).collectAsStateWithLifecycle()
    val feedback by CallRuntime.feedback.collectAsStateWithLifecycle()
    val revision by CallRuntime.changed.collectAsStateWithLifecycle()
    val stopped = remember(revision,sessionId) { CallRuntime.stopped(sessionId) || account?.valid() != true }
    val message = feedback?.takeIf { it.first == sessionId }?.second
    val permissions = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        if (account?.valid() == true) CallService.start(context, sessionId)
    }
    LaunchedEffect(sessionId, owner) {
        owner.lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {
            if (account?.valid() == true && !CallRuntime.stopped(sessionId)) CallService.start(context, sessionId)
        }
    }
    LaunchedEffect(stopped, message) {
        if (stopped && !CallRuntime.pending(sessionId)) { delay(1400); onClose() }
    }
    BackHandler { if (stopped || active == null) onClose() else CallRuntime.request(sessionId) }
    Surface(Modifier.fillMaxSize(), color = Color(0xFF121212), contentColor = Color.White) {
        Column(Modifier.systemBarsPadding().verticalScroll(rememberScrollState()).padding(24.dp),
            horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(20.dp)) {
            Icon(Icons.Default.Person, null, modifier = Modifier.size(92.dp),
                tint = if (media.speaking) Color.Green else Color.White)
            Text(name, style = MaterialTheme.typography.headlineSmall)
            Text(when {
                stopped -> message ?: "Call closed"
                reconnecting -> "Checking server connection…"
                active == null && message != null -> message
                media.connected -> "Connected · %02d:%02d".format(media.seconds / 60, media.seconds % 60)
                else -> media.status
            }, color = if (media.connected) Color.Green else Color.LightGray)
            if (!stopped && active != null) {
                Row(horizontalArrangement = Arrangement.spacedBy(32.dp)) {
                    FilledIconButton(onClick = { manager?.toggleMic() }, modifier = Modifier.size(60.dp), enabled = manager != null) {
                        Icon(if (media.microphone) Icons.Default.Mic else Icons.Default.MicOff,
                            if (media.microphone) "Mute microphone" else "Enable microphone")
                    }
                    FilledIconButton(onClick = { manager?.cycleRoute() }, modifier = Modifier.size(60.dp), enabled = manager != null) {
                        Icon(Icons.Default.VolumeUp, "Switch audio output")
                    }
                }
                Text(media.route)
                if (Build.VERSION.SDK_INT >= 31 && context.checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT)
                    != android.content.pm.PackageManager.PERMISSION_GRANTED) {
                    TextButton(onClick = { permissions.launch(arrayOf(Manifest.permission.BLUETOOTH_CONNECT)) }) {
                        Text("Allow Bluetooth headsets")
                    }
                }
            }
            if (!stopped && active == null && message != null && !CallRuntime.busy(sessionId)) {
                Button(onClick = {
                    if (!CallService.permitted(context)) permissions.launch(arrayOf(Manifest.permission.RECORD_AUDIO))
                    else CallService.start(context, sessionId)
                }) { Text("Retry audio") }
            }
            if (!stopped && !CallRuntime.busy(sessionId)) {
                FilledIconButton(onClick = { CallRuntime.request(sessionId) },
                    colors = IconButtonDefaults.filledIconButtonColors(containerColor = ErrorRed),
                    modifier = Modifier.size(76.dp)) { Icon(Icons.Default.CallEnd, "End call") }
            } else {
                if (CallRuntime.pending(sessionId)) TextButton(onClick = { CallRuntime.retry(sessionId) }) { Text("Retry sync") }
                TextButton(onClick = onClose) { Text("Close") }
            }
        }
    }
}
