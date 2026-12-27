package com.accidentguard.data.service

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow

internal const val FIX_LIFETIME_NS = 15_000_000_000L

internal fun validCoordinates(lat: Double?, lon: Double?) =
    lat != null && lon != null && lat.isFinite() && lon.isFinite() &&
        lat in -90.0..90.0 && lon in -180.0..180.0

internal data class PhoneAccess(val permitted: Boolean, val precise: Boolean, val enabled: Boolean) {
    val ready get() = permitted && enabled
}

internal data class PhoneFix(
    val latitude: Double, val longitude: Double,
    val measuredNs: Long, val wallTimeMs: Long,
    val accuracy: Float?, val speedKmh: Float?
) {
    fun fresh(nowNs: Long) = measuredNs > 0 && nowNs - measuredNs in 0L..FIX_LIFETIME_NS
}

internal enum class Registration { IDLE, STARTING, REGISTERED, PAUSED, FAILED }

enum class PhoneStatus {
    PERMISSION, DISABLED, ACQUIRING, LIVE, APPROXIMATE, STALE, PAUSED, FAILURE, SIGN_IN
}

internal data class PhoneTracking(
    val access: PhoneAccess = PhoneAccess(false, false, false),
    val registration: Registration = Registration.IDLE,
    val fix: PhoneFix? = null,
    val lastMeasurementMs: Long? = null,
    val epoch: Long = 0L
) {
    val status get() = when {
        !access.permitted -> PhoneStatus.PERMISSION
        !access.enabled -> PhoneStatus.DISABLED
        registration == Registration.PAUSED -> PhoneStatus.PAUSED
        registration == Registration.FAILED -> PhoneStatus.FAILURE
        fix == null && lastMeasurementMs != null -> PhoneStatus.STALE
        fix == null -> PhoneStatus.ACQUIRING
        !access.precise -> PhoneStatus.APPROXIMATE
        else -> PhoneStatus.LIVE
    }
}

/** Main-thread owner of the single phone subscription shared by all screen ViewModels. */
internal class PhoneTracker(private val publish: (PhoneFix?) -> Unit) {
    private val mutable = MutableStateFlow(PhoneTracking())
    val state = mutable.asStateFlow()
    private val current get() = mutable.value
    var generation = 0L
        private set
    private var newestNs = 0L
    private var pending: PhoneFix? = null

    fun reset(access: PhoneAccess, registration: Registration, rejectThroughNs: Long) {
        generation++
        newestNs = maxOf(newestNs, rejectThroughNs)
        pending = null
        publish(null)
        mutable.value = PhoneTracking(access, registration, epoch = generation)
    }

    fun begin(access: PhoneAccess, retry: Boolean): Long? {
        if (!access.ready || current.registration == Registration.STARTING ||
            current.registration == Registration.REGISTERED) return null
        if (!retry && current.registration in setOf(Registration.FAILED, Registration.PAUSED)) return null
        reset(access, Registration.STARTING, 0)
        return generation
    }

    fun registered(id: Long, nowNs: Long) {
        if (id != generation || current.registration != Registration.STARTING) return
        mutable.value = current.copy(registration = Registration.REGISTERED)
        pending?.let { accept(id, it, nowNs) }
        pending = null
    }

    fun accept(id: Long, fix: PhoneFix, nowNs: Long) {
        if (id != generation || !fix.fresh(nowNs) || fix.measuredNs <= newestNs ||
            !validCoordinates(fix.latitude, fix.longitude)) return
        if (current.registration == Registration.STARTING) {
            if (fix.measuredNs > (pending?.measuredNs ?: 0)) pending = fix
            return
        }
        if (current.registration != Registration.REGISTERED) return
        newestNs = fix.measuredNs
        val accepted = fix.copy(
            accuracy = fix.accuracy?.takeIf { it.isFinite() && it >= 0 },
            speedKmh = fix.speedKmh?.takeIf { it.isFinite() && it >= 0 }
        )
        publish(accepted)
        mutable.value = current.copy(fix = accepted, lastMeasurementMs = accepted.wallTimeMs)
    }

    fun expire(nowNs: Long) {
        if (current.fix?.fresh(nowNs) == false) {
            publish(null)
            mutable.value = current.copy(fix = null)
        }
    }
}
