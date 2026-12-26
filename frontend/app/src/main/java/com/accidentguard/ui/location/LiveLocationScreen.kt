package com.accidentguard.ui.location

import com.accidentguard.ui.components.rememberGestureMapView
import android.content.Intent
import android.provider.Settings
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import androidx.navigation.NavController
import com.accidentguard.R
import com.accidentguard.ui.components.MonitoringStatusIndicator
import com.accidentguard.ui.components.UserBottomNavigation
import com.accidentguard.ui.components.UserTopBar
import com.accidentguard.ui.navigation.Screen
import com.accidentguard.ui.theme.*
import com.accidentguard.viewmodel.LocationViewModel
import org.osmdroid.util.BoundingBox
import org.osmdroid.util.GeoPoint
import org.osmdroid.views.overlay.Marker
import java.util.Locale

@Composable
fun LiveLocationScreen(
    navController: NavController,
    viewModel: LocationViewModel
) {
    val colors = LocalUserColors.current
    val context = LocalContext.current
    val state by viewModel.uiState.collectAsState()
    val mapView = rememberGestureMapView()

    val hasGpsReady = state.isGpsEnabled && state.hasPermission && state.latitude != null && state.longitude != null
    val currentLatitude = state.latitude
    val currentLongitude = state.longitude
    val currentGeoPoint = if (currentLatitude != null && currentLongitude != null) {
        GeoPoint(currentLatitude, currentLongitude)
    } else null

    fun fitAllMarkers() {
        val points = mutableListOf<GeoPoint>()
        currentGeoPoint?.let(points::add)
        state.accidents.forEach { accident ->
            if (accident.latitude != null && accident.longitude != null) points.add(GeoPoint(accident.latitude, accident.longitude))
        }
        state.hospitals.forEach { hospital ->
            if (hospital.latitude != null && hospital.longitude != null) points.add(GeoPoint(hospital.latitude, hospital.longitude))
        }
        state.emergencyAlerts.forEach { alert ->
            if (alert.latitude != null && alert.longitude != null) points.add(GeoPoint(alert.latitude, alert.longitude))
        }

        if (points.size > 1) {
            val box = BoundingBox.fromGeoPoints(points)
            mapView.zoomToBoundingBox(box, true, 140)
        } else if (points.isNotEmpty()) {
            mapView.controller.animateTo(points.first())
            mapView.controller.setZoom(16.5)
        }
    }

    var initialFitPerformed by remember { mutableStateOf(false) }
    LaunchedEffect(state.accidents, state.hospitals) {
        if (!mapView.camera.exploring && !initialFitPerformed && (state.accidents.isNotEmpty() || state.hospitals.isNotEmpty())) {
            fitAllMarkers()
            initialFitPerformed = true
        }
    }

    LaunchedEffect(state.latitude, state.longitude) {
        if (!mapView.camera.exploring && state.isTrackingActive && !state.isLoading && currentGeoPoint != null) {
            mapView.controller.animateTo(currentGeoPoint)
        }
    }

    Scaffold(
        topBar = {
            UserTopBar(
                title = "Live GPS Location",
                subtitle = "${state.hospitals.size} nearby hospitals · ${state.emergencyAlerts.size} active alerts",
                onBackClick = {
                    if (!navController.popBackStack()) {
                        navController.navigate(Screen.Dashboard.route)
                    }
                },
                actions = {
                    IconButton(onClick = { viewModel.fetchSafetyData(true) }) {
                        Icon(
                            imageVector = Icons.Rounded.Refresh,
                            contentDescription = "Refresh Map Data",
                            tint = Color.White
                        )
                    }
                }
            )
        },
        bottomBar = { UserBottomNavigation(navController = navController) },
        containerColor = colors.background
    ) { padding ->
        Box(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
        ) {
            AndroidView(
                factory = {
                    mapView.apply {
                        controller.setZoom(15.0)
                        currentGeoPoint?.let(controller::setCenter)
                    }
                },
                update = { view ->
                    view.overlays.clear()

                    currentGeoPoint?.let { userPoint ->
                        val userMarker = Marker(view).apply {
                            position = userPoint
                            setAnchor(Marker.ANCHOR_CENTER, Marker.ANCHOR_BOTTOM)
                            title = "Your Vehicle Location"
                            snippet = if (hasGpsReady) "Phone GPS" else "Device GPS"
                            icon = ContextCompat.getDrawable(context, R.drawable.ic_user_location)
                        }
                        view.overlays.add(userMarker)
                    }

                    state.accidents.forEach { accident ->
                        val latitude = accident.latitude ?: return@forEach
                        val longitude = accident.longitude ?: return@forEach
                        val accidentMarker = Marker(view).apply {
                            position = GeoPoint(latitude, longitude)
                            setAnchor(Marker.ANCHOR_CENTER, Marker.ANCHOR_BOTTOM)
                            title = "Accident Reported"
                            snippet = "Impact: ${accident.impactG?.let { "$it G" } ?: "Unavailable"} at ${accident.timeStr}"
                            icon = ContextCompat.getDrawable(context, R.drawable.ic_accident)
                        }
                        view.overlays.add(accidentMarker)
                    }

                    state.emergencyAlerts.forEach { alert ->
                        val latitude = alert.latitude ?: return@forEach
                        val longitude = alert.longitude ?: return@forEach
                        val alertMarker = Marker(view).apply {
                            position = GeoPoint(latitude, longitude)
                            setAnchor(Marker.ANCHOR_CENTER, Marker.ANCHOR_BOTTOM)
                            title = "EMERGENCY: ${alert.status}"
                            snippet = "${alert.victim.userName ?: "Victim unavailable"} (${alert.damageSeverity})"
                            icon = ContextCompat.getDrawable(context, R.drawable.ic_emergency)
                        }
                        view.overlays.add(alertMarker)
                    }

                    state.hospitals.forEach { hospital ->
                        val latitude = hospital.latitude ?: return@forEach
                        val longitude = hospital.longitude ?: return@forEach
                        val hospMarker = Marker(view).apply {
                            position = GeoPoint(latitude, longitude)
                            setAnchor(Marker.ANCHOR_CENTER, Marker.ANCHOR_BOTTOM)
                            title = hospital.name
                            snippet = "${hospital.address}\nAmbulances: ${hospital.availableAmbulances ?: "Unavailable"}/${hospital.totalAmbulances ?: "Unavailable"}"
                            icon = ContextCompat.getDrawable(context, R.drawable.ic_hospital)
                        }
                        view.overlays.add(hospMarker)
                    }

                    view.invalidate()
                },
                modifier = Modifier.fillMaxSize()
            )

            // Top Map Status Pills + GPS Unavailable Banner
            Column(
                modifier = Modifier
                    .align(Alignment.TopCenter)
                    .fillMaxWidth()
                    .padding(14.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                if (state.isSafetyLoading) {
                    LinearProgressIndicator(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(999.dp)),
                        color = UserElectricBlue
                    )
                }

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Surface(
                        shape = RoundedCornerShape(999.dp),
                        color = colors.cardSurface.copy(alpha = 0.95f),
                        border = BorderStroke(1.dp, colors.cardBorder),
                        shadowElevation = 3.dp
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            MonitoringStatusIndicator(
                                label = if (hasGpsReady) state.gpsStatus.uppercase() else "GPS UNAVAILABLE",
                                color = if (hasGpsReady) UserSafeGreen else UserWarningOrange,
                                isLivePulse = hasGpsReady && state.isTrackingActive
                            )
                        }
                    }

                    Surface(
                        shape = RoundedCornerShape(999.dp),
                        color = colors.cardSurface.copy(alpha = 0.95f),
                        border = BorderStroke(1.dp, colors.cardBorder),
                        shadowElevation = 3.dp
                    ) {
                        Text(
                            text = "${state.hospitals.size} Hospitals",
                            color = colors.textPrimary,
                            fontSize = 11.sp,
                            fontWeight = FontWeight.Bold,
                            modifier = Modifier.padding(horizontal = 12.dp, vertical = 7.dp)
                        )
                    }
                }

                if (!hasGpsReady) {
                    Card(
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(16.dp),
                        colors = CardDefaults.cardColors(containerColor = colors.cardSurface.copy(alpha = 0.96f)),
                        border = BorderStroke(1.dp, UserWarningOrange)
                    ) {
                        Row(
                            modifier = Modifier.padding(12.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Icon(
                                imageVector = Icons.Rounded.GpsOff,
                                contentDescription = null,
                                tint = UserWarningOrange
                            )
                            Spacer(modifier = Modifier.width(10.dp))
                            Column(modifier = Modifier.weight(1f)) {
                                Text(
                                    text = if (!state.hasPermission) "Location Permission Needed" else "GPS Disabled",
                                    color = colors.textPrimary,
                                    fontSize = 13.sp,
                                    fontWeight = FontWeight.Bold
                                )
                                Text(
                                    text = "Enable GPS to broadcast live coordinates.",
                                    color = colors.textSecondary,
                                    fontSize = 11.sp
                                )
                            }
                            TextButton(
                                onClick = {
                                    if (!state.hasPermission) {
                                        navController.navigate(Screen.PermissionRequired.route)
                                    } else {
                                        context.startActivity(Intent(Settings.ACTION_LOCATION_SOURCE_SETTINGS))
                                    }
                                }
                            ) {
                                Text("Enable", color = UserElectricBlue, fontWeight = FontWeight.Bold)
                            }
                        }
                    }
                }

                state.safetyErrorMessage?.let { errMsg ->
                    Surface(
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(12.dp),
                        color = colors.dangerSoftBg,
                        border = BorderStroke(1.dp, UserDangerRed.copy(alpha = 0.45f))
                    ) {
                        Text(
                            text = errMsg,
                            color = UserDangerRed,
                            fontSize = 12.sp,
                            modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp)
                        )
                    }
                }
            }

            // Bottom Floating Telemetry Card + Map Controls
            Column(
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .fillMaxWidth()
                    .padding(14.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.End,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    SmallFloatingActionButton(
                        onClick = {
                            mapView.camera.exploring = true
                            fitAllMarkers()
                        },
                        containerColor = colors.cardSurface,
                        contentColor = UserElectricBlue,
                        shape = CircleShape
                    ) {
                        Icon(Icons.Rounded.ZoomOutMap, contentDescription = "Fit All Markers")
                    }
                    Spacer(modifier = Modifier.width(8.dp))
                    FloatingActionButton(
                        onClick = {
                            currentGeoPoint?.let {
                                mapView.camera.exploring = false
                                mapView.controller.stopAnimation(false)
                                mapView.controller.setZoom(17.0)
                                mapView.controller.setCenter(it)
                            }
                        },
                        containerColor = UserElectricBlue,
                        contentColor = Color.White,
                        shape = CircleShape
                    ) {
                        Icon(Icons.Rounded.MyLocation, contentDescription = "Recenter")
                    }
                }

                Card(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(20.dp),
                    colors = CardDefaults.cardColors(containerColor = colors.cardSurface),
                    border = BorderStroke(1.dp, colors.cardBorder),
                    elevation = CardDefaults.cardElevation(defaultElevation = 6.dp)
                ) {
                    Column(modifier = Modifier.padding(16.dp)) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Column {
                                Text(
                                    text = "LATITUDE / LONGITUDE",
                                    color = colors.textMuted,
                                    fontSize = 10.sp,
                                    fontWeight = FontWeight.Bold,
                                    letterSpacing = 0.6.sp
                                )
                                Text(
                                    text = if (state.latitude != null && state.longitude != null) {
                                        String.format(Locale.US, "%.5f°, %.5f°", state.latitude, state.longitude)
                                    } else {
                                        "Unavailable"
                                    },
                                    color = colors.textPrimary,
                                    fontSize = 15.sp,
                                    fontWeight = FontWeight.Bold
                                )
                            }

                            Column(horizontalAlignment = Alignment.End) {
                                Text(
                                    text = "ACCURACY",
                                    color = colors.textMuted,
                                    fontSize = 10.sp,
                                    fontWeight = FontWeight.Bold
                                )
                                Text(
                                    text = state.accuracy?.let { "${it.toInt()} m" } ?: "Unavailable",
                                    color = UserTeal,
                                    fontSize = 15.sp,
                                    fontWeight = FontWeight.ExtraBold
                                )
                            }
                        }

                        Spacer(modifier = Modifier.height(10.dp))
                        HorizontalDivider(color = colors.divider)
                        Spacer(modifier = Modifier.height(10.dp))

                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Icon(
                                    imageVector = Icons.Rounded.Schedule,
                                    contentDescription = null,
                                    tint = colors.textSecondary,
                                    modifier = Modifier.size(15.dp)
                                )
                                Spacer(modifier = Modifier.width(5.dp))
                                Text(
                                    text = "Updated: ${state.lastUpdatedText}",
                                    color = colors.textSecondary,
                                    fontSize = 12.sp
                                )
                            }

                            Button(
                                onClick = {
                                    if (state.isTrackingActive) viewModel.stopTracking() else {
                                        mapView.camera.exploring = false
                                        viewModel.startTracking()
                                    }
                                },
                                shape = RoundedCornerShape(10.dp),
                                colors = ButtonDefaults.buttonColors(
                                    containerColor = if (state.isTrackingActive) UserDangerRed else UserSafeGreen
                                ),
                                contentPadding = PaddingValues(horizontal = 14.dp, vertical = 6.dp),
                                modifier = Modifier.height(34.dp)
                            ) {
                                Text(
                                    text = if (state.isTrackingActive) "Pause Tracking" else "Start Tracking",
                                    color = Color.White,
                                    fontSize = 12.sp,
                                    fontWeight = FontWeight.Bold
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}
