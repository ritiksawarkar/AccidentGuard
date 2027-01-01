
package com.accidentguard.ui.navigation

import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation.NavHostController
import androidx.navigation.NavType
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.navArgument

import com.accidentguard.data.local.TokenManager
import com.accidentguard.data.service.LocationService
import com.accidentguard.hospitalmodule.ui.navigation.HospitalModuleRoot
import com.accidentguard.ui.accidents.AccidentHistoryScreen
import com.accidentguard.ui.call.ActiveCallScreen
import com.accidentguard.ui.call.CallViewModel
import com.accidentguard.ui.call.IncomingCallScreen
import com.accidentguard.ui.contacts.EmergencyContactsScreen
import com.accidentguard.ui.crash.CrashAlertScreen
import com.accidentguard.ui.dashboard.DashboardScreen
import com.accidentguard.ui.driver.AmbulanceDutyScreen
import com.accidentguard.ui.driver.DriverRescueScreen
import com.accidentguard.ui.hospital.HospitalDashboardScreen
import com.accidentguard.ui.location.GpsRequiredScreen
import com.accidentguard.ui.location.LiveLocationScreen
import com.accidentguard.ui.location.PermissionRequiredScreen
import com.accidentguard.ui.login.LoginScreen
import com.accidentguard.ui.login.OtpVerificationScreen
import com.accidentguard.ui.register.RegisterScreen
import com.accidentguard.ui.security.BiometricLockScreen
import com.accidentguard.ui.settings.SecuritySettingsScreen
import com.accidentguard.ui.settings.SettingsScreen
import com.accidentguard.ui.splash.SplashScreen
import com.accidentguard.ui.vehicle.VehicleMonitoringScreen
import com.accidentguard.ui.vehicle.MyVehiclesScreen
import com.accidentguard.ui.vehicle.AddVehicleScreen
import com.accidentguard.ui.emergency.EmergencyOverviewScreen
import com.accidentguard.ui.emergency.EmergencyTimelineScreen
import com.accidentguard.ui.emergency.HospitalResponseScreen
import com.accidentguard.ui.emergency.AmbulanceTrackingScreen
import com.accidentguard.ui.emergency.FamilyRescueLookupScreen
import com.accidentguard.ui.emergency.AdmissionStatusScreen
import com.accidentguard.ui.notification.UserNotificationsScreen
import com.accidentguard.ui.profile.UserProfileScreen
import com.accidentguard.viewmodel.*

