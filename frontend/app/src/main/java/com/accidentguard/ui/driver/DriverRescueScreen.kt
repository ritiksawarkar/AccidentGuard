package com.accidentguard.ui.driver

import android.os.SystemClock
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.navigation.NavController

import com.accidentguard.data.api.RetrofitClient
import com.accidentguard.data.local.TokenManager
import com.accidentguard.data.sync.RescueWebSocket
import com.accidentguard.data.service.AmbulanceGpsService
import com.accidentguard.ui.components.LiveRescueMap
import com.accidentguard.ui.components.UserTopBar
import com.accidentguard.ui.theme.*
import com.accidentguard.hospitalmodule.ui.screens.requireFleetData

import com.google.gson.JsonObject
import com.google.gson.JsonParser

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

import java.util.Locale


private data class RescueAction(
    val code: String,
    val label: String
)


private fun rescueAction(
    status: String
): RescueAction? =

    when (status) {

        "ASSIGNED" -> RescueAction(
            "ACCEPT_RESCUE",
            "Accept Rescue"
        )

        "EN_ROUTE_TO_VICTIM" -> RescueAction(
            "ARRIVE_AT_VICTIM",
            "Arrived at Victim"
        )

        "ARRIVED_AT_VICTIM" -> RescueAction(
            "PICK_UP_PATIENT",
            "Confirm Patient Pickup"
        )

        "PATIENT_PICKED_UP" -> RescueAction(
            "START_HOSPITAL_TRANSPORT",
            "Start Hospital Transport"
        )

        "EN_ROUTE_TO_HOSPITAL" -> RescueAction(
            "ARRIVE_AT_HOSPITAL",
            "Arrived at Hospital"
        )

        "ARRIVED_AT_HOSPITAL" -> RescueAction(
            "REQUEST_HANDOVER",
            "Request Handover"
        )

        else -> null
    }


private fun rescueLabel(
    status: String
): String =

    status.replace('_', ' ')
        .lowercase()
        .replaceFirstChar {
            it.uppercase()
        }


