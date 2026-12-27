package com.accidentguard.data.sync

import com.accidentguard.data.model.Accident
import com.accidentguard.data.model.EmergencyAlert
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.sin
import kotlin.math.sqrt
import kotlin.math.roundToInt

data class SyncedEmergency(
    val emergencyId: String,
    val routeProfile: String? = null,
    val backendAlertId: Long? = null,
    val backendAccidentId: Long? = null,
    val victimName: String? = null,
    val victimPhone: String? = null,
    val vehicleName: String? = null,
    val vehicleNumber: String? = null,
    val latitude: Double? = null,
    val longitude: Double? = null,
    val impactG: Float? = null,
    val locationText: String = "GPS location unavailable",
    val dateTime: String = "",
    val hospitalStatus: String = "PENDING",
    val hospitalName: String? = null,
    val hospitalId: Long? = null,
    val hospitalLat: Double? = null,
    val hospitalLon: Double? = null,
    val ambulanceNumber: String? = null,
    val driverName: String? = null,
    val driverPhone: String? = null,
    val etaMinutes: Int? = null,
    val distanceKm: Double? = null,
    val rejectionReason: String? = null,
    val rejectionRemarks: String? = null,
    val callSessionId: Int? = null,
    val dispatchedAt: String? = null,
    val admittedAt: String? = null,
    val admissionNotes: String? = null,
    val updatedAtMillis: Long = System.currentTimeMillis()
)

data class RouteSession(val generation: Long = 0, val offline: Boolean = false)

object LiveSyncHub {
    private val _routeSession = MutableStateFlow(RouteSession())
    val routeSession = _routeSession.asStateFlow()
    private var issued = 0L
    private var applied = 0L
    var accessRejected = false
        private set

    // History/alert polls can overlap on different back-stack entries. Never
    // apply an older snapshot after a newer response or a session transition.
    fun beginPoll() = ++issued

    fun acceptPoll(sequence: Long, error: Throwable?): Boolean {
        if (sequence <= applied) return false
        applied = sequence
        if (error is retrofit2.HttpException && error.code() in listOf(401, 403)) {
            clear(rejected = true)
            return false
        }
        _routeSession.update { it.copy(offline = error != null) }
        return true
    }

    private val _userLocation = MutableStateFlow<Pair<Double, Double>?>(null)
    val userLocation: StateFlow<Pair<Double, Double>?> = _userLocation.asStateFlow()

    private val _syncedEmergencies = MutableStateFlow<List<SyncedEmergency>>(emptyList())
    val syncedEmergencies: StateFlow<List<SyncedEmergency>> = _syncedEmergencies.asStateFlow()

    private val _lastSyncTimestamp = MutableStateFlow<Long>(0L)
    val lastSyncTimestamp: StateFlow<Long> = _lastSyncTimestamp.asStateFlow()

    private var fixTime = 0L

    fun clearLocation() {
        _userLocation.value = null
        fixTime = 0L
    }

    fun clear(rejected: Boolean = false) {
        accessRejected = rejected
        applied = ++issued
        clearLocation()
        _syncedEmergencies.value = emptyList()
        _lastSyncTimestamp.value = 0L
        _routeSession.update { RouteSession(it.generation + 1) }
    }

    fun freshPhoneFix() = _userLocation.value?.takeIf {
        android.os.SystemClock.elapsedRealtime() - fixTime in 0L..15000L
    }

    fun updateUserLocation(latitude: Double, longitude: Double, measuredAt: Long) {
        fixTime = measuredAt
        if (latitude in -90.0..90.0 && longitude in -180.0..180.0) {
            _userLocation.value = latitude to longitude
        }
    }

    fun reportUserEmergency(
        emergencyId: String,
        dateTime: String,
        backendAccidentId: Long? = null,
        victimName: String,
        victimPhone: String,
        vehicleName: String,
        vehicleNumber: String,
        latitude: Double?,
        longitude: Double?,
        impactG: Float?,
        status: String = "PENDING"
    ) {
        val locText = if (latitude != null && longitude != null) {
            String.format(Locale.US, "GPS %.4f, %.4f", latitude, longitude)
        } else {
            "GPS location unavailable"
        }

        _syncedEmergencies.update { current ->
            val existingIdx = current.indexOfFirst {
                it.emergencyId == emergencyId ||
                    (backendAccidentId != null && it.backendAccidentId == backendAccidentId)
            }
            val entry = SyncedEmergency(
                emergencyId = emergencyId,
                backendAccidentId = backendAccidentId,
                victimName = victimName.ifBlank { null },
                victimPhone = victimPhone.ifBlank { null },
                vehicleName = vehicleName.ifBlank { null },
                vehicleNumber = vehicleNumber.ifBlank { null },
                latitude = latitude,
                longitude = longitude,
                impactG = impactG,
                locationText = locText,
                dateTime = dateTime,
                hospitalStatus = status,
                distanceKm = null,
                etaMinutes = null
            )
            if (existingIdx >= 0) {
                current.toMutableList().apply { this[existingIdx] = entry }
            } else {
                listOf(entry) + current
            }
        }
        _lastSyncTimestamp.value = System.currentTimeMillis()
    }

