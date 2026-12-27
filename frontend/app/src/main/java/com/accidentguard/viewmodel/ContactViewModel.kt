package com.accidentguard.viewmodel

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.accidentguard.data.model.EmergencyContact
import com.accidentguard.data.repository.ContactRepository
import com.accidentguard.data.service.CallLogin
import com.accidentguard.data.service.CallRuntime
import com.accidentguard.data.sync.LiveSyncHub
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.*

data class ContactUiState(
    val contacts: List<EmergencyContact> = emptyList(),
    val incoming: List<EmergencyContact> = emptyList(),
    val code: String? = null,
    val isLoading: Boolean = false,
    val errorMessage: String? = null,
    val successMessage: String? = null
) {
    val receivedInvitations get() = incoming.filter { it.status == "PENDING" }
}

class ContactViewModel(application: Application) : AndroidViewModel(application) {
    private val state = MutableStateFlow(ContactUiState())
    val uiState = state.asStateFlow()
    private var operation: Job? = null
    private var expiration: Job? = null

    init {
        viewModelScope.launch {
            LiveSyncHub.routeSession.map { it.generation }.distinctUntilChanged().collect {
                operation?.cancel()
                expiration?.cancel()
                state.value = ContactUiState()
                refreshAll()
            }
        }
    }

    private fun execute(message: String? = null, action: (suspend ContactRepository.(CallLogin, String) -> Unit)? = null) {
        val login = CallRuntime.login() ?: return
        if (operation?.isActive == true) return
        val repo = ContactRepository(login.api)
        val token = login.auth.removePrefix("Bearer ")
        operation = viewModelScope.launch {
            state.update { it.copy(isLoading = true, errorMessage = null) }
            try {
                action?.invoke(repo, login, token)
                if (!login.valid()) return@launch
                state.update { it.copy(successMessage = message) }
                val contacts = repo.getContacts(token).getOrThrow()
                if (!login.valid()) return@launch
                val invitations = repo.getReceivedInvitations(token).getOrThrow()
                if (login.valid()) state.update { it.copy(contacts = contacts, incoming = invitations) }
            } catch (e: CancellationException) { throw e }
            catch (_: Exception) {
                if (login.valid()) state.update { it.copy(errorMessage =
                    "Could not confirm changes. Refresh and check the phone number and pairing code.") }
            } finally {
                if (login.valid()) state.update { it.copy(isLoading = false) }
            }
        }
    }

    fun refreshAll() = execute()
    fun generateCode() = execute { login, _ ->
        val code = checkNotNull(login.api.pairing(login.auth).body()?.data?.get("code"))
        if (login.valid()) {
            expiration?.cancel()
            state.update { it.copy(code = code) }
            expiration = viewModelScope.launch { delay(600000); hideCode() }
        }
    }
    fun hideCode() { state.update { it.copy(code = null) } }
    fun acceptInvitation(id: Long) = execute("Invitation accepted") { _, t -> acceptInvitation(t, id).getOrThrow() }
    fun rejectInvitation(id: Long) = execute("Invitation declined") { _, t -> rejectInvitation(t, id).getOrThrow() }
    fun revoke(id: Long) = execute("Consent withdrawn") { login, _ ->
        check(login.api.revokeInvitation(login.auth, id).body()?.success == true)
    }
    fun addContact(name: String, phone: String, rel: String, primary: Boolean, code: String) =
        execute("Contact saved") { _, t -> addContact(t, name, phone, rel, primary, code.trim().ifBlank { null }).getOrThrow() }
    fun updateContact(id: Long, name: String, phone: String, rel: String, primary: Boolean, code: String) =
        execute("Contact saved") { _, t -> updateContact(t, id, name, phone, rel, primary, code.trim().ifBlank { null }).getOrThrow() }
    fun deleteContact(id: Long) = execute("Contact removed") { _, t -> deleteContact(t, id).getOrThrow() }
    fun clearMessages() { state.update { it.copy(errorMessage = null, successMessage = null) } }
}
