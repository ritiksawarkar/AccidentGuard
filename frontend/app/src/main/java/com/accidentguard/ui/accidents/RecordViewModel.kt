package com.accidentguard.ui.accidents

import android.app.Application
import androidx.compose.runtime.*
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.accidentguard.data.local.HistoryCachePolicy
import com.accidentguard.data.local.TokenManager
import com.accidentguard.data.model.*
import com.accidentguard.data.service.CallLogin
import com.accidentguard.data.sync.LiveSyncHub
import com.accidentguard.ui.contacts.retryDelay
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import retrofit2.Response
import java.io.IOException

internal const val TOO_MANY = "Too many requests. Please wait and try again."
internal const val HISTORY_ERROR = "Unable to load emergency history."
private const val REPORT_ERROR = "Unable to load the accident report."
private const val SESSION_ERROR = "Sign in again to view your records."

internal class RecordViewModel(application: Application) : AndroidViewModel(application) {
    private val tokens = TokenManager(application)
    private val login = CallLogin(tokens)
    private val server = tokens.getServerUrl()
    private val key = HistoryCachePolicy.scope(login.instance, server, login.uid, login.auth.removePrefix("Bearer "))
    private var blocked by mutableStateOf(false)
    private var limitedUntil = 0L
    private var listJob: Job? = null
    private var reportJob: Job? = null
    private var lookup: Job? = null
    private var autoLookup: Job? = null
    private var historyVisible = false
    private var visibleRecordIds = emptyList<Long>()
    private var loaded = false
    private var pageFailed = false
    private var generation = 0
    private var reportId: Long? = null
    private var lastQuery: RecordQuery? = null
    private var saved = RecordSnapshot(key.orEmpty())

    var text by mutableStateOf("")
        private set
    var filters by mutableStateOf(RecordFilters())
        private set
    var rows by mutableStateOf<List<AccidentRecord>>(emptyList())
        private set
    var vehicles by mutableStateOf<List<RecordVehicle>>(emptyList())
        private set
    var places by mutableStateOf<Map<Long, Place>>(emptyMap())
        private set
    var loading by mutableStateOf(false)
        private set
    var offline by mutableStateOf(false)
        private set
    var error by mutableStateOf<String?>(null)
        private set
    var more by mutableStateOf(false)
        private set
    var report by mutableStateOf<AccidentReport?>(null)
        private set
    var reportError by mutableStateOf<String?>(null)
        private set
    var reportLoading by mutableStateOf(false)
        private set
    var reportOffline by mutableStateOf(false)
        private set
    var resolving by mutableStateOf(false)
        private set
    var saving by mutableStateOf(false)
        private set

    init {
        viewModelScope.launch {
            LiveSyncHub.routeSession.map { it.generation }.distinctUntilChanged().collect {
                if (!valid()) invalidate()
            }
        }
    }

    fun valid() = !blocked && key != null && login.valid() && tokens.getServerUrl() == server &&
        login.auth == "Bearer " + tokens.getAuthToken()

    private fun invalidate() {
        blocked = true
        listJob?.cancel()
        reportJob?.cancel()
        lookup?.cancel()
        autoLookup?.cancel()
        saved = RecordSnapshot("")
        rows = emptyList()
        places = emptyMap()
        vehicles = emptyList()
        text = ""
        filters = RecordFilters()
        report = null
        loading = false
        reportLoading = false
        more = false
        error = SESSION_ERROR
        reportError = SESSION_ERROR
    }

    private suspend fun storage(update: ((RecordSnapshot) -> RecordSnapshot)? = null) {
        val scope = key ?: return
        val snapshot = withContext(Dispatchers.IO) {
            RecordStorage.access(getApplication<Application>(), scope, ::valid, update)
        }
        if (valid()) {
            saved = snapshot
            places = snapshot.places
        }
    }

    private suspend fun failure(reply: Response<*>, fallback: String): String {
        return when (reply.code()) {
            401, 403 -> {
                if (valid()) {
                    storage { RecordSnapshot(it.scope) }
                    invalidate()
                }
                SESSION_ERROR
            }
            429 -> {
                val now = System.currentTimeMillis()
                limitedUntil = now + retryDelay(reply.headers()["Retry-After"], now)
                TOO_MANY
            }
            404 -> "This record is no longer available."
            else -> fallback
        }
    }

    fun start() {
        if (!valid()) { invalidate(); return }
        if (!loading && (!loaded || lastQuery != filters.query(text, places))) load()
    }
    fun change(next: RecordFilters, query: String = text) {
        if (next == filters && text == query) return
        val typing = text != query
        filters = next
        text = query.take(100)
        load(typing = typing)
    }
    fun refresh() { if (!loading) load() }
    fun retry() { if (!loading) load(append = pageFailed) }
    fun next() { if (!loading && more && error == null) load(append = true) }

