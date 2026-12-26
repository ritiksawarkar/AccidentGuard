package com.accidentguard.hospitalmodule.data

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.accidentguard.data.local.TokenManager
import com.accidentguard.data.model.HospitalStats
import com.accidentguard.data.repository.HospitalRepository
import com.accidentguard.data.sync.LiveSyncHub
import com.accidentguard.data.sync.SyncedEmergency
import com.accidentguard.hospitalmodule.models.AdmissionPriority
import com.accidentguard.hospitalmodule.models.AdmissionStatus
import com.accidentguard.hospitalmodule.models.Ambulance
import com.accidentguard.hospitalmodule.models.AmbulanceStatus
import com.accidentguard.hospitalmodule.models.DispatchRecord
import com.accidentguard.hospitalmodule.models.DispatchStep
import com.accidentguard.hospitalmodule.models.EmergencyAlert
import com.accidentguard.hospitalmodule.models.EmergencySeverity
import com.accidentguard.hospitalmodule.models.EmergencyStatus
import com.accidentguard.hospitalmodule.models.HospitalActivityEvent
import com.accidentguard.hospitalmodule.models.HospitalNotification
import com.accidentguard.hospitalmodule.models.HospitalProfile
import com.accidentguard.hospitalmodule.models.NotificationType
import com.accidentguard.hospitalmodule.models.PatientAdmission
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

data class HospitalUiState(
    val hospitalProfile: HospitalProfile = HospitalProfile(
        name = "",
        isActive = false,
        email = "",
        phone = "",
        address = "",
        city = "",
        latitude = "",
        longitude = ""
    ),
    val emergencies: List<EmergencyAlert> = emptyList(),
    val ambulances: List<Ambulance> = emptyList(),
    val dispatches: Map<String, DispatchRecord> = emptyMap(),
    val notifications: List<HospitalNotification> = emptyList(),
    val activities: List<HospitalActivityEvent> = emptyList(),
    val admissions: List<PatientAdmission> = emptyList(),
    val backendStats: HospitalStats? = null,
    val isInitialLoading: Boolean = true,
    val isRefreshing: Boolean = false,
    val isActionLoading: Boolean = false,
    val lastErrorMessage: String? = null,
    val lastSyncTimeLabel: String = "Syncing..."
) {
    val totalEmergencyCases: Int
        get() = maxOf(backendStats?.totalEmergencies ?: 0, emergencies.size)

    val activeEmergenciesCount: Int
        get() = emergencies.count {
            it.status == EmergencyStatus.PENDING ||
                it.status == EmergencyStatus.ACCEPTED ||
                it.status == EmergencyStatus.DISPATCHED
        }

    val pendingAlertsCount: Int
        get() = emergencies.count { it.status == EmergencyStatus.PENDING }

    val activeDispatchesCount: Int
        get() = maxOf(
            backendStats?.activeDispatches ?: 0,
            emergencies.count { it.status == EmergencyStatus.DISPATCHED }
        )

    val availableAmbulancesCount: String
        get() = (backendStats?.availableAmbulances ?: hospitalProfile.availableAmbulances)?.toString() ?: "Unavailable"

    val totalAmbulancesCount: String
        get() = (backendStats?.totalAmbulances ?: hospitalProfile.totalAmbulances)?.toString() ?: "Unavailable"

    val admittedPatientsCount: Int
        get() = maxOf(
            backendStats?.admittedPatients ?: 0,
            admissions.count { it.admissionStatus == AdmissionStatus.ADMITTED }
        )

    val pendingAdmissionsCount: Int
        get() = emergencies.count {
            it.status == EmergencyStatus.PENDING ||
                it.status == EmergencyStatus.ACCEPTED ||
                it.status == EmergencyStatus.DISPATCHED
        }

    val criticalCasesCount: Int
        get() = emergencies.count {
            it.severity == EmergencySeverity.CRITICAL || it.severity == EmergencySeverity.HIGH
        }

    val unreadNotificationsCount: Int
        get() = notifications.count { !it.isRead }
}

class HospitalViewModel(application: Application) : AndroidViewModel(application) {

    private val tokenManager = TokenManager(application)
    private val repo = HospitalRepository()
    private val seenAlertIds = mutableSetOf<String>()

