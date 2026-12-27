package com.accidentguard.data.service

import android.Manifest
import android.app.*
import android.content.*
import android.content.pm.PackageManager
import android.os.*
import androidx.core.app.NotificationCompat
import com.accidentguard.data.manager.LiveKitManager
import com.accidentguard.ui.notification.NotificationHelper
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow

class CallService : Service() {
    companion object {
        private const val CHANNEL = "voice_in_progress"
        private const val NOTIFICATION = 999
        fun permitted(context: Context) = context.checkSelfPermission(Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED

        // Called only from the resumed, visible call destination.
        fun start(context: Context, id: Int) {
            val login = CallRuntime.login() ?: return
            if (id <= 0 || CallRuntime.stopped(id)) return
            if (CallRuntime.busy(id)) {
                CallRuntime.feedback.value = id to "Another call is already active"
                return
            }
            if (CallRuntime.service.value?.sessionId == id || CallRuntime.starting == id) return
            if (!permitted(context)) {
                CallRuntime.feedback.value = id to "Microphone permission required"
                return
            }
            CallRuntime.starting = id
            CallRuntime.feedback.value = null
            val intent = Intent(context, CallService::class.java)
                .putExtra("id", id).putExtra("login", login.instance)
            try {
                val service = if (Build.VERSION.SDK_INT >= 26) context.startForegroundService(intent)
                    else context.startService(intent)
                check(service != null)
            } catch (_: RuntimeException) {
                CallRuntime.starting = null
                CallRuntime.feedback.value = id to "Unable to start audio. Keep this screen open and retry."
            }
        }
    }

    internal var sessionId = -1
        private set
    internal val name = MutableStateFlow("Checking call…")
    internal val reconnecting = MutableStateFlow(false)
    internal val manager = MutableStateFlow<LiveKitManager?>(null)
    private var peer: Int? = null
    private var scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private var login: CallLogin? = null

    override fun onBind(intent: Intent?) = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val id = intent?.getIntExtra("id", -1) ?: -1
        val user = CallRuntime.login()
        if (sessionId > 0) return START_NOT_STICKY
        if (id <= 0 || user == null || user.instance != intent?.getStringExtra("login") ||
            CallRuntime.starting != id || CallRuntime.stopped(id)) {
            stopSelf(startId)
            return START_NOT_STICKY
        }
        sessionId = id
        login = user
        scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
        CallRuntime.service.value = this
        CallRuntime.starting = null
        try {
            check(permitted(this))
            val helper = NotificationHelper(this)
            helper.cancelCallNotification(id)
            if (Build.VERSION.SDK_INT >= 26) {
                getSystemService(NotificationManager::class.java)?.createNotificationChannel(
                    NotificationChannel(CHANNEL, "Emergency audio", NotificationManager.IMPORTANCE_LOW))
            }
            val notification = NotificationCompat.Builder(this, CHANNEL)
                .setSmallIcon(android.R.drawable.sym_call_incoming)
                .setContentTitle("Emergency voice call")
                .setContentText("Open call for audio status and controls")
                .setContentIntent(helper.entry(id, user.instance, "active"))
                .addAction(android.R.drawable.ic_menu_close_clear_cancel, "End", helper.action(id, user.instance, "end"))
                .setOngoing(true).setOnlyAlertOnce(true).setVisibility(NotificationCompat.VISIBILITY_PRIVATE).build()
            startForeground(NOTIFICATION, notification)
            CallRuntime.remember(id)
            scope.launch {
                try { runSession(id, user) }
                catch (_: TimeoutCancellationException) { fail(id, "Audio connection timed out") }
                catch (e: CancellationException) { throw e }
                catch (_: Exception) { fail(id, "Audio unavailable. Check your connection and retry.") }
            }
        } catch (_: RuntimeException) {
            fail(id, "Audio service unavailable. Check microphone permission and retry.")
        }
        return START_NOT_STICKY
    }

    private fun current(id: Int, user: CallLogin) =
        user.valid() && sessionId == id && login === user && !CallRuntime.stopped(id)

    private suspend fun runSession(id: Int, user: CallLogin) {
        var lastVerified = SystemClock.elapsedRealtime()
        var wait = 2000L
        while (current(id, user)) {
            val reply = try { withTimeoutOrNull(8000) { user.api.getCallDetails(user.auth, id) } }
                catch (_: java.io.IOException) { null }
            if (!current(id, user)) return
            val call = reply?.body()
            if (reply?.code() in listOf(401, 403, 404, 409) ||
                call != null && (call.id != id || !call.canJoin(user.uid))) {
                CallRuntime.terminal(id, call?.let { outcome(it.status, it.outcome) } ?: "Call unavailable")
                return
            }
            if (call == null) {
                reconnecting.value = true
                if (SystemClock.elapsedRealtime() - lastVerified > 60000) {
                    fail(id, "Server unavailable. Audio stopped. Retry to verify the call.")
                    return
                }
                delay(wait)
                wait = (wait * 2).coerceAtMost(15000)
                continue
            }
            lastVerified = SystemClock.elapsedRealtime()
            reconnecting.value = false
            name.value = call.peerName(user.uid)
            peer = if (call.victimUserId.toLong() == user.uid) call.winningContactUserId else call.victimUserId
            if (manager.value == null) {
                val response = user.api.getCallToken(user.auth, id)
                if (!current(id, user)) return
                val credentials = response.body()
                if (credentials == null || credentials.roomName != call.livekitRoomName ||
                    credentials.participantIdentity != user.uid.toString()) {
                    if (response.code() in listOf(401,403,404,409)) CallRuntime.terminal(id, "Call closed or access expired")
                    else fail(id, "Audio credentials unavailable. Retry.")
                    return
                }
                val media = LiveKitManager(applicationContext, scope)
                manager.value = media
                media.connect(credentials.livekitUrl, credentials.token, credentials.participantIdentity, credentials.roomName)
                if (!current(id, user)) { media.release(); return }
                scope.launch {
                    try {
                        while (current(id, user)) {
                            if (!permitted(this@CallService) || !media.sample(peer)) {
                                fail(id, "Audio disconnected. Check permission and retry.")
                                return@launch
                            }
                            delay(500)
                        }
                    } catch (_: RuntimeException) { fail(id, "Audio interrupted. Retry.") }
                }
            }
            wait = 2000
            delay(if (call.status == "CONNECTED") 9000 else 3000)
        }
    }

    private fun fail(id: Int, message: String) {
        if (sessionId != id) return
        CallRuntime.feedback.value = id to message
        release()
    }

    internal fun release() {
        if (sessionId <= 0) return
        val id = sessionId
        sessionId = -1
        scope.cancel()
        manager.value?.release()
        manager.value = null
        if (CallRuntime.service.value === this) CallRuntime.service.value = null
        CallRuntime.forget(id)
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    override fun onDestroy() {
        release()
        super.onDestroy()
    }
}
