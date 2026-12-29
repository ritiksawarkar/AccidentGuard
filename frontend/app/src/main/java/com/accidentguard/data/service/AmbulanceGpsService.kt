package com.accidentguard.data.service

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.location.Location
import android.location.LocationManager
import android.os.Build
import android.os.IBinder
import android.os.Looper
import android.os.SystemClock

import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import androidx.core.location.LocationManagerCompat
import androidx.core.location.LocationCompat

import com.accidentguard.MainActivity
import com.accidentguard.R
import com.accidentguard.data.api.RetrofitClient
import com.accidentguard.data.local.TokenManager
import com.accidentguard.data.model.AmbulanceGpsUpload
import com.google.android.gms.location.*
import com.google.gson.JsonObject

import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow

import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone


data class AmbulanceGpsState(

    val running: Boolean = false,

    val status: String = "STOPPED",

    val accuracyM: Float? = null,

    val lastUploadAt: Long? = null,

    val error: String? = null
)


class AmbulanceGpsService : Service() {

    companion object {

        private const val CHANNEL =
            "ambulance_driver_gps"

        private const val NOTIFICATION_ID =
            48392

        private const val INTERVAL_MS =
            5000L

        private val mutableState =
            MutableStateFlow(AmbulanceGpsState())

        private data class RecoveryRequest(
            val session: String,
            val password: String
        )

        private var recoveryRequest: RecoveryRequest? = null

        fun recover(
            context: Context,
            password: String
        ): Boolean {

            if (
                password.isBlank() ||
                password.length > 72 ||
                !requirementsReady(context) ||
                mutableState.value.running
            ) return false

            val tokens = TokenManager(context)

            if (
                !tokens.isLoggedIn() ||
                tokens.getUserRole() != "user"
            ) return false

            recoveryRequest = RecoveryRequest(
                tokens.loginInstance(),
                password
            )

            val started = start(context)

            if (!started) {
                recoveryRequest = null
            }

            return started
        }

        val state = mutableState.asStateFlow()


        fun requirementsReady(
            context: Context
        ): Boolean {

            val precise = ContextCompat.checkSelfPermission(

                context,

                Manifest.permission.ACCESS_FINE_LOCATION

            ) == PackageManager.PERMISSION_GRANTED

            val manager = context.getSystemService(
                LocationManager::class.java
            )

            return precise &&
                manager != null &&
                LocationManagerCompat.isLocationEnabled(manager)
        }


        fun start(
            context: Context
        ): Boolean {

            if (!requirementsReady(context)) {

                mutableState.value = AmbulanceGpsState(

                    status = "LOCATION_REQUIRED",

                    error = "Enable precise location permission and GPS."
                )

                return false
            }

            val manager = TokenManager(context)

            if (
                manager.getUserRole() != "user" ||
                !manager.isLoggedIn()
            ) return false

            return try {

                val request = Intent(
                    context,
                    AmbulanceGpsService::class.java
                ).putExtra(
                    "session",
                    manager.loginInstance()
                )

                ContextCompat.startForegroundService(
                    context,
                    request
                )

                true

            } catch (e: RuntimeException) {

                mutableState.value = AmbulanceGpsState(

                    status = "START_FAILED",

                    error = "Unable to start ambulance tracking."
                )

                false
            }
        }


        fun stop(context: Context) {

            recoveryRequest = null

            RescueAssignmentNotification.clear(context)

            context.stopService(
                Intent(
                    context,
                    AmbulanceGpsService::class.java
                )
            )

            mutableState.value =
                AmbulanceGpsState()
        }
    }


    private val scope = CoroutineScope(

        SupervisorJob() +
            Dispatchers.Main.immediate
    )

    private val client by lazy {

        LocationServices
            .getFusedLocationProviderClient(this)
    }

    private lateinit var tokens: TokenManager

    private var ownerSession: String? = null

    private var ownerToken: String? = null

    private var ownerServer: String? = null

