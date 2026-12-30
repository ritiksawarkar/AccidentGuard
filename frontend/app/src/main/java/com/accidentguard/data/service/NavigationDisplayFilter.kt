package com.accidentguard.data.service

import kotlin.math.*

/** Display-only estimate. Never use for GPS uploads, geofences or custody verification. */
data class NavigationDisplayFix(
    val latitude: Double, val longitude: Double, val rawAccuracyM: Float,
    val elapsedMs: Long, val qualityStable: Boolean,
    val rawLatitude: Double = latitude, val rawLongitude: Double = longitude
)

internal class NavigationDisplayFilter {
    private var fix: NavigationDisplayFix? = null
    private var variance = 0.0
    private var good = 0
    private var bad = 0
    private var stable = false

    fun clear() { fix = null; variance = 0.0; good = 0; bad = 0; stable = false }

    fun update(lat: Double, lon: Double, accuracy: Float, elapsedMs: Long,
               speedMps: Float?): NavigationDisplayFix? {
        if (!lat.isFinite() || !lon.isFinite() || lat !in -90.0..90.0 ||
            lon !in -180.0..180.0 || !accuracy.isFinite() || accuracy <= 0f ||
            accuracy > 100f || elapsedMs < 0L) { clear(); return null }
        var previous = fix
        if (previous != null && elapsedMs <= previous.elapsedMs) return previous
        if (previous != null && elapsedMs - previous.elapsedMs > 15_000L) {
            clear(); previous = null
        }
        // Two strong samples enter stable display; two weak samples leave it.
        // This flag is not a security decision, and raw accuracy stays visible.
        if (accuracy <= 30f) { good = (good + 1).coerceAtMost(2); bad = 0 }
        else if (accuracy > 45f) { bad = (bad + 1).coerceAtMost(2); good = 0 }
        else { good = 0; bad = 0 }
        if (good >= 2) stable = true
        if (bad >= 2) stable = false
        val measurement = max(5.0, accuracy.toDouble()).pow(2)
        if (previous == null) {
            variance = measurement
            return NavigationDisplayFix(lat, lon, accuracy, elapsedMs, stable).also { fix = it }
        }
        val dt = (elapsedMs - previous.elapsedMs) / 1000.0
        val speed = speedMps?.takeIf { it.isFinite() && it in 0f..100f }?.toDouble()
        val dlon = ((lon - previous.longitude + 540.0) % 360.0) - 180.0
        val dx = dlon * 111195.0 * cos(Math.toRadians(previous.latitude))
        val dy = (lat - previous.latitude) * 111195.0
        val jump = hypot(dx, dy)
        // Reset instead of dragging a marker behind a genuinely moving vehicle.
        // The filter does not extrapolate positions when there is no GPS fix.
        if (jump > max(100.0, (speed ?: 20.0) * dt + 3.0 * accuracy)) {
            clear(); variance = measurement
            return NavigationDisplayFix(lat, lon, accuracy, elapsedMs, false).also { fix = it }
        }
        val process = max(3.0, speed ?: 12.0) * dt
        variance += process * process
        val gain = variance / (variance + measurement)
        variance = max(1.0, (1.0 - gain) * variance)
        val filteredLon = ((previous.longitude + gain * dlon + 540.0) % 360.0) - 180.0
        return NavigationDisplayFix(previous.latitude + gain * (lat - previous.latitude),
            filteredLon, accuracy, elapsedMs, stable, lat, lon).also { fix = it }
    }
}
