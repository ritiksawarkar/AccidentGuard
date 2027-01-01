package com.accidentguard.viewmodel

import android.app.Application
import android.content.SharedPreferences
import android.os.SystemClock
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import com.accidentguard.data.local.TokenManager
import com.accidentguard.data.model.*
import com.accidentguard.data.repository.*
import com.accidentguard.data.service.*
import com.accidentguard.data.sync.LiveSyncHub
import com.google.gson.Gson
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.*
import java.util.UUID

data class CrashAlertState(
    val vehicles: List<Vehicle> = emptyList(),
    val selectedId: Long? = null,
    val loadingVehicles: Boolean = true,
    val isCancelling: Boolean = false,
    val preparing: Boolean = false,
    val countdown: Int = 0,
    val vehicleName: String = "Vehicle",
    val locationStr: String = "Phone GPS unavailable",
    val impactG: Float? = null,
    val alertStatusMessage: String = "Prepare emergency SOS",
    val isCancelled: Boolean = false,
    val isSending: Boolean = false,
    val isSent: Boolean = false,
    val errorMessage: String? = null,
    val reportedAccidentId: Long? = null,
    val activeCallSessionId: Int? = null,
    val expired: Boolean = false
)

private data class PendingReport(val request: AccidentCreateRequest, val time: Long) {
    fun expired() = System.currentTimeMillis() - time !in 0..300000L
}

class CrashViewModel(application: Application) : AndroidViewModel(application) {
    private val tokens = TokenManager(application)
    private val login = CallLogin(tokens)
    private val key = tokens.getServerUrl() + "#" + login.uid
    private val vehicleRepo = VehicleRepository()
    private val accidentRepo = AccidentRepository()
    private val state = MutableStateFlow(CrashAlertState())
    val uiState = state.asStateFlow()
    private var pending: PendingReport? = null
    private var countdown: Job? = null
    private val vault: SharedPreferences by lazy {
        val master = MasterKey.Builder(application).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build()
        EncryptedSharedPreferences.create(application, "sos_operations", master,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM)
    }

    init {
        viewModelScope.launch {
            LiveSyncHub.routeSession.collect {
                if (!login.valid()) {
                    countdown?.cancel()
                    pending = null
                    state.value = CrashAlertState(loadingVehicles = false, errorMessage = "Sign in again.")
                }
            }
        }
        loadVehicles()
    }

    fun loadVehicles() {
        if (!login.valid()) return
        state.update { it.copy(loadingVehicles = true) }
        viewModelScope.launch {
            val saved = runCatching { withContext(Dispatchers.IO) {
                vault.getString(key,null)?.let { Gson().fromJson(it, PendingReport::class.java) }
            } }
            if (!login.valid()) return@launch
            pending = saved.getOrNull()
            if (pending != null) {
                state.value = CrashAlertState(loadingVehicles = false, selectedId = pending!!.request.vehicleId,
                    preparing = true, expired = pending!!.expired(), alertStatusMessage = "Checking previous SOS…")
                checkPending()
            }
            val vehicles = vehicleRepo.getVehicles(login.auth.removePrefix("Bearer ")).getOrNull().orEmpty()
            if (!login.valid()) return@launch
            state.update { old -> old.copy(vehicles = vehicles, loadingVehicles = false,
                errorMessage = when {
                    old.preparing -> old.errorMessage
                    saved.isFailure -> "Secure retry storage unavailable. Unlock the device and retry."
                    vehicles.isEmpty() -> "No vehicle available. Check registration and connection."
                    else -> null
                }) }
        }
    }

    fun selectVehicle(id: Long) {
        if (pending == null && !state.value.preparing && login.valid())
            state.update { it.copy(selectedId = id, isCancelled = false) }
    }

    fun sendImmediateEmergencyAlert() {
        val old = state.value
        val vehicle = old.selectedId ?: return
        if (old.isSending || old.isSent || old.countdown > 0 || !login.valid()) return
        if (pending?.expired() == true) {
            viewModelScope.launch { checkPending() }
            return
        }
        state.update { it.copy(preparing = true, countdown = 5, isCancelled = false,
            vehicleName = old.vehicles.firstOrNull { v -> v.id == vehicle }?.name ?: "Selected vehicle",
            alertStatusMessage = "Manual SOS · cancel before sending", errorMessage = null) }
        countdown = viewModelScope.launch {
            val end = SystemClock.elapsedRealtime() + 5000
            while (true) {
                val remaining = end - SystemClock.elapsedRealtime()
                if (remaining <= 0) break
                state.update { it.copy(countdown = ((remaining + 999) / 1000).toInt()) }
                delay(minOf(remaining, 250))
            }
            if (!login.valid()) return@launch
            if (SystemClock.elapsedRealtime() - end > 10000 || pending?.expired() == true) {
                state.update { it.copy(countdown = 0, expired = pending?.expired() == true,
                    alertStatusMessage = "Delayed SOS paused. Confirm before retrying.") }
                return@launch
            }
            state.update { it.copy(countdown = 0, isSending = true, alertStatusMessage = "Submitting SOS…") }
            val app = getApplication<Application>()
            val permitted = listOf(android.Manifest.permission.ACCESS_FINE_LOCATION,
                android.Manifest.permission.ACCESS_COARSE_LOCATION).any {
                app.checkSelfPermission(it) == android.content.pm.PackageManager.PERMISSION_GRANTED
            }
            val fix = if (permitted) LiveSyncHub.freshPhoneFix() else null
            val operation = pending ?: PendingReport(AccidentCreateRequest(vehicle, UUID.randomUUID().toString(),
                if (fix == null) null else "phone", fix?.first, fix?.second, null,
                eventType = "manual_sos"), System.currentTimeMillis())
            val stored = runCatching { withContext(Dispatchers.IO) {
                synchronized(PendingReport::class.java) {
                    val existing = vault.getString(key,null)
                    if (existing != null) Gson().fromJson(existing, PendingReport::class.java) == operation
                    else vault.edit().putString(key, Gson().toJson(operation)).commit()
                }
            } }.getOrDefault(false)
            if (!login.valid()) return@launch
            if (!stored) {
                state.update { it.copy(isSending = false, alertStatusMessage = "SOS unsent",
                    errorMessage = "Could not reserve a safe retry. Reopen SOS to recover prior work.") }
                return@launch
            }
            pending = operation
            val result = accidentRepo.reportAccident(login.auth.removePrefix("Bearer "), operation.request)
            if (!login.valid()) return@launch
            if (!confirm(result.getOrNull())) {
                val error = result.exceptionOrNull() as? retrofit2.HttpException
                val rejected = error?.code() in listOf(400,401,403,404,409,422)
                state.update { it.copy(isSending = false, alertStatusMessage = if (rejected)
                    "SOS rejected · verify account and vehicle" else "Submission uncertain · retry uses the same report",
                    errorMessage = "Delivery unconfirmed. Check your connection.") }
            }
        }
    }

