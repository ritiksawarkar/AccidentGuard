package com.accidentguard.hospitalmodule.ui.screens

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.LocalShipping
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

import com.accidentguard.data.api.RetrofitClient
import com.accidentguard.data.local.TokenManager
import com.accidentguard.data.model.RegisteredAmbulance
import com.accidentguard.data.model.RegisterAmbulanceRequest
import com.accidentguard.data.model.UpdateRegisteredAmbulanceRequest
import com.accidentguard.data.model.ApiResponse

import com.accidentguard.hospitalmodule.theme.*
import com.accidentguard.hospitalmodule.ui.components.HospitalGradientTopBar
import com.accidentguard.hospitalmodule.ui.components.HospitalBottomNavigation

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

import retrofit2.Response
import org.json.JSONObject


internal fun <T> requireFleetData(
    response: Response<ApiResponse<T>>
): T {
    val body = response.body()

    if (
        response.isSuccessful &&
        body?.success == true &&
        body.data != null
    ) {
        return body.data!!
    }

    val message = runCatching {
        JSONObject(
            response.errorBody()?.string().orEmpty()
        ).optJSONObject("error")
            ?.optString("message")
    }.getOrNull()

    throw IllegalStateException(
        message?.takeIf { it.isNotBlank() }
            ?: "Request failed (HTTP ${response.code()})"
    )
}


private fun fleetLabel(value: String): String =
    value.lowercase()
        .replace('_', ' ')
        .replaceFirstChar { it.uppercase() }


