package com.accidentguard.data.service

import android.app.job.*
import android.content.*
import android.os.SystemClock
import com.accidentguard.data.api.RetrofitClient
import com.accidentguard.data.local.TokenManager
import com.accidentguard.data.model.*
import com.accidentguard.data.sync.LiveSyncHub
import com.accidentguard.ui.notification.NotificationHelper
import com.google.firebase.messaging.FirebaseMessaging
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.*
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/** Captures the API instance too. A callback can never send an old login to a new server. */
internal class CallLogin(private val tokens: TokenManager) {
    val uid = tokens.getUserId()
    val instance = tokens.loginInstance()
    val auth = "Bearer " + tokens.getAuthToken().orEmpty()
    val api = RetrofitClient.apiService
    private val generation = LiveSyncHub.routeSession.value.generation
    fun valid() = !tokens.isHospital() && tokens.isLoggedIn() && uid > 0 &&
        !LiveSyncHub.accessRejected && instance == tokens.loginInstance() &&
        generation == LiveSyncHub.routeSession.value.generation && tokens.getUserId() == uid
}

internal object CallRuntime {
    private lateinit var app: Context
    private lateinit var tokens: TokenManager
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val sync = Mutex()
    private var registering: Job? = null
    private val store get() = app.getSharedPreferences("pending_call_actions", Context.MODE_PRIVATE)
    val feedback = MutableStateFlow<Pair<Int, String>?>(null)
    val changed = MutableStateFlow(0L)
    val service = MutableStateFlow<CallService?>(null)
    var starting: Int? = null
    private var lastDiscovery = -30000L

    fun initialize(context: Context) {
        app = context.applicationContext
        tokens = TokenManager(app)
        // Retire plaintext credentials saved by older builds. Never restore from them.
        app.getSharedPreferences("call_service_prefs", 0).edit().clear().apply()
        if (store.all.keys.any { it.startsWith("action.") }) schedule()
        scope.launch {
            LiveSyncHub.routeSession.collect {
                if (LiveSyncHub.accessRejected) invalidate(app)
            }
        }
    }

    fun login() = CallLogin(tokens).takeIf { it.valid() }
    fun busy(id: Int) = (service.value?.sessionId ?: starting)?.let { it != id } == true
    fun pending(id: Int) = store.contains("action.$id")
    fun stopped(id: Int) = pending(id) || store.contains("closed.$id")
    fun remember(id: Int) = store.edit().putInt("active", id).apply()
    fun saved() = store.getInt("active", -1)
    fun forget(id: Int) {
        if (saved() == id) store.edit().remove("active").apply()
    }

    fun invalidate(context: Context) {
        if (!::tokens.isInitialized) return
        registering?.cancel()
        starting = null
        service.value?.release()
        NotificationHelper(context).cancelAllCalls()
        store.edit().clear().apply()
        feedback.value = null
        changed.value++
        lastDiscovery = -30000L
    }

    fun logout(token: String) {
        val api = RetrofitClient.apiService
        scope.launch {
            repeat(3) {
                try {
                    val response = api.logout("Bearer $token")
                    if (response.isSuccessful || response.code() == 401) return@launch
                } catch (_: java.io.IOException) { }
                catch (_: Exception) { return@launch }
                delay(1500L shl it)
            }
        }
    }

    fun register(fcm: String? = null) {
        val login = login() ?: return
        if (fcm == null) {
            FirebaseMessaging.getInstance().token.addOnSuccessListener {
                if (login.valid()) register(it)
            }
            return
        }
        registering?.cancel()
        registering = scope.launch {
            repeat(4) {
                if (!login.valid()) return@launch
                try {
                    val reply = login.api.updateFcmToken(login.auth, FcmTokenRequest(fcm, tokens.installation()))
                    if (reply.isSuccessful || reply.code() == 401) return@launch
                } catch (e: CancellationException) { throw e }
                catch (_: Exception) { }
                delay(2000L shl it)
            }
        }
    }

    // Reconcile on foreground entry as a fallback when a push was missed.
    fun discover() {
        val login = login() ?: return
        if (SystemClock.elapsedRealtime() - lastDiscovery < 15000) return
        lastDiscovery = SystemClock.elapsedRealtime()
        scope.launch {
            try {
                val sessions = login.api.getActiveCalls(login.auth).body() ?: return@launch
                if (!login.valid()) return@launch
                sessions.firstOrNull { (it.id == saved() || ((it.callKind == "CALLBACK" || (it.attemptNumber ?: 0) in 2..3) && it.victimUserId.toLong() == login.uid)) && it.canJoin(login.uid) && !stopped(it.id) }?.let {
                    if (service.value == null && starting == null)
                        NotificationHelper(app).resumeCall(it.id, login.instance)
                }
                sessions.filter { it.invitationMillis(login.uid) > 0 }.forEach { invite(login, it) }
            } catch (_: Exception) { }
        }
    }

