package com.accidentguard.viewmodel

import com.accidentguard.data.service.PhoneFix
import kotlin.math.*

internal data class SearchCenter(val latitude: Double, val longitude: Double)
internal data class MapRequest(val history: Boolean, val nearby: SearchCenter?)

/** A successful empty list is still a completed request. Never use list size as a trigger. */
internal class MapRefreshPolicy {
    private var historyRequested = false
    private var lastRequest: SearchCenter? = null
    private var nextAutomaticMs = 0L
    private var nextManualMs = 0L
    private var busy = false

    fun begin(fix: PhoneFix?, nowMs: Long, manual: Boolean): MapRequest? {
        if (busy || manual && nowMs < nextManualMs) return null
        val initial = lastRequest == null
        val nearby = fix?.takeIf {
            manual || initial || (nowMs >= nextAutomaticMs && moved(it))
        }?.let {
            // The 10 km directory query needs only a neighborhood. Retain
            // the exact query center, never the full phone measurement.
            SearchCenter(round(it.latitude * 1000) / 1000, round(it.longitude * 1000) / 1000)
        }
        val history = manual || !historyRequested || (!initial && nearby != null)
        if (!history && nearby == null) return null
        busy = true
        if (manual) nextManualMs = nowMs + 3000L
        historyRequested = true
        if (nearby != null) {
            lastRequest = nearby
            nextAutomaticMs = nowMs + 30_000L
        }
        return MapRequest(history, nearby)
    }

    fun finish() { busy = false }

    fun deferredMs(fix: PhoneFix?, nowMs: Long): Long? {
        if (busy || fix == null || nextAutomaticMs <= nowMs || !moved(fix)) return null
        return nextAutomaticMs - nowMs
    }

    // Geographic displacement only. This is never displayed as a road distance.
    private fun moved(fix: PhoneFix): Boolean {
        val from = lastRequest ?: return false
        val lat = Math.toRadians(from.latitude)
        val nextLat = Math.toRadians(fix.latitude)
        val dLon = Math.toRadians(fix.longitude - from.longitude)
        val a = sin((nextLat - lat) / 2).pow(2) + cos(lat) * cos(nextLat) * sin(dLon / 2).pow(2)
        return 12_742_000 * asin(sqrt(a.coerceIn(0.0, 1.0))) >= 500
    }
}
