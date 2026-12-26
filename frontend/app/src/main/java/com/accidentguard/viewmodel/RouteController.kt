package com.accidentguard.viewmodel

import com.accidentguard.data.model.RouteQuery
import com.accidentguard.data.model.RouteState
import com.accidentguard.data.model.RouteStatus
import kotlinx.coroutines.Job
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.job

/** One authorized plan per screen. Only context changes, one recovery or a tap can fetch. */
class RouteController(
    private val now: () -> Long,
    private val fetch: suspend (RouteQuery, Boolean) -> RouteState
) {
    private val mutable = MutableStateFlow<Pair<RouteQuery, RouteState>?>(null)
    val state = mutable.asStateFlow()
    private var active: Job? = null
    private var received = 0L
    private var retryAt = 0L
    private var recovered = false

    // Age is only a projection. It never mutates the route or schedules I/O.
    fun visible(query: RouteQuery, current: Pair<RouteQuery, RouteState>?, offline: Boolean, at: Long = now()): RouteState {
        val plan = current?.takeIf { it.first == query }?.second
            ?: return RouteState(query.issue ?: RouteStatus.LOADING)
        val aged = plan.aged((at - received) / 1000)
        return if (offline && aged.snapshot != null) aged.copy(notice = RouteStatus.NETWORK) else aged
    }

    suspend fun open(query: RouteQuery, awaitRecovery: suspend () -> Unit) {
        observe(query)
        if (!recovered && mutable.value?.second?.canRecover == true) {
            awaitRecovery()
            observe(query, recovery = true)
        }
    }

    suspend fun observe(query: RouteQuery, refresh: Boolean = false, recovery: Boolean = false) {
        val previous = mutable.value?.takeIf { it.first == query }?.second
        if (previous == null) {
            if (refresh || recovery) return // obsolete action from another screen
            clear()
        } else {
            if (active?.isActive == true) return
            when {
                recovery -> {
                    if (recovered || previous.snapshot != null || !previous.canRecover) return
                    recovered = true
                }
                refresh -> {
                    if (now() < retryAt) {
                        if (previous.snapshot != null) mutable.value = query to previous.copy(notice = RouteStatus.COOLDOWN)
                        return
                    }
                }
                previous.status != RouteStatus.LOADING -> return
            }
        }
        val job = currentCoroutineContext().job
        active = job
        val held = previous?.takeIf { it.snapshot != null }
        try {
            mutable.value = query to (held?.copy(notice = RouteStatus.UPDATING)
                ?: RouteState(query.issue ?: RouteStatus.LOADING))
            if (query.issue != null) return
            // A retry without a snapshot should accept another reader's cached success.
            val result = fetch(query, refresh && held != null)
            currentCoroutineContext().ensureActive()
            if (active !== job) return
            val time = now()
            val next = when {
                result.snapshot != null -> {
                    if (result.snapshot.query != query) RouteState(RouteStatus.CHANGED)
                    else {
                        received = time
                        result
                    }
                }
                held != null && result.status in transient -> held.copy(notice = result.status)
                else -> result
            }
            retryAt = time + when {
                next.snapshot == null -> 5_000L
                refresh -> 30_000L
                else -> (30L - next.age).coerceAtLeast(0) * 1000
            }
            mutable.value = query to next
        } finally {
            if (active === job) active = null
        }
    }

    fun clear() {
        active?.cancel()
        active = null
        mutable.value = null
        recovered = false
        retryAt = 0
    }

    private val transient = setOf(RouteStatus.NETWORK, RouteStatus.TIMEOUT, RouteStatus.LIMITED,
        RouteStatus.UNAVAILABLE, RouteStatus.NOT_CONFIGURED, RouteStatus.SNAP)
}

private val RouteState.canRecover get() = status == RouteStatus.NETWORK || status == RouteStatus.TIMEOUT
