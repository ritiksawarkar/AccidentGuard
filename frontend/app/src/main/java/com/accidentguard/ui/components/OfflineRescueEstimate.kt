package com.accidentguard.ui.components

import com.accidentguard.data.service.NavigationDisplayFix
import com.google.gson.JsonObject

/** Only the already-authorized, unexpired in-memory route is accepted by the caller. */
internal fun offlineRescueEstimate(route: JsonObject?, fix: NavigationDisplayFix?,
    previousPercent: Double?): OfflineRouteProgress? {
    if (route == null || fix == null || !fix.qualityStable || fix.rawAccuracyM > 30f) return null
    return runCatching {
        val coordinates=route.getAsJsonObject("geometry").getAsJsonArray("coordinates")
        if (coordinates.size() !in 2..15000) return@runCatching null
        val points=coordinates.map {
            val pair=it.asJsonArray
            if (pair.size()!=2) return@runCatching null
            OfflinePoint(pair[1].asDouble,pair[0].asDouble)
        }
        val steps=runCatching {
            val rows=route.getAsJsonArray("navigation_steps")
            if (rows==null || rows.size()>2000) emptyList() else rows.map {
                val step=it.asJsonObject; val pair=step.getAsJsonArray("way_points")
                OfflineStep(pair[0].asInt,pair[1].asInt,step.get("type").asInt,step.get("instruction").asString)
            }
        }.getOrDefault(emptyList())
        OfflineRouteProjection.estimate(points,route.get("distance_m").asDouble,
            route.get("duration_seconds").asDouble,OfflinePoint(fix.rawLatitude,fix.rawLongitude),
            fix.rawAccuracyM.toDouble(),previousPercent,steps)
    }.getOrNull()
}
