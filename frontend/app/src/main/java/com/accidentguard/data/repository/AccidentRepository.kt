package com.accidentguard.data.repository

import com.accidentguard.data.api.RetrofitClient
import com.accidentguard.data.model.Accident
import com.accidentguard.data.model.AccidentCreateRequest
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

class AccidentRepository {
    private val api get() = RetrofitClient.apiService

    suspend fun getAccidentHistory(token: String): Result<List<Accident>> = withContext(Dispatchers.IO) {
        try {
            android.util.Log.d("AccidentRepository", "getAccidentHistory: Fetching from api/accidents")
            val response = api.getAccidentHistory("Bearer $token")
            if (response.code() in listOf(401, 403)) return@withContext Result.failure(retrofit2.HttpException(response))
            if (response.isSuccessful && response.body()?.success == true) {
                val data = response.body()?.data?.map { it.copy(source = "backend") }
                    ?: return@withContext Result.failure(Exception("Accident history unavailable"))
                android.util.Log.d("AccidentRepository", "getAccidentHistory: Success. Received ${data.size} records")
                Result.success(data)
            } else {
                val errorMsg = response.body()?.error?.message ?: "Failed to fetch accidents (HTTP ${response.code()})"
                android.util.Log.e("AccidentRepository", "getAccidentHistory: API Error: $errorMsg")
                Result.failure(Exception(errorMsg))
            }
        } catch (e: Exception) {
            android.util.Log.w("AccidentRepository", "getAccidentHistory: Exception occurred: ${e.message}")
            Result.failure(e)
        }
    }

    suspend fun reportAccident(token: String, request: AccidentCreateRequest): Result<Accident> = withContext(Dispatchers.IO) {
        try {
            val response = api.reportAccident("Bearer $token", request)
            if (response.isSuccessful && response.body()?.success == true && response.body()?.data != null) {
                Result.success(response.body()!!.data!!)
            } else {
                Result.failure(Exception("Failed to report accident: ${response.code()}"))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }

    suspend fun cancelAlert(token: String, accidentId: Long): Result<Accident> = withContext(Dispatchers.IO) {
        try {
            val response = api.cancelAccidentAlert("Bearer $token", accidentId)
            if (response.isSuccessful && response.body()?.success == true && response.body()?.data != null) {
                val updatedAccident = response.body()!!.data!!.copy(source = "backend")
                Result.success(updatedAccident)
            } else {
                Result.failure(Exception("Failed to cancel alert"))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }
}
