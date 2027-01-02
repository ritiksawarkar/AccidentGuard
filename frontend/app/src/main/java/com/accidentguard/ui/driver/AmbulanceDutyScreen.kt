package com.accidentguard.ui.driver

import androidx.compose.foundation.Image
import androidx.compose.ui.res.painterResource
import com.accidentguard.R
import android.Manifest
import android.content.Intent
import android.os.Build
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.LocalShipping
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import com.accidentguard.ui.components.LiveRescueMap
import com.accidentguard.ui.navigation.Screen
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.navigation.NavController

import com.accidentguard.data.api.RetrofitClient
import com.accidentguard.data.local.TokenManager
import com.accidentguard.data.service.AmbulanceGpsService
import com.accidentguard.data.service.RescueAssignmentNotification
import kotlinx.coroutines.delay
import com.accidentguard.ui.components.UserTopBar
import com.accidentguard.ui.theme.*
import com.accidentguard.hospitalmodule.ui.screens.requireFleetData

import com.google.gson.JsonElement
import com.google.gson.JsonObject

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch


internal fun JsonObject.textValue(
    key: String
): String? =
    get(key)
        ?.takeIf { it.isJsonPrimitive }
        ?.asString


internal fun JsonObject.numberValue(
    key: String
): Long? =
    textValue(key)?.toLongOrNull()


internal fun JsonObject.flagValue(
    key: String
): Boolean? =
    textValue(key)?.toBooleanStrictOrNull()


internal fun JsonObject.objectValue(
    key: String
): JsonObject? =
    get(key)
        ?.takeIf { it.isJsonObject }
        ?.asJsonObject


internal fun driverRecords(
    payload: JsonElement,
    vararg keys: String
): List<JsonObject> {

    val records = when {

        payload.isJsonArray ->
            payload.asJsonArray

        payload.isJsonObject ->
            keys.firstNotNullOfOrNull { key ->

                payload.asJsonObject.get(key)
                    ?.takeIf { it.isJsonArray }
                    ?.asJsonArray
            }

        else -> null
    } ?: error("Unexpected driver records response.")

    return records.map {
        it.asJsonObject
    }
}


private fun readable(value: String): String =
    value.replace('_', ' ')
        .lowercase()
        .replaceFirstChar { it.uppercase() }


private fun hospitalLabel(
    row: JsonObject
): String =
    row.textValue("hospital_name")
        ?: row.objectValue("hospital")
            ?.textValue("name")
        ?: row.numberValue("hospital_id")
            ?.let { "Hospital #$it" }
        ?: "Registered hospital"


