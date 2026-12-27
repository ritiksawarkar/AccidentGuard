package com.accidentguard.ui.notification

import android.provider.Settings

/** The notification channel is the only ringtone owner. Android enforces DND,
 * channel preferences, notification expiry and cancellation. */
internal object RingtonePlayer {
    val sound get() = Settings.System.DEFAULT_RINGTONE_URI
}
