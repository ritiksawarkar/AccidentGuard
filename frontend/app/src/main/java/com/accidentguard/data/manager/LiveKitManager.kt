package com.accidentguard.data.manager

import android.content.Context
import android.media.AudioManager
import android.os.SystemClock
import com.twilio.audioswitch.AudioDevice
import io.livekit.android.LiveKit
import io.livekit.android.audio.AudioSwitchHandler
import io.livekit.android.room.Room
import io.livekit.android.room.track.Track
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

internal data class Media(
    val status: String = "Connecting audio…",
    val connected: Boolean = false,
    val speaking: Boolean = false,
    val microphone: Boolean = false,
    val route: String = "Audio route unavailable",
    val seconds: Long = 0
)

/** One instance per service session. LiveKit's AudioSwitch owns focus and routing. */
internal class LiveKitManager(context: Context, private val scope: CoroutineScope) {
    private val room = LiveKit.create(context.applicationContext)
    private val audio = room.audioHandler as? AudioSwitchHandler
    val state = MutableStateFlow(Media())
    private var released = false
    private var userMuted = false
    private var interrupted = false
    private var elapsed = 0L
    private var last = 0L
    private val mic = Mutex()
    private var connecting = true
    private var micError = false

    init {
        audio?.onAudioFocusChangeListener = AudioManager.OnAudioFocusChangeListener { change ->
            scope.launch {
                if (!released) {
                    interrupted = change < 0
                    if (!connecting) applyMicrophone()
                }
            }
        }
    }

    suspend fun connect(url: String, token: String, identity: String, roomName: String) {
        check(!released && connecting && url.startsWith("wss://") && token.isNotBlank())
        withTimeout(20000) { room.connect(url, token) }
        check(!released && room.localParticipant.identity?.value == identity && room.name == roomName)
        connecting = false
        applyMicrophone()
    }

    private suspend fun applyMicrophone() = mic.withLock {
        if (released || connecting) return@withLock
        val enabled = !userMuted && !interrupted
        try {
            room.localParticipant.setMicrophoneEnabled(enabled)
            micError = enabled != room.localParticipant.isMicrophoneEnabled()
        } catch (e: CancellationException) { throw e }
        catch (_: Exception) { micError = true }
        // Failure to mute must fail closed.
        if (!enabled && micError) release()
    }

    fun toggleMic() {
        if (released || connecting || interrupted) return
        userMuted = room.localParticipant.isMicrophoneEnabled()
        scope.launch { applyMicrophone() }
    }

    fun cycleRoute() {
        val handler = audio ?: return
        val devices = handler.availableAudioDevices
        if (devices.isEmpty()) return
        val index = devices.indexOfFirst { it == handler.selectedAudioDevice }
        runCatching { handler.selectDevice(devices[(index + 1) % devices.size]) }
    }

    private fun route() = when (audio?.selectedAudioDevice) {
        is AudioDevice.Speakerphone -> "Speaker"
        is AudioDevice.Earpiece -> "Earpiece"
        is AudioDevice.BluetoothHeadset -> "Bluetooth"
        is AudioDevice.WiredHeadset -> "Headset"
        else -> "System audio"
    }

    // Read SDK state including pre-existing participants after a join/reconnect.
    fun sample(expected: Int?): Boolean {
        if (released || room.state == Room.State.DISCONNECTED) return false
        val peers = room.remoteParticipants.values
        if (peers.size > 1 || expected != null && peers.any { it.identity?.value != expected.toString() }) return false
        val peer = peers.singleOrNull()
        val micOn = room.localParticipant.isMicrophoneEnabled()
        val subscribed = peer?.getTrackPublication(Track.Source.MICROPHONE)?.subscribed == true
        val live = room.state == Room.State.CONNECTED && expected != null && subscribed &&
            !micError && !interrupted && (micOn || userMuted)
        val now = SystemClock.elapsedRealtime()
        if (live && last > 0) elapsed += now - last
        last = if (live) now else 0
        val text = when {
            room.state == Room.State.RECONNECTING -> "Reconnecting audio…"
            interrupted -> "Audio interrupted · microphone paused"
            micError -> "Microphone unavailable · retry microphone"
            expected == null -> "Waiting for a responder"
            peer == null -> "Waiting for the other participant"
            live -> "Connected"
            else -> "Connecting audio…"
        }
        state.value = Media(text, live, live && peer?.isSpeaking == true, micOn, route(), elapsed / 1000)
        return true
    }

    fun release() {
        if (released) return
        released = true
        audio?.onAudioFocusChangeListener = null
        runCatching { room.disconnect() }
        runCatching { room.release() }
        state.value = Media("Audio stopped")
    }
}
