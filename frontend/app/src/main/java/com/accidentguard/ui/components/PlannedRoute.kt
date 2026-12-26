package com.accidentguard.ui.components

import android.os.SystemClock
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.repeatOnLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.accidentguard.data.model.*
import com.accidentguard.viewmodel.RoutingViewModel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch

data class PlannedRoute(val state: RouteState, val refresh: () -> Unit)

@Composable
fun rememberPlannedRoute(query: RouteQuery, model: RoutingViewModel = viewModel()): PlannedRoute {
    val owner = LocalLifecycleOwner.current
    val scope = rememberCoroutineScope()
    val routes = model.routes
    val access by model.access.collectAsState()
    val key = query.copy(session = access.generation)
    val current by routes.state.collectAsState()
    DisposableEffect(routes, key) {
        onDispose { routes.clear() }
    }
    LaunchedEffect(routes, key, owner) {
        // Keep loading and failure statuses out of the effect keys. A recovery
        // must not cancel its own request when it publishes LOADING.
        owner.lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            routes.open(key) {
                delay(6000)
                model.access.first { !it.offline && it.generation == key.session }
            }
        }
    }
    val state = current?.takeIf { it.first == key }?.second

    // UI clock only. No network request or map mutation depends on this value.
    val tick by produceState(SystemClock.elapsedRealtime(), owner, state?.snapshot) {
        if (state?.snapshot != null) owner.lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                value = SystemClock.elapsedRealtime()
                val age = routes.visible(key, current, false, value).age
                delay(if (age < 60) 1000L else (60L - age % 60L) * 1000L)
            }
        }
    }
    val shown = routes.visible(key, current, access.offline, tick)
    return PlannedRoute(shown) {
        scope.launch { routes.observe(key, refresh = true) }
    }
}
