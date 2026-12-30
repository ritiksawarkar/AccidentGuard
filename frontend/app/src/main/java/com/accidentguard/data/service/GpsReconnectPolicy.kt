package com.accidentguard.data.service

import java.text.SimpleDateFormat
import java.util.Locale
import java.util.TimeZone

/** Server seconds are truncated in GPS storage; never re-upload that same second. */
internal object GpsReconnectPolicy {
    fun capturedCutoff(value: String?): Long? {
        if (value == null || !Regex("""[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?Z""").matches(value)) return null
        return runCatching {
            val format = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss'Z'", Locale.US)
            format.timeZone = TimeZone.getTimeZone("UTC")
            format.isLenient = false
            format.parse(value.substring(0, 19) + "Z")!!.time + 999L
        }.getOrNull()
    }
    fun recoverableConflict(http: Int, code: String?) = http == 409 &&
        code in setOf("DUPLICATE_OR_OLD_SAMPLE", "OUT_OF_ORDER_LOCATION")
    fun nextSequence(local: Long, server: Long?): Long? =
        if (local in 1 until Long.MAX_VALUE && server != null && server in 0 until (Long.MAX_VALUE - 1))
            maxOf(local, server + 1L) else null
}
