package com.accidentguard

import com.accidentguard.data.service.*
import com.accidentguard.ui.location.*
import com.accidentguard.data.model.Accident
import com.accidentguard.data.model.Hospital
import com.accidentguard.viewmodel.SearchCenter
import com.accidentguard.viewmodel.MapRefreshPolicy

/** Standalone JVM checks. Boundary inputs stay in this test, with no Android, network or GPS provider. */
fun main() {
    val precise = PhoneAccess(permitted = true, precise = true, enabled = true)
    val approximate = precise.copy(precise = false)
    val noPermission = approximate.copy(permitted = false)
    val disabled = precise.copy(enabled = false)
    val ns = 60_000_000_000L
    val zero = PhoneFix(0.0, 0.0, ns, 1000L, null, 0f)
    var shared: PhoneFix? = null
    val tracker = PhoneTracker { shared = it }
    val state = tracker.state
    check(state.value.status == PhoneStatus.PERMISSION)
    check(tracker.begin(noPermission, false) == null)
    tracker.reset(disabled, Registration.IDLE, 0)
    check(state.value.status == PhoneStatus.DISABLED)
    check(tracker.begin(disabled, false) == null)

    val id = checkNotNull(tracker.begin(precise, false))
    check(tracker.begin(precise, false) == null)
    check(state.value.status == PhoneStatus.ACQUIRING)
    check(state.value.registration == Registration.STARTING)
    tracker.accept(id, zero, ns)
    check(state.value.fix == null && shared == null)
    tracker.registered(id, ns + 1)
    check(state.value.status == PhoneStatus.LIVE)
    check(state.value.fix == zero && shared == zero)
    check(tracker.begin(precise, true) == null)
    check(state.value.fix?.speedKmh == 0f && state.value.fix?.accuracy == null)

    check(validCoordinates(-90.0, 180.0) && validCoordinates(90.0, -180.0))
    check(!validCoordinates(null, 0.0) && !validCoordinates(0.0, null))
    for (bad in listOf(Double.NaN, Double.NEGATIVE_INFINITY, Double.POSITIVE_INFINITY, 181.0, -181.0)) {
        check(!validCoordinates(bad, 0.0) && !validCoordinates(0.0, bad))
    }
    val later = zero.copy(measuredNs = ns + 100)
    for (bad in listOf(later.copy(latitude = 91.0), later.copy(longitude = Double.NaN),
            later.copy(measuredNs = ns - 1), later.copy(measuredNs = ns + 101),
            later.copy(measuredNs = ns, speedKmh = 1f))) {
        tracker.accept(id, bad, ns + 100)
        check(state.value.fix == zero && shared == zero)
    }
    tracker.accept(id, later.copy(accuracy = Float.NaN, speedKmh = -1f), ns + 100)
    check(state.value.fix == later.copy(speedKmh = null))
    tracker.expire(later.measuredNs + FIX_LIFETIME_NS)
    check(state.value.status == PhoneStatus.LIVE)
    val expired = later.measuredNs + FIX_LIFETIME_NS + 1
    tracker.expire(expired)
    check(state.value.status == PhoneStatus.STALE && state.value.fix == null && shared == null)
    check(state.value.lastMeasurementMs == later.wallTimeMs)
    tracker.accept(id, later.copy(measuredNs = expired - FIX_LIFETIME_NS), expired + 1)
    check(state.value.status == PhoneStatus.STALE)
    tracker.accept(id, later.copy(measuredNs = expired, accuracy = 5f), expired)
    check(state.value.fix?.accuracy == 5f)

    tracker.reset(precise, Registration.PAUSED, expired)
    check(state.value.status == PhoneStatus.PAUSED && shared == null)
    repeat(8) { check(tracker.begin(precise, false) == null) }
    val next = checkNotNull(tracker.begin(approximate, true))
    tracker.registered(id, expired + 1)
    tracker.accept(id, later.copy(measuredNs = expired + 1), expired + 1)
    check(state.value.registration == Registration.STARTING && shared == null)
    tracker.registered(next, expired + 1)
    tracker.accept(next, later.copy(measuredNs = expired), expired + 1)
    check(shared == null)
    tracker.accept(next, later.copy(measuredNs = expired + 1), expired + 1)
    check(state.value.status == PhoneStatus.APPROXIMATE)
    tracker.reset(noPermission, Registration.IDLE, expired + 1)
    check(shared == null && state.value.status == PhoneStatus.PERMISSION)

    val failed = checkNotNull(tracker.begin(precise, true))
    tracker.reset(precise, Registration.FAILED, expired + 2)
    tracker.registered(failed, expired + 3)
    check(state.value.status == PhoneStatus.FAILURE && tracker.begin(precise, false) == null)
    check(tracker.begin(precise, true) != null)
    println("PASS registration, pause, late callbacks, permission, accuracy, zero values and silent expiry")

    val gate = MapRefreshPolicy()
    check(gate.begin(null, 0, false)?.history == true)
    check(gate.begin(zero, 0, true) == null)
    gate.finish()
    check(gate.begin(null, 1, false) == null)
    check(gate.begin(zero, 2, false)?.nearby == SearchCenter(0.0, 0.0))
    repeat(20) { check(gate.begin(zero, 10, true) == null) }
    gate.finish()
    // No list-size trigger. Five short moves accumulate relative to the request origin.
    repeat(50) { check(gate.begin(zero, 1000L + it, false) == null) }
    for (step in 1..4) {
        check(gate.begin(zero.copy(latitude = step * 0.001), 2000L * step, false) == null)
    }
    val moved = zero.copy(latitude = 0.005)
    check(gate.begin(moved, 10002, false) == null)
    check(gate.deferredMs(moved, 10002) == 20_000L)
    check(gate.begin(moved, 30002, false)?.nearby == SearchCenter(0.005, 0.0))
    gate.finish()
    check(gate.begin(moved, 100000, false) == null)
    check(gate.begin(moved, 100001, true)?.nearby == SearchCenter(0.005, 0.0))
    gate.finish()
    check(gate.begin(moved, 100002, true) == null)
    val query = MapRefreshPolicy().begin(moved.copy(latitude = 0.0054321, longitude = -0.000801), 100001, false)
    check(query?.history == true && query.nearby == SearchCenter(0.005, -0.001))
    println("PASS initial fix, history race, movement, cooldown, empty results and overlap prevention")

    fun incident(id: Long, status: String) = Accident(id, 1, "", "", 0.0, 0.0, null,
        status = status, timestamp = null)
    val incidents = listOf(incident(1, "pending"), incident(1, "cancelled"), incident(2, "emergency_sent"),
        incident(2, "emergency_sent"), incident(3, "ambulance_dispatched"), incident(4, "patient_admitted"),
        incident(5, "COMPLETED"), incident(6, "REJECTED"), incident(7, "unknown"),
        incident(8, "pending").copy(latitude = Double.NaN), incident(9, "pending"), incident(0, "pending"))
    val pins = incidentPins(incidents, saved = false)
    check(pins.size == 8 && pins.map { it.id }.distinct().size == 8)
    check(pins.filter { it.kind == PinKind.ACTIVE }.map { it.id } == listOf(2L, 3L, 9L))
    check(incidentPins(incidents, true).none { it.title == "Active emergency" })
    val facility = Hospital(id = 1, latitude = 0.0, longitude = 0.0,
        availableAmbulances = 0, totalAmbulances = 2)
    val hospitals = hospitalPins(listOf(facility, facility, facility.copy(id = 2, isActive = false),
        facility.copy(id = 3, latitude = null), facility.copy(id = 4, availableAmbulances = 3),
        facility.copy(source = "osm"), facility.copy(id = 5, availableAmbulances = null)), false)
    check(hospitals.size == 4 && hospitals.count { it.kind == PinKind.REGISTERED } == 3)
    check(hospitals.single { it.kind == PinKind.FACILITY }.detail.contains("OpenStreetMap"))
    check(hospitals.count { "Reported available" in it.detail } == 1)
    check("Reported available" !in hospitalPins(listOf(facility), true).single().detail)
    println("PASS status allowlist, stable IDs, valid pin counts, facility origin and reported fleet availability")

    val camera = PhoneCamera()
    check(camera.follow(0, 200, true, false, false) == PhoneCamera.Move.NONE)
    check(camera.follow(200, 0, true, false, true) == PhoneCamera.Move.NONE)
    check(camera.follow(200, 200, false, false, false) == PhoneCamera.Move.NONE)
    check(camera.follow(200, 200, true, false, false) == PhoneCamera.Move.STREET)
    repeat(25) {
        check(camera.follow(200, 200, true, false, false) == PhoneCamera.Move.CENTER)
        check(camera.follow(200, 200, true, true, false) == PhoneCamera.Move.NONE)
    }
    check(camera.follow(200, 200, true, true, true) == PhoneCamera.Move.STREET)
    check(camera.follow(200, 200, true, false, false) == PhoneCamera.Move.CENTER)
    println("PASS layout guard, initial zoom, manual exploration, recenter and subsequent follow")
}
