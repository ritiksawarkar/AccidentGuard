package com.accidentguard.data.local

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import com.accidentguard.data.model.EmergencyHistoryEntry
import com.google.gson.Gson
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

// Best-effort offline snapshot, not an authoritative history database. No accident IDs.
internal object EmergencyHistoryCache {
    private const val PREFS = "emergency_history_cache_v1"
    private const val ALIAS = "accidentguard_history_cache_v1"
    private val gson = Gson()
    data class Snapshot(val scope: String, val savedAt: Long, val rows: List<EmergencyHistoryEntry>)
    private fun prefs(context: Context) = context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
    private fun key(create: Boolean): SecretKey? {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        if (!create) return null
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").apply {
            init(KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
        }.generateKey()
    }
    private fun slot(missed: Boolean) = if (missed) "missed" else "all"
    @Synchronized fun clear(context: Context) {
        runCatching { prefs(context).edit().clear().commit() }
        // Delete the key too: old ciphertext is unusable after a session change.
        runCatching { KeyStore.getInstance("AndroidKeyStore").apply { load(null) }.deleteEntry(ALIAS) }
    }
    @Synchronized fun read(context: Context, scope: String, missed: Boolean): Snapshot? = runCatching {
        val raw = prefs(context).getString(slot(missed), null) ?: return null
        val parts = raw.split(':', limit = 2)
        require(parts.size == 2)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key(false) ?: return null, GCMParameterSpec(128, Base64.decode(parts[0], Base64.NO_WRAP)))
        cipher.updateAAD((scope + slot(missed)).toByteArray(Charsets.UTF_8))
        val decoded = String(cipher.doFinal(Base64.decode(parts[1], Base64.NO_WRAP)), Charsets.UTF_8)
        val value = gson.fromJson(decoded, Snapshot::class.java)
        if (HistoryCachePolicy.usable(value.scope, scope, value.savedAt, System.currentTimeMillis()))
            value.copy(rows = value.rows.take(HistoryCachePolicy.MAX_ROWS).map { it.copy(accidentId = null, callbackTargets = null, participants = null, attempts = null, canCall = false) }) else null
    }.getOrNull()
    @Synchronized fun write(context: Context, scope: String, missed: Boolean, rows: List<EmergencyHistoryEntry>, savedAt: Long) {
        runCatching {
            val snapshot = Snapshot(scope, savedAt, rows.take(HistoryCachePolicy.MAX_ROWS).map { it.copy(accidentId = null, callbackTargets = null, participants = null, attempts = null, canCall = false) })
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.ENCRYPT_MODE, key(true) ?: return)
            cipher.updateAAD((scope + slot(missed)).toByteArray(Charsets.UTF_8))
            val encrypted = cipher.doFinal(gson.toJson(snapshot).toByteArray(Charsets.UTF_8))
            val raw = Base64.encodeToString(cipher.iv, Base64.NO_WRAP) + ":" + Base64.encodeToString(encrypted, Base64.NO_WRAP)
            prefs(context).edit().putString(slot(missed), raw).commit()
        }
    }
}
