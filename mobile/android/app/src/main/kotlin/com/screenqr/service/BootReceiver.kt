package com.screenqr.service

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/**
 * Restores Quick Settings Tile readiness and syncs Accessibility trigger preferences
 * automatically after every device reboot or application update.
 */
class BootReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent?) {
        val action = intent?.action ?: return
        if (action !in SUPPORTED_ACTIONS) return

        // Re-request Quick Settings Tile listening state so its label/subtitle syncs immediately
        ScreenQRTileService.requestRefresh(context)

        // If Android System Server already rebound ScreenQRAccessibilityService, sync key-filter flags
        ScreenQRAccessibilityService.syncFlagsIfRunning()
    }

    companion object {
        private val SUPPORTED_ACTIONS = setOf(
            Intent.ACTION_BOOT_COMPLETED,
            Intent.ACTION_LOCKED_BOOT_COMPLETED,
            Intent.ACTION_MY_PACKAGE_REPLACED,
            "android.intent.action.QUICKBOOT_POWERON",
        )
    }
}
