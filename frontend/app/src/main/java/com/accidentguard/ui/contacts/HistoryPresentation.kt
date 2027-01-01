package com.accidentguard.ui.contacts

import com.accidentguard.data.model.EmergencyHistoryEntry
import com.accidentguard.data.model.HistorySearch
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale
import java.util.TimeZone

internal val directions = linkedMapOf("ALL" to "All", "MISSED" to "Missed", "INCOMING" to "Incoming", "OUTGOING" to "Outgoing")
internal val callTypes = linkedMapOf("ALL" to "All types", "EMERGENCY" to "Emergency calls", "CALLBACK" to "Callbacks", "RETRY" to "Automatic retries")
internal val outcomes = linkedMapOf(
    "ALL" to "All statuses", "COMPLETED" to "Completed", "MISSED" to "Missed call",
    "UNANSWERED" to "Not answered", "REJECTED" to "Declined", "CANCELLED" to "Cancelled",
    "ENDED_UNVERIFIED" to "Connection not verified", "ANSWERED_ELSEWHERE" to "Answered by another contact",
    "FAILED" to "Call failed"
)

internal fun callStatus(code: String) = when (code) {
    "EXPIRED" -> "Not answered"
    "CONNECTED" -> "Connected"
    "CONNECTING" -> "Connecting"
    "RINGING" -> "Ringing"
    "ALL" -> "Status unavailable"
    else -> outcomes[code] ?: "Status unavailable"
}

internal val EmergencyHistoryEntry.missed get() = direction == "INCOMING" && outcome == "MISSED"
internal val EmergencyHistoryEntry.verified get() = outcome in setOf("COMPLETED", "CONNECTED") &&
    connectedAtMs != null && connectedAtMs > 0 && (endedAtMs == null || endedAtMs >= connectedAtMs)

internal fun EmergencyHistoryEntry.statusLabel() = when {
    outcome == "MISSED" && !missed -> "Not answered"
    outcome in setOf("COMPLETED", "CONNECTED") && !verified -> "Connection not verified"
    else -> callStatus(outcome)
}

internal fun EmergencyHistoryEntry.spanLabel(): String? {
    // First to last simultaneous LiveKit presence. Never infer duration from acceptance or end.
    val value = observedSpanSeconds ?: return null
    if (!verified || connectedAtMs == null || endedAtMs == null || value <= 0 ||
        value > (endedAtMs - connectedAtMs) / 1000) return null
    val seconds = value % 60
    return listOfNotNull(if (value >= 60) "${value / 60} min" else null,
        if (seconds > 0) "$seconds sec" else null).joinToString(" ")
}

internal fun attemptLabel(number: Int?): String =
    number?.takeIf { it > 0 }?.let { "Emergency · Attempt $it" } ?: "Emergency"

internal fun EmergencyHistoryEntry.metadata(): String {
    val kind = if (callKind == "CALLBACK") "Callback" else attemptLabel(attemptNumber)
    return when {
        missed -> kind
        verified -> spanLabel()?.let { "${if (callKind == "CALLBACK") "Callback" else "Connected"} · $it observed" }
            ?: if (callKind == "CALLBACK") "Callback · Connected" else "Connected"
        else -> statusLabel()
    }
}

internal fun String.initials() = trim().split(Regex("\\s+")).filter { it.isNotBlank() }.take(2)
    .joinToString("") { it.take(1).uppercase(Locale.getDefault()) }

internal enum class RangeChoice(val label: String) {
    ANY("All time"), TODAY("Today"), YESTERDAY("Yesterday"), WEEK("Last 7 days"),
    MONTH("Last 30 days"), CUSTOM("Custom date range")
}