    private var callback: LocationCallback? = null

    private var uploadJob: Job? = null

    private var rescueMonitorJob: Job? = null

    private var latestFix: Location? = null

    private var nextSequence = 1L

    private var recoveryPassword: String? = null

    private var reconcileSequence = false

    private var lastSentFixNs = 0L

    private var lastAcceptedWallTime = 0L

    private var registered = false


    override fun onCreate() {

        super.onCreate()

        tokens = TokenManager(this)
    }


    private fun sessionValid(): Boolean =

        tokens.getUserRole() == "user" &&
        tokens.isLoggedIn() &&
        tokens.loginInstance() == ownerSession &&
        tokens.getAuthToken() == ownerToken &&
        tokens.getServerUrl() == ownerServer


    private fun authorization(): String {

        check(sessionValid()) {
            "Driver session changed."
        }

        return "Bearer $ownerToken"
    }


    override fun onStartCommand(
        intent: Intent?,
        flags: Int,
        startId: Int
    ): Int {

        val requestedSession =
            intent?.getStringExtra("session")

        if (
            requestedSession == null ||
            requestedSession != tokens.loginInstance() ||
            tokens.getUserRole() != "user" ||
            !tokens.isLoggedIn() ||
            !requirementsReady(this)
        ) {

            stopSelf(startId)

            return START_NOT_STICKY
        }

        if (
            ownerSession == requestedSession &&
            uploadJob?.isActive == true &&
            sessionValid()
        ) {

            return START_NOT_STICKY
        }

        ownerSession = requestedSession

        ownerToken = tokens.getAuthToken()

        ownerServer = tokens.getServerUrl()

        recoveryPassword = recoveryRequest
            ?.takeIf {
                it.session == requestedSession
            }
            ?.password

        recoveryRequest = null

        try {

            createChannel()

            startForeground(
                NOTIFICATION_ID,
                notification("Starting ambulance GPS")
            )

        } catch (e: RuntimeException) {

            stopSelf(startId)

            return START_NOT_STICKY
        }

        mutableState.value = AmbulanceGpsState(

            running = true,

            status = "STARTING"
        )

        uploadJob?.cancel()

        uploadJob = scope.launch {

            try {

                val initialized =
                    initializeTracking()

                if (!initialized) {

                    stopSelf()

                    return@launch
                }

                registerLocation()

                if (recoveryPassword == null) {
                    startRescueMonitor()
                }

                while (isActive) {

                    if (
                        !sessionValid() ||
                        !requirementsReady(
                            this@AmbulanceGpsService
                        )
                    ) {

                        stopSelf()

                        break
                    }

                    val sample = latestFix

                    if (
                        registered &&
                        sample != null &&
                        sample.elapsedRealtimeNanos >
                            lastSentFixNs
                    ) {

                        val ageMs = (

                            SystemClock.elapsedRealtimeNanos() -
                                sample.elapsedRealtimeNanos

                        ) / 1_000_000L

                        if (
                            ageMs in 0L..15000L &&
                            sample.time >
                                lastAcceptedWallTime
                        ) {

                            if (recoveryPassword != null) {

                                recoverWithFreshLocation(sample)

                            } else if (reconcileSequence) {

                                reconcileGpsSequence()

                            } else {

                                upload(sample)
                            }

                        } else {

                            publish(
                                "WAITING_FOR_FRESH_GPS"
                            )
                        }

                    } else {

                        val lastUpload =
                            mutableState.value.lastUploadAt

                        if (
                            lastUpload == null ||
                            System.currentTimeMillis() -
                                lastUpload > 15000L
                        ) {

                            publish(
                                "WAITING_FOR_FRESH_GPS"
                            )
                        }
                    }

                    delay(INTERVAL_MS)
                }

            } catch (e: CancellationException) {

                throw e

            } catch (e: Exception) {

                publish(

                    "TRACKING_ERROR",

                    "Unable to maintain ambulance tracking."
                )

                stopSelf()
            }
        }

        return START_NOT_STICKY
    }


