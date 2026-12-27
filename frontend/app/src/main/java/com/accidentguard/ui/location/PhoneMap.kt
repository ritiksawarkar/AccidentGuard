package com.accidentguard.ui.location

import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Point
import android.graphics.drawable.GradientDrawable
import android.graphics.Color as AndroidColor
import android.view.View
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.MyLocation
import androidx.compose.material.icons.rounded.ZoomOutMap
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import com.accidentguard.R
import com.accidentguard.data.service.PhoneStatus
import com.accidentguard.data.service.validCoordinates
import com.accidentguard.ui.components.rememberGestureMapView
import com.accidentguard.ui.theme.LocalUserColors
import com.accidentguard.ui.theme.UserElectricBlue
import com.accidentguard.viewmodel.LiveLocationState
import org.osmdroid.util.BoundingBox
import org.osmdroid.util.GeoPoint
import org.osmdroid.views.CustomZoomButtonsDisplay
import org.osmdroid.views.MapView
import org.osmdroid.views.Projection
import org.osmdroid.views.overlay.Marker
import org.osmdroid.views.overlay.Overlay
import kotlin.math.roundToInt

private const val STREET_ZOOM = 17.0

private fun point(lat: Double?, lon: Double?): GeoPoint? =
    if (validCoordinates(lat, lon)) GeoPoint(requireNotNull(lat), requireNotNull(lon)) else null

private val RecordPin.position get() = GeoPoint(latitude, longitude)

private val RecordPin.icon get() = when (kind) {
    PinKind.ACTIVE -> R.drawable.ic_emergency
    PinKind.HISTORY -> R.drawable.ic_accident
    PinKind.REGISTERED -> R.drawable.ic_hospital
    PinKind.FACILITY -> android.R.drawable.ic_menu_mapmode
}

/** Each dataset owns its markers. Changes to the phone fix never rebuild these layers. */
@Composable
private fun PinLayer(map: MapView, pins: List<RecordPin>) {
    DisposableEffect(map, pins) {
        val markers = pins.map { pin ->
            Marker(map).apply {
                position = pin.position
                title = pin.title
                snippet = pin.detail
                icon = ContextCompat.getDrawable(map.context, pin.icon)
                setAnchor(Marker.ANCHOR_CENTER, Marker.ANCHOR_BOTTOM)
            }
        }
        map.overlays.addAll(0, markers)
        map.invalidate()
        onDispose {
            markers.forEach { if (it.isInfoWindowShown) it.closeInfoWindow() }
            map.overlays.removeAll(markers.toSet())
            map.invalidate()
        }
    }
}

/** Project the reported radius at the fix latitude on every zoom. This layer never handles taps. */
private class AccuracyCircle : Overlay() {
    var center: GeoPoint? = null
    var meters: Float? = null
    private val pixel = Point()
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0x332078F4 }
    private val outline = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0x992078F4.toInt()
        style = Paint.Style.STROKE
        strokeWidth = 2f
    }

    override fun draw(canvas: Canvas, projection: Projection) {
        val fix = center ?: return
        val accuracy = meters?.takeIf { it.isFinite() && it > 0 } ?: return
        val radius = projection.metersToPixels(accuracy, fix.latitude, projection.zoomLevel)
        if (!radius.isFinite() || radius <= 0) return
        projection.toPixels(fix, pixel)
        canvas.drawCircle(pixel.x.toFloat(), pixel.y.toFloat(), radius, fill)
        canvas.drawCircle(pixel.x.toFloat(), pixel.y.toFloat(), radius, outline)
    }
}

@Composable
private fun PhoneMarker(map: MapView, current: GeoPoint, accuracy: Float?, approximate: Boolean) {
    val circle = remember(map) { AccuracyCircle() }
    val phone = remember(map) {
        val density = map.resources.displayMetrics.density
        val diameter = (24 * density).roundToInt()
        Marker(map).apply {
            title = "Your Current Location"
            setAnchor(Marker.ANCHOR_CENTER, Marker.ANCHOR_CENTER)
            icon = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setSize(diameter, diameter)
                setColor(0xFF1464E8.toInt())
                setStroke((3 * density).roundToInt(), AndroidColor.WHITE)
            }
        }
    }
    // Detach instead of just hiding the marker. Hidden OsmDroid overlays can still receive taps.
    DisposableEffect(map) {
        phone.position = current
        map.overlays.add(circle)
        map.overlays.add(phone)
        onDispose {
            if (phone.isInfoWindowShown) phone.closeInfoWindow()
            map.overlays.remove(phone)
            map.overlays.remove(circle)
            circle.center = null
            map.invalidate()
        }
    }
    LaunchedEffect(map, current, accuracy, approximate) {
        phone.snippet = if (approximate) "Approximate phone location" else "Phone location"
        if (phone.position != current) phone.position = current
        circle.center = current
        circle.meters = accuracy
        map.invalidate()
    }
}

