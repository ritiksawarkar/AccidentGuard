package com.accidentguard.ui.components

import com.google.gson.JsonObject
import java.util.Locale
import kotlin.math.ceil

internal data class RescueEstimate(val eta: String, val etaLabel: String, val distance: String, val distanceLabel: String)

internal fun rescueEstimate(data: JsonObject?, route: JsonObject?, online: Boolean,
    offline: OfflineRouteProgress? = null): RescueEstimate {
    fun value(row: JsonObject?, key: String): Double? = row?.get(key)
        ?.takeIf { it.isJsonPrimitive }?.asString?.toDoubleOrNull()
        ?.takeIf { it.isFinite() && it >= 0 }
    fun text(key: String): String? = data?.get(key)?.takeIf { it.isJsonPrimitive }?.asString
    fun duration(seconds: Double?): String = seconds?.let {
        if (it < 60) "${ceil(it).toInt()} sec" else "${ceil(it / 60).toInt()} min"
    } ?: "--"
    fun distance(meters: Double?): String = meters?.let {
        if (it < 1000) "${kotlin.math.round(it).toInt()} m" else String.format(Locale.US, "%.2f km", it / 1000)
    } ?: "--"
    if (route == null) return RescueEstimate("--", "ETA unavailable", "--", "Distance unavailable")
    val liveEta = value(data, "eta_seconds")
    val liveDistance = value(data, "remaining_distance_m")
    if (online && liveEta != null && liveDistance != null)
        return RescueEstimate(duration(liveEta), "Estimated ETA", distance(liveDistance), "Remaining distance")
    if (online && text("display_eta_type") == "APPROXIMATE") {
        val approxEta = value(data, "display_eta_seconds")
        val approxDistance = value(data, "display_remaining_distance_m")
        if (approxEta != null && approxDistance != null)
            return RescueEstimate("~" + duration(approxEta), "Approximate ETA", "~" + distance(approxDistance), "Approx. remaining")
    }
    if (!online && offline != null)
        return RescueEstimate("~" + duration(offline.etaSeconds), "Cached ETA (not live)",
            "~" + distance(offline.remainingM), "Cached remaining")
    if (!online && liveEta != null && liveDistance != null)
        return RescueEstimate(duration(liveEta), "Last estimated ETA (not live)",
            distance(liveDistance), "Last estimated distance")
    val plannedEta = value(data, "planned_duration_seconds") ?: value(route, "duration_seconds")
    val plannedDistance = value(data, "planned_distance_m") ?: value(route, "distance_m")
    return RescueEstimate(duration(plannedEta), "Planned time (not live)", distance(plannedDistance), "Original route distance")
}
