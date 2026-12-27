
package com.accidentguard.data.repository

import com.accidentguard.data.api.ApiService
import com.accidentguard.data.model.*
import retrofit2.Response

class CallRepository(private val apiService: ApiService) {

    suspend fun getActiveCalls(authHeader: String) = apiService.getActiveCalls(authHeader)

    suspend fun getCallDetails(
        authHeader: String,
        sessionId: Int
    ): Response<EmergencyCallSession> {
        return apiService.getCallDetails(authHeader, sessionId)
    }

    suspend fun acceptCall(
        authHeader: String,
        sessionId: Int
    ): Response<ApiResponse<CallAcceptResponse>> {
        return apiService.acceptCall(authHeader, sessionId)
    }

    suspend fun rejectCall(
        authHeader: String,
        sessionId: Int,
        reason: String? = null
    ): Response<ApiResponse<Unit>> {
        return apiService.rejectCall(
            authHeader,
            sessionId,
            CallActionRequest(reason)
        )
    }

    suspend fun getCallToken(
        authHeader: String,
        sessionId: Int
    ): Response<CallTokenResponse> {
        return apiService.getCallToken(authHeader, sessionId)
    }

    suspend fun endCall(
        authHeader: String,
        sessionId: Int
    ): Response<ApiResponse<Unit>> {
        return apiService.endCall(authHeader, sessionId)
    }
}