@Composable
fun AccidentGuardNavGraph(navController: NavHostController) {

    val context = LocalContext.current
    val lifecycleOwner = LocalLifecycleOwner.current

    val tokenManager = remember {
        TokenManager(context)
    }

    val locationViewModel: LocationViewModel = viewModel()

    val locationState by locationViewModel.uiState.collectAsStateWithLifecycle()

    // Recheck permissions and GPS whenever the app resumes.
    DisposableEffect(lifecycleOwner) {

        val observer = LifecycleEventObserver { _, event ->

            if (event == Lifecycle.Event.ON_RESUME) {
                LocationService.appVisible = true
                locationViewModel.checkRequirements()
            } else if (event == Lifecycle.Event.ON_PAUSE) {
                LocationService.appVisible = false
            }
        }

        lifecycleOwner.lifecycle.addObserver(observer)

        onDispose {
            LocationService.appVisible = false
            lifecycleOwner.lifecycle.removeObserver(observer)
        }
    }

    val hasToken = tokenManager.isLoggedIn()
    val isHospital = tokenManager.isHospital()
    val isBiometricEnabled = tokenManager.isBiometricEnabled()

    var isAppUnlocked by remember {
        mutableStateOf(!isBiometricEnabled)
    }

    // Automatically navigate after permission/GPS requirements are satisfied.
    LaunchedEffect(
        locationState.hasPermission,
        locationState.hasAudioPermission,
        locationState.isGpsEnabled,
        hasToken
    ) {

        if (!hasToken) return@LaunchedEffect

        val currentRoute =
            navController.currentBackStackEntry?.destination?.route

        if (
            locationState.hasPermission &&
            locationState.hasAudioPermission
        ) {

            if (currentRoute == Screen.PermissionRequired.route) {

                if (locationState.isGpsEnabled) {

                    navController.navigate(
                        if (isHospital) {
                            Screen.HospitalDashboard.route
                        } else {
                            Screen.Dashboard.route
                        }
                    ) {
                        popUpTo(Screen.PermissionRequired.route) {
                            inclusive = true
                        }
                    }

                } else {

                    navController.navigate(Screen.GpsRequired.route) {
                        popUpTo(Screen.PermissionRequired.route) {
                            inclusive = true
                        }
                    }
                }

            } else if (
                currentRoute == Screen.GpsRequired.route &&
                locationState.isGpsEnabled
            ) {

                navController.navigate(
                    if (isHospital) {
                        Screen.HospitalDashboard.route
                    } else {
                        Screen.Dashboard.route
                    }
                ) {
                    popUpTo(Screen.GpsRequired.route) {
                        inclusive = true
                    }
                }
            }
        }
    }

    // GPS/provider changes within a session must not replace the running
    // navigation graph. The screens and lifecycle observer handle recovery.
    val startDest = remember(hasToken, isHospital, isAppUnlocked) {
        when {
            !hasToken -> Screen.Splash.route
            isBiometricEnabled && !isAppUnlocked -> Screen.BiometricLock.route
            !locationState.hasPermission || !locationState.hasAudioPermission -> Screen.PermissionRequired.route
            !locationState.isGpsEnabled -> Screen.GpsRequired.route
            isHospital -> Screen.HospitalDashboard.route
            else -> Screen.Dashboard.route
        }
    }

    NavHost(
        navController = navController,
        startDestination = startDest,
        enterTransition = { fadeIn(animationSpec = tween(200)) },
        exitTransition = { fadeOut(animationSpec = tween(160)) },
        popEnterTransition = { fadeIn(animationSpec = tween(200)) },
        popExitTransition = { fadeOut(animationSpec = tween(160)) }
    ) {

        // ---------------------------------------------------------
        // SPLASH
        // ---------------------------------------------------------

        composable(Screen.Splash.route) {

            SplashScreen(
                onSplashFinished = {

                    val destination =
                        if (tokenManager.isLoggedIn()) {

                            when {

                                isBiometricEnabled ->
                                    Screen.BiometricLock.route

                                !locationState.hasPermission ||
                                        !locationState.hasAudioPermission ->
                                    Screen.PermissionRequired.route

                                !locationState.isGpsEnabled ->
                                    Screen.GpsRequired.route

                                tokenManager.isHospital() ->
                                    Screen.HospitalDashboard.route

                                else ->
                                    Screen.Dashboard.route
                            }

                        } else {
                            Screen.Login.route
                        }

                    navController.navigate(destination) {
                        popUpTo(Screen.Splash.route) {
                            inclusive = true
                        }
                    }
                }
            )
        }

        // ---------------------------------------------------------
        // BIOMETRIC LOCK
        // ---------------------------------------------------------

        composable(Screen.BiometricLock.route) {

            BiometricLockScreen(

                onSuccess = {

                    isAppUnlocked = true

                    val destination =
                        when {

                            !locationState.hasPermission ||
                                    !locationState.hasAudioPermission ->
                                Screen.PermissionRequired.route

                            !locationState.isGpsEnabled ->
                                Screen.GpsRequired.route

                            isHospital ->
                                Screen.HospitalDashboard.route

                            else ->
                                Screen.Dashboard.route
                        }

                    navController.navigate(destination) {
                        popUpTo(Screen.BiometricLock.route) {
                            inclusive = true
                        }
                    }
                },

                onLogout = {

                    tokenManager.clear()

                    navController.navigate(Screen.Login.route) {
                        popUpTo(Screen.BiometricLock.route) {
                            inclusive = true
                        }
                    }
                }
            )
        }

        // ---------------------------------------------------------
        // PERMISSION REQUIRED
        // ---------------------------------------------------------

        composable(Screen.PermissionRequired.route) {

            PermissionRequiredScreen(

                onPermissionGranted = {

                    locationViewModel.checkRequirements()

                    val nextDestination =
                        if (!locationViewModel.uiState.value.isGpsEnabled) {
                            Screen.GpsRequired.route
                        } else if (isHospital) {
                            Screen.HospitalDashboard.route
                        } else {
                            Screen.Dashboard.route
                        }

                    navController.navigate(nextDestination) {
                        popUpTo(Screen.PermissionRequired.route) {
                            inclusive = true
                        }
                    }
                }
            )
        }

        // ---------------------------------------------------------
        // GPS REQUIRED
        // ---------------------------------------------------------

        composable(Screen.GpsRequired.route) {
            GpsRequiredScreen()
        }

        // ---------------------------------------------------------
        // LOGIN
        // ---------------------------------------------------------

        composable(Screen.Login.route) {
            // Bottom navigation saves popped tabs, including their ViewModels.
            // A logout popUpTo alone leaves these available for restoreState.
            LaunchedEffect(navController) {
                navController.graph.mapNotNull { it.route }.forEach { route ->
                    try {
                        navController.clearBackStack(route)
                    } catch (e: NullPointerException) {
                        android.util.Log.w(
                            "AccidentGuardNavigation",
                            "Unable to clear saved navigation state",
                            e
                        )
                    }
                }
            }

            LoginScreen(
                viewModel = viewModel(),

                onLoginSuccess = { role ->

                    isAppUnlocked = true

                    navController.navigate(
                        if (role == "hospital") {
                            Screen.HospitalDashboard.route
                        } else {
                            Screen.Dashboard.route
                        }
                    ) {
                        popUpTo(Screen.Login.route) {
                            inclusive = true
                        }
                    }
                },

                onNavigateToRegister = {
                    navController.navigate(Screen.Register.route)
                },

                onNavigateTo2FA = { email, role ->

                    navController.navigate(
                        Screen.OtpVerification.createRoute(email, role)
                    )
                }
            )
        }

        // ---------------------------------------------------------
        // OTP VERIFICATION
        // ---------------------------------------------------------

        composable(
            route = Screen.OtpVerification.route,
            arguments = listOf(
                navArgument("email") {
                    type = NavType.StringType
                },
                navArgument("role") {
                    type = NavType.StringType
                }
            )
        ) { backStackEntry ->

            val email =
                backStackEntry.arguments?.getString("email") ?: ""

            val role =
                backStackEntry.arguments?.getString("role") ?: ""

            OtpVerificationScreen(
                email = email,
                role = role,
                viewModel = viewModel(),
                onVerified = { verifiedRole ->
                    isAppUnlocked = true
                    navController.navigate(
                        if (verifiedRole == "hospital") {
                            Screen.HospitalDashboard.route
                        } else {
                            Screen.Dashboard.route
                        }
                    ) {
                        popUpTo(Screen.Login.route) {
                            inclusive = true
                        }
                    }
                },
                onBack = {
                    navController.popBackStack()
                }
            )
        }

        // ---------------------------------------------------------
        // DASHBOARD AND OTHER MAIN SCREENS
        // ---------------------------------------------------------

        composable(Screen.Dashboard.route) {
            val login = tokenManager.loginInstance()
            val server = tokenManager.getServerUrl()
            var personal by rememberSaveable(login, server) { mutableStateOf(false) }
            var authorizationChecked by remember(login, server) { mutableStateOf(false) }
            var resumedRescue by rememberSaveable(login, server) { mutableStateOf(false) }
            var authorized by remember(login, server) { mutableStateOf(false) }
            var pending by remember(login, server) { mutableStateOf(false) }
            LaunchedEffect(login, server) {
                try {
                    val membership = kotlinx.coroutines.withTimeoutOrNull(4500L) {
                        com.accidentguard.hospitalmodule.ui.screens.requireFleetData(
                            com.accidentguard.data.api.RetrofitClient.apiService.getDriverMemberships(
                                "Bearer ${tokenManager.getAuthToken()}"
                            )
                        )
                    }
                    if (membership != null && tokenManager.isLoggedIn() && !tokenManager.isHospital() &&
                        tokenManager.loginInstance() == login && tokenManager.getServerUrl() == server) {
                        val rows = com.accidentguard.ui.driver.driverRecords(membership, "memberships", "items")
                        authorized = rows.any { it.get("driver_authorized")?.takeIf { v -> v.isJsonPrimitive }?.asString == "true" }
                        pending = rows.any { it.get("status")?.takeIf { v -> v.isJsonPrimitive }?.asString == "PENDING" }
                    }
                } catch (e: kotlinx.coroutines.CancellationException) { throw e }
                catch (_: Exception) { /* No role elevation when authorization cannot be checked. */ }
                finally { authorizationChecked = true }
            }
            if (!authorizationChecked) {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
            } else if (authorized && !personal) {
                AmbulanceDutyScreen(navController, onPersonalMode = { personal = true },
                    autoResume = !resumedRescue, onAutoResume = { resumedRescue = true })
            } else {
                val openDriver: (() -> Unit)? = when {
                    authorized -> { { personal = false } }
                    pending -> { { navController.navigate(Screen.AmbulanceDuty.route) } }
                    else -> null
                }
                DashboardScreen(navController, viewModel(), onOpenDriverMode = openDriver)
            }
        }

        composable(Screen.HospitalDashboard.route) {
            HospitalModuleRoot(
                hospitalName = tokenManager.getUserName(),
                hospitalEmail = tokenManager.getUserEmail(),
                hospitalPhone = tokenManager.getUserPhone(),
                hospitalCity = tokenManager.getHospitalCity(),
                hospitalAddress = tokenManager.getHospitalAddress(),
                onExitHospitalModule = {
                    tokenManager.clear()
                    navController.navigate(Screen.Login.route) {
                        popUpTo(0) { inclusive = true }
                    }
                }
            )
        }

        composable(Screen.LiveLocation.route) {
            LiveLocationScreen(navController, viewModel())
        }

        composable(Screen.SecuritySettings.route) {
            SecuritySettingsScreen(navController, tokenManager)
        }

        composable(Screen.Register.route) {
            RegisterScreen(
                viewModel(),
                {
                    navController.popBackStack()
                },
                {
                    navController.popBackStack()
                }
            )
        }

        composable(Screen.Settings.route) {
            SettingsScreen(navController, tokenManager, viewModel())
        }

        composable(Screen.AmbulanceDuty.route) {

            AmbulanceDutyScreen(navController)
        }

        composable(
            route = Screen.DriverRescue.route,
            arguments = listOf(
                navArgument("dispatchId") {
                    type = NavType.LongType
                }
            )
        ) { entry ->

            val dispatchId =
                entry.arguments?.getLong("dispatchId")
                    ?: return@composable

            DriverRescueScreen(
                navController,
                dispatchId
            )
        }


        composable(Screen.CallDetails.route, arguments = listOf(navArgument("callId") {
            type = NavType.IntType
        })) { entry ->
            val id = entry.arguments?.getInt("callId") ?: return@composable
            val origin = remember(entry) { navController.previousBackStackEntry ?: entry }
            com.accidentguard.ui.contacts.CallDetailsScreen(navController, id, viewModel(origin))
        }

        composable(Screen.EmergencyContacts.route) {
            EmergencyContactsScreen(navController, viewModel())
        }
        composable(Screen.EmergencyContactsHistory.route) {
            EmergencyContactsScreen(navController, viewModel(), startInHistory = true)
        }

        composable(Screen.FamilyRescue.route) {
            FamilyRescueLookupScreen(navController)
        }


        composable(Screen.AccidentHistory.route) {
            AccidentHistoryScreen(navController, viewModel())
        }
        composable(Screen.AccidentReport.route, arguments = listOf(navArgument("accidentId") {
            type = NavType.LongType
        })) { entry ->
            val id = entry.arguments?.getLong("accidentId") ?: -1L
            val origin = remember(entry) {
                navController.previousBackStackEntry?.takeIf { it.destination.route == Screen.AccidentHistory.route } ?: entry
            }
            com.accidentguard.ui.accidents.AccidentReportScreen(navController, id, viewModel(origin))
        }

        composable(Screen.VehicleMonitoring.route) {
            VehicleMonitoringScreen(navController, viewModel())
        }

        composable(Screen.CrashAlert.route) {
            CrashAlertScreen(navController, viewModel())
        }

        composable(Screen.MyVehicles.route) {
            MyVehiclesScreen(navController, viewModel())
        }

        composable(Screen.AddVehicle.route) {
            AddVehicleScreen(navController, viewModel())
        }

        composable(Screen.EmergencyOverview.route) {
            EmergencyOverviewScreen(navController)
        }

        composable(
            route = Screen.EmergencyTimeline.route,
            arguments = listOf(
                navArgument("accidentId") {
                    type = NavType.StringType
                    defaultValue = ""
                }
            )
        ) { backStackEntry ->
            val accidentId = backStackEntry.arguments?.getString("accidentId") ?: ""
            EmergencyTimelineScreen(navController, accidentId)
        }

        composable(
            route = Screen.HospitalResponse.route,
            arguments = listOf(
                navArgument("accidentId") {
                    type = NavType.StringType
                    defaultValue = ""
                }
            )
        ) { backStackEntry ->
            val accidentId = backStackEntry.arguments?.getString("accidentId") ?: ""
            HospitalResponseScreen(navController, accidentId)
        }

        composable(
            route = Screen.AmbulanceTracking.route,
            arguments = listOf(
                navArgument("accidentId") {
                    type = NavType.StringType
                    defaultValue = ""
                }
            )
        ) { backStackEntry ->
            val accidentId = backStackEntry.arguments?.getString("accidentId") ?: ""
            AmbulanceTrackingScreen(navController, accidentId)
        }

        composable(
            route = Screen.AdmissionStatus.route,
            arguments = listOf(
                navArgument("accidentId") {
                    type = NavType.StringType
                    defaultValue = ""
                }
            )
        ) { backStackEntry ->
            val accidentId = backStackEntry.arguments?.getString("accidentId") ?: ""
            AdmissionStatusScreen(navController, accidentId)
        }

        composable(Screen.UserProfile.route) {
            UserProfileScreen(navController, tokenManager)
        }

        composable(Screen.Notifications.route) {
            UserNotificationsScreen(navController)
        }

        // ---------------------------------------------------------
        // INCOMING EMERGENCY CALL
        // ---------------------------------------------------------

        composable(Screen.IncomingCall.route, arguments = listOf(
            navArgument("sessionId") { type = NavType.IntType },
            navArgument("autoAccept") { type = NavType.BoolType; defaultValue = false }
        )) { entry ->
            val id = entry.arguments?.getInt("sessionId") ?: return@composable
            val model: CallViewModel = viewModel(factory = ViewModelFactory(context))
            IncomingCallScreen(id, entry.arguments?.getBoolean("autoAccept") == true, model,
                onJoin = {
                    if (navController.currentBackStackEntry == entry) {
                        navController.navigate(Screen.ActiveCall.createRoute(id)) {
                            popUpTo(Screen.IncomingCall.route) { inclusive = true }
                            launchSingleTop = true
                        }
                    }
                },
                onClose = { if (navController.currentBackStackEntry == entry) navController.popBackStack() })
        }
        composable(Screen.ActiveCall.route, arguments = listOf(navArgument("sessionId") { type = NavType.IntType })) { entry ->
            val id = entry.arguments?.getInt("sessionId") ?: return@composable
            ActiveCallScreen(id) {
                if (navController.currentBackStackEntry == entry) navController.popBackStack()
            }
        }
    }
}
