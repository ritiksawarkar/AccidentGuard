package com.accidentguard.ui.components

import android.speech.tts.TextToSpeech
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import com.google.gson.JsonObject
import java.util.Locale

@Composable
internal fun RescueTurnGuidance(snapshot: JsonObject, live: Boolean) {
    fun str(row: JsonObject?, key: String): String? = row?.get(key)?.takeIf { it.isJsonPrimitive }?.asString
    fun child(key: String): JsonObject? = snapshot.get(key)?.takeIf { it.isJsonObject }?.asJsonObject
    val step = child("navigation_instruction").takeIf { live }
    val instruction = str(step, "instruction")
    val road = str(step, "road_name")
    val meters = str(step, "distance_m")?.toDoubleOrNull()?.takeIf { it.isFinite() && it >= 0 }
    val route = child("route")
    val stepKey = "${str(snapshot,"dispatch_id")}:${str(route,"id")}:${str(route,"version")}:${str(step,"step_index")}"
    val owner = LocalLifecycleOwner.current
    val context = LocalContext.current
    var resumed by remember(owner) { mutableStateOf(owner.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) }
    var voice by remember { mutableStateOf(false) }
    var repeatRequest by remember { mutableStateOf(0) }
    var repeatHandled by remember { mutableStateOf(0) }
    var engine by remember { mutableStateOf<TextToSpeech?>(null) }
    var ready by remember { mutableStateOf(false) }
    val spoken = remember { mutableSetOf<String>() }
    DisposableEffect(owner) {
        val observer = LifecycleEventObserver { _, _ -> resumed = owner.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED) }
        owner.lifecycle.addObserver(observer)
        onDispose { owner.lifecycle.removeObserver(observer) }
    }
    DisposableEffect(context, voice) {
        ready = false
        val tts = if (voice) TextToSpeech(context.applicationContext) { status ->
            if (status == TextToSpeech.SUCCESS) ready = true
        } else null
        engine = tts
        onDispose { tts?.stop(); tts?.shutdown(); engine = null; ready = false }
    }
    LaunchedEffect(voice, ready, engine, resumed, live, stepKey, meters, repeatRequest) {
        val repeat = repeatRequest != repeatHandled
        repeatHandled = repeatRequest
        val tts = engine ?: return@LaunchedEffect
        if (!voice || !resumed || !live || instruction == null) {
            tts.stop()
            return@LaunchedEffect
        }
        if (ready && meters != null && (repeat || (meters <= 150 && stepKey !in spoken)) &&
            tts.setLanguage(Locale.US) >= TextToSpeech.LANG_AVAILABLE) {
            val message = if (meters >= 15) "In ${kotlin.math.round(meters).toInt()} meters, $instruction" else instruction
            if (tts.speak(message, TextToSpeech.QUEUE_FLUSH, null, stepKey) == TextToSpeech.SUCCESS) spoken.add(stepKey)
        }
    }
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
            if (instruction != null && meters != null) {
                Text(if (meters < 1000) "${kotlin.math.round(meters).toInt()} m" else String.format(Locale.US, "%.1f km", meters / 1000), style = MaterialTheme.typography.headlineMedium)
                Text(instruction, style = MaterialTheme.typography.titleMedium)
                if (!road.isNullOrBlank() && road != "-") Text(road)
            } else Text(if (live) "Turn instructions unavailable for this route" else "Turn guidance paused — GPS uncertain")
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                Switch(checked = voice, onCheckedChange = { voice = it })
                Text(if (voice && !ready) "Voice initializing / unavailable" else if (voice) "Voice guidance on" else "Voice guidance off")
            }
            OutlinedButton(onClick = { repeatRequest++ },
                enabled = voice && ready && resumed && live && instruction != null && meters != null) {
                Text("Repeat instruction")
            }
        }
    }
}
