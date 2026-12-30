package com.accidentguard.hospitalmodule.ui.screens

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.LocalShipping
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Warning
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

import com.accidentguard.data.api.RetrofitClient
import com.accidentguard.data.local.TokenManager
import com.accidentguard.data.sync.RescueWebSocket

import com.accidentguard.hospitalmodule.theme.*
import com.accidentguard.hospitalmodule.ui.components.HospitalGradientTopBar

import com.accidentguard.ui.components.LiveRescueMap

import com.accidentguard.ui.driver.textValue
import com.accidentguard.ui.driver.numberValue
import com.accidentguard.ui.driver.flagValue
import com.accidentguard.ui.driver.objectValue
import com.accidentguard.ui.driver.driverRecords

import com.google.gson.JsonObject

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

import java.util.Locale


private fun hospitalRescueLabel(
    value: String
): String =

    value.replace('_', ' ')
        .lowercase()
        .replaceFirstChar {
            it.uppercase()
        }


private fun rescueIdentity(
    row: JsonObject
): Long? =

    row.numberValue("dispatch_id")
        ?: row.numberValue("id")


private fun terminalRescue(
    row: JsonObject
): Boolean =

    row.textValue("status") in setOf(
        "COMPLETED",
        "CANCELLED",
        "REPLACED"
    )


