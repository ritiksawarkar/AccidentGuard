package com.accidentguard.viewmodel

import android.app.Application
import android.os.SystemClock
import androidx.lifecycle.AndroidViewModel
import com.accidentguard.data.local.TokenManager
import com.accidentguard.data.model.RouteState
import com.accidentguard.data.model.RouteStatus
import com.accidentguard.data.repository.RoutingRepository
import com.accidentguard.data.sync.LiveSyncHub

class RoutingViewModel(app: Application) : AndroidViewModel(app) {
    private val session = TokenManager(app)
    private val repository = RoutingRepository()
    val access = LiveSyncHub.routeSession
    val routes = RouteController(SystemClock::elapsedRealtime) { query, refresh ->
        val token = session.getAuthToken()
        fun authorized() = query.session == access.value.generation &&
            session.isHospital() == query.hospitalView && (!query.hospitalView || session.getUserId() == query.hospital)
        if (token.isNullOrBlank() || !authorized()) {
            RouteState(RouteStatus.DENIED)
        } else {
            val result = repository.route(query, token, refresh)
            if (token == session.getAuthToken() && authorized()) result else RouteState(RouteStatus.DENIED)
        }
    }

    override fun onCleared() = routes.clear()
}