    private suspend fun checkPending() {
        val operation = pending ?: return
        state.update { it.copy(isSending = true) }
        val found = runCatching { login.api.lookupReport(login.auth, operation.request.requestId) }.getOrNull()
        if (!login.valid()) return
        if (!confirm(found?.body()?.data)) {
            state.update { it.copy(isSending = false, expired = operation.expired(),
                alertStatusMessage = if (operation.expired()) "Retry expired · check status before creating another SOS"
                    else "Previous SOS unconfirmed. Retry only if assistance is still needed.") }
        }
    }

    private suspend fun confirm(accident: Accident?): Boolean {
        val request = pending?.request ?: return false
        if (accident == null || accident.id <= 0 || accident.vehicleId != request.vehicleId ||
            accident.requestId != request.requestId) return false
        discard()
        if (!login.valid()) return true
        if (accident.status == "cancelled") {
            state.update { CrashAlertState(vehicles = it.vehicles, loadingVehicles = false, isCancelled = true) }
            return true
        }
        LiveSyncHub.reportUserEmergency(accident.id.toString(), "${accident.dateStr} ${accident.timeStr}", accident.id,
            tokens.getUserName(), tokens.getUserPhone(), state.value.vehicleName,
            state.value.vehicles.firstOrNull { it.id == request.vehicleId }?.vehicleNumber.orEmpty(),
            accident.latitude, accident.longitude, accident.impactG, when {
                accident.status.startsWith("ambulance_dispatched") -> "DISPATCHED"
                accident.status == "patient_admitted" -> "ADMITTED"
                accident.status == "emergency_sent" -> "PENDING"
                else -> accident.status.uppercase()
            })
        state.update { it.copy(isSending = false, isSent = true, errorMessage = null,
            locationStr = if (accident.latitude == null) "GPS unavailable" else "Phone location included",
            alertStatusMessage = "SOS recorded · " + outcome(accident.callStatus, accident.callOutcome),
            reportedAccidentId = accident.id, activeCallSessionId = accident.callSessionId) }
        return true
    }

    private suspend fun discard() {
        val expected = pending ?: return
        val removed = runCatching { withContext(Dispatchers.IO) {
            synchronized(PendingReport::class.java) {
                val existing = vault.getString(key, null)
                existing == null || (Gson().fromJson(existing, PendingReport::class.java) == expected &&
                    vault.edit().remove(key).commit())
            }
        } }.getOrDefault(false)
        if (!removed) {
            state.update { it.copy(errorMessage = "Retry could not be cleared. Check history before another SOS.") }
            return
        }
        pending = null
    }

    fun consumeCall() = state.update { it.copy(activeCallSessionId = null) }

    fun cancelEmergencyAlert() {
        val old = state.value
        if (!login.valid() || old.isSending || old.isCancelling) return
        countdown?.cancel()
        val id = old.reportedAccidentId
        if (id == null) {
            if (pending != null) {
                state.update { it.copy(countdown = 0, alertStatusMessage = "Retry stopped. Checking server…") }
                viewModelScope.launch { checkPending() }
            } else state.update { CrashAlertState(vehicles = it.vehicles, loadingVehicles = false) }
            return
        }
        state.update { it.copy(isCancelling = true, errorMessage = null) }
        viewModelScope.launch {
            val response = accidentRepo.cancelAlert(login.auth.removePrefix("Bearer "),id).getOrNull()
            if (!login.valid()) return@launch
            if (response?.id == id && response.status == "cancelled") {
                LiveSyncHub.cancelUserEmergency(backendAccidentId = id)
                state.update { CrashAlertState(vehicles = it.vehicles, loadingVehicles = false, isCancelled = true) }
            } else state.update { it.copy(isCancelling = false, errorMessage = "Cancellation unconfirmed. Retry.") }
        }
    }

    fun dismissRetry() {
        if (!login.valid() || state.value.isSending || state.value.countdown > 0 || pending == null) return
        viewModelScope.launch {
            discard()
            if (login.valid() && pending == null) state.update { CrashAlertState(vehicles = it.vehicles, loadingVehicles = false,
                errorMessage = "Local retry discarded. Check history for any submitted SOS.") }
        }
    }
}
