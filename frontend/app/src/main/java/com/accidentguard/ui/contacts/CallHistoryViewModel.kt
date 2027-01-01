package com.accidentguard.ui.contacts

import android.app.Application
import androidx.compose.runtime.*
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.accidentguard.data.local.EmergencyHistoryCache
import com.accidentguard.data.local.HistoryCachePolicy
import com.accidentguard.data.local.TokenManager
import com.accidentguard.data.model.*
import com.accidentguard.data.service.CallLogin
import com.accidentguard.data.service.CallRuntime
import com.accidentguard.data.sync.LiveSyncHub
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import retrofit2.Response
import java.util.UUID

internal const val LIMITED = "Too many requests. Please try again shortly."
private const val UNAVAILABLE = "Unable to load call history"
private const val DENIED = "Sign in again to view call history."

internal class CallHistoryViewModel(application: Application) : AndroidViewModel(application) {
    private val app get() = getApplication<Application>()
    private val tokens = TokenManager(app)
    private val login = CallLogin(tokens)
    private val server = tokens.getServerUrl()
    private val scope = HistoryCachePolicy.scope(login.instance, server, login.uid, login.auth.removePrefix("Bearer "))
    private val pendingKeys = mutableMapOf<Pair<Int, Int>, String>()
    private var request: Job? = null
    private var generation = 0
    private var lastRequest: HistorySearch? = null
    private var lastFetch = 0L
    private var blocked by mutableStateOf(false)
    private var limitedUntil by mutableLongStateOf(0L)
    private var callbackUntil by mutableLongStateOf(0L)
    private var active = false
    private var attemptedCache = false
    var query by mutableStateOf("")
        private set
    var filters by mutableStateOf(HistoryFilters())
        private set
    var rows by mutableStateOf<List<EmergencyHistoryEntry>>(emptyList())
        private set
    var loading by mutableStateOf(false)
        private set
    var more by mutableStateOf(false)
        private set
    var offline by mutableStateOf(false)
        private set
    var error by mutableStateOf<String?>(null)
        private set
    var syncedAt by mutableStateOf<Long?>(null)
        private set
    var calling by mutableStateOf(false)
        private set

    init {
        viewModelScope.launch {
            LiveSyncHub.routeSession.map { it.generation }.distinctUntilChanged().collect {
                if (!valid()) invalidate()
            }
        }
    }

    fun valid() = !blocked && login.valid() && login.auth == "Bearer " + tokens.getAuthToken() &&
        tokens.getServerUrl() == server

    private fun invalidate() {
        blocked = true
        generation++
        request?.cancel()
        pendingKeys.clear()
        rows = emptyList()
        syncedAt = null
        query = ""
        loading = false
        more = false
        error = DENIED
    }

    fun resume() {
        active = true
        if (!valid()) { invalidate(); return }
        val now = System.currentTimeMillis()
        if (!loading && (lastRequest != filters.request(query) || now - lastFetch >= 30000 ||
                offline || error != null && now >= limitedUntil)) load()
    }

    fun pause() { active = false }

    fun reconnect() {
        if (active && !loading && (offline || error == UNAVAILABLE)) load()
    }

    fun filter(next: HistoryFilters, search: String = query) {
        if (query == search && filters == next) return
        val debounce = query != search
        filters = next
        query = search.take(100)
        load(debounce = debounce)
    }

    fun refresh() { if (!loading) load() }
    fun nextPage() { if (more && !loading && error == null) load(append = true) }
    fun retry() { if (!loading) load(append = more && !offline && rows.isNotEmpty()) }

