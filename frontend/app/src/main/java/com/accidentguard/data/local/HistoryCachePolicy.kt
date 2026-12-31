package com.accidentguard.data.local

import java.security.MessageDigest

internal object HistoryCachePolicy {
    const val MAX_ROWS = 50
    const val MAX_AGE_MS = 24L * 60 * 60 * 1000
    fun scope(login: String, server: String, userId: Long, token: String): String? {
        if (login.isBlank() || server.isBlank() || userId <= 0 || token.isBlank()) return null
        val fields = listOf(login, server, userId.toString(), token)
        val encoded = fields.joinToString("") { "${it.length}:$it" }
        return MessageDigest.getInstance("SHA-256").digest(encoded.toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it.toInt() and 0xff) }
    }
    fun usable(savedScope: String, currentScope: String, savedAt: Long, now: Long): Boolean =
        savedScope == currentScope && savedAt > 0 && now >= savedAt && now - savedAt <= MAX_AGE_MS
}
