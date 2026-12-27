package com.accidentguard.viewmodel

import android.Manifest
import android.app.Application
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.location.LocationManager
import android.os.SystemClock
import androidx.core.content.ContextCompat
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.accidentguard.data.local.TokenManager
import com.accidentguard.data.model.Accident
import com.accidentguard.data.model.Hospital
import com.accidentguard.data.repository.AccidentRepository
import com.accidentguard.data.repository.HospitalRepository
import com.accidentguard.data.service.*
import com.accidentguard.data.sync.LiveSyncHub
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.*
import retrofit2.HttpException
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

data class LiveLocationState(
    val mapEpoch: Long = 0,
    val retryId: Long = 0,
    val latitude: Double? = null,
    val longitude: Double? = null,
    val speedKmh: Float? = null,
    val status: PhoneStatus = PhoneStatus.ACQUIRING,
    val lastUpdatedText: String? = null,
    val isTrackingActive: Boolean = false,
    val accuracy: Float? = null,
    val hasPermission: Boolean = false,
    val hasAudioPermission: Boolean = false,
    val isGpsEnabled: Boolean = false,
    val isSafetyLoading: Boolean = false,
    val historyError: String? = null,
    val nearbyError: String? = null,
    val accidents: List<Accident>? = null,
    val hospitals: List<Hospital>? = null
)

class LocationViewModel(application: Application) : AndroidViewModel(application) {
    private val context = application
    private val tokenManager = TokenManager(context)
    private val accidentRepository = AccidentRepository()
    private val hospitalRepository = HospitalRepository()
    private val _uiState = MutableStateFlow(LiveLocationState())
    val uiState = _uiState.asStateFlow()
    private val clockFormat = SimpleDateFormat("HH:mm:ss", Locale.getDefault())

    private var mapVisible = false
    private var generation = LiveSyncHub.routeSession.value.generation
    private var trackingEpoch = LocationService.tracking.value.epoch
    private var policy = MapRefreshPolicy()
    private var refresh: Job? = null
    private var deferred: Job? = null