    fun cancelUserEmergency(emergencyId: String? = null, backendAccidentId: Long? = null) {
        _syncedEmergencies.update { list ->
            list.map { item ->
                val matches = (emergencyId != null && item.emergencyId == emergencyId) ||
                    (backendAccidentId != null && item.backendAccidentId == backendAccidentId)
                if (matches) {
                    item.copy(
                        hospitalStatus = "CANCELLED",
                        updatedAtMillis = System.currentTimeMillis()
                    )
                } else {
                    item
                }
            }
        }
        _lastSyncTimestamp.value = System.currentTimeMillis()
    }

    fun syncFromBackendHospitalAlerts(
        alerts: List<EmergencyAlert>,
        hospitalName: String,
        hospitalLat: Double?,
        hospitalLon: Double?
    ) {
        _syncedEmergencies.update { current ->
            val map = linkedMapOf<String, SyncedEmergency>()
            alerts.forEach { alert ->
                val id = alert.accidentId.toString()
                val dist = if (alert.latitude != null && alert.longitude != null && hospitalLat != null && hospitalLon != null) {
                    calculateDistanceKm(alert.latitude, alert.longitude, hospitalLat, hospitalLon)
                } else null
                map[id] = SyncedEmergency(
                    emergencyId = id,
                    backendAlertId = alert.id,
                    backendAccidentId = alert.accidentId,
                    routeProfile = alert.routeProfile,
                    victimName = alert.victim.userName,
                    victimPhone = alert.victim.userPhone,
                    vehicleName = alert.victim.vehicleName,
                    vehicleNumber = alert.victim.vehicleNumber,
                    latitude = alert.latitude,
                    longitude = alert.longitude,
                    impactG = alert.impactG?.toFloat(),
                    locationText = if (alert.latitude != null && alert.longitude != null) String.format(Locale.US, "GPS %.4f, %.4f", alert.latitude, alert.longitude) else "GPS location unavailable",
                    dateTime = "${alert.dateStr}, ${alert.timeStr}",
                    hospitalStatus = alert.status.uppercase(),
                    hospitalName = hospitalName,
                    hospitalLat = hospitalLat,
                    hospitalLon = hospitalLon,
                    ambulanceNumber = alert.ambulanceNumber,
                    driverName = alert.driverName,
                    driverPhone = alert.driverPhone,
                    etaMinutes = alert.etaMinutes,
                    distanceKm = dist,
                    dispatchedAt = alert.dispatchedAt,
                    admittedAt = alert.admittedAt,
                    admissionNotes = alert.notes,
                    updatedAtMillis = System.currentTimeMillis()
                )
            }
            map.values.sortedByDescending { it.updatedAtMillis }
        }
        _lastSyncTimestamp.value = System.currentTimeMillis()
    }

    fun syncFromBackendUserAccidents(accidents: List<Accident>) {
        _syncedEmergencies.value = accidents.map { acc ->
            val status = when {
                acc.status == "patient_admitted" -> "ADMITTED"
                acc.status.startsWith("ambulance_dispatched") -> "DISPATCHED"
                acc.status == "cancelled" -> "CANCELLED"
                acc.status == "emergency_sent" -> "PENDING"
                else -> acc.status.uppercase()
            }
            SyncedEmergency(
                emergencyId = acc.id.toString(), backendAccidentId = acc.id,
                routeProfile = acc.routeProfile,
                latitude = acc.latitude, longitude = acc.longitude, impactG = acc.impactG,
                locationText = if (acc.latitude != null && acc.longitude != null)
                    String.format(Locale.US, "%.4f, %.4f", acc.latitude, acc.longitude)
                    else "GPS unavailable",
                dateTime = "${acc.dateStr}, ${acc.timeStr}",
                hospitalStatus = status, hospitalName = acc.hospitalName,
                hospitalId = acc.hospitalId, hospitalLat = acc.hospitalLat, hospitalLon = acc.hospitalLon,
                ambulanceNumber = acc.ambulanceNumber, driverName = acc.driverName,
                driverPhone = acc.driverPhone, etaMinutes = acc.etaMinutes,
                callSessionId = acc.callSessionId, dispatchedAt = acc.dispatchedAt, admittedAt = acc.admittedAt
            )
        }
        _lastSyncTimestamp.value = System.currentTimeMillis()
    }

    fun calculateDistanceKm(lat1: Double, lon1: Double, lat2: Double, lon2: Double): Double {
        val earthRadiusKm = 6371.0
        val dLat = Math.toRadians(lat2 - lat1)
        val dLon = Math.toRadians(lon2 - lon1)
        val a = sin(dLat / 2) * sin(dLat / 2) +
            cos(Math.toRadians(lat1)) * cos(Math.toRadians(lat2)) *
            sin(dLon / 2) * sin(dLon / 2)
        val c = 2 * atan2(sqrt(a), sqrt(1 - a))
        return ((earthRadiusKm * c) * 10.0).roundToInt() / 10.0
    }

}
