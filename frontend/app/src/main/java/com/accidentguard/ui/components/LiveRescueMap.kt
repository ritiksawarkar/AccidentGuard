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
fun LiveRescueMap(

    snapshot: JsonObject,

    modifier: Modifier = Modifier
) {

    val mapView = rememberGestureMapView()

    val location = snapshot.child("location")

    val fresh = freshRescueFix(snapshot)
    val route = snapshot.child("route")?.takeIf {
        fresh && snapshot.get("route_status")?.asString == "AVAILABLE" &&
            snapshot.get("route_available")?.asBoolean == true
    }
    val destination = route?.child("destination")

    val ambulancePoint = validPoint(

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

    val routeAvailable = route != null && live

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
        routeAvailable
    ) {

        val overlay = if (
            routeAvailable &&
            road.size >= 2
        ) {

            Polyline().apply {

                setPoints(road)

                outlinePaint.color =
                    AndroidColor.parseColor("#1976D2")

                outlinePaint.strokeWidth =
                    10f

            }.also {

                mapView.overlays.add(0, it)
            }

        } else null

        mapView.invalidate()

        onDispose {

            overlay?.let {

                mapView.overlays.remove(it)
            }

            mapView.invalidate()
        }
    }

    DisposableEffect(
        mapView,
        ambulancePoint,
        destinationPoint,
        live,
        leg
    ) {

        val markers = mutableListOf<Marker>()

        ambulancePoint?.let { point ->

            Marker(mapView).apply {

                position = point

                title = if (live)
                    "Ambulance live location"
                else
                    "Ambulance last known location"

                icon = markerIcon(

                    if (live)
                        AndroidColor.parseColor("#1976D2")
                    else
                        AndroidColor.GRAY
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

    LaunchedEffect(
        ambulancePoint,
        follow,
        routeVersion
    ) {

        val center =
            ambulancePoint ?: destinationPoint

        if (center != null && follow) {

            if (!initialized) {

                mapView.controller.setZoom(17.0)

                initialized = true
            }

            mapView.controller.setCenter(center)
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

                    live ->
                        "Live ambulance GPS"

                    else ->
                        "Last known location"
                },

                color = Color.Black,

                fontSize = 12.sp
            )

            Text(

                if (
                    routeAvailable &&
                    road.isNotEmpty()
                ) {

                    "Server road route"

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
