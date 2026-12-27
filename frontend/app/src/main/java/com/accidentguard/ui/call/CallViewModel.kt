package com.accidentguard.ui.call

import android.os.SystemClock
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.accidentguard.data.local.TokenManager
import com.accidentguard.data.repository.CallRepository
import com.accidentguard.data.service.*
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.*

data class IncomingState(
    val name: String = "Checking caller…",
    val message: String = "Checking invitation",
    val ready: Boolean = false,
    val joining: Boolean = false,
    val closed: Boolean = false
)

class CallViewModel(private val repository: CallRepository, tokenManager: TokenManager) : ViewModel() {
    private val user = CallLogin(tokenManager)
    private val state = MutableStateFlow(IncomingState())
    val uiState = state.asStateFlow()
    private var decision = false
    private var accepting = false
    private var deadline = Long.MAX_VALUE

    fun watch(id: Int) = viewModelScope.launch {
        while (isActive && !state.value.closed && !state.value.joining) {
            if (!user.valid() || CallRuntime.stopped(id)) {
                state.value = IncomingState("Emergency call", "Invitation closed", closed = true)
                break
            }
            if (!decision) verify(id)
            delay(3500)
        }
    }

    private suspend fun verify(id: Int) {
        val started = SystemClock.elapsedRealtime()
        val reply = try { withTimeoutOrNull(5500) { repository.getCallDetails(user.auth,id) } }
            catch (_: Exception) { null }
        if (!user.valid() || CallRuntime.stopped(id) || state.value.joining || decision) return
        val call = reply?.body()
        val busy = CallRuntime.busy(id)
        if (call?.id == id && call.canJoin(user.uid)) {
            state.value = IncomingState(call.peerName(user.uid), "Responder selected", joining = true)
            return
        }
        if (call != null) deadline = minOf(deadline, started + call.invitationMillis(user.uid))
        val remaining = deadline - SystemClock.elapsedRealtime()
        state.value = when {
            reply?.code() in listOf(401,403,404,409) || remaining <= 0 || call != null && call.id != id ->
                IncomingState("Emergency call", "Invitation expired or closed", closed = true)
            call == null -> state.value.copy(message = "Unable to verify invitation. Retrying…", ready = false)
            busy -> state.value.copy(message = "Another emergency call is active", ready = false)
            else -> IncomingState(call.peerName(user.uid),
                if (accepting) "Acceptance unconfirmed · tap to retry" else "Invitation available", ready = true)
        }
    }

    fun decide(id: Int, accept: Boolean) {
        if (!user.valid() || !state.value.ready || decision || CallRuntime.busy(id) ||
            SystemClock.elapsedRealtime() >= deadline || CallRuntime.stopped(id)) return
        decision = true
        state.value = state.value.copy(ready = false, message = if (accept) "Accepting…" else "Declining…")
        if (!accept) {
            CallRuntime.request(id, reject = true)
            state.value = state.value.copy(closed = true, message = "Decline queued")
            return
        }
        accepting = true
        viewModelScope.launch {
            val result = try { withTimeoutOrNull(7000) { repository.acceptCall(user.auth,id) } }
                catch (_: Exception) { null }
            if (!user.valid() || CallRuntime.stopped(id)) return@launch
            val session = result?.body()?.data?.session
            decision = false
            if (session?.id == id && session.canJoin(user.uid)) {
                state.value = state.value.copy(joining = true)
            } else {
                // A lost response may already have selected this login.
                verify(id)
            }
        }
    }
}
