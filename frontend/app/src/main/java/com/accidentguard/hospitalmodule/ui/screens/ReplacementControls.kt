package com.accidentguard.hospitalmodule.ui.screens

import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.accidentguard.data.api.RetrofitClient
import com.accidentguard.data.model.RegisteredAmbulance
import com.accidentguard.ui.driver.*
import com.google.gson.JsonObject
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

@Composable
internal fun ReplacementControls(
    dispatchId: Long, revision: Long, pickedUp: Boolean, originalUnit: Long?,
    current: Boolean, session: String, valid: () -> Boolean, auth: () -> String,
    openReplacement: (Long) -> Unit
) {
    val api = remember(session) { RetrofitClient.apiService }
    val scope = rememberCoroutineScope()
    var transfer by remember { mutableStateOf<JsonObject?>(null) }
    var fleet by remember { mutableStateOf<List<RegisteredAmbulance>>(emptyList()) }
    var selected by rememberSaveable(session, dispatchId) { mutableStateOf<Long?>(null) }
    var reason by remember { mutableStateOf("") }
    var reload by remember { mutableStateOf(0) }
    var ready by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf<String?>(null) }
    var dialog by remember(revision) { mutableStateOf<String?>(null) }

    // Freeze the entire write across an uncertain response and activity recreation.
    var pending by rememberSaveable(session, dispatchId) { mutableStateOf<String?>(null) }
    var expected by rememberSaveable(session, dispatchId) { mutableStateOf(0L) }
    var driver by rememberSaveable(session, dispatchId) { mutableStateOf(0L) }
    var target by rememberSaveable(session, dispatchId) { mutableStateOf(0L) }
    var requestId by rememberSaveable(session, dispatchId) { mutableStateOf("") }
    var cancelReason by rememberSaveable(session, dispatchId) { mutableStateOf("") }

    LaunchedEffect(session, dispatchId, revision, reload, busy, current) {
        ready = false
        if (busy || !valid() || !current) return@LaunchedEffect
        try {
            val found = if (pickedUp) {
                requireFleetData(api.getHospitalTransfer(auth(), dispatchId)).asJsonObject
                    .takeIf { it.numberValue("id") != null }
            } else null
            if (!valid()) return@LaunchedEffect
            if (found != null) {
                check(found.numberValue("original_dispatch_id") == dispatchId)
                check(found.numberValue("revision") != null)
            }
            transfer = found
            if (pending == "Assign transfer" && found?.textValue("request_id") == requestId) pending = null
            if (pending == "Cancel transfer" && found == null) pending = null
            if (found == null) {
                val units = requireFleetData(api.getRegisteredAmbulances(auth()))
                if (!valid()) return@LaunchedEffect
                fleet = units.filter {
                    it.id != originalUnit && it.isActive && it.driverAssigned && it.driverUserId != null &&
                        it.dispatchReady && it.fleetStatus == "OPERATIONAL"
                }
                if (fleet.none { it.id == selected }) selected = null
            }
            ready = true
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            transfer = null
            fleet = emptyList()
            message = "Unable to verify the transfer or available drivers. Refresh before continuing."
        }
    }

    fun send(action: String) {
        if (busy || !valid() || !current) return
        if (pending == null) {
            if (!ready) return
            val job = transfer
            expected = if (job == null) revision else job.numberValue("revision") ?: return
            target = if (job == null) selected ?: return else job.numberValue("id") ?: return
            if (job == null) driver = fleet.firstOrNull { it.id == target }?.driverUserId ?: return
            requestId = UUID.randomUUID().toString()
            cancelReason = reason.trim()
            pending = action
        }
        if (pending != action) return
        busy = true
        message = null
        scope.launch {
            try {
                val fields = mapOf<String, Any>("expected_revision" to expected)
                val identity = fields + ("request_id" to requestId)
                val unit = identity + mapOf("ambulance_id" to target, "expected_driver_user_id" to driver)
                val response = when (action) {
                    "Replace ambulance" -> api.replaceBeforePickup(auth(), dispatchId, unit)
                    "Assign transfer" -> api.assignPatientTransfer(auth(), dispatchId, unit)
                    "Cancel transfer" -> api.cancelTransfer(auth(), target, fields + ("reason" to cancelReason))
                    "Confirm transfer" -> api.confirmTransfer(auth(), target, identity)
                    else -> return@launch
                }
                if (!valid()) return@launch
                if (response.code() in listOf(400, 401, 403, 404, 409, 422)) {
                    pending = null
                    message = runCatching { requireFleetData(response) }.exceptionOrNull()?.message
                        ?: "Rescue updated elsewhere. Refresh and check its status."
                    return@launch
                }
                val result = requireFleetData(response).asJsonObject
                val id = requireNotNull(result.numberValue("id"))
                val next = when (action) {
                    "Replace ambulance" -> {
                        check(result.numberValue("replaced_dispatch_id") == dispatchId &&
                            result.numberValue("ambulance_id") == target && result.textValue("request_id") == requestId)
                        id
                    }
                    "Confirm transfer" -> {
                        check(id == target && result.textValue("status") == "COMPLETED")
                        requireNotNull(result.numberValue("replacement_dispatch_id"))
                    }
                    "Cancel transfer" -> {
                        check(id == target && result.textValue("status") == "CANCELLED")
                        transfer = null
                        reason = ""
                        message = "Transfer cancelled. Original ambulance remains assigned."
                        null
                    }
                    else -> {
                        check(result.numberValue("original_dispatch_id") == dispatchId &&
                            result.textValue("request_id") == requestId)
                        transfer = result
                        result.numberValue("replacement_dispatch_id")
                    }
                }
                pending = null
                selected = null
                if (next != null) openReplacement(next)
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                if (valid()) message = "Result unconfirmed. Refresh or retry the same request."
            } finally {
                ready = false
                busy = false
                reload++
            }
        }
    }

    if (!valid()) return
    if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
    message?.let { Text(it) }
    val canAct = ready && current && !busy && pending == null
    val job = transfer
    val status = job?.textValue("status")
    if (job != null) {
        Text("Transfer #${job.numberValue("id")} · ${status?.replace('_', ' ')}")
        Text("Ambulance #${job.numberValue("replacement_ambulance_id")} · Driver #${job.numberValue("replacement_driver_user_id")}")
        if (status == "PATIENT_RECEIVED") {
            Text("Driver reports physical receipt. Verify custody with both crews before confirming.")
            Button(enabled = canAct, onClick = { dialog = "Confirm transfer" }) { Text("Confirm transfer") }
        } else if (status in listOf("ASSIGNED", "ACCEPTED", "EN_ROUTE", "ARRIVED")) {
            OutlinedTextField(reason, { reason = it.take(500) }, label = { Text("Reason for cancellation") })
            OutlinedButton(enabled = canAct && reason.isNotBlank(), onClick = { dialog = "Cancel transfer" }) {
                Text("Cancel transfer")
            }
        }
    } else if (ready && pending == null) {
        val action = if (pickedUp) "Assign transfer" else "Replace ambulance"
        Text(if (pickedUp) "Select a crew to meet the original ambulance at its verified GPS position."
            else "Choose an available replacement crew for pickup.")
        if (fleet.isEmpty()) Text("No eligible ambulance with an on-duty driver and fresh GPS.")
        for (unit in fleet) {
            FilterChip(selected = selected == unit.id, onClick = { selected = unit.id },
                enabled = canAct, label = {
                    Text("${unit.registrationNumber} · ${unit.driverName ?: "Driver #${unit.driverUserId}"}")
                })
        }
        Button(enabled = canAct && fleet.any { it.id == selected }, onClick = { dialog = action }) { Text(action) }
    }
    if (!current) Text("Waiting for a current rescue update.")
    pending?.let { action ->
        if (!busy) Button(enabled = current, onClick = { send(action) }) { Text("Retry same request") }
    }
    TextButton(enabled = !busy, onClick = { message = null; reload++ }) { Text("Refresh transfer and fleet") }
    dialog?.let { action ->
        AlertDialog(onDismissRequest = { dialog = null }, title = { Text("$action?") },
            text = { Text(when (action) {
                "Confirm transfer" -> "This transfers custody and starts the replacement rescue."
                "Cancel transfer" -> "Confirm both crews agree the patient is still with the original ambulance."
                else -> "Reserve ${fleet.firstOrNull { it.id == selected }?.registrationNumber} and its assigned driver for rescue #$dispatchId."
            }) },
            confirmButton = { TextButton(enabled = canAct, onClick = { dialog = null; send(action) }) { Text("Confirm") } },
            dismissButton = { TextButton(onClick = { dialog = null }) { Text("Go back") } })
    }
}
