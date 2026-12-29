package com.accidentguard.hospitalmodule.ui.screens

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

import com.accidentguard.data.api.RetrofitClient
import com.accidentguard.data.model.RegisteredAmbulance
import com.accidentguard.hospitalmodule.theme.*

import com.google.gson.JsonElement
import com.google.gson.JsonObject

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch


private data class DriverMember(
    val membershipId: Long,
    val userId: Long?,
    val name: String,
    val email: String,
    val status: String,
    val dutyStatus: String
)


private fun JsonObject.stringValue(
    key: String
): String? =
    get(key)
        ?.takeIf { it.isJsonPrimitive }
        ?.asString


private fun JsonObject.longValue(
    key: String
): Long? =
    stringValue(key)?.toLongOrNull()


private fun decodeDrivers(
    payload: JsonElement
): List<DriverMember> {

    val records = when {

        payload.isJsonArray ->
            payload.asJsonArray

        payload.isJsonObject ->
            listOf(
                "drivers",
                "memberships",
                "items"
            ).firstNotNullOfOrNull { key ->
                payload.asJsonObject.get(key)
                    ?.takeIf { it.isJsonArray }
                    ?.asJsonArray
            }

        else -> null

    } ?: error("Unexpected driver API response.")

    return records.map { element ->

        val row = element.asJsonObject

        val member = row.get("membership")
            ?.takeIf { it.isJsonObject }
            ?.asJsonObject ?: row

        val user = row.get("user")
            ?.takeIf { it.isJsonObject }
            ?.asJsonObject

        val membershipId =
            member.longValue("membership_id")
                ?: member.longValue("id")
                ?: error("Driver membership ID missing.")

        DriverMember(
            membershipId = membershipId,

            userId = member.longValue("user_id")
                ?: row.longValue("user_id")
                ?: user?.longValue("id"),

            name = row.stringValue("full_name")
                ?: row.stringValue("name")
                ?: user?.stringValue("full_name")
                ?: user?.stringValue("name")
                ?: "Registered driver",

            email = row.stringValue("email")
                ?: user?.stringValue("email")
                ?: "",

            status = member.stringValue("status")
                ?: "UNKNOWN",

            dutyStatus = member.stringValue("duty_status")
                ?: "UNKNOWN"
        )
    }
}


