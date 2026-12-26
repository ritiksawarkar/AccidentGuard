package com.accidentguard.data.repository

import com.accidentguard.data.api.RetrofitClient
import com.accidentguard.data.model.*
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.IOException

class RoutingRepository {
    suspend fun route(query: RouteQuery, token: String, refresh: Boolean): RouteState = withContext(Dispatchers.IO) {
        val id = query.incident ?: return@withContext RouteState(RouteStatus.UNAVAILABLE)
        try {
            val api = RetrofitClient.apiService
            val response = if (query.hospitalView) api.hospitalRoute("Bearer $token", id, refresh)
                           else api.incidentRoute("Bearer $token", id, refresh)
            val envelope = response.body()
            when {
                response.code() in listOf(401, 403, 404) -> RouteState(RouteStatus.DENIED)
                !response.isSuccessful || envelope?.success != true -> RouteState(RouteStatus.UNAVAILABLE)
                else -> envelope.data?.decode(query) ?: RouteState(RouteStatus.UNAVAILABLE)
            }
        } catch (e: CancellationException) {
            throw e
        } catch (_: IOException) {
            RouteState(RouteStatus.NETWORK)
        } catch (_: Exception) {
            RouteState(RouteStatus.UNAVAILABLE)
        }
    }
}
