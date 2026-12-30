package com.accidentguard.ui.driver

/** Pure retry policy. Arrival validation and transitions stay on the backend. */
internal object ArrivalVerificationPolicy {
    const val GPS_WAIT_BUDGET_MS = 20_000L
    const val MAX_ATTEMPTS = 5
    const val MAX_ACK_AGE_MS = 10_000L

    fun isArrival(action: String): Boolean =
        action == "ARRIVE_AT_VICTIM" || action == "ARRIVE_AT_HOSPITAL"

    fun canRetry(httpStatus: Int, code: String?): Boolean =
        httpStatus == 409 && code in setOf(
            "GPS_UNAVAILABLE", "GPS_STALE", "GPS_ACCURACY_INSUFFICIENT"
        )

    fun freshAcknowledgedFix(
        running: Boolean, status: String, accuracy: Float?,
        uploadElapsedMs: Long?, afterElapsedMs: Long, nowElapsedMs: Long
    ): Boolean = running && status == "UPLOADED" && accuracy != null &&
        accuracy.isFinite() && accuracy > 0f && accuracy <= 30f &&
        uploadElapsedMs != null && uploadElapsedMs > afterElapsedMs &&
        nowElapsedMs - uploadElapsedMs in 0L..MAX_ACK_AGE_MS

    fun failureMessage(code: String?, httpStatus: Int): String = when (code) {
        "GPS_UNAVAILABLE", "GPS_STALE", "GPS_ACCURACY_INSUFFICIENT" ->
            "Arrival not yet verified. GPS could not provide a reliable fresh fix. " +
                "Contact hospital dispatch for authorized assisted verification if available. " +
                "Do not delay patient care because of the app."
        "OUTSIDE_ARRIVAL_RADIUS" ->
            "Arrival cannot be verified at this location. Check that you are at the assigned destination. " +
                "If you are already there, contact hospital dispatch to check the destination."
        "MOCK_LOCATION", "GPS_IDENTITY_MISMATCH", "GPS_ASSIGNMENT_CHANGED",
        "GPS_GENERATION_CHANGED", "GPS_FUTURE_TIMESTAMP", "GPS_COORDINATES_INVALID",
        "DRIVER_NOT_AUTHORIZED" ->
            "GPS or driver authorization could not be verified. Refresh rescue and contact hospital dispatch."
        "DESTINATION_UNAVAILABLE" -> "Assigned destination unavailable. Contact hospital dispatch."
        else -> "Arrival not confirmed by server (HTTP $httpStatus). Refresh rescue before trying again."
    }
}
