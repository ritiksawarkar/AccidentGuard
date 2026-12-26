package com.accidentguard.data.model

import com.google.gson.annotations.SerializedName
import java.util.Locale

data class RoadPoint(val latitude: Double?, val longitude: Double?) {
    val valid get() = latitude != null && longitude != null &&
        latitude in -90.0..90.0 && longitude in -180.0..180.0
}

data class RouteQuery(
    val incident: Long?, val hospital: Long?, val hospitalView: Boolean,
    val source: RoadPoint, val destination: RoadPoint, val eligible: Boolean,
    val sourceKind: String = "hospital", val profile: String? = null,
    val session: Long = 0
) {
    val issue: RouteStatus? get() = when {
        !eligible || incident == null || incident <= 0 || profile == "inactive" -> RouteStatus.UNAVAILABLE
        hospital == null || hospital <= 0 -> RouteStatus.NO_HOSPITAL
        !source.valid || !destination.valid -> RouteStatus.MISSING
        else -> null
    }
}

data class LineGeometry(val type: String?, val coordinates: List<List<Double?>?>?)

data class RoutePayload(
    @SerializedName("accident_id") val incident: Long?,
    @SerializedName("hospital_id") val hospital: Long?,
    @SerializedName("source_kind") val sourceKind: String?,
    @SerializedName("destination_kind") val destinationKind: String?,
    val source: RoadPoint?, val destination: RoadPoint?,
    val status: String?, val reason: String?, val provider: String?,
    val geometry: LineGeometry?,
    @SerializedName("distance_m") val meters: Double?,
    @SerializedName("duration_s") val seconds: Double?,
    @SerializedName("calculated_at") val calculatedAt: String?,
    @SerializedName("age_seconds") val ageSeconds: Long?,
    @SerializedName("fresh_for_seconds") val freshFor: Long?,
    val profile: String? = null
) {
    fun decode(query: RouteQuery): RouteState {
        val invalid = RouteState(RouteStatus.UNAVAILABLE)
        if (incident != query.incident || query.issue != null) return RouteState(RouteStatus.CHANGED)
        if (reason == "no_assignment") return RouteState(RouteStatus.NO_HOSPITAL)
        if (reason == "missing_coordinates" || reason == "invalid_coordinates") return RouteState(RouteStatus.MISSING)
        if (hospital != query.hospital || sourceKind != query.sourceKind || destinationKind != "incident" ||
            source != query.source || destination != query.destination ||
            (query.profile != null && profile != query.profile)) return RouteState(RouteStatus.CHANGED)
        if (status == "unavailable") return RouteState(when (reason) {
            "not_configured", "invalid_configuration" -> RouteStatus.NOT_CONFIGURED
            "no_route" -> RouteStatus.NO_ROAD
            "excessive_snap" -> RouteStatus.SNAP
            "timeout" -> RouteStatus.TIMEOUT
            "rate_limited", "daily_limit", "busy" -> RouteStatus.LIMITED
            "provider_auth" -> RouteStatus.NOT_CONFIGURED
            else -> RouteStatus.UNAVAILABLE
        })
        if (status != "available" || provider == null) return invalid
        // Older servers omitted profile. Both supported adapters have one fixed car profile.
        val expected = when (provider) {
            "ors" -> "driving-car"
            "osrm" -> "driving"
            else -> return invalid
        }
        if (profile != null && profile != expected) return RouteState(RouteStatus.CHANGED)
        if (geometry?.type != "LineString" || meters == null || seconds == null ||
            !meters.isFinite() || meters < 0 || !seconds.isFinite() || seconds < 0 ||
            calculatedAt.isNullOrBlank() || ageSeconds == null || ageSeconds < 0 ||
            freshFor == null || freshFor !in 1L..3600L) return invalid
        val pairs = geometry.coordinates ?: return invalid
        if (pairs.size !in 2..15000) return invalid
        val points = pairs.map { pair ->
            if (pair == null || pair.size != 2) return invalid
            RoadPoint(pair[1], pair[0]).also { if (!it.valid) return invalid }
        }
        return RouteState(RouteStatus.READY, RouteSnapshot(query, provider, expected, points,
            meters, seconds, calculatedAt, ageSeconds, freshFor))
    }
}

enum class RouteStatus(val message: String) {
    LOADING("Calculating road route…"), READY("Planned road route"),
    UNAVAILABLE("Road route unavailable"), NETWORK("Connection unavailable"),
    MISSING("Hospital or incident GPS unavailable"), NO_HOSPITAL("No assigned hospital location"),
    NOT_CONFIGURED("Routing provider unavailable"), TIMEOUT("Routing timed out"),
    LIMITED("Routing capacity reached · try later"),
    NO_ROAD("No connecting road route found"), SNAP("Road too far from a recorded location"),
    CHANGED("Route locations or profile changed"), DENIED("Route access unavailable"),
    UPDATING("Updating route…"), COOLDOWN("Please wait before recalculating")
}

/** Complete, validated plan. Never persisted to disk or shared across login sessions. */
data class RouteSnapshot(
    val query: RouteQuery, val provider: String, val profile: String, val points: List<RoadPoint>,
    val meters: Double, val seconds: Double, val calculatedAt: String,
    val initialAge: Long, val freshFor: Long
)

data class RouteState(
    val status: RouteStatus, val snapshot: RouteSnapshot? = null,
    val age: Long = snapshot?.initialAge ?: 0, val notice: RouteStatus? = null
) {
    val points get() = snapshot?.points.orEmpty()
    val provider get() = snapshot?.provider
    val stale get() = snapshot != null && age >= snapshot.freshFor
    fun aged(elapsedSeconds: Long) = if (snapshot == null) this
        else copy(age = snapshot.initialAge + elapsedSeconds.coerceAtLeast(0))

    val distance get() = snapshot?.meters?.let {
        if (it < 1000) String.format(Locale.US, "%.0f m", it)
        else String.format(Locale.US, "%.2f km", it / 1000)
    } ?: "Unavailable"
    val duration get() = snapshot?.seconds?.let {
        if (it < 60) String.format(Locale.US, "%.0f s", it)
        else String.format(Locale.US, "%.1f min", it / 60)
    } ?: "Unavailable"
    val freshness get() = if (snapshot == null) status.message else buildString {
        append(if (age < 60) "Calculated ${age}s ago" else "Calculated ${age / 60} min ago")
        if (stale) append(" · May be outdated")
        notice?.let { append("\n${if (it == RouteStatus.UNAVAILABLE) "Update unavailable" else it.message}") }
    }
    val summary get() = if (snapshot != null)
        "Road $distance · Est. travel $duration\n$freshness" else status.message
}
