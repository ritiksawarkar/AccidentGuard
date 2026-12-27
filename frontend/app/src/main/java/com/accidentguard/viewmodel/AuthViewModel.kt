package com.accidentguard.viewmodel

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.accidentguard.data.local.TokenManager
import com.accidentguard.data.repository.AuthRepository
import com.accidentguard.data.repository.UnifiedLoginResult
import com.accidentguard.data.sync.LiveSyncHub
import com.accidentguard.ui.notification.NotificationHelper
import com.accidentguard.data.api.RetrofitClient
import com.accidentguard.data.model.FcmTokenRequest
import com.google.firebase.messaging.FirebaseMessaging
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch

sealed class AuthUiState {
    object Idle : AuthUiState()
    object Loading : AuthUiState()
    data class Success(val message: String, val role: String = "user") : AuthUiState()
    data class Requires2FA(val email: String, val role: String) : AuthUiState()
    data class Error(val message: String) : AuthUiState()
}

class AuthViewModel(application: Application) : AndroidViewModel(application) {
    private val repo = AuthRepository()
    val tokenManager = TokenManager(application)
    private val notificationHelper = NotificationHelper(application)

    private val _uiState = MutableStateFlow<AuthUiState>(AuthUiState.Idle)
    val uiState: StateFlow<AuthUiState> = _uiState

    fun login(email: String, pass: String) {
        if (email.isBlank() || pass.isBlank()) {
            _uiState.value = AuthUiState.Error("Please enter both email and password")
            return
        }

        viewModelScope.launch {
            _uiState.value = AuthUiState.Loading


            val session = LiveSyncHub.routeSession.value.generation
            val result = repo.loginUnified(email.trim(), pass)
            if (session != LiveSyncHub.routeSession.value.generation) {
                _uiState.value = AuthUiState.Idle
                return@launch
            }
            when (result) {
                is UnifiedLoginResult.UserSuccess -> {
                    completeUserLogin(result)
                    notificationHelper.showNotification("Login Success", "Welcome back to Accident Guard!")
                }
                is UnifiedLoginResult.HospitalSuccess -> {
                    completeHospitalLogin(result)
                    notificationHelper.showNotification("Hospital Login", "Emergency unit connected successfully.")
                }
                is UnifiedLoginResult.Error -> {
                    _uiState.value = AuthUiState.Error(result.message)
                }
            }
        }
    }

    private fun completeUserLogin(result: UnifiedLoginResult.UserSuccess) {
        val user = result.data.user
        tokenManager.saveAuthToken(
            token = result.data.accessToken,
            userName = user.fullName,
            email = user.email,
            phone = user.phoneNumber,
            userId = user.id
        )
        com.accidentguard.data.service.CallRuntime.register()
        _uiState.value = AuthUiState.Success("Welcome back, ${user.fullName}!", role = "user")
    }

    private fun completeHospitalLogin(result: UnifiedLoginResult.HospitalSuccess) {
        val hospLoginData = result.data
        tokenManager.saveHospitalAuthToken(
            token = hospLoginData.accessToken,
            hospital = hospLoginData.hospital
        )
        // Note: No hospital-specific FCM endpoint exists yet; skipping sync.
        _uiState.value = AuthUiState.Success("Hospital unit connected: ${hospLoginData.hospital.name}", role = "hospital")
    }

    fun verifyOtp(email: String, otp: String, role: String) {
        _uiState.value = AuthUiState.Error("Verification unavailable. Return to sign in.")
    }

    fun resendOtp(email: String) {
        _uiState.value = AuthUiState.Error("Verification unavailable.")
    }

    fun registerUser(fullName: String, email: String, phone: String, pass: String, confirmPass: String, termsAccepted: Boolean) {
        if (fullName.isBlank() || email.isBlank() || phone.isBlank() || pass.isBlank()) {
            _uiState.value = AuthUiState.Error("All fields are required")
            return
        }
        if (pass != confirmPass) {
            _uiState.value = AuthUiState.Error("Passwords do not match")
            return
        }
        if (!termsAccepted) {
            _uiState.value = AuthUiState.Error("Please accept Terms & Conditions")
            return
        }

        viewModelScope.launch {
            _uiState.value = AuthUiState.Loading
            val result = repo.registerUser(fullName.trim(), email.trim(), phone.trim(), pass)
            result.onSuccess {
                _uiState.value = AuthUiState.Success("Account created successfully!", role = "user")
                notificationHelper.showNotification("Welcome", "Account created! You can now login.")
            }.onFailure { error ->
                _uiState.value = AuthUiState.Error(error.message ?: "Registration failed")
            }
        }
    }

    fun registerHospital(
        name: String,
        email: String,
        phone: String,
        address: String,
        city: String,
        latitude: Double,
        longitude: Double,
        totalAmbulances: Int,
        availableAmbulances: Int?,
        pass: String,
        confirmPass: String,
        termsAccepted: Boolean
    ) {
        if (name.isBlank() || email.isBlank() || phone.isBlank() || address.isBlank() || city.isBlank() || pass.isBlank()) {
            _uiState.value = AuthUiState.Error("All fields are required")
            return
        }
        if (latitude !in -90.0..90.0 || longitude !in -180.0..180.0) {
            _uiState.value = AuthUiState.Error("Enter valid hospital coordinates")
            return
        }
        if (pass != confirmPass) {
            _uiState.value = AuthUiState.Error("Passwords do not match")
            return
        }
        if (!termsAccepted) {
            _uiState.value = AuthUiState.Error("Please accept Emergency Dispatch Terms & Authority Agreement")
            return
        }

        viewModelScope.launch {
            _uiState.value = AuthUiState.Loading
            val result = repo.registerHospital(
                name = name,
                email = email,
                phone = phone,
                pass = pass,
                address = address,
                city = city,
                latitude = latitude,
                longitude = longitude,
                totalAmbulances = totalAmbulances,
                availableAmbulances = availableAmbulances
            )
            result.onSuccess {
                _uiState.value = AuthUiState.Success("Hospital unit registered successfully!", role = "hospital")
                notificationHelper.showNotification("Hospital Registered", "Emergency unit connected to the network.")
            }.onFailure { error ->
                _uiState.value = AuthUiState.Error(error.message ?: "Hospital registration failed")
            }
        }
    }

    fun resetState() {
        _uiState.value = AuthUiState.Idle
    }

    fun logout() {
        tokenManager.clear()
        _uiState.value = AuthUiState.Idle
    }
}