    private fun load(append: Boolean = false, debounce: Boolean = false) {
        if (!valid()) return
        val criteria = filters.request(query)
        val cursor = if (append) rows.lastOrNull()?.id ?: return else null
        val changed = criteria != lastRequest
        val tag = ++generation
        request?.cancel()
        if (changed) {
            rows = emptyList()
            more = false
            syncedAt = null
        }
        lastRequest = criteria
        error = null
        loading = true
        request = viewModelScope.launch {
            try {
                if (debounce) delay(350)
                if (tag != generation || !valid()) return@launch
                val cacheable = criteria == HistorySearch()
                if (!attemptedCache && cacheable && scope != null) {
                    attemptedCache = true
                    val snapshot = withContext(Dispatchers.IO) { EmergencyHistoryCache.read(app, scope, false) }
                    if (snapshot != null && tag == generation && valid()) {
                        rows = snapshot.rows
                        syncedAt = snapshot.savedAt
                        offline = true
                    }
                }
                if (System.currentTimeMillis() < limitedUntil) {
                    error = LIMITED
                    return@launch
                }
                val reply = login.api.searchCallHistory(login.auth, criteria.copy(before = cursor))
                if (tag != generation || !valid()) return@launch
                if (!reply.isSuccessful) {
                    error = failure(reply, UNAVAILABLE)
                    return@launch
                }
                val page = requireNotNull(reply.body())
                val next = ((if (append) rows else emptyList()) + page).distinctBy { it.id }
                rows = next
                more = page.size == 50 && page.last().id != cursor
                val now = System.currentTimeMillis()
                lastFetch = now
                syncedAt = now
                offline = false
                if (!append && cacheable && scope != null) withContext(Dispatchers.IO) {
                    if (valid()) EmergencyHistoryCache.write(app, scope, false, next, now)
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (tag == generation && valid()) {
                    offline = e is java.io.IOException
                    error = UNAVAILABLE
                    if (offline && rows.isEmpty() && scope != null) {
                        val saved = withContext(Dispatchers.IO) { EmergencyHistoryCache.read(app, scope, false) }
                        if (saved != null && tag == generation && valid()) {
                            rows = saved.rows.filter { criteria.matchesSaved(it) }
                            syncedAt = saved.savedAt
                            more = false
                        }
                    }
                }
            } finally {
                if (tag == generation) loading = false
            }
        }
    }

    private fun failure(response: Response<*>, fallback: String, callback: Boolean = false): String {
        val code = response.code()
        if (code == 401 || code == 403 && !callback) {
            if (valid()) {
                EmergencyHistoryCache.clear(app)
                invalidate()
            }
            return DENIED
        }
        if (code != 429) return fallback
        val now = System.currentTimeMillis()
        val until = now + retryDelay(response.headers()["Retry-After"], now)
        if (callback) callbackUntil = until else limitedUntil = until
        return LIMITED
    }

    // Details and the call sheet always obtain a fresh authorization decision.
    suspend fun details(id: Int, mark: Boolean): Pair<EmergencyHistoryEntry?, String?> {
        if (!valid()) return null to DENIED
        if (System.currentTimeMillis() < limitedUntil) return null to LIMITED
        val unavailable = "Call details unavailable."
        return try {
            val response = login.api.getEmergencyHistoryDetail(login.auth, id)
            if (!valid()) return null to DENIED
            val detail = response.body()
            if (!response.isSuccessful || detail?.id != id) return null to failure(response, unavailable)
            if (mark && detail.unread) {
                val read = login.api.markEmergencyHistoryRead(login.auth, id)
                if (!valid()) return null to DENIED
                if (read.body()?.read != true) {
                    val reason = failure(read, "Unable to mark as read.")
                    return detail.takeIf { valid() } to reason
                }
                rows = rows.map { if (it.id == id) it.copy(unread = false) else it }
                withContext(Dispatchers.IO) {
                    if (valid()) {
                        val saved = scope?.let { EmergencyHistoryCache.read(app, it, false) }
                        if (saved != null && valid()) EmergencyHistoryCache.write(app, saved.scope, false,
                            saved.rows.map { if (it.id == id) it.copy(unread = false) else it }, saved.savedAt)
                    }
                }
                detail.copy(unread = false) to null
            } else detail to null
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            null to "Unable to verify details. Check your connection."
        }
    }

    suspend fun callback(id: Int, target: HistoryCallbackTarget, joined: (Int) -> Unit): String? {
        if (!valid() || calling) return DENIED
        if (System.currentTimeMillis() < callbackUntil) return LIMITED
        if (CallRuntime.starting != null || CallRuntime.service.value != null) return "A call is already active."
        calling = true
        val key = id to target.userId
        val uuid = pendingKeys.getOrPut(key) { UUID.randomUUID().toString() }
        val uncertain = "Callback unconfirmed. Retry to check the same request."
        try {
            val response = login.api.startHistoryCallback(login.auth, id, HistoryCallbackRequest(target.userId, uuid))
            if (!valid()) return DENIED
            val call = response.body()
            if (!response.isSuccessful || call == null) return failure(response, when (response.code()) {
                403, 404, 503 -> "Internet calling is unavailable for this contact."
                409 -> "A call is active or this request conflicts with another call."
                else -> uncertain
            }, callback = true)
            if (call.victimUserId.toLong() != login.uid || call.callbackTargetId != target.userId ||
                call.callKind != "CALLBACK" || call.id <= 0) return uncertain
            pendingKeys.remove(key)
            lastFetch = 0
            if (call.status !in setOf("RINGING", "CONNECTING", "CONNECTED")) {
                refresh()
                return "Contact unavailable. Check the new history record."
            }
            CallRuntime.remember(call.id)
            joined(call.id)
            return null
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            return uncertain
        } finally {
            calling = false
        }
    }
}
