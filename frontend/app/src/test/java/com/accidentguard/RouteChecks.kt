package com.accidentguard

import com.accidentguard.data.model.*
import com.accidentguard.viewmodel.RouteController
import com.accidentguard.ui.components.MapCameraPolicy
import com.google.gson.Gson
import kotlinx.coroutines.*

/** Standalone JVM checks. No Android runtime, sockets, credentials or Retrofit instance. */
fun main() = runBlocking {
    val query = RouteQuery(1, 9, false, RoadPoint(0.0, 0.0), RoadPoint(0.01, 0.02), true)
    val response = Gson().fromJson("""
        {"status":"available","accident_id":1,"hospital_id":9,
         "source_kind":"hospital","destination_kind":"incident",
         "source":{"latitude":0,"longitude":0},"destination":{"latitude":0.01,"longitude":0.02},
         "geometry":{"type":"LineString","coordinates":[[0,0],[0.012,0.013],[0.02,0.01]]},
         "distance_m":3150,"duration_s":120,"calculated_at":"2026-01-01T00:00:00Z",
         "age_seconds":3,"fresh_for_seconds":60,"provider":"osrm"}
    """, RoutePayload::class.java)
    val plan = response.decode(query)
    check(plan.status == RouteStatus.READY && plan.points[1] == RoadPoint(0.013, 0.012))
    check(plan.distance == "3.15 km" && plan.duration == "2.0 min")
    check(!plan.aged(56).stale && plan.aged(57).stale)
    check(response.copy(ageSeconds = 300).decode(query).snapshot?.points == plan.points)
    check(plan.aged(57).snapshot === plan.snapshot)
    check(response.copy(seconds = null).decode(query).status == RouteStatus.UNAVAILABLE)
    check(response.copy(hospital = 2).decode(query).status == RouteStatus.CHANGED)
    check(response.copy(profile = "walking").decode(query).status == RouteStatus.CHANGED)
    check(response.copy(source = RoadPoint(1.0, 2.0)).decode(query).points.isEmpty())
    check(query.copy(source = RoadPoint(null, 0.0)).issue == RouteStatus.MISSING)
    check(response.copy(status = "unavailable", reason = "excessive_snap").decode(query).status == RouteStatus.SNAP)

    for (hospital in listOf(false, true)) {
        val key = query.copy(hospitalView = hospital, profile = "driving-car")
        val ors = response.copy(provider = "ors", profile = "driving-car", ageSeconds = 58)
        var time = 0L
        val requests = mutableListOf<Boolean>()
        var next = ors.decode(key)
        var wait: CompletableDeferred<Unit>? = null
        val routes = RouteController({ time }) { _, refresh ->
            requests += refresh
            wait?.await()
            next
        }
        fun shown(offline: Boolean = false) = routes.visible(key, routes.state.value, offline)
        routes.observe(key)
        val initial = checkNotNull(shown().snapshot)
        val camera = MapCameraPolicy()
        check(camera.shouldFit("1", true, 0))
        camera.exploring = true
        // Simulate 5 minutes of UI clock changes, repeated equal poll inputs and
        // camera events. Neither movement nor a connectivity transition fetches.
        repeat(301) { second ->
            time = second * 1000L
            if (second % 4 == 0) routes.observe(key.copy())
            val visible = shown(second in 15..25)
            check(visible.snapshot === initial && visible.points === initial.points)
            check(visible.distance == "3.15 km" && visible.duration == "2.0 min")
            check(visible.freshness.contains("outdated") == (second >= 2))
            check((visible.notice == RouteStatus.NETWORK) == (second in 15..25))
            check(!camera.shouldFit("1", true, 0))
        }
        check(camera.shouldFit("1", true, 1))
        check(camera.shouldFit("2", false, 0))
        routes.observe(key, recovery = true)
        check(requests == listOf(false))
        for (failure in listOf(RouteStatus.NETWORK, RouteStatus.TIMEOUT, RouteStatus.NOT_CONFIGURED,
                RouteStatus.UNAVAILABLE, RouteStatus.LIMITED)) {
            time += 30_000
            val gate = CompletableDeferred<Unit>()
            wait = gate
            next = RouteState(failure)
            val attempt = launch(start = CoroutineStart.UNDISPATCHED) { routes.observe(key, refresh = true) }
            check(shown().snapshot === initial && shown().notice == RouteStatus.UPDATING)
            routes.observe(key, refresh = true)
            gate.complete(Unit)
            attempt.join()
            check(shown().snapshot === initial && shown().notice == failure)
            repeat(8) { routes.observe(key, refresh = true) }
        }
        check(requests.size == 6)
        time += 30_000
        next = ors.copy(seconds = 180.0, ageSeconds = 0).decode(key)
        routes.observe(key, refresh = true)
        check(shown().duration == "3.0 min" && !shown().stale)
        check(shown().snapshot === next.snapshot)
        time += 30_000
        next = RouteState(RouteStatus.DENIED)
        routes.observe(key, refresh = true)
        check(shown().snapshot == null)
        for (changed in listOf(key.copy(incident = 2), key.copy(hospital = 10), key.copy(session = 1),
                key.copy(destination = RoadPoint(1.0, 2.0)), key.copy(source = RoadPoint(0.5, 1.5)),
                key.copy(profile = "driving"), key.copy(profile = "inactive"),
                key.copy(eligible = false), key.copy(destination = RoadPoint(null, null)))) {
            next = ors.decode(key)
            routes.observe(changed)
            routes.observe(key)
            check(shown().snapshot != null)
            check(routes.visible(changed, routes.state.value, false).points.isEmpty())
            val before = requests.size
            routes.observe(changed)
            check(requests.size - before == if (changed.issue == null) 1 else 0)
            check(routes.state.value?.second?.snapshot == null)
        }
        routes.clear()
        check(routes.state.value == null)
    }
    var retries = 0
    val failed = RouteController({ 0L }) { _, refresh ->
        check(!refresh)
        retries++
        RouteState(RouteStatus.TIMEOUT)
    }
    var backoffs = 0
    repeat(10) { failed.open(query) { backoffs++ } }
    check(backoffs == 1)
    check(retries == 2)
    val reconnect = CompletableDeferred<Unit>()
    var attempts = 0
    val recovering = RouteController({ 0L }) { _, _ ->
        if (++attempts == 1) RouteState(RouteStatus.NETWORK) else {
            yield()
            plan
        }
    }
    val waiting = launch(start = CoroutineStart.UNDISPATCHED) {
        recovering.open(query) { reconnect.await() }
    }
    check(attempts == 1 && recovering.state.value?.second?.snapshot == null)
    reconnect.complete(Unit)
    waiting.join()
    check(attempts == 2 && recovering.state.value?.second?.snapshot == plan.snapshot)
    recovering.open(query) { error("No retry for a usable route") }
    check(attempts == 2)

    // Deliberately return an old result even after cancellation. It must not win.
    val release = CompletableDeferred<Unit>()
    val controller = RouteController({ 0L }) { request, _ ->
        if (request == query) withContext(NonCancellable) { release.await(); plan }
        else RouteState(RouteStatus.NETWORK)
    }
    val first = launch(start = CoroutineStart.UNDISPATCHED) { controller.observe(query, false) }
    check(controller.state.value?.second?.status == RouteStatus.LOADING)
    val newer = query.copy(incident = 2)
    launch(start = CoroutineStart.UNDISPATCHED) { controller.observe(newer, false) }.join()
    release.complete(Unit)
    first.join()
    check(first.isCancelled)
    check(controller.state.value == (newer to RouteState(RouteStatus.NETWORK)))
    controller.clear()
    check(controller.state.value == null)
    println("PASS both roles: 300s persistence, visibility, requests, recovery, camera policy, invalidation and late responses")
}
