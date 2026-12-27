package com.accidentguard.viewmodel

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.accidentguard.data.local.TokenManager
import com.accidentguard.data.model.Accident
import com.accidentguard.data.repository.AccidentRepository
import com.accidentguard.data.sync.LiveSyncHub
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch

data class AccidentHistoryState(
    val accidents: List<Accident> = emptyList(),
    val totalEventsCount: Int = 0,
    val selectedAccident: Accident? = null,
    val isLoading: Boolean = false,
    val errorMessage: String? = null
)

class AccidentViewModel(application: Application) : AndroidViewModel(application) {
    private val tokenManager = TokenManager(application)
    private val repo = AccidentRepository()

    private val _uiState = MutableStateFlow(AccidentHistoryState())
    val uiState: StateFlow<AccidentHistoryState> = _uiState

    init {
        var session = LiveSyncHub.routeSession.value.generation
        viewModelScope.launch {
            LiveSyncHub.routeSession.collect {
                if (it.generation != session) {
                    session = it.generation
                    _uiState.value = AccidentHistoryState()
                }
            }
        }
        fetchAccidentHistory()
    }

    fun fetchAccidentHistory() {
        val session = LiveSyncHub.routeSession.value.generation
        val token = tokenManager.getAuthToken() ?: return
        if (tokenManager.isHospital() || LiveSyncHub.accessRejected) return
        viewModelScope.launch {
            _uiState.value = _uiState.value.copy(isLoading = true)
            val result = repo.getAccidentHistory(token)
            if (session != LiveSyncHub.routeSession.value.generation ||
                token != tokenManager.getAuthToken() || tokenManager.isHospital()) return@launch

            result.onSuccess { list ->
                _uiState.value = _uiState.value.copy(
                    accidents = list,
                    totalEventsCount = list.size,
                    isLoading = false
                )
            }.onFailure {
                _uiState.value = _uiState.value.copy(
                    errorMessage = "Accident history unavailable. Please try again.",
                    isLoading = false
                )
            }
        }
    }

    fun selectAccident(accident: Accident?) {
        _uiState.value = _uiState.value.copy(selectedAccident = accident)
    }
}
