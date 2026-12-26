package com.accidentguard.ui.components

/** One initial marker fit and one first road fit per incident. Loading/expiry never rearm them. */
internal class MapCameraPolicy {
    private var incident: String? = null
    private var revision = 0
    private var fitted = false
    private var fittedRoad = false
    var exploring = false

    fun shouldFit(id: String, hasRoad: Boolean, fitRevision: Int): Boolean {
        if (incident != id) {
            incident = id
            fitted = false
            fittedRoad = false
            exploring = false
            revision = fitRevision
        }
        val requested = revision != fitRevision
        revision = fitRevision
        if (!requested && (exploring || (fitted && (!hasRoad || fittedRoad)))) return false
        fitted = true
        fittedRoad = fittedRoad || hasRoad
        return true
    }
}
