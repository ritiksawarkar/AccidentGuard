package com.accidentguard.data.service

fun main() {
    val p = MissedCallPolicy
    check(p.shouldVerify("EXPIRED", "EXPIRED", 3, 3))
    check(p.shouldVerify("ALL_CONTACTS_UNREACHABLE", "ALL_CONTACTS_UNREACHABLE", 2, 2))
    check(p.shouldVerify("FAILED", "FAILED", 4, 4))
    check(p.shouldVerify("ENDED", "ENDED", 4, 4))
    check(!p.shouldVerify("INVITATION", "EXPIRED", 1, 2))
    check(!p.shouldVerify("CANCELLED", "CANCELLED", 2, 2))
    check(!p.shouldVerify("EXPIRED", "EXPIRED", 2, 3))
    check(!p.shouldVerify("FAILED", "ENDED", 2, 2))
    check(p.shouldNotify(1, 1, "INCOMING", "MISSED", true))
    check(!p.shouldNotify(1, 2, "INCOMING", "MISSED", true))
    check(!p.shouldNotify(1, 1, "OUTGOING", "MISSED", true))
    check(!p.shouldNotify(1, 1, "INCOMING", "MISSED", false))
    check(!p.shouldNotify(1, 1, "INCOMING", "ANSWERED_ELSEWHERE", true))
    check(!p.shouldNotify(1, 1, "INCOMING", "REJECTED", true))
    check(!p.shouldNotify(1, 1, "INCOMING", "CANCELLED", true))
    println("15 missed-call notification policy checks passed")
}