@Composable
fun DriverRescueScreen(

    navController: NavController,

    dispatchId: Long
) {

    val context = LocalContext.current

    val tokens = remember(context) {

        TokenManager(context)
    }

    val session = remember {

        tokens.loginInstance()
    }

    val scope = rememberCoroutineScope()

    val colors = LocalUserColors.current

    val gpsState by AmbulanceGpsService.state
        .collectAsState()
    val localLocation by AmbulanceGpsService.displayLocation.collectAsState()
    val originalServer = remember(session) { tokens.getServerUrl() }
    val originalToken = remember(session) { tokens.getAuthToken() }
    val localFix = localLocation?.takeIf {
        it.session == session && it.server == originalServer &&
            tokens.getServerUrl() == originalServer && tokens.getAuthToken() == originalToken
    }?.fix
    var localFresh by remember(localFix) {
        mutableStateOf(localFix?.let { SystemClock.elapsedRealtime() - it.elapsedMs in 0L..15_000L } == true)
    }
    LaunchedEffect(localFix) {
        val age = localFix?.let { SystemClock.elapsedRealtime() - it.elapsedMs }
        localFresh = age != null && age in 0L..15_000L
        if (localFresh && age != null) {
            delay((15_001L - age).coerceAtLeast(1L))
            localFresh = false
        }
    }

    var snapshot by remember(dispatchId) {

        mutableStateOf<JsonObject?>(null)
    }

    var loading by remember {

        mutableStateOf(false)
    }

    var busy by remember {

        mutableStateOf(false)
    }

    var error by remember {

        mutableStateOf<String?>(null)
    }

    // Keep action feedback separate from transient REST/WebSocket errors.
    var notice by remember(session, dispatchId) {
        mutableStateOf<String?>(null)
    }

    var arrivalChecking by remember(session, dispatchId) {
        mutableStateOf(false)
    }

    var socketConnected by remember {
        mutableStateOf(false)
    }

    var socketRejected by remember {
        mutableStateOf(false)
    }

    var socketGeneration by remember {
        mutableStateOf(0)
    }

    var current by remember {

        mutableStateOf(false)
    }

    var unavailable by remember {

        mutableStateOf(false)
    }

    var pendingAction by remember {

        mutableStateOf<RescueAction?>(null)
    }

    var pendingRevision by remember {

        mutableStateOf<Long?>(null)
    }

    var problemDialog by remember {

        mutableStateOf(false)
    }

    var problemType by remember {

        mutableStateOf("BREAKDOWN")
    }

    var problemDetails by remember {

        mutableStateOf("")
    }


    fun sessionValid(): Boolean =

        tokens.isLoggedIn() &&
        tokens.getUserRole() == "user" &&
        tokens.loginInstance() == session &&
        tokens.getAuthToken() == originalToken &&
        tokens.getServerUrl() == originalServer


    fun auth(): String {

        check(sessionValid()) {

            "Driver session expired."
        }

        return "Bearer ${tokens.getAuthToken()}"
    }


    suspend fun refresh() {

        if (loading) return

        loading = true

        try {

            val response = RetrofitClient.apiService
                .getDriverRescueNavigation(
                    auth(),
                    dispatchId
                )

            check(sessionValid())

            if (
                response.code() == 401 ||
                response.code() == 403 ||
                response.code() == 404
            ) {

                snapshot = null

                current = false

                unavailable = true

                error =
                    "Rescue unavailable or driver access changed."

                return
            }

            val result =
                requireFleetData(response)
                    .asJsonObject

            check(
                result.numberValue("dispatch_id") ==
                    dispatchId
            ) {

                "Unexpected rescue identity."
            }

            if (socketRejected) {
                socketRejected = false
                socketGeneration++
            }

            snapshot = result

            current = true

            unavailable = false

            error = null

        } catch (e: CancellationException) {

            throw e

        } catch (e: Exception) {

            current = false

            error =
                e.message ?: "Unable to refresh rescue."

            if (!sessionValid()) {

                snapshot = null

                unavailable = true
            }

        } finally {

            loading = false
        }
    }


    fun perform(
        operation: suspend () -> Unit
    ) {

        if (
            busy ||
            loading ||
            !current ||
            !sessionValid()
        ) return

        busy = true

        error = null

        notice = null

        scope.launch {

            try {

                operation()

                check(sessionValid())

                notice =
                    "Server confirmed rescue update."

            } catch (e: CancellationException) {

                throw e

            } catch (e: Exception) {

                notice =
                    "Action not confirmed: " +
                        (e.message ?: "Connection unavailable")

            } finally {

                current = false

                try {

                    refresh()

                } finally {

                    busy = false
                }
            }
        }
    }


    suspend fun performArrival(selected: RescueAction, expected: Long) {
        val originalToken = tokens.getAuthToken()
        val originalServer = tokens.getServerUrl()
        fun sameSession(): Boolean = sessionValid() &&
            tokens.getAuthToken() == originalToken && tokens.getServerUrl() == originalServer

        check(sameSession()) { "Driver session changed." }
        val deadline = SystemClock.elapsedRealtime() + ArrivalVerificationPolicy.GPS_WAIT_BUDGET_MS
        val boostToken = AmbulanceGpsService.beginArrivalVerification(context)
        arrivalChecking = true
        notice = "Verifying arrival automatically. No need to press the button again."
        try {
            for (attempt in 1..ArrivalVerificationPolicy.MAX_ATTEMPTS) {
                check(sameSession()) { "Driver session changed." }
                val beforeUpload = AmbulanceGpsService.state.value.lastUploadElapsedMs ?: -1L
                // A successful reply is required. Never repeat an ambiguous
                // network failure or use a new revision without user consent.
                val response = RetrofitClient.apiService.performDriverRescueAction(
                    auth(), dispatchId,
                    mapOf("action" to selected.code, "expected_revision" to expected)
                )
                check(sameSession()) { "Driver session changed." }
                if (response.isSuccessful) {
                    requireFleetData(response)
                    return
                }
                val code = try {
                    val raw = response.errorBody()?.string()
                    if (raw.isNullOrBlank()) null else
                        JsonParser.parseString(raw).asJsonObject
                            .getAsJsonObject("error")?.get("code")?.asString
                } catch (e: CancellationException) {
                    throw e
                } catch (_: Exception) {
                    null
                }
                val failure = ArrivalVerificationPolicy.failureMessage(code, response.code())
                if (!ArrivalVerificationPolicy.canRetry(response.code(), code) ||
                    attempt == ArrivalVerificationPolicy.MAX_ATTEMPTS) {
                    throw IllegalStateException(failure)
                }
                notice = "Waiting for a fresh, accurate GPS fix. Verification will retry automatically."
                var ready = false
                while (SystemClock.elapsedRealtime() < deadline) {
                    check(sameSession()) { "Driver session changed." }
                    if (!AmbulanceGpsService.requirementsReady(context)) break
                    val gps = AmbulanceGpsService.state.value
                    if (ArrivalVerificationPolicy.freshAcknowledgedFix(
                            gps.running, gps.status, gps.accuracyM, gps.lastUploadElapsedMs,
                            beforeUpload, SystemClock.elapsedRealtime()
                        )) {
                        ready = true
                        break
                    }
                    if (!gps.running) break
                    delay(350L)
                }
                if (!ready || SystemClock.elapsedRealtime() >= deadline) {
                    throw IllegalStateException(failure)
                }
                // Retry only after an explicitly rejected GPS check and a newer
                // server-acknowledged fix. The original revision still applies.
            }
        } finally {
            AmbulanceGpsService.endArrivalVerification(boostToken)
            arrivalChecking = false
        }
    }

    // Initial REST snapshot and periodic refresh.
    // WebSocket transport will be connected separately.

    LaunchedEffect(
        session,
        dispatchId
    ) {

        while (
            sessionValid()
        ) {

            if (
                !busy && !loading &&
                !socketConnected
            ) {

                refresh()
            }

            delay(5000L)
        }
    }



    val socketId = dispatchId

    LaunchedEffect(
        session,
        socketId,
        socketGeneration
    ) {

        socketConnected = false

        if (
            socketId == null ||
            socketId <= 0L ||
            socketRejected ||
            !sessionValid()
        ) return@LaunchedEffect

        val socketToken = tokens.getAuthToken()
            ?: return@LaunchedEffect

        val socketServer = tokens.getServerUrl()

        RescueWebSocket.observe(

            baseUrl = socketServer,

            path = "/ws/users/driver/dispatches/$socketId/navigation",

            authorization = "Bearer $socketToken",

            dispatchId = socketId,

            validSession = {
                sessionValid() &&
                tokens.getAuthToken() == socketToken &&
                tokens.getServerUrl() == socketServer
            },

            onSnapshot = { incoming ->

                if (sessionValid() && !busy && !loading) {

                    val previousRevision =
                        snapshot?.numberValue("revision")

                    val incomingRevision =
                        incoming.numberValue("revision")

                    if (
                        incomingRevision != null &&
                        (
                            previousRevision == null ||
                            incomingRevision >= previousRevision
                        )
                    ) {

                        snapshot = incoming

                        current = true

                        error = null
                    }
                }
            },

            onConnection = { connected ->

                socketConnected = connected

                if (!connected) {

                    current = false
                }
            },

            onAccessRejected = {

                socketRejected = true

                socketConnected = false

                snapshot = null

                current = false

                error = "Live rescue access unavailable."

                unavailable = true
            }
        )
    }

    val state = snapshot?.takeIf { sessionValid() }

    val status =
        state?.textValue("status")
            ?: "UNKNOWN"

    val revision =
        state?.numberValue("revision")

    val action =
        rescueAction(status)

    val enabled =
        current &&
        !busy &&
        !loading &&
        revision != null &&
        sessionValid()

    val location =
        state?.objectValue("location")

    val online =
        com.accidentguard.ui.components.freshRescueFix(state) && current &&
        state?.textValue("connectivity") == "ONLINE" &&
        location?.flagValue("is_live") == true

    val retainedRoute = com.accidentguard.ui.components.retainedRescueRoute(state)
    val displayFix = localFix?.takeIf {
        localFresh && gpsState.running && sessionValid() && !unavailable &&
            status in setOf("ASSIGNED", "EN_ROUTE_TO_VICTIM", "PATIENT_PICKED_UP", "EN_ROUTE_TO_HOSPITAL")
    }
    val lastPercent = state?.textValue("progress_percent")?.toDoubleOrNull()
    val offlineProgress = remember(retainedRoute, displayFix, online, lastPercent) {
        if (!online) com.accidentguard.ui.components.offlineRescueEstimate(retainedRoute, displayFix, lastPercent)
        else null
    }
    val estimate = com.accidentguard.ui.components.rescueEstimate(state, retainedRoute, online, offlineProgress)

    val progress =
        state?.textValue("progress_percent")
            ?.toFloatOrNull()
            ?.takeIf {
                it.isFinite() &&
                    it in 0f..100f
            }

    val reportable =
        status in setOf(

            "ASSIGNED",

            "EN_ROUTE_TO_VICTIM",

            "ARRIVED_AT_VICTIM",

            "PATIENT_PICKED_UP",

            "EN_ROUTE_TO_HOSPITAL"
        )

    Scaffold(

        containerColor = colors.background,

        topBar = {

            UserTopBar(

                title = "Active Rescue",

                subtitle = "Rescue #$dispatchId",

                onBackClick = {

                    if (!busy) {

                        navController.popBackStack()
                    }
                }
            )
        }
    ) { padding ->

        Column(

            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
                .verticalScroll(
                    rememberScrollState()
                )
                .padding(16.dp),

            verticalArrangement =
                Arrangement.spacedBy(14.dp)
        ) {

            if (
                loading && state == null ||
                busy
            ) {

                LinearProgressIndicator(
                    Modifier.fillMaxWidth()
                )
            }

            error?.let {

                Text(

                    it,

                    color = UserDangerRed
                )
            }

            if (state == null || action == null) {
                notice?.let { Text(it) }
            }

            if (state != null) {

                Card(

                    modifier = Modifier.fillMaxWidth(),

                    shape = RoundedCornerShape(18.dp)
                ) {

                    Column(

                        Modifier.padding(16.dp),

                        verticalArrangement =
                            Arrangement.spacedBy(8.dp)
                    ) {

                        Text(

                            rescueLabel(status),

                            style = MaterialTheme.typography
                                .headlineSmall,

                            fontWeight = FontWeight.Bold
                        )

                        Text(

                            when {

                                !current ->
                                    "Connection unavailable - last received status"

                                online ->
                                    "Ambulance GPS online"

                                else ->
                                    "Live GPS unavailable"
                            }
                        )

                        Text(

                            "GPS service: " +
                                rescueLabel(
                                    gpsState.status
                                )
                        )

                        if (
                            !gpsState.running &&
                            current
                        ) {

                            OutlinedButton(

                                enabled = !busy,

                                onClick = {

                                    if (
                                        !AmbulanceGpsService
                                            .start(context)
                                    ) {

                                        notice =
                                            "Enable precise GPS and retry."
                                    }
                                }
                            ) {

                                Text("Resume GPS Tracking")
                            }
                        }
                    }
                }

                val mapSnapshot = remember(
                    state,
                    current
                ) {

                    state.deepCopy().apply {

                        if (!current) {

                            addProperty(
                                "connectivity",
                                "OFFLINE"
                            )

                            objectValue("location")
                                ?.addProperty(
                                    "is_live",
                                    false
                                )
                        }
                    }
                }

                com.accidentguard.ui.components.RescueTurnGuidance(
                    snapshot = state,
                    live = online && retainedRoute != null && state.textValue("display_eta_type") == "LIVE_ESTIMATED"
                )

                if (!online && retainedRoute != null) {
                    Card(modifier = Modifier.fillMaxWidth()) {
                        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            Text("Cached navigation — not server live", fontWeight = FontWeight.Bold)
                            val cachedInstruction = offlineProgress?.instruction
                            if (cachedInstruction != null) {
                                Text("In approximately ${offlineProgress?.nextTurnM?.toInt() ?: 0} m: $cachedInstruction")
                            }
                            Text("Route may have changed. Verify road signs. Rescue actions require server confirmation; do not delay patient care.")
                        }
                    }
                }

                LiveRescueMap(

                    snapshot = mapSnapshot,
                    drivingMode = true,
                    localDisplayFix = displayFix,

                    modifier = Modifier
                        .fillMaxWidth()
                        .height(340.dp)
                )

                Card(

                    modifier = Modifier.fillMaxWidth(),

                    shape = RoundedCornerShape(18.dp)
                ) {

                    Column(

                        Modifier.padding(16.dp),

                        verticalArrangement =
                            Arrangement.spacedBy(10.dp)
                    ) {

                        Text(

                            when (
                                state.textValue(
                                    "navigation_leg"
                                )
                            ) {

                                "TO_VICTIM" ->
                                    "Navigate to patient"

                                "TO_HOSPITAL" ->
                                    "Navigate to hospital"

                                else ->
                                    "Navigation not active"
                            },

                            fontWeight = FontWeight.Bold
                        )

                        Row(

                            Modifier.fillMaxWidth(),

                            horizontalArrangement =
                                Arrangement.SpaceBetween
                        ) {

                            Column {

                                Text(

                                    estimate.eta,

                                    style = MaterialTheme
                                        .typography.headlineMedium
                                )

                                Text(estimate.etaLabel)
                            }

                            Column {

                                Text(

                                    estimate.distance,

                                    style = MaterialTheme
                                        .typography.headlineMedium
                                )

                                Text(estimate.distanceLabel)
                            }
                        }

                        if (
                            online &&
                            progress != null
                        ) {

                            LinearProgressIndicator(

                                progress = progress / 100f,

                                modifier =
                                    Modifier.fillMaxWidth()
                            )
                        }

                        Text(

                            "Estimated route time. Live traffic is not included.",

                            style = MaterialTheme
                                .typography.bodySmall
                        )
                    }
                }

                action?.let { next ->

                    Button(

                        modifier = Modifier
                            .fillMaxWidth()
                            .height(54.dp),

                        enabled = enabled,

                        onClick = {

                            pendingRevision = revision

                            pendingAction = next
                        }
                    ) {

                        Text(if (arrivalChecking) "Verifying arrival..." else next.label)
                    }
                    // Keep action feedback beside the action, even on long maps.
                    notice?.let { message ->
                        Card(modifier = Modifier.fillMaxWidth()) {
                            Column(
                                Modifier.padding(12.dp),
                                verticalArrangement = Arrangement.spacedBy(8.dp)
                            ) {
                                if (arrivalChecking) {
                                    LinearProgressIndicator(Modifier.fillMaxWidth())
                                }
                                Text(message)
                                if (arrivalChecking) {
                                    Text("Keep the app open. No need to repeat the action.",
                                        style = MaterialTheme.typography.bodySmall)
                                }
                            }
                        }
                    }
                }

                if (
                    status == "HANDOVER_PENDING"
                ) {

                    Text(

                        "Waiting for receiving hospital to confirm patient handover.",

                        fontWeight = FontWeight.Bold
                    )
                }

                if (
                    status == "ASSISTANCE_REQUIRED"
                ) {

                    Text(

                        "Hospital assistance required. Original rescue remains active.",

                        color = UserDangerRed,

                        fontWeight = FontWeight.Bold
                    )
                }

                if (reportable) {

                    OutlinedButton(

                        modifier = Modifier.fillMaxWidth(),

                        enabled = enabled,

                        onClick = {

                            pendingRevision = revision

                            problemType = "BREAKDOWN"

                            problemDetails = ""

                            problemDialog = true
                        }
                    ) {

                        Text(

                            "Report Ambulance Problem",

                            color = UserDangerRed
                        )
                    }
                }
            }

            if (unavailable) {

                OutlinedButton(

                    modifier = Modifier.fillMaxWidth(),

                    onClick = {

                        navController.popBackStack()
                    }
                ) {

                    Text("Return to Duty Dashboard")
                }
            }

            TextButton(

                enabled = !busy && !loading,

                onClick = {

                    scope.launch {
                        refresh()
                    }
                }
            ) {

                Text("Refresh Rescue")
            }
        }
    }


    pendingAction?.let { selected ->

        AlertDialog(

            onDismissRequest = {

                pendingAction = null
            },

            title = {

                Text(selected.label)
            },

            text = {

                Text(

                    "Confirm only after this rescue step has actually been completed."
                )
            },

            confirmButton = {

                Button(

                    enabled = enabled &&
                        pendingRevision == revision,

                    onClick = {

                        val expected =
                            pendingRevision
                                ?: return@Button

                        pendingAction = null

                        perform {
                            if (ArrivalVerificationPolicy.isArrival(selected.code)) {
                                performArrival(selected, expected)
                            } else {
                                requireFleetData(
                                    RetrofitClient.apiService.performDriverRescueAction(
                                        auth(), dispatchId,
                                        mapOf("action" to selected.code, "expected_revision" to expected)
                                    )
                                )
                            }
                        }
                    }
                ) {

                    Text("Confirm")
                }
            },

            dismissButton = {

                TextButton(

                    onClick = {

                        pendingAction = null
                    }
                ) {

                    Text("Cancel")
                }
            }
        )
    }


    if (problemDialog) {

        AlertDialog(

            onDismissRequest = {

                problemDialog = false
            },

            title = {

                Text("Report Emergency Assistance")
            },

            text = {

                Column(

                    verticalArrangement =
                        Arrangement.spacedBy(8.dp)
                ) {

                    listOf(

                        "BREAKDOWN" to
                            "Ambulance breakdown",

                        "AMBULANCE_ACCIDENT" to
                            "Ambulance accident"

                    ).forEach { (code, label) ->

                        Row {

                            RadioButton(

                                selected =
                                    problemType == code,

                                onClick = {

                                    problemType = code
                                }
                            )

                            Text(

                                label,

                                modifier = Modifier.padding(
                                    top = 12.dp
                                )
                            )
                        }
                    }

                    OutlinedTextField(

                        value = problemDetails,

                        onValueChange = {

                            problemDetails =
                                it.take(500)
                        },

                        label = {

                            Text("Problem details")
                        },

                        modifier =
                            Modifier.fillMaxWidth()
                    )

                    Text(

                        "The original patient rescue will remain active. The hospital must arrange assistance."
                    )
                }
            },

            confirmButton = {

                Button(

                    enabled = enabled &&
                        pendingRevision == revision,

                    onClick = {

                        val expected =
                            pendingRevision
                                ?: return@Button

                        val type = problemType

                        val details = problemDetails

                        problemDialog = false

                        perform {

                            requireFleetData(

                                RetrofitClient.apiService
                                    .reportAmbulanceProblem(

                                        auth(),

                                        dispatchId,

                                        mapOf(

                                            "problem_type" to type,

                                            "details" to details,

                                            "expected_revision" to
                                                expected
                                        )
                                    )
                            )
                        }
                    }
                ) {

                    Text("Report Problem")
                }
            },

            dismissButton = {

                TextButton(

                    onClick = {

                        problemDialog = false
                    }
                ) {

                    Text("Cancel")
                }
            }
        )
    }
}