    private val _uiState = MutableStateFlow(HospitalUiState())
    val uiState: StateFlow<HospitalUiState> = _uiState.asStateFlow()

    init {
        hydrateInitialProfileAndFleet()
        observeLiveSyncHub()
        startBackendAutoSync()
    }

    private fun hydrateInitialProfileAndFleet() {
        val initialProfile = HospitalProfile(
            name = tokenManager.getUserName(),
            isActive = false,
            email = tokenManager.getUserEmail(),
            phone = tokenManager.getUserPhone(),
            address = tokenManager.getHospitalAddress(),
            city = tokenManager.getHospitalCity(),
            latitude = "",
            longitude = "",
            totalAmbulances = null,
            availableAmbulances = null
        )

        _uiState.update {
            it.copy(
                hospitalProfile = initialProfile,
                ambulances = emptyList(),
                lastSyncTimeLabel = "Cached profile; syncing"
            )
        }
    }

    private fun observeLiveSyncHub() {
        viewModelScope.launch {
            LiveSyncHub.syncedEmergencies.collect { syncedList ->
                mergeSyncedEmergencies(syncedList)
            }
        }
    }

    private fun startBackendAutoSync() {
        viewModelScope.launch {
            while (isActive) {
                fetchBackendSnapshot(userInitiated = false)
                delay(4000)
            }
        }
    }

    fun refreshDashboard(userInitiated: Boolean = true) {
        viewModelScope.launch {
            fetchBackendSnapshot(userInitiated = userInitiated)
        }
    }

    fun clearError() {
        _uiState.update { it.copy(lastErrorMessage = null) }
    }

    private suspend fun fetchBackendSnapshot(userInitiated: Boolean) {
        val token = tokenManager.getAuthToken()
        if (token.isNullOrBlank() || !tokenManager.isHospital()) {
            _uiState.update {
                it.copy(
                    isInitialLoading = false,
                    isRefreshing = false,
                    lastSyncTimeLabel = currentTimeString()
                )
            }
            return
        }

        if (userInitiated) {
            _uiState.update { it.copy(isRefreshing = true, lastErrorMessage = null) }
        }

        val sequence = LiveSyncHub.beginPoll()
        val profileResult = repo.getHospitalProfile(token)
        if (token != tokenManager.getAuthToken()) return
        val error = profileResult.exceptionOrNull()
        if (error is retrofit2.HttpException && error.code() in listOf(401, 403)) {
            LiveSyncHub.acceptPoll(sequence, error)
            _uiState.update { it.copy(isRefreshing = false, isInitialLoading = false) }
            return
        }
        val statsResult = repo.getStats(token)
        val alertsResult = repo.getAlerts(token)
        if (token != tokenManager.getAuthToken() ||
            !LiveSyncHub.acceptPoll(sequence, alertsResult.exceptionOrNull() ?: error)) return
        profileResult.onSuccess { hosp ->
            val updatedProfile = HospitalProfile(
                id = hosp.id,
                name = hosp.name,
                isActive = hosp.isActive,
                email = hosp.email,
                phone = hosp.phoneNumber,
                address = hosp.address,
                city = hosp.city ?: "Unavailable",
                latitude = hosp.latitude?.toString().orEmpty(),
                longitude = hosp.longitude?.toString().orEmpty(),
                totalAmbulances = hosp.totalAmbulances,
                availableAmbulances = hosp.availableAmbulances
            )
            tokenManager.saveHospitalFleet(hosp.totalAmbulances, hosp.availableAmbulances)
            _uiState.update { state ->
                state.copy(
                    hospitalProfile = updatedProfile,
                    ambulances = emptyList()
                )
            }
        }

        statsResult.onSuccess { stats ->
            tokenManager.saveHospitalFleet(stats.totalAmbulances, stats.availableAmbulances)
            _uiState.update { it.copy(backendStats = stats) }
        }

        alertsResult.onSuccess { backendAlerts ->
            val profile = _uiState.value.hospitalProfile
            if (token != tokenManager.getAuthToken()) return
            run {
                LiveSyncHub.syncFromBackendHospitalAlerts(
                    alerts = backendAlerts,
                    hospitalName = profile.name,
                    hospitalLat = profile.latitude.toDoubleOrNull(),
                    hospitalLon = profile.longitude.toDoubleOrNull()
                )
            }

            _uiState.update {
                it.copy(
                    isInitialLoading = false,
                    isRefreshing = false,
                    lastErrorMessage = null,
                    lastSyncTimeLabel = "Live • ${currentTimeString()}"
                )
            }
        }.onFailure { err ->
            _uiState.update {
                it.copy(
                    isInitialLoading = false,
                    isRefreshing = false,
                    lastErrorMessage = if (userInitiated) err.message ?: "Unable to reach hospital server" else it.lastErrorMessage,
                    lastSyncTimeLabel = "Offline / Cached"
                )
            }
        }
    }

