package com.accidentguard.ui.notification

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import com.accidentguard.MainActivity
import com.accidentguard.R

class NotificationHelper(private val context: Context) {

    companion object {
        const val GENERAL_CHANNEL_ID = "general_alerts"
        const val SAFETY_CHANNEL_ID = "safety_alerts"
        const val CALL_CHANNEL_ID = "emergency_invitations_v2"
    }

    init {
        createNotificationChannels()
    }

    private fun createNotificationChannels() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val generalChannel = NotificationChannel(
                GENERAL_CHANNEL_ID,
                "General Notifications",
                NotificationManager.IMPORTANCE_DEFAULT
            ).apply {
                description = "Used for general app updates and info"
            }

            val safetyChannel = NotificationChannel(
                SAFETY_CHANNEL_ID,
                "Safety & Accident Alerts",
                NotificationManager.IMPORTANCE_HIGH
            ).apply {
                description = "Critical alerts regarding your safety and vehicle"
            }

            val callChannel = NotificationChannel(
                CALL_CHANNEL_ID,
                "Emergency Voice Calls",
                NotificationManager.IMPORTANCE_HIGH
            ).apply {
                description = "Incoming emergency voice call invitations"
                setSound(RingtonePlayer.sound,
                    android.media.AudioAttributes.Builder()
                        .setUsage(android.media.AudioAttributes.USAGE_NOTIFICATION_RINGTONE).build())
                enableVibration(true)
            }

            val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            manager.createNotificationChannel(generalChannel)
            manager.createNotificationChannel(safetyChannel)
            manager.createNotificationChannel(callChannel)
        }
    }

    private val manager get() = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
    private val flags = PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT

    fun entry(id: Int, login: String, operation: String): PendingIntent {
        val intent = Intent().setClassName(context, "com.accidentguard.PrivateCallEntry")
            .setAction(operation).putExtra("session_id", id).putExtra("login", login)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_NEW_TASK)
        return PendingIntent.getActivity(context, id, intent, flags)
    }

    fun action(id: Int, login: String, operation: String): PendingIntent {
        val intent = Intent(context, com.accidentguard.data.service.CallActionReceiver::class.java)
            .setAction(operation).putExtra("session_id", id).putExtra("login", login)
        return PendingIntent.getBroadcast(context, id, intent, flags)
    }

    fun showCallInvitation(id: Int, login: String, remaining: Long) {
        if (remaining <= 0 || !manager.areNotificationsEnabled()) return
        if (Build.VERSION.SDK_INT >= 26 &&
            manager.getNotificationChannel(CALL_CHANNEL_ID)?.importance == NotificationManager.IMPORTANCE_NONE) return
        val open = entry(id, login, "incoming")
        val notification = NotificationCompat.Builder(context, CALL_CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_emergency).setContentTitle("Emergency voice call")
            .setContentText("Open to verify caller and respond")
            .setCategory(NotificationCompat.CATEGORY_CALL).setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
            .setPriority(NotificationCompat.PRIORITY_HIGH).setOnlyAlertOnce(true)
            .setTimeoutAfter(remaining).setContentIntent(open).setAutoCancel(true)
            .setSound(RingtonePlayer.sound)
            .addAction(android.R.drawable.sym_action_call, "Accept", entry(id, login, "answer"))
            .addAction(android.R.drawable.ic_delete, "Reject", action(id, login, "reject"))
        if (Build.VERSION.SDK_INT < 34 || manager.canUseFullScreenIntent()) notification.setFullScreenIntent(open, true)
        try {
            manager.notify("emergency", id, notification.build())
        } catch (_: SecurityException) { /* Android or the user disabled notifications. */ }
    }

    fun resumeCall(id: Int, login: String) {
        val resume = NotificationCompat.Builder(context, GENERAL_CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_emergency).setContentTitle("Check emergency call")
            .setContentText("Tap to verify and reconnect").setContentIntent(entry(id, login, "active"))
            .setOnlyAlertOnce(true).setAutoCancel(true).setTimeoutAfter(60000)
        runCatching { manager.notify("emergency", id, resume.build()) }
    }

    fun showMissedCall(id: Int, login: String): Boolean {
        if (id <= 0 || !manager.areNotificationsEnabled()) return false
        if (Build.VERSION.SDK_INT >= 26 &&
            manager.getNotificationChannel(GENERAL_CHANNEL_ID)?.importance == NotificationManager.IMPORTANCE_NONE) return false
        val notification = NotificationCompat.Builder(context, GENERAL_CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_emergency)
            .setContentTitle("Missed emergency call")
            .setContentText("Open Call History to check the emergency alert")
            .setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
            .setCategory(NotificationCompat.CATEGORY_EVENT)
            .setOnlyAlertOnce(true).setAutoCancel(true)
            .setContentIntent(entry(id, login, "history"))
            .build()
        return runCatching { manager.notify("emergency_missed", id, notification); true }.getOrDefault(false)
    }

    fun cancelCallNotification(sessionId: Int) = manager.cancel("emergency", sessionId)
    fun cancelAllCalls() {
        manager.activeNotifications.filter { it.tag == "emergency" || it.tag == "emergency_missed" }.forEach { manager.cancel(it.tag, it.id) }
    }

    fun showNotification(title: String, message: String, isCritical: Boolean = false) {
        val channelId = if (isCritical) SAFETY_CHANNEL_ID else GENERAL_CHANNEL_ID
        val priority = if (isCritical) NotificationCompat.PRIORITY_HIGH else NotificationCompat.PRIORITY_DEFAULT

        val intent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP
        }

        val pendingIntent = PendingIntent.getActivity(
            context, 0, intent,
            PendingIntent.FLAG_IMMUTABLE
        )

        val builder = NotificationCompat.Builder(context, channelId)
            .setSmallIcon(android.R.drawable.ic_dialog_info) // System icon as placeholder
            .setContentTitle(title)
            .setContentText(message)
            .setPriority(priority)
            .setAutoCancel(true)
            .setContentIntent(pendingIntent)

        with(NotificationManagerCompat.from(context)) {
            try {
                notify(System.currentTimeMillis().toInt(), builder.build())
            } catch (e: SecurityException) {
                // Permission not granted for Android 13+
            }
        }
    }
}
