package com.accidentguard.viewmodel

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.accidentguard.data.local.TokenManager
import com.accidentguard.data.model.AccidentCreateRequest
import com.accidentguard.data.repository.AccidentRepository
import com.accidentguard.data.repository.CallRepository
import com.accidentguard.data.repository.VehicleRepository
import com.accidentguard.data.service.CallService
import com.accidentguard.data.sync.LiveSyncHub
import com.accidentguard.ui.notification.NotificationHelper
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch

data class CrashAlertState(
    val vehicles: List<com.accidentguard.data.model.Vehicle> = emptyList(),
    val selectedId: Long? = null,
    val loadingVehicles: Boolean = true,
    val isCancelling: Boolean = false,
    val isCrashDetected: Boolean = false,
    val vehicleName: String = "Vehicle",
    val crashTime: String = "Just now",
    val locationStr: String = "Phone GPS unavailable",
    val impactG: Float? = null,
    val alertStatusMessage: String = "System monitoring vehicle",
    val isCancelled: Boolean = false,
    val isSending: Boolean = false,
    val isSent: Boolean = false,
    val errorMessage: String? = null,
    val reportedAccidentId: Long? = null,
    val activeCallSessionId: Int? = null,
    val livekitToken: String? = null,
    val livekitUrl: String? = null
)

class CrashViewModel(application: Application) : AndroidViewModel(application) {
    private val tokenManager = TokenManager(application)
    private val vehicleRepo = VehicleRepository()
    private val accidentRepo = AccidentRepository()
    private val callRepo = CallRepository(com.accidentguard.data.api.RetrofitClient.apiService)
    private val notificationHelper = NotificationHelper(application)
    private val _uiState = MutableStateFlow(CrashAlertState())
    val uiState: StateFlow<CrashAlertState> = _uiState

    private var pendingRequest: AccidentCreateRequest? = null

    init { loadVehicles() }

    fun loadVehicles() {
        val token = tokenManager.getAuthToken() ?: ""
        _uiState.value = _uiState.value.copy(loadingVehicles = true, errorMessage = null)
        viewModelScope.launch {
            val result = vehicleRepo.getVehicles(token)
            val vehicles = result.getOrNull().orEmpty()
            _uiState.value = _uiState.value.copy(
                vehicles = vehicles, loadingVehicles = false,
                errorMessage = when {
                    result.isFailure -> "Unable to load registered vehicles. Retry."
                    vehicles.isEmpty() -> "Register a vehicle before sending SOS."
                    else -> null
                }
            )
        }
    }

    fun selectVehicle(id: Long) {
        if (pendingRequest == null && !_uiState.value.isSending)
            _uiState.value = _uiState.value.copy(selectedId = id, isCancelled = false)
    }

    fun sendImmediateEmergencyAlert() {
        if (_uiState.value.selectedId == null) return
        if (_uiState.value.isSending || _uiState.value.isSent) return
        _uiState.value = _uiState.value.copy(
            isCrashDetected = true,
            isCancelled = false,
            alertStatusMessage = "Sending user-initiated emergency alert..."
        )
        viewModelScope.launch {
            dispatchEmergencyReport()
        }
    }

