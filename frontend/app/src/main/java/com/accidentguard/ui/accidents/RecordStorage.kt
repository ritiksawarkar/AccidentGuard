package com.accidentguard.ui.accidents

import android.content.Context
import android.location.Address
import android.location.Geocoder
import android.os.Build
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import com.accidentguard.data.local.HistoryCachePolicy
import com.accidentguard.data.model.*
import com.google.gson.Gson
import kotlinx.coroutines.*
import java.util.Locale
import java.util.concurrent.Executors
import kotlin.coroutines.resume

internal data class SavedPage(val page: RecordPage, val saved: Long)
internal data class SavedReport(val report: AccidentReport, val saved: Long)
internal data class RecordSnapshot(val scope: String, val page: SavedPage? = null,
    val reports: List<SavedReport> = emptyList(), val places: Map<Long, Place> = emptyMap()) {
    fun current(login: String, now: Long): RecordSnapshot {
        if (scope != login) return RecordSnapshot(login)
        return copy(page = page?.takeIf { HistoryCachePolicy.usable(scope, login, it.saved, now) },
            reports = reports.filter { HistoryCachePolicy.usable(scope, login, it.saved, now) },
            places = places.filterValues { it.fresh(now) })
    }
}

// Access only from Dispatchers.IO. Serialize read/modify/write across navigation destinations.
internal object RecordStorage {
    const val FILE = "private_accident_records_v1"
    private val gson = Gson()
    private fun prefs(context: Context) = EncryptedSharedPreferences.create(context.applicationContext, FILE,
        MasterKey.Builder(context.applicationContext).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build(),
        EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
        EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM)

    @Synchronized fun access(context: Context, scope: String, valid: () -> Boolean,
                             update: ((RecordSnapshot) -> RecordSnapshot)? = null): RecordSnapshot {
        val empty = RecordSnapshot(scope)
        if (!valid()) return empty
        return runCatching {
            val store = prefs(context)
            val snapshot = store.getString("snapshot", null)?.let {
                gson.fromJson(it, RecordSnapshot::class.java)?.current(scope, System.currentTimeMillis())
            } ?: empty
            if (update == null) snapshot else update(snapshot).also {
                if (valid()) store.edit().putString("snapshot", gson.toJson(it)).apply()
            }
        }.getOrDefault(empty)
    }
}

internal object AddressLookup {
    // Older platform implementations can block beyond our deadline. Never grow a worker pool.
    private val legacy by lazy { Executors.newSingleThreadExecutor() }

    suspend fun resolve(context: Context, lat: Double, lon: Double, prior: Place?): Place {
        val now = System.currentTimeMillis()
        if (prior != null && !prior.canTry(now)) return prior
        val address = if (coordinatesValid(lat, lon)) withContext(Dispatchers.IO) {
            withTimeoutOrNull(6500) {
                suspendCancellableCoroutine<Address?> { result ->
                    fun complete(address: Address?) {
                        if (result.isActive) result.resume(address)
                    }
                    try {
                        if (!Geocoder.isPresent()) {
                            complete(null)
                        } else {
                            val service = Geocoder(context.applicationContext, Locale.getDefault())
                            if (Build.VERSION.SDK_INT >= 33) {
                                service.getFromLocation(lat, lon, 1, object : Geocoder.GeocodeListener {
                                    override fun onGeocode(addresses: MutableList<Address>) = complete(addresses.firstOrNull())
                                    override fun onError(errorMessage: String?) = complete(null)
                                })
                            } else {
                                val task = legacy.submit {
                                    @Suppress("DEPRECATION")
                                    val found = runCatching { service.getFromLocation(lat, lon, 1)?.firstOrNull() }.getOrNull()
                                    complete(found)
                                }
                                result.invokeOnCancellation { task.cancel(true) }
                            }
                        }
                    } catch (_: Exception) { complete(null) }
                }
            }
        } else null
        return formatPlace(
            address?.thoroughfare,
            address?.subLocality ?: address?.subThoroughfare,
            address?.locality ?: address?.subAdminArea,
            address?.adminArea, address?.countryName, System.currentTimeMillis(), prior)
    }
}
