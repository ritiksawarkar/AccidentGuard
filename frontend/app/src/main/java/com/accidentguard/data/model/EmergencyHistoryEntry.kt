package com.accidentguard.data.model

import com.google.gson.annotations.SerializedName

data class EmergencyHistoryEntry(
    val id: Int,
    val direction: String,
    @SerializedName("peer_name") val peerName: String,
    val outcome: String,
    @SerializedName("created_at_ms") val createdAtMs: Long?,
    @SerializedName("connected_at_ms") val connectedAtMs: Long?,
    @SerializedName("accepted_at_ms") val acceptedAtMs: Long?,
    @SerializedName("ended_at_ms") val endedAtMs: Long?,
    @SerializedName("observed_span_seconds") val observedSpanSeconds: Long?,
    @SerializedName("accident_id") val accidentId: Int?,
    val unread: Boolean = false,
    @SerializedName("call_kind") val callKind: String? = null,
    @SerializedName("attempt_number") val attemptNumber: Int? = null,
    @SerializedName("workflow_root_id") val workflowRootId: Int? = null,
    @SerializedName("callback_targets") val callbackTargets: List<HistoryCallbackTarget>? = null
)

data class HistoryCallbackTarget(@SerializedName("user_id") val userId: Int, val name: String)
data class HistoryCallbackRequest(@SerializedName("target_user_id") val targetUserId: Int, @SerializedName("request_id") val requestId: String)

data class EmergencyHistoryAccident(
    @SerializedName("accident_id") val accidentId: Int,
    val status: String,
    @SerializedName("occurred_at_ms") val occurredAtMs: Long?,
    @SerializedName("location_source") val locationSource: String?,
    @SerializedName("impact_g") val impactG: Double?
)

data class EmergencyUnreadCount(val count: Int)
data class EmergencyHistoryRead(val read: Boolean)
