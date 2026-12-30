package com.accidentguard.ui.components

import android.graphics.Color as AndroidColor
import android.graphics.drawable.GradientDrawable

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView

import com.google.gson.JsonObject
import com.accidentguard.data.service.NavigationDisplayFix

import org.osmdroid.util.GeoPoint
import org.osmdroid.views.overlay.Marker
import org.osmdroid.views.overlay.Polyline


private fun JsonObject.coordinate(
    key: String
): Double? =

    get(key)
        ?.takeIf { it.isJsonPrimitive }
        ?.asString
        ?.toDoubleOrNull()
        ?.takeIf { it.isFinite() }


private fun JsonObject.child(
    key: String
): JsonObject? =

    get(key)
        ?.takeIf { it.isJsonObject }
        ?.asJsonObject


private fun validPoint(
    latitude: Double?,
    longitude: Double?
): GeoPoint? {

    if (
        latitude == null ||
        longitude == null ||
        latitude !in -90.0..90.0 ||
        longitude !in -180.0..180.0
    ) return null

    return GeoPoint(
        latitude,
        longitude
    )
}


@Composable
internal fun freshRescueFix(snapshot: JsonObject?): Boolean {
    val location = snapshot?.child("location")
    val age = location?.coordinate("age_seconds")
    val stamp = location?.get("captured_at")?.takeIf { it.isJsonPrimitive }?.asString
    var fresh by remember(stamp, age) { mutableStateOf(age != null && age in 0.0..15.0) }
    LaunchedEffect(stamp, age) {
        if (age != null && fresh) {
            kotlinx.coroutines.delay(((15.0 - age) * 1000).toLong().coerceAtLeast(1L))
            fresh = false
        }
    }
    return fresh
}

@Composable
internal fun retainedRescueRoute(snapshot: JsonObject?): JsonObject? {
    val data = snapshot ?: return null

    val route = data.child("route") ?: return null

    if (data.get("route_available")?.asString != "true")
        return null

    val leg = data.get("navigation_leg")?.asString
    val routeLeg = route.get("leg")?.asString

    if (routeLeg != null && leg != routeLeg)
        return null

    val expiry = route.get("expires_at")
        ?.takeIf { it.isJsonPrimitive }?.asString

    val serverMs = data.get("snapshot_ms")
        ?.takeIf { it.isJsonPrimitive }
        ?.asString?.toLongOrNull()

    val expiryMs = runCatching {
        java.time.Instant.parse(expiry).toEpochMilli()
    }.getOrNull()

    if (expiryMs == null || serverMs == null) {
        val fresh = freshRescueFix(data)
        return route.takeIf {
            fresh &&
            data.get("connectivity")?.asString == "ONLINE" &&
            data.child("location")?.get("is_live")?.asString == "true" &&
            data.get("route_status")?.asString == "AVAILABLE"
        }
    }

    var valid by remember(expiryMs, serverMs) {
        mutableStateOf(expiryMs > serverMs)
    }

    LaunchedEffect(expiryMs, serverMs) {
        if (valid) {
            kotlinx.coroutines.delay(
                (expiryMs - serverMs).coerceAtLeast(1L)
            )
            valid = false
        }
    }

    return route.takeIf { valid }
}

