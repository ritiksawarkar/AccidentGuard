package com.accidentguard.ui.location

import com.accidentguard.data.model.Accident
import com.accidentguard.data.model.Hospital
import com.accidentguard.data.service.validCoordinates

internal enum class PinKind { ACTIVE, HISTORY, REGISTERED, FACILITY }

internal data class RecordPin(
    val id: Long, val latitude: Double, val longitude: Double,
    val kind: PinKind, val title: String, val detail: String
)

// The user endpoint returns incidents, not separate hospital alert IDs. Only
// the backend's open incident statuses can produce an active emergency pin.
private fun Accident.openIncident(): Boolean {
    val status = status.orEmpty().trim().lowercase()
    return status == "pending" || status == "emergency_sent" || status == "ambulance_dispatched"
}

internal fun incidentPins(records: List<Accident>, saved: Boolean): List<RecordPin> =
    records.filter { it.id > 0 }.groupBy { it.id }.mapNotNull { (id, versions) ->
        // A duplicate pending row must never reactivate a closed incident.
        val active = versions.all { it.openIncident() }
        val incident = versions.firstOrNull {
            it.openIncident() == active && validCoordinates(it.latitude, it.longitude)
        } ?: return@mapNotNull null
        val title = when {
            !active -> "Accident history"
            saved -> "Last reported emergency"
            else -> "Active emergency"
        }
        val status = incident.status.orEmpty().trim().lowercase().replace('_', ' ')
            .ifBlank { "status unavailable" }
        val time = listOfNotNull(incident.dateStr, incident.timeStr).filter { it.isNotBlank() }
            .joinToString(" · ").ifBlank { "Time unavailable" }
        val impact = incident.impactG?.takeIf { it.isFinite() }?.let { "\nImpact $it G" }.orEmpty()
        RecordPin(id, requireNotNull(incident.latitude), requireNotNull(incident.longitude),
            if (active) PinKind.ACTIVE else PinKind.HISTORY, title,
            "${if (saved) "Saved · " else ""}$status\n$time$impact")
    }

internal fun hospitalPins(records: List<Hospital>, saved: Boolean): List<RecordPin> {
    val registeredIds = mutableSetOf<Long>()
    val facilities = mutableSetOf<Triple<String, Double, Double>>()
    return records.mapNotNull { hospital ->
        if (!validCoordinates(hospital.latitude, hospital.longitude)) return@mapNotNull null
        val lat = requireNotNull(hospital.latitude)
        val lon = requireNotNull(hospital.longitude)
        val source = hospital.source.orEmpty().trim().lowercase()
        val registered = source == "backend"
        val name = hospital.name.orEmpty().ifBlank { "Medical facility" }
        val description = if (registered) {
            if (hospital.id <= 0 || !hospital.isActive || !registeredIds.add(hospital.id)) {
                return@mapNotNull null
            }
            val total = hospital.totalAmbulances
            val available = hospital.availableAmbulances?.takeIf {
                !saved && it >= 0 && (total == null || it <= total)
            }
            val fleet = available?.let { "Reported available ambulances · $it" }
                ?: "Ambulance availability unconfirmed"
            "${if (saved) "Saved · " else ""}AccidentGuard registered hospital\n$fleet"
        } else {
            if (!facilities.add(Triple(name, lat, lon))) return@mapNotNull null
            val label = if (source in setOf("osm", "openstreetmap")) "OpenStreetMap facility" else "Medical facility"
            "$label\nRegistration and dispatch unconfirmed"
        }
        val address = hospital.address.orEmpty().takeIf { it.isNotBlank() }?.let { "\n$it" }.orEmpty()
        RecordPin(hospital.id, lat, lon, if (registered) PinKind.REGISTERED else PinKind.FACILITY,
            name, description + address)
    }
}
