package com.screenqr.service

import android.app.Activity
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.Bitmap
import android.graphics.PixelFormat
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.ImageReader
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.os.IBinder
import android.os.Looper
import android.util.DisplayMetrics
import android.view.WindowManager
import android.widget.Toast
import androidx.core.app.NotificationCompat
import androidx.core.content.IntentCompat
import com.screenqr.R
import com.screenqr.ScreenQRApplication
import com.screenqr.core.HapticHelper
import com.screenqr.core.QrDecoder
import com.screenqr.core.ScreenQRPrefs
import com.screenqr.ui.ResultBottomSheetActivity
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Short-lived foreground service that captures a single screen frame via MediaProjection
 * for Android 7–10 (API 24–29) or when Accessibility Service is disabled.
 */
class MediaProjectionCaptureService : Service() {

    private val mainHandler = Handler(Looper.getMainLooper())
    private val frameCaptured = AtomicBoolean(false)

    private var captureThread: HandlerThread? = null
    private var captureHandler: Handler? = null
    private var mediaProjection: MediaProjection? = null
    private var virtualDisplay: VirtualDisplay? = null
    private var imageReader: ImageReader? = null

    private val projectionCallback = object : MediaProjection.Callback() {
        override fun onStop() {
            cleanupResources()
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        startForegroundNotification()

        val resultCode = intent?.getIntExtra(EXTRA_RESULT_CODE, Activity.RESULT_CANCELED)
            ?: Activity.RESULT_CANCELED
        val resultData = intent?.let {
            IntentCompat.getParcelableExtra(it, EXTRA_RESULT_DATA, Intent::class.java)
        }

        if (resultCode != Activity.RESULT_OK || resultData == null) {
            stopSelf()
            return START_NOT_STICKY
        }

        // Wait briefly so the system permission dialog clears before capturing
        mainHandler.postDelayed({ beginSingleFrameCapture(resultCode, resultData) }, DIALOG_DISMISS_DELAY_MS)
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        cleanupResources()
        super.onDestroy()
    }

    private fun startForegroundNotification() {
        val notification = NotificationCompat.Builder(this, ScreenQRApplication.CHANNEL_CAPTURE)
            .setSmallIcon(R.drawable.ic_qs_scan_qr)
            .setContentTitle(getString(R.string.notif_capture_title))
            .setContentText(getString(R.string.notif_capture_text))
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .setSilent(true)
            .setOngoing(true)
            .build()

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(
                NOTIFICATION_ID,
                notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION,
            )
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
    }

    private fun beginSingleFrameCapture(resultCode: Int, data: Intent) {
        val startNs = System.nanoTime()
        try {
            val manager = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as? MediaProjectionManager
            val projection = manager?.getMediaProjection(resultCode, data)
            if (projection == null) {
                showToastAndStop(getString(R.string.toast_capture_failed))
                return
            }
            mediaProjection = projection

            val thread = HandlerThread("ScreenQR-Projection").apply { start() }
            val handler = Handler(thread.looper)
            captureThread = thread
            captureHandler = handler

            // Required on Android 14+ (API 34+) before calling createVirtualDisplay
            projection.registerCallback(projectionCallback, handler)

            val (width, height, densityDpi) = resolveDisplayMetrics()
            val reader = ImageReader.newInstance(width, height, PixelFormat.RGBA_8888, 2)
            imageReader = reader

            reader.setOnImageAvailableListener({ r ->
                if (!frameCaptured.compareAndSet(false, true)) return@setOnImageAvailableListener
                val bitmap = acquireBitmapFromReader(r, width, height)
                cleanupResources()

                if (bitmap == null) {
                    showToastAndStop(getString(R.string.toast_capture_failed))
                    return@setOnImageAvailableListener
                }

                try {
                    val summary = QrDecoder.decodeBitmap(bitmap, deep = false)
                    val totalMs = ((System.nanoTime() - startNs) / 1_000_000L)
                        .coerceAtLeast(summary.elapsedMs)
                    mainHandler.post {
                        if (summary.detections.isEmpty()) {
                            Toast.makeText(applicationContext, R.string.toast_no_qr_found, Toast.LENGTH_SHORT).show()
                        } else {
                            ScreenQRPrefs(applicationContext).lastScanTimestampMs = System.currentTimeMillis()
                            HapticHelper.vibrateSuccess(applicationContext)
                            ResultBottomSheetActivity.launch(
                                context = applicationContext,
                                detections = summary.detections,
                                elapsedMs = totalMs,
                            )
                        }
                        stopSelf()
                    }
                } finally {
                    bitmap.recycle()
                }
            }, handler)

            virtualDisplay = projection.createVirtualDisplay(
                "ScreenQR-Capture",
                width,
                height,
                densityDpi,
                DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
                reader.surface,
                null,
                handler,
            )

            // Safety timeout if no frame arrives
            mainHandler.postDelayed({
                if (frameCaptured.compareAndSet(false, true)) {
                    showToastAndStop(getString(R.string.toast_capture_failed))
                }
            }, CAPTURE_TIMEOUT_MS)
        } catch (_: Throwable) {
            showToastAndStop(getString(R.string.toast_capture_failed))
        }
    }

    private fun acquireBitmapFromReader(reader: ImageReader, width: Int, height: Int): Bitmap? {
        val image = runCatching { reader.acquireLatestImage() }.getOrNull() ?: return null
        return try {
            val plane = image.planes.firstOrNull() ?: return null
            val buffer = plane.buffer
            val pixelStride = plane.pixelStride
            val rowStride = plane.rowStride
            val rowPadding = rowStride - pixelStride * width
            val paddedWidth = width + rowPadding / pixelStride

            val paddedBitmap = Bitmap.createBitmap(paddedWidth, height, Bitmap.Config.ARGB_8888)
            paddedBitmap.copyPixelsFromBuffer(buffer)
            if (paddedWidth == width) {
                paddedBitmap
            } else {
                val cropped = Bitmap.createBitmap(paddedBitmap, 0, 0, width, height)
                paddedBitmap.recycle()
                cropped
            }
        } catch (_: Throwable) {
            null
        } finally {
            image.close()
        }
    }

    private fun resolveDisplayMetrics(): Triple<Int, Int, Int> {
        val wm = getSystemService(Context.WINDOW_SERVICE) as WindowManager
        val densityDpi = resources.displayMetrics.densityDpi
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val bounds = wm.currentWindowMetrics.bounds
            Triple(bounds.width().coerceAtLeast(1), bounds.height().coerceAtLeast(1), densityDpi)
        } else {
            val dm = DisplayMetrics()
            @Suppress("DEPRECATION")
            wm.defaultDisplay.getRealMetrics(dm)
            Triple(dm.widthPixels.coerceAtLeast(1), dm.heightPixels.coerceAtLeast(1), dm.densityDpi)
        }
    }

    private fun showToastAndStop(message: String) {
        cleanupResources()
        mainHandler.post {
            Toast.makeText(applicationContext, message, Toast.LENGTH_SHORT).show()
            stopSelf()
        }
    }

    private fun cleanupResources() {
        runCatching { virtualDisplay?.release() }
        virtualDisplay = null

        runCatching { imageReader?.setOnImageAvailableListener(null, null) }
        runCatching { imageReader?.close() }
        imageReader = null

        runCatching { mediaProjection?.unregisterCallback(projectionCallback) }
        runCatching { mediaProjection?.stop() }
        mediaProjection = null

        runCatching { captureThread?.quitSafely() }
        captureThread = null
        captureHandler = null
    }

    companion object {
        const val EXTRA_RESULT_CODE = "projection_result_code"
        const val EXTRA_RESULT_DATA = "projection_result_data"

        private const val NOTIFICATION_ID = 4109
        private const val DIALOG_DISMISS_DELAY_MS = 260L
        private const val CAPTURE_TIMEOUT_MS = 3500L
    }
}