    private fun mergeSyncedEmergencies(syncedList: List<SyncedEmergency>) {
        _uiState.update { state ->
            val existingById = state.emergencies.associateBy { it.id }
            val hospLat = state.hospitalProfile.latitude.toDoubleOrNull()
            val hospLon = state.hospitalProfile.longitude.toDoubleOrNull()
            val newNotifications = mutableListOf<HospitalNotification>()
            val dispatchesMap = mutableMapOf<String, DispatchRecord>()
            val admissionsList = mutableListOf<PatientAdmission>()
            val activityList = mutableListOf<HospitalActivityEvent>()

            val mergedEmergencies = syncedList.map { synced ->
                val existing = existingById[synced.emergencyId]
                val statusEnum = when (synced.hospitalStatus.uppercase()) {
                    "PENDING" -> EmergencyStatus.PENDING
                    "ACCEPTED" -> EmergencyStatus.ACCEPTED
                    "DISPATCHED", "ON_THE_WAY", "ARRIVED_AT_SCENE", "ARRIVED_AT_HOSPITAL" -> EmergencyStatus.DISPATCHED
                    "ADMITTED", "DISCHARGED" -> EmergencyStatus.ADMITTED
                    "REJECTED" -> EmergencyStatus.REJECTED
                    "CANCELLED" -> EmergencyStatus.CANCELLED
                    "ASSIGNED_ELSEWHERE" -> EmergencyStatus.ASSIGNED_ELSEWHERE
                    "COMPLETED" -> EmergencyStatus.COMPLETED
                    else -> existing?.status ?: EmergencyStatus.PENDING
                }

                val severity = when {
                    synced.impactG == null -> EmergencySeverity.UNKNOWN
                    synced.impactG >= 8.0f -> EmergencySeverity.CRITICAL
                    synced.impactG >= 5.0f -> EmergencySeverity.HIGH
                    synced.impactG >= 2.5f -> EmergencySeverity.MEDIUM
                    else -> EmergencySeverity.LOW
                }

                val hasCoords = synced.latitude != null && synced.longitude != null
                val dist = if (hasCoords && hospLat != null && hospLon != null) {
                    LiveSyncHub.calculateDistanceKm(synced.latitude!!, synced.longitude!!, hospLat, hospLon)
                } else {
                    null
                }
                val eta = synced.etaMinutes

                val alert = EmergencyAlert(
                    routeProfile = synced.routeProfile,
                    id = synced.emergencyId,
                    dateTime = synced.dateTime.ifBlank { "Unavailable" },
                    location = synced.locationText,
                    landmark = listOfNotNull(synced.vehicleName, synced.vehicleNumber).joinToString(" ").ifBlank { "Vehicle unavailable" },
                    description = "Impact: ${synced.impactG?.let { "${it}G" } ?: "Unavailable"} • Victim: ${synced.victimName ?: "Unavailable"}",
                    victimsCount = null,
                    vehiclesCount = null,
                    severity = severity,
                    status = statusEnum,
                    timeAgo = existing?.timeAgo ?: synced.dateTime.substringAfter(",").trim().ifBlank { "Live" },
                    latitude = synced.latitude,
                    longitude = synced.longitude,
                    distanceKm = dist,
                    etaMinutes = eta,
                    impactG = synced.impactG?.toDouble(),
                    rejectionReason = synced.rejectionReason ?: existing?.rejectionReason,
                    rejectionRemarks = synced.rejectionRemarks ?: existing?.rejectionRemarks,
                    assignedAmbulanceId = existing?.assignedAmbulanceId,
                    assignedAmbulanceNumber = synced.ambulanceNumber ?: existing?.assignedAmbulanceNumber,
                    assignedDriverName = synced.driverName ?: existing?.assignedDriverName,
                    assignedDriverPhone = synced.driverPhone ?: existing?.assignedDriverPhone,
                    notes = synced.admissionNotes ?: existing?.notes,
                    createdAt = synced.dateTime,
                    dispatchedAt = synced.dispatchedAt,
                    admittedAt = synced.admittedAt,
                    backendAlertId = synced.backendAlertId ?: existing?.backendAlertId,
                    backendAccidentId = synced.backendAccidentId ?: existing?.backendAccidentId,
                    victimName = synced.victimName,
                    victimPhone = synced.victimPhone,
                    vehicleName = synced.vehicleName,
                    vehicleNumber = synced.vehicleNumber
                )

                if (existing == null && statusEnum != EmergencyStatus.CANCELLED && statusEnum != EmergencyStatus.ASSIGNED_ELSEWHERE && seenAlertIds.add(synced.emergencyId)) {
                    val notifType = when (statusEnum) {
                        EmergencyStatus.ADMITTED -> NotificationType.PATIENT_ADMITTED
                        EmergencyStatus.DISPATCHED -> NotificationType.AMBULANCE_DISPATCHED
                        EmergencyStatus.ACCEPTED -> NotificationType.EMERGENCY_ACCEPTED
                        else -> NotificationType.NEW_EMERGENCY
                    }
                    newNotifications.add(
                        HospitalNotification(
                            id = "NOTIF-${synced.emergencyId}-${System.currentTimeMillis()}",
                            type = notifType,
                            title = when (statusEnum) {
                                EmergencyStatus.PENDING -> "New Emergency Alert"
                                EmergencyStatus.DISPATCHED -> "Ambulance Dispatched"
                                EmergencyStatus.ADMITTED -> "Patient Admitted"
                                else -> "Emergency Update"
                            },
                            subtitle = "${synced.emergencyId} • ${synced.victimName} (${severity.label})",
                            timestamp = synced.admittedAt ?: synced.dispatchedAt ?: synced.dateTime.ifBlank { "Unavailable" },
                            isRead = statusEnum != EmergencyStatus.PENDING,
                            targetEmergencyId = synced.emergencyId
                        )
                    )
                }

                // Sync Dispatch record
                if (!synced.ambulanceNumber.isNullOrBlank() &&
                    (statusEnum == EmergencyStatus.DISPATCHED || statusEnum == EmergencyStatus.ADMITTED || statusEnum == EmergencyStatus.COMPLETED)
                ) {
                    val prevDispatch = dispatchesMap[synced.emergencyId]
                    val mappedStep = when (synced.hospitalStatus.uppercase()) {
                        "ARRIVED_AT_SCENE" -> DispatchStep.ARRIVED
                        "ARRIVED_AT_HOSPITAL", "ADMITTED" -> DispatchStep.ADMITTED
                        "COMPLETED" -> DispatchStep.COMPLETED
                        else -> prevDispatch?.currentStep ?: DispatchStep.DISPATCHED
                    }
                    dispatchesMap[synced.emergencyId] = DispatchRecord(
                        routeProfile = synced.routeProfile,
                        emergencyId = synced.emergencyId,
                        backendAlertId = alert.backendAlertId,
                        ambulanceId = prevDispatch?.ambulanceId,
                        ambulanceReg = synced.ambulanceNumber,
                        driverName = synced.driverName,
                        driverPhone = synced.driverPhone,
                        currentStep = mappedStep,
                        stepTimestamps = buildMap {
                            put(DispatchStep.REPORTED, alert.dateTime)
                            synced.dispatchedAt?.let { put(DispatchStep.DISPATCHED, it) }
                            synced.admittedAt?.let { put(DispatchStep.ADMITTED, it) }
                        },
                        etaMinutes = synced.etaMinutes,
                        distanceKm = dist,
                        accidentLat = synced.latitude,
                        accidentLon = synced.longitude,
                        lastUpdatedLabel = currentTimeString()
                    )
                }

                // Sync Admission record from backend ADMITTED alerts
                if (statusEnum == EmergencyStatus.ADMITTED &&
                    admissionsList.none { it.emergencyId == synced.emergencyId }
                ) {
                    admissionsList.add(
                        0,
                        PatientAdmission(
                            id = "ADM-${synced.emergencyId}",
                            backendAlertId = synced.backendAlertId,
                            emergencyId = synced.emergencyId,
                            patientName = synced.victimName ?: "Unavailable",
                            contactPhone = synced.victimPhone ?: "",
                            contactEmail = "",
                            vehicleInfo = listOfNotNull(synced.vehicleName, synced.vehicleNumber).joinToString(" ").ifBlank { "Unavailable" },
                            injuryDescription = "Unavailable",
                            medicalCondition = "Unavailable",
                            admissionPriority = AdmissionPriority.UNKNOWN,
                            admissionDateTime = synced.admittedAt ?: "Unavailable",
                            admissionStatus = if (synced.hospitalStatus.equals("DISCHARGED", true)) {
                                AdmissionStatus.DISCHARGED
                            } else {
                                AdmissionStatus.ADMITTED
                            },
                            notes = synced.admissionNotes ?: "Unavailable"
                        )
                    )
                }

                // Recent activity event
                activityList.add(
                    HospitalActivityEvent(
                        id = "ACT-${synced.emergencyId}",
                        title = when (statusEnum) {
                            EmergencyStatus.PENDING -> "Emergency received • ${synced.emergencyId}"
                            EmergencyStatus.ACCEPTED -> "Emergency accepted • ${synced.emergencyId}"
                            EmergencyStatus.DISPATCHED -> "Ambulance ${synced.ambulanceNumber ?: ""} dispatched"
                            EmergencyStatus.ADMITTED -> "Patient ${synced.victimName} admitted"
                            EmergencyStatus.COMPLETED -> "Emergency ${synced.emergencyId} completed"
                            EmergencyStatus.CANCELLED, EmergencyStatus.ASSIGNED_ELSEWHERE -> statusEnum.label
                            EmergencyStatus.REJECTED -> "Emergency ${synced.emergencyId} rejected"
                        },
                        subtitle = "${synced.victimName} • ${synced.locationText}",
                        timestamp = synced.admittedAt ?: synced.dispatchedAt ?: synced.dateTime.ifBlank { "Unavailable" },
                        type = when (statusEnum) {
                            EmergencyStatus.ADMITTED -> NotificationType.PATIENT_ADMITTED
                            EmergencyStatus.DISPATCHED -> NotificationType.AMBULANCE_DISPATCHED
                            EmergencyStatus.ACCEPTED -> NotificationType.EMERGENCY_ACCEPTED
                            else -> NotificationType.NEW_EMERGENCY
                        },
                        emergencyId = synced.emergencyId
                    )
                )

                alert
            }

            state.copy(
                emergencies = mergedEmergencies,
                ambulances = emptyList(),
                dispatches = dispatchesMap,
                admissions = admissionsList,
                notifications = newNotifications + state.notifications.filter { n -> mergedEmergencies.any { it.id == n.targetEmergencyId } },
                activities = activityList.take(10),
                isInitialLoading = false
            )
        }
    }

