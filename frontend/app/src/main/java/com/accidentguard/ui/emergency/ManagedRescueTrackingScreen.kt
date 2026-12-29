package com.accidentguard.ui.emergency

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp

import androidx.navigation.NavController

import com.accidentguard.data.api.RetrofitClient
import com.accidentguard.data.local.TokenManager
import com.accidentguard.data.sync.RescueWebSocket

import com.accidentguard.ui.components.LiveRescueMap
import com.accidentguard.ui.components.UserTopBar

import com.accidentguard.ui.driver.textValue
import com.accidentguard.ui.driver.numberValue
import com.accidentguard.ui.driver.flagValue
import com.accidentguard.ui.driver.objectValue

import com.accidentguard.ui.theme.*

import com.accidentguard.hospitalmodule.ui.screens.requireFleetData

import com.google.gson.JsonObject

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

import java.util.Locale


private fun trackingLabel(
    value: String
): String =

    value.replace('_', ' ')
        .lowercase()
        .replaceFirstChar {
            it.uppercase()
        }


@Composable
fun FamilyRescueLookupScreen(
    navController: NavController
) {

    var input by remember {

        mutableStateOf("")
    }

    var selectedId by remember {

        mutableStateOf<Long?>(null)
    }

    val rescueId = selectedId

    if (rescueId != null) {

        ManagedRescueTrackingScreen(

            dispatchId = rescueId,

            onBack = {
                selectedId = null
            }
        )

        return
    }

    val colors = LocalUserColors.current

    Scaffold(

        containerColor = colors.background,

        topBar = {

            UserTopBar(

                title = "Family Rescue Tracking",

                onBackClick = {

                    navController.popBackStack()
                }
            )
        }

    ) { padding ->

        Column(

            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
                .padding(20.dp),

            verticalArrangement =
                Arrangement.spacedBy(16.dp)
        ) {

            Text(

                "Track a family rescue",

                style = MaterialTheme.typography
                    .headlineSmall,

                fontWeight = FontWeight.Bold
            )

            Text(

                "Enter the rescue ID shared by the patient or another authorized person. Access is verified by AccidentGuard."
            )

            OutlinedTextField(

                value = input,

                onValueChange = {

                    input = it.filter {
                        char -> char.isDigit()
                    }.take(19)
                },

                modifier = Modifier.fillMaxWidth(),

                label = {

                    Text("Rescue ID")
                },

                singleLine = true,

                keyboardOptions = KeyboardOptions(

                    keyboardType = KeyboardType.Number
                )
            )

            Button(

                modifier = Modifier.fillMaxWidth(),

                enabled =
                    (input.toLongOrNull() ?: 0L) > 0L,

                onClick = {

                    selectedId = input.toLongOrNull()
                }
            ) {

                Text("Track Rescue")
            }

            Text(

                "Only accepted emergency contacts and the patient can access protected rescue information.",

                style = MaterialTheme.typography.bodySmall
            )
        }
    }
}


