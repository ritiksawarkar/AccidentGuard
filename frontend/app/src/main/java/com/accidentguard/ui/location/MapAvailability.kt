package com.accidentguard.ui.location

import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.callbackFlow
import org.osmdroid.views.MapView

private fun ConnectivityManager.internetChanges() = callbackFlow<Boolean?> {
    fun check() {
        try {
            trySend(getNetworkCapabilities(activeNetwork)
                ?.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED) == true)
        } catch (_: SecurityException) {
            trySend(null)
        }
    }
    val listener = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) = check()
        override fun onLost(network: Network) = check()
        override fun onCapabilitiesChanged(network: Network, capabilities: NetworkCapabilities) = check()
    }
    try {
        registerDefaultNetworkCallback(listener)
    } catch (_: RuntimeException) {
        trySend(null)
        close()
        return@callbackFlow
    }
    check()
    awaitClose { unregisterNetworkCallback(listener) }
}

private enum class Tiles { WAITING, MISSING, CACHED, READY }

/** Observe the actual visible tiles. Internet validation says nothing about
 * GPS, the local test server, or the availability of the current viewport. */
@Composable
internal fun ObserveMapAvailability(map: MapView, retryId: Long, onStatus: (String?) -> Unit) {
    val context = LocalContext.current
    val network = remember(context) {
        context.getSystemService(ConnectivityManager::class.java)?.internetChanges()
            ?: kotlinx.coroutines.flow.flowOf(null)
    }
    val online by network.collectAsStateWithLifecycle(initialValue = null)
    var tiles by remember(map) { mutableStateOf(Tiles.WAITING) }
    DisposableEffect(map) {
        val states = map.mapOverlay.tileStates
        val afterDraw = Runnable {
            tiles = when {
                states.total <= 0 -> Tiles.WAITING
                states.notFound > 0 -> Tiles.MISSING
                states.scaled > 0 || states.expired > 0 -> Tiles.CACHED
                else -> Tiles.READY
            }
        }
        states.runAfters.add(afterDraw)
        onDispose { states.runAfters.remove(afterDraw) }
    }
    LaunchedEffect(map, online, retryId) {
        // Leave the disk cache intact. Redraw on reconnect or an explicit retry.
        map.setUseDataConnection(online != false)
        map.invalidate()
    }
    val report by rememberUpdatedState(onStatus)
    LaunchedEffect(map, online, tiles, retryId) {
        when {
            online == false -> report(if (tiles == Tiles.MISSING || tiles == Tiles.WAITING)
                "Offline · map tiles missing" else "Offline · cached map")
            tiles == Tiles.READY -> report(if (online == null) "Internet status unknown" else null)
            tiles == Tiles.CACHED -> report("Showing cached map tiles")
            else -> {
                report("Loading map tiles…")
                delay(8000)
                report("Map tiles unavailable · refresh to retry")
            }
        }
    }
}
