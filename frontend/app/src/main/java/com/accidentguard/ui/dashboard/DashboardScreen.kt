package com.accidentguard.ui.dashboard

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.material3.pulltorefresh.PullToRefreshContainer
import androidx.compose.material3.pulltorefresh.rememberPullToRefreshState
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.nestedscroll.nestedScroll
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation.NavController
import com.accidentguard.ui.components.*
import com.accidentguard.ui.navigation.Screen
import com.accidentguard.ui.theme.*
import com.accidentguard.viewmodel.ContactViewModel
import com.accidentguard.viewmodel.DashboardViewModel
import com.accidentguard.viewmodel.LocationViewModel
import com.accidentguard.viewmodel.UserEmergencySyncViewModel
import com.accidentguard.viewmodel.VehicleViewModel
import kotlinx.coroutines.delay

import androidx.compose.foundation.Image
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextAlign
import com.accidentguard.data.sync.LiveSyncHub
import com.accidentguard.R

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DashboardScreen(navController: NavController, viewModel: DashboardViewModel, onOpenDriverMode: (() -> Unit)? = null) {
    val colors = LocalUserColors.current
    val state by viewModel.uiState.collectAsState()
    val sync: UserEmergencySyncViewModel = viewModel()
    val events by sync.syncedEmergencies.collectAsState()
    val routeSession by LiveSyncHub.routeSession.collectAsState()
    val contacts: ContactViewModel = viewModel()
    val contactState by contacts.uiState.collectAsState()
    val unread = rememberEmergencyUnreadCount()
    val context = LocalContext.current
    val permission = androidx.core.content.ContextCompat.checkSelfPermission(context, android.Manifest.permission.ACCESS_FINE_LOCATION) == android.content.pm.PackageManager.PERMISSION_GRANTED
    val active = events.firstOrNull { it.hospitalStatus in setOf("PENDING", "ACCEPTED", "DISPATCHED", "ON_THE_WAY", "ARRIVED_AT_SCENE", "PATIENT_PICKED_UP", "EN_ROUTE_TO_HOSPITAL", "ARRIVED_AT_HOSPITAL", "HANDOVER_PENDING") }
    val recent = events.filter { it.backendAccidentId != null }.maxByOrNull { it.backendAccidentId ?: 0L }
    val hasVehicle = state.vehicleNumber.isNotBlank()
    val refresh = rememberPullToRefreshState()
    LaunchedEffect(Unit) { viewModel.refresh() }
    if (refresh.isRefreshing) LaunchedEffect(Unit) {
        viewModel.refresh(); contacts.refreshAll(); delay(650); refresh.endRefresh()
    }
    Scaffold(bottomBar = { UserBottomNavigation(navController, unread) }, containerColor = colors.background) { padding ->
        Box(Modifier.fillMaxSize().padding(padding).nestedScroll(refresh.nestedScrollConnection)) {
            BoxWithConstraints(Modifier.fillMaxSize()) {
            val compact = maxHeight < 680.dp
            Column(Modifier.fillMaxSize()) {
                Column(Modifier.fillMaxWidth().background(Color(0xFF6417D4)).padding(horizontal = 14.dp, vertical = 3.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Rounded.VerifiedUser, null, tint = Color.White)
                        Spacer(Modifier.width(8.dp)); Text("AccidentGuard", color = Color.White, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
                        IconButton(onClick = { navController.navigate(Screen.Notifications.route) }) { Icon(Icons.Rounded.Notifications, "Notifications", tint = Color.White) }
                        IconButton(onClick = { navController.navigate(Screen.UserProfile.route) }) { Icon(Icons.Rounded.Person, "Profile", tint = Color.White) }
                    }
                    Text("Hello, ${state.userName.trim().substringBefore(' ').ifBlank { "there" }}", color = Color.White, fontSize = 22.sp, fontWeight = FontWeight.Bold)
                    Text("Every journey matters.", color = Color.White.copy(alpha = .85f), fontSize = 12.sp, lineHeight = 16.sp)
                }
                Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 12.dp, vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    if (routeSession.offline || state.errorMessage != null) Text("Unable to refresh all information. Check connection and retry.", color = colors.textSecondary)
                    if (state.isLoading) LinearProgressIndicator(Modifier.fillMaxWidth())
                    active?.let { event ->
                        HomeCard(verticalPadding = 9.dp, surface = if (colors.isDark) colors.cardSurface else Color(0xFFFFF3F3)) {
                            Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).clickable { navController.navigate(Screen.EmergencyTimeline.createRoute(event.emergencyId)) }, verticalAlignment = Alignment.CenterVertically) {
                                Icon(Icons.Rounded.NotificationsActive, null, tint = UserDangerRed, modifier = Modifier.size(22.dp))
                                Spacer(Modifier.width(8.dp))
                                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                    Text("Emergency in progress", color = UserDangerRed, fontWeight = FontWeight.Bold, fontSize = 15.sp)
                                    Text(if (event.hospitalStatus == "PENDING") "Awaiting hospital response" else event.hospitalStatus.replace('_', ' ').lowercase().replaceFirstChar { it.uppercase() }, color = colors.textPrimary, fontSize = 12.sp)
                                    event.hospitalName?.let { Text(it, color = colors.textSecondary, fontSize = 11.sp) }
                                }
                                Icon(Icons.Rounded.ChevronRight, "View emergency", tint = UserDangerRed)
                            }
                        }
                    }
                    onOpenDriverMode?.let { open -> HomeCard {
                        Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).clickable(onClick = open), verticalAlignment = Alignment.CenterVertically) {
                            Icon(Icons.Rounded.LocalShipping, null, tint = UserElectricBlue, modifier = Modifier.size(22.dp))
                            Spacer(Modifier.width(8.dp))
                            Text("Ambulance workspace", Modifier.weight(1f), fontWeight = FontWeight.Bold, fontSize = 14.sp, color = colors.textPrimary)
                            Icon(Icons.Rounded.ChevronRight, "Open driver workspace", tint = UserElectricBlue)
                        }
                    } }
                    HomeCard {
                        Row(Modifier.fillMaxWidth().clickable { navController.navigate(if (hasVehicle || state.errorMessage != null) Screen.MyVehicles.route else Screen.AddVehicle.route) }, verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text("YOUR VEHICLE", fontSize = 10.sp, color = colors.textSecondary)
                                Text(if (hasVehicle) state.vehicleName else if (state.isLoading || state.errorMessage != null) "Vehicle information unavailable" else "Add a vehicle", fontSize = 18.sp, fontWeight = FontWeight.Bold, color = colors.textPrimary, maxLines = 1)
                                if (hasVehicle) Text(state.vehicleNumber, fontSize = 12.sp, color = colors.textSecondary)
                            }
                            Icon(Icons.Rounded.ChevronRight, "Manage vehicles", tint = UserElectricBlue)
                        }
                        if (hasVehicle) {
                            val name = state.vehicleName.lowercase(java.util.Locale.ROOT)
                            val asset = when {
                                listOf("scooter", "activa", "jupiter", "access", "ntorq").any { name.contains(it) } -> R.drawable.ag_real_scooter
                                listOf("bike", "motorcycle", "splendor", "pulsar", "apache", "unicorn").any { name.contains(it) } -> R.drawable.ag_real_bike
                                listOf("car", "sedan", "swift", "dzire", "amaze", "wagon", "nexon", "brezza").any { name.contains(it) } -> R.drawable.ag_real_car
                                else -> null
                            }
                            if (asset != null) Image(painterResource(asset), "Representative vehicle", Modifier.fillMaxWidth().height(if (compact || active != null) 108.dp else 132.dp))
                            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                                Icon(Icons.Rounded.LocationOn, null, tint = UserSafeGreen, modifier = Modifier.size(18.dp))
                                Column(Modifier.weight(1f).padding(start = 4.dp)) {
                                    Text("Location source", fontSize = 10.sp, color = colors.textSecondary)
                                    Text(if (permission) "Phone GPS" else "Permission needed", fontSize = 12.sp, color = colors.textPrimary)
                                }
                                Icon(Icons.Rounded.Memory, null, tint = Color(0xFFB77912), modifier = Modifier.size(18.dp))
                                Column(Modifier.weight(1f).padding(start = 4.dp)) {
                                    Text("Crash device", fontSize = 10.sp, color = colors.textSecondary)
                                    Text(if (state.deviceLinked) "Unverified" else "Not paired", fontSize = 12.sp, color = Color(0xFFB77912))
                                }
                            }
                        }
                    }
                    HomeCard {
                        Text("Safety Status", fontWeight = FontWeight.Bold, fontSize = 14.sp, color = colors.textPrimary)
                        val paired = contactState.contacts.count { it.status == "ACCEPTED" && it.pairedAt != null }
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Column(Modifier.weight(1f).heightIn(min = 48.dp).clickable { navController.navigate(Screen.EmergencyContacts.route) }, verticalArrangement = Arrangement.Center) {
                                Text("Emergency contacts", fontSize = 11.sp, lineHeight = 14.sp, color = colors.textSecondary)
                                Text(if (contactState.isLoading || contactState.errorMessage != null) "Check status" else "$paired paired", fontSize = 13.sp, lineHeight = 17.sp, color = if (paired > 0) UserSafeGreen else colors.textPrimary)
                            }
                            Column(Modifier.weight(1f).heightIn(min = 48.dp).clickable { navController.navigate(Screen.LiveLocation.route) }, verticalArrangement = Arrangement.Center) {
                                Text("Location access", fontSize = 11.sp, lineHeight = 14.sp, color = colors.textSecondary)
                                Text(if (permission) "Allowed" else "Required", fontSize = 13.sp, lineHeight = 17.sp, color = if (permission) UserSafeGreen else colors.textPrimary)
                            }
                        }
                    }
                    Text("Quick Access", fontWeight = FontWeight.Bold, fontSize = 14.sp, color = colors.textPrimary)
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        listOf(Triple("Vehicles", Icons.Rounded.DirectionsCar, Screen.MyVehicles.route), Triple("Live Location", Icons.Rounded.LocationOn, Screen.LiveLocation.route), Triple("Recent Calls", Icons.Rounded.Call, Screen.EmergencyContactsHistory.route)).forEach { (label, icon, route) ->
                            Card(Modifier.weight(1f).clickable { navController.navigate(route) }, shape = RoundedCornerShape(16.dp), colors = CardDefaults.cardColors(containerColor = colors.cardSurface)) {
                                Column(Modifier.fillMaxWidth().padding(vertical = 8.dp, horizontal = 4.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                                    Icon(icon, null, tint = UserElectricBlue, modifier = Modifier.size(23.dp)); Spacer(Modifier.height(3.dp)); Text(label, fontSize = 12.sp, textAlign = TextAlign.Center, color = colors.textPrimary)
                                }
                            }
                        }
                    }
                    if (recent != null) HomeCard {
                        Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).clickable { navController.navigate(Screen.AccidentHistory.route) }, verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text("Recent Activity", fontWeight = FontWeight.Bold, fontSize = 13.sp, color = colors.textPrimary)
                                Text(recent.dateTime, fontSize = 11.sp, color = colors.textSecondary, maxLines = 1)
                            }
                            Text(recent.hospitalStatus.replace('_', ' ').lowercase().replaceFirstChar { it.uppercase() }, fontSize = 11.sp, color = colors.textSecondary)
                            Icon(Icons.Rounded.ChevronRight, "View history", tint = UserElectricBlue)
                        }
                    }

                }
            }
            }
            PullToRefreshContainer(state = refresh, modifier = Modifier.align(Alignment.TopCenter), containerColor = colors.cardSurface, contentColor = UserElectricBlue)
        }
    }
}

@Composable
private fun HomeCard(verticalPadding: androidx.compose.ui.unit.Dp = 6.dp, surface: Color? = null, content: @Composable ColumnScope.() -> Unit) {
    val colors = LocalUserColors.current
    Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(20.dp), colors = CardDefaults.cardColors(containerColor = surface ?: colors.cardSurface), border = BorderStroke(1.dp, colors.cardBorder)) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = verticalPadding), verticalArrangement = Arrangement.spacedBy(2.dp), content = content)
    }
}