@Composable
fun RegisteredFleetScreen(
    currentRoute: String,
    onBack: () -> Unit,
    onNavigateBottomTab: (String) -> Unit
) {
    val context = LocalContext.current

    val tokenManager = remember(context) {
        TokenManager(context)
    }

    val session = remember {
        tokenManager.loginInstance()
    }

    val scope = rememberCoroutineScope()

    var fleet by remember {
        mutableStateOf<List<RegisteredAmbulance>>(emptyList())
    }

    var loaded by remember { mutableStateOf(false) }
    var loading by remember { mutableStateOf(false) }
    var saving by remember { mutableStateOf(false) }

    var error by remember { mutableStateOf<String?>(null) }
    var formError by remember { mutableStateOf<String?>(null) }

    var query by remember { mutableStateOf("") }

    var showDrivers by remember {
        mutableStateOf(false)
    }


    var showEditor by remember { mutableStateOf(false) }

    var editing by remember {
        mutableStateOf<RegisteredAmbulance?>(null)
    }

    var removing by remember {
        mutableStateOf<RegisteredAmbulance?>(null)
    }

    fun validSession(): Boolean =
        tokenManager.isHospital() &&
        tokenManager.loginInstance() == session &&
        !tokenManager.getAuthToken().isNullOrBlank()

    fun authorization(): String {
        check(validSession()) {
            "Hospital session expired. Sign in again."
        }
        return "Bearer ${tokenManager.getAuthToken()}"
    }

    suspend fun refresh() {
        loading = true
        error = null

        try {
            val records = requireFleetData(
                RetrofitClient.apiService
                    .getRegisteredAmbulances(authorization())
            )

            check(validSession()) {
                "Hospital session changed."
            }

            fleet = records.filter { it.isActive }
            loaded = true

        } catch (e: CancellationException) {
            throw e

        } catch (e: Exception) {
            error = e.message ?: "Unable to load ambulance fleet."

            if (!validSession()) {
                fleet = emptyList()
                loaded = false
            }

        } finally {
            loading = false
        }
    }

    LaunchedEffect(session) {
        refresh()
    }

    val filtered = fleet.filter {
        it.registrationNumber.contains(query, true) ||
        it.displayName.orEmpty().contains(query, true) ||
        it.ambulanceType.contains(query, true)
    }

    Scaffold(
        containerColor = HealthcareBackground,

        topBar = {
            HospitalGradientTopBar(
                title = "Ambulance Management",
                subtitle = "Registered hospital fleet",
                onNavigationClick = onBack
            )
        },

        floatingActionButton = {
            ExtendedFloatingActionButton(
                onClick = {
                    if (!loading && !saving && validSession()) {
                        editing = null
                        formError = null
                        showEditor = true
                    }
                },
                containerColor = MedicalBlue,
                contentColor = White,
                icon = {
                    Icon(Icons.Rounded.Add, null)
                },
                text = {
                    Text("Add Ambulance")
                }
            )
        }
    ) { padding ->

        LazyColumn(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding),

            contentPadding = PaddingValues(
                start = 16.dp,
                end = 16.dp,
                top = 16.dp,
                bottom = 100.dp
            ),

            verticalArrangement = Arrangement.spacedBy(14.dp)
        ) {

            item {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Column {
                        Text(
                            "Fleet overview",
                            style = MaterialTheme.typography.headlineSmall,
                            fontWeight = FontWeight.Bold,
                            color = DeepNavy
                        )

                        Text(
                            if (error != null && loaded)
                                "Last loaded records"
                            else
                                "Manage registered ambulances",
                            color = TextSecondary,
                            style = MaterialTheme.typography.bodySmall
                        )
                    }

                    IconButton(
                        enabled = !loading && !saving,
                        onClick = {
                            scope.launch { refresh() }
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

            item {
                Row(
                    horizontalArrangement = Arrangement.spacedBy(10.dp)
                ) {
                    FleetMetric(
                        "Registered",
                        if (loaded) fleet.size.toString() else "-",
                        Modifier.weight(1f)
                    )

                    FleetMetric(
                        "Operational",
                        if (loaded) fleet.count {
                            it.fleetStatus == "OPERATIONAL"
                        }.toString() else "-",
                        Modifier.weight(1f)
                    )
                }
            }

            item {
                Row(
                    horizontalArrangement = Arrangement.spacedBy(10.dp)
                ) {
                    FleetMetric(
                        "Maintenance",
                        if (loaded) fleet.count {
                            it.fleetStatus == "MAINTENANCE"
                        }.toString() else "-",
                        Modifier.weight(1f)
                    )

                    FleetMetric(
                        "Assigned drivers",
                        if (loaded) fleet.count {
                            it.driverAssigned
                        }.toString() else "-",
                        Modifier.weight(1f)
                    )
                }
            }

            if (loading) {
                item {
                    LinearProgressIndicator(
                        modifier = Modifier.fillMaxWidth()
                    )
                }
            }

            error?.let { message ->
                item {
                    Card(
                        colors = CardDefaults.cardColors(
                            containerColor =
                                MaterialTheme.colorScheme.errorContainer
                        )
                    ) {
                        Column(Modifier.padding(16.dp)) {
                            Text(message)

                            TextButton(
                                enabled = !loading && !saving,
                                onClick = {
                                    scope.launch { refresh() }
                                }
                            ) {
                                Text("Retry")
                            }
                        }
                    }
                }
            }

            item {
                OutlinedTextField(
                    value = query,
                    onValueChange = { query = it },
                    label = {
                        Text("Search ambulance")
                    },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp)
                )
            }

            item {
                OutlinedButton(
                    enabled = loaded && !loading && !saving && error == null,
                    modifier = Modifier.fillMaxWidth(),
                    onClick = {
                        showDrivers = true
                    }
                ) {
                    Text("Manage Ambulance Drivers")
                }
            }

            item {
                Text(
                    "Registered ambulances",
                    fontWeight = FontWeight.Bold,
                    color = DeepNavy,
                    style = MaterialTheme.typography.titleMedium
                )
            }

            if (loaded && !loading && filtered.isEmpty()) {
                item {
                    Card(
                        modifier = Modifier.fillMaxWidth(),
                        colors = CardDefaults.cardColors(
                            containerColor = White
                        )
                    ) {
                        Column(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(24.dp),

                            horizontalAlignment =
                                Alignment.CenterHorizontally,

                            verticalArrangement =
                                Arrangement.spacedBy(10.dp)
                        ) {
                            Icon(
                                Icons.Rounded.LocalShipping,
                                null,
                                modifier = Modifier.size(44.dp),
                                tint = MedicalBlue
                            )

                            Text(
                                if (fleet.isEmpty())
                                    "No registered ambulances"
                                else
                                    "No matching ambulances",
                                fontWeight = FontWeight.SemiBold
                            )

                            Text(
                                if (fleet.isEmpty())
                                    "Add your first ambulance to the fleet."
                                else
                                    "Try another registration number.",
                                color = TextSecondary
                            )
                        }
                    }
                }
            }

            items(
                filtered,
                key = { it.id }
            ) { ambulance ->

                RegisteredFleetCard(
                    ambulance = ambulance,
                    enabled = !loading && !saving && error == null,
                    onEdit = {
                        editing = ambulance
                        formError = null
                        showEditor = true
                    },
                    onRemove = {
                        formError = null
                        removing = ambulance
                    }
                )
            }
        }
    }

    if (showDrivers) {
        HospitalDriverManagement(
            fleet = fleet,
            authorization = { authorization() },
            validSession = { validSession() },
            onFleetChanged = { refresh() },
            onDismiss = { showDrivers = false }
        )
    }

    if (showEditor) {
        FleetEditor(
            ambulance = editing,
            saving = saving,
            error = formError,

            onDismiss = {
                if (!saving) showEditor = false
            },

            onSave = { registration, name, type, status ->

                if (!saving) {
                    saving = true
                    formError = null

                    scope.launch {
                        try {
                            val current = editing

                            if (current == null) {

                                requireFleetData(
                                    RetrofitClient.apiService
                                        .registerAmbulance(
                                            authorization(),
                                            RegisterAmbulanceRequest(
                                                registration,
                                                name,
                                                type
                                            )
                                        )
                                )

                            } else {

                                requireFleetData(
                                    RetrofitClient.apiService
                                        .updateRegisteredAmbulance(
                                            authorization(),
                                            current.id,
                                            UpdateRegisteredAmbulanceRequest(
                                                name,
                                                type,
                                                status
                                            )
                                        )
                                )
                            }

                            check(validSession())

                            showEditor = false

                            refresh()

                        } catch (e: CancellationException) {
                            throw e

                        } catch (e: Exception) {
                            formError =
                                e.message ?: "Unable to save ambulance."

                        } finally {
                            saving = false
                        }
                    }
                }
            }
        )
    }

    removing?.let { ambulance ->

        AlertDialog(
            onDismissRequest = {
                if (!saving) removing = null
            },

            title = {
                Text("Remove ambulance?")
            },

            text = {
                Column(
                    verticalArrangement =
                        Arrangement.spacedBy(8.dp)
                ) {
                    Text(
                        "Remove ${ambulance.registrationNumber} from your active fleet?"
                    )

                    Text(
                        "Assigned or reserved ambulances cannot be removed."
                    )

                    formError?.let {
                        Text(
                            it,
                            color = EmergencyRed
                        )
                    }
                }
            },

            confirmButton = {
                TextButton(
                    enabled = !saving,

                    onClick = {
                        saving = true
                        formError = null

                        scope.launch {
                            try {
                                val response =
                                    RetrofitClient.apiService
                                        .removeRegisteredAmbulance(
                                            authorization(),
                                            ambulance.id
                                        )

                                if (
                                    !response.isSuccessful ||
                                    response.body()?.success != true
                                ) {
                                    requireFleetData(response)
                                }

                                check(validSession())

                                removing = null

                                refresh()

                            } catch (e: CancellationException) {
                                throw e

                            } catch (e: Exception) {
                                formError =
                                    e.message ?: "Removal failed."

                            } finally {
                                saving = false
                            }
                        }
                    }
                ) {
                    Text(
                        if (saving) "Removing..." else "Remove",
                        color = EmergencyRed
                    )
                }
            },

            dismissButton = {
                TextButton(
                    enabled = !saving,
                    onClick = { removing = null }
                ) {
                    Text("Cancel")
                }
            }
        )
    }
}


@Composable
private fun FleetMetric(
    label: String,
    value: String,
    modifier: Modifier = Modifier
) {
    Card(
        modifier = modifier,
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(
            containerColor = White
        )
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp)
        ) {
            Text(
                value,
                style = MaterialTheme.typography.headlineMedium,
                fontWeight = FontWeight.Bold,
                color = MedicalBlue
            )

            Text(
                label,
                color = TextSecondary,
                style = MaterialTheme.typography.bodySmall
            )
        }
    }
}


