package com.accidentguard.ui.dashboard

import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.repeatOnLifecycle
import com.accidentguard.data.api.RetrofitClient
import com.accidentguard.data.local.TokenManager
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay

@Composable
internal fun rememberEmergencyUnreadCount(): Int? {
    val context = LocalContext.current
    val owner = LocalLifecycleOwner.current
    val tokens = remember(context) { TokenManager(context) }
    val login = tokens.loginInstance()
    val server = tokens.getServerUrl()
    var count by remember(login, server) { mutableStateOf<Int?>(null) }
    LaunchedEffect(owner, login, server) {
        owner.lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {
            while (true) {
                val token = tokens.getAuthToken()
                if (token == null || tokens.isHospital() || tokens.loginInstance() != login || tokens.getServerUrl() != server) {
                    count = null
                    break
                }
                try {
                    val response = RetrofitClient.apiService.getEmergencyUnreadCount("Bearer $token")
                    if (tokens.loginInstance() != login || tokens.getServerUrl() != server || tokens.getAuthToken() != token) {
                        count = null
                        break
                    }
                    count = if (response.isSuccessful) response.body()?.count else null
                } catch (e: CancellationException) { throw e }
                catch (e: Exception) { count = null }
                delay(30_000L)
            }
        }
    }
    return count
}
