package com.accidentguard.data.service

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build

import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat

import com.accidentguard.MainActivity
import com.accidentguard.R

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow


object RescueAssignmentNotification {

    private const val CHANNEL =
        "ambulance_rescue_assignments"

    private const val NOTIFICATION_ID =
        48393

    private val mutableAssignment =
        MutableStateFlow<Long?>(null)

    val assignment =
        mutableAssignment.asStateFlow()


    fun publish(

        context: Context,

        dispatchId: Long,

        session: String,
        transfer: Boolean = false

    ) {

        if (dispatchId <= 0L) return

        mutableAssignment.value = if (transfer) -dispatchId else dispatchId

        val preferences =
            context.getSharedPreferences(

                "ambulance_rescue_notifications",

                Context.MODE_PRIVATE
            )

        val key =
            "$session:$transfer:$dispatchId"

        if (
            preferences.getString(
                "last_notified",
                null
            ) == key
        ) return

        if (

            Build.VERSION.SDK_INT >= 33 &&

            ContextCompat.checkSelfPermission(

                context,

                Manifest.permission.POST_NOTIFICATIONS

            ) != PackageManager.PERMISSION_GRANTED

        ) return

        val manager =
            context.getSystemService(
                NotificationManager::class.java
            ) ?: return

        if (
            Build.VERSION.SDK_INT >= 24 &&
            !manager.areNotificationsEnabled()
        ) return

        if (
            Build.VERSION.SDK_INT >=
                Build.VERSION_CODES.O
        ) {

            manager.createNotificationChannel(

                NotificationChannel(

                    CHANNEL,

                    "Ambulance rescue assignments",

                    NotificationManager.IMPORTANCE_HIGH

                ).apply {

                    description =
                        "New rescue assignments for authorized ambulance drivers"

                    enableVibration(true)
                }
            )

            if (
                manager.getNotificationChannel(CHANNEL)
                    ?.importance ==
                    NotificationManager.IMPORTANCE_NONE
            ) return
        }

        val intent = Intent(

            context,

            MainActivity::class.java

        ).apply {

            flags =
                Intent.FLAG_ACTIVITY_CLEAR_TOP or
                Intent.FLAG_ACTIVITY_SINGLE_TOP
        }

        val pendingIntent =
            PendingIntent.getActivity(

                context,

                NOTIFICATION_ID,

                intent,

                PendingIntent.FLAG_UPDATE_CURRENT or
                    PendingIntent.FLAG_IMMUTABLE
            )

        val notification =
            NotificationCompat.Builder(
                context,
                CHANNEL
            )

                .setSmallIcon(
                    R.drawable.ic_emergency
                )

                .setContentTitle(
                    if (transfer) "Incoming patient transfer" else "New ambulance rescue assigned"
                )

                .setContentText(
                    if (transfer) "Open Ambulance Duty to review the transfer."
                    else "Open Ambulance Duty to review your rescue."
                )

                .setPriority(
                    NotificationCompat.PRIORITY_HIGH
                )

                .setCategory(
                    NotificationCompat.CATEGORY_EVENT
                )

                .setVisibility(
                    NotificationCompat.VISIBILITY_PRIVATE
                )

                .setContentIntent(
                    pendingIntent
                )

                .setAutoCancel(true)

                .setOnlyAlertOnce(true)

                .build()

        try {

            manager.notify(

                NOTIFICATION_ID,

                notification
            )

            preferences.edit()

                .putString(
                    "last_notified",
                    key
                )

                .apply()

        } catch (_: SecurityException) {

            // In-app assignment state remains available.
        }
    }


    fun clear(
        context: Context
    ) {

        mutableAssignment.value = null

        context.getSystemService(
            NotificationManager::class.java
        )?.cancel(NOTIFICATION_ID)
    }
}
