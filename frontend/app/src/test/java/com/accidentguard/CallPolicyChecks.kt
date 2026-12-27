package com.accidentguard

import com.accidentguard.data.model.*
import com.accidentguard.data.service.*
import com.google.gson.Gson

/** Standalone JVM checks. No Android process, transport, or media provider. */
fun main() {
    val gson = Gson()
    val invite = gson.fromJson("""{
        "id": 8,
        "accident_id": 10,
        "victim_user_id": 1,
        "livekit_room_name": "unit",
        "status": "RINGING",
        "revision": 1,
        "server_time_ms": 1000,
        "expires_at_ms": 36000,
        "participants": [
                {
                        "user_id": 1,
                        "full_name": "Caller",
                        "participant_role": "victim",
                        "status": "PENDING",
                        "id": 1,
                        "invited_at": "2026-12-27T12:00:00"
                },
                {
                        "user_id": 2,
                        "full_name": "Responder",
                        "participant_role": "responder",
                        "status": "RINGING",
                        "id": 2,
                        "invited_at": "2026-12-27T12:00:00"
                }
        ],
        "created_at": "2026-12-27T12:00:00",
        "invitation_started_at": "2026-12-27T12:00:00"
}""",
        EmergencyCallSession::class.java)
    var passed = 0
    fun verify(label: String, valid: Boolean) {
        check(valid) { label }
        passed++
    }
    verify("eligible", invite.invitationMillis(2) == 35000L)
    verify("caller", invite.peerName(2) == "Caller")
    verify("wrong recipient", invite.invitationMillis(3) == 0L)
    verify("victim", invite.invitationMillis(1) == 0L && invite.canJoin(1))
    verify("premature token", !invite.canJoin(2))
    verify("expired", invite.copy(serverTime = 36000).invitationMillis(2) == 0L)
    verify("no clock", invite.copy(serverTime = null).invitationMillis(2) == 0L)
    verify("ttl cap", invite.copy(expiresAt = 100000).invitationMillis(2) == 35000L)
    verify("rejected", invite.copy(participants = listOf(invite.participants.last().copy(status = "REJECTED")))
        .invitationMillis(2) == 0L)
    val selected = invite.copy(status = "CONNECTING", winningContactUserId = 2)
    val response = gson.fromJson(gson.toJson(mapOf("session" to selected)), CallAcceptResponse::class.java)
    verify("accept wrapper", response.session == selected && selected.connectedAt == null)
    verify("winner", selected.canJoin(2) && selected.peerName(1) == "Responder")
    verify("loser", !selected.canJoin(3))
    verify("no ringing", selected.invitationMillis(2) == 0L)
    verify("unknown", !selected.copy(status = "UNKNOWN").canJoin(1))
    for (status in listOf("ENDED","CANCELLED","EXPIRED","FAILED","ALL_CONTACTS_UNREACHABLE")) {
        val ended = selected.copy(status = status)
        verify(status, status in closedCalls && !ended.canJoin(1) && !ended.canJoin(2) && ended.invitationMillis(2) == 0L)
    }
    val request = AccidentCreateRequest(12L, "a".repeat(32), null, null, null, null)
    val payload = gson.toJson(request)
    verify("SOS retry", gson.fromJson(payload, AccidentCreateRequest::class.java) == request)
    verify("no invented metrics", "impact_g" !in payload && "latitude" !in payload && "longitude" !in payload)
    verify("no false connection", !outcome("CONNECTING").startsWith("Connected"))
    println("PASS $passed call policy and contract checks")
}
