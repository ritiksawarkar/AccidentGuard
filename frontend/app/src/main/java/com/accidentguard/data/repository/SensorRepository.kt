package com.accidentguard.data.repository

import com.accidentguard.data.api.RetrofitClient
import com.accidentguard.data.model.SensorReading
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

class SensorRepository {
    private val api get() = RetrofitClient.apiService

    suspend fun getLatestSensorReading(token: String, vehicleId: Long): Result<SensorReading> = withContext(Dispatchers.IO) {
        try {
            val response = api.getLatestSensorReading("Bearer $token", vehicleId)
            if (response.isSuccessful && response.body()?.success == true && response.body()?.data != null) {
                Result.success(response.body()!!.data!!)
            } else {
                Result.failure(Exception("Failed to fetch sensor reading"))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }
}
