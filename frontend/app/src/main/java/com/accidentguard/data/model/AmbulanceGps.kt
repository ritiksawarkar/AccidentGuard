package com.accidentguard.data.model

import com.google.gson.annotations.SerializedName

data class AmbulanceGpsUpload(

    @SerializedName("sequence_number")
    val sequenceNumber: Long,

    val latitude: Double,

    val longitude: Double,

    @SerializedName("accuracy_m")
    val accuracyM: Float,

    @SerializedName("speed_mps")
    val speedMps: Float?,

    @SerializedName("bearing_deg")
    val bearingDeg: Float?,

    @SerializedName("altitude_m")
    val altitudeM: Double?,

    @SerializedName("captured_at")
    val capturedAt: String,

    @SerializedName("is_mock")
    val isMock: Boolean
)
