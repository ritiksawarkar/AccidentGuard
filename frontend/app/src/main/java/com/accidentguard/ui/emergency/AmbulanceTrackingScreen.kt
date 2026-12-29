package com.accidentguard.ui.emergency

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.navigation.NavController
import androidx.lifecycle.viewmodel.compose.viewModel
import com.accidentguard.R
import com.accidentguard.ui.components.BottomNavigationBar
import com.accidentguard.ui.components.UserTopBar
import com.accidentguard.ui.navigation.Screen
import com.accidentguard.ui.theme.*
import com.accidentguard.viewmodel.UserEmergencySyncViewModel
import com.accidentguard.data.model.RoadPoint
import com.accidentguard.data.model.RouteQuery
import com.accidentguard.ui.components.rememberPlannedRoute
import com.accidentguard.hospitalmodule.ui.components.HospitalOsmMapView
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun LegacyPlannedAmbulanceTrackingScreen(
    navController: NavController,
    accidentId: String = ""
) {
    val syncViewModel: UserEmergencySyncViewModel = viewModel()
    val syncedList by syncViewModel.syncedEmergencies.collectAsState()
    val live = syncedList.find { it.emergencyId == accidentId }
    if (live == null) {
        androidx.compose.foundation.layout.Column {
            Text("Requested emergency unavailable")
            TextButton(onClick = { navController.popBackStack() }) { Text("Back") }
        }
        return
    }

    val query = RouteQuery(
        live.backendAccidentId, live.hospitalId, false,
        RoadPoint(live.hospitalLat, live.hospitalLon), RoadPoint(live.latitude, live.longitude),
        live.hospitalStatus == "DISPATCHED", profile = live.routeProfile
    )
    val route = rememberPlannedRoute(query)
    var fitRevision by remember(accidentId) { mutableIntStateOf(0) }

    Scaffold(
        topBar = {
            UserTopBar(
                title = "Ambulance Tracking",
                onBackClick = {
                    if (!navController.popBackStack()) {
                        navController.navigate(Screen.Dashboard.route)
                    }
                }
            )
        },
        bottomBar = { BottomNavigationBar(navController = navController) },
        containerColor = CanvasBackground
    ) { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
        ) {
            // Horizontal Phase Stepper: Dispatched -> En Route -> Arrived -> Admitted
            val st = live.hospitalStatus.uppercase()
            val isDispatched = st in setOf("DISPATCHED", "ON_THE_WAY", "ARRIVED_AT_SCENE", "ARRIVED_AT_HOSPITAL", "ADMITTED", "COMPLETED")
            val isEnRouteDone = st in setOf("ARRIVED_AT_SCENE", "ARRIVED_AT_HOSPITAL", "ADMITTED", "COMPLETED")
            val isArrived = st in setOf("ARRIVED_AT_SCENE", "ARRIVED_AT_HOSPITAL", "ADMITTED", "COMPLETED")
            val isAdmitted = st in setOf("ADMITTED", "COMPLETED")

            Surface(
                color = Color.White,
                shadowElevation = 2.dp,
                modifier = Modifier.fillMaxWidth()
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 14.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    PhaseChip("Dispatched", isDone = isDispatched, isActive = st == "DISPATCHED")
                    Box(modifier = Modifier.width(20.dp).height(2.dp).background(if (isDispatched) ActiveGreen else Color(0xFFE5E7EB)))
                    PhaseChip("En route", isDone = false, isActive = st == "ON_THE_WAY")
                    Box(modifier = Modifier.width(20.dp).height(2.dp).background(if (isArrived) ActiveGreen else Color(0xFFE5E7EB)))
                    PhaseChip("Arrived", isDone = isArrived && !isAdmitted, isActive = st == "ARRIVED_AT_SCENE" || st == "ARRIVED_AT_HOSPITAL")
                    Box(modifier = Modifier.width(20.dp).height(2.dp).background(if (isAdmitted) ActiveGreen else Color(0xFFE5E7EB)))
                    PhaseChip("Admitted", isDone = isAdmitted, isActive = isAdmitted)
                }
            }

            // Embedded Map View (Preserved Osmdroid map engine)
            Box(
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp, vertical = 12.dp)
                    .clip(RoundedCornerShape(20.dp))
                    .border(1.dp, BorderGrey, RoundedCornerShape(20.dp))
            ) {
                if (query.source.valid || query.destination.valid) {
                    HospitalOsmMapView(
                        incidentId = accidentId,
                        accidentLat = live.latitude, accidentLon = live.longitude,
                        accidentTitle = "Incident $accidentId", accidentSnippet = "Recorded location",
                        hospitalLat = live.hospitalLat, hospitalLon = live.hospitalLon,
                        hospitalTitle = live.hospitalName ?: "Assigned hospital",
                        road = route.state.points, provider = route.state.provider, fitRevision = fitRevision, modifier = Modifier.fillMaxSize()
                    )
                } else {
                    Text(
                        text = "Location coordinates unavailable",
                        modifier = Modifier.align(Alignment.Center).background(Color.White.copy(alpha = 0.9f)).padding(12.dp),
                        color = TextSecondary
                    )
                }

                // Floating Re-center GPS button
                FloatingActionButton(
                    onClick = { fitRevision++ },
                    modifier = Modifier
                        .align(Alignment.BottomEnd)
                        .padding(16.dp)
                        .size(46.dp),
                    shape = CircleShape,
                    containerColor = Color.White,
                    contentColor = BrandPurplePrimary
                ) {
                    Icon(Icons.Default.ZoomOutMap, contentDescription = "Fit planned route")
                }
            }

            // Assignment details and planned road metrics
            Card(
                shape = RoundedCornerShape(topStart = 24.dp, topEnd = 24.dp),
                colors = CardDefaults.cardColors(containerColor = Color.White),
                elevation = CardDefaults.cardElevation(defaultElevation = 8.dp),
                modifier = Modifier.fillMaxWidth()
            ) {
                Column(modifier = Modifier.heightIn(max = 310.dp).verticalScroll(rememberScrollState()).padding(16.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Surface(
                            shape = CircleShape,
                            color = BrandPurpleLight,
                            modifier = Modifier.size(50.dp)
                        ) {
                            Box(contentAlignment = Alignment.Center) {
                                Icon(
                                    imageVector = Icons.Default.DirectionsCar,
                                    contentDescription = null,
                                    tint = BrandPurplePrimary,
                                    modifier = Modifier.size(28.dp)
                                )
                            }
                        }

                        Spacer(modifier = Modifier.width(14.dp))

                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = "Ambulance ${live.ambulanceNumber ?: "Unavailable"}",
                                fontSize = 16.sp,
                                fontWeight = FontWeight.Bold,
                                color = TextPrimary
                            )
                            Spacer(modifier = Modifier.height(2.dp))
                            Text(
                                text = "Driver: ${live.driverName ?: "Unavailable"}",
                                fontSize = 13.sp,
                                color = TextSecondary
                            )
                        }
                    }

                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Text("Planned route · Hospital to incident", fontWeight = FontWeight.SemiBold, fontSize = 13.sp)
                            Text(route.state.freshness, fontSize = 12.sp, color = TextSecondary)
                        }
                        IconButton(onClick = route.refresh) {
                            Icon(Icons.Default.Refresh, contentDescription = "Refresh route", tint = BrandPurplePrimary)
                        }
                    }
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(12.dp)
                    ) {
                        Surface(
                            modifier = Modifier.weight(1f),
                            shape = RoundedCornerShape(12.dp),
                            color = BrandPurpleLight
                        ) {
                            Row(
                                modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp),
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Icon(
                                    imageVector = Icons.Default.Schedule,
                                    contentDescription = null,
                                    tint = BrandPurplePrimary,
                                    modifier = Modifier.size(18.dp)
                                )
                                Spacer(modifier = Modifier.width(8.dp))
                                Column {
                                    Text("Est. travel time", fontSize = 10.sp, color = TextMuted)
                                    Text(route.state.duration, fontSize = 14.sp, fontWeight = FontWeight.Bold, color = BrandPurpleDark)
                                }
                            }
                        }

                        Surface(
                            modifier = Modifier.weight(1f),
                            shape = RoundedCornerShape(12.dp),
                            color = BrandPurpleLight
                        ) {
                            Row(
                                modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp),
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Icon(
                                    imageVector = Icons.Default.NearMe,
                                    contentDescription = null,
                                    tint = BrandPurplePrimary,
                                    modifier = Modifier.size(18.dp)
                                )
                                Spacer(modifier = Modifier.width(8.dp))
                                Column {
                                    Text("Road distance", fontSize = 10.sp, color = TextMuted)
                                    Text(route.state.distance, fontSize = 14.sp, fontWeight = FontWeight.Bold, color = BrandPurpleDark)
                                }
                            }
                        }
                    }

                    Spacer(modifier = Modifier.height(16.dp))

                    Text("Ambulance live location and arrival time unavailable", fontSize = 12.sp, color = TextSecondary)
                    Spacer(Modifier.height(6.dp))
                    OutlinedButton(
                        onClick = {
                            navController.navigate(Screen.LiveLocation.route)
                        },
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(50.dp),
                        shape = RoundedCornerShape(14.dp),
                        colors = ButtonDefaults.outlinedButtonColors(contentColor = BrandPurplePrimary),
                        border = androidx.compose.foundation.BorderStroke(1.5.dp, BrandPurplePrimary)
                    ) {
                        Icon(
                            imageVector = Icons.Default.Navigation,
                            contentDescription = null,
                            tint = BrandPurplePrimary,
                            modifier = Modifier.size(18.dp)
                        )
                        Spacer(modifier = Modifier.width(8.dp))
                        Text(
                            text = "View phone GPS",
                            fontSize = 15.sp,
                            fontWeight = FontWeight.Bold
                        )
                    }
                }
            }
        }
    }
}

