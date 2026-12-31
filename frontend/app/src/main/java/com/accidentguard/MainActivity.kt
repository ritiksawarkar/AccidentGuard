
package com.accidentguard

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.util.Log
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.core.content.ContextCompat
import androidx.navigation.NavHostController
import androidx.navigation.compose.rememberNavController
import com.accidentguard.data.service.AccidentGuardMessagingService
import com.accidentguard.ui.navigation.AccidentGuardNavGraph
import com.accidentguard.ui.navigation.Screen
import com.accidentguard.ui.theme.AccidentGuardTheme
import com.accidentguard.ui.theme.ThemePreferenceManager
import com.google.firebase.messaging.FirebaseMessaging
import kotlinx.coroutines.flow.MutableStateFlow

class MainActivity : ComponentActivity() {

    companion object {
        private const val TAG = "MainActivity"
        private const val EXTRA_NAVIGATE_TO = "navigate_to"
        private const val EXTRA_SESSION_ID = "session_id"
        private const val EXTRA_AUTO_ACCEPT = "auto_accept"
        private const val EXTRA_VICTIM_NAME = "victim_name"
    }

    // Delivers both initial and new notification intents to Compose.
    private val activityIntentFlow = MutableStateFlow<Intent?>(null)

    private val requestPermissionLauncher =
        registerForActivityResult(
            ActivityResultContracts.RequestPermission()
        ) { isGranted ->
            if (isGranted) {
                Log.d(TAG, "Notification permission granted")
            } else {
                Log.w(TAG, "Notification permission denied")
            }
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        if (savedInstanceState == null) activityIntentFlow.value = intent

        createNotificationChannel()
        askNotificationPermission()
        com.accidentguard.data.service.CallRuntime.register()

        ThemePreferenceManager.syncFromStorage(this)

        setContent {
            val themeMode by ThemePreferenceManager.themeMode.collectAsState()
            val darkTheme = com.accidentguard.ui.theme.shouldUseDarkTheme(themeMode)
            AccidentGuardTheme(darkTheme = darkTheme) {
                Surface(
                    modifier = Modifier.fillMaxSize(),
                    color = MaterialTheme.colorScheme.background
                ) {
                    val navController = rememberNavController()
                    val latestIntent by activityIntentFlow.collectAsState()

                    LaunchedEffect(latestIntent) {
                        val newIntent = latestIntent ?: return@LaunchedEffect

                        // Consume before navigation to prevent duplicate handling.
                        activityIntentFlow.value = null

                        handleIntent(newIntent, navController)
                    }

                    AccidentGuardNavGraph(
                        navController = navController
                    )
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)

        setIntent(intent)

        activityIntentFlow.value = intent
    }


    override fun onResume() {
        super.onResume()
        com.accidentguard.data.service.CallRuntime.apply {
            resumeSync()
            discover()
        }
    }

    private fun handleIntent(intent: Intent, controller: NavHostController) {
        // The exported launcher cannot supply privileged call actions.
        if (intent.component?.className != "com.accidentguard.PrivateCallEntry") return
        val login = com.accidentguard.data.service.CallRuntime.login() ?: return
        val id = intent.getIntExtra("session_id", -1)
        if (id <= 0 || intent.getStringExtra("login") != login.instance) return
        // History is intentionally accessible for closed sessions. Media actions are not.
        if (intent.action != "history" && com.accidentguard.data.service.CallRuntime.stopped(id)) return
        val route = when (intent.action) {
            "history" -> Screen.EmergencyContactsHistory.route
            "incoming", "answer" -> Screen.IncomingCall.createRoute(id, intent.action == "answer")
            "active" -> Screen.ActiveCall.createRoute(id)
            else -> return
        }
        controller.navigate(route) { launchSingleTop = true }
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {

            val channel = NotificationChannel(
                AccidentGuardMessagingService.CHANNEL_ID,
                "Accident Alerts",
                NotificationManager.IMPORTANCE_HIGH
            ).apply {
                description =
                    "Notifications for crash detection and emergency responses"
            }

            val notificationManager =
                getSystemService(
                    Context.NOTIFICATION_SERVICE
                ) as NotificationManager

            notificationManager.createNotificationChannel(channel)
        }
    }

    private fun askNotificationPermission() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {

            val permission = Manifest.permission.POST_NOTIFICATIONS

            if (
                ContextCompat.checkSelfPermission(
                    this,
                    permission
                ) == PackageManager.PERMISSION_GRANTED
            ) {
                Log.d(TAG, "Notification permission already granted")
            } else {
                requestPermissionLauncher.launch(permission)
            }
        }
    }
}