    fun invite(login: CallLogin, call: EmergencyCallSession) {
        if (!login.valid() || stopped(call.id) || busy(call.id) || call.invitationMillis(login.uid) <= 0) return
        NotificationHelper(app).showCallInvitation(call.id, login.instance, call.invitationMillis(login.uid))
    }

    // Called on Main after authenticated history verification. Store only an ID, scoped to login.
    fun notifyMissed(login: CallLogin, id: Int) {
        if (!login.valid() || id <= 0) return
        val key = "missed.${login.instance}.$id"
        if (store.getBoolean(key, false)) return
        if (NotificationHelper(app).showMissedCall(id, login.instance)) {
            store.edit().putBoolean(key, true).apply()
        }
    }

    fun terminal(id: Int, message: String) {
        if (id <= 0) return
        store.edit().remove("action.$id").remove("attempts.$id").putBoolean("closed.$id", true).apply()
        stopLocal(id)
        feedback.value = id to message
        changed.value++
    }

    private fun stopLocal(id: Int) {
        if (starting == id) starting = null
        if (service.value?.sessionId == id) service.value?.release()
        forget(id)
        NotificationHelper(app).cancelCallNotification(id)
    }

    fun request(id: Int, reject: Boolean = false) {
        val login = login() ?: return
        if (id <= 0 || stopped(id)) return
        val saved = store.edit().putString("action.$id", if (reject) "reject" else "end").commit()
        stopLocal(id)
        feedback.value = id to if (saved) "Audio stopped · server confirmation pending"
            else "Audio stopped · retry storage unavailable"
        changed.value++
        schedule()
        scope.launch { reconcile(login) }
    }

    private fun schedule() {
        try {
            val info = JobInfo.Builder(8841, ComponentName(app, CallSyncJob::class.java))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setMinimumLatency(5000)
                .setBackoffCriteria(15000, JobInfo.BACKOFF_POLICY_EXPONENTIAL).build()
            app.getSystemService(JobScheduler::class.java)?.schedule(info)
        } catch (_: RuntimeException) { /* Retried from foreground entry. */ }
    }

    suspend fun reconcile(login: CallLogin): Boolean = sync.withLock {
        var retry = false
        for ((key, action) in store.all) {
            if (!key.startsWith("action.")) continue
            val id = key.substringAfter(".").toIntOrNull() ?: continue
            if (!login.valid()) break
            val attempts = store.getInt("attempts.$id", 0)
            if (attempts >= 12) {
                feedback.value = id to "Server confirmation unavailable. Retry manually."
                continue
            }
            store.edit().putInt("attempts.$id", attempts + 1).apply()
            val reject = action == "reject"
            try {
                val result = withTimeoutOrNull(10000) {
                    if (reject) login.api.rejectCall(login.auth, id, CallActionRequest())
                    else login.api.endCall(login.auth, id)
                }
                if (!login.valid()) break
                when {
                    result?.isSuccessful == true && result.body()?.success == true ->
                        terminal(id, if (reject) "Invitation declined" else "Call ended")
                    result?.code() in listOf(403,404,409) ->
                        terminal(id, "Call no longer available on this device")
                    result?.code() == 401 -> feedback.value = id to "Sign in again to check call status"
                    else -> retry = true
                }
            } catch (e: CancellationException) { throw e }
            catch (_: Exception) { retry = true }
        }
        retry
    }

    fun retry(id: Int) {
        store.edit().remove("attempts.$id").apply()
        resumeSync()
    }

    fun resumeSync() {
        login()?.let { scope.launch { if (reconcile(it)) schedule() } }
    }
}

class CallSyncJob : JobService() {
    private var work: Job? = null
    override fun onStartJob(params: JobParameters): Boolean {
        val login = CallRuntime.login() ?: return false
        work = CoroutineScope(Dispatchers.Main).launch {
            jobFinished(params, CallRuntime.reconcile(login))
        }
        return true
    }
    override fun onStopJob(params: JobParameters): Boolean {
        work?.cancel()
        return true
    }
}
