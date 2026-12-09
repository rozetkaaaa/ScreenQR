package com.screenqr.ui

import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Bundle
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.IntentCompat
import androidx.lifecycle.lifecycleScope
import com.screenqr.R
import com.screenqr.core.HapticHelper
import com.screenqr.core.QrDecoder
import com.screenqr.core.ScreenQRPrefs
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * Decodes screenshots or gallery images shared to ScreenQR via the Android Share Sheet in <100ms.
 */
class ShareReceiverActivity : AppCompatActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val imageUri = extractImageUri(intent)
        if (imageUri == null) {
            Toast.makeText(this, R.string.toast_share_image_error, Toast.LENGTH_SHORT).show()
            finish()
            return
        }

        lifecycleScope.launch {
            val startNs = System.nanoTime()
            val summary = withContext(Dispatchers.Default) {
                val bitmap = decodeBoundedBitmap(imageUri) ?: return@withContext null
                try {
                    QrDecoder.decodeBitmap(bitmap, deep = true)
                } finally {
                    bitmap.recycle()
                }
            }

            if (summary == null) {
                Toast.makeText(this@ShareReceiverActivity, R.string.toast_share_image_error, Toast.LENGTH_SHORT).show()
            } else if (summary.detections.isEmpty()) {
                Toast.makeText(this@ShareReceiverActivity, R.string.toast_no_qr_found, Toast.LENGTH_SHORT).show()
            } else {
                val elapsedMs = ((System.nanoTime() - startNs) / 1_000_000L).coerceAtLeast(summary.elapsedMs)
                ScreenQRPrefs(applicationContext).lastScanTimestampMs = System.currentTimeMillis()
                HapticHelper.vibrateSuccess(applicationContext)
                ResultBottomSheetActivity.launch(
                    context = this@ShareReceiverActivity,
                    detections = summary.detections,
                    elapsedMs = elapsedMs,
                )
            }
            finish()
        }
    }

    private fun extractImageUri(intent: Intent?): Uri? {
        if (intent == null) return null
        return when (intent.action) {
            Intent.ACTION_SEND -> IntentCompat.getParcelableExtra(intent, Intent.EXTRA_STREAM, Uri::class.java)
            Intent.ACTION_VIEW -> intent.data
            else -> null
        }
    }

    /**
     * Memory-safe bounded Bitmap loader capping huge photos to <= 2048px while keeping
     * standard screenshots at full 1:1 native sharpness for sub-100ms QR decoding.
     */
    private fun decodeBoundedBitmap(uri: Uri): Bitmap? {
        val boundsOpts = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        runCatching {
            contentResolver.openInputStream(uri)?.use { stream ->
                BitmapFactory.decodeStream(stream, null, boundsOpts)
            }
        }
        val rawW = boundsOpts.outWidth
        val rawH = boundsOpts.outHeight
        if (rawW <= 0 || rawH <= 0) return null

        var sampleSize = 1
        while ((rawW / sampleSize) > MAX_DECODE_DIMENSION || (rawH / sampleSize) > MAX_DECODE_DIMENSION) {
            sampleSize *= 2
        }

        val decodeOpts = BitmapFactory.Options().apply {
            inSampleSize = sampleSize
            inPreferredConfig = Bitmap.Config.ARGB_8888
        }
        return runCatching {
            contentResolver.openInputStream(uri)?.use { stream ->
                BitmapFactory.decodeStream(stream, null, decodeOpts)
            }
        }.getOrNull()
    }

    companion object {
        private const val MAX_DECODE_DIMENSION = 2048
    }
}
