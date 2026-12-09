package com.screenqr.service

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.AccessibilityServiceInfo
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.Bitmap
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.Display
import android.view.KeyEvent
import android.view.accessibility.AccessibilityEvent
import android.widget.Toast
import androidx.annotation.RequiresApi
import androidx.core.content.ContextCompat
import com.screenqr.R
import com.screenqr.core.HapticHelper
import com.screenqr.core.QrDecoder
import com.screenqr.core.ScreenQRPrefs
import com.screenqr.ui.ResultBottomSheetActivity
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.math.abs

/**
 * Privacy-first Android AccessibilityService for zero-popup <120ms screen QR scanning.
 *
 * - Uses AccessibilityService.takeScreenshot(Display.DEFAULT_DISPLAY, ...) on Android 11+ (API 30+).
 * - Never inspects app view hierarchies (canRetrieveWindowContent=false).
 * - Supports optional Volume Up + Volume Down chord trigger from any app.
 * - Automatically restarted by Android System Server across every device reboot.
 */
class ScreenQRAccessibilityService : AccessibilityService() {

    private val mainHandler = Handler(Looper.getMainLooper())
    private val serviceScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private val scanInFlight = AtomicBoolean(false)

    private val prefs: ScreenQRPrefs by lazy { ScreenQRPrefs(this) }

    // Volume Up + Volume Down simultaneous press tracking
    private var lastVolUpDownMs: Long = 0L
    private var lastVolDownDownMs: Long = 0L
    private var lastChordTriggerMs: Long = 0L