@Composable
fun HospitalManagedRescueList(

    onBack: () -> Unit,

    onOpenRescue: (Long) -> Unit,

    alertId: Long? = null,

    onOpenFleet: (() -> Unit)? = null

) {

    val context = LocalContext.current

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

    var records by remember {

        mutableStateOf<List<JsonObject>>(emptyList())
    }

    var showHistory by remember {

        mutableStateOf(false)
    }

    var loading by remember {

        mutableStateOf(false)
    }

    var loaded by remember {

        mutableStateOf(false)
    }

    var current by remember {

        mutableStateOf(false)
    }

    var error by remember {

        mutableStateOf<String?>(null)
    }


    fun validSession(): Boolean =

        tokens.isHospital() &&
        tokens.isLoggedIn() &&
        tokens.loginInstance() == session &&
        tokens.getServerUrl() == server


    suspend fun refresh() {

        if (loading) return

        loading = true

        try {

            check(validSession()) {

                "Hospital session expired."
            }

            val requestedHistory = showHistory

            val response = RetrofitClient.apiService
                .getRegisteredDispatches(

                    "Bearer ${tokens.getAuthToken()}",

                    activeOnly = !requestedHistory
                )

            check(validSession())

            if (
                response.code() == 401 ||
                response.code() == 403 ||
                response.code() == 404
            ) {

                records = emptyList()

                loaded = false

                current = false

                error =
                    "Registered rescue information unavailable."

                return
            }

            val result = driverRecords(

                requireFleetData(response),

                "dispatches",

                "rescues",

                "items"
            )

            if (
                requestedHistory != showHistory
            ) return

            records = result.filter {

                rescueIdentity(it) != null &&
                    (
                        alertId == null ||
                        it.numberValue("alert_id") == alertId
                    )
            }

            loaded = true

            current = true

            error = null

        } catch (e: CancellationException) {

            throw e

        } catch (e: Exception) {

            current = false

            error = e.message
                ?: "Unable to retrieve rescue records."

            if (!validSession()) {

                records = emptyList()

                loaded = false
            }

        } finally {

            loading = false
        }
    }


    LaunchedEffect(
        session,
        showHistory,
        alertId
    ) {

        records = emptyList()

        loaded = false

        current = false

        while (validSession()) {

            refresh()

            delay(
                if (showHistory)
                    15000L
                else
                    5000L
            )
        }

        records = emptyList()

        current = false
    }


    Scaffold(

        containerColor = HealthcareBackground,

        topBar = {

            HospitalGradientTopBar(

                title = "Rescue Management",

                subtitle = if (alertId == null)
                    "Registered ambulance dispatches"
                else
                    "Emergency alert #$alertId",

                onNavigationClick = onBack
            )
        }

    ) { padding ->

        LazyColumn(

            modifier = Modifier
                .fillMaxSize()
                .padding(padding),

            contentPadding = PaddingValues(16.dp),

            verticalArrangement =
                Arrangement.spacedBy(14.dp)
        ) {

            item {

                Row(

                    horizontalArrangement =
                        Arrangement.spacedBy(10.dp)
                ) {

                    FilterChip(

                        selected = !showHistory,

                        onClick = {

                            if (!loading) {

                                showHistory = false
                            }
                        },

                        label = {

                            Text("Active Rescues")
                        }
                    )

                    FilterChip(

                        selected = showHistory,

                        onClick = {

                            if (!loading) {

                                showHistory = true
                            }
                        },

                        label = {

                            Text("All Records")
                        }
                    )
                }
            }

            item {

                Row(

                    horizontalArrangement =
                        Arrangement.spacedBy(10.dp)
                ) {

                    Card(

                        modifier = Modifier.weight(1f),

                        colors = CardDefaults.cardColors(

                            containerColor = White
                        )
                    ) {

                        Column(
                            Modifier.padding(16.dp)
                        ) {

                            Text(

                                if (loaded)

                                    records.count {
                                        !terminalRescue(it)
                                    }.toString()

                                else "--",

                                style = MaterialTheme
                                    .typography.headlineMedium,

                                color = MedicalBlue
                            )

                            Text("Active rescues")
                        }
                    }

                    Card(

                        modifier = Modifier.weight(1f),

                        colors = CardDefaults.cardColors(

                            containerColor = White
                        )
                    ) {

                        Column(
                            Modifier.padding(16.dp)
                        ) {

                            Text(

                                if (loaded)

                                    records.count {

                                        it.textValue("status") ==
                                            "ASSISTANCE_REQUIRED"

                                    }.toString()

                                else "--",

                                style = MaterialTheme
                                    .typography.headlineMedium,

                                color = EmergencyRed
                            )

                            Text("Assistance required")
                        }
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

                    Text(

                        if (showHistory)
                            "Rescue records"
                        else
                            "Active registered rescues",

                        fontWeight = FontWeight.Bold,

                        color = DeepNavy
                    )

                    IconButton(

                        enabled = !loading,

                        onClick = {

                            scope.launch {
                                refresh()
                            }
                        }
                    ) {

                        Icon(

                            Icons.Rounded.Refresh,

                            contentDescription = "Refresh rescues",

                            tint = MedicalBlue
                        )
                    }
                }
            }

            if (loading) {

                item {

                    LinearProgressIndicator(
                        Modifier.fillMaxWidth()
                    )
                }
            }

            error?.let {

                item {

                    Text(
                        it,
                        color = EmergencyRed
                    )
                }
            }

            if (
                loaded &&
                records.isEmpty() &&
                !loading
            ) {

                item {

                    Card(

                        modifier = Modifier.fillMaxWidth(),

                        colors = CardDefaults.cardColors(

                            containerColor = White
                        )
                    ) {

                        Column(

                            modifier = Modifier.padding(24.dp),

                            verticalArrangement =
                                Arrangement.spacedBy(10.dp)
                        ) {

                            Icon(

                                Icons.Rounded.LocalShipping,

                                contentDescription = null,

                                modifier = Modifier.size(40.dp),

                                tint = MedicalBlue
                            )

                            Text(

                                if (showHistory)
                                    "No rescue records"
                                else
                                    "No active registered rescues",

                                fontWeight = FontWeight.Bold
                            )

                            Text(

                                "Registered ambulance assignments will appear here.",

                                color = TextSecondary
                            )
                        }
                    }
                }
            }

            items(

                records,

                key = {
                    requireNotNull(rescueIdentity(it))
                }

            ) { record ->

                val id = rescueIdentity(record)

                val status =
                    record.textValue("status")
                        ?: "UNKNOWN"

                Card(

                    modifier = Modifier.fillMaxWidth(),

                    shape = RoundedCornerShape(18.dp),

                    colors = CardDefaults.cardColors(

                        containerColor = White
                    )
                ) {

                    Column(

                        modifier = Modifier.padding(16.dp),

                        verticalArrangement =
                            Arrangement.spacedBy(8.dp)
                    ) {

                        Row(

                            horizontalArrangement =
                                Arrangement.spacedBy(12.dp),

                            verticalAlignment =
                                Alignment.CenterVertically
                        ) {

                            Icon(

                                if (
                                    status == "ASSISTANCE_REQUIRED"
                                )
                                    Icons.Rounded.Warning
                                else
                                    Icons.Rounded.LocalShipping,

                                contentDescription = null,

                                tint = if (
                                    status == "ASSISTANCE_REQUIRED"
                                )
                                    EmergencyRed
                                else
                                    MedicalBlue
                            )

                            Column(
                                Modifier.weight(1f)
                            ) {

                                Text(

                                    "Rescue #$id",

                                    fontWeight = FontWeight.Bold,

                                    color = DeepNavy
                                )

                                Text(

                                    hospitalRescueLabel(status),

                                    color = if (
                                        status == "ASSISTANCE_REQUIRED"
                                    )
                                        EmergencyRed
                                    else
                                        TextSecondary
                                )
                            }
                        }

                        HorizontalDivider()

                        Text(

                            "Accident: #" +

                                (
                                    record.numberValue("accident_id")
                                        ?: "-"
                                )
                        )

                        Text(

                            "Ambulance ID: " +

                                (
                                    record.numberValue("ambulance_id")
                                        ?: "-"
                                )
                        )

                        record.textValue(
                            "assigned_at"
                        )?.let {

                            Text(
                                "Assigned: $it"
                            )
                        }

                        record.textValue(
                            "completed_at"
                        )?.let {

                            Text(
                                "Completed: $it"
                            )
                        }

                        if (!current) {

                            Text(

                                "Last received record",

                                color = TextSecondary
                            )
                        }

                        if (
                            !terminalRescue(record) &&
                            id != null
                        ) {

                            Button(

                                modifier =
                                    Modifier.fillMaxWidth(),

                                enabled = current,

                                onClick = {

                                    onOpenRescue(id)
                                }
                            ) {

                                Text("Track Rescue")
                            }
                        }
                    }
                }
            }

            if (onOpenFleet != null) {

                item {

                    OutlinedButton(

                        modifier = Modifier.fillMaxWidth(),

                        onClick = onOpenFleet
                    ) {

                        Text("Manage Ambulance Fleet")
                    }
                }
            }
        }
    }
}


@Composable
fun HospitalManagedRescueScreen(

    dispatchId: Long,

    onBack: () -> Unit,

    onReplacement: (Long) -> Unit,
    onHandoverCompleted: () -> Unit

) {

    val context = LocalContext.current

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

    var snapshot by remember(dispatchId) {

        mutableStateOf<JsonObject?>(null)
    }

    var loading by remember {

        mutableStateOf(false)
    }

    var busy by remember {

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

    var completed by remember {

        mutableStateOf(false)
    }

    var error by remember {

        mutableStateOf<String?>(null)
    }

    var notice by remember {

        mutableStateOf<String?>(null)
    }

    var confirmHandover by remember {

        mutableStateOf(false)
    }

    var expectedRevision by remember {

        mutableStateOf<Long?>(null)
    }


    fun validSession(): Boolean =

        tokens.isHospital() &&
        tokens.isLoggedIn() &&
        tokens.loginInstance() == session &&
        tokens.getServerUrl() == server


    var redirected by remember(dispatchId) { mutableStateOf(false) }
    fun openReplacement(next: Long) {
        if (redirected || !validSession() || next <= dispatchId) return
        redirected = true
        current = false
        snapshot = null
        onReplacement(next)
    }

    fun auth(): String {

        check(validSession()) {

            "Hospital session expired."
        }

        return "Bearer ${tokens.getAuthToken()}"
    }


    suspend fun refresh() {

        if (
            loading ||
            completed
        ) return

        loading = true

        try {

            val response = RetrofitClient.apiService
                .getHospitalRescueTracking(

                    auth(),

                    dispatchId
                )

            check(validSession())

            if (
                response.code() == 401 ||
                response.code() == 403 ||
                response.code() == 404
            ) {

                snapshot = null

                current = false

                error =
                    "Active rescue unavailable. Check rescue records for its latest status."

                return
            }

            val result =
                requireFleetData(response)
                    .asJsonObject

            val actualId = result.numberValue("dispatch_id")
            if (actualId != null && actualId > dispatchId &&
                result.numberValue("requested_dispatch_id") == dispatchId) {
                openReplacement(actualId)
                return
            }
            check(actualId == dispatchId)

            if (socketRejected) {
                socketRejected = false
                socketGeneration++
            }

            snapshot = result

            current = true

            error = null

        } catch (e: CancellationException) {

            throw e

        } catch (e: Exception) {

            current = false

            error = e.message
                ?: "Live tracking unavailable."

            if (!validSession()) {

                snapshot = null
            }

        } finally {

            loading = false
        }
    }


    LaunchedEffect(
        session,
        dispatchId
    ) {

        while (

            validSession() &&
                !completed

        ) {

            if (
                !busy && !loading &&
                !socketConnected
            ) {

                refresh()
            }

            delay(5000L)
        }

        if (!validSession()) {

            snapshot = null

            current = false
        }
    }



    val socketId = dispatchId

    LaunchedEffect(
        session,
        socketId,
        socketGeneration, completed
    ) {

        socketConnected = false

        if (
            socketId == null ||
            socketId <= 0L ||
            socketRejected ||
            !validSession() || completed
        ) return@LaunchedEffect

        val socketToken = tokens.getAuthToken()
            ?: return@LaunchedEffect

        val socketServer = tokens.getServerUrl()

        RescueWebSocket.observe(

            baseUrl = socketServer,

            path = "/ws/hospitals/dispatches/$socketId/tracking",

            authorization = "Bearer $socketToken",

            dispatchId = socketId,

            validSession = {
                validSession() &&
                tokens.getAuthToken() == socketToken &&
                tokens.getServerUrl() == socketServer
            },

            onSnapshot = { incoming ->
                val nextId = incoming.numberValue("dispatch_id")
                if (nextId != null && nextId > dispatchId &&
                    incoming.numberValue("requested_dispatch_id") == dispatchId) {
                    openReplacement(nextId)
                } else if (validSession() && !busy && !loading && !completed && nextId == dispatchId) {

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


            }
        )
    }

    val data = snapshot?.takeIf { validSession() }

    val status =
        data?.textValue("status")
            ?: "UNKNOWN"

    val revision =
        data?.numberValue("revision")

    val location =
        data?.objectValue("location")

    val ambulance =
        data?.objectValue("ambulance")

    val online =
        com.accidentguard.ui.components.freshRescueFix(data) && current &&
        data?.textValue("connectivity") == "ONLINE" &&
        location?.flagValue("is_live") == true

    val retainedRoute = com.accidentguard.ui.components.retainedRescueRoute(data)
    val estimate = com.accidentguard.ui.components.rescueEstimate(data, retainedRoute, online)

    val canConfirm =

        current &&
        !loading &&
        !busy &&
        !completed &&
        status == "HANDOVER_PENDING" &&
        revision != null &&
        validSession()


    var assistedRevision by remember(dispatchId) { mutableStateOf<Long?>(null) }
    var assistedDriver by remember(dispatchId) { mutableStateOf<Long?>(null) }
    var assistedAction by remember(dispatchId) { mutableStateOf<String?>(null) }
    var assistedReason by remember(dispatchId) { mutableStateOf("") }
    var assistedContact by remember(dispatchId) { mutableStateOf(false) }
    val arrivalAction = when (status) {
        "EN_ROUTE_TO_VICTIM" -> "ARRIVE_AT_VICTIM"
        "EN_ROUTE_TO_HOSPITAL" -> "ARRIVE_AT_HOSPITAL"
        else -> null
    }

    fun prepareAssistedArrival() {
        val expected = revision ?: return
        val action = arrivalAction ?: return
        if (!current || busy || loading || !validSession()) return
        busy = true
        notice = null
        scope.launch {
            try {
                val detail = requireFleetData(RetrofitClient.apiService.getHospitalRescueTracking(auth(), dispatchId)).asJsonObject
                check(validSession() && detail.numberValue("dispatch_id") == dispatchId && detail.numberValue("revision") == expected) { "Rescue changed. Refresh first." }
                check(detail.flagValue("assisted_rescue_enabled") == true) { "Assisted rescue is not enabled." }
                assistedDriver = detail.numberValue("assisted_driver_user_id") ?: error("Driver unavailable")
                assistedRevision = expected
                assistedAction = action
                assistedReason = ""
                assistedContact = false
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { notice = e.message ?: "Unable to verify current driver"; current = false; refresh() }
            finally { busy = false }
        }
    }

    fun submitAssistedArrival() {
        val expected = assistedRevision ?: return
        val driver = assistedDriver ?: return
        val action = assistedAction ?: return
        if (!current || busy || loading || !validSession() || revision != expected || arrivalAction != action ||
            !assistedContact || assistedReason.trim().length !in 10..500) return
        busy = true
        assistedRevision = null
        notice = null
        scope.launch {
            try {
                val result = requireFleetData(RetrofitClient.apiService.confirmAssistedArrival(auth(), dispatchId,
                    mapOf("expected_revision" to expected, "expected_driver_user_id" to driver,
                        "action" to action, "driver_contact_confirmed" to true, "reason" to assistedReason.trim()))).asJsonObject
                check(validSession() && result.numberValue("dispatch_id") == dispatchId &&
                    result.numberValue("revision") == expected + 1 && result.flagValue("assisted_arrival") == true) { "Arrival outcome unconfirmed" }
                notice = "Hospital-attested arrival recorded (not GPS verified)."
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { notice = "Arrival not confirmed: ${e.message ?: "Connection unavailable"}. Refresh before retrying." }
            finally { current = false; busy = false }
            refresh()
        }
    }

    if (assistedRevision != null) {
        AlertDialog(onDismissRequest = { assistedRevision = null },
            title = { Text("Confirm physical arrival without GPS?") },
            text = { Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("Driver #${assistedDriver}; ${if (assistedAction == "ARRIVE_AT_VICTIM") "patient location" else "receiving hospital"}. This is a hospital attestation, not GPS verification.")
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(checked = assistedContact, onCheckedChange = { assistedContact = it })
                    Text("I contacted the assigned driver and confirmed actual arrival at the destination.")
                }
                OutlinedTextField(value = assistedReason, onValueChange = { if (it.length <= 500) assistedReason = it },
                    label = { Text("Reason and confirmation details") }, modifier = Modifier.fillMaxWidth())
            } },
            confirmButton = { Button(enabled = current && !busy && !loading && revision == assistedRevision &&
                arrivalAction == assistedAction && assistedContact && assistedReason.trim().length in 10..500,
                onClick = { submitAssistedArrival() }) { Text("Record assisted arrival") } },
            dismissButton = { TextButton(onClick = { assistedRevision = null }) { Text("Cancel") } })
    }

    fun completeHandover() {

        val expected =
            expectedRevision ?: return

        if (
            busy ||
            completed ||
            !current ||
            revision != expected ||
            status != "HANDOVER_PENDING"
        ) return

        busy = true

        error = null

        notice = null

        scope.launch {

            try {

                val result = requireFleetData(

                    RetrofitClient.apiService
                        .confirmPatientHandover(

                            auth(),

                            dispatchId,

                            mapOf(

                                "expected_revision" to
                                    expected
                            )
                        )

                ).asJsonObject

                check(validSession())

                check(

                    result.numberValue("dispatch_id") ==
                        dispatchId
                )

                check(

                    result.textValue("status") ==
                        "COMPLETED" &&

                        result.flagValue(
                            "reservation_released"
                        ) == true
                )

                completed = true

                current = false

                snapshot = null

                notice =
                    "Patient handover confirmed. Ambulance reservation released."

            } catch (e: CancellationException) {

                throw e

            } catch (e: Exception) {

                notice =

                    "Handover not confirmed: " +

                        (
                            e.message
                                ?: "Connection unavailable"
                        ) +

                        ". Check rescue records before retrying."

                current = false

                refresh()

            } finally {

                busy = false
            }
        }
    }


    Scaffold(

        containerColor = HealthcareBackground,

        topBar = {

            HospitalGradientTopBar(

                title = "Live Rescue Tracking",

                subtitle = "Rescue #$dispatchId",

                onNavigationClick = {

                    if (!busy) {

                        onBack()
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

                loading &&
                    data == null ||
                    busy

            ) {

                LinearProgressIndicator(
                    Modifier.fillMaxWidth()
                )
            }

            error?.let {

                Text(

                    it,

                    color = EmergencyRed
                )
            }

            notice?.let {

                Text(it)
            }

            if (completed) {

                Card(

                    modifier = Modifier.fillMaxWidth(),

                    colors = CardDefaults.cardColors(

                        containerColor =
                            SuccessGreen.copy(alpha = 0.09f)
                    )
                ) {

                    Column(

                        modifier = Modifier.padding(22.dp),

                        verticalArrangement =
                            Arrangement.spacedBy(12.dp)
                    ) {

                        Text(

                            "Patient handover completed",

                            style = MaterialTheme
                                .typography.headlineSmall,

                            fontWeight = FontWeight.Bold,

                            color = SuccessGreen
                        )

                        Text(

                            "The server confirmed completion and released the active rescue reservation."
                        )

                        Text(

                            "The ambulance remains registered and its availability will depend on driver duty and GPS readiness."
                        )

                        Button(

                            modifier = Modifier.fillMaxWidth(),

                            onClick = onHandoverCompleted
                        ) {

                            Text("Return to Rescue Management")
                        }
                    }
                }
            }

            if (
                data != null &&
                !completed
            ) {

                Card(

                    modifier = Modifier.fillMaxWidth(),

                    shape = RoundedCornerShape(18.dp),

                    colors = CardDefaults.cardColors(

                        containerColor = White
                    )
                ) {

                    Column(

                        modifier = Modifier.padding(16.dp),

                        verticalArrangement =
                            Arrangement.spacedBy(8.dp)
                    ) {

                        Text(

                            hospitalRescueLabel(status),

                            fontWeight = FontWeight.Bold,

                            style = MaterialTheme
                                .typography.headlineSmall,

                            color = DeepNavy
                        )

                        Text(

                            "Ambulance: " +

                                (
                                    ambulance?.textValue(
                                        "registration_number"
                                    ) ?: "Unavailable"
                                )
                        )

                        Text(

                            when {

                                !current ->
                                    "Connection lost - last received data"

                                online ->
                                    "Live GPS online"

                                location != null ->
                                    "Last known ambulance location"

                                else ->
                                    "GPS unavailable"
                            },

                            color = if (online)
                                SuccessGreen
                            else
                                EmergencyRed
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
                    }
                }

                val mapSnapshot = remember(
                    data,
                    current
                ) {

                    data.deepCopy().apply {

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

                LiveRescueMap(

                    snapshot = mapSnapshot,

                    modifier = Modifier
                        .fillMaxWidth()
                        .height(340.dp)
                )

                Card(

                    modifier = Modifier.fillMaxWidth(),

                    colors = CardDefaults.cardColors(

                        containerColor = White
                    )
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
                                    "Travelling to patient"

                                "TO_HOSPITAL" ->
                                    "Patient transport"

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

                        Text(

                            "Live traffic is not included in ETA.",

                            style = MaterialTheme
                                .typography.bodySmall
                        )
                    }
                }

                if (arrivalAction != null && (!online || (location?.textValue("accuracy_m")?.toDoubleOrNull() ?: Double.POSITIVE_INFINITY) > 30.0)) {
                    OutlinedButton(enabled = current && !busy && !loading && validSession(),
                        onClick = { prepareAssistedArrival() }, modifier = Modifier.fillMaxWidth()) {
                        Text("Request assisted arrival")
                    }
                    Text("Contact the driver to confirm physical arrival. Do not delay emergency care for app confirmation.")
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

                            modifier = Modifier.padding(16.dp),

                            verticalArrangement =
                                Arrangement.spacedBy(8.dp)
                        ) {

                            Text(

                                "Immediate assistance required",

                                fontWeight = FontWeight.Bold,

                                color = EmergencyRed
                            )

                            Text(

                                "The ambulance driver reported an operational problem. The original rescue remains reserved."
                            )

                            Text(

                                "Contact the driver and arrange assistance through hospital emergency procedures."
                            )

                            if (revision != null && data.flagValue("patient_picked_up") != null) {
                                ReplacementControls(
                                    dispatchId, revision, data.flagValue("patient_picked_up") == true,
                                    ambulance?.numberValue("id"), current && !busy && validSession(),
                                    session, ::validSession, ::auth, ::openReplacement
                                )
                            } else Text("Refresh rescue details before arranging assistance.")
                        }
                    }
                }

                if (
                    status == "HANDOVER_PENDING"
                ) {

                    Card(

                        modifier = Modifier.fillMaxWidth(),

                        colors = CardDefaults.cardColors(

                            containerColor =
                                MedicalBlue.copy(alpha = 0.08f)
                        )
                    ) {

                        Column(

                            modifier = Modifier.padding(16.dp),

                            verticalArrangement =
                                Arrangement.spacedBy(12.dp)
                        ) {

                            Text(

                                "Patient handover pending",

                                style = MaterialTheme
                                    .typography.titleLarge,

                                fontWeight = FontWeight.Bold
                            )

                            Text(

                                "Confirm only after the patient has physically arrived and hospital staff has accepted responsibility for care."
                            )

                            Button(

                                modifier = Modifier
                                    .fillMaxWidth()
                                    .height(54.dp),

                                enabled = canConfirm,

                                onClick = {

                                    expectedRevision = revision

                                    confirmHandover = true
                                }
                            ) {

                                Text("Confirm Patient Handover")
                            }

                            Text(

                                "The backend verifies receiving hospital authorization and rescue revision.",

                                style = MaterialTheme
                                    .typography.bodySmall
                            )
                        }
                    }
                }
            }

            if (!completed) {

                OutlinedButton(

                    modifier = Modifier.fillMaxWidth(),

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
    }


    if (confirmHandover) {

        AlertDialog(

            onDismissRequest = {

                if (!busy) {

                    confirmHandover = false
                }
            },

            title = {

                Text("Confirm patient received?")
            },

            text = {

                Text(

                    "This confirms physical patient handover, completes the rescue and releases its ambulance reservation. Do not confirm before receiving the patient."
                )
            },

            confirmButton = {

                Button(

                    enabled = canConfirm &&
                        expectedRevision == revision,

                    onClick = {

                        confirmHandover = false

                        completeHandover()
                    }
                ) {

                    Text("Confirm Handover")
                }
            },

            dismissButton = {

                TextButton(

                    enabled = !busy,

                    onClick = {

                        confirmHandover = false
                    }
                ) {

                    Text("Cancel")
                }
            }
        )
    }
}
