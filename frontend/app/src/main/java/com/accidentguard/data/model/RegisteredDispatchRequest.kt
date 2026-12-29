package com.accidentguard.data.model

import com.google.gson.annotations.SerializedName

data class RegisteredDispatchRequest(

    @SerializedName("ambulance_id")
    val ambulanceId: Long,

    @SerializedName("request_id")
    val requestId: String
)
