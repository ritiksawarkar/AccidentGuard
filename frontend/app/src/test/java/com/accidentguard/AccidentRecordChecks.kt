package com.accidentguard

import com.accidentguard.data.model.*
import com.accidentguard.ui.accidents.*
import com.accidentguard.ui.contacts.*
import com.google.gson.Gson
import java.util.*

/** Explicit JVM main like HistoryPresentationChecks. No system geocoder or network used. */
fun main() {
    var passed = 0
    fun expect(ok: Boolean) { check(ok); passed++ }
    val old = TimeZone.getDefault()
    try {
        TimeZone.setDefault(TimeZone.getTimeZone("America/New_York"))
        val now = Calendar.getInstance().apply { clear(); set(2026, Calendar.MARCH, 8, 12, 0) }.timeInMillis
        val day = dayStart(now)
        val place = formatPlace("Test Road", "West", "Test City", "Test City", null, now)
        val stored = mapOf(5L to place)
        expect(place.label == "Test Road, Test City")
        expect(place.terms.size == 3)
        expect(!place.canTry(now + 60))
        expect(place.canTry(now + 86400001))
        val fail = formatPlace(null, null, null, "", null, now)
        expect(fail.label == null && !fail.canTry(now+59000) && fail.canTry(now+60000))
        val twice = formatPlace(null, null, null, "", null, now+60000, fail)
        expect(!twice.canTry(now+359999) && twice.canTry(now+360000))
        val third = formatPlace(null, null, null, null, null, now+360000, twice)
        expect(!third.canTry(now+4000000))
        expect(!coordinatesValid(Double.NaN, 3.0) && !coordinatesValid(0.0, 181.0) && !coordinatesValid(null, 1.0))
        expect(coordinatesValid(0.0, 0.0))
        val r = AccidentRecord(5, now, 3, "Test car", "QA 010", "Manual SOS request", "manual_sos", true,
            "cancelled", "Cancelled", "Emergency cancelled", false)
        val rows = listOf(r.copy(id=1, occurred=day-1), r, r.copy(id=3, occurred=day), r, r.copy(id=2, occurred=null))
        expect(recordGroups(rows).keys.toList() == listOf(day, dayStart(day,-1), null))
        expect(recordGroups(rows)[day]!!.map { it.id } == listOf(5L,3L))
        expect(recordGroups(emptyList()).isEmpty())
        expect(r.place(emptyMap()) == "Location recorded")
        expect(r.copy(located=false).place(stored) == "Location unavailable")
        val base = RecordFilters()
        val today = base.query("8 March 2026", stored, now)
        expect(today.start == day && today.end!!-day == 23*3600000L)
        expect(today.matches(r) && !today.matches(rows[0]))
        expect(base.query("wEsT", stored, now).locations == listOf(5L))
        expect(base.query("road", stored, now).matches(r))
        expect(!base.query("road", stored, now+86400005).matches(r))
        for (text in listOf("TEST CAR","010","SOS","cancelled","#5")) expect(base.query(text,stored,now).matches(r))
        expect(!base.select("accident").query("",stored,now).matches(r))
        expect(base.select("manual_sos").query("",stored,now).matches(r))
        expect(base.select("cancelled").query("",stored,now).matches(r))
        expect(!base.copy(vehicle=4).query("",stored,now).matches(r))
        expect(!base.copy(days=-1,from=now,through=day).valid)
        expect(base.copy(days=-1,from=day,through=day).query("",stored,now).matches(r))
        expect(base.copy(days=7,kind="manual_sos",outcome="cancelled").advanced)
        expect(formatElapsed(-1) == "Not recorded" && formatElapsed(null) == "Not recorded")
        expect(formatElapsed(0) == "0 sec" && formatElapsed(3601) == "1 hr 1 sec")
        expect(formatElapsed(62) == "1 min 2 sec")
        expect(formatElapsed(90000) == "1 day 1 hr" && formatElapsed(172801) == "2 days 1 sec")
        expect(retryDelay("20",now) == 20000L)
        val page = RecordPage(listOf(r), emptyList(), false)
        val saved = RecordSnapshot("a", SavedPage(page,now), places=stored)
        expect(saved.current("a",now).page?.page == page && saved.current("a",now).places == stored)
        expect(saved.current("b",now).page == null && saved.current("b",now).places.isEmpty())
        expect(saved.current("a",now+86400001).page == null)
        val gson = Gson()
        expect(gson.toJson(today.copy(before=5)).contains("\"before_id\":5"))
        val report = gson.fromJson("""{"record":${gson.toJson(r)},"events":[{"title":"Registered","at":1,"state":"done"},
            {"title":"Cancelled","at":2,"state":"cancelled"}],"calls":[],"arrival_seconds":62,
            "trips":[],"hospitals":[],"notices":[],"editable":false}""", AccidentReport::class.java)
        expect(report.record.title == r.title && report.arrival == 62L && report.hospitalTime == null)
        expect(report.events.map { it.at } == listOf(1L,2L))
        expect(report.calls.isEmpty() && report.latitude == null && !report.editable)
        println("PASS $passed accident record checks")
    } finally { TimeZone.setDefault(old) }
}
