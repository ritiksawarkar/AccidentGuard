package com.accidentguard.data.service

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.location.LocationManager
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.SystemClock
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import androidx.core.location.LocationManagerCompat
import com.accidentguard.data.local.TokenManager
import com.accidentguard.data.sync.LiveSyncHub
import com.google.android.gms.location.*

class LocationService : Service() {
    companion object {
        private const val CHANNEL_ID = "location_tracking_channel"
        private const val NOTIFICATION_ID = 12345
        private const val REQUEST_ID = "registration"
        private const val PAUSED = "paused"
        private val tracker = PhoneTracker { fix ->
            if (fix == null) LiveSyncHub.clearLocation()
            else LiveSyncHub.updateUserLocation(fix.latitude, fix.longitude, fix.measuredNs / 1_000_000L)
        }
        internal val tracking = tracker.state
        internal var appVisible = false

        private var foregroundStarting = false

        private fun requestStop(context: Context) {
            if (foregroundStarting) {
                android.util.Log.d(
                    "LocationService",
                    "Stop deferred until foreground initialization"
                )
                return
            }

            context.stopService(
                Intent(context, LocationService::class.java)
            )
        }

        internal fun endSession(context: Context) {
            val paused = preferences(context).getBoolean(PAUSED, false)
            tracker.reset(access(context), if (paused) Registration.PAUSED else Registration.IDLE,
                SystemClock.elapsedRealtimeNanos())
            requestStop(context)
        }

        private fun preferences(context: Context) =
            context.getSharedPreferences("phone_location", Context.MODE_PRIVATE)

        private fun access(context: Context): PhoneAccess {
            fun allowed(permission: String) =
                ContextCompat.checkSelfPermission(context, permission) == PackageManager.PERMISSION_GRANTED
            val precise = allowed(Manifest.permission.ACCESS_FINE_LOCATION)
            val manager = context.getSystemService(LocationManager::class.java)
            return PhoneAccess(precise || allowed(Manifest.permission.ACCESS_COARSE_LOCATION),
                precise, manager != null && LocationManagerCompat.isLocationEnabled(manager))
        }

        /** Called on the main thread. Reserve the registration before dispatching the service intent. */
        internal fun check(context: Context, resume: Boolean = false) {
            val prefs = preferences(context)
            if (resume) prefs.edit().putBoolean(PAUSED, false).apply()
            val paused = prefs.getBoolean(PAUSED, false)
            val requirements = access(context)
            val previous = tracking.value
            val running = previous.registration == Registration.REGISTERED ||
                previous.registration == Registration.STARTING
            val restart = resume && previous.status == PhoneStatus.STALE
            if (previous.access != requirements || restart || paused && previous.registration != Registration.PAUSED) {
                tracker.reset(requirements, if (paused) Registration.PAUSED else Registration.IDLE,
                    if (running) SystemClock.elapsedRealtimeNanos() else 0L)
                if (running) requestStop(context)
            }
            if (paused || !requirements.ready) return
            tracker.expire(SystemClock.elapsedRealtimeNanos())
            // Never start from a background receiver. An existing registration
            // continues providing safety updates when the activity leaves.
            if (!appVisible || !TokenManager.hasUserSession(context)) return
            val id = tracker.begin(requirements, resume) ?: return
            val request = Intent(context, LocationService::class.java).putExtra(REQUEST_ID, id)
            try {
                foregroundStarting = true
                val started = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    context.startForegroundService(request)
                } else context.startService(request)
                if (started == null) {
                    foregroundStarting = false
                    tracker.reset(requirements, Registration.FAILED, 0)
                }
            } catch (_: RuntimeException) {
                foregroundStarting = false
                // Includes revoked permission and foreground start restrictions.
                tracker.reset(access(context), Registration.FAILED, 0)
            }
        }

