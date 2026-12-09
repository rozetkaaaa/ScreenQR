package com.screenqr.service

import android.annotation.SuppressLint
import android.app.PendingIntent
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Build
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService
import com.screenqr.R
import com.screenqr.ui.MediaProjectionCaptureActivity

/**
 * Quick Settings Tile ("Scan Screen QR") available across Android 7.0–15 (API 24–35).
 *
 * - On Android 11+ with Accessibility Service enabled: cleanly dismisses the notification shade
 *   and triggers zero-popup <120ms instant screen capture.
 * - On Android 7–10 (or when Accessibility is not enabled): collapses shade and launches
 *   [MediaProjectionCaptureActivity] for system-authorized single-frame capture.
 */
class ScreenQRTileService : TileService() {

    override fun onStartListening() {
        super.onStartListening()
        updateTilePresentation()
    }

    override fun onTileAdded() {
        super.onTileAdded()
        updateTilePresentation()
    }

    override fun onClick() {
        super.onClick()
        val action = Runnable { dispatchScanFromTile() }
        if (isLocked) {
            unlockAndRun(action)
        } else {
            action.run()
        }
    }

    private fun dispatchScanFromTile() {
        val instantReady = Build.VERSION.SDK_INT >= Build.VERSION_CODES.R &&
            ScreenQRAccessibilityService.isRunning()

        if (instantReady) {
            ScreenQRAccessibilityService.triggerInstantScan(this, dismissShade = true)
            return
        }

        // Fallback path for Android 7-10 or when Accessibility Service is disabled
        val intent = Intent(this, MediaProjectionCaptureActivity::class.java).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        }
        startActivityAndCollapseCompat(intent)
    }

    @SuppressLint("StartActivityAndCollapseDeprecated")
    private fun startActivityAndCollapseCompat(intent: Intent) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            val pendingIntent = PendingIntent.getActivity(
                this,
                REQUEST_CODE_TILE_CAPTURE,
                intent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )
            startActivityAndCollapse(pendingIntent)
        } else {
            @Suppress("DEPRECATION")
            startActivityAndCollapse(intent)
        }
    }

    private fun updateTilePresentation() {
        val tile = qsTile ?: return
        val instantReady = Build.VERSION.SDK_INT >= Build.VERSION_CODES.R &&
            (ScreenQRAccessibilityService.isRunning() || ScreenQRAccessibilityService.isEnabledInSettings(this))

        tile.label = getString(R.string.qs_tile_label)
        tile.state = Tile.STATE_INACTIVE
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            tile.subtitle = getString(
                if (instantReady) R.string.qs_tile_subtitle_instant else R.string.qs_tile_subtitle_fallback,
            )
        }
        tile.updateTile()
    }

    companion object {
        private const val REQUEST_CODE_TILE_CAPTURE = 4102

        fun requestRefresh(context: Context) {
            runCatching {
                requestListeningState(
                    context.applicationContext,
                    ComponentName(context.applicationContext, ScreenQRTileService::class.java),
                )
            }
        }
    }
}
