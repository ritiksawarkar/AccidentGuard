package com.accidentguard.data.service

internal object MissedCallPolicy {
    private val terminal = setOf("ENDED", "FAILED", "EXPIRED", "ALL_CONTACTS_UNREACHABLE")
    fun shouldVerify(event: String, status: String, revision: Int, serverRevision: Int): Boolean =
        event in terminal && event == status && revision == serverRevision

    fun shouldNotify(expectedId: Int, id: Int, direction: String, outcome: String, unread: Boolean): Boolean =
        expectedId > 0 && expectedId == id && direction == "INCOMING" && outcome == "MISSED" && unread
}
