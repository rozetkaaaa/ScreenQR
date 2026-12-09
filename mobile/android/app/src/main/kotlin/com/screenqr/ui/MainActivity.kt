package com.screenqr.ui

import android.app.StatusBarManager
import android.content.ComponentName
import android.content.Intent
import android.graphics.drawable.Icon
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.text.format.DateFormat
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.ImageButton
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.google.android.material.button.MaterialButton
import com.google.android.material.card.MaterialCardView
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.google.android.material.materialswitch.MaterialSwitch
import com.google.android.material.progressindicator.LinearProgressIndicator
import com.screenqr.BuildConfig
import com.screenqr.R
import com.screenqr.core.AppUpdateInfo
import com.screenqr.core.AppUpdater
import com.screenqr.core.ClipboardHelper
import com.screenqr.core.HistoryEntry
import com.screenqr.core.InstallLaunchResult
import com.screenqr.core.QrDecoder
import com.screenqr.core.ScanHistoryStore
import com.screenqr.core.ScreenQRPrefs
import com.screenqr.core.UpdateVerificationException
import com.screenqr.service.ScreenQRAccessibilityService
import com.screenqr.service.ScreenQRTileService
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.util.Date

/**
 * Clean Material 3 onboarding wizard, settings dashboard, live Test QR generator,
 * and local scan history viewer for ScreenQR Android.
 */
class MainActivity : AppCompatActivity() {

    private lateinit var prefs: ScreenQRPrefs
    private lateinit var historyStore: ScanHistoryStore
    private lateinit var historyAdapter: HistoryAdapter
    private lateinit var appUpdater: AppUpdater

    private var availableUpdate: AppUpdateInfo? = null
    private var pendingInstallApk: File? = null
    private var awaitingInstallPermission: Boolean = false
    private var isUpdateBusy: Boolean = false

    private lateinit var tvAppVersion: TextView
    private lateinit var statusBanner: LinearLayout
    private lateinit var tvOverallStatus: TextView
    private lateinit var updateBannerCard: MaterialCardView
    private lateinit var tvUpdateBannerTitle: TextView
    private lateinit var tvUpdateBannerNotes: TextView
    private lateinit var progressUpdateDownload: LinearProgressIndicator
    private lateinit var btnInstallUpdate: MaterialButton
    private lateinit var btnDismissUpdate: MaterialButton
    private lateinit var tvUpdateCardVersion: TextView
    private lateinit var tvUpdateStatus: TextView
    private lateinit var btnCheckUpdates: MaterialButton
    private lateinit var tvAccessibilityBadge: TextView
    private lateinit var tvAccessibilityDesc: TextView
    private lateinit var btnAddQuickTile: MaterialButton
    private lateinit var btnEnableAccessibility: MaterialButton
    private lateinit var btnScanNow: MaterialButton
    private lateinit var btnTestQr: MaterialButton
    private lateinit var btnClearHistory: MaterialButton
    private lateinit var tvHistoryEmpty: TextView
    private lateinit var rvHistory: RecyclerView

    private lateinit var switchVolumeChord: MaterialSwitch
    private lateinit var switchAutoCopy: MaterialSwitch
    private lateinit var switchHaptics: MaterialSwitch
    private lateinit var switchSaveHistory: MaterialSwitch

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        prefs = ScreenQRPrefs(this)
        historyStore = ScanHistoryStore(this)
        appUpdater = AppUpdater(this)

        bindViews()
        setupHistoryRecycler()
        setupControls()

