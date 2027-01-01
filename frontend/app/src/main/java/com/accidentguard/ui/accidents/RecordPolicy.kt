package com.accidentguard.ui.accidents

import com.accidentguard.data.model.*
import com.accidentguard.data.local.HistoryCachePolicy
import com.accidentguard.ui.contacts.dayStart
import java.text.ParsePosition
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

internal val recordTypes = linkedMapOf("all" to "All events", "accident" to "Vehicle accidents",
    "manual_sos" to "Manual SOS", "false_alarm" to "False alarms", "test" to "Test emergencies")
internal val recordOutcomes = linkedMapOf("all" to "All outcomes", "active" to "Active", "pending" to "Awaiting response",
    "resolved" to "Resolved", "cancelled" to "Cancelled", "incomplete" to "Response incomplete", "unavailable" to "Status unavailable")
internal val causes = linkedMapOf("skid" to "Vehicle skidded", "collision" to "Collision with another vehicle",
    "overturned" to "Vehicle overturned", "obstacle" to "Hit a road obstacle", "other" to "Other reported cause",
    "false_alarm" to "False accident alert", "unspecified" to "Prefer not to specify")
internal val ranges = linkedMapOf(0 to "All time", 1 to "Today", 7 to "Last 7 days",
    30 to "Last 30 days", 90 to "Last 90 days", -1 to "Custom date range")

internal data class RecordFilters(
    val kind: String = "all", val outcome: String = "all", val vehicle: Long? = null,
    val days: Int = 0, val from: Long? = null, val through: Long? = null
) {
    val quick get() = when {
        outcome == "cancelled" -> "cancelled"
        kind in listOf("accident", "manual_sos") -> kind
        else -> "all"
    }
    fun select(item: String) = copy(kind = if (item == "cancelled") "all" else item,
        outcome = if (item == "cancelled") "cancelled" else if (outcome == "cancelled") "all" else outcome)
    val advanced get() = vehicle != null || days != 0 || kind in listOf("test", "false_alarm") ||
        outcome !in listOf("all", "cancelled") || (outcome == "cancelled" && kind != "all")
    val valid get() = days != -1 || (from != null && through != null && from <= through)

    fun query(value: String, places: Map<Long, Place>, now: Long = System.currentTimeMillis()): RecordQuery {
        val text = value.trim()
        val day = searchDay(text, now)
        val first = if (days == -1) from?.let { dayStart(it) } else if (days > 0) dayStart(now, 1 - days) else null
        val last = if (days == -1) through?.let { dayStart(it, 1) } else if (days > 0) dayStart(now, 1) else null
        val ids = if (text.isEmpty() || day != null) emptyList() else places.filterValues {
            it.fresh(now) && it.terms.any { field -> field.contains(text, ignoreCase = true) }
        }.keys.take(250)
        return RecordQuery(if (day == null) text else "", kind, outcome, vehicle,
            listOfNotNull(day, first).maxOrNull(), listOfNotNull(day?.let { dayStart(it, 1) }, last).minOrNull(),
            locations = ids)
    }
}

private fun searchDay(text: String, now: Long): Long? {
    if (text.equals("today", true)) return dayStart(now)
    if (text.equals("yesterday", true)) return dayStart(now, -1)
    if (text.length < 6 || text.none(Char::isDigit)) return null
    for (locale in setOf(Locale.getDefault(), Locale.ENGLISH)) {
        for (pattern in listOf("yyyy-MM-dd", "d/M/yyyy", "d MMMM yyyy", "d MMM yyyy")) {
            val position = ParsePosition(0)
            val parsed = SimpleDateFormat(pattern, locale).apply { isLenient = false }.parse(text, position)
            if (parsed != null && position.index == text.length && parsed.time >= 0) return dayStart(parsed.time)
        }
    }
    return null
}

internal fun RecordQuery.matches(r: AccidentRecord): Boolean {
    if (kind != "all" && kind != r.kind || outcome != "all" && outcome != r.outcome) return false
    if (vehicle != null && vehicle != r.vehicleId) return false
    if (start != null && (r.occurred == null || r.occurred < start)) return false
    if (end != null && (r.occurred == null || r.occurred >= end)) return false
    return r.id in locations || text.removePrefix("#") == r.id.toString() ||
        listOfNotNull(r.vehicle, r.registration, r.title, r.label, r.outcome, r.kind).any { it.contains(text, true) }
}

internal fun recordGroups(rows: List<AccidentRecord>) = rows.distinctBy { it.id }
    .sortedWith(compareByDescending<AccidentRecord> { it.occurred }.thenByDescending { it.id })
    .groupBy { it.occurred?.takeIf { time -> time > 0 }?.let { time -> dayStart(time) } }

internal fun eventTime(ms: Long?) = ms?.takeIf { it > 0 }?.let {
    SimpleDateFormat("h:mm a", Locale.getDefault()).format(Date(it))
} ?: "Time not recorded"

internal fun formatElapsed(seconds: Long?): String {
    if (seconds == null || seconds < 0) return "Not recorded"
    return listOfNotNull((seconds / 86400).takeIf { it > 0 }?.let { if (it == 1L) "1 day" else "$it days" },
        (seconds / 3600 % 24).takeIf { it > 0 }?.let { "$it hr" },
        (seconds / 60 % 60).takeIf { it > 0 }?.let { "$it min" },
        (seconds % 60).takeIf { it > 0 || seconds == 0L }?.let { "$it sec" }).joinToString(" ")
}

internal fun coordinatesValid(lat: Double?, lon: Double?) =
    lat != null && lon != null && lat in -90.0..90.0 && lon in -180.0..180.0

internal data class Place(val label: String?, val terms: List<String>, val saved: Long, val failures: Int = 0) {
    fun fresh(now: Long) = now - saved in 0..HistoryCachePolicy.MAX_AGE_MS
    fun canTry(now: Long) = !fresh(now) || (label == null && failures < 3 &&
        now - saved >= if (failures == 1) 60000L else 300000L)
}

internal fun formatPlace(road: String?, area: String?, city: String?, region: String?, country: String?,
                         now: Long, previous: Place? = null): Place {
    val terms = listOfNotNull(road, area, city, region, country).map { it.trim().take(96) }
        .filter { it.isNotBlank() && !it.equals("null", true) }.distinctBy { it.lowercase(Locale.ROOT) }
    if (terms.isEmpty()) return Place(null, emptyList(), now, (previous?.takeIf { it.fresh(now) }?.failures ?: 0) + 1)
    val second = city?.trim()?.takeIf { it.isNotEmpty() && !it.equals(terms[0], true) && it in terms } ?: terms.getOrNull(1)
    return Place(listOfNotNull(terms[0], second).joinToString(", "), terms, now)
}

internal fun AccidentRecord.place(places: Map<Long, Place>) = if (!located) "Location unavailable"
    else places[id]?.takeIf { it.fresh(System.currentTimeMillis()) }?.label ?: "Location recorded"