@Composable
fun ManagedRescueTrackingScreen(

    accidentId: Long? = null,

    dispatchId: Long? = null,

    onBack: () -> Unit
) {

    val context = LocalContext.current

    val colors = LocalUserColors.current

    val tokens = remember(context) {

        TokenManager(context)
    }

    val session = remember {

        tokens.loginInstance()
    }

    val server = remember {

        tokens.getServerUrl()
    }

    val scope = rememberCoroutineScope()

    var snapshot by remember(
        accidentId,
        dispatchId,
        session
    ) {

        mutableStateOf<JsonObject?>(null)
    }

    var loading by remember {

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

    var error by remember {

        mutableStateOf<String?>(null)
    }


    fun validSession(): Boolean =

        tokens.isLoggedIn() &&
        tokens.getUserRole() == "user" &&
        tokens.loginInstance() == session &&
        tokens.getServerUrl() == server


    var boundAccident by remember(session, dispatchId, accidentId) { mutableStateOf(accidentId) }
    var latestDispatch by remember(session, dispatchId, accidentId) { mutableStateOf(dispatchId ?: 0L) }
    var latestRevision by remember(session, dispatchId, accidentId) { mutableStateOf(0L) }
    var latestTime by remember(session, dispatchId, accidentId) { mutableStateOf(0L) }

    fun applyTracking(row: JsonObject, requested: Long?): Boolean {
        if (!validSession()) return false
        val id = row.numberValue("dispatch_id") ?: return false
        val incident = row.numberValue("accident_id") ?: return false
        val revision = row.numberValue("revision") ?: return false
        val timestamp = row.numberValue("snapshot_ms") ?: 0L
        if (incident <= 0 || id <= 0 || revision <= 0 || id < latestDispatch ||
            (boundAccident != null && incident != boundAccident) ||
            (requested != null && id != requested && row.numberValue("requested_dispatch_id") != requested) ||
            (id == latestDispatch && (revision < latestRevision ||
                (revision == latestRevision && timestamp < latestTime)))) return false
        latestRevision = revision
        latestDispatch = id
        latestTime = timestamp
        boundAccident = incident
        snapshot = row
        current = true
        error = null
        return true
    }

    suspend fun refresh() {

        if (loading) return

        loading = true

        try {

            check(validSession()) {

                "User session expired."
            }

            val authorization =
                "Bearer ${tokens.getAuthToken()}"

            val api = RetrofitClient.apiService

            val response = when {

                dispatchId != null ->

                    api.getUserRescueTracking(

                        authorization,

                        dispatchId
                    )

                accidentId != null ->

                    api.getAccidentRescueTracking(

                        authorization,

                        accidentId
                    )

                else ->

                    error("Rescue identity unavailable.")
            }

            check(validSession())

            if (

                response.code() == 401 ||

                response.code() == 403 ||

                response.code() == 404

            ) {

                // Never keep displaying protected data
                // after access is rejected.

                snapshot = null

                current = false

                error = "Active rescue unavailable or access not authorized."

                return
            }

            val result =
                requireFleetData(response)
                    .asJsonObject

            check(applyTracking(result, dispatchId))
            if (socketRejected) {
                socketRejected = false
                socketGeneration++
            }



        } catch (e: CancellationException) {

            throw e

        } catch (e: Exception) {

            current = false

            error = "Live rescue update unavailable."

            if (!validSession()) {

                snapshot = null
            }

        } finally {

            loading = false
        }
    }


    LaunchedEffect(
        session,
        accidentId,
        dispatchId
    ) {

        while (validSession()) {

            if (!socketConnected) {
                refresh()
            }

            delay(5000L)
        }

        snapshot = null

        current = false

        error = "Tracking session ended."
    }



    val socketId = dispatchId ?: snapshot?.numberValue("dispatch_id")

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
            !validSession()
        ) return@LaunchedEffect

        val socketToken = tokens.getAuthToken()
            ?: return@LaunchedEffect

        val socketServer = tokens.getServerUrl()

        RescueWebSocket.observe(

            baseUrl = socketServer,

            path = "/ws/users/rescues/$socketId/tracking",

            authorization = "Bearer $socketToken",

            dispatchId = socketId,

            validSession = {
                validSession() &&
                tokens.getAuthToken() == socketToken &&
                tokens.getServerUrl() == socketServer
            },

            onSnapshot = { incoming ->

                if (validSession() && !loading) {

                    if (!applyTracking(incoming, socketId)) current = false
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


            }
        )
    }

    val data = snapshot?.takeIf { validSession() }

    val location =
        data?.objectValue("location")

    val status =
        data?.textValue("status")

    val fresh = com.accidentguard.ui.components.freshRescueFix(data)
    val online =
        current && fresh &&

        data?.textValue("connectivity") == "ONLINE" &&

        location?.flagValue("is_live") == true

    val eta =
        data?.textValue("eta_seconds")
            ?.toDoubleOrNull()
            ?.takeIf {
                it.isFinite() && it >= 0
            }

    val remaining =
        data?.textValue("remaining_distance_m")
            ?.toDoubleOrNull()
            ?.takeIf {
                it.isFinite() && it >= 0
            }

    val activeRescueId =
        data?.numberValue("dispatch_id")

    val ambulance =
        data?.objectValue("ambulance")

    Scaffold(

        containerColor = colors.background,

        topBar = {

            UserTopBar(

                title = "Live Ambulance Tracking",

                subtitle = activeRescueId?.let {

                    "Rescue #$it"

                } ?: "Emergency rescue",

                onBackClick = onBack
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

            if (loading && data == null) {

                LinearProgressIndicator(
                    Modifier.fillMaxWidth()
                )
            }

            error?.let {

                Card(

                    colors = CardDefaults.cardColors(

                        containerColor = MaterialTheme
                            .colorScheme.errorContainer
                    )
                ) {

                    Column(
                        Modifier.padding(16.dp)
                    ) {

                        Text(it)

                        TextButton(

                            enabled = !loading,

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

            if (data != null) {

                Card(

                    modifier = Modifier.fillMaxWidth(),

                    shape = RoundedCornerShape(18.dp)
                ) {

                    Column(

                        modifier = Modifier.padding(16.dp),

                        verticalArrangement =
                            Arrangement.spacedBy(8.dp)
                    ) {

                        Text(

                            trackingLabel(
                                status ?: "UNKNOWN"
                            ),

                            fontWeight = FontWeight.Bold,

                            style = MaterialTheme
                                .typography.headlineSmall
                        )

                        Text(

                            "Ambulance: " +

                                (ambulance?.textValue(
                                    "registration_number"
                                ) ?: "Unavailable")
                        )

                        Text(

                            when {

                                !current ->
                                    "Connection lost - last received information"

                                online ->
                                    "Ambulance GPS online"

                                location != null ->
                                    "Last known ambulance location"

                                else ->
                                    "Ambulance GPS unavailable"
                            },

                            color = if (online)
                                UserSafeGreen
                            else
                                UserDangerRed
                        )

                        location?.textValue(
                            "captured_at"
                        )?.let {

                            Text(

                                "Location recorded: $it",

                                style = MaterialTheme
                                    .typography.bodySmall
                            )
                        }

                        location?.textValue(
                            "accuracy_m"
                        )?.toDoubleOrNull()?.let {

                            Text(

                                "GPS accuracy: ${it.toInt()} m"
                            )
                        }

                        if (
                            accidentId != null &&
                            activeRescueId != null &&
                            current
                        ) {

                            OutlinedButton(

                                onClick = {

                                    val clipboard =
                                        context.getSystemService(
                                            Context.CLIPBOARD_SERVICE
                                        ) as ClipboardManager

                                    clipboard.setPrimaryClip(

                                        ClipData.newPlainText(

                                            "AccidentGuard rescue ID",

                                            activeRescueId.toString()
                                        )
                                    )
                                }
                            ) {

                                Text("Copy Rescue ID for Family")
                            }
                        }
                    }
                }

                val mapSnapshot = remember(data, current, fresh) {

                    data.deepCopy().apply {
                        if (!current || !fresh) {

                            addProperty(
                                "connectivity",
                                "OFFLINE"
                            )

                            addProperty(
                                "route_available",
                                false
                            )

                            objectValue("location")
                                ?.addProperty(
                                    "is_live",
                                    false
                                )
                        }
                    }
                }

                key(activeRescueId) {
                    LiveRescueMap(mapSnapshot, Modifier.fillMaxWidth().height(340.dp))
                }

                Card(

                    modifier = Modifier.fillMaxWidth(),

                    shape = RoundedCornerShape(18.dp)
                ) {

                    Column(

                        modifier = Modifier.padding(16.dp),

                        verticalArrangement =
                            Arrangement.spacedBy(10.dp)
                    ) {

                        Text(

                            when (
                                data.textValue(
                                    "navigation_leg"
                                )
                            ) {

                                "TO_VICTIM" ->
                                    "Ambulance travelling to patient"

                                "TO_HOSPITAL" ->
                                    "Patient transport to hospital"

                                else ->
                                    "Rescue status"
                            },

                            fontWeight = FontWeight.Bold
                        )

                        Row(

                            modifier = Modifier.fillMaxWidth(),

                            horizontalArrangement =
                                Arrangement.SpaceBetween
                        ) {

                            Column {

                                Text(

                                    if (online && eta != null)

                                        "${kotlin.math.ceil(eta / 60).toInt()} min"

                                    else "--",

                                    style = MaterialTheme
                                        .typography.headlineMedium
                                )

                                Text("Estimated ETA")
                            }

                            Column {

                                Text(

                                    if (
                                        online &&
                                        remaining != null
                                    )

                                        String.format(

                                            Locale.US,

                                            "%.2f km",

                                            remaining / 1000.0
                                        )

                                    else "--",

                                    style = MaterialTheme
                                        .typography.headlineMedium
                                )

                                Text("Remaining distance")
                            }
                        }

                        Text(

                            "Estimated route time; live traffic not included.",

                            style = MaterialTheme
                                .typography.bodySmall
                        )
                    }
                }

                if (
                    status == "ASSISTANCE_REQUIRED"
                ) {

                    Card(

                        colors = CardDefaults.cardColors(

                            containerColor = MaterialTheme
                                .colorScheme.errorContainer
                        )
                    ) {

                        Column(
                            Modifier.padding(16.dp)
                        ) {

                            Text(

                                "Ambulance assistance required",

                                fontWeight = FontWeight.Bold
                            )

                            Text(

                                "The rescue remains active. Contact the assigned hospital for assistance."
                            )
                        }
                    }
                }

                if (
                    status == "HANDOVER_PENDING"
                ) {

                    Text(

                        "Waiting for hospital confirmation of patient handover."
                    )
                }
            }

            TextButton(

                enabled = !loading,

                onClick = {

                    scope.launch {
                        refresh()
                    }
                }
            ) {

                Text("Refresh Tracking")
            }
        }
    }
}
