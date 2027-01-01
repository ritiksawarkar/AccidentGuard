package com.accidentguard.data.local

import android.content.Context
import android.content.SharedPreferences
import com.accidentguard.data.api.RetrofitClient
import com.accidentguard.data.model.Hospital
import com.accidentguard.data.service.LocationService
import com.accidentguard.data.sync.LiveSyncHub

/**
 * Manages JWT tokens, user sessions, and server configuration.
 * Note: Migration to EncryptedSharedPreferences is planned for improved security.
 */
class TokenManager(context: Context) {
    private val app = context.applicationContext
    private val prefs: SharedPreferences = context.getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE)

    init {
        // Always synchronize Retrofit with the current configured server URL.
        RetrofitClient.updateBaseUrl(getServerUrl())
    }

    companion object {
        private const val PREF_NAME = "accident_guard_prefs"
        private const val KEY_JWT_TOKEN = "jwt_token"
        private const val KEY_USER_ROLE = "user_role"
        private const val KEY_USER_NAME = "user_name"
        private const val KEY_USER_EMAIL = "user_email"
        private const val KEY_USER_PHONE = "user_phone"
        private const val KEY_USER_ID = "user_id"

        private const val KEY_HOSPITAL_CITY = "hospital_city"
        private const val KEY_HOSPITAL_ADDRESS = "hospital_address"
        private const val KEY_HOSPITAL_TOTAL_AMB = "hospital_total_amb"
        private const val KEY_HOSPITAL_AVAIL_AMB = "hospital_avail_amb"

        private const val KEY_THEME_MODE = "theme_mode"
        private const val KEY_LANGUAGE = "language"
        private const val KEY_SERVER_URL = "server_url"

        // Security Settings
        private const val KEY_BIOMETRIC_ENABLED = "biometric_enabled"
        private const val KEY_2FA_ENABLED = "two_fa_enabled"
        private const val KEY_LAST_LOGIN_TIME = "last_login_time"

        internal fun hasUserSession(context: Context): Boolean {
            val saved = context.getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE)
            return !LiveSyncHub.accessRejected && saved.getString(KEY_USER_ROLE, null) == "user" &&
                !saved.getString(KEY_JWT_TOKEN, null).isNullOrBlank()
        }
    }

    // All login, logout, role and server changes share this boundary. Invalidate
    // the callback owner before announcing the new session to map observers.
    fun loginInstance(): String = prefs.getString("login_instance", null) ?: java.util.UUID.randomUUID().toString()
        .also { prefs.edit().putString("login_instance", it).apply() }

    fun installation(): String = prefs.getString("installation", null) ?: java.util.UUID.randomUUID().toString()
        .also { prefs.edit().putString("installation", it).apply() }

    private fun invalidateSession() {
        prefs.edit().putString("login_instance", java.util.UUID.randomUUID().toString()).apply()
        EmergencyHistoryCache.clear(app)
        app.getSharedPreferences("private_accident_records_v1", Context.MODE_PRIVATE).edit().clear().apply()
        com.accidentguard.data.service.CallRuntime.invalidate(app)
        LocationService.endSession(app)
        com.accidentguard.data.service.AmbulanceGpsService.stop(app)
        LiveSyncHub.clear()
    }

    // --------------------------------------------------
    // SERVER URL MANAGEMENT
    // --------------------------------------------------

    fun getServerUrl(): String {
        val savedUrl = prefs.getString(KEY_SERVER_URL, null)

        // Migrate old temporary Cloudflare Quick Tunnel URLs or expired domains.
        val isOldQuickTunnel = savedUrl
            ?.contains(".trycloudflare.com", ignoreCase = true) == true
        val isDeadDomain = savedUrl
            ?.contains("api.ritiksawarkar.me", ignoreCase = true) == true

        val normalizedSavedUrl = if (!savedUrl.isNullOrBlank() && !isOldQuickTunnel && !isDeadDomain) {
            normalizeServerUrl(savedUrl)
        } else {
            ""
        }

        val serverUrl = normalizedSavedUrl.ifEmpty {
            RetrofitClient.DEFAULT_BASE_URL
        }

        // Save the migrated/default URL for future app launches.
        if (savedUrl != serverUrl) {
            prefs.edit()
                .putString(KEY_SERVER_URL, serverUrl)
                .apply()
        }

        return serverUrl
    }

    /**
     * Validates and saves a new server URL.
     * Rejects invalid formats to prevent API failures.
     */
    fun setServerUrl(url: String) {
        val formattedUrl = normalizeServerUrl(url)

        if (formattedUrl.isNotEmpty()) {
            if (formattedUrl != getServerUrl()) clear()
            prefs.edit()
                .putString(KEY_SERVER_URL, formattedUrl)
                .apply()

            RetrofitClient.updateBaseUrl(formattedUrl)
        }
    }

    private fun normalizeServerUrl(url: String): String {
        var formatted = url.trim()

        if (formatted.isEmpty()) {
            return ""
        }

        // Ensure scheme exists
        if (
            !formatted.startsWith("http://", ignoreCase = true) &&
            !formatted.startsWith("https://", ignoreCase = true)
        ) {
            formatted = "https://$formatted"
        }

        if (!com.accidentguard.BuildConfig.DEBUG && !formatted.startsWith("https://", true)) return ""

        // Basic host validation
        val hostPart = formatted.substringAfter("://").substringBefore("/")
        if (hostPart.isEmpty()) {
            return ""
        }
        
        // Reject obviously invalid hosts without dots (except localhost/internal IPs)
        if (!hostPart.contains(".") && 
            hostPart.lowercase() != "localhost" && 
            !hostPart.startsWith("10.0.")) {
            return ""
        }

        if (!formatted.endsWith("/")) {
            formatted += "/"
        }

        return formatted
    }

    // --------------------------------------------------
    // STANDARD USER AUTHENTICATION
    // --------------------------------------------------

    fun saveAuthToken(
        token: String,
        userName: String,
        email: String,
        phone: String = "",
        userId: Long = 0
    ) {
        prefs.edit()
            .putString(KEY_JWT_TOKEN, token)
            .putString(KEY_USER_ROLE, "user")
            .remove(KEY_HOSPITAL_CITY)
            .remove(KEY_HOSPITAL_ADDRESS)
            .remove(KEY_HOSPITAL_TOTAL_AMB)
            .remove(KEY_HOSPITAL_AVAIL_AMB)
            .putString(KEY_USER_NAME, userName)
            .putString(KEY_USER_EMAIL, email)
            .putString(KEY_USER_PHONE, phone)
            .putLong(KEY_USER_ID, userId)
            .putLong(KEY_LAST_LOGIN_TIME, System.currentTimeMillis())
            .apply()
        invalidateSession()
    }

    // --------------------------------------------------
    // HOSPITAL AUTHENTICATION
    // --------------------------------------------------

    fun saveHospitalAuthToken(
        token: String,
        hospital: Hospital
    ) {
        prefs.edit()
            .putString(KEY_JWT_TOKEN, token)
            .putString(KEY_USER_ROLE, "hospital")
            .putString(KEY_USER_NAME, hospital.name)
            .putString(KEY_USER_EMAIL, hospital.email)
            .putString(KEY_USER_PHONE, hospital.phoneNumber)
            .putLong(KEY_USER_ID, hospital.id)
            .putString(KEY_HOSPITAL_CITY, hospital.city)
            .putString(KEY_HOSPITAL_ADDRESS, hospital.address)
            .remove(KEY_HOSPITAL_TOTAL_AMB)
            .remove(KEY_HOSPITAL_AVAIL_AMB)
            .putLong(KEY_LAST_LOGIN_TIME, System.currentTimeMillis())
            .apply()
        invalidateSession()
    }

    // --------------------------------------------------
    // AUTHENTICATION GETTERS
    // --------------------------------------------------

    fun getAuthToken(): String? {
        return prefs.getString(KEY_JWT_TOKEN, null)
    }

    fun getUserRole(): String {
        return prefs.getString(KEY_USER_ROLE, "user") ?: "user"
    }

    fun isHospital(): Boolean {
        return getUserRole() == "hospital"
    }

    fun isLoggedIn(): Boolean {
        return !getAuthToken().isNullOrEmpty()
    }

    fun getUserName(): String {
        return prefs.getString(KEY_USER_NAME, "") ?: ""
    }

    fun getUserEmail(): String {
        return prefs.getString(KEY_USER_EMAIL, "") ?: ""
    }

    fun getUserPhone(): String {
        return prefs.getString(KEY_USER_PHONE, "") ?: ""
    }

    fun getUserId(): Long {
        return prefs.getLong(KEY_USER_ID, 0L)
    }

    fun getLastLoginTime(): Long {
        return prefs.getLong(KEY_LAST_LOGIN_TIME, 0L)
    }

    // --------------------------------------------------
    // HOSPITAL DETAILS
    // --------------------------------------------------

    fun getHospitalCity(): String {
        return prefs.getString(KEY_HOSPITAL_CITY, "") ?: ""
    }

    fun getHospitalAddress(): String {
        return prefs.getString(KEY_HOSPITAL_ADDRESS, "") ?: ""
    }

    fun saveHospitalFleet(total: Int?, available: Int?) {
        prefs.edit().apply {
            if (total == null) remove(KEY_HOSPITAL_TOTAL_AMB) else putInt(KEY_HOSPITAL_TOTAL_AMB, total)
            if (available == null) remove(KEY_HOSPITAL_AVAIL_AMB) else putInt(KEY_HOSPITAL_AVAIL_AMB, available)
        }.apply()
    }

    // --------------------------------------------------
    // USER PROFILE
    // --------------------------------------------------

    fun updateUserProfile(
        name: String,
        phone: String
    ) {
        prefs.edit()
            .putString(KEY_USER_NAME, name)
            .putString(KEY_USER_PHONE, phone)
            .apply()
    }

    // --------------------------------------------------
    // BIOMETRIC SECURITY
    // --------------------------------------------------

    fun isBiometricEnabled(): Boolean {
        return prefs.getBoolean(KEY_BIOMETRIC_ENABLED, false)
    }

    fun setBiometricEnabled(enabled: Boolean) {
        prefs.edit()
            .putBoolean(KEY_BIOMETRIC_ENABLED, enabled)
            .apply()
    }

    // --------------------------------------------------
    // TWO-FACTOR AUTHENTICATION
    // --------------------------------------------------

    fun is2FAEnabled(): Boolean {
        return prefs.getBoolean(KEY_2FA_ENABLED, false)
    }

    fun set2FAEnabled(enabled: Boolean) {
        prefs.edit()
            .putBoolean(KEY_2FA_ENABLED, enabled)
            .apply()
    }

    // --------------------------------------------------
    // THEME SETTINGS
    // --------------------------------------------------

    fun setThemeMode(mode: Int) {
        prefs.edit().putInt(KEY_THEME_MODE, mode).apply()
    }

    fun getThemeMode(): Int {
        return prefs.getInt(KEY_THEME_MODE, 1) // 1: Light (default), 2: Dark
    }

    // --------------------------------------------------
    // LANGUAGE SETTINGS
    // --------------------------------------------------

    fun getLanguage(): String {
        return prefs.getString(KEY_LANGUAGE, "English") ?: "English"
    }

    fun setLanguage(lang: String) {
        prefs.edit()
            .putString(KEY_LANGUAGE, lang)
            .apply()
    }

    // --------------------------------------------------
    // CLEAR SESSION
    // --------------------------------------------------

    /**
     * Clears authentication session data only, preserving user settings.
     */
    fun clear() {
        if (!isHospital()) getAuthToken()?.let { com.accidentguard.data.service.CallRuntime.logout(it) }
        prefs.edit()
            .remove(KEY_JWT_TOKEN)
            .remove(KEY_USER_ROLE)
            .remove(KEY_USER_NAME)
            .remove(KEY_USER_EMAIL)
            .remove(KEY_USER_PHONE)
            .remove(KEY_USER_ID)
            .remove(KEY_HOSPITAL_CITY)
            .remove(KEY_HOSPITAL_ADDRESS)
            .remove(KEY_HOSPITAL_TOTAL_AMB)
            .remove(KEY_HOSPITAL_AVAIL_AMB)
            .remove(KEY_LAST_LOGIN_TIME)
            .apply()
        invalidateSession()
    }

    // Legacy method for compatibility if needed
    fun saveToken(token: String) {
        if (token == getAuthToken()) return
        prefs.edit().putString(KEY_JWT_TOKEN, token).apply()
        invalidateSession()
    }

    fun getToken(): String? = getAuthToken()

    fun saveRole(role: String) {
        if (role == prefs.getString(KEY_USER_ROLE, null)) return
        prefs.edit().putString(KEY_USER_ROLE, role).apply()
        invalidateSession()
    }

    fun getRole(): String? = getUserRole()

    fun isUserLoggedIn(): Boolean = isLoggedIn()
}
