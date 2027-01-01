package com.accidentguard.data.api

import com.accidentguard.data.model.*
import retrofit2.Response
import retrofit2.http.*

interface ApiService {

    @POST("api/hospitals/dispatches/{id}/replace-before-pickup")
    suspend fun replaceBeforePickup(
        @Header("Authorization") authorization: String,
        @Path("id") id: Long,
        @Body request: Map<String, @JvmSuppressWildcards Any>
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @POST("api/hospitals/dispatches/{id}/assign-transfer")
    suspend fun assignPatientTransfer(
        @Header("Authorization") authorization: String,
        @Path("id") id: Long,
        @Body request: Map<String, @JvmSuppressWildcards Any>
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @GET("api/hospitals/dispatches/{id}/transfer")
    suspend fun getHospitalTransfer(
        @Header("Authorization") authorization: String,
        @Path("id") id: Long
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @POST("api/hospitals/transfers/{id}/cancel")
    suspend fun cancelTransfer(
        @Header("Authorization") authorization: String,
        @Path("id") id: Long,
        @Body request: Map<String, @JvmSuppressWildcards Any>
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @POST("api/hospitals/transfers/{id}/confirm")
    suspend fun confirmTransfer(
        @Header("Authorization") authorization: String,
        @Path("id") id: Long,
        @Body request: Map<String, @JvmSuppressWildcards Any>
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @GET("api/users/driver/transfers/active")
    suspend fun getDriverTransfer(
        @Header("Authorization") authorization: String,
        @Query("navigation") navigation: Boolean = true
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @POST("api/users/driver/transfers/{id}/actions")
    suspend fun transferAction(
        @Header("Authorization") authorization: String,
        @Path("id") id: Long,
        @Body request: Map<String, @JvmSuppressWildcards Any>
    ): Response<ApiResponse<com.google.gson.JsonElement>>


    @POST("api/users/driver/gps/recover")
    suspend fun recoverAmbulanceGps(
        @Header("Authorization") authorization: String,
        @Body request: com.google.gson.JsonObject
    ): Response<ApiResponse<com.google.gson.JsonElement>>


    @GET("api/hospitals/dispatches/{id}/tracking")
    suspend fun getHospitalRescueTracking(
        @Header("Authorization") authorization: String,
        @Path("id") dispatchId: Long
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @POST("api/hospitals/dispatches/{id}/confirm-handover")
    suspend fun confirmPatientHandover(
        @Header("Authorization") authorization: String,
        @Path("id") dispatchId: Long,
        @Body request: Map<String, Long>
    ): Response<ApiResponse<com.google.gson.JsonElement>>



    @GET("api/users/accidents/{id}/rescue")
    suspend fun getAccidentRescueTracking(
        @Header("Authorization") authorization: String,
        @Path("id") accidentId: Long
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @GET("api/users/rescues/{id}/tracking")
    suspend fun getUserRescueTracking(
        @Header("Authorization") authorization: String,
        @Path("id") dispatchId: Long
    ): Response<ApiResponse<com.google.gson.JsonElement>>



    @GET("api/users/driver/dispatches/{id}/navigation")
    suspend fun getDriverRescueNavigation(
        @Header("Authorization") authorization: String,
        @Path("id") dispatchId: Long
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @POST("api/users/driver/dispatches/{id}/actions")
    suspend fun performDriverRescueAction(
        @Header("Authorization") authorization: String,
        @Path("id") dispatchId: Long,
        @Body request: Map<String, @JvmSuppressWildcards Any>
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @POST("api/users/driver/dispatches/{id}/report-problem")
    suspend fun reportAmbulanceProblem(
        @Header("Authorization") authorization: String,
        @Path("id") dispatchId: Long,
        @Body request: Map<String, @JvmSuppressWildcards Any>
    ): Response<ApiResponse<com.google.gson.JsonElement>>



    @POST("api/hospitals/alerts/{id}/dispatch-registered")
    suspend fun dispatchRegisteredAmbulance(
        @Header("Authorization") authorization: String,
        @Path("id") alertId: Long,
        @Body request: RegisteredDispatchRequest
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @POST("api/hospitals/alerts/{id}/dispatch-registered")
    suspend fun dispatchAssistedAmbulance(
        @Header("Authorization") authorization: String,
        @Path("id") alertId: Long,
        @Body request: Map<String, @JvmSuppressWildcards Any>
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @POST("api/hospitals/dispatches/{id}/confirm-assisted-arrival")
    suspend fun confirmAssistedArrival(
        @Header("Authorization") authorization: String,
        @Path("id") dispatchId: Long,
        @Body request: Map<String, @JvmSuppressWildcards Any>
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @GET("api/hospitals/dispatches")
    suspend fun getRegisteredDispatches(
        @Header("Authorization") authorization: String,
        @Query("active_only") activeOnly: Boolean = true
    ): Response<ApiResponse<com.google.gson.JsonElement>>



    @GET("api/users/driver/gps/latest")
    suspend fun getLatestAmbulanceGps(
        @Header("Authorization") authorization: String
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @POST("api/users/driver/gps/location")
    suspend fun uploadAmbulanceGps(
        @Header("Authorization") authorization: String,
        @Body request: AmbulanceGpsUpload
    ): Response<ApiResponse<com.google.gson.JsonElement>>



    @GET("api/users/driver/invitations")
    suspend fun getDriverInvitations(
        @Header("Authorization") authorization: String
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @POST("api/users/driver/invitations/{id}/accept")
    suspend fun acceptDriverInvitation(
        @Header("Authorization") authorization: String,
        @Path("id") id: Long
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @POST("api/users/driver/invitations/{id}/reject")
    suspend fun rejectDriverInvitation(
        @Header("Authorization") authorization: String,
        @Path("id") id: Long
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @GET("api/users/driver/memberships")
    suspend fun getDriverMemberships(
        @Header("Authorization") authorization: String
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @GET("api/users/driver/duty")
    suspend fun getAmbulanceDuty(
        @Header("Authorization") authorization: String
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @POST("api/users/driver/duty/start")
    suspend fun startAmbulanceDuty(
        @Header("Authorization") authorization: String
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @POST("api/users/driver/duty/stop")
    suspend fun stopAmbulanceDuty(
        @Header("Authorization") authorization: String
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @GET("api/users/driver/dispatches/active")
    suspend fun getActiveDriverRescue(
        @Header("Authorization") authorization: String
    ): Response<ApiResponse<com.google.gson.JsonElement>>



    @GET("api/hospitals/drivers")
    suspend fun getHospitalDrivers(
        @Header("Authorization") authorization: String
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @POST("api/hospitals/drivers/invite")
    suspend fun inviteHospitalDriver(
        @Header("Authorization") authorization: String,
        @Body request: Map<String, String>
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @POST("api/hospitals/ambulances/{id}/assign-driver")
    suspend fun assignRegisteredDriver(
        @Header("Authorization") authorization: String,
        @Path("id") id: Long,
        @Body request: Map<String, Long>
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @DELETE("api/hospitals/ambulances/{id}/assign-driver")
    suspend fun unassignRegisteredDriver(
        @Header("Authorization") authorization: String,
        @Path("id") id: Long
    ): Response<ApiResponse<com.google.gson.JsonElement>>

    @POST("api/hospitals/drivers/{id}/revoke")
    suspend fun revokeHospitalDriver(
        @Header("Authorization") authorization: String,
        @Path("id") id: Long
    ): Response<ApiResponse<com.google.gson.JsonElement>>



    @GET("api/hospitals/ambulances")
    suspend fun getRegisteredAmbulances(
        @Header("Authorization") authorization: String
    ): Response<ApiResponse<List<RegisteredAmbulance>>>

    @POST("api/hospitals/ambulances")
    suspend fun registerAmbulance(
        @Header("Authorization") authorization: String,
        @Body request: RegisterAmbulanceRequest
    ): Response<ApiResponse<RegisteredAmbulance>>

    @PATCH("api/hospitals/ambulances/{id}")
    suspend fun updateRegisteredAmbulance(
        @Header("Authorization") authorization: String,
        @Path("id") id: Long,
        @Body request: UpdateRegisteredAmbulanceRequest
    ): Response<ApiResponse<RegisteredAmbulance>>

    @DELETE("api/hospitals/ambulances/{id}")
    suspend fun removeRegisteredAmbulance(
        @Header("Authorization") authorization: String,
        @Path("id") id: Long
    ): Response<ApiResponse<com.google.gson.JsonElement>>


    @GET("api/accidents/{id}/route")
    suspend fun incidentRoute(
        @Header("Authorization") authorization: String,
        @Path("id") id: Long, @Query("refresh") refresh: Boolean
    ): Response<ApiResponse<RoutePayload>>

    @GET("api/hospitals/accidents/{id}/route")
    suspend fun hospitalRoute(
        @Header("Authorization") authorization: String,
        @Path("id") id: Long, @Query("refresh") refresh: Boolean
    ): Response<ApiResponse<RoutePayload>>


    // Auth (User)
    @POST("api/auth/register")
    suspend fun register(@Body request: RegisterRequest): Response<ApiResponse<User>>

    @POST("api/auth/login")
    suspend fun login(@Body request: LoginRequest): Response<ApiResponse<LoginData>>

    @GET("api/auth/me")
    suspend fun getMe(@Header("Authorization") authHeader: String): Response<ApiResponse<User>>

    @POST("api/auth/logout")
    suspend fun logout(@Header("Authorization") authHeader: String): Response<ApiResponse<Unit>>

    // Vehicles
    @GET("api/vehicles")
    suspend fun getVehicles(@Header("Authorization") authHeader: String): Response<ApiResponse<List<Vehicle>>>

    @GET("api/vehicles/{id}")
    suspend fun getVehicleDetail(
        @Header("Authorization") authHeader: String,
        @Path("id") vehicleId: Long
    ): Response<ApiResponse<Vehicle>>

    // GPS Location
    @GET("api/vehicles/{id}/location")
    suspend fun getLatestLocation(
        @Header("Authorization") authHeader: String,
        @Path("id") vehicleId: Long
    ): Response<ApiResponse<GpsLocation>>

    // Sensors
    @GET("api/vehicles/{id}/sensors/latest")
    suspend fun getLatestSensorReading(
        @Header("Authorization") authHeader: String,
        @Path("id") vehicleId: Long
    ): Response<ApiResponse<SensorReading>>

    // Accidents
    @POST("api/accidents/history/search")
    suspend fun searchRecords(@Header("Authorization") auth: String, @Body query: RecordQuery): Response<ApiResponse<RecordPage>>

    @GET("api/accidents/{id}/report")
    suspend fun accidentReport(@Header("Authorization") auth: String, @Path("id") id: Long): Response<ApiResponse<AccidentReport>>

    @PATCH("api/accidents/{id}/cause")
    suspend fun reportCause(@Header("Authorization") auth: String, @Path("id") id: Long,
                            @Body cause: Map<String, String>): Response<ApiResponse<Map<String, Long>>>
    @GET("api/accidents")
    suspend fun getAccidentHistory(@Header("Authorization") authHeader: String): Response<ApiResponse<List<Accident>>>

    @POST("api/accidents/report")
    suspend fun reportAccident(
        @Header("Authorization") authHeader: String,
        @Body request: AccidentCreateRequest
    ): Response<ApiResponse<Accident>>

    @PUT("api/accidents/{id}/cancel")
    suspend fun cancelAccidentAlert(
        @Header("Authorization") authHeader: String,
        @Path("id") accidentId: Long
    ): Response<ApiResponse<Accident>>

    // Emergency Contacts
    @POST("api/contacts/pairing")
    suspend fun pairing(@Header("Authorization") auth: String): Response<ApiResponse<Map<String, String>>>

    @POST("api/contacts/invitations/{id}/revoke")
    suspend fun revokeInvitation(@Header("Authorization") auth: String, @Path("id") id: Long): Response<ApiResponse<Unit>>

    @GET("api/accidents/request/{id}")
    suspend fun lookupReport(@Header("Authorization") auth: String, @Path("id") id: String): Response<ApiResponse<Accident>>

    @GET("api/contacts")
    suspend fun getContacts(@Header("Authorization") authHeader: String): Response<ApiResponse<List<EmergencyContact>>>

    @POST("api/contacts")
    suspend fun addContact(
        @Header("Authorization") authHeader: String,
        @Body request: ContactRequest
    ): Response<ApiResponse<EmergencyContact>>

    @PUT("api/contacts/{id}")
    suspend fun updateContact(
        @Header("Authorization") authHeader: String,
        @Path("id") contactId: Long,
        @Body request: ContactRequest
    ): Response<ApiResponse<EmergencyContact>>

    @DELETE("api/contacts/{id}")
    suspend fun deleteContact(
        @Header("Authorization") authHeader: String,
        @Path("id") contactId: Long
    ): Response<ApiResponse<Unit>>

    @GET("api/contacts/invitations/received")
    suspend fun getReceivedInvitations(
        @Header("Authorization") authHeader: String
    ): Response<ApiResponse<List<EmergencyContact>>>

    @POST("api/contacts/invitations/{id}/accept")
    suspend fun acceptInvitation(
        @Header("Authorization") authHeader: String,
        @Path("id") invitationId: Long
    ): Response<ApiResponse<EmergencyContact>>

    @POST("api/contacts/invitations/{id}/reject")
    suspend fun rejectInvitation(
        @Header("Authorization") authHeader: String,
        @Path("id") invitationId: Long
    ): Response<ApiResponse<Unit>>

    @POST("api/contacts/invitations/{id}/cancel")
    suspend fun cancelInvitation(
        @Header("Authorization") authHeader: String,
        @Path("id") invitationId: Long
    ): Response<ApiResponse<Unit>>

    // Vehicles - Add
    @POST("api/vehicles")
    suspend fun addVehicle(
        @Header("Authorization") authHeader: String,
        @Body request: VehicleRequest
    ): Response<ApiResponse<Vehicle>>

    // Profile update
    @PUT("api/auth/profile")
    suspend fun updateProfile(
        @Header("Authorization") authHeader: String,
        @Body request: UpdateProfileRequest
    ): Response<ApiResponse<User>>

    @POST("api/auth/fcm-token")
    suspend fun updateFcmToken(
        @Header("Authorization") authHeader: String,
        @Body request: FcmTokenRequest
    ): Response<ApiResponse<Unit>>

    // ── Hospital Auth & Operations ──
    @POST("api/hospitals/login")
    suspend fun hospitalLogin(@Body request: HospitalLoginRequest): Response<ApiResponse<HospitalLoginData>>

    @POST("api/hospitals/register")
    suspend fun hospitalRegister(@Body request: HospitalRegisterRequest): Response<ApiResponse<HospitalLoginData>>

    @GET("api/hospitals/me")
    suspend fun getHospitalProfile(@Header("Authorization") authHeader: String): Response<ApiResponse<Hospital>>

    @GET("api/hospitals/alerts")
    suspend fun getHospitalAlerts(@Header("Authorization") authHeader: String): Response<ApiResponse<List<EmergencyAlert>>>

    @GET("api/hospitals/alerts/{id}")
    suspend fun getHospitalAlertDetail(
        @Header("Authorization") authHeader: String,
        @Path("id") alertId: Long
    ): Response<ApiResponse<EmergencyAlert>>

    @POST("api/hospitals/alerts/{id}/dispatch")
    suspend fun dispatchAmbulance(
        @Header("Authorization") authHeader: String,
        @Path("id") alertId: Long,
        @Body request: AmbulanceDispatchRequest
    ): Response<ApiResponse<EmergencyAlert>>

    @POST("api/hospitals/alerts/{id}/admit")
    suspend fun admitPatient(
        @Header("Authorization") authHeader: String,
        @Path("id") alertId: Long,
        @Body notes: Map<String, String> = emptyMap()
    ): Response<ApiResponse<EmergencyAlert>>

    @GET("api/hospitals/stats")
    suspend fun getHospitalStats(@Header("Authorization") authHeader: String): Response<ApiResponse<HospitalStats>>

    @PUT("api/hospitals/fleet")
    suspend fun updateHospitalFleet(
        @Header("Authorization") authHeader: String,
        @Body request: UpdateFleetRequest
    ): Response<ApiResponse<Hospital>>

    // Public Hospital Data for Map
    @GET("api/hospitals/nearby")
    suspend fun getNearbyHospitals(
        @Header("Authorization") authHeader: String,
        @Query("lat") lat: Double,
        @Query("lon") lon: Double,
        @Query("radius_km") radiusKm: Double = 10.0
    ): Response<ApiResponse<List<Hospital>>>

    // ── Emergency Call Endpoints ──
    @POST("api/calls/history/search")
    suspend fun searchCallHistory(
        @Header("Authorization") authHeader: String,
        @Body filters: HistorySearch
    ): Response<List<EmergencyHistoryEntry>>

    @GET("api/calls/history")
    suspend fun getEmergencyHistory(@Header("Authorization") authHeader: String, @Query("before_id") beforeId: Int? = null, @Query("missed_only") missedOnly: Boolean = false): Response<List<EmergencyHistoryEntry>>

    @GET("api/calls/history/{session_id}")
    suspend fun getEmergencyHistoryDetail(@Header("Authorization") authHeader: String, @Path("session_id") sessionId: Int): Response<EmergencyHistoryEntry>

    @GET("api/calls/history/{session_id}/accident")
    suspend fun getEmergencyHistoryAccident(@Header("Authorization") authHeader: String, @Path("session_id") sessionId: Int): Response<EmergencyHistoryAccident>

    @GET("api/calls/unread-count")
    suspend fun getEmergencyUnreadCount(@Header("Authorization") authHeader: String): Response<EmergencyUnreadCount>

    @PATCH("api/calls/history/{session_id}/read")
    suspend fun markEmergencyHistoryRead(@Header("Authorization") authHeader: String, @Path("session_id") sessionId: Int): Response<EmergencyHistoryRead>

    @POST("api/calls/{session_id}/callback")
    suspend fun startHistoryCallback(@Header("Authorization") authHeader: String, @Path("session_id") sessionId: Int, @Body request: HistoryCallbackRequest): Response<EmergencyCallSession>

    @GET("api/calls/active")
    suspend fun getActiveCalls(@Header("Authorization") authHeader: String): Response<List<EmergencyCallSession>>

    @GET("api/calls/{id}")
    suspend fun getCallDetails(
        @Header("Authorization") authHeader: String,
        @Path("id") sessionId: Int
    ): Response<EmergencyCallSession>

    @POST("api/calls/{id}/accept")
    suspend fun acceptCall(
        @Header("Authorization") authHeader: String,
        @Path("id") sessionId: Int
    ): Response<ApiResponse<CallAcceptResponse>>

    @POST("api/calls/{id}/reject")
    suspend fun rejectCall(
        @Header("Authorization") authHeader: String,
        @Path("id") sessionId: Int,
        @Body request: CallActionRequest
    ): Response<ApiResponse<Unit>>

    @POST("api/calls/{id}/token")
    suspend fun getCallToken(
        @Header("Authorization") authHeader: String,
        @Path("id") sessionId: Int
    ): Response<CallTokenResponse>

    @POST("api/calls/{id}/end")
    suspend fun endCall(
        @Header("Authorization") authHeader: String,
        @Path("id") sessionId: Int
    ): Response<ApiResponse<Unit>>
}
