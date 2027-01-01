package com.accidentguard

import com.accidentguard.data.model.*
import com.accidentguard.ui.contacts.*
import com.google.gson.Gson
import java.util.Calendar
import java.util.TimeZone

// Standalone JVM checks, following the other policy smoke tests in this module.
fun main() {
    val zone = TimeZone.getDefault()
    try {
        TimeZone.setDefault(TimeZone.getTimeZone("America/New_York"))
        val noon = Calendar.getInstance().apply {
            clear()
            set(2025, Calendar.MARCH, 9, 12, 0)
        }.timeInMillis
        val start = dayStart(noon)
        val today = HistoryFilters(range = RangeChoice.TODAY).request("", noon)
        check(today.start == start && today.end!! - start == 23L * 3600000)
        check(localTime(noon) == "12:00 pm" && localTime(start) == "12:00 am")
        check(dateLabel(start, start) == "Today" && dateLabel(start - 86400000, start) == "Yesterday")
        check(dateLabel(null, start) == "Date unavailable")
        val missed = EmergencyHistoryEntry(4, "INCOMING", "Test Member", "MISSED", noon,
            null, noon, noon + 5000, null, null, callKind = "EMERGENCY", attemptNumber = 2)
        check(missed.missed && missed.metadata() == "Emergency · Attempt 2")
        val outgoing = missed.copy(id = 3, direction = "OUTGOING", createdAtMs = start)
        check(!outgoing.missed && outgoing.statusLabel() == "Not answered")
        val groups = groupedCalls(listOf(outgoing, missed, outgoing.copy(id = 1, createdAtMs = start - 1), missed))
        check(groups.keys.toList() == listOf(start, dayStart(noon, -1)))
        check(groups[start]!!.map { it.id } == listOf(4, 3))
        val request = HistoryFilters(direction = "MISSED", range = RangeChoice.TODAY, kind = "RETRY").request(" meM ", noon)
        check(request.matchesSaved(missed) && !request.matchesSaved(outgoing))
        check(!request.matchesSaved(missed.copy(attemptNumber = 1)))
        check(!request.matchesSaved(missed.copy(createdAtMs = today.end)))
        val done = outgoing.copy(outcome = "COMPLETED", connectedAtMs = noon, endedAtMs = noon + 93000, observedSpanSeconds = 72)
        check(done.verified && done.spanLabel() == "1 min 12 sec")
        check(done.copy(observedSpanSeconds = -1).spanLabel() == null)
        check(done.copy(observedSpanSeconds = 94).spanLabel() == null)
        check(done.copy(connectedAtMs = null).statusLabel() == "Connection not verified")
        check(done.copy(outcome = "ENDED_UNVERIFIED").spanLabel() == null)
        check(callStatus("UNEXPECTED") == "Status unavailable")
        check(" Test Member ".initials() == "TM")
        check(retryDelay("45", noon) == 45000L && retryDelay(null, noon) == 60000L)
        check(retryDelay("Thu, 01 Jan 1970 00:02:00 GMT", 10000L) == 110000L)
        check(syncLabel(noon, noon + 300000) == "Last synced 5 minutes ago")
        val gson = Gson()
        check(gson.toJson(request).contains("\"start_ms\":$start"))
        val detail = gson.fromJson("""{"id":1,"peer_name":"Test group","direction":"OUTGOING",
            "outcome":"ENDED_UNVERIFIED","is_group":true,"participants":[{"name":"Test","user_id":3,"contact_id":8}],
            "attempts":[{"id":1,"attempt_number":2,"outcome":"ENDED_UNVERIFIED"}]}""", EmergencyHistoryEntry::class.java)
        check(detail.isGroup && !detail.canCall && detail.participants!!.single().contactId == 8L)
        check(detail.attempts!!.single().attemptNumber == 2)
        println("History presentation checks passed")
    } finally {
        TimeZone.setDefault(zone)
    }
}