    private fun startRescueMonitor() {

        rescueMonitorJob?.cancel()

        rescueMonitorJob = scope.launch {

            while (
                isActive &&
                sessionValid()
            ) {

                try {

                    val response =
                        RetrofitClient.apiService
                            .getActiveDriverRescue(
                                authorization()
                            )

                    if (!sessionValid()) {

                        RescueAssignmentNotification.clear(
                            this@AmbulanceGpsService
                        )

                        break
                    }

                    if (
                        response.isSuccessful &&
                        response.body()?.success == true
                    ) {

                        val payload =
                            response.body()?.data

                        val transfer = payload?.takeIf { it.isJsonObject }?.asJsonObject
                            ?.get("transfer")?.takeIf { it.isJsonObject }?.asJsonObject
                        val record = transfer ?: when {

                            payload == null ||
                                payload.isJsonNull -> null

                            payload.isJsonObject -> {

                                val row =
                                    payload.asJsonObject

                                (
                                    row.get("dispatch")
                                        ?: row.get("rescue")
                                        ?: row

                                ).takeIf {
                                    it.isJsonObject
                                }?.asJsonObject
                            }

                            payload.isJsonArray -> {

                                payload.asJsonArray
                                    .firstOrNull()
                                    ?.takeIf {
                                        it.isJsonObject
                                    }
                                    ?.asJsonObject
                            }

                            else -> null
                        }

                        val dispatchId = (

                            record?.get("dispatch_id")
                                ?: record?.get("id")

                        )?.takeIf {
                            it.isJsonPrimitive
                        }?.asString?.toLongOrNull()

                        val status =
                            record?.get("status")
                                ?.takeIf {
                                    it.isJsonPrimitive
                                }
                                ?.asString

                        if (
                            dispatchId != null &&
                            status == "ASSIGNED"
                        ) {

                            RescueAssignmentNotification.publish(

                                this@AmbulanceGpsService,

                                dispatchId,

                                ownerSession ?: return@launch,
                                transfer = transfer != null
                            )

                        } else {

                            RescueAssignmentNotification.clear(
                                this@AmbulanceGpsService
                            )
                        }

                    } else if (

                        response.code() == 401 ||
                        response.code() == 403 ||
                        response.code() == 404

                    ) {

                        RescueAssignmentNotification.clear(
                            this@AmbulanceGpsService
                        )
                    }

                } catch (e: CancellationException) {

                    throw e

                } catch (_: Exception) {

                    // Do not invent a rescue assignment
                    // when the backend cannot be reached.
                }

                delay(5000L)
            }

            RescueAssignmentNotification.clear(
                this@AmbulanceGpsService
            )
        }
    }


    private suspend fun initializeTracking(): Boolean {

        val api = RetrofitClient.apiService

        val auth = authorization()

        val dutyResponse =
            api.getAmbulanceDuty(auth)

        val duty = dutyResponse.body()?.data
            ?.takeIf { it.isJsonObject }
            ?.asJsonObject

        val onDuty = duty?.get("duty_status")
            ?.takeIf { it.isJsonPrimitive }
            ?.asString

            ?: duty?.get("membership")
                ?.takeIf { it.isJsonObject }
                ?.asJsonObject
                ?.get("duty_status")
                ?.takeIf { it.isJsonPrimitive }
                ?.asString

        if (
            !sessionValid() ||
            !dutyResponse.isSuccessful ||
            dutyResponse.body()?.success != true ||
            onDuty != "ON_DUTY"
        ) {

            publish(
                "DUTY_REQUIRED",
                "Active ambulance duty is required."
            )

            return false
        }

        val response =
            api.getLatestAmbulanceGps(auth)

        if (!sessionValid()) return false

        if (
            response.isSuccessful &&
            response.body()?.success == true
        ) {

            val payload = response.body()?.data

            if (
                payload != null &&
                payload.isJsonObject
            ) {

                val row = payload.asJsonObject

                val location = row.get("location")
                    ?.takeIf { it.isJsonObject }
                    ?.asJsonObject ?: row

                val sequence = location
                    .get("sequence_number")
                    ?.takeIf {
                        it.isJsonPrimitive
                    }
                    ?.asString
                    ?.toLongOrNull()

                if (sequence != null) {

                    check(sequence < Long.MAX_VALUE)

                    nextSequence = sequence + 1L
                }
            }

        } else if (response.code() != 404) {

            publish(

                "SESSION_UNAVAILABLE",

                "GPS session unavailable. Refresh duty status."
            )

            return false
        }

        return true
    }


