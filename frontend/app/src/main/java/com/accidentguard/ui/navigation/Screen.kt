package com.accidentguard.ui.navigation

sealed class Screen(val route: String) {
    object Splash : Screen("splash")
    object Login : Screen("login")
    object Register : Screen("register")
    object Dashboard : Screen("dashboard")
    object HospitalDashboard : Screen("hospital_dashboard")
    object VehicleMonitoring : Screen("vehicle_monitoring")
    object LiveLocation : Screen("live_location")
    object CrashAlert : Screen("crash_alert")
    object AccidentHistory : Screen("accident_history")
    object AccidentReport : Screen("accident_report/{accidentId}") {
        fun createRoute(id: Long) = "accident_report/$id"
    }
    object EmergencyContacts : Screen("emergency_contacts")
    object CallDetails : Screen("call_history_detail/{callId}") {
        fun createRoute(id: Int) = "call_history_detail/$id"
    }
    object EmergencyContactsHistory : Screen("emergency_contacts_history")
    object Settings : Screen("settings")
    object AmbulanceDuty : Screen("ambulance_duty")
    object FamilyRescue : Screen("family_rescue")

    object DriverRescue : Screen("driver_rescue/{dispatchId}") {
        fun createRoute(dispatchId: Long) =
            "driver_rescue/$dispatchId"
    }


    // New Screens from Reference Design
    object MyVehicles : Screen("my_vehicles")
    object AddVehicle : Screen("add_vehicle")
    object EmergencyOverview : Screen("emergency_overview")
    object EmergencyTimeline : Screen("emergency_timeline?accidentId={accidentId}") {
        fun createRoute(accidentId: String = "") = "emergency_timeline?accidentId=$accidentId"
    }
    object HospitalResponse : Screen("hospital_response?accidentId={accidentId}") {
        fun createRoute(accidentId: String = "") = "hospital_response?accidentId=$accidentId"
    }
    object AmbulanceTracking : Screen("ambulance_tracking?accidentId={accidentId}") {
        fun createRoute(accidentId: String = "") = "ambulance_tracking?accidentId=$accidentId"
    }
    object AdmissionStatus : Screen("admission_status?accidentId={accidentId}") {
        fun createRoute(accidentId: String = "") = "admission_status?accidentId=$accidentId"
    }
    object UserProfile : Screen("user_profile")
    object Notifications : Screen("user_notifications")

    // Safety & Security Screens
    object PermissionRequired : Screen("permission_required")
    object GpsRequired : Screen("gps_required")
    object BiometricLock : Screen("biometric_lock")
    object OtpVerification : Screen("otp_verification/{email}/{role}") {
        fun createRoute(email: String, role: String) = "otp_verification/$email/$role"
    }
    object SecuritySettings : Screen("security_settings")

    // Emergency Call Screens (Preserved)
    object IncomingCall : Screen("incoming_call/{sessionId}?autoAccept={autoAccept}") {
        fun createRoute(sessionId: Int, autoAccept: Boolean = false) =
            "incoming_call/$sessionId?autoAccept=$autoAccept"
    }
    object ActiveCall : Screen("active_call/{sessionId}") {
        fun createRoute(sessionId: Int) = "active_call/$sessionId"
    }
}
