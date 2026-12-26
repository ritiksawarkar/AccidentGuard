package com.accidentguard

import com.accidentguard.data.model.Accident
import com.accidentguard.data.model.EmergencyAlert
import com.accidentguard.data.model.RoadPoint
import com.accidentguard.data.model.RouteQuery
import com.accidentguard.data.sync.LiveSyncHub
import com.google.gson.Gson
import okhttp3.ResponseBody.Companion.toResponseBody
import retrofit2.HttpException
import retrofit2.Response
import java.io.IOException

/** JVM checks against the integrated app's compiled incident sync, with no network or storage. */
fun main() {
    val hub = LiveSyncHub
    val accident = Gson().fromJson("""
        {"id":1,"vehicle_id":2,"status":"ambulance_dispatched","route_profile":"driving-car",
         "response_hospital_id":9,"hospital_latitude":0,"hospital_longitude":0,
         "latitude":0.01,"longitude":0.02,"date_str":"test","time_str":"test"}
    """, Accident::class.java).copy(source = "backend") // Same normalization as AccidentRepository.
    fun current(): RouteQuery {
        val entry = hub.syncedEmergencies.value.single()
        return RouteQuery(entry.backendAccidentId, entry.hospitalId, false,
            RoadPoint(entry.hospitalLat, entry.hospitalLon), RoadPoint(entry.latitude, entry.longitude),
            entry.hospitalStatus == "DISPATCHED", profile = entry.routeProfile,
            session = hub.routeSession.value.generation)
    }
    hub.syncFromBackendUserAccidents(listOf(accident))
    val initial = current()
    check(initial.profile == "driving-car" && initial.issue == null)
    val late = hub.beginPoll()
    repeat(75) {
        check(hub.acceptPoll(hub.beginPoll(), null))
        hub.syncFromBackendUserAccidents(listOf(accident.copy(driverName = "test-$it")))
        check(current() == initial)
    }
    check(!hub.acceptPoll(late, null))
    check(hub.acceptPoll(hub.beginPoll(), IOException()))
    check(hub.routeSession.value.offline && current() == initial)
    check(hub.acceptPoll(hub.beginPoll(), null))
    check(!hub.routeSession.value.offline && current() == initial)
    hub.syncFromBackendUserAccidents(listOf(accident.copy(routeProfile = "inactive")))
    check(current().issue != null)
    val beforeLogout = hub.beginPoll()
    hub.clear()
    check(!hub.acceptPoll(beforeLogout, null) && hub.syncedEmergencies.value.isEmpty())
    hub.syncFromBackendUserAccidents(listOf(accident))
    check(current().session != initial.session)
    hub.clear()
    val alert = Gson().fromJson("""
        {"id":3,"accident_id":1,"hospital_id":9,"status":"DISPATCHED","route_profile":"driving-car",
         "latitude":0.01,"longitude":0.02,"victim":{},"date_str":"test","time_str":"test"}
    """, EmergencyAlert::class.java)
    for (status in listOf(401, 403)) {
        hub.syncFromBackendHospitalAlerts(listOf(alert), "test", 0.0, 0.0)
        check(hub.syncedEmergencies.value.single().routeProfile == "driving-car")
        val revoked = HttpException(Response.error<Unit>(status, "".toResponseBody()))
        check(!hub.acceptPoll(hub.beginPoll(), revoked))
        check(hub.syncedEmergencies.value.isEmpty())
    }
    println("PASS incident polls, ordering, profile, connectivity, session invalidation and access revocation")
}