    fun getLatestActiveDispatch(): DispatchRecord? =
        _uiState.value.dispatches.values.firstOrNull { it.currentStep != DispatchStep.COMPLETED }


    fun acceptEmergency(emergencyId: String) {
        _uiState.update { it.copy(lastErrorMessage = "Emergency acceptance is not supported by the backend yet.") }
    }

    fun rejectEmergency(emergencyId: String, reason: String, remarks: String) {
        _uiState.update { it.copy(lastErrorMessage = "Emergency rejection is not supported by the backend yet.") }
    }

    fun dispatchAmbulance(
        emergencyId: String, registration: String, driver: String, phone: String,
        eta: Int?, notes: String, onResult: (Result<String>) -> Unit
    ) {
        val token = tokenManager.getAuthToken()
        val id = _uiState.value.emergencies.find { it.id == emergencyId }?.backendAlertId
        if (id == null || token.isNullOrBlank() || !tokenManager.isHospital()) {
            onResult(Result.failure(Exception("Hospital login and a confirmed alert are required")))
            return
        }
        if (_uiState.value.isActionLoading) return
        _uiState.update { it.copy(isActionLoading = true) }
        viewModelScope.launch {
            val result = repo.dispatchAmbulance(token, id, registration, driver, phone, eta, notes.ifBlank { null })
                .mapCatching {
                    check(it.id == id && it.status == "DISPATCHED") { "Dispatch unconfirmed" }
                    "Dispatch recorded"
                }
            _uiState.update { it.copy(isActionLoading = false) }
            if (result.isSuccess) fetchBackendSnapshot(false)
            onResult(result)
        }
    }