    private fun load(append: Boolean = false, typing: Boolean = false) {
        if (!valid()) return
        listJob?.cancel()
        if (!append) {
            autoLookup?.cancel()
            autoLookup = null
        }
        val tag = ++generation
        val criteria = filters
        val query = text
        loading = true
        error = null
        pageFailed = append
        if (lastQuery != criteria.query(query, places) && !append) {
            rows = emptyList()
            more = false
        }
        listJob = viewModelScope.launch {
            try {
                if (typing) delay(350)
                if (!loaded) {
                    storage()
                    loaded = true
                    vehicles = saved.page?.page?.vehicles.orEmpty()
                }
                val request = criteria.query(query, places)
                lastQuery = request
                if (System.currentTimeMillis() < limitedUntil) { error = TOO_MANY; return@launch }
                val cursor = if (append) rows.lastOrNull()?.id else null
                val reply = login.api.searchRecords(login.auth, request.copy(before = cursor))
                if (!valid() || tag != generation) return@launch
                val page = reply.body()?.takeIf { it.success }?.data
                if (!reply.isSuccessful || page == null) {
                    error = failure(reply, HISTORY_ERROR)
                    return@launch
                }
                val next = ((if (append) rows else emptyList()) + page.rows).distinctBy { it.id }
                rows = next
                if (!append) vehicles = page.vehicles
                more = page.more && page.rows.isNotEmpty() && page.rows.last().id != cursor
                offline = false
                pageFailed = false
                if (request == RecordQuery()) {
                    val snapshot = SavedPage(RecordPage(next.take(100), vehicles, false), System.currentTimeMillis())
                    storage { it.copy(page = snapshot) }
                }
                resolveVisibleAddresses()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (tag == generation && valid()) {
                    val recent = saved.current(key.orEmpty(), System.currentTimeMillis()).page
                    if (e is IOException && recent != null && rows.isEmpty() && !append) {
                        rows = recent.page.rows.filter { criteria.query(query, places).matches(it) }
                        more = false
                    }
                    offline = e is IOException && (recent != null || rows.isNotEmpty())
                    error = if (offline) "Offline · Showing saved emergency history (recent records only)" else HISTORY_ERROR
                }
            } finally {
                if (tag == generation) loading = false
            }
        }
    }

    fun setHistoryVisible(visible: Boolean) {
        historyVisible = visible
        if (visible) {
            resolveVisibleAddresses()
        } else {
            autoLookup?.cancel()
            autoLookup = null
            visibleRecordIds = emptyList()
        }
    }

    fun prioritizeAddresses(ids: List<Long>) {
        visibleRecordIds = ids.distinct()
        resolveVisibleAddresses()
    }

    private fun resolveVisibleAddresses() {
        if (!valid() || offline || !historyVisible ||
            resolving || autoLookup?.isActive == true) return

        autoLookup = viewModelScope.launch {
            val attempted = mutableSetOf<Long>()

            while (isActive && valid() && historyVisible &&
                !offline && !resolving) {

                val now = System.currentTimeMillis()
                val snapshot = rows
                val priority = visibleRecordIds.toSet()

                val candidates = snapshot.filter {
                    it.located &&
                    coordinatesValid(it.latitude, it.longitude) &&
                    it.id !in attempted &&
                    places[it.id]?.canTry(now) != false
                }.sortedBy {
                    if (it.id in priority) 0 else 1
                }

                val record = candidates.firstOrNull() ?: break

                val lat = record.latitude ?: break
                val lon = record.longitude ?: break

                val matching = snapshot.filter {
                    it.located &&
                    it.latitude == lat &&
                    it.longitude == lon
                }

                attempted.addAll(matching.map { it.id })

                val cached = matching.asSequence()
                    .mapNotNull { places[it.id] }
                    .firstOrNull {
                        it.fresh(now) && it.label != null
                    }

                val found = cached ?: AddressLookup.resolve(
                    getApplication<Application>(),
                    lat,
                    lon,
                    places[record.id]
                )

                if (!isActive || !valid() ||
                    !historyVisible || resolving) break

                val updates = matching
                    .filter { item ->
                        places[item.id]?.let {
                            it.fresh(now) && it.label != null
                        } != true
                    }
                    .associate { it.id to found }

                storage { snap ->
                    snap.copy(
                        places = (snap.places + updates)
                            .entries
                            .sortedByDescending { it.value.saved }
                            .take(250)
                            .associate { it.toPair() }
                    )
                }

                if (cached == null) delay(1000)
            }
        }
    }