@Composable
internal fun HospitalDriverManagement(
    fleet: List<RegisteredAmbulance>,
    authorization: () -> String,
    validSession: () -> Boolean,
    onFleetChanged: suspend () -> Unit,
    onDismiss: () -> Unit
) {

    val scope = rememberCoroutineScope()

    var members by remember {
        mutableStateOf<List<DriverMember>>(emptyList())
    }

    var email by remember {
        mutableStateOf("")
    }

    var loading by remember {
        mutableStateOf(true)
    }

    var busy by remember {
        mutableStateOf(false)
    }

    var loaded by remember {
        mutableStateOf(false)
    }

    var error by remember {
        mutableStateOf<String?>(null)
    }

    var notice by remember {
        mutableStateOf<String?>(null)
    }

    var selectedDriver by remember {
        mutableStateOf<DriverMember?>(null)
    }

    var revokeDriver by remember {
        mutableStateOf<DriverMember?>(null)
    }

    var unassignAmbulance by remember {
        mutableStateOf<RegisteredAmbulance?>(null)
    }

    suspend fun refresh() {

        loading = true
        error = null

        try {

            val response = requireFleetData(
                RetrofitClient.apiService
                    .getHospitalDrivers(authorization())
            )

            check(validSession()) {
                "Hospital session changed."
            }

            members = decodeDrivers(response)

            loaded = true

        } catch (e: CancellationException) {

            throw e

        } catch (e: Exception) {

            error = e.message ?: "Unable to load drivers."

            if (!validSession()) {
                members = emptyList()
                loaded = false
            }

        } finally {

            loading = false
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

                onFleetChanged()

            } catch (e: CancellationException) {

                throw e

            } catch (e: Exception) {

                error = e.message ?: "Operation failed."

            } finally {

                busy = false
            }
        }
    }


    LaunchedEffect(Unit) {

        refresh()
    }


    AlertDialog(

        onDismissRequest = {
            if (!busy) onDismiss()
        },

        title = {
            Text("Driver Management")
        },

        text = {

            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(max = 520.dp)
                    .verticalScroll(rememberScrollState()),

                verticalArrangement =
                    Arrangement.spacedBy(12.dp)
            ) {

                Text(
                    "Invite a registered AccidentGuard user.",
                    color = TextSecondary
                )

                OutlinedTextField(
                    value = email,

                    onValueChange = {
                        email = it
                    },

                    enabled = !busy,

                    label = {
                        Text("Driver email address")
                    },

                    singleLine = true,

                    modifier = Modifier.fillMaxWidth()
                )

                Button(

                    enabled = !busy &&
                        !loading &&
                        email.trim().contains("@"),

                    modifier = Modifier.fillMaxWidth(),

                    onClick = {

                        val address = email.trim()

                        perform("Invitation sent.") {

                            requireFleetData(
                                RetrofitClient.apiService
                                    .inviteHospitalDriver(
                                        authorization(),
                                        mapOf("email" to address)
                                    )
                            )

                            email = ""
                        }
                    }
                ) {
                    Text("Send Invitation")
                }

                notice?.let {

                    Text(
                        it,
                        color = SuccessGreen
                    )
                }

                error?.let {

                    Text(
                        it,
                        color = EmergencyRed
                    )
                }

                HorizontalDivider()

                Row(
                    modifier = Modifier.fillMaxWidth(),

                    horizontalArrangement =
                        Arrangement.SpaceBetween
                ) {

                    Text(
                        "Hospital drivers",
                        fontWeight = FontWeight.Bold
                    )

                    TextButton(

                        enabled = !busy && !loading,

                        onClick = {
                            scope.launch {
                                refresh()
                            }
                        }
                    ) {
                        Text("Refresh")
                    }
                }

                if (loading || busy) {

                    LinearProgressIndicator(
                        Modifier.fillMaxWidth()
                    )
                }

                if (loaded &&
                    members.isEmpty() &&
                    !loading
                ) {

                    Text(
                        "No drivers invited yet.",
                        color = TextSecondary
                    )
                }

                members.forEach { driver ->

                    val assigned = fleet.firstOrNull {

                        driver.userId != null &&
                        it.driverUserId == driver.userId
                    }

                    Card(
                        modifier = Modifier.fillMaxWidth(),

                        shape = RoundedCornerShape(14.dp)
                    ) {

                        Column(
                            modifier = Modifier.padding(14.dp),

                            verticalArrangement =
                                Arrangement.spacedBy(8.dp)
                        ) {

                            Text(
                                driver.name,
                                fontWeight = FontWeight.Bold
                            )

                            if (driver.email.isNotBlank()) {

                                Text(driver.email)
                            }

                            Text(
                                "Membership: ${driver.status}"
                            )

                            Text(
                                "Duty: ${driver.dutyStatus}"
                            )

                            Text(
                                assigned?.let {

                                    "Assigned: ${it.registrationNumber}"

                                } ?: "No ambulance in this fleet"
                            )

                            if (driver.status == "ACCEPTED") {

                                if (assigned == null) {

                                    OutlinedButton(

                                        enabled = !busy &&
                                            !loading &&
                                            error == null,

                                        onClick = {
                                            selectedDriver = driver
                                        }
                                    ) {
                                        Text("Assign Ambulance")
                                    }

                                } else {

                                    OutlinedButton(

                                        enabled = !busy &&
                                            !loading &&
                                            driver.dutyStatus == "OFF_DUTY",

                                        onClick = {
                                            unassignAmbulance = assigned
                                        }
                                    ) {
                                        Text("Remove Assignment")
                                    }
                                }
                            }

                            if (driver.status == "ACCEPTED" ||
                                driver.status == "PENDING"
                            ) {

                                TextButton(

                                    enabled = !busy &&
                                        !loading &&
                                        assigned == null &&
                                        driver.dutyStatus == "OFF_DUTY",

                                    onClick = {
                                        revokeDriver = driver
                                    }
                                ) {

                                    Text(
                                        "Revoke membership",
                                        color = EmergencyRed
                                    )
                                }
                            }
                        }
                    }
                }
            }
        },

        confirmButton = {

            TextButton(
                enabled = !busy,

                onClick = onDismiss
            ) {
                Text("Done")
            }
        }
    )


    selectedDriver?.let { driver ->

        val available = fleet.filter {

            it.isActive &&
            !it.driverAssigned &&
            it.fleetStatus == "OPERATIONAL"
        }

        AlertDialog(

            onDismissRequest = {
                if (!busy) selectedDriver = null
            },

            title = {
                Text("Assign Ambulance")
            },

            text = {

                Column(
                    modifier = Modifier
                        .heightIn(max = 400.dp)
                        .verticalScroll(rememberScrollState()),

                    verticalArrangement =
                        Arrangement.spacedBy(8.dp)
                ) {

                    Text("Driver: ${driver.name}")

                    if (available.isEmpty()) {

                        Text(
                            "No unassigned operational ambulance available."
                        )
                    }

                    available.forEach { ambulance ->

                        OutlinedButton(

                            enabled = !busy,

                            modifier = Modifier.fillMaxWidth(),

                            onClick = {

                                selectedDriver = null

                                perform("Driver assigned successfully.") {

                                    requireFleetData(
                                        RetrofitClient.apiService
                                            .assignRegisteredDriver(
                                                authorization(),
                                                ambulance.id,
                                                mapOf(
                                                    "membership_id" to
                                                        driver.membershipId
                                                )
                                            )
                                    )
                                }
                            }
                        ) {

                            Column {

                                Text(
                                    ambulance.registrationNumber
                                )

                                Text(
                                    ambulance.displayName.orEmpty()
                                )
                            }
                        }
                    }
                }
            },

            confirmButton = {

                TextButton(
                    onClick = {
                        selectedDriver = null
                    }
                ) {
                    Text("Cancel")
                }
            }
        )
    }


    unassignAmbulance?.let { ambulance ->

        AlertDialog(

            onDismissRequest = {
                if (!busy) unassignAmbulance = null
            },

            title = {
                Text("Remove driver assignment?")
            },

            text = {

                Text(
                    "Remove the driver from ${ambulance.registrationNumber}? Active rescues cannot be interrupted."
                )
            },

            confirmButton = {

                TextButton(

                    enabled = !busy,

                    onClick = {

                        unassignAmbulance = null

                        perform("Driver assignment removed.") {

                            requireFleetData(
                                RetrofitClient.apiService
                                    .unassignRegisteredDriver(
                                        authorization(),
                                        ambulance.id
                                    )
                            )
                        }
                    }
                ) {
                    Text("Remove")
                }
            },

            dismissButton = {

                TextButton(
                    onClick = {
                        unassignAmbulance = null
                    }
                ) {
                    Text("Cancel")
                }
            }
        )
    }


    revokeDriver?.let { driver ->

        AlertDialog(

            onDismissRequest = {
                if (!busy) revokeDriver = null
            },

            title = {
                Text("Revoke driver access?")
            },

            text = {

                Text(
                    "${driver.name} will lose ambulance duty authorization for this hospital."
                )
            },

            confirmButton = {

                TextButton(

                    enabled = !busy,

                    onClick = {

                        revokeDriver = null

                        perform("Driver membership revoked.") {

                            requireFleetData(
                                RetrofitClient.apiService
                                    .revokeHospitalDriver(
                                        authorization(),
                                        driver.membershipId
                                    )
                            )
                        }
                    }
                ) {

                    Text(
                        "Revoke",
                        color = EmergencyRed
                    )
                }
            },

            dismissButton = {

                TextButton(
                    onClick = {
                        revokeDriver = null
                    }
                ) {
                    Text("Cancel")
                }
            }
        )
    }
}