private fun MapView.fit(points: List<GeoPoint>) {
    val shortSide = minOf(width, height)
    if (points.isEmpty() || shortSide <= 0) return
    controller.stopAnimation(false)
    if (points.all { it.latitude == points.first().latitude && it.longitude == points.first().longitude }) {
        controller.setZoom(STREET_ZOOM)
        controller.setCenter(points.first())
    } else {
        zoomToBoundingBox(BoundingBox.fromGeoPoints(points), false,
            minOf(shortSide / 4, (68 * resources.displayMetrics.density).roundToInt()), STREET_ZOOM, null)
    }
}

@Composable
internal fun PhoneMap(
    state: LiveLocationState,
    incidents: List<RecordPin>,
    hospitals: List<RecordPin>,
    onStatus: (String?) -> Unit,
    modifier: Modifier = Modifier
) {
    val colors = LocalUserColors.current
    val links = LocalUriHandler.current
    val map = rememberGestureMapView()
    val current = remember(state.latitude, state.longitude) { point(state.latitude, state.longitude) }

    ObserveMapAvailability(map, state.retryId, onStatus)
    val (emergencies, accidents) = remember(incidents) {
        incidents.partition { it.kind == PinKind.ACTIVE }
    }
    PinLayer(map, accidents)
    PinLayer(map, emergencies)
    PinLayer(map, hospitals)
    if (current != null) {
        PhoneMarker(map, current, state.accuracy, state.status == PhoneStatus.APPROXIMATE)
    }

    var size by remember(map) { mutableStateOf(IntSize.Zero) }
    val camera = remember(map) { PhoneCamera() }
    DisposableEffect(map) {
        val listener = View.OnLayoutChangeListener { view, _, _, _, _, _, _, _, _ ->
            size = IntSize(view.width, view.height)
        }
        map.addOnLayoutChangeListener(listener)
        size = IntSize(map.width, map.height)
        onDispose { map.removeOnLayoutChangeListener(listener) }
    }
    val laidOut = size.width > 0 && size.height > 0
    fun follow(recenter: Boolean) {
        val move = camera.follow(map.width, map.height, current != null, map.camera.exploring, recenter)
        if (move == PhoneCamera.Move.NONE || current == null) return
        if (recenter) map.camera.exploring = false
        if (move == PhoneCamera.Move.STREET) {
            map.controller.stopAnimation(false)
            map.controller.setZoom(STREET_ZOOM)
        }
        map.controller.setCenter(current)
    }
    LaunchedEffect(map, current, laidOut) {
        if (laidOut) follow(false)
    }

    Column(modifier) {
        Box(Modifier.weight(1f).fillMaxWidth()) {
            AndroidView(
                factory = {
                    map.zoomController.display.setPositions(true,
                        CustomZoomButtonsDisplay.HorizontalPosition.CENTER,
                        CustomZoomButtonsDisplay.VerticalPosition.TOP)
                    map
                },
                modifier = Modifier.fillMaxSize()
            )
            if (state.isSafetyLoading) {
                LinearProgressIndicator(Modifier.fillMaxWidth(), color = UserElectricBlue)
            }
        }
        // A dedicated strip keeps touch targets out of the map and attribution
        // readable even when the system font is enlarged.
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 4.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Box(
                Modifier.weight(1f).heightIn(min = 48.dp)
                    .clickable(onClickLabel = "Open OpenStreetMap copyright information") {
                        links.openUri("https://www.openstreetmap.org/copyright")
                    }.padding(horizontal = 4.dp),
                contentAlignment = Alignment.CenterStart
            ) {
                Text("© OpenStreetMap contributors", fontSize = 11.sp, lineHeight = 13.sp,
                    color = colors.textPrimary)
            }
            val hasMarkers = current != null || hospitals.isNotEmpty() || accidents.isNotEmpty() || emergencies.isNotEmpty()
            FilledIconButton(
                enabled = laidOut && hasMarkers,
                onClick = {
                    map.camera.exploring = true
                    map.fit(listOfNotNull(current) + (accidents + emergencies + hospitals).map { it.position })
                },
                modifier = Modifier.size(48.dp), shape = CircleShape,
                colors = IconButtonDefaults.filledIconButtonColors(
                    containerColor = colors.cardSurface, contentColor = UserElectricBlue)
            ) { Icon(Icons.Rounded.ZoomOutMap, contentDescription = "Fit All Markers") }
            FilledIconButton(
                enabled = laidOut && current != null,
                onClick = { follow(true) },
                modifier = Modifier.size(48.dp), shape = CircleShape,
                colors = IconButtonDefaults.filledIconButtonColors(containerColor = UserElectricBlue)
            ) { Icon(Icons.Rounded.MyLocation, contentDescription = "Recenter and follow phone") }
        }
    }
}