        // Silent background OTA check on launch
        checkForUpdates(userInitiated = false)
    }

    override fun onResume() {
        super.onResume()
        refreshServiceStatus()
        refreshHistory()
        resumePendingApkInstallIfAllowed()
    }

    override fun onDestroy() {
        historyStore.close()
        super.onDestroy()
    }

    private fun bindViews() {
        tvAppVersion = findViewById(R.id.tvAppVersion)
        statusBanner = findViewById(R.id.statusBanner)
        tvOverallStatus = findViewById(R.id.tvOverallStatus)
        updateBannerCard = findViewById(R.id.updateBannerCard)
        tvUpdateBannerTitle = findViewById(R.id.tvUpdateBannerTitle)
        tvUpdateBannerNotes = findViewById(R.id.tvUpdateBannerNotes)
        progressUpdateDownload = findViewById(R.id.progressUpdateDownload)
        btnInstallUpdate = findViewById(R.id.btnInstallUpdate)
        btnDismissUpdate = findViewById(R.id.btnDismissUpdate)
        tvUpdateCardVersion = findViewById(R.id.tvUpdateCardVersion)
        tvUpdateStatus = findViewById(R.id.tvUpdateStatus)
        btnCheckUpdates = findViewById(R.id.btnCheckUpdates)
        tvAccessibilityBadge = findViewById(R.id.tvAccessibilityBadge)

        val versionBadge = getString(R.string.update_version_current, BuildConfig.VERSION_NAME)
        tvAppVersion.text = versionBadge
        tvUpdateCardVersion.text = versionBadge
        tvAccessibilityDesc = findViewById(R.id.tvAccessibilityDesc)
        btnAddQuickTile = findViewById(R.id.btnAddQuickTile)
        btnEnableAccessibility = findViewById(R.id.btnEnableAccessibility)
        btnScanNow = findViewById(R.id.btnScanNow)
        btnTestQr = findViewById(R.id.btnTestQr)
        btnClearHistory = findViewById(R.id.btnClearHistory)
        tvHistoryEmpty = findViewById(R.id.tvHistoryEmpty)
        rvHistory = findViewById(R.id.rvHistory)

        switchVolumeChord = findViewById(R.id.switchVolumeChord)
        switchAutoCopy = findViewById(R.id.switchAutoCopy)
        switchHaptics = findViewById(R.id.switchHaptics)
        switchSaveHistory = findViewById(R.id.switchSaveHistory)
    }

    private fun setupHistoryRecycler() {
        historyAdapter = HistoryAdapter(
            onItemClick = { entry ->
                ResultBottomSheetActivity.launchRaw(
                    context = this,
                    rawTexts = listOf(entry.rawText),
                    elapsedMs = 0L,
                    recordHistory = false,
                )
            },
            onCopyClick = { entry ->
                ClipboardHelper.copyText(this, entry.title, entry.rawText, sensitive = false)
                Toast.makeText(this, R.string.toast_copied, Toast.LENGTH_SHORT).show()
            },
            onDeleteClick = { entry ->
                historyStore.delete(entry.id)
                refreshHistory()
            },
        )
        rvHistory.layoutManager = LinearLayoutManager(this)
        rvHistory.adapter = historyAdapter
    }

    private fun setupControls() {
        // Initialize switch values from persistent preferences
        switchVolumeChord.isChecked = prefs.volumeChordEnabled
        switchAutoCopy.isChecked = prefs.autoCopyEnabled
        switchHaptics.isChecked = prefs.hapticsEnabled
        switchSaveHistory.isChecked = prefs.saveHistoryEnabled

        switchVolumeChord.setOnCheckedChangeListener { _, isChecked ->
            prefs.volumeChordEnabled = isChecked
            ScreenQRAccessibilityService.syncFlagsIfRunning()
        }
        switchAutoCopy.setOnCheckedChangeListener { _, isChecked ->
            prefs.autoCopyEnabled = isChecked
        }
        switchHaptics.setOnCheckedChangeListener { _, isChecked ->
            prefs.hapticsEnabled = isChecked
        }
        switchSaveHistory.setOnCheckedChangeListener { _, isChecked ->
            prefs.saveHistoryEnabled = isChecked
        }

        // Step 1: 1-tap Quick Settings Tile registration (Android 13+) or guided hint
        btnAddQuickTile.setOnClickListener { requestAddQuickSettingsTile() }

        // Step 2: 1-tap open Accessibility Settings
        btnEnableAccessibility.setOnClickListener {
            startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
        }

        // Direct Scan Now action
        btnScanNow.setOnClickListener {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R && ScreenQRAccessibilityService.isRunning()) {
                ScreenQRAccessibilityService.triggerInstantScan(this, dismissShade = false)
            } else {
                startActivity(Intent(this, MediaProjectionCaptureActivity::class.java))
            }
        }

        // Render live on-screen Test QR dialog
        btnTestQr.setOnClickListener { showTestQrDialog() }

        btnClearHistory.setOnClickListener {
            historyStore.clearAll()
            refreshHistory()
            Toast.makeText(this, R.string.history_cleared, Toast.LENGTH_SHORT).show()
        }

        // Native OTA update controls
        btnCheckUpdates.setOnClickListener {
            checkForUpdates(userInitiated = true)
        }
        btnInstallUpdate.setOnClickListener {
            val info = availableUpdate ?: return@setOnClickListener
            downloadAndInstallUpdate(info)
        }
        btnDismissUpdate.setOnClickListener {
            updateBannerCard.visibility = View.GONE
        }
    }

    private fun checkForUpdates(userInitiated: Boolean) {
        if (isUpdateBusy) return
        isUpdateBusy = true
        btnCheckUpdates.isEnabled = false
        if (userInitiated) {
            tvUpdateStatus.text = getString(R.string.update_status_checking)
        }

        lifecycleScope.launch {
            try {
                val info = appUpdater.checkForUpdate()
                if (info.isUpdateAvailable) {
                    if (availableUpdate?.latestVersion != info.latestVersion) {
                        pendingInstallApk = null
                    }
                    availableUpdate = info
                    tvUpdateBannerTitle.text = getString(R.string.update_status_available, info.latestVersion)
                    tvUpdateBannerNotes.text = info.releaseNotes.ifBlank {
                        getString(R.string.update_status_idle)
                    }
                    tvUpdateStatus.text = getString(R.string.update_status_available, info.latestVersion)
                    progressUpdateDownload.visibility = View.GONE
                    updateBannerCard.visibility = View.VISIBLE
                } else {
                    availableUpdate = null
                    updateBannerCard.visibility = View.GONE
                    tvUpdateStatus.text = getString(R.string.update_status_up_to_date, BuildConfig.VERSION_NAME)
                    if (userInitiated) {
                        Toast.makeText(this@MainActivity, R.string.toast_update_up_to_date, Toast.LENGTH_SHORT).show()
                    }
                }
            } catch (_: Throwable) {
                if (userInitiated) {
                    tvUpdateStatus.text = getString(R.string.update_status_failed)
                    Toast.makeText(this@MainActivity, R.string.toast_update_check_failed, Toast.LENGTH_SHORT).show()
                }
            } finally {
                isUpdateBusy = false
                btnCheckUpdates.isEnabled = true
            }
        }
    }

    private fun downloadAndInstallUpdate(info: AppUpdateInfo) {
        if (isUpdateBusy) return
        if (info.apkUrl.isBlank()) {
            Toast.makeText(this, R.string.toast_update_no_apk, Toast.LENGTH_LONG).show()
            return
        }

        // If already downloaded & verified on disk, install directly
        val existingApk = pendingInstallApk
        if (existingApk != null && existingApk.exists()) {
            launchVerifiedApk(existingApk)
            return
        }

        isUpdateBusy = true
        btnInstallUpdate.isEnabled = false
        btnCheckUpdates.isEnabled = false
        progressUpdateDownload.visibility = View.VISIBLE
        progressUpdateDownload.isIndeterminate = true
        tvUpdateStatus.text = getString(R.string.update_status_downloading, 0)

        lifecycleScope.launch {
            try {
                val verifiedApk = appUpdater.downloadAndVerifyApk(
                    info = info,
                    onProgress = { downloaded, total ->
                        runOnUiThread {
                            if (total > 0L) {
                                val pct = ((downloaded * 100L) / total).toInt().coerceIn(0, 100)
                                progressUpdateDownload.isIndeterminate = false
                                progressUpdateDownload.setProgressCompat(pct, true)
                                tvUpdateStatus.text = if (pct >= 100) {
                                    getString(R.string.update_status_verifying)
                                } else {
                                    getString(R.string.update_status_downloading, pct)
                                }
                            }
                        }
                    },
                )
                pendingInstallApk = verifiedApk
                progressUpdateDownload.visibility = View.GONE
                launchVerifiedApk(verifiedApk)
            } catch (_: UpdateVerificationException) {
                progressUpdateDownload.visibility = View.GONE
                tvUpdateStatus.text = getString(R.string.toast_update_sha_failed)
                Toast.makeText(this@MainActivity, R.string.toast_update_sha_failed, Toast.LENGTH_LONG).show()
            } catch (_: Throwable) {
                progressUpdateDownload.visibility = View.GONE
                tvUpdateStatus.text = getString(R.string.update_status_failed)
                Toast.makeText(this@MainActivity, R.string.toast_update_install_failed, Toast.LENGTH_LONG).show()
            } finally {
                isUpdateBusy = false
                btnInstallUpdate.isEnabled = true
                btnCheckUpdates.isEnabled = true
            }
        }
    }

    private fun launchVerifiedApk(apkFile: File) {
        when (val result = appUpdater.launchApkInstaller(apkFile)) {
            is InstallLaunchResult.Launched -> {
                awaitingInstallPermission = false
            }
            is InstallLaunchResult.PermissionRequired -> {
                awaitingInstallPermission = true
                MaterialAlertDialogBuilder(this)
                    .setTitle(R.string.update_permission_title)
                    .setMessage(R.string.update_permission_message)
                    .setPositiveButton(R.string.btn_open_install_settings) { _, _ ->
                        startActivity(result.settingsIntent)
                    }
                    .setNegativeButton(R.string.btn_cancel) { _, _ ->
                        awaitingInstallPermission = false
                    }
                    .show()
            }
            is InstallLaunchResult.Failed -> {
                awaitingInstallPermission = false
                Toast.makeText(this, R.string.toast_update_install_failed, Toast.LENGTH_LONG).show()
            }
        }
    }

    private fun resumePendingApkInstallIfAllowed() {
        val apk = pendingInstallApk ?: return
        if (!awaitingInstallPermission) return
        if (AppUpdater.canInstallPackages(this) && apk.exists()) {
            awaitingInstallPermission = false
            launchVerifiedApk(apk)
        }
    }

    private fun requestAddQuickSettingsTile() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            val statusBarManager = getSystemService(StatusBarManager::class.java)
            if (statusBarManager != null) {
                statusBarManager.requestAddTileService(
                    ComponentName(this, ScreenQRTileService::class.java),
                    getString(R.string.qs_tile_label),
                    Icon.createWithResource(this, R.drawable.ic_qs_scan_qr),
                    mainExecutor,
                ) { resultCode ->
                    val msgRes = when (resultCode) {
                        StatusBarManager.TILE_ADD_REQUEST_RESULT_TILE_ADDED -> R.string.tile_added_success
                        StatusBarManager.TILE_ADD_REQUEST_RESULT_TILE_ALREADY_ADDED -> R.string.tile_already_added
                        else -> R.string.tile_add_manual_hint
                    }
                    Toast.makeText(this, msgRes, Toast.LENGTH_LONG).show()
                }
                return
            }
        }

        MaterialAlertDialogBuilder(this)
            .setTitle(R.string.step_tile_title)
            .setMessage(R.string.tile_add_manual_hint)
            .setPositiveButton(R.string.btn_close, null)
            .show()
    }

    private fun refreshServiceStatus() {
        val isApi30Plus = Build.VERSION.SDK_INT >= Build.VERSION_CODES.R
        val accessibilityActive = ScreenQRAccessibilityService.isRunning() ||
            ScreenQRAccessibilityService.isEnabledInSettings(this)

        if (!isApi30Plus) {
            tvAccessibilityBadge.text = getString(R.string.badge_fallback)
            tvAccessibilityBadge.setBackgroundResource(R.drawable.bg_pill_cyan)
            tvAccessibilityBadge.setTextColor(ContextCompat.getColor(this, R.color.sqr_cyan))
            tvAccessibilityDesc.text = getString(R.string.step_accessibility_legacy_desc)
            btnEnableAccessibility.visibility = View.GONE
            switchVolumeChord.isEnabled = false

            statusBanner.setBackgroundResource(R.drawable.bg_badge_safe)
            tvOverallStatus.text = getString(R.string.status_ready)
            return
        }

        btnEnableAccessibility.visibility = View.VISIBLE
        switchVolumeChord.isEnabled = true

        if (accessibilityActive) {
            tvAccessibilityBadge.text = getString(R.string.badge_enabled)
            tvAccessibilityBadge.setBackgroundResource(R.drawable.bg_badge_safe)
            tvAccessibilityBadge.setTextColor(ContextCompat.getColor(this, R.color.sqr_emerald))
            btnEnableAccessibility.text = getString(R.string.btn_manage_accessibility)

            statusBanner.setBackgroundResource(R.drawable.bg_badge_safe)
            tvOverallStatus.text = getString(R.string.status_ready)
        } else {
            tvAccessibilityBadge.text = getString(R.string.badge_disabled)
            tvAccessibilityBadge.setBackgroundResource(R.drawable.bg_badge_caution)
            tvAccessibilityBadge.setTextColor(ContextCompat.getColor(this, R.color.sqr_caution))
            btnEnableAccessibility.text = getString(R.string.btn_enable_accessibility)

            statusBanner.setBackgroundResource(R.drawable.bg_badge_caution)
            tvOverallStatus.text = getString(R.string.status_setup_needed)
        }

        ScreenQRTileService.requestRefresh(this)
    }

    private fun refreshHistory() {
        val entries = historyStore.listRecent(50)
        historyAdapter.submitList(entries)
        tvHistoryEmpty.visibility = if (entries.isEmpty()) View.VISIBLE else View.GONE
        btnClearHistory.visibility = if (entries.isEmpty()) View.GONE else View.VISIBLE
    }

    private fun showTestQrDialog() {
        val dialogView = LayoutInflater.from(this).inflate(R.layout.dialog_test_qr, null)
        val ivTestQr = dialogView.findViewById<ImageView>(R.id.ivTestQr)
        val btnDecodeSelf = dialogView.findViewById<MaterialButton>(R.id.btnDecodeTestQr)

        val testPayload = "https://screenqr.app/demo?platform=android&ok=1"
        val qrBitmap = QrDecoder.encodeToBitmap(testPayload, 512)
        ivTestQr.setImageBitmap(qrBitmap)

        val dialog = MaterialAlertDialogBuilder(this)
            .setView(dialogView)
            .setNegativeButton(R.string.btn_close, null)
            .create()

        btnDecodeSelf.setOnClickListener {
            if (qrBitmap.isRecycled) return@setOnClickListener
            val snapshot = qrBitmap.copy(qrBitmap.config ?: android.graphics.Bitmap.Config.ARGB_8888, false)
            dialog.dismiss()
            lifecycleScope.launch {
                val summary = withContext(Dispatchers.Default) {
                    try {
                        QrDecoder.decodeBitmap(snapshot, deep = false)
                    } finally {
                        if (!snapshot.isRecycled) snapshot.recycle()
                    }
                }
                if (summary.detections.isNotEmpty()) {
                    ResultBottomSheetActivity.launch(
                        context = this@MainActivity,
                        detections = summary.detections,
                        elapsedMs = summary.elapsedMs,
                    )
                } else {
                    Toast.makeText(this@MainActivity, R.string.toast_no_qr_found, Toast.LENGTH_SHORT).show()
                }
            }
        }

        dialog.setOnDismissListener {
            ivTestQr.setImageDrawable(null)
            if (!qrBitmap.isRecycled) {
                qrBitmap.recycle()
            }
        }
        dialog.show()
    }

    private class HistoryAdapter(
        private val onItemClick: (HistoryEntry) -> Unit,
        private val onCopyClick: (HistoryEntry) -> Unit,
        private val onDeleteClick: (HistoryEntry) -> Unit,
    ) : RecyclerView.Adapter<HistoryAdapter.ViewHolder>() {

        private var items: List<HistoryEntry> = emptyList()

        fun submitList(newItems: List<HistoryEntry>) {
            items = newItems
            notifyDataSetChanged()
        }

        override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): ViewHolder {
            val view = LayoutInflater.from(parent.context)
                .inflate(R.layout.item_history_row, parent, false)
            return ViewHolder(view)
        }

        override fun onBindViewHolder(holder: ViewHolder, position: Int) {
            holder.bind(items[position])
        }

        override fun getItemCount(): Int = items.size

        inner class ViewHolder(itemView: View) : RecyclerView.ViewHolder(itemView) {
            private val tvKind: TextView = itemView.findViewById(R.id.tvItemKind)
            private val tvTime: TextView = itemView.findViewById(R.id.tvItemTime)
            private val tvTitle: TextView = itemView.findViewById(R.id.tvItemTitle)
            private val tvSubtitle: TextView = itemView.findViewById(R.id.tvItemSubtitle)
            private val btnCopy: ImageButton = itemView.findViewById(R.id.btnItemCopy)
            private val btnDelete: ImageButton = itemView.findViewById(R.id.btnItemDelete)

            fun bind(entry: HistoryEntry) {
                tvKind.text = entry.kind.name
                tvTime.text = DateFormat.getTimeFormat(itemView.context).format(Date(entry.timestampMs))
                tvTitle.text = entry.title
                tvSubtitle.text = entry.subtitle

                itemView.setOnClickListener { onItemClick(entry) }
                btnCopy.setOnClickListener { onCopyClick(entry) }
                btnDelete.setOnClickListener { onDeleteClick(entry) }
            }
        }
    }
}