@Composable
private fun RegisteredFleetCard(
    ambulance: RegisteredAmbulance,
    enabled: Boolean,
    onEdit: () -> Unit,
    onRemove: () -> Unit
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
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement =
                    Arrangement.spacedBy(12.dp)
            ) {
                Surface(
                    color = MedicalBlue.copy(alpha = 0.1f),
                    shape = RoundedCornerShape(12.dp)
                ) {
                    Icon(
                        Icons.Rounded.LocalShipping,
                        null,
                        tint = MedicalBlue,
                        modifier = Modifier.padding(12.dp)
                    )
                }

                Column(Modifier.weight(1f)) {
                    Text(
                        ambulance.registrationNumber,
                        fontWeight = FontWeight.Bold,
                        color = DeepNavy,
                        style = MaterialTheme.typography.titleMedium
                    )

                    Text(
                        ambulance.displayName.orEmpty()
                            .ifBlank {
                                fleetLabel(ambulance.ambulanceType)
                            },
                        color = TextSecondary
                    )
                }

                Text(
                    fleetLabel(ambulance.fleetStatus),
                    color = if (
                        ambulance.fleetStatus == "OPERATIONAL"
                    ) SuccessGreen else EmergencyRed,
                    style = MaterialTheme.typography.labelMedium
                )
            }

            HorizontalDivider()

            Text(
                "Type: ${fleetLabel(ambulance.ambulanceType)}"
            )

            Text(
                if (ambulance.driverAssigned)
                    "Driver assigned"
                else
                    "No driver assigned"
            )

            Text(
                if (ambulance.dispatchReady)
                    "Ready for dispatch"
                else
                    "Not dispatch ready",
                color = if (ambulance.dispatchReady)
                    SuccessGreen
                else
                    TextSecondary
            )

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.End
            ) {
                TextButton(
                    enabled = enabled,
                    onClick = onEdit
                ) {
                    Text("Edit")
                }

                TextButton(
                    enabled = enabled &&
                        !ambulance.driverAssigned,
                    onClick = onRemove
                ) {
                    Text(
                        "Remove",
                        color = EmergencyRed
                    )
                }
            }
        }
    }
}