    private val gpsReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) = checkRequirements()
    }

    init {
        checkRequirements()
        ContextCompat.registerReceiver(context, gpsReceiver, IntentFilter().apply {
            addAction(LocationManager.PROVIDERS_CHANGED_ACTION)
            addAction(LocationManager.MODE_CHANGED_ACTION)
        }, ContextCompat.RECEIVER_NOT_EXPORTED)
        viewModelScope.launch {
            LocationService.tracking.collect { tracking ->
                showTracking(tracking)
                if (mapVisible && tracking.fix != null) fetchSafetyData()
            }
        }
        viewModelScope.launch {
            LiveSyncHub.routeSession.map { it.generation }.distinctUntilChanged().collect { session ->
                if (session != generation) {
                    generation = session
                    discardRequests()
                    clearRecords(if (LiveSyncHub.accessRejected) "Map access expired. Sign in again." else null)
                    if (LiveSyncHub.accessRejected && LocationService.tracking.value.registration in
                        listOf(Registration.STARTING, Registration.REGISTERED)) {
                        LocationService.endSession(context)
                    }
                    checkRequirements()
                }
            }
        }
    }

    fun checkRequirements() {
        LocationService.check(context)
        showTracking(LocationService.tracking.value)
    }

    private fun showTracking(tracking: PhoneTracking) {
        val reset = tracking.epoch != trackingEpoch
        if (reset) {
            trackingEpoch = tracking.epoch
            // Drop search centers and in-flight nearby results even on a precise
            // to approximate permission change. Keep same-account history.
            discardRequests()
        }
        val fix = tracking.fix
        _uiState.update {
            it.copy(
                mapEpoch = if (reset) it.mapEpoch + 1 else it.mapEpoch,
                hospitals = if (reset) null else it.hospitals,
                nearbyError = if (reset) null else it.nearbyError,
                isSafetyLoading = !reset && it.isSafetyLoading,
                hasPermission = tracking.access.permitted,
                hasAudioPermission = ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) ==
                    PackageManager.PERMISSION_GRANTED,
                isGpsEnabled = tracking.access.enabled,
                isTrackingActive = tracking.registration == Registration.REGISTERED,
                status = if (LiveSyncHub.accessRejected) PhoneStatus.SIGN_IN else tracking.status,
                latitude = fix?.latitude, longitude = fix?.longitude,
                accuracy = fix?.accuracy, speedKmh = fix?.speedKmh,
                lastUpdatedText = tracking.lastMeasurementMs?.takeIf { time -> time > 0 }
                    ?.let { time -> clockFormat.format(Date(time)) }
            )
        }
    }

    fun startTracking() = LocationService.check(context, resume = true)
    fun stopTracking() = LocationService.pause(context)

    fun onMapStarted() {
        checkRequirements()
        mapVisible = true
        fetchSafetyData()
    }

    fun onMapStopped() {
        mapVisible = false
        deferred?.cancel()
        // Leaving the map must not stop foreground safety tracking.
    }

    private fun discardRequests() {
        policy = MapRefreshPolicy()
        refresh?.cancel()
        deferred?.cancel()
    }

    private fun clearRecords(message: String? = null) {
        _uiState.update {
            it.copy(mapEpoch = it.mapEpoch + 1, accidents = null, hospitals = null,
                historyError = message, nearbyError = null,
                isSafetyLoading = false)
        }
    }

    fun fetchSafetyData(force: Boolean = false) {
        // Other destinations use this ViewModel for phone readiness only.
        if (!mapVisible || generation != LiveSyncHub.routeSession.value.generation) return
        val token = tokenManager.getAuthToken()
        if (token.isNullOrBlank() || tokenManager.isHospital() || LiveSyncHub.accessRejected) {
            clearRecords("Sign in as a user to load map records.")
            return
        }
        val gate = policy
        val now = SystemClock.elapsedRealtime()
        val fix = LocationService.tracking.value.fix?.takeIf { it.fresh(SystemClock.elapsedRealtimeNanos()) }
        val request = gate.begin(fix, now, force)
        if (request == null) {
            val wait = gate.deferredMs(fix, now)
            if (wait != null && deferred?.isActive != true) {
                deferred = viewModelScope.launch {
                    delay(wait)
                    fetchSafetyData()
                }
            }
            return
        }
        deferred?.cancel()
        _uiState.update { it.copy(isSafetyLoading = true, retryId = if (force) it.retryId + 1 else it.retryId) }
        val session = generation
        val epoch = trackingEpoch
        fun sameAccount() = gate === policy && session == LiveSyncHub.routeSession.value.generation &&
            epoch == LocationService.tracking.value.epoch && !LiveSyncHub.accessRejected &&
            token == tokenManager.getAuthToken() && !tokenManager.isHospital()

        refresh = viewModelScope.launch {
            try {
                val history = if (request.history) async { accidentRepository.getAccidentHistory(token) } else null
                val nearby = request.nearby?.let { point ->
                    async { hospitalRepository.getNearbyHospitals(token, point.latitude, point.longitude) }
                }
                val incidents = history?.await()
                val hospitals = nearby?.await()
                ensureActive()
                if (!sameAccount()) return@launch
                // Only the protected history endpoint can reject the user session.
                // A directory outage must never disable local safety tracking.
                val denied = incidents?.exceptionOrNull() as? HttpException
                if (denied?.code() in listOf(401, 403)) {
                    LiveSyncHub.clear(rejected = true)
                    return@launch
                }
                _uiState.update { old ->
                    old.copy(
                        accidents = incidents?.getOrNull() ?: old.accidents,
                        hospitals = hospitals?.getOrNull() ?: old.hospitals,
                        historyError = when {
                            incidents == null -> old.historyError
                            incidents.isSuccess -> null
                            old.accidents != null -> "Incident refresh failed. Showing saved records."
                            else -> "Incident records unavailable."
                        },
                        nearbyError = when {
                            hospitals == null -> old.nearbyError
                            hospitals.isSuccess -> null
                            old.hospitals != null -> "Hospital refresh failed. Showing saved records."
                            else -> "Nearby hospitals unavailable."
                        }
                    )
                }
            } finally {
                gate.finish()
                if (sameAccount()) {
                    _uiState.update { it.copy(isSafetyLoading = false) }
                    // A first fix or a significant move may have arrived during the request.
                    if (isActive && mapVisible) fetchSafetyData()
                }
            }
        }
    }

    override fun onCleared() {
        context.unregisterReceiver(gpsReceiver)
        super.onCleared()
    }
}
