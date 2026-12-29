package com.accidentguard.data.model

import com.google.gson.annotations.SerializedName

data class RegisteredAmbulance(
    val id: Long,

    @SerializedName("hospital_id")
    val hospitalId: Long,

    @SerializedName("registration_number")
    val registrationNumber: String,

    @SerializedName("display_name")
    val displayName: String?,

    @SerializedName("ambulance_type")
    val ambulanceType: String,

    @SerializedName("fleet_status")
    val fleetStatus: String,

    @SerializedName("is_active")
    val isActive: Boolean,

    @SerializedName("driver_user_id")
    val driverUserId: Long?,

    @SerializedName("driver_assigned")
    val driverAssigned: Boolean,

    @SerializedName("driver_name")
    val driverName: String? = null,
    @SerializedName(value = "connectivity_status", alternate = ["connectivity"])
    val connectivity: String?,

    @SerializedName("dispatch_ready")
    val dispatchReady: Boolean
)

data class RegisterAmbulanceRequest(
    @SerializedName("registration_number")
    val registrationNumber: String,

    @SerializedName("display_name")
    val displayName: String,

    @SerializedName("ambulance_type")
    val ambulanceType: String
)

data class UpdateRegisteredAmbulanceRequest(
    @SerializedName("display_name")
    val displayName: String,

    @SerializedName("ambulance_type")
    val ambulanceType: String,

    @SerializedName("fleet_status")
    val fleetStatus: String
)