    fun updateDispatchStep(emergencyId: String, nextStep: DispatchStep) {
        _uiState.update { it.copy(lastErrorMessage = "Dispatch progress updates are not supported by the backend yet.") }
    }

    fun addAmbulance(
        registrationNumber: String,
        vehicleType: String,
        driverName: String,
        driverPhone: String,
        initialStatus: AmbulanceStatus,
        onResult: (Result<String>) -> Unit
    ) {
        onResult(Result.failure(Exception("Individual ambulance records are not supported by the backend yet.")))
    }

    fun updateAmbulanceStatus(
        ambulanceId: String,
        newStatus: AmbulanceStatus,
        onResult: (Result<String>) -> Unit = {}
    ) {
        onResult(Result.failure(Exception("Per-ambulance status updates are not supported by the backend yet.")))
    }

    fun admitPatient(
        emergencyId: String,
        patientName: String,
        contactPhone: String,
        contactEmail: String,
        vehicleInfo: String,
        injuryDescription: String,
        medicalCondition: String,
        admissionPriority: AdmissionPriority,
        admissionDateTime: String,
        notes: String,
        onResult: (Result<String>) -> Unit
    ) {
        val token = tokenManager.getAuthToken()
        val id = _uiState.value.emergencies.find { it.id == emergencyId }?.backendAlertId
        if (id == null || token.isNullOrBlank() || !tokenManager.isHospital()) {
            onResult(Result.failure(Exception("A confirmed hospital alert is required")))
            return
        }
        if (_uiState.value.isActionLoading) return
        _uiState.update { it.copy(isActionLoading = true) }
        viewModelScope.launch {
            // The existing API stores a single notes field and records admission time on the server.
            val details = listOf(patientName, contactPhone, contactEmail, vehicleInfo,
                injuryDescription, medicalCondition, admissionPriority.label, admissionDateTime, notes)
                .filter { it.isNotBlank() }.joinToString("\n")
            val result = repo.admitPatient(token, id, details).mapCatching {
                check(it.id == id && it.status == "ADMITTED") { "Admission unconfirmed" }
                "Admission recorded"
            }
            _uiState.update { it.copy(isActionLoading = false) }
            if (result.isSuccess) fetchBackendSnapshot(false)
            onResult(result)
        }
    }

    fun toggleAdmissionStatus(patientId: String) {
        _uiState.update { it.copy(lastErrorMessage = "Patient discharge status is not supported by the backend yet.") }
    }

    fun markNotificationRead(notificationId: String) {
        _uiState.update { state ->
            state.copy(notifications = state.notifications.map { if (it.id == notificationId) it.copy(isRead = true) else it })
        }
    }

    fun markAllNotificationsRead() {
        _uiState.update { state -> state.copy(notifications = state.notifications.map { it.copy(isRead = true) }) }
    }

    fun updateHospitalProfile(updatedProfile: HospitalProfile) {
        _uiState.update { it.copy(lastErrorMessage = "Hospital profile updates are not supported by the backend yet.") }
    }

    fun toggleHospitalOnlineStatus() {
        _uiState.update { it.copy(lastErrorMessage = "Hospital availability updates are not supported by the backend yet.") }
    }

    private fun currentTimeString(): String =
        SimpleDateFormat("hh:mm a", Locale.getDefault()).format(Date())

    private fun currentDateTimeString(): String =
        SimpleDateFormat("dd MMM yyyy, hh:mm a", Locale.getDefault()).format(Date())

}