@Composable
private fun FleetEditor(
    ambulance: RegisteredAmbulance?,
    saving: Boolean,
    error: String?,
    onDismiss: () -> Unit,
    onSave: (String, String, String, String) -> Unit
) {
    var registration by remember(ambulance?.id) {
        mutableStateOf(
            ambulance?.registrationNumber.orEmpty()
        )
    }

    var name by remember(ambulance?.id) {
        mutableStateOf(
            ambulance?.displayName.orEmpty()
        )
    }

    var type by remember(ambulance?.id) {
        mutableStateOf(
            ambulance?.ambulanceType ?: "BLS"
        )
    }

    var status by remember(ambulance?.id) {
        mutableStateOf(
            ambulance?.fleetStatus ?: "OPERATIONAL"
        )
    }

    var validation by remember {
        mutableStateOf<String?>(null)
    }

    AlertDialog(
        onDismissRequest = onDismiss,

        title = {
            Text(
                if (ambulance == null)
                    "Register ambulance"
                else
                    "Edit ambulance"
            )
        },

        text = {
            Column(
                modifier = Modifier.verticalScroll(
                    rememberScrollState()
                ),

                verticalArrangement =
                    Arrangement.spacedBy(12.dp)
            ) {
                OutlinedTextField(
                    value = registration,

                    onValueChange = {
                        registration = it.uppercase()
                    },

                    enabled = ambulance == null && !saving,

                    label = {
                        Text("Registration number")
                    },

                    placeholder = {
                        Text("MH31AB1234")
                    },

                    singleLine = true
                )

                OutlinedTextField(
                    value = name,
                    onValueChange = { name = it },
                    enabled = !saving,
                    label = {
                        Text("Ambulance display name")
                    },
                    singleLine = true
                )

                FleetOption(
                    label = "Ambulance type",
                    selected = type,

                    options = listOf(
                        "BLS",
                        "ALS",
                        "PATIENT_TRANSPORT",
                        "OTHER"
                    ),

                    enabled = !saving,

                    onSelect = { type = it }
                )

                if (ambulance != null) {
                    FleetOption(
                        label = "Fleet status",
                        selected = status,

                        options = listOf(
                            "OPERATIONAL",
                            "MAINTENANCE",
                            "OUT_OF_SERVICE"
                        ),

                        enabled = !saving,

                        onSelect = { status = it }
                    )
                }

                (validation ?: error)?.let {
                    Text(it, color = EmergencyRed)
                }
            }
        },

        confirmButton = {
            Button(
                enabled = !saving,

                onClick = {
                    val normalized = registration
                        .trim()
                        .uppercase()

                    validation = when {
                        normalized.length !in 3..50 ->
                            "Enter a valid registration number."

                        !normalized.matches(
                            Regex("[A-Z0-9 -]+")
                        ) ->
                            "Registration contains invalid characters."

                        normalized.none { it.isDigit() } ->
                            "Registration must contain a number."

                        name.isBlank() || name.length > 100 ->
                            "Enter a display name (1-100 characters)."

                        else -> null
                    }

                    if (validation == null) {
                        onSave(
                            normalized,
                            name.trim(),
                            type,
                            status
                        )
                    }
                }
            ) {
                Text(
                    if (saving) "Saving..." else "Save"
                )
            }
        },

        dismissButton = {
            TextButton(
                enabled = !saving,
                onClick = onDismiss
            ) {
                Text("Cancel")
            }
        }
    )
}


@Composable
private fun FleetOption(
    label: String,
    selected: String,
    options: List<String>,
    enabled: Boolean,
    onSelect: (String) -> Unit
) {
    var expanded by remember {
        mutableStateOf(false)
    }

    Column {
        Text(
            label,
            style = MaterialTheme.typography.labelMedium
        )

        Box {
            OutlinedButton(
                enabled = enabled,
                modifier = Modifier.fillMaxWidth(),
                onClick = { expanded = true }
            ) {
                Text(fleetLabel(selected))
            }

            DropdownMenu(
                expanded = expanded,
                onDismissRequest = { expanded = false }
            ) {
                options.forEach { option ->
                    DropdownMenuItem(
                        text = {
                            Text(fleetLabel(option))
                        },
                        onClick = {
                            onSelect(option)
                            expanded = false
                        }
                    )
                }
            }
        }
    }
}
