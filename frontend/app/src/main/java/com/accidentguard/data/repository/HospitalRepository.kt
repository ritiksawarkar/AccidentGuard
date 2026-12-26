package com.accidentguard.data.repository

import com.accidentguard.data.api.RetrofitClient
import com.accidentguard.data.model.AmbulanceDispatchRequest
import com.accidentguard.data.model.EmergencyAlert
import com.accidentguard.data.model.Hospital
import com.accidentguard.data.model.HospitalStats
import com.accidentguard.data.model.VictimInfo
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

class HospitalRepository {
    private val api get() = RetrofitClient.apiService

    suspend fun getAlerts(token: String): Result<List<EmergencyAlert>> = withContext(Dispatchers.IO) {
        try {
            android.util.Log.d("HospitalRepository", "getAlerts: Fetching emergency alerts")
            val response = api.getHospitalAlerts("Bearer $token")
            if (response.code() in listOf(401, 403)) return@withContext Result.failure(retrofit2.HttpException(response))
            if (response.isSuccessful && response.body()?.success == true) {
                val data = response.body()?.data ?: return@withContext Result.failure(Exception("Alerts unavailable"))
                android.util.Log.d("HospitalRepository", "getAlerts: Success. Received ${data.size} alerts")
                Result.success(data)
            } else {
                android.util.Log.e("HospitalRepository", "getAlerts: API Error: HTTP ${response.code()}")
                Result.failure(Exception(response.body()?.error?.message ?: "Failed to fetch alerts"))
            }
        } catch (e: Exception) {
            android.util.Log.e("HospitalRepository", "getAlerts: Exception: ${e.message}")
            Result.failure(e)
        }
    }

    suspend fun dispatchAmbulance(
        token: String,
        alertId: Long,
        ambulanceNumber: String,
        driverName: String,
        driverPhone: String,
        etaMinutes: Int?,
        notes: String?
    ): Result<EmergencyAlert> = withContext(Dispatchers.IO) {
        try {
            val request = AmbulanceDispatchRequest(
                ambulanceNumber = ambulanceNumber,
                driverName = driverName,
                driverPhone = driverPhone,
                etaMinutes = etaMinutes,
                notes = notes
            )
            val response = api.dispatchAmbulance("Bearer $token", alertId, request)
            if (response.isSuccessful && response.body()?.success == true && response.body()?.data != null) {
                Result.success(response.body()!!.data!!)
            } else {
                Result.failure(Exception(response.body()?.error?.message ?: "Dispatch failed"))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }

    suspend fun updateFleet(token: String, totalAmbulances: Int?, availableAmbulances: Int?): Result<Hospital> = withContext(Dispatchers.IO) {
        try {
            val request = com.accidentguard.data.model.UpdateFleetRequest(
                totalAmbulances = totalAmbulances,
                availableAmbulances = availableAmbulances
            )
            val response = api.updateHospitalFleet("Bearer $token", request)
            if (response.isSuccessful && response.body()?.success == true && response.body()?.data != null) {
                Result.success(response.body()!!.data!!)
            } else {
                Result.failure(Exception(response.body()?.error?.message ?: "Fleet update failed"))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }

    suspend fun admitPatient(token: String, alertId: Long, notes: String = ""): Result<EmergencyAlert> = withContext(Dispatchers.IO) {
        try {
            val response = api.admitPatient("Bearer $token", alertId, if (notes.isBlank()) emptyMap() else mapOf("notes" to notes))
            if (response.isSuccessful && response.body()?.success == true && response.body()?.data != null) {
                Result.success(response.body()!!.data!!)
            } else {
                Result.failure(Exception(response.body()?.error?.message ?: "Admission update failed"))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }

    suspend fun getStats(token: String): Result<HospitalStats> = withContext(Dispatchers.IO) {
        try {
            val response = api.getHospitalStats("Bearer $token")
            if (response.isSuccessful && response.body()?.success == true && response.body()?.data != null) {
                Result.success(response.body()!!.data!!)
            } else {
                Result.failure(Exception(response.body()?.error?.message ?: "Failed to get stats"))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }

    suspend fun getHospitalProfile(token: String): Result<Hospital> = withContext(Dispatchers.IO) {
        try {
            val response = api.getHospitalProfile("Bearer $token")
            if (response.code() in listOf(401, 403)) return@withContext Result.failure(retrofit2.HttpException(response))
            if (response.isSuccessful && response.body()?.success == true && response.body()?.data != null) {
                Result.success(response.body()!!.data!!)
            } else {
                Result.failure(Exception(response.body()?.error?.message ?: "Failed to fetch hospital profile"))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }

    suspend fun getNearbyHospitals(token: String, lat: Double, lon: Double): Result<List<Hospital>> = withContext(Dispatchers.IO) {
        try {
            android.util.Log.d("HospitalRepository", "getNearbyHospitals: Fetching for Lat: $lat, Lon: $lon")
            val response = api.getNearbyHospitals("Bearer $token", lat, lon)
            if (response.isSuccessful && response.body()?.success == true) {
                val data = response.body()?.data ?: emptyList()
                android.util.Log.d("HospitalRepository", "getNearbyHospitals: Success. Received ${data.size} hospitals")
                Result.success(data.map { it.copy(source = "backend") })
            } else {
                android.util.Log.e("HospitalRepository", "getNearbyHospitals: API Error: HTTP ${response.code()}")
                Result.failure(Exception(response.body()?.error?.message ?: "Failed to fetch nearby hospitals"))
            }
        } catch (e: Exception) {
            android.util.Log.e("HospitalRepository", "getNearbyHospitals: Exception: ${e.message}")
            Result.failure(e)
        }
    }
}
