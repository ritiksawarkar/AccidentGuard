package com.accidentguard.data.service

import com.accidentguard.data.model.EmergencyCallSession

internal val openCalls = setOf("RINGING", "CONNECTING", "CONNECTED")
internal val closedCalls = setOf("ENDED", "CANCELLED", "EXPIRED", "FAILED", "ALL_CONTACTS_UNREACHABLE")

internal fun EmergencyCallSession.canJoin(uid: Long) =
    status in openCalls && uid > 0 && (victimUserId.toLong() == uid ||
        (winningContactUserId?.toLong() == uid && status != "RINGING"))

internal fun EmergencyCallSession.invitationMillis(uid: Long): Long {
    if (status != "RINGING" || uid <= 0 || victimUserId.toLong() == uid ||
        winningContactUserId != null || participants.none {
            it.userId.toLong() == uid && it.participantRole == "responder" && it.status == "RINGING"
        }) return 0
    return ((expiresAt ?: return 0) - (serverTime ?: return 0)).coerceIn(0, 35000)
}

internal fun EmergencyCallSession.peerName(uid: Long): String {
    val peer = if (victimUserId.toLong() == uid) (winningContactUserId ?: callbackTargetId) else victimUserId
    return participants.firstOrNull { it.userId == peer }?.fullName?.takeIf { it.isNotBlank() }
        ?: if (peer == null) "Emergency contacts" else "Name unavailable"
}

internal fun outcome(status: String?, reason: String? = null) = when (status) {
    "ENDED" -> "Call ended"
    "CANCELLED" -> "Emergency cancelled"
    "EXPIRED" -> "Invitation expired"
    "FAILED" -> if (reason == "All invitations declined") "All invitations declined" else "Call failed"
    "ALL_CONTACTS_UNREACHABLE" -> "No reachable paired contacts"
    "RINGING" -> "Inviting eligible contacts"
    "CONNECTING" -> "Responder selected · connecting audio"
    "CONNECTED" -> "Room active · checking audio"
    else -> "Call status unavailable"
}