    private suspend fun dispatchEmergencyReport() {
        if (_uiState.value.isSending || _uiState.value.isSent) return
        _uiState.value = _uiState.value.copy(
            isSending = true,
            errorMessage = null,
            alertStatusMessage = "Submitting SOS to the server..."
        )

        val token = tokenManager.getAuthToken() ?: ""
        if (token.isBlank()) {
            _uiState.value = _uiState.value.copy(
                isSending = false,
                isSent = false,
                errorMessage = "Authentication required. Please log in again.",
                alertStatusMessage = "Failed to send alert: not authenticated"
            )
            return
        }

        val vehicle = _uiState.value.vehicles.find { it.id == _uiState.value.selectedId }
        if (vehicle == null) {
            _uiState.value = _uiState.value.copy(isSending = false, errorMessage = "Select a registered vehicle")
            return
        }
        val vehicleName = vehicle.name
        val vehicleNum = vehicle.vehicleNumber
        val app = getApplication<Application>()
        val permitted = listOf(android.Manifest.permission.ACCESS_FINE_LOCATION,
            android.Manifest.permission.ACCESS_COARSE_LOCATION).any {
            app.checkSelfPermission(it) == android.content.pm.PackageManager.PERMISSION_GRANTED
        }
        val fix = if (permitted) LiveSyncHub.freshPhoneFix() else null
        val reportRequest = pendingRequest ?: AccidentCreateRequest(
            vehicleId = vehicle.id, requestId = java.util.UUID.randomUUID().toString(),
            locationSource = if (fix != null) "phone" else null,
            latitude = fix?.first, longitude = fix?.second, impactG = null
        ).also { pendingRequest = it }
        _uiState.value = _uiState.value.copy(vehicleName = vehicleName, locationStr =
            if (reportRequest.latitude != null) "Phone GPS: ${reportRequest.latitude}, ${reportRequest.longitude}"
            else "Phone GPS unavailable")

        val reportResult = accidentRepo.reportAccident(token, reportRequest)
        if (tokenManager.getAuthToken() != token) return
        reportResult.onSuccess { accident ->
            if (accident.id <= 0 || accident.vehicleId != reportRequest.vehicleId || accident.requestId != reportRequest.requestId) {
                _uiState.value = _uiState.value.copy(isSending = false, errorMessage = "Response did not match this SOS", alertStatusMessage = "Submission unconfirmed")
                return@onSuccess
            }
            if (accident.status == "cancelled") {
                pendingRequest = null
                _uiState.value = CrashAlertState(isCancelled = true, alertStatusMessage = "Server confirmed cancellation.")
                loadVehicles()
                return@onSuccess
            }
            android.util.Log.d("CrashViewModel", "Accident reported successfully. ID: ${accident.id}")
            LiveSyncHub.reportUserEmergency(
                emergencyId = accident.id.toString(),
                dateTime = "${accident.dateStr}, ${accident.timeStr}",
                backendAccidentId = accident.id,
                victimName = tokenManager.getUserName(),
                victimPhone = tokenManager.getUserPhone(),
                vehicleName = vehicleName,
                vehicleNumber = vehicleNum,
                latitude = accident.latitude,
                longitude = accident.longitude,
                impactG = accident.impactG
            )
            _uiState.value = _uiState.value.copy(
                isSending = false,
                isSent = true,
                errorMessage = null,
                vehicleName = vehicleName,
                alertStatusMessage = "Server recorded SOS. Delivery to contacts is unconfirmed.",
                reportedAccidentId = accident.id,
                activeCallSessionId = accident.callSessionId,
                livekitToken = accident.livekitToken,
                livekitUrl = accident.livekitUrl
            )

            if (accident.callSessionId != null && accident.livekitToken != null && accident.livekitUrl != null) {
                CallService.startService(
                    getApplication<Application>().applicationContext,
                    sessionId = accident.callSessionId,
                    token = accident.livekitToken,
                    url = accident.livekitUrl,
                    victimName = "Emergency Call (You)"
                )
            } else {
                startCallPolling(token)
            }
        }.onFailure { err ->
            android.util.Log.e("CrashViewModel", "Failed to report accident", err)
            _uiState.value = _uiState.value.copy(
                isSending = false,
                isSent = false,
                errorMessage = err.message ?: "Unable to reach emergency server. Please retry.",
                alertStatusMessage = "Submission unconfirmed. Retry to check this same SOS."
            )
        }
    }

    fun cancelEmergencyAlert() {
        val state = _uiState.value
        if (state.isSending || state.isCancelling) return
        val id = state.reportedAccidentId
        if (id == null) {
            val message = if (pendingRequest == null) "Unsent SOS dismissed."
                else "Submission uncertain. Retry this SOS before requesting cancellation."
            _uiState.value = state.copy(errorMessage = message, alertStatusMessage = message)
            return
        }
        val token = tokenManager.getAuthToken()
        if (token.isNullOrBlank()) {
            _uiState.value = state.copy(errorMessage = "Sign in to cancel. Cancellation is unconfirmed.")
            return
        }
        _uiState.value = state.copy(isCancelling = true, errorMessage = null, alertStatusMessage = "Requesting cancellation...")
        viewModelScope.launch {
            val response = accidentRepo.cancelAlert(token, id).getOrNull()
            if (token != tokenManager.getAuthToken()) return@launch
            if (response?.id == id && response.status == "cancelled") {
                LiveSyncHub.cancelUserEmergency(backendAccidentId = id)
                pendingRequest = null
                _uiState.value = CrashAlertState(isCancelled = true, alertStatusMessage = "Server confirmed cancellation.")
                loadVehicles()
            } else {
                _uiState.value = state.copy(errorMessage = "Server did not confirm cancellation. Please retry.")
            }
        }
    }

    private fun startCallPolling(token: String) {
        viewModelScope.launch {
            val activeSession = callRepo.discoverActiveSession(
                authHeader = "Bearer $token",
                accidentId = _uiState.value.reportedAccidentId ?: return@launch,
                maxRetries = 10,
                initialDelay = 2000
            )

            if (activeSession != null && !_uiState.value.isCancelled && !_uiState.value.isCancelling && activeSession.accidentId.toLong() == _uiState.value.reportedAccidentId) {
                _uiState.value = _uiState.value.copy(
                    activeCallSessionId = activeSession.id,
                    alertStatusMessage = "Emergency session active. Connecting..."
                )
                CallService.startService(
                    getApplication<Application>().applicationContext,
                    sessionId = activeSession.id,
                    token = "",
                    url = "",
                    victimName = "Emergency Call (You)"
                )
            }
        }
    }

    fun resetToNormal() {
        _uiState.value = CrashAlertState()
    }
}