    fun open(id: Long, force: Boolean = false) {
        if (!valid()) { invalidate(); return }
        if (reportId == id && !force && (reportLoading || report != null)) return
        if (reportId != id) {
            report = null
            lookup?.cancel()
            resolving = false
            reportOffline = false
        }
        reportId = id
        reportJob?.cancel()
        reportLoading = true
        reportError = null
        reportJob = viewModelScope.launch {
            try {
                if (id <= 0) { reportError = "Invalid record."; return@launch }
                if (!loaded) storage()
                if (System.currentTimeMillis() < limitedUntil) { reportError = TOO_MANY; return@launch }
                val reply = login.api.accidentReport(login.auth, id)
                if (!valid() || id != reportId) return@launch
                val detail = reply.body()?.takeIf { it.success }?.data
                if (!reply.isSuccessful || detail?.record?.id != id) {
                    if (reply.code() == 404) {
                        report = null
                        rows = rows.filterNot { it.id == id }
                        storage { snap -> snap.copy(reports = snap.reports.filterNot { it.report.record.id == id },
                            page = snap.page?.let { it.copy(page = it.page.copy(rows = it.page.rows.filterNot { r -> r.id == id })) },
                            places = snap.places - id) }
                    }
                    reportError = failure(reply, REPORT_ERROR)
                    return@launch
                }
                report = detail
                reportOffline = false
                rows = rows.map { if (it.id == id) detail.record else it }
                // Cached reports cannot replay actions or reveal formerly authorized participants.
                val cached = SavedReport(detail.copy(calls = emptyList(), editable = false,
                    events = detail.events.map { it.copy(note = null) },
                    trips = detail.trips.filterNot { it.label == "Driver" },
                    hospitals = detail.hospitals.filterNot { it.label == "Hospital contact" }), System.currentTimeMillis())
                storage { snap -> snap.copy(reports = (listOf(cached) + snap.reports.filterNot { it.report.record.id == id }).take(10),
                    page = snap.page?.let { it.copy(page = it.page.copy(rows = it.page.rows.map { r ->
                        if (r.id == id) detail.record else r
                    })) }) }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (id == reportId && valid()) {
                    if (e is IOException) {
                        report = saved.current(key.orEmpty(), System.currentTimeMillis()).reports
                            .firstOrNull { it.report.record.id == id }?.report
                        reportOffline = report != null
                    }
                    reportError = if (reportOffline) "Offline · Showing a saved accident report" else REPORT_ERROR
                }
            } finally {
                if (reportId == id && isActive) reportLoading = false
            }
        }
    }

    fun closeReport(id: Long) {
        if (reportId != id) return
        reportJob?.cancel()
        lookup?.cancel()
        resolving = false
        reportId = null
        report = null
        reportLoading = false
    }

    fun resolve(record: AccidentReport) {
        val id = record.record.id
        if (!valid() || resolving || reportOffline || id != reportId) return
        val lat = record.latitude ?: return
        val lon = record.longitude ?: return
        val previous = places[id]
        if (!coordinatesValid(lat, lon) || previous?.canTry(System.currentTimeMillis()) == false) return
        autoLookup?.cancel()
        resolving = true
        lookup = viewModelScope.launch {
            try {
                val found = AddressLookup.resolve(getApplication<Application>(), lat, lon, previous)
                if (!valid()) return@launch
                val next = (places + (id to found)).entries.sortedByDescending { it.value.saved }
                    .take(250).associate { it.toPair() }
                storage { snap ->
                    snap.copy(places = (snap.places + (id to found))
                        .entries.sortedByDescending { it.value.saved }
                        .take(250).associate { it.toPair() })
                }

            } finally { resolving = false }
        }
    }

    fun saveCause(value: String) {
        val id = reportId ?: return
        if (saving || !valid() || report?.editable != true || reportOffline) return
        if (System.currentTimeMillis() < limitedUntil) { reportError = TOO_MANY; return }
        saving = true
        viewModelScope.launch {
            try {
                val reply = login.api.reportCause(login.auth, id, mapOf("cause" to value))
                if (!valid()) return@launch
                if (reply.isSuccessful && reply.body()?.data?.get("id") == id) {
                    if (id == reportId) open(id, true)
                    load()
                } else if (id == reportId) reportError = failure(reply, "Could not save the reported cause.")
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                if (id == reportId && valid()) reportError = "Update unconfirmed. Refresh the report before retrying."
            } finally { saving = false }
        }
    }
}