    @android.annotation.SuppressLint("MissingPermission")
    private fun registerLocation() {

        if (!requirementsReady(this)) {

            stopSelf()

            return
        }

        val request = LocationRequest.Builder(

            Priority.PRIORITY_HIGH_ACCURACY,

            INTERVAL_MS

        ).setMinUpdateIntervalMillis(
            INTERVAL_MS

        ).setMaxUpdateAgeMillis(
            0L

        ).build()

        val listener = object : LocationCallback() {

            override fun onLocationResult(
                result: LocationResult
            ) {

                if (
                    callback !== this ||
                    !sessionValid()
                ) return

                if (!requirementsReady(
                    this@AmbulanceGpsService
                )) {

                    stopSelf()

                    return
                }

                val location = result.lastLocation
                    ?: return

                if (
                    LocationCompat.isMock(location) ||
                    !location.hasAccuracy() ||
                    !location.accuracy.isFinite() ||
                    location.accuracy <= 0f ||
                    location.accuracy > 10000f ||
                    !location.latitude.isFinite() ||
                    !location.longitude.isFinite() ||
                    location.latitude !in -90.0..90.0 ||
                    location.longitude !in -180.0..180.0
                ) {

                    latestFix = null

                    publish(
                        "INVALID_GPS_SAMPLE"
                    )

                    return
                }

                val ageMs = (

                    SystemClock.elapsedRealtimeNanos() -
                        location.elapsedRealtimeNanos

                ) / 1_000_000L

                if (ageMs !in 0L..15000L) return

                latestFix = Location(location)
            }
        }

        callback = listener

        client.requestLocationUpdates(

            request,

            listener,

            Looper.getMainLooper()

        ).addOnCompleteListener { task ->

            if (callback !== listener) {

                if (task.isSuccessful) {

                    client.removeLocationUpdates(
                        listener
                    )
                }

                return@addOnCompleteListener
            }

            if (!task.isSuccessful) {

                publish(
                    "GPS_REGISTRATION_FAILED"
                )

                stopSelf()

            } else {

                registered = true

                publish(
                    "WAITING_FOR_GPS"
                )
            }
        }
    }


    private fun timestamp(
        milliseconds: Long
    ): String {

        val format = SimpleDateFormat(

            "yyyy-MM-dd'T'HH:mm:ss.SSS'Z'",

            Locale.US
        )

        format.timeZone =
            TimeZone.getTimeZone("UTC")

        return format.format(
            Date(milliseconds)
        )
    }


