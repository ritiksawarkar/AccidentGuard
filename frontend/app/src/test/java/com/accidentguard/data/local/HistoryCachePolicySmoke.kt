package com.accidentguard.data.local

fun main() {
    val a = HistoryCachePolicy.scope("login", "https://server/", 1, "token")!!
    check(a.length == 64)
    check(a == HistoryCachePolicy.scope("login", "https://server/", 1, "token"))
    check(a != HistoryCachePolicy.scope("other", "https://server/", 1, "token"))
    check(a != HistoryCachePolicy.scope("login", "https://other/", 1, "token"))
    check(a != HistoryCachePolicy.scope("login", "https://server/", 2, "token"))
    check(a != HistoryCachePolicy.scope("login", "https://server/", 1, "other"))
    check(HistoryCachePolicy.scope("login", "https://server/", 0, "token") == null)
    check(HistoryCachePolicy.scope("login", "https://server/", 1, "") == null)
    check(HistoryCachePolicy.usable(a, a, 1000, 1001))
    check(!HistoryCachePolicy.usable(a, "other", 1000, 1001))
    check(!HistoryCachePolicy.usable(a, a, 1000, 999))
    check(!HistoryCachePolicy.usable(a, a, 1000, 1001 + HistoryCachePolicy.MAX_AGE_MS))
    println("12 cache policy checks passed")
}
