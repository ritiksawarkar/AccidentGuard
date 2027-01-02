package com.accidentguard.viewmodel

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.accidentguard.data.local.TokenManager
import com.accidentguard.data.repository.GpsRepository
import com.accidentguard.data.repository.SensorRepository
import com.accidentguard.data.repository.VehicleRepository
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch

data class DashboardUiState(
    val userName: String = "",
    val deviceLinked: Boolean = false,
    val vehicleName: String = "No vehicle added",
    val vehicleNumber: String = "",
    val vehicleStatus: String = "Not connected",
    val speedKmh: Float? = null,
    val obstacleDistanceCm: Float = 0.0f,
    val obstacleStatus: String = "STANDBY",
    val gpsStatus: String = "Not connected",
    val batteryPercent: Int? = null,
    val distanceTodayKm: Float = 0.0f,
    val drivingTimeMin: Int = 0,
    val maxSpeedKmh: Float = 0.0f,
    val suddenBrakes: Int = 0,
    val safetyStatusText: String = "Add a vehicle to start monitoring",
    val hasSensorTelemetry: Boolean = false,
    val hasGpsFix: Boolean = false,
    val isLoading: Boolean = false,
    val errorMessage: String? = null
)

class DashboardViewModel(application: Application) : AndroidViewModel(application) {
    private val tokenManager = TokenManager(application)
    private val vehicleRepo = VehicleRepository()
    private val gpsRepo = GpsRepository()
    private val sensorRepo = SensorRepository()

    private val _uiState = MutableStateFlow(DashboardUiState())
    val uiState: StateFlow<DashboardUiState> = _uiState

    private var request: kotlinx.coroutines.Job? = null

    init {
        loadDashboardData()
    }

    fun refresh() {
        loadDashboardData()
    }

    fun loadDashboardData() {
        val token = tokenManager.getAuthToken() ?: return
        val userName = tokenManager.getUserName()

        if (request?.isActive == true) return
        request = viewModelScope.launch {
            _uiState.value = _uiState.value.copy(isLoading = true, userName = userName, errorMessage = null)

            val vehicleRes = vehicleRepo.getVehicles(token)
            if (token != tokenManager.getAuthToken()) { _uiState.value = DashboardUiState(); return@launch }
            if (vehicleRes.isFailure) {
                _uiState.value = _uiState.value.copy(isLoading = false, errorMessage = "Vehicle refresh failed")
                return@launch
            }
            val vehicle = vehicleRes.getOrNull()?.firstOrNull()
            if (vehicle != null) {
                _uiState.value = DashboardUiState(userName = userName, vehicleName = vehicle.name,
                    vehicleNumber = vehicle.vehicleNumber, deviceLinked = !vehicle.deviceId.isNullOrBlank(),
                    batteryPercent = vehicle.batteryLevel)
            } else {
                _uiState.value = _uiState.value.copy(
                    userName = userName,
                    vehicleName = "No vehicle added",
                    deviceLinked = false,
                    vehicleNumber = "",
                    vehicleStatus = "Not connected",
                    speedKmh = null,
                    obstacleDistanceCm = 0.0f,
                    obstacleStatus = "STANDBY",
                    gpsStatus = "No vehicle registered",
                    batteryPercent = null,
                    hasSensorTelemetry = false,
                    hasGpsFix = false,
                    safetyStatusText = "Add a vehicle to start real-time monitoring",
                    isLoading = false,
                    errorMessage = vehicleRes.exceptionOrNull()?.message
                )
            }
        }
    }
}