internal data class HistoryFilters(
    val direction: String = "ALL",
    val range: RangeChoice = RangeChoice.ANY,
    val from: Long? = null,
    val through: Long? = null,
    val kind: String = "ALL",
    val status: String = "ALL"
) {
    fun request(text: String, now: Long = System.currentTimeMillis()): HistorySearch {
        val start = when (range) {
            RangeChoice.ANY -> null
            RangeChoice.TODAY -> dayStart(now)
            RangeChoice.YESTERDAY -> dayStart(now, -1)
            RangeChoice.WEEK -> dayStart(now, -6)
            RangeChoice.MONTH -> dayStart(now, -29)
            RangeChoice.CUSTOM -> from?.let { dayStart(it) }
        }
        val end = when (range) {
            RangeChoice.ANY -> null
            RangeChoice.YESTERDAY -> dayStart(now)
            RangeChoice.CUSTOM -> through?.let { dayStart(it, 1) }
            else -> dayStart(now, 1)
        }
        return HistorySearch(text.trim(), direction, kind, status, start, end)
    }
}

// Calendar days, not fixed 24-hour intervals. Handles API 24 and DST changes.
internal fun dayStart(ms: Long, offset: Int = 0): Long = Calendar.getInstance().apply {
    timeInMillis = ms
    set(Calendar.HOUR_OF_DAY, 0)
    set(Calendar.MINUTE, 0)
    set(Calendar.SECOND, 0)
    set(Calendar.MILLISECOND, 0)
    add(Calendar.DAY_OF_MONTH, offset)
}.timeInMillis

internal fun localTime(ms: Long?) = ms?.takeIf { it > 0 }?.let {
    SimpleDateFormat("h:mm a", Locale.ENGLISH).format(Date(it)).lowercase(Locale.ENGLISH)
} ?: "Time unavailable"

internal fun fullDate(ms: Long?) = ms?.takeIf { it > 0 }?.let {
    SimpleDateFormat("d MMMM yyyy", Locale.getDefault()).format(Date(it))
} ?: "Date unavailable"

internal fun dateLabel(day: Long?, today: Long) = when (day) {
    today -> "Today"
    dayStart(today, -1) -> "Yesterday"
    else -> fullDate(day)
}

internal fun groupedCalls(rows: List<EmergencyHistoryEntry>) =
    rows.distinctBy { it.id }.sortedWith(compareByDescending<EmergencyHistoryEntry> { it.createdAtMs }.thenByDescending { it.id })
        .groupBy { it.createdAtMs?.takeIf { ms -> ms > 0 }?.let { ms -> dayStart(ms) } }

internal fun syncLabel(ms: Long, now: Long): String {
    val minutes = (now - ms) / 60000
    return when {
        ms > now -> "Last synced ${fullDate(ms)} · ${localTime(ms)}"
        minutes < 1 -> "Last synced just now"
        minutes == 1L -> "Last synced 1 minute ago"
        minutes < 60 -> "Last synced $minutes minutes ago"
        else -> "Last synced ${fullDate(ms)} · ${localTime(ms)}"
    }
}

internal fun retryDelay(header: String?, now: Long): Long {
    header?.trim()?.toLongOrNull()?.takeIf { it >= 0 }?.let {
        return it.coerceIn(1, (Long.MAX_VALUE - now) / 1000) * 1000
    }
    val date = runCatching {
        SimpleDateFormat("EEE, dd MMM yyyy HH:mm:ss zzz", Locale.US).apply {
            timeZone = TimeZone.getTimeZone("GMT")
        }.parse(header ?: "")?.time
    }.getOrNull()
    return date?.let { (it - now).coerceAtLeast(1000L) } ?: 60000L
}

internal fun HistorySearch.matchesSaved(row: EmergencyHistoryEntry): Boolean {
    if (direction != "ALL" && !(direction == "MISSED" && row.missed) && row.direction != direction) return false
    if (kind != "ALL" && row.callKind != kind && !(kind == "RETRY" && (row.attemptNumber ?: 0) > 1)) return false
    if (status != "ALL" && row.outcome != status) return false
    if (start != null && (row.createdAtMs == null || row.createdAtMs < start)) return false
    if (end != null && (row.createdAtMs == null || row.createdAtMs >= end)) return false
    val retry = if ((row.attemptNumber ?: 0) > 1) "Automatic retry" else ""
    return listOf(row.peerName, row.direction, row.statusLabel(), row.callKind.orEmpty(), row.metadata(), retry)
        .any { it.contains(text, ignoreCase = true) }
}
