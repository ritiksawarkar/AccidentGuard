package com.accidentguard.data.service

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

class CallActionReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val login = CallRuntime.login() ?: return
        if (intent.getStringExtra("login") != login.instance) return
        val id = intent.getIntExtra("session_id", -1)
        when (intent.action) {
            "reject" -> CallRuntime.request(id, reject = true)
            "end" -> CallRuntime.request(id)
        }
    }
}