@Composable
fun AmbulanceDutyScreen(
    navController: NavController,
    onPersonalMode: (() -> Unit)? = null,
    autoResume: Boolean = false,
    onAutoResume: () -> Unit = {}
) {

    val context = LocalContext.current

    val colors = LocalUserColors.current

    val tokenManager = remember(context) {
        TokenManager(context)
    }

    val session = remember {
        tokenManager.loginInstance()
    }

    val scope = rememberCoroutineScope()

    var showGpsRecovery by remember {
        mutableStateOf(false)
    }

    var recoveryPassword by remember {
        mutableStateOf("")
    }

    var permissionMessage by remember {
        mutableStateOf<String?>(null)
    }

    val locationPermissionLauncher =
        rememberLauncherForActivityResult(
            ActivityResultContracts.RequestMultiplePermissions()
        ) {

            permissionMessage =
                if (
                    AmbulanceGpsService.requirementsReady(context)
                ) {
                    "Precise GPS is available."
                } else {
                    "Precise location and enabled GPS are required."
                }
        }

    val notificationPermissionLauncher =
        rememberLauncherForActivityResult(
            ActivityResultContracts.RequestPermission()
        ) { granted ->

            permissionMessage =
                if (granted) {
                    "Notifications enabled."
                } else {
                    "Assignment notifications are disabled."
                }
        }


    val gpsState by AmbulanceGpsService.state.collectAsState()

    val incomingAssignment by
        RescueAssignmentNotification.assignment.collectAsState()


    var invitations by remember {
        mutableStateOf<List<JsonObject>>(emptyList())
    }

    var memberships by remember {
        mutableStateOf<List<JsonObject>>(emptyList())
    }

    var duty by remember {
        mutableStateOf<JsonObject?>(null)
    }

    var transfer by remember(session) { mutableStateOf<JsonObject?>(null) }
    var awaiting by rememberSaveable(session) { mutableStateOf<Long?>(null) }
    var transferWarning by remember(session) { mutableStateOf<String?>(null) }
    var rescue by remember {
        mutableStateOf<JsonObject?>(null)
    }

    var loaded by remember {
        mutableStateOf(false)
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

    var notice by remember {
        mutableStateOf<String?>(null)
    }

    var confirmStop by remember {
        mutableStateOf(false)
    }

    fun validSession(): Boolean =
        tokenManager.isLoggedIn() &&
        tokenManager.getUserRole() == "user" &&
        tokenManager.loginInstance() == session

    fun authorization(): String {

        check(validSession()) {
            "User session expired. Please sign in again."
        }

        return "Bearer ${tokenManager.getAuthToken()}"
    }

    suspend fun refresh() {

        if (loading || !validSession()) return
        loading = true
        error = null
        loaded = false

        try {

            val api = RetrofitClient.apiService

            val auth = authorization()

            val invitationData = requireFleetData(
                api.getDriverInvitations(auth)
            )

            check(validSession())
            val membershipData = requireFleetData(
                api.getDriverMemberships(auth)
            )

            check(validSession())
            val dutyData = requireFleetData(
                api.getAmbulanceDuty(auth)
            )

            check(validSession())

            invitations = driverRecords(
                invitationData,
                "invitations",
                "items"
            )

            memberships = driverRecords(
                membershipData,
                "memberships",
                "items"
            )

            duty = dutyData.asJsonObject

            val authorized =
                duty?.flagValue("driver_authorized") == true

            val assigned =
                duty?.flagValue("assigned") == true ||
                duty?.numberValue("ambulance_id") != null ||
                duty?.objectValue("ambulance") != null

            var nextRescue: JsonObject? = null
            var nextTransfer: JsonObject? = null
            if (authorized && assigned && duty?.textValue("duty_status") == "ON_DUTY") {

                val response =
                    api.getActiveDriverRescue(auth)

                check(validSession())
                if (response.isSuccessful &&
                    response.body()?.success == true
                ) {

                    val payload = response.body()?.data

                    val summary = payload?.takeIf { it.isJsonObject }?.asJsonObject?.objectValue("transfer")
                    if (summary != null) {
                        val responseData = requireFleetData(api.getDriverTransfer(auth)).asJsonObject
                        check(validSession())
                        if (responseData.numberValue("id") == summary.numberValue("id") &&
                            responseData.numberValue("replacement_driver_user_id") == tokenManager.getUserId() &&
                            responseData.numberValue("replacement_ambulance_id") == duty?.numberValue("ambulance_id") &&
                            responseData.numberValue("revision") != null) {
                            nextTransfer = responseData
                        }
                    }
                    nextRescue = when {

                        payload == null ||
                            payload.isJsonNull -> null

                        payload.isJsonObject -> {

                            val row = payload.asJsonObject

                            val active =
                                row.objectValue("dispatch")
                                    ?: row.objectValue("rescue")
                                    ?: row

                            active.takeIf {

                                it.numberValue("id") != null ||
                                it.numberValue("dispatch_id") != null
                            }
                        }

                        payload.isJsonArray -> {

                            payload.asJsonArray
                                .firstOrNull()
                                ?.takeIf { it.isJsonObject }
                                ?.asJsonObject
                        }

                        else -> error(
                            "Unexpected active rescue response."
                        )
                    }

                } else {

                    requireFleetData(response)
                }
            }

            check(validSession())
            rescue = nextRescue
            transfer = nextTransfer
            if (nextTransfer?.textValue("status") == "PATIENT_RECEIVED") {
                awaiting = nextTransfer.numberValue("original_dispatch_id")
            }
            if (nextTransfer?.textValue("status") == "ASSIGNED") {
                nextTransfer.numberValue("id")?.let {
                    RescueAssignmentNotification.publish(context, it, session, transfer = true)
                }
            }
            loaded = true

        } catch (e: CancellationException) {

            throw e

        } catch (e: Exception) {

            transfer = null
            rescue = null
            error = "Unable to refresh driver assignments. Check your connection."

            if (!validSession()) {

                invitations = emptyList()
                memberships = emptyList()
                duty = null
                rescue = null
            }

        } finally {

            loading = false
        }
    }

    fun submitTransfer(id: Long, revision: Long, action: String) {
        if (busy || loading || !loaded || !validSession() ||
            transfer?.numberValue("id") != id || transfer?.numberValue("revision") != revision) return
        busy = true
        transferWarning = null
        if (action == "CONFIRM_PATIENT_RECEIVED") awaiting = transfer?.numberValue("original_dispatch_id")
        scope.launch {
            try {
                check(validSession())
                val response = RetrofitClient.apiService.transferAction(
                    authorization(), id, mapOf("action" to action, "expected_revision" to revision)
                )
                if (!validSession()) return@launch
                if (response.isSuccessful && response.body()?.success == true) {
                    val row = requireFleetData(response).asJsonObject
                    check(row.numberValue("id") == id && row.numberValue("revision") == revision + 1)
                    transfer = row
                    if (row.textValue("status") == "PATIENT_RECEIVED") {
                        awaiting = row.numberValue("original_dispatch_id")
                    }
                } else {
                    transferWarning = when (response.code()) {
                        401, 403, 404 -> "Transfer access unavailable."
                        409 -> "Check transfer status and fresh GPS on both ambulances before retrying."
                        else -> "Action unconfirmed. Check the refreshed transfer before retrying."
                    }
                }
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                if (validSession()) transferWarning = "Connection interrupted. Verify status before retrying."
            } finally {
                try {
                    if (validSession()) refresh()
                } finally {
                    busy = false
                }
            }
        }
    }

    fun perform(
        message: String,
        operation: suspend () -> Unit
    ) {

        if (busy || loading) return

        busy = true

        error = null
        notice = null

        scope.launch {

            try {

                check(validSession())

                operation()

                check(validSession())

                notice = message

                refresh()

            } catch (e: CancellationException) {

                throw e

            } catch (e: Exception) {

                error = e.message ?: "Driver operation failed."

            } finally {

                busy = false
            }
        }
    }

    LaunchedEffect(session) {

        while (validSession()) {

            if (!loading && !busy) {

                refresh()
            }

            delay(5000L)
        }

        invitations = emptyList()
        memberships = emptyList()
        duty = null
        rescue = null
        transfer = null
        loaded = false
    }

    var initialRescueOpened by rememberSaveable(session) { mutableStateOf(false) }
    LaunchedEffect(rescue, loaded, session, autoResume) {
        val row = rescue ?: return@LaunchedEffect
        val id = row.numberValue("id") ?: row.numberValue("dispatch_id") ?: return@LaunchedEffect
        if (autoResume && !initialRescueOpened && loaded && validSession() && id > 0 &&
            transfer == null && awaiting == null && row.textValue("status") in setOf(
                "ASSIGNED", "EN_ROUTE_TO_VICTIM", "ARRIVED_AT_VICTIM", "PATIENT_PICKED_UP",
                "EN_ROUTE_TO_HOSPITAL", "ARRIVED_AT_HOSPITAL", "HANDOVER_PENDING", "ASSISTANCE_REQUIRED"
            )) {
            initialRescueOpened = true
            onAutoResume()
            navController.navigate(Screen.DriverRescue.createRoute(id)) { launchSingleTop = true }
        }
    }

    LaunchedEffect(rescue, awaiting, session) {
        val row = rescue ?: return@LaunchedEffect
        val next = row.numberValue("id") ?: return@LaunchedEffect
        if (validSession() && awaiting != null && row.numberValue("replaced_dispatch_id") == awaiting) {
            awaiting = null
            navController.navigate(Screen.DriverRescue.createRoute(next)) { launchSingleTop = true }
        }
    }

    LaunchedEffect(incomingAssignment) {

        if (
            incomingAssignment != null &&
            !loading &&
            !busy &&
            validSession()
        ) {

            refresh()
        }
    }

    val authorized =
        duty?.flagValue("driver_authorized") == true

    val assigned =
        duty?.flagValue("assigned") == true ||
        duty?.numberValue("ambulance_id") != null ||
        duty?.objectValue("ambulance") != null

    val dutyStatus =
        duty?.textValue("duty_status")
            ?: duty?.objectValue("membership")
                ?.textValue("duty_status")
            ?: "UNKNOWN"

    val onDuty = dutyStatus == "ON_DUTY"

    val ambulanceNumber =
        duty?.textValue("registration_number")
            ?: duty?.textValue("ambulance_number")
            ?: duty?.objectValue("ambulance")
                ?.textValue("registration_number")

    val canOperate =
        loaded &&
        !loading &&
        !busy &&
        error == null &&
        validSession()

    Scaffold(

        containerColor = colors.background,

        topBar = {

            UserTopBar(

                title = "AccidentGuard",

                subtitle = "Hospital driver services",

                onBackClick = {
                    if (onPersonalMode != null) onPersonalMode() else navController.popBackStack()
                }
            )
        }

    ) { padding ->

        LazyColumn(

            modifier = Modifier
                .fillMaxSize()
                .padding(padding),

            contentPadding = PaddingValues(12.dp),

            verticalArrangement =
                Arrangement.spacedBy(8.dp)
        ) {

            if (onPersonalMode != null) {
                item {
                    OutlinedButton(onClick = onPersonalMode, modifier = Modifier.fillMaxWidth()) {
                        Text("Switch to Personal User Mode")
                    }
                }
            }
            item {

                Row(

                    modifier = Modifier.fillMaxWidth(),

                    verticalAlignment =
                        Alignment.CenterVertically,

                    horizontalArrangement =
                        Arrangement.SpaceBetween
                ) {

                    Column(Modifier.weight(1f)) {

                        Text(
                            "Ambulance workspace",

                            style = MaterialTheme.typography
                                .headlineSmall,

                            fontWeight = FontWeight.Bold
                        )

                        Text(
                            "Hospital-authorized driver services",

                            style = MaterialTheme.typography
                                .bodySmall
                        )
                    }

                    IconButton(

                        enabled = !busy && !loading,

                        onClick = {

                            scope.launch {
                                refresh()
                            }
                        }
                    ) {

                        Icon(
                            Icons.Rounded.Refresh,
                            contentDescription = "Refresh duty"
                        )
                    }
                }
            }

            if (validSession()) {
                transferWarning?.let { warning ->
                    item { Text(warning, color = MaterialTheme.colorScheme.error) }
                }
                transfer?.let { job ->
                    item(key = "transfer-${job.numberValue("id")}") {
                        DriverTransferCard(job, canOperate, ::submitTransfer)
                    }
                }
            }
            if (loading || busy) {

                item {

                    LinearProgressIndicator(
                        Modifier.fillMaxWidth()
                    )
                }
            }

            error?.let { message ->

                item {

                    Card(

                        colors = CardDefaults.cardColors(

                            containerColor = MaterialTheme
                                .colorScheme.errorContainer
                        )
                    ) {

                        Column(
                            Modifier.padding(16.dp)
                        ) {

                            Text(message)

                            TextButton(

                                enabled = !loading && !busy,

                                onClick = {

                                    scope.launch {
                                        refresh()
                                    }
                                }
                            ) {

                                Text("Retry")
                            }
                        }
                    }
                }
            }

            notice?.let { message ->

                item {

                    Text(
                        message,
                        color = UserSafeGreen
                    )
                }
            }

            item {

                Card(
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Column(
                        Modifier.padding(16.dp),
                        verticalArrangement =
                            Arrangement.spacedBy(8.dp)
                    ) {

                        Text(
                            "Tracking permissions",
                            fontWeight = FontWeight.Bold
                        )

                        permissionMessage?.let {
                            Text(it)
                        }

                        OutlinedButton(
                            modifier = Modifier.fillMaxWidth(),
                            onClick = {

                                locationPermissionLauncher.launch(
                                    arrayOf(
                                        Manifest.permission.ACCESS_FINE_LOCATION,
                                        Manifest.permission.ACCESS_COARSE_LOCATION
                                    )
                                )
                            }
                        ) {
                            Text("Enable Precise Location")
                        }

                        OutlinedButton(
                            modifier = Modifier.fillMaxWidth(),
                            onClick = {

                                context.startActivity(
                                    Intent(
                                        Settings.ACTION_LOCATION_SOURCE_SETTINGS
                                    )
                                )
                            }
                        ) {
                            Text("Open GPS Settings")
                        }

                        if (Build.VERSION.SDK_INT >= 33) {

                            OutlinedButton(
                                modifier = Modifier.fillMaxWidth(),
                                onClick = {

                                    notificationPermissionLauncher.launch(
                                        Manifest.permission.POST_NOTIFICATIONS
                                    )
                                }
                            ) {
                                Text("Enable Rescue Notifications")
                            }
                        }
                    }
                }
            }

            item {

                Card(

                    modifier = Modifier.fillMaxWidth(),

                    shape = RoundedCornerShape(20.dp)

                ) {

                    Column(

                        modifier = Modifier.padding(12.dp),

                        verticalArrangement =
                            Arrangement.spacedBy(8.dp)
                    ) {


                        Text(
                            "Ambulance Duty Mode",

                            style = MaterialTheme.typography
                                .titleLarge,

                            fontWeight = FontWeight.Bold
                        )

                        Text(

                            when {

                                !loaded ->
                                    "Duty status unavailable"

                                !authorized ->
                                    "Hospital authorization required"

                                !assigned ->
                                    "Waiting for ambulance assignment"

                                rescue != null || transfer != null ->
                                    "Active assignment"

                                onDuty && duty?.flagValue("dispatch_ready") == true ->
                                    "Available for dispatch"

                                onDuty ->
                                    "On duty - not dispatch ready"

                                else ->
                                    readable(dutyStatus)
                            },

                            fontWeight = FontWeight.SemiBold,

                            color = if (loaded && onDuty)
                                UserSafeGreen
                            else
                                UserElectricBlue
                        )

                        if (loaded && authorized) {
                            duty?.objectValue("membership")?.let { Text(hospitalLabel(it), style = MaterialTheme.typography.bodySmall) }
                            Image(painterResource(R.drawable.ag_real_ambulance), "Representative ambulance", Modifier.fillMaxWidth().height(120.dp))

                            Text(

                                "Ambulance: " +
                                    (ambulanceNumber
                                        ?: "Not available")
                            )

                            Text(

                                if (
                                    duty?.flagValue(
                                        "dispatch_ready"
                                    ) == true
                                ) {

                                    "Ready for dispatch"

                                } else {

                                    "Not dispatch ready"
                                }
                            )
                        }

                        if (loaded && authorized && assigned) {

                            if (dutyStatus == "OFF_DUTY") {

                                Button(

                                    modifier =
                                        Modifier.fillMaxWidth(),

                                    enabled = canOperate,

                                    onClick = {

                                        if (!AmbulanceGpsService.requirementsReady(context)) {

                                            error = "Enable precise location permission and GPS before starting duty."

                                        } else perform("Duty started.") {

                                            requireFleetData(

                                                RetrofitClient
                                                    .apiService
                                                    .startAmbulanceDuty(
                                                        authorization()
                                                    )
                                            )

                                            check(validSession())

                                            if (!AmbulanceGpsService.start(context)) {
                                                error = "Duty enabled, but GPS tracking could not start."
                                            }

                                        }
                                    }
                                ) {

                                    Text("Start Duty")
                                }

                            } else if (onDuty) {

                                OutlinedButton(

                                    modifier =
                                        Modifier.fillMaxWidth(),

                                    enabled = canOperate &&
                                        rescue == null && transfer == null,

                                    onClick = {

                                        confirmStop = true
                                    }
                                ) {

                                    Text("End Duty")
                                }
                            }

                            if (onDuty) {

                                HorizontalDivider()

                                Text(
                                    "GPS tracking",
                                    fontWeight = FontWeight.Bold
                                )

                                Text(
                                    readable(gpsState.status)
                                )

                                gpsState.accuracyM?.let {
                                    Text(
                                        "Last uploaded accuracy: ${it.toInt()} m"
                                    )
                                }

                                gpsState.error?.let {
                                    Text(
                                        it,
                                        color = UserDangerRed
                                    )
                                }

                                if (!gpsState.running) {

                                    OutlinedButton(
                                        enabled = canOperate,
                                        modifier = Modifier.fillMaxWidth(),
                                        onClick = {

                                            if (!AmbulanceGpsService.start(context)) {

                                                error = "Enable precise GPS and retry tracking."
                                            }
                                        }
                                    ) {
                                        Text("Resume GPS Tracking")
                                    }
                                }

                                if (
                                    !gpsState.running &&
                                    gpsState.status == "SESSION_CONFLICT"
                                ) {

                                    OutlinedButton(
                                        modifier = Modifier.fillMaxWidth(),
                                        enabled = canOperate,
                                        onClick = {
                                            recoveryPassword = ""
                                            showGpsRecovery = true
                                        }
                                    ) {
                                        Text("Recover GPS Session")
                                    }
                                }


                                Text(
                                    "Dispatch availability is verified by the hospital server.",
                                    style = MaterialTheme.typography.bodySmall
                                )
                            }
                        }
                    }
                }
            }

            rescue?.let { active ->

                item {

                    Card(

                        modifier = Modifier.fillMaxWidth(),

                        shape = RoundedCornerShape(18.dp),

                        colors = CardDefaults.cardColors(

                            containerColor = MaterialTheme
                                .colorScheme.secondaryContainer
                        )
                    ) {

                        Column(

                            modifier = Modifier.padding(16.dp),

                            verticalArrangement =
                                Arrangement.spacedBy(8.dp)
                        ) {

                            Text(
                                "Active rescue",

                                fontWeight = FontWeight.Bold
                            )

                            Text(

                                "Rescue #" +
                                    (active.numberValue("id")
                                        ?: active.numberValue(
                                            "dispatch_id"
                                        )
                                        ?: "")
                            )

                            Text(

                                "Status: " + readable(

                                    active.textValue("status")
                                        ?: "UNKNOWN"
                                )
                            )

                            Text(
                                "Duty cannot be stopped while a rescue is active."
                            )

                            val rescueId =
                                active.numberValue("id")
                                    ?: active.numberValue("dispatch_id")

                            if (rescueId != null && rescueId > 0L) {

                                Button(
                                    modifier = Modifier.fillMaxWidth(),
                                    enabled = canOperate,
                                    onClick = {
                                        navController.navigate(
                                            com.accidentguard.ui.navigation.Screen
                                                .DriverRescue.createRoute(rescueId)
                                        )
                                    }
                                ) {
                                    Text("Open Active Trip")
                                }
                            }

                        }
                    }
                }
            }

            item {

                Text(

                    "Hospital invitations",

                    style = MaterialTheme.typography.titleMedium,

                    fontWeight = FontWeight.Bold
                )
            }

            if (
                loaded &&
                invitations.isEmpty()
            ) {

                item {

                    Text("No hospital invitations.")
                }
            }

            items(invitations) { invitation ->

                val id =
                    invitation.numberValue("invitation_id")
                        ?: invitation.numberValue("id")

                val status =
                    invitation.textValue("status")
                        ?: "UNKNOWN"

                Card(

                    modifier = Modifier.fillMaxWidth(),

                    shape = RoundedCornerShape(16.dp)
                ) {

                    Column(

                        modifier = Modifier.padding(16.dp),

                        verticalArrangement =
                            Arrangement.spacedBy(8.dp)
                    ) {

                        Text(

                            hospitalLabel(invitation),

                            fontWeight = FontWeight.Bold
                        )

                        Text(
                            "Invitation: ${readable(status)}"
                        )

                        invitation.textValue(
                            "expires_at"
                        )?.let {

                            Text(
                                "Expires: $it",

                                style = MaterialTheme.typography
                                    .bodySmall
                            )
                        }

                        if (status == "PENDING" && id != null) {

                            Text(
                                "Accepting allows this hospital to authorize ambulance duty. Location sharing requires active duty and GPS tracking."
                            )

                            Row(

                                horizontalArrangement =
                                    Arrangement.spacedBy(10.dp)
                            ) {

                                Button(

                                    enabled = canOperate,

                                    modifier =
                                        Modifier.weight(1f),

                                    onClick = {

                                        perform(
                                            "Invitation accepted."
                                        ) {

                                            requireFleetData(

                                                RetrofitClient
                                                    .apiService
                                                    .acceptDriverInvitation(
                                                        authorization(),
                                                        id
                                                    )
                                            )
                                        }
                                    }
                                ) {

                                    Text("Accept")
                                }

                                OutlinedButton(

                                    enabled = canOperate,

                                    modifier =
                                        Modifier.weight(1f),

                                    onClick = {

                                        perform(
                                            "Invitation rejected."
                                        ) {

                                            requireFleetData(

                                                RetrofitClient
                                                    .apiService
                                                    .rejectDriverInvitation(
                                                        authorization(),
                                                        id
                                                    )
                                            )
                                        }
                                    }
                                ) {

                                    Text("Reject")
                                }
                            }
                        }
                    }
                }
            }

            item {

                Text(

                    "Hospital memberships",

                    style = MaterialTheme.typography.titleMedium,

                    fontWeight = FontWeight.Bold
                )
            }

            if (
                loaded &&
                memberships.isEmpty()
            ) {

                item {

                    Text(
                        "No hospital memberships."
                    )
                }
            }

            items(memberships) { member ->

                Card(

                    modifier = Modifier.fillMaxWidth(),

                    shape = RoundedCornerShape(16.dp)
                ) {

                    Column(

                        modifier = Modifier.padding(16.dp),

                        verticalArrangement =
                            Arrangement.spacedBy(6.dp)
                    ) {

                        Text(

                            hospitalLabel(member),

                            fontWeight = FontWeight.Bold
                        )

                        Text(

                            "Membership: " + readable(

                                member.textValue("status")
                                    ?: "UNKNOWN"
                            )
                        )

                        Text(

                            "Duty: " + readable(

                                member.textValue("duty_status")
                                    ?: "UNKNOWN"
                            )
                        )
                    }
                }
            }

            item {

                Spacer(Modifier.height(24.dp))
            }
        }
    }

    if (showGpsRecovery) {

        AlertDialog(

            onDismissRequest = {

                recoveryPassword = ""
                showGpsRecovery = false
            },

            title = {
                Text("Recover GPS Session")
            },

            text = {

                Column(
                    verticalArrangement =
                        Arrangement.spacedBy(12.dp)
                ) {

                    Text(
                        "Verify your account password to recover tracking. The server may reject recovery while another session remains active."
                    )

                    OutlinedTextField(
                        value = recoveryPassword,
                        onValueChange = {
                            recoveryPassword = it.take(72)
                        },
                        singleLine = true,
                        visualTransformation =
                            PasswordVisualTransformation(),
                        label = {
                            Text("Account password")
                        }
                    )
                }
            },

            confirmButton = {

                Button(
                    enabled =
                        recoveryPassword.isNotBlank() &&
                        validSession() &&
                        !gpsState.running,

                    onClick = {

                        val started =
                            AmbulanceGpsService.recover(
                                context,
                                recoveryPassword
                            )

                        recoveryPassword = ""
                        showGpsRecovery = false

                        if (!started) {

                            permissionMessage =
                                "Recovery could not start. Check GPS and account session."
                        }
                    }
                ) {

                    Text("Verify and Recover")
                }
            },

            dismissButton = {

                TextButton(
                    onClick = {
                        recoveryPassword = ""
                        showGpsRecovery = false
                    }
                ) {

                    Text("Cancel")
                }
            }
        )
    }

    if (confirmStop) {

        AlertDialog(

            onDismissRequest = {
                if (!busy) confirmStop = false
            },

            title = {
                Text("Stop ambulance duty?")
            },

            text = {

                Text(
                    "You will no longer be available for ambulance dispatch. Your normal AccidentGuard safety features will remain active."
                )
            },

            confirmButton = {

                TextButton(

                    enabled = canOperate && transfer == null && rescue == null,
                    onClick = {
                        confirmStop = false

                        perform("Duty stopped.") {

                            requireFleetData(

                                RetrofitClient
                                    .apiService
                                    .stopAmbulanceDuty(
                                        authorization()
                                    )
                            )

                            if (validSession()) AmbulanceGpsService.stop(context)

                        }
                    }
                ) {

                    Text("Stop Duty")
                }
            },

            dismissButton = {

                TextButton(

                    enabled = !busy,

                    onClick = {
                        confirmStop = false
                    }
                ) {

                    Text("Cancel")
                }
            }
        )
    }
}

@Composable
private fun DriverTransferCard(row: JsonObject, enabled: Boolean, submit: (Long, Long, String) -> Unit) {
    val id = row.numberValue("id") ?: return
    val revision = row.numberValue("revision") ?: return
    val status = row.textValue("status") ?: return
    val step = when (status) {
        "ASSIGNED" -> "ACCEPT_TRANSFER" to "Accept transfer"
        "ACCEPTED" -> "START_TRANSFER" to "Start transfer journey"
        "EN_ROUTE" -> "ARRIVE_AT_TRANSFER" to "Verify arrival with GPS"
        "ARRIVED" -> "CONFIRM_PATIENT_RECEIVED" to "Confirm physical patient receipt"
        else -> null
    }
    var verifyReceipt by remember(id, revision) { mutableStateOf(false) }
    Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(18.dp)) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text("Patient transfer #$id", style = MaterialTheme.typography.titleMedium)
            Text(when (status) {
                "ASSIGNED" -> "Incoming transfer for your ambulance"
                "PATIENT_RECEIVED" -> "Patient receipt recorded. Wait for hospital confirmation here and keep both vehicles at the meeting point."
                "ARRIVED" -> "Arrival verified. Confirm only after receiving the patient in person."
                else -> readable(status)
            })
            if (status == "EN_ROUTE") {
                Text("Drive to the transfer point. Both vehicles need fresh GPS to verify arrival.")
                LiveRescueMap(row, Modifier.fillMaxWidth().height(305.dp))
                val seconds = row.textValue("eta_seconds")?.toDoubleOrNull()
                val meters = row.textValue("remaining_distance_m")?.toDoubleOrNull()
                if (com.accidentguard.ui.components.freshRescueFix(row) && row.flagValue("route_available") == true && seconds != null && seconds.isFinite() &&
                    meters != null && meters.isFinite() && meters >= 0 && seconds >= 0) {
                    Text("${meters.toInt()} m remaining · estimated ${kotlin.math.ceil(seconds / 60).toInt()} min")
                } else {
                    Text("Road guidance unavailable · ${readable(row.textValue("route_status") ?: "CHECK_GPS")}")
                }
            }
            if (step != null && row.getAsJsonArray("available_actions")?.any { it.asString == step.first } == true) {
                Button(enabled = enabled, onClick = {
                    if (status == "ARRIVED") verifyReceipt = true else submit(id, revision, step.first)
                }, modifier = Modifier.fillMaxWidth()) { Text(step.second) }
            }
        }
    }
    if (verifyReceipt && status == "ARRIVED") {
        AlertDialog(onDismissRequest = { verifyReceipt = false },
            title = { Text("Have you received the patient?") },
            text = { Text("Confirm only when the patient is physically in your care. This prevents cancellation.") },
            confirmButton = {
                TextButton(enabled = enabled, onClick = {
                    verifyReceipt = false
                    submit(id, revision, "CONFIRM_PATIENT_RECEIVED")
                }) { Text("Patient is in my care") }
            },
            dismissButton = { TextButton(onClick = { verifyReceipt = false }) { Text("Go back") } })
    }
}
