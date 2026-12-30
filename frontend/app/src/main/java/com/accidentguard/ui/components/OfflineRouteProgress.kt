package com.accidentguard.ui.components

import kotlin.math.*

internal data class OfflinePoint(val latitude: Double, val longitude: Double)
internal data class OfflineStep(val start: Int, val end: Int, val type: Int, val instruction: String)
internal data class OfflineRouteProgress(val remainingM: Double, val etaSeconds: Double,
    val instruction: String?, val nextTurnM: Double?)

/** Conservative local projection of an unexpired server route, never an arrival check. */
internal object OfflineRouteProjection {
    private fun valid(p: OfflinePoint) = p.latitude.isFinite() && p.longitude.isFinite() &&
        p.latitude in -85.0..85.0 && p.longitude in -180.0..180.0
    private fun lonDelta(a: Double, b: Double) = ((a - b + 540.0) % 360.0) - 180.0
    private fun distance(a: OfflinePoint, b: OfflinePoint): Double {
        val x = Math.toRadians(b.latitude - a.latitude)
        val y = Math.toRadians(lonDelta(b.longitude, a.longitude))
        val z = sin(x / 2).pow(2) + cos(Math.toRadians(a.latitude)) *
            cos(Math.toRadians(b.latitude)) * sin(y / 2).pow(2)
        return 12_742_000.0 * asin(sqrt(z.coerceIn(0.0,1.0)))
    }
    private data class Candidate(val along: Double, val deviation: Double)
    fun estimate(points: List<OfflinePoint>, totalM: Double, duration: Double,
        fix: OfflinePoint, accuracyM: Double, previousPercent: Double?,
        steps: List<OfflineStep>): OfflineRouteProgress? {
        if (points.size !in 2..15000 || points.any { !valid(it) } || !valid(fix) ||
            !totalM.isFinite() || totalM <= 0 || !duration.isFinite() || duration <= 0 ||
            !accuracyM.isFinite() || accuracyM !in 0.01..30.0) return null
        val offsets = DoubleArray(points.size)
        val candidates = ArrayList<Candidate>(points.size - 1)
        val lonScale = 111195.0 * cos(Math.toRadians(fix.latitude))
        for (i in 0 until points.size - 1) {
            val a = points[i]; val b = points[i+1]
            val length = distance(a,b)
            offsets[i+1] = offsets[i] + length
            if (length < 0.01) continue
            val ax = lonDelta(a.longitude,fix.longitude) * lonScale
            // Unwrap segment relative to its start rather than across the date line.
            val bx = ax + lonDelta(b.longitude,a.longitude) * lonScale
            val ay = (a.latitude-fix.latitude)*111195.0
            val by = (b.latitude-fix.latitude)*111195.0
            val dx=bx-ax; val dy=by-ay; val square=dx*dx+dy*dy
            if (square <= 0.0) continue
            val fraction = (-(ax*dx+ay*dy)/square).coerceIn(0.0,1.0)
            candidates.add(Candidate(offsets[i]+fraction*length, hypot(ax+fraction*dx,ay+fraction*dy)))
        }
        val geometryLength = offsets.last()
        if (geometryLength <= 0.0 || totalM / geometryLength !in 0.25..4.0) return null
        val nearest = candidates.minByOrNull { it.deviation } ?: return null
        if (nearest.deviation + accuracyM > 50.0) return null
        val travelled = nearest.along / geometryLength * totalM
        if (previousPercent != null && previousPercent.isFinite() && previousPercent in 0.0..100.0 &&
            travelled < totalM*previousPercent/100.0 - 75.0) return null
        if (candidates.any { abs(it.along-nearest.along) > max(60.0,2*accuracyM) &&
                it.deviation <= nearest.deviation + accuracyM }) return null
        val remaining = (totalM-travelled).coerceIn(0.0,totalM)
        var next: OfflineStep? = null
        var nextDistance: Double? = null
        var last=0
        val validSteps = steps.isNotEmpty() && steps.size <= 2000 && steps.all {
            val ok=it.start==last && it.end in it.start until points.size && it.type in 0..13 &&
                it.instruction.isNotBlank() && it.instruction.length <= 500
            last=it.end; ok
        } && last == points.lastIndex
        if (validSteps) for (step in steps) {
            if (step.type == 11) continue
            val offset=offsets[step.start]/geometryLength*totalM
            if (offset>=travelled-1.0) { next=step; nextDistance=max(0.0,offset-travelled); break }
        }
        return OfflineRouteProgress(remaining,duration*(remaining/totalM),next?.instruction,nextDistance)
    }
}