    private val triggerReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            if (intent?.action != ACTION_TRIGGER_SCAN) return
            val dismissShade = intent.getBooleanExtra(EXTRA_DISMISS_SHADE, false)
            if (dismissShade) {
                dismissShadeAndScan()
            } else {
                performInstantScan()
            }
        }
    }

    override fun onServiceConnected() {
        super.onServiceConnected()
        activeInstance = this
        syncServiceFlags()

        val filter = IntentFilter(ACTION_TRIGGER_SCAN)
        ContextCompat.registerReceiver(
            this,
            triggerReceiver,
            filter,
            ContextCompat.RECEIVER_NOT_EXPORTED,
        )

        ScreenQRTileService.requestRefresh(this)
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        // Privacy-first: intentionally no-op. ScreenQR captures only on explicit user trigger.
    }

    override fun onInterrupt() {
        // No ongoing speech/feedback to interrupt.
    }

    override fun onKeyEvent(event: KeyEvent?): Boolean {
        if (event == null || !prefs.volumeChordEnabled) {
            return false
        }
        val keyCode = event.keyCode
        if (keyCode != KeyEvent.KEYCODE_VOLUME_UP && keyCode != KeyEvent.KEYCODE_VOLUME_DOWN) {
            return false
        }
        if (event.action != KeyEvent.ACTION_DOWN || event.repeatCount > 0) {
            return false
        }

        val now = event.eventTime
        if (keyCode == KeyEvent.KEYCODE_VOLUME_UP) {
            lastVolUpDownMs = now
        } else {
            lastVolDownDownMs = now
        }

        val withinChordWindow = lastVolUpDownMs > 0L &&
            lastVolDownDownMs > 0L &&
            abs(lastVolUpDownMs - lastVolDownDownMs) <= CHORD_WINDOW_MS

        if (withinChordWindow && (now - lastChordTriggerMs) >= CHORD_COOLDOWN_MS) {
            lastChordTriggerMs = now
            lastVolUpDownMs = 0L
            lastVolDownDownMs = 0L
            performInstantScan()
            return true
        }
        return false
    }

    override fun onDestroy() {
        runCatching { unregisterReceiver(triggerReceiver) }
        serviceScope.cancel()
        if (activeInstance === this) {
            activeInstance = null
        }
        ScreenQRTileService.requestRefresh(this)
        super.onDestroy()
    }

    /**
     * Dynamically updates key-event filtering based on the user's Volume Chord preference.
     */
    fun syncServiceFlags() {
        val info = serviceInfo ?: return
        val enabled = prefs.volumeChordEnabled
        info.flags = if (enabled) {
            info.flags or AccessibilityServiceInfo.FLAG_REQUEST_FILTER_KEY_EVENTS
        } else {
            info.flags and AccessibilityServiceInfo.FLAG_REQUEST_FILTER_KEY_EVENTS.inv()
        }
        serviceInfo = info
    }

    /**
     * Collapses the Quick Settings notification shade cleanly before capturing the app beneath.
     */
    fun dismissShadeAndScan(delayMs: Long = SHADE_COLLAPSE_DELAY_MS) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            performGlobalAction(GLOBAL_ACTION_DISMISS_NOTIFICATION_SHADE)
        } else {
            performGlobalAction(GLOBAL_ACTION_BACK)
        }
        mainHandler.postDelayed({ performInstantScan() }, delayMs)
    }

    /**
     * Captures the current display without confirmation popups on Android 11+ (API 30+).
     */
    fun performInstantScan() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) {
            showToast(getString(R.string.toast_accessibility_needed_for_instant))
            return
        }
        if (!scanInFlight.compareAndSet(false, true)) {
            return
        }
        captureScreenApi30()
    }

    @RequiresApi(Build.VERSION_CODES.R)
    private fun captureScreenApi30() {
        val captureStartNs = System.nanoTime()
        try {
            takeScreenshot(
                Display.DEFAULT_DISPLAY,
                mainExecutor,
                object : TakeScreenshotCallback {
                    override fun onSuccess(screenshot: ScreenshotResult) {
                        val softBitmap = try {
                            val buffer = screenshot.hardwareBuffer
                            val colorSpace = screenshot.colorSpace
                            try {
                                val hwBitmap = Bitmap.wrapHardwareBuffer(buffer, colorSpace)
                                hwBitmap?.copy(Bitmap.Config.ARGB_8888, false)
                            } finally {
                                buffer.close()
                            }
                        } catch (_: Throwable) {
                            null
                        }

                        if (softBitmap == null) {
                            scanInFlight.set(false)
                            showToast(getString(R.string.toast_capture_failed))
                            return
                        }

                        serviceScope.launch {
                            try {
                                val summary = QrDecoder.decodeBitmap(softBitmap, deep = false)
                                val totalMs = ((System.nanoTime() - captureStartNs) / 1_000_000L)
                                    .coerceAtLeast(summary.elapsedMs)
                                withContext(Dispatchers.Main) {
                                    if (summary.detections.isEmpty()) {
                                        showToast(getString(R.string.toast_no_qr_found))
                                    } else {
                                        prefs.lastScanTimestampMs = System.currentTimeMillis()
                                        HapticHelper.vibrateSuccess(this@ScreenQRAccessibilityService)
                                        ResultBottomSheetActivity.launch(
                                            context = this@ScreenQRAccessibilityService,
                                            detections = summary.detections,
                                            elapsedMs = totalMs,
                                        )
                                    }
                                }
                            } finally {
                                softBitmap.recycle()
                                scanInFlight.set(false)
                            }
                        }
                    }

                    override fun onFailure(errorCode: Int) {
                        scanInFlight.set(false)
                        val msgRes = when {
                            errorCode == ERROR_TAKE_SCREENSHOT_INTERVAL_TIME_SHORT ->
                                R.string.toast_capture_rate_limited
                            Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE &&
                                errorCode == ERROR_TAKE_SCREENSHOT_SECURE_WINDOW ->
                                R.string.toast_secure_screen_blocked
                            else -> R.string.toast_capture_failed
                        }
                        showToast(getString(msgRes))
                    }
                },
            )
        } catch (_: Throwable) {
            scanInFlight.set(false)
            showToast(getString(R.string.toast_capture_failed))
        }
    }

    private fun showToast(message: String) {
        mainHandler.post {
            Toast.makeText(applicationContext, message, Toast.LENGTH_SHORT).show()
        }
    }

    companion object {
        const val ACTION_TRIGGER_SCAN = "com.screenqr.action.TRIGGER_INSTANT_SCAN"
        const val EXTRA_DISMISS_SHADE = "dismiss_shade"

        private const val CHORD_WINDOW_MS = 280L
        private const val CHORD_COOLDOWN_MS = 1200L
        private const val SHADE_COLLAPSE_DELAY_MS = 340L

        @Volatile
        private var activeInstance: ScreenQRAccessibilityService? = null

        fun isRunning(): Boolean = activeInstance != null

        fun syncFlagsIfRunning() {
            activeInstance?.syncServiceFlags()
        }

        /**
         * Triggers an instant scan through the active service (or via internal broadcast).
         * Returns true if the service is active and the request was dispatched.
         */
        fun triggerInstantScan(context: Context, dismissShade: Boolean = false): Boolean {
            val service = activeInstance
            if (service != null) {
                if (dismissShade) {
                    service.dismissShadeAndScan()
                } else {
                    service.performInstantScan()
                }
                return true
            }
            if (isEnabledInSettings(context)) {
                val intent = Intent(ACTION_TRIGGER_SCAN).apply {
                    setPackage(context.packageName)
                    putExtra(EXTRA_DISMISS_SHADE, dismissShade)
                }
                context.sendBroadcast(intent)
                return true
            }
            return false
        }

        /**
         * Checks Android Secure Settings to verify whether ScreenQRAccessibilityService is enabled.
         */
        fun isEnabledInSettings(context: Context): Boolean {
            val expected = ComponentName(context, ScreenQRAccessibilityService::class.java)
            val enabledServices = Settings.Secure.getString(
                context.contentResolver,
                Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES,
            ) ?: return false

            return enabledServices.split(':').any { raw ->
                val cn = ComponentName.unflattenFromString(raw)
                cn != null && cn == expected
            }
        }
    }
}
