package com.accidentguard.ui.location

import android.Manifest
import android.content.Intent
import android.net.Uri
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Schedule
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.navigation.NavController
import com.accidentguard.data.service.PhoneStatus
import com.accidentguard.data.service.validCoordinates
import com.accidentguard.ui.components.MonitoringStatusIndicator
import com.accidentguard.ui.components.UserBottomNavigation
import com.accidentguard.ui.components.UserTopBar
import com.accidentguard.ui.navigation.Screen
import com.accidentguard.ui.theme.*
import com.accidentguard.viewmodel.LiveLocationState
import com.accidentguard.viewmodel.LocationViewModel
import java.util.Locale

@Composable
fun LiveLocationScreen(navController: NavController, viewModel: LocationViewModel) {
    val colors = LocalUserColors.current
    val owner = LocalLifecycleOwner.current
    val state by viewModel.uiState.collectAsStateWithLifecycle()
    DisposableEffect(owner, viewModel) {
        val observer = LifecycleEventObserver { _, event ->
            when (event) {
                Lifecycle.Event.ON_RESUME -> viewModel.onMapStarted()
                Lifecycle.Event.ON_PAUSE -> viewModel.onMapStopped()
                else -> Unit
            }
        }
        owner.lifecycle.addObserver(observer)
        onDispose {
            owner.lifecycle.removeObserver(observer)
            viewModel.onMapStopped()
        }
    }
    var mapStatus by remember(state.mapEpoch) { mutableStateOf<String?>("Loading map tiles…") }
    val hospitals = remember(state.hospitals, state.nearbyError) {
        hospitalPins(state.hospitals.orEmpty(), saved = state.nearbyError != null)
    }
    val incidents = remember(state.accidents, state.historyError) {
        incidentPins(state.accidents.orEmpty(), saved = state.historyError != null)
    }
    val counts = remember(hospitals, incidents, state.hospitals != null, state.accidents != null, state.historyError) {
        buildList {
            if (state.accidents != null) {
                val open = incidents.count { it.kind == PinKind.ACTIVE }
                val label = if (state.historyError == null) "active" else "last reported active"
                add("$open $label · ${incidents.size - open} historical")
            }
            if (state.hospitals != null) {
                val registered = hospitals.count { it.kind == PinKind.REGISTERED }
                add("$registered registered hospital pins")
                if (registered < hospitals.size) add("${hospitals.size - registered} other facilities")
            }
        }.joinToString(" · ")
    }
    Scaffold(
        topBar = {
            UserTopBar(
                title = "Your Current Location",
                subtitle = mapStatus ?: "Phone location · OpenStreetMap",
                onBackClick = {
                    if (!navController.popBackStack()) navController.navigate(Screen.Dashboard.route)
                },
                actions = {
                    IconButton(
                        modifier = Modifier.size(48.dp),
                        enabled = !state.isSafetyLoading,
                        onClick = { viewModel.fetchSafetyData(force = true) }
                    ) {
                        Icon(Icons.Rounded.Refresh, contentDescription = "Retry map tiles and refresh records",
                            tint = Color.White.copy(alpha = if (state.isSafetyLoading) 0.5f else 1f))
                    }
                }
            )
        },
        bottomBar = { UserBottomNavigation(navController = navController) },
        containerColor = colors.background
    ) { padding ->
        BoxWithConstraints(Modifier.fillMaxSize().padding(padding)) {
            val sideBySide = maxHeight < 420.dp && maxWidth >= 490.dp
            val detailWidth = minOf(330.dp, maxWidth * 0.47f)
            val cardLimit = maxHeight * 0.48f
            val mapContent: @Composable (Modifier) -> Unit = { modifier ->
                // Release old camera and info windows at privacy boundaries only.
                key(state.mapEpoch) {
                    PhoneMap(state, incidents, hospitals, { mapStatus = it }, modifier)
                }
            }
            if (sideBySide) {
                Row(Modifier.fillMaxSize()) {
                    mapContent(Modifier.weight(1f).fillMaxHeight())
                    PhoneDetails(state, viewModel, counts, mapStatus, Modifier.width(detailWidth).fillMaxHeight())
                }
            } else {
                Column(Modifier.fillMaxSize()) {
                    mapContent(Modifier.weight(1f).fillMaxWidth())
                    PhoneDetails(state, viewModel, counts, mapStatus, Modifier.fillMaxWidth().heightIn(max = cardLimit))
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun PhoneDetails(
    state: LiveLocationState,
    viewModel: LocationViewModel,
    counts: String,
    mapStatus: String?,
    modifier: Modifier
) {
    val context = LocalContext.current
    val colors = LocalUserColors.current
    var denied by rememberSaveable { mutableStateOf(false) }
    val permissions = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        viewModel.checkRequirements()
        denied = !viewModel.uiState.value.hasPermission
    }
    val status = state.status
    val live = status == PhoneStatus.LIVE || status == PhoneStatus.APPROXIMATE
    val label = when (status) {
        PhoneStatus.PERMISSION -> "Location permission required"
        PhoneStatus.DISABLED -> "Device location disabled"
        PhoneStatus.ACQUIRING -> "Acquiring phone location…"
        PhoneStatus.LIVE -> "Live phone location"
        PhoneStatus.APPROXIMATE -> "Approximate phone location"
        PhoneStatus.STALE -> "Stale location · waiting for a fix"
        PhoneStatus.PAUSED -> "Tracking paused"
        PhoneStatus.FAILURE -> "Location service failed"
        PhoneStatus.SIGN_IN -> "Tracking stopped · sign out from Profile and sign in again"
    }
    val action = when (status) {
        PhoneStatus.PERMISSION -> if (denied) "App settings" else "Allow location"
        PhoneStatus.DISABLED -> "Enable location"
        PhoneStatus.PAUSED -> "Resume tracking"
        PhoneStatus.FAILURE -> "Retry tracking"
        else -> "Pause tracking"
    }
    val pause = live || status == PhoneStatus.ACQUIRING || status == PhoneStatus.STALE

    Card(
        modifier = modifier.padding(10.dp),
        shape = RoundedCornerShape(20.dp),
        colors = CardDefaults.cardColors(containerColor = colors.cardSurface),
        border = BorderStroke(1.dp, colors.cardBorder),
        elevation = CardDefaults.cardElevation(defaultElevation = 4.dp)
    ) {
        Column(
            modifier = Modifier.verticalScroll(rememberScrollState()).padding(horizontal = 14.dp, vertical = 10.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                MonitoringStatusIndicator(
                    label = label,
                    color = when (status) {
                        PhoneStatus.LIVE -> UserSafeGreen
                        PhoneStatus.APPROXIMATE, PhoneStatus.ACQUIRING -> if (colors.isDark) colors.textPrimary else UserElectricBlue
                        PhoneStatus.FAILURE -> UserDangerRed
                        else -> if (colors.isDark) UserWarningOrange else Color(0xFF975100)
                    },
                    isLivePulse = live && state.isTrackingActive,
                    modifier = Modifier.weight(1f, fill = false)
                )
                if (status == PhoneStatus.STALE) {
                    TextButton(onClick = viewModel::startTracking) { Text("Retry") }
                }
            }
            FlowRow(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween,
                verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Column(Modifier.padding(end = 8.dp)) {
                    DetailLabel("LATITUDE / LONGITUDE")
                    Text(
                        if (live && validCoordinates(state.latitude, state.longitude)) {
                            String.format(Locale.US, "%.5f°, %.5f°", state.latitude, state.longitude)
                        } else "Unavailable",
                        color = colors.textPrimary, fontSize = 15.sp, fontWeight = FontWeight.Bold
                    )
                }
                Column {
                    DetailLabel("ACCURACY")
                    Text(
                        state.accuracy?.let { String.format(Locale.US, "±%.1f m", it) } ?: "Unavailable",
                        color = if (colors.isDark) colors.textPrimary else UserTeal,
                        fontSize = 15.sp, fontWeight = FontWeight.Bold
                    )
                }
            }
            HorizontalDivider(color = colors.divider)
            FlowRow(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Row(Modifier.heightIn(min = 48.dp).padding(end = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Rounded.Schedule, contentDescription = null, tint = colors.textSecondary,
                        modifier = Modifier.size(16.dp))
                    Spacer(Modifier.width(5.dp))
                    Text(
                        text = state.lastUpdatedText?.let { "Last fix $it" }
                            ?: if (live) "Fix time unavailable" else "No current fix",
                        color = colors.textSecondary, fontSize = 12.sp
                    )
                }
                if (status != PhoneStatus.SIGN_IN) Button(
                    modifier = Modifier.heightIn(min = 48.dp),
                    onClick = {
                        when (status) {
                            PhoneStatus.PERMISSION -> if (denied) {
                                context.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                                    Uri.fromParts("package", context.packageName, null)))
                            } else permissions.launch(arrayOf(
                                Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION
                            ))
                            PhoneStatus.DISABLED -> context.startActivity(Intent(Settings.ACTION_LOCATION_SOURCE_SETTINGS))
                            PhoneStatus.PAUSED, PhoneStatus.FAILURE -> viewModel.startTracking()
                            else -> viewModel.stopTracking()
                        }
                    },
                    shape = RoundedCornerShape(10.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = if (pause) UserDangerRed else UserElectricBlue),
                    contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp)
                ) {
                    Text(action, color = Color.White, fontSize = 12.sp, fontWeight = FontWeight.Bold)
                }
            }
            if (mapStatus != null) {
                Text(mapStatus, color = colors.textSecondary, fontSize = 12.sp)
            }
            if (counts.isNotBlank()) {
                Text(counts, color = colors.textPrimary, fontSize = 12.sp)
            }
            Text("OpenStreetMap facilities alone do not confirm registration or dispatch.",
                color = colors.textSecondary, fontSize = 11.sp, lineHeight = 14.sp)
            val errors = listOfNotNull(state.historyError, state.nearbyError)
            if (errors.isNotEmpty()) {
                Surface(color = colors.dangerSoftBg, shape = RoundedCornerShape(10.dp)) {
                    Text(errors.joinToString(" "), color = colors.textPrimary,
                        fontSize = 12.sp, modifier = Modifier.fillMaxWidth().padding(9.dp))
                }
            }
        }
    }
}

@Composable
private fun DetailLabel(text: String) {
    Text(text, color = LocalUserColors.current.textSecondary, fontSize = 10.sp,
        fontWeight = FontWeight.Bold, letterSpacing = 0.6.sp)
}
