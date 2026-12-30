package com.accidentguard.hospitalmodule.ui.screens

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.LocalShipping
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Warning
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

import com.accidentguard.data.api.RetrofitClient
import com.accidentguard.data.local.TokenManager
import com.accidentguard.data.model.RegisteredAmbulance
import com.accidentguard.data.model.RegisteredDispatchRequest
import com.accidentguard.hospitalmodule.models.EmergencyAlert
import com.accidentguard.hospitalmodule.theme.*
import com.accidentguard.hospitalmodule.ui.components.HospitalGradientTopBar

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

import java.util.UUID


@Composable
fun RegisteredDispatchScreen(

    emergency: EmergencyAlert?,

    onBack: () -> Unit,

    onDispatchSuccess: (Long) -> Unit

) {

    val context = LocalContext.current

    val tokens = remember(context) {
        TokenManager(context)
    }

    val session = remember {
        tokens.loginInstance()
    }

    val scope = rememberCoroutineScope()
    val server = remember { tokens.getServerUrl() }

    val alertId = emergency?.backendAlertId

    var fleet by remember {
        mutableStateOf<List<RegisteredAmbulance>>(emptyList())
    }

    var selectedId by rememberSaveable(alertId) {
        mutableStateOf<Long?>(null)
    }

    var requestId by rememberSaveable(alertId) {
        mutableStateOf(UUID.randomUUID().toString())
    }

    var attempted by rememberSaveable(alertId) {
        mutableStateOf(false)
    }

    var assistedMode by rememberSaveable(alertId) { mutableStateOf(false) }
    var assistedReason by rememberSaveable(alertId) { mutableStateOf("") }
    var contactConfirmed by rememberSaveable(alertId) { mutableStateOf(false) }
    var confirmedDriverId by rememberSaveable(alertId) { mutableStateOf<Long?>(null) }

    var loading by remember {
        mutableStateOf(true)
    }

    var loaded by remember {
        mutableStateOf(false)
    }

    var busy by remember {
        mutableStateOf(false)
    }

    var error by remember {
        mutableStateOf<String?>(null)
    }

    var showConfirm by remember {
        mutableStateOf(false)
    }

    var uncertain by rememberSaveable(alertId) {
        mutableStateOf(false)
    }


    fun validSession(): Boolean =

        tokens.isHospital() &&
        tokens.isLoggedIn() &&
        tokens.loginInstance() == session && tokens.getServerUrl() == server


    fun authorization(): String {

        check(validSession()) {

            "Hospital session expired. Sign in again."
        }

        return "Bearer ${tokens.getAuthToken()}"
    }


    fun candidate(
        ambulance: RegisteredAmbulance
    ): Boolean =

        ambulance.isActive &&
        ambulance.driverAssigned && ambulance.driverUserId != null &&
        (if (assistedMode) !ambulance.dispatchReady else ambulance.dispatchReady) &&
        ambulance.fleetStatus == "OPERATIONAL"


    suspend fun refresh() {

        loading = true
        loaded = false
        error = null

        try {

            val records = requireFleetData(

                RetrofitClient.apiService
                    .getRegisteredAmbulances(
                        authorization()
                    )
            )

            check(validSession())

            fleet = records.filter {
                it.isActive
            }

            if (
                !attempted &&
                fleet.none {
                    it.id == selectedId &&
                        candidate(it)
                }
            ) {

                selectedId = null
            }

            loaded = true

        } catch (e: CancellationException) {

            throw e

        } catch (e: Exception) {

            error = e.message
                ?: "Unable to retrieve registered ambulances."

            if (!validSession()) {

                fleet = emptyList()
            }

        } finally {

            loading = false
        }
    }


    fun dispatch() {

        val ambulanceId = selectedId ?: return

        val incidentAlertId = alertId ?: return

        if (busy || !validSession()) return

        if (assistedMode && (!contactConfirmed || assistedReason.trim().length !in 10..500 || confirmedDriverId == null)) return
        busy = true

        attempted = true

        error = null

        scope.launch {

            try {

                val response = if (assistedMode) {
                    RetrofitClient.apiService.dispatchAssistedAmbulance(
                        authorization(), incidentAlertId, mapOf(
                            "ambulance_id" to ambulanceId,
                            "request_id" to requestId,
                            "assisted" to mapOf(
                                "expected_driver_user_id" to requireNotNull(confirmedDriverId),
                                "driver_contact_confirmed" to contactConfirmed,
                                "reason" to assistedReason.trim()
                            )
                        )
                    )
                } else RetrofitClient.apiService
                    .dispatchRegisteredAmbulance(

                        authorization(),

                        incidentAlertId,

                        RegisteredDispatchRequest(

                            ambulanceId = ambulanceId,

                            requestId = requestId
                        )
                    )

                if (!validSession()) return@launch

                if (
                    response.isSuccessful &&
                    response.body()?.success == true
                ) {

                    val result = response.body()?.data

                    val dispatch = result
                        ?.takeIf { it.isJsonObject }
                        ?.asJsonObject

                    val id = (

                        dispatch?.get("id")
                            ?: dispatch?.get("dispatch_id")

                    )?.takeIf {
                        it.isJsonPrimitive
                    }?.asString?.toLongOrNull()

                    if (id == null || id <= 0) {

                        uncertain = true

                        error =
                            "Dispatch response was incomplete. Retry the same request."

                    } else {

                        uncertain = false

                        onDispatchSuccess(id)
                    }

                } else {

                    // A server-side or transport failure
                    // may occur after the transaction commits.

                    uncertain =
                        response.code() >= 500 ||
                        response.code() == 408 ||
                        response.code() == 429 ||
                        response.isSuccessful

                    try {

                        requireFleetData(response)

                        error = "Dispatch was not confirmed."

                    } catch (e: CancellationException) {

                        throw e

                    } catch (e: Exception) {

                        error = e.message
                            ?: "Dispatch was not confirmed."
                    }

                    if (!uncertain) {

                        attempted = false

                        requestId = UUID.randomUUID()
                            .toString()
                    }
                }

            } catch (e: CancellationException) {

                uncertain = true

                throw e

            } catch (e: Exception) {

                uncertain = true

                error =
                    "Dispatch outcome is unknown. Retry the same request to avoid duplicate assignment."

            } finally {

                busy = false
            }
        }
    }


    LaunchedEffect(session, alertId) {

        if (alertId != null) {

            refresh()

        } else {

            loading = false

            error = "Emergency alert is unavailable."
        }
    }


    val selected = fleet.firstOrNull {

        it.id == selectedId
    }

    val eligibleCount = fleet.count {

        candidate(it)
    }


    Scaffold(

        containerColor = HealthcareBackground,

        topBar = {

            HospitalGradientTopBar(

                title = "Dispatch Ambulance",

                subtitle = "Registered fleet assignment",

                onNavigationClick = {

                    if (!busy) onBack()
                }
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

                Card(

                    modifier = Modifier.fillMaxWidth(),

                    shape = RoundedCornerShape(18.dp),

                    colors = CardDefaults.cardColors(

                        containerColor = White
                    )
                ) {

                    Column(

                        modifier = Modifier.padding(18.dp),

                        verticalArrangement =
                            Arrangement.spacedBy(8.dp)
                    ) {

                        Text(

                            "Emergency incident",

                            fontWeight = FontWeight.Bold,

                            color = DeepNavy,

                            style = MaterialTheme.typography
                                .titleLarge
                        )

                        Text(
                            "Alert #${alertId ?: "-"}"
                        )

                        emergency?.victimName?.let {

                            Text("Patient: $it")
                        }

                        emergency?.location?.let {

                            Text("Location: $it")
                        }

                        emergency?.let {

                            Text(
                                "Severity: ${it.severity.label}"
                            )

                            Text(
                                "Status: ${it.status.label}"
                            )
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

                    Column {

                        Text(

                            "Select ambulance",

                            fontWeight = FontWeight.Bold,

                            color = DeepNavy,

                            style = MaterialTheme.typography
                                .titleLarge
                        )

                        Text(

                            if (loaded)
                                "$eligibleCount fleet candidates"
                            else
                                "Checking registered fleet",

                            color = TextSecondary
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

                            contentDescription = "Refresh fleet",

                            tint = MedicalBlue
                        )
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

                            modifier = Modifier.padding(16.dp),

                            verticalArrangement =
                                Arrangement.spacedBy(8.dp)
                        ) {

                            Text(message)

                            if (uncertain) {

                                Text(

                                    "Do not assign another ambulance until this request is resolved.",

                                    fontWeight = FontWeight.Bold
                                )

                                Button(

                                    enabled = !busy &&
                                        selectedId != null,

                                    onClick = {

                                        dispatch()
                                    }
                                ) {

                                    Text("Retry Same Request")
                                }
                            }
                        }
                    }
                }
            }


            item {

                Card(

                    colors = CardDefaults.cardColors(

                        containerColor = MedicalBlue
                            .copy(alpha = 0.08f)
                    )
                ) {

                    Row(

                        modifier = Modifier.padding(14.dp),

                        horizontalArrangement =
                            Arrangement.spacedBy(10.dp)
                    ) {

                        Icon(

                            Icons.Rounded.Warning,

                            contentDescription = null,

                            tint = MedicalBlue
                        )

                        Text(

                            "The server verifies driver duty, fresh GPS, fleet status and active reservations before confirming dispatch.",

                            style = MaterialTheme.typography
                                .bodySmall
                        )
                    }
                }
            }


            if (
                loaded &&
                fleet.isEmpty()
            ) {

                item {

                    Text(
                        "No registered ambulances. Add a fleet unit and assign an authorized driver first."
                    )
                }
            }


            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(checked = assistedMode, enabled = !busy && !attempted && !uncertain,
                        onCheckedChange = {
                            assistedMode = it
                            selectedId = null
                            confirmedDriverId = null
                            assistedReason = ""
                            contactConfirmed = false
                            requestId = UUID.randomUUID().toString()
                            error = null
                        })
                    Text("GPS unavailable? Request assisted dispatch")
                }
                if (assistedMode) Text("Contact the assigned driver first. The server still checks duty, availability and GPS failure eligibility. Not all listed ambulances qualify.")
            }

            items(
                fleet,
                key = { it.id }
            ) { ambulance ->

                val canSelect =
                    loaded &&
                    !busy &&
                    !loading &&
                    !attempted &&
                    !uncertain &&
                    candidate(ambulance)

                Card(

                    modifier = Modifier.fillMaxWidth(),

                    shape = RoundedCornerShape(16.dp),

                    colors = CardDefaults.cardColors(

                        containerColor = if (
                            selectedId == ambulance.id
                        )

                            MedicalBlue.copy(alpha = 0.09f)

                        else White
                    )
                ) {

                    Row(

                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(14.dp),

                        verticalAlignment =
                            Alignment.CenterVertically,

                        horizontalArrangement =
                            Arrangement.spacedBy(10.dp)
                    ) {

                        RadioButton(

                            selected =
                                selectedId == ambulance.id,

                            enabled = canSelect,

                            onClick = {

                                selectedId = ambulance.id
                                confirmedDriverId = ambulance.driverUserId
                                contactConfirmed = false
                                assistedReason = ""

                                requestId = UUID.randomUUID()
                                    .toString()

                                error = null
                            }
                        )

                        Icon(

                            Icons.Rounded.LocalShipping,

                            contentDescription = null,

                            tint = MedicalBlue
                        )

                        Column(

                            modifier = Modifier.weight(1f),

                            verticalArrangement =
                                Arrangement.spacedBy(4.dp)
                        ) {

                            Text(

                                ambulance.registrationNumber,

                                fontWeight = FontWeight.Bold,

                                color = DeepNavy
                            )

                            Text(
                                ambulance.displayName.orEmpty()
                            )

                            Text(
                                ambulance.ambulanceType
                            )

                            Text(
                                "Fleet: ${ambulance.fleetStatus}"
                            )

                            Text(

                                if (ambulance.driverAssigned)

                                    ambulance.driverName ?: "Driver #${ambulance.driverUserId}"

                                else

                                    "Driver not assigned"
                            )

                            Text(

                                when {

                                    !candidate(ambulance) ->
                                        "Not dispatch-ready"

                                    ambulance.dispatchReady ->
                                        "Server reported ready"

                                    else ->
                                        "Assisted eligibility checked by server"
                                },

                                color = if (candidate(ambulance))
                                    MedicalBlue
                                else
                                    EmergencyRed,

                                style = MaterialTheme.typography
                                    .bodySmall
                            )
                        }
                    }
                }
            }


            item {

                Button(

                    enabled = loaded &&
                        !busy &&
                        !loading &&
                        !uncertain &&
                        !attempted &&
                        alertId != null &&
                        selected != null &&
                        candidate(selected),

                    modifier = Modifier
                        .fillMaxWidth()
                        .height(54.dp),

                    onClick = {

                        confirmedDriverId = selected?.driverUserId
                        contactConfirmed = false
                        assistedReason = ""
                        showConfirm = true
                    }
                ) {

                    Text(if (assistedMode) "Request Assisted Dispatch" else "Confirm Ambulance Dispatch")
                }
            }
        }
    }


    if (showConfirm && selected != null) {

        AlertDialog(

            onDismissRequest = {

                if (!busy) showConfirm = false
            },

            title = {

                Text(if (assistedMode) "Confirm assisted dispatch?" else "Dispatch registered ambulance?")
            },

            text = {

                Column(

                    verticalArrangement =
                        Arrangement.spacedBy(8.dp)
                ) {

                    Text(

                        selected.registrationNumber,

                        fontWeight = FontWeight.Bold
                    )

                    Text(
                        selected.displayName.orEmpty()
                    )

                    if (assistedMode) {
                        Text("Driver: ${selected.driverName ?: "#${confirmedDriverId}"}")
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Checkbox(checked = contactConfirmed, onCheckedChange = { contactConfirmed = it })
                            Text("I contacted the assigned driver and confirmed availability and the incident location.")
                        }
                        OutlinedTextField(value = assistedReason, onValueChange = { if (it.length <= 500) assistedReason = it },
                            label = { Text("Reason and contact details (10-500 characters)") }, modifier = Modifier.fillMaxWidth())
                    } else Text("The server will reserve this ambulance and its assigned driver only if all readiness checks pass.")
                }
            },

            confirmButton = {

                Button(

                    enabled = !busy && (!assistedMode || (contactConfirmed && assistedReason.trim().length in 10..500 && confirmedDriverId != null)),

                    onClick = {

                        showConfirm = false

                        dispatch()
                    }
                ) {

                    Text("Dispatch")
                }
            },

            dismissButton = {

                TextButton(

                    enabled = !busy,

                    onClick = {

                        showConfirm = false
                    }
                ) {

                    Text("Cancel")
                }
            }
        )
    }
}