        internal fun pause(context: Context) {
            preferences(context).edit().putBoolean(PAUSED, true).apply()
            tracker.reset(access(context), Registration.PAUSED, SystemClock.elapsedRealtimeNanos())
            requestStop(context)
        }
    }

    private val handler = Handler(Looper.getMainLooper())
    private val client by lazy { LocationServices.getFusedLocationProviderClient(this) }
    private var callback: LocationCallback? = null
    private var owner = -1L
    private val registrationTimeout = Runnable {
        if (tracking.value.registration == Registration.STARTING) fail(owner)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                getSystemService(NotificationManager::class.java)?.createNotificationChannel(
                    NotificationChannel(CHANNEL_ID, "Location Tracking", NotificationManager.IMPORTANCE_LOW)
                )
            }
            val message = if (callback != null)
                "Listening for phone location updates"
            else "Starting phone location..."
            startForeground(NOTIFICATION_ID, notification(message))
            foregroundStarting = false
        } catch (error: RuntimeException) {
            foregroundStarting = false
            android.util.Log.e("LocationService", "Foreground startup failed", error)
            tracker.reset(access(this), Registration.FAILED, SystemClock.elapsedRealtimeNanos())
            detach()
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
            return START_NOT_STICKY
        }

        val requirements = access(this)
        val paused = preferences(this).getBoolean(PAUSED, false)
        // Android can restart a sticky safety service without an intent after process death.
        if (paused || !TokenManager.hasUserSession(this)) {
            tracker.reset(requirements, if (paused) Registration.PAUSED else Registration.IDLE,
                SystemClock.elapsedRealtimeNanos())
            detach()
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf(startId)
            return START_NOT_STICKY
        }
        val id = if (intent == null) {
            tracker.begin(requirements, retry = false) ?: tracker.generation
        } else intent?.getLongExtra(REQUEST_ID, -1L) ?: -1L
        if (id != tracker.generation) {
            if (callback == null) {
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelf(startId)
            }
            return START_NOT_STICKY
        }
        if (callback != null && owner == id) return START_STICKY
        detach()
        owner = id
        if (!requirements.ready || requirements != tracking.value.access ||
            tracking.value.registration != Registration.STARTING) {
            fail(id)
            return START_NOT_STICKY
        }
        try {
            register(id)
        } catch (_: RuntimeException) {
            fail(id)
            return START_NOT_STICKY
        }
        return START_STICKY
    }

    private fun register(id: Long) {
        val request = LocationRequest.Builder(Priority.PRIORITY_HIGH_ACCURACY, 5000L)
            .setMinUpdateIntervalMillis(2000L)
            // No historical first fix from an earlier account or process.
            .setMaxUpdateAgeMillis(0L)
            .build()
        val listener = object : LocationCallback() {
            override fun onLocationResult(result: LocationResult) {
                if (!owns(id, this) || !checkAccess()) return
                val now = SystemClock.elapsedRealtimeNanos()
                for (location in result.locations) {
                    tracker.accept(id, PhoneFix(
                        location.latitude, location.longitude, location.elapsedRealtimeNanos, location.time,
                        if (location.hasAccuracy()) location.accuracy else null,
                        if (location.hasSpeed()) location.speed * 3.6f else null
                    ), now)
                }
                scheduleExpiryCheck()
            }
        }
        callback = listener
        handler.postDelayed(registrationTimeout, 20_000L)
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_COARSE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
            fail(id)
            return
        }
        client.requestLocationUpdates(request, listener, Looper.getMainLooper())
            .addOnCompleteListener { task ->
                if (!owns(id, listener)) {
                    // A pause can win while Play services is still registering the callback.
                    if (task.isSuccessful) remove(listener)
                    return@addOnCompleteListener
                }
                handler.removeCallbacks(registrationTimeout)
                if (!task.isSuccessful) {
                    fail(id)
                } else if (checkAccess()) {
                    try {
                        startForeground(NOTIFICATION_ID, notification("Listening for phone location updates"))
                        tracker.registered(id, SystemClock.elapsedRealtimeNanos())
                        scheduleExpiryCheck()
                    } catch (_: RuntimeException) {
                        fail(id)
                    }
                }
            }
        scheduleExpiryCheck()
    }

    private fun owns(id: Long, listener: LocationCallback) =
        id == tracker.generation && id == owner && callback === listener

    private fun checkAccess(): Boolean {
        if (!TokenManager.hasUserSession(this)) {
            endSession(applicationContext)
            return false
        }
        if (access(this) == tracking.value.access) return true
        check(applicationContext)
        return false
    }

    // No network work. Also expire the fix when the provider falls silent.
    private val expiryCheck = Runnable {
        if (owner == tracker.generation && callback != null && checkAccess()) {
            tracker.expire(SystemClock.elapsedRealtimeNanos())
            scheduleExpiryCheck()
        }
    }

    private fun scheduleExpiryCheck() {
        handler.removeCallbacks(expiryCheck)
        val remaining = tracking.value.fix?.let {
            (it.measuredNs + FIX_LIFETIME_NS - SystemClock.elapsedRealtimeNanos()) / 1_000_000L + 1
        } ?: 5000L
        handler.postDelayed(expiryCheck, remaining.coerceIn(1L, 5000L))
    }

    private fun remove(listener: LocationCallback) {
        try {
            client.removeLocationUpdates(listener)
        } catch (_: RuntimeException) {
            // A revoked grant can prevent removal. Detached callbacks fail the ownership check.
        }
    }

    private fun detach() {
        handler.removeCallbacks(registrationTimeout)
        handler.removeCallbacks(expiryCheck)
        val previous = callback
        callback = null
        previous?.let(::remove)
    }

    private fun fail(id: Long) {
        if (id != tracker.generation) return
        tracker.reset(access(this), Registration.FAILED, SystemClock.elapsedRealtimeNanos())
        detach()
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun notification(message: String) = NotificationCompat.Builder(this, CHANNEL_ID)
        .setContentTitle("Accident Guard Safety Tracking")
        .setContentText(message)
        .setSmallIcon(android.R.drawable.ic_menu_mylocation)
        .setOngoing(true)
        .setOnlyAlertOnce(true)
        .setPriority(NotificationCompat.PRIORITY_LOW)
        .build()

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        // Pause, revoked access and registration failure already invalidate the owner.
        // Any other teardown must offer Retry instead of claiming to be acquiring a fix.
        if (owner == tracker.generation) {
            tracker.reset(access(this), Registration.FAILED, SystemClock.elapsedRealtimeNanos())
        }
        detach()
        stopForeground(STOP_FOREGROUND_REMOVE)
        super.onDestroy()
    }
}