    private suspend fun recoverWithFreshLocation(
        location: Location
    ) {

        val password = recoveryPassword ?: return

        if (!sessionValid()) {

            recoveryPassword = null

            stopSelf()

            return
        }

        if (
            location.accuracy > 30f ||
            LocationCompat.isMock(location)
        ) {

            publish(
                "RECOVERY_WAITING_FOR_ACCURATE_GPS"
            )

            return
        }

        // Send the password once. Never retry it automatically.
        recoveryPassword = null

        val request = com.google.gson.JsonObject().apply {

            addProperty("password", password)

            addProperty("sequence_number", 1L)

            addProperty("latitude", location.latitude)

            addProperty("longitude", location.longitude)

            addProperty("accuracy_m", location.accuracy)

            addProperty(
                "captured_at",
                timestamp(location.time)
            )

            addProperty("is_mock", false)
        }

        try {

            val response =
                RetrofitClient.apiService
                    .recoverAmbulanceGps(
                        authorization(),
                        request
                    )

            request.remove("password")

            check(sessionValid())

            val payload = response.body()?.data
                ?.takeIf { it.isJsonObject }
                ?.asJsonObject

            if (
                response.isSuccessful &&
                response.body()?.success == true &&
                payload != null
            ) {

                val sequence = payload.get("next_sequence_number")
                    ?.takeIf { it.isJsonPrimitive }
                    ?.asString
                    ?.toLongOrNull()

                if (sequence != null && sequence > 0L) {

                    nextSequence = sequence

                    lastSentFixNs =
                        location.elapsedRealtimeNanos

                    lastAcceptedWallTime = location.time

                    reconcileSequence = false

                    publish(
                        "RECOVERY_CONFIRMED"
                    )

                    startRescueMonitor()

                    return
                }
            }

            publish(
                "SESSION_CONFLICT",
                "GPS recovery was not confirmed. HTTP ${response.code()}. Refresh duty status before retrying."
            )

            stopSelf()

        } catch (e: CancellationException) {

            throw e

        } catch (_: Exception) {

            publish(
                "SESSION_CONFLICT",
                "Recovery outcome unavailable. Resume GPS to check the server session."
            )

            stopSelf()

        } finally {

            request.remove("password")
        }
    }


    private suspend fun reconcileGpsSequence() {

        try {

            val response =
                RetrofitClient.apiService
                    .getLatestAmbulanceGps(
                        authorization()
                    )

            check(sessionValid())

            if (
                response.code() == 401 ||
                response.code() == 403
            ) {

                publish("AUTHORIZATION_REQUIRED")

                stopSelf()

                return
            }

            // Do not assume ownership from another
            // driver's or login's latest location.
            // Backend still validates session ownership.

            val payload = response.body()?.data
                ?.takeIf { it.isJsonObject }
                ?.asJsonObject

            val location = payload?.get("location")
                ?.takeIf { it.isJsonObject }
                ?.asJsonObject ?: payload

            val sequence = location
                ?.get("sequence_number")
                ?.takeIf { it.isJsonPrimitive }
                ?.asString
                ?.toLongOrNull()

            if (
                response.isSuccessful &&
                response.body()?.success == true &&
                sequence != null &&
                sequence >= 0L &&
                sequence < Long.MAX_VALUE
            ) {

                nextSequence = maxOf(
                    nextSequence,
                    sequence + 1L
                )

                reconcileSequence = false

                publish("WAITING_FOR_FRESH_GPS")

            } else {

                publish(
                    "SESSION_CONFLICT",
                    "GPS sequence could not be reconciled. Resume or recover tracking."
                )

                stopSelf()
            }

        } catch (e: CancellationException) {

            throw e

        } catch (_: Exception) {

            publish(
                "NETWORK_UNAVAILABLE",
                "Waiting to reconcile GPS sequence."
            )
        }
    }


