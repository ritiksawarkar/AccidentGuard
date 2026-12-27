package com.accidentguard.hospital.data

import androidx.lifecycle.ViewModel
import com.accidentguard.hospital.models.AdmissionStatus
import com.accidentguard.hospital.models.AdmissionType
import com.accidentguard.hospital.models.Ambulance
import com.accidentguard.hospital.models.AmbulanceStatus
import com.accidentguard.hospital.models.DispatchRecord
import com.accidentguard.hospital.models.DispatchStep
import com.accidentguard.hospital.models.EmergencyAlert
import com.accidentguard.hospital.models.EmergencySeverity
import com.accidentguard.hospital.models.EmergencyStatus
import com.accidentguard.hospital.models.HospitalNotification
import com.accidentguard.hospital.models.HospitalProfile
import com.accidentguard.hospital.models.NotificationType
import com.accidentguard.hospital.models.PatientAdmission
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

data class HospitalUiState(
    val hospitalProfile: HospitalProfile = HospitalProfile("", false, "", "", "", "", "", "", ""),
    val emergencies: List<EmergencyAlert> = emptyList(),
    val ambulances: List<Ambulance> = emptyList(),
    val dispatches: Map<String, DispatchRecord> = emptyMap(),
    val notifications: List<HospitalNotification> = emptyList(),
    val admissions: List<PatientAdmission> = emptyList()
) {
    val pendingAlertsCount: Int
        get() = emergencies.count { it.status == EmergencyStatus.PENDING }

    val activeDispatchesCount: Int
        get() = dispatches.values.count { it.currentStep != DispatchStep.COMPLETED }

    val availableAmbulancesCount: Int
        get() = ambulances.count { it.status == AmbulanceStatus.AVAILABLE }

    val admittedPatientsCount: Int
        get() = admissions.count { it.admissionStatus == AdmissionStatus.ADMITTED }

    val unreadNotificationsCount: Int
        get() = notifications.count { !it.isRead }
}

class HospitalViewModel : ViewModel() {

    private val _uiState = MutableStateFlow(HospitalUiState())
    val uiState: StateFlow<HospitalUiState> = _uiState.asStateFlow()

    private fun currentTimeString(): String {
        return SimpleDateFormat("hh:mm a", Locale.getDefault()).format(Date())
    }

    private fun currentDateTimeString(): String {
        return SimpleDateFormat("dd MMM yyyy, hh:mm a", Locale.getDefault()).format(Date())
    }

    fun getEmergencyById(id: String): EmergencyAlert? =
        _uiState.value.emergencies.find { it.id == id }

    fun getDispatchForEmergency(emergencyId: String): DispatchRecord? =
        _uiState.value.dispatches[emergencyId]

    fun getLatestActiveDispatch(): DispatchRecord? =
        _uiState.value.dispatches.values.firstOrNull { it.currentStep != DispatchStep.COMPLETED }
            ?: _uiState.value.dispatches.values.firstOrNull()

    fun acceptEmergency(emergencyId: String) {
        // This standalone client has no backend transport.
    }

    fun rejectEmergency(emergencyId: String, reason: String, remarks: String) {
        // This standalone client has no backend transport.
    }

    fun dispatchAmbulance(emergencyId: String, ambulanceId: String) {
        // This standalone client has no backend transport.
    }

    fun updateDispatchStep(emergencyId: String, nextStep: DispatchStep) {
        // This standalone client has no backend transport.
    }

    fun addAmbulance(
        registrationNumber: String,
        vehicleType: String,
        driverName: String,
        driverPhone: String,
        initialStatus: AmbulanceStatus
    ) {
        // This standalone client has no backend transport.
    }

    fun updateAmbulanceStatus(ambulanceId: String, newStatus: AmbulanceStatus) {
        // This standalone client has no backend transport.
    }

    fun admitPatient(
        emergencyId: String,
        patientName: String,
        age: Int,
        gender: String,
        injuryInfo: String,
        admissionDateTime: String,
        admissionType: AdmissionType,
        admissionStatus: AdmissionStatus,
        notes: String
    ) {
        // This standalone client has no backend transport.
    }

    fun toggleAdmissionStatus(patientId: String) {
        // This standalone client has no backend transport.
    }

    fun markNotificationRead(notificationId: String) {
        _uiState.update { state ->
            val updated = state.notifications.map { notif ->
                if (notif.id == notificationId) notif.copy(isRead = true) else notif
            }
            state.copy(notifications = updated)
        }
    }

    fun markAllNotificationsRead() {
        _uiState.update { state ->
            state.copy(notifications = state.notifications.map { it.copy(isRead = true) })
        }
    }

    fun updateHospitalProfile(updatedProfile: HospitalProfile) {
        // This standalone client has no backend transport.
    }
}
