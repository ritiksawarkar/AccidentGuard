package com.accidentguard.data.service

import com.accidentguard.ui.notification.NotificationHelper
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import kotlinx.coroutines.*

class AccidentGuardMessagingService : FirebaseMessagingService() {
    companion object { const val CHANNEL_ID = "accident_alerts_channel" }

    override fun onNewToken(token: String) {
        android.os.Handler(mainLooper).post { CallRuntime.register(token) }
    }

    override fun onMessageReceived(remoteMessage: RemoteMessage) {
        val data = remoteMessage.data
        val login = CallRuntime.login() ?: return
        if (data["recipient_id"]?.toLongOrNull() != login.uid) return
        val id = data["session_id"]?.toIntOrNull()?.takeIf { it > 0 } ?: return
        val event = data["type"]?.removePrefix("EMERGENCY_CALL_") ?: return
        val revision = data["revision"]?.toIntOrNull() ?: return
        val expires = data["expires_at_ms"]?.toLongOrNull() ?: return
        if (expires <= System.currentTimeMillis()) return

        // Firebase invokes this on a worker thread. Keep the callback alive only for a
        // bounded eligibility check. A data message can never authorize media itself.
        runBlocking {
            withTimeoutOrNull(5000) {
                val reply = try { login.api.getCallDetails(login.auth, id) }
                    catch (_: Exception) { null }
                withContext(Dispatchers.Main) {
                    if (!login.valid()) return@withContext
                    val helper = NotificationHelper(applicationContext)
                    val session = reply?.body()
                    if (reply?.code() in listOf(403,404,409)) {
                        CallRuntime.terminal(id, "Invitation unavailable")
                        return@withContext
                    }
                    if (session == null || session.id != id || revision > session.revision) return@withContext
                    if (session.status in closedCalls) {
                        CallRuntime.terminal(id, outcome(session.status, session.outcome))
                        if (event == "ACCIDENT_CANCELLED") helper.showNotification("Emergency", "Alert cancelled")
                        return@withContext
                    }
                    if (session.status != "RINGING") helper.cancelCallNotification(id)
                    if (event == "INVITATION" && session.revision == revision) CallRuntime.invite(login, session)
                    if (event == "ACCIDENT" && session.victimUserId.toLong() == login.uid)
                        helper.showNotification("Emergency", "Your SOS was recorded")
                    CallRuntime.changed.value++
                }
            }
        }
    }
}