@Composable
fun PhaseChip(label: String, isDone: Boolean, isActive: Boolean) {
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Box(
            modifier = Modifier
                .size(24.dp)
                .clip(CircleShape)
                .background(
                    when {
                        isDone -> ActiveGreen
                        isActive -> BrandPurplePrimary
                        else -> Color(0xFFE5E7EB)
                    }
                ),
            contentAlignment = Alignment.Center
        ) {
            if (isDone) {
                Icon(
                    imageVector = Icons.Default.Check,
                    contentDescription = null,
                    tint = Color.White,
                    modifier = Modifier.size(14.dp)
                )
            } else if (isActive) {
                Box(
                    modifier = Modifier
                        .size(8.dp)
                        .clip(CircleShape)
                        .background(Color.White)
                )
            }
        }
        Spacer(modifier = Modifier.height(4.dp))
        Text(
            text = label,
            fontSize = 10.sp,
            fontWeight = if (isActive) FontWeight.Bold else FontWeight.Medium,
            color = if (isActive) BrandPurplePrimary else TextSecondary
        )
    }
}


@Composable
fun AmbulanceTrackingScreen(
    navController: NavController,
    accidentId: String = ""
) {
    val syncViewModel: UserEmergencySyncViewModel = viewModel()

    val syncedList by syncViewModel.syncedEmergencies.collectAsState()

    val backendId = syncedList
        .find { it.emergencyId == accidentId }
        ?.backendAccidentId
        ?: accidentId.toLongOrNull() // Backend authorizes the incident even before history synchronizes.

    if (backendId != null && backendId > 0L) {

        ManagedRescueTrackingScreen(
            accidentId = backendId,
            onBack = {
                navController.popBackStack()
            }
        )

    } else {

        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(24.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp)
        ) {

            Text("Requested emergency unavailable.")

            TextButton(
                onClick = {
                    navController.popBackStack()
                }
            ) {
                Text("Back")
            }
        }
    }
}
