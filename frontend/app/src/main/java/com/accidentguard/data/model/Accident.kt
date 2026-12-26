package com.accidentguard.data.model

import com.google.gson.annotations.SerializedName

data class Accident(
    @SerializedName("id") val id: Long,
    @SerializedName("vehicle_id") val vehicleId: Long,
    @SerializedName("date_str") val dateStr: String,
    @SerializedName("time_str") val timeStr: String,
    @SerializedName("latitude") val latitude: Double?,
    @SerializedName("longitude") val longitude: Double?,
    @SerializedName("impact_g") val impactG: Float?,
    @SerializedName("request_id") val requestId: String? = null,
    @SerializedName("location_source") val locationSource: String? = null,
    @SerializedName("response_hospital_id") val hospitalId: Long? = null,
    @SerializedName("hospital_latitude") val hospitalLat: Double? = null,
    @SerializedName("hospital_longitude") val hospitalLon: Double? = null,
    @SerializedName("response_hospital") val hospitalName: String? = null,
    @SerializedName("ambulance_number") val ambulanceNumber: String? = null,
    @SerializedName("driver_name") val driverName: String? = null,
    @SerializedName("driver_phone") val driverPhone: String? = null,
    @SerializedName("eta_minutes") val etaMinutes: Int? = null,
    @SerializedName("dispatched_at") val dispatchedAt: String? = null,
    @SerializedName("admitted_at") val admittedAt: String? = null,
    @SerializedName("status") val status: String,
    @SerializedName("timestamp") val timestamp: String?,
    @SerializedName("call_session_id") val callSessionId: Int? = null,
    @SerializedName("livekit_token") val livekitToken: String? = null,
    @SerializedName("livekit_url") val livekitUrl: String? = null,
    val source: String = "backend",
    @SerializedName("route_profile") val routeProfile: String? = null
)
