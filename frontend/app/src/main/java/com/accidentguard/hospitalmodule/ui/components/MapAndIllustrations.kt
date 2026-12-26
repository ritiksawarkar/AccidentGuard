package com.accidentguard.hospitalmodule.ui.components

import com.accidentguard.ui.components.GestureMapView
import com.accidentguard.ui.components.rememberGestureMapView
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Text
import androidx.compose.ui.Alignment
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.unit.sp
import android.view.View
import com.accidentguard.data.model.RoadPoint
import android.graphics.Color as AndroidColor
import android.graphics.drawable.GradientDrawable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import com.accidentguard.R
import org.osmdroid.util.BoundingBox
import org.osmdroid.util.GeoPoint
import org.osmdroid.views.overlay.Marker
import org.osmdroid.views.overlay.Polyline

@Composable
internal fun HospitalOsmMapView(
    incidentId: String,
    accidentLat: Double?,
    accidentLon: Double?,
    accidentTitle: String,
    accidentSnippet: String,
    hospitalLat: Double?,
    hospitalLon: Double?,
    hospitalTitle: String,
    modifier: Modifier = Modifier,
    road: List<RoadPoint> = emptyList(),
    provider: String? = null,
    fitRevision: Int = 0,
    onMapReady: ((GestureMapView) -> Unit)? = null
) {
    val context = LocalContext.current
    val mapView = rememberGestureMapView()

    val routePoints = remember(road) {
        road.map { GeoPoint(requireNotNull(it.latitude), requireNotNull(it.longitude)) }
    }
    val accidentPoint = remember(accidentLat, accidentLon) {
        if (accidentLat != null && accidentLon != null && RoadPoint(accidentLat, accidentLon).valid)
            GeoPoint(accidentLat, accidentLon) else null
    }
    val hospitalPoint = remember(hospitalLat, hospitalLon) {
        if (hospitalLat != null && hospitalLon != null && RoadPoint(hospitalLat, hospitalLon).valid)
            GeoPoint(hospitalLat, hospitalLon) else null
    }

    DisposableEffect(mapView, incidentId, routePoints, accidentPoint, hospitalPoint) {
        val roadOverlay = if (routePoints.size >= 2 && accidentPoint != null && hospitalPoint != null) {
            Polyline().apply {
                setPoints(routePoints)
                outlinePaint.color = AndroidColor.parseColor("#1976D2")
                outlinePaint.strokeWidth = 11f
            }.also { mapView.overlays.add(0, it) }
        } else null
        mapView.invalidate()
        onDispose {
            roadOverlay?.let { mapView.overlays.remove(it) }
            mapView.invalidate()
        }
    }

    LaunchedEffect(mapView, incidentId, accidentPoint, hospitalPoint, accidentTitle, accidentSnippet, hospitalTitle) {
        mapView.overlays.filterIsInstance<Marker>().forEach {
            it.closeInfoWindow()
            mapView.overlays.remove(it)
        }
        if (hospitalPoint != null) {
            val hospMarker = Marker(mapView).apply {
                position = hospitalPoint
                title = hospitalTitle
                snippet = "Hospital Location"
                setAnchor(Marker.ANCHOR_CENTER, Marker.ANCHOR_BOTTOM)
                val bg = GradientDrawable().apply {
                    shape = GradientDrawable.OVAL
                    setColor(AndroidColor.parseColor("#10243A"))
                    setStroke(4, AndroidColor.WHITE)
                    setSize(52, 52)
                }
                icon = bg
            }
            mapView.overlays.add(hospMarker)
        }

        if (accidentPoint != null) {
            val accidentMarker = Marker(mapView).apply {
                position = accidentPoint
                title = accidentTitle
                snippet = accidentSnippet
                setAnchor(Marker.ANCHOR_CENTER, Marker.ANCHOR_BOTTOM)
                icon = ContextCompat.getDrawable(context, R.drawable.ic_emergency)
                    ?: GradientDrawable().apply {
                        shape = GradientDrawable.OVAL
                        setColor(AndroidColor.parseColor("#EF4444"))
                        setStroke(4, AndroidColor.WHITE)
                        setSize(52, 52)
                    }
            }
            mapView.overlays.add(accidentMarker)
        }

        mapView.invalidate()
        onMapReady?.invoke(mapView)
    }

    // Fit original markers as well as every road vertex, including detours.
    DisposableEffect(mapView, incidentId, routePoints, accidentPoint, hospitalPoint, fitRevision) {
        val bounds = routePoints + listOfNotNull(hospitalPoint, accidentPoint)
        fun fit() {
            val shortest = minOf(mapView.width, mapView.height)
            if (bounds.isEmpty() || shortest <= 0) return
            if (!mapView.camera.shouldFit(incidentId, routePoints.isNotEmpty(), fitRevision)) return
            mapView.controller.stopAnimation(false)
            val box = BoundingBox.fromGeoPoints(bounds)
            if (box.latitudeSpan < 0.0001 && box.longitudeSpan < 0.0001) {
                mapView.controller.setCenter(bounds.first())
                mapView.controller.setZoom(16.0)
            } else {
                mapView.zoomToBoundingBox(box, false, minOf(shortest / 5, 120))
            }
        }
        // Zoom itself requests layout. Remove the listener BEFORE changing the camera.
        val listener = object : View.OnLayoutChangeListener {
            override fun onLayoutChange(
                view: View, left: Int, top: Int, right: Int, bottom: Int,
                oldLeft: Int, oldTop: Int, oldRight: Int, oldBottom: Int
            ) {
                if (view.width <= 0 || view.height <= 0) return
                view.removeOnLayoutChangeListener(this)
                fit()
            }
        }
        if (mapView.width > 0 && mapView.height > 0) fit()
        else mapView.addOnLayoutChangeListener(listener)
        onDispose { mapView.removeOnLayoutChangeListener(listener) }
    }

    val links = LocalUriHandler.current
    Box(modifier.clip(RoundedCornerShape(16.dp))) {
        AndroidView(
            factory = { mapView },
            modifier = Modifier.fillMaxSize()
        )
        Column(
            Modifier.align(Alignment.TopStart).padding(6.dp)
                .background(Color.White.copy(alpha = 0.92f), RoundedCornerShape(6.dp))
                .padding(horizontal = 6.dp, vertical = 3.dp)
        ) {
            if (road.isNotEmpty() && provider == "ors") {
                Text("© openrouteservice.org by HeiGIT", fontSize = 11.sp, color = Color.Black,
                    modifier = Modifier.clickable { links.openUri("https://openrouteservice.org/") })
            }
            Text("© OpenStreetMap contributors", fontSize = 11.sp, color = Color.Black,
                modifier = Modifier.clickable { links.openUri("https://www.openstreetmap.org/copyright") })
        }
    }
}
