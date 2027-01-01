package com.accidentguard.data.model

import com.google.gson.annotations.SerializedName

data class RecordQuery(
    val text: String = "",
    val kind: String = "all",
    val outcome: String = "all",
    @SerializedName("vehicle_id") val vehicle: Long? = null,
    @SerializedName("start_ms") val start: Long? = null,
    @SerializedName("end_ms") val end: Long? = null,
    @SerializedName("before_id") val before: Long? = null,
    @SerializedName("location_ids") val locations: List<Long> = emptyList()
)

data class AccidentRecord(
    val id: Long,
    @SerializedName("occurred_ms") val occurred: Long?,
    @SerializedName("vehicle_id") val vehicleId: Long,
    val vehicle: String?,
    val registration: String?,
    val title: String,
    val kind: String,
    @SerializedName("location_available") val located: Boolean,
    val outcome: String,
    @SerializedName("outcome_label") val label: String,
    val response: String,
    val reported: Boolean,
    val latitude: Double? = null,
    val longitude: Double? = null
)

data class RecordVehicle(val id: Long, val name: String?, val registration: String?)
data class RecordPage(val rows: List<AccidentRecord>, val vehicles: List<RecordVehicle>, val more: Boolean)
data class ReportEvent(val title: String, val at: Long?, val note: String?, val state: String)
data class ReportFact(val label: String, val value: String?, val at: Long?)

data class AccidentReport(
    val record: AccidentRecord,
    @SerializedName("event_type") val eventType: String?,
    val cause: String?,
    val latitude: Double?,
    val longitude: Double?,
    val source: String?,
    @SerializedName("impact_g") val impact: Double?,
    val events: List<ReportEvent>,
    val hospitals: List<ReportFact>,
    val trips: List<ReportFact>,
    val notices: List<ReportFact>,
    val calls: List<EmergencyHistoryEntry>,
    @SerializedName("arrival_seconds") val arrival: Long?,
    @SerializedName("total_seconds") val total: Long?,
    @SerializedName("hospital_seconds") val hospitalTime: Long?,
    val editable: Boolean
)