@Composable
fun LiveRescueMap(

    snapshot: JsonObject,

    modifier: Modifier = Modifier,
    drivingMode: Boolean = false,
    localDisplayFix: NavigationDisplayFix? = null
) {

    val mapView = rememberGestureMapView()

    val location = snapshot.child("location")

    val fresh = freshRescueFix(snapshot)
    val route = retainedRescueRoute(snapshot)
    val destination = route?.child("destination")

    val rawAmbulancePoint = validPoint(

        location?.coordinate("latitude"),

        location?.coordinate("longitude")
    )

    val destinationPoint = validPoint(

        destination?.coordinate("latitude") ?: route?.coordinate("destination_latitude")
            ?: snapshot.coordinate("transfer_latitude"),

        destination?.coordinate("longitude") ?: route?.coordinate("destination_longitude")
            ?: snapshot.coordinate("transfer_longitude")
    )

    val geometry = route?.child("geometry")

    val road = remember(geometry) {

        val coordinates =
            geometry?.get("coordinates")
                ?.takeIf { it.isJsonArray }
                ?.asJsonArray

        if (
            coordinates == null ||
            coordinates.size() !in 2..15000
        ) {

            emptyList()

        } else {

            val points = coordinates.mapNotNull { element ->

                if (!element.isJsonArray) {

                    null

                } else {

                    val pair = element.asJsonArray

                    if (pair.size() < 2) {

                        null

                    } else {

                        runCatching {

                            validPoint(
                                pair[1].asDouble,
                                pair[0].asDouble
                            )

                        }.getOrNull()
                    }
                }
            }

            if (
                points.size == coordinates.size()
            ) points else emptyList()
        }
    }

    val connectivity =
        snapshot.get("connectivity")
            ?.takeIf { it.isJsonPrimitive }
            ?.asString ?: "UNKNOWN"

    val live =
        fresh && connectivity == "ONLINE" &&
            location?.get("is_live")
                ?.takeIf { it.isJsonPrimitive }
                ?.asString == "true"

    val matched = snapshot.child("navigation_position")
    val goodPosition = live && snapshot.get("display_eta_type")?.takeIf { it.isJsonPrimitive }?.asString == "LIVE_ESTIMATED" && route != null
    val matchedPoint = if (drivingMode && goodPosition)
        validPoint(matched?.coordinate("latitude"), matched?.coordinate("longitude")) else null
    val localPoint = if (drivingMode && matchedPoint == null)
        validPoint(localDisplayFix?.latitude, localDisplayFix?.longitude) else null
    val usingLocal = localPoint != null
    val ambulancePoint = matchedPoint ?: localPoint ?: rawAmbulancePoint
    val markerLabel = when {
        usingLocal -> "${if (localDisplayFix?.qualityStable == true) "Filtered" else "Approximate"} phone GPS · ${localDisplayFix?.rawAccuracyM?.toInt()} m accuracy"
        live && matchedPoint != null -> "Estimated road position"
        live -> "Live ambulance GPS"
        else -> "Last known location"
    }
    val speed = location?.coordinate("speed_mps")?.takeIf { it >= 0 } ?: 0.0
    val heading = location?.coordinate("bearing_deg")?.takeIf { it >= 0 && it < 360 && speed >= 3 && matchedPoint != null }
    val nextTurn = snapshot.child("navigation_instruction")?.coordinate("distance_m")
    val routeAvailable = route != null

    val routeStatus =
        snapshot.get("route_status")
            ?.takeIf { it.isJsonPrimitive }
            ?.asString ?: "UNAVAILABLE"

    val leg =
        snapshot.get("navigation_leg")
            ?.takeIf { it.isJsonPrimitive }
            ?.asString

    val routeVersion =
        route?.get("version")
            ?.takeIf { it.isJsonPrimitive }
            ?.asString

    var initialized by remember(mapView) {

        mutableStateOf(false)
    }

    var follow by remember {

        mutableStateOf(true)
    }

    DisposableEffect(mapView) {
        mapView.onExplore = { follow = false }
        onDispose { mapView.onExplore = null }
    }

    fun markerIcon(
        color: Int
    ) = GradientDrawable().apply {

        shape = GradientDrawable.OVAL

        setColor(color)

        setStroke(
            4,
            AndroidColor.WHITE
        )

        setSize(46, 46)
    }

    DisposableEffect(
        mapView,
        road,
        routeAvailable,
        drivingMode,
        goodPosition,
        matched,
        ambulancePoint
    ) {

        val segment = matched?.coordinate("segment_index")?.toInt()
        val split = drivingMode && goodPosition && segment != null &&
            segment in 0 until (road.size - 1) && matchedPoint != null
        val overlays = mutableListOf<Polyline>()
        if (
            routeAvailable &&
            road.size >= 2
        ) {

            Polyline().apply {

                setPoints(road)

                outlinePaint.color =
                    AndroidColor.parseColor(if (split) "#94A3B8" else "#1976D2")

                outlinePaint.strokeWidth =
                    10f

            }.also {

                mapView.overlays.add(0, it)
                overlays.add(it)
            }

        }
        if (split && segment != null && ambulancePoint != null) {
            Polyline().apply {
                setPoints(listOf(ambulancePoint) + road.drop(segment + 1))
                outlinePaint.color = AndroidColor.parseColor("#1976D2")
                outlinePaint.strokeWidth = 10f
            }.also { mapView.overlays.add(1, it); overlays.add(it) }
        }

        mapView.invalidate()

        onDispose {
            overlays.forEach { mapView.overlays.remove(it) }

            mapView.invalidate()
        }
    }

    DisposableEffect(
        mapView,
        ambulancePoint,
        destinationPoint,
        live,
        leg,
        heading,
        drivingMode,
        markerLabel
    ) {

        val markers = mutableListOf<Marker>()

        ambulancePoint?.let { point ->

            Marker(mapView).apply {

                position = point

                title = markerLabel

                icon = if (drivingMode && heading != null) {
                    val bitmap = android.graphics.Bitmap.createBitmap(64, 64, android.graphics.Bitmap.Config.ARGB_8888)
                    val canvas = android.graphics.Canvas(bitmap)
                    val paint = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG)
                    val arrow = android.graphics.Path().apply {
                        moveTo(32f, 4f); lineTo(56f, 57f); lineTo(32f, 45f); lineTo(8f, 57f); close()
                    }
                    paint.color = AndroidColor.parseColor("#1976D2")
                    canvas.drawPath(arrow, paint)
                    paint.style = android.graphics.Paint.Style.STROKE
                    paint.strokeWidth = 4f
                    paint.color = AndroidColor.WHITE
                    canvas.drawPath(arrow, paint)
                    android.graphics.drawable.BitmapDrawable(mapView.resources, bitmap)
                } else markerIcon(if (usingLocal) AndroidColor.parseColor("#D97706") else if (live) AndroidColor.parseColor("#1976D2") else AndroidColor.GRAY)
                if (drivingMode && heading != null) rotation = heading.toFloat()

                setAnchor(
                    Marker.ANCHOR_CENTER,
                    Marker.ANCHOR_CENTER
                )

            }.also {

                mapView.overlays.add(it)

                markers.add(it)
            }
        }

        destinationPoint?.let { point ->

            Marker(mapView).apply {

                position = point

                title = when (leg) {
                    "TO_HOSPITAL" -> "Receiving hospital"
                    "TO_TRANSFER" -> "Patient transfer point"
                    else -> "Patient location"
                }

                icon = markerIcon(
                    AndroidColor.parseColor("#DC2626")
                )

                setAnchor(
                    Marker.ANCHOR_CENTER,
                    Marker.ANCHOR_CENTER
                )

            }.also {

                mapView.overlays.add(it)

                markers.add(it)
            }
        }

        mapView.invalidate()

        onDispose {

            markers.forEach {

                it.closeInfoWindow()

                mapView.overlays.remove(it)
            }

            mapView.invalidate()
        }
    }

    LaunchedEffect(ambulancePoint, destinationPoint, follow, routeVersion, heading, speed, nextTurn, drivingMode) {
        val center = ambulancePoint ?: destinationPoint
        if (center != null && follow && !mapView.camera.exploring) {
            if (!initialized) {
                mapView.controller.setZoom(17.0)
                mapView.controller.setCenter(center)
                initialized = true
            } else {
                mapView.controller.animateTo(center)
            }
            if (drivingMode && matchedPoint != null) {
                val zoom = when {
                    nextTurn != null && nextTurn in 0.0..150.0 && speed < 18 -> 19.0
                    speed >= 22 -> 15.5
                    speed >= 10 -> 17.0
                    speed >= 3 -> 18.0
                    else -> 17.0
                }
                if (kotlin.math.abs(mapView.zoomLevelDouble - zoom) >= 0.5)
                    mapView.controller.setZoom(zoom)
                if (heading != null) mapView.setMapOrientation(-heading.toFloat())
            }
        }
    }

    val links = LocalUriHandler.current

    Box(
        modifier.clip(
            RoundedCornerShape(18.dp)
        )
    ) {

        AndroidView(

            factory = { mapView },

            modifier = Modifier.fillMaxSize()
        )

        Column(

            Modifier
                .align(Alignment.TopStart)
                .padding(8.dp)
                .background(
                    Color.White.copy(alpha = 0.94f),
                    RoundedCornerShape(8.dp)
                )
                .padding(8.dp)
        ) {

            Text(

                when {

                    ambulancePoint == null ->
                        "Ambulance GPS unavailable"

                    else -> markerLabel
                },

                color = Color.Black,

                fontSize = 12.sp
            )

            Text(

                if (
                    routeAvailable &&
                    road.isNotEmpty()
                ) {

                    if (live && routeStatus == "AVAILABLE") "Server road route"
                    else if (usingLocal) "Cached route · phone GPS estimate only"
                    else "Planned route - GPS uncertain"

                } else {

                    if (!live) "Waiting for current GPS" else "Route · $routeStatus"
                },

                color = Color.Black,

                fontSize = 11.sp
            )
        }

        OutlinedButton(

            modifier = Modifier
                .align(Alignment.BottomEnd)
                .padding(10.dp),

            onClick = {

                follow = !follow
                mapView.camera.exploring = !follow
                if (!follow) mapView.setMapOrientation(0f)
            }
        ) {

            Text(
                if (follow)
                    "Free map"
                else
                    "Follow ambulance"
            )
        }

        Column(

            Modifier
                .align(Alignment.BottomStart)
                .padding(6.dp)
                .background(
                    Color.White.copy(alpha = 0.92f)
                )
                .padding(4.dp)
        ) {

            if (
                routeAvailable &&
                road.isNotEmpty()
            ) {

                Text(

                    "© openrouteservice.org by HeiGIT",

                    color = Color.Black,

                    fontSize = 10.sp,

                    modifier = Modifier.clickable {

                        links.openUri(
                            "https://openrouteservice.org/"
                        )
                    }
                )
            }

            Text(

                "© OpenStreetMap contributors",

                color = Color.Black,

                fontSize = 10.sp,

                modifier = Modifier.clickable {

                    links.openUri(
                        "https://www.openstreetmap.org/copyright"
                    )
                }
            )
        }
    }
}