    private suspend fun upload(
        location: Location
    ) {

        if (!sessionValid()) {

            stopSelf()

            return
        }

        val sequence = nextSequence

        val request = AmbulanceGpsUpload(

            sequenceNumber = sequence,

            latitude = location.latitude,

            longitude = location.longitude,

            accuracyM = location.accuracy,

            speedMps = if (
                location.hasSpeed()
            ) {

                location.speed.takeIf {
                    it.isFinite() &&
                        it in 0f..150f
                }

            } else null,

            bearingDeg = if (
                location.hasBearing()
            ) {

                location.bearing.takeIf {
                    it.isFinite() &&
                        it >= 0f &&
                        it < 360f
                }

            } else null,

            altitudeM = if (
                location.hasAltitude()
            ) {

                location.altitude.takeIf {
                    it.isFinite() &&
                        it in -1000.0..20000.0
                }

            } else null,

            capturedAt = timestamp(
                location.time
            ),

            isMock = false
        )

        try {

            val response =
                RetrofitClient.apiService
                    .uploadAmbulanceGps(

                        authorization(),

                        request
                    )

            if (!sessionValid()) {

                stopSelf()

                return
            }

            if (
                response.isSuccessful &&
                response.body()?.success == true
            ) {

                nextSequence = sequence + 1L

                lastSentFixNs =
                    location.elapsedRealtimeNanos

                lastAcceptedWallTime =
                    location.time

                mutableState.value =
                    AmbulanceGpsState(

                        running = true,

                        status = "UPLOADED",

                        accuracyM =
                            location.accuracy,

                        lastUploadAt =
                            System.currentTimeMillis()
                    )

                updateNotification(
                    "Ambulance GPS uploaded"
                )

            } else if (
                response.code() == 401 ||
                response.code() == 403
            ) {

                publish(
                    "AUTHORIZATION_REQUIRED"
                )

                stopSelf()

            } else if (
                response.code() == 409
            ) {

                // Do not guess the next sequence after
                // a conflict or another login takeover.

                publish(

                    "SESSION_CONFLICT",

                    "Refresh duty and recover GPS session."
                )

                stopSelf()

            } else {

                publish(

                    "UPLOAD_FAILED",

                    "Server rejected GPS (HTTP ${response.code()})."
                )
            }

        } catch (e: CancellationException) {

            throw e

        } catch (e: Exception) {

            reconcileSequence = true

            publish(

                "NETWORK_UNAVAILABLE",

                "GPS upload outcome unknown. Waiting to reconcile sequence."
            )
        }
    }


    private fun publish(
        status: String,
        error: String? = null
    ) {

        mutableState.value =
            mutableState.value.copy(

                running = true,

                status = status,

                error = error
            )

        updateNotification(
            status.replace('_', ' ')
        )
    }


    private fun createChannel() {

        if (
            Build.VERSION.SDK_INT >=
                Build.VERSION_CODES.O
        ) {

            getSystemService(
                NotificationManager::class.java
            )?.createNotificationChannel(

                NotificationChannel(

                    CHANNEL,

                    "Ambulance duty location",

                    NotificationManager.IMPORTANCE_LOW
                )
            )
        }
    }


    private fun notification(
        text: String
    ): Notification {

        val intent = Intent(
            this,
            MainActivity::class.java
        )

        val openApp = PendingIntent.getActivity(

            this,

            NOTIFICATION_ID,

            intent,

            PendingIntent.FLAG_UPDATE_CURRENT or
                PendingIntent.FLAG_IMMUTABLE
        )

        return NotificationCompat.Builder(
            this,
            CHANNEL
        )

            .setSmallIcon(R.drawable.ic_emergency)

            .setContentTitle("AccidentGuard Ambulance Duty")

            .setContentText(text)

            .setContentIntent(openApp)

            .setOngoing(true)

            .setOnlyAlertOnce(true)

            .setPriority(NotificationCompat.PRIORITY_LOW)

            .build()
    }


    private fun updateNotification(
        text: String
    ) {

        getSystemService(
            NotificationManager::class.java
        )?.notify(

            NOTIFICATION_ID,

            notification(text)
        )
    }


    override fun onDestroy() {

        val finalState = mutableState.value

        recoveryPassword = null

        recoveryRequest = null

        registered = false

        callback?.let {

            client.removeLocationUpdates(it)
        }

        callback = null

        latestFix = null

        uploadJob?.cancel()

        rescueMonitorJob?.cancel()

        RescueAssignmentNotification.clear(this)

        scope.cancel()

        stopForeground(STOP_FOREGROUND_REMOVE)

        mutableState.value = finalState.copy(

            running = false,

            status = if (
                finalState.status == "UPLOADED"
            ) "STOPPED" else finalState.status
        )

        super.onDestroy()
    }


    override fun onBind(
        intent: Intent?
    ): IBinder? = null
}
