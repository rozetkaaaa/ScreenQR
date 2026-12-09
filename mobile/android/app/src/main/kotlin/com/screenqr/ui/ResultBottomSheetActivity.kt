package com.screenqr.ui

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.content.res.ColorStateList
import android.net.Uri
import android.net.wifi.WifiNetworkSuggestion
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.util.TypedValue
import android.view.View
import android.view.animation.DecelerateInterpolator
import android.widget.FrameLayout
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.google.android.material.button.MaterialButton
import com.google.android.material.chip.Chip
import com.google.android.material.chip.ChipGroup
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.screenqr.R
import com.screenqr.core.ClipboardHelper
import com.screenqr.core.ParsedPayload
import com.screenqr.core.PayloadKind
import com.screenqr.core.PayloadParser
import com.screenqr.core.PrimaryAction
import com.screenqr.core.QrDetection
import com.screenqr.core.RiskLevel
import com.screenqr.core.ScanHistoryStore
import com.screenqr.core.ScreenQRPrefs
import java.net.URI

/**
 * Quiet Glass Material 3 Bottom Sheet overlay displaying decoded QR code(s):
 * - Zero redundant domain lines (domain shown once as hero, quiet path/detail line below)
 * - Compact monochrome chip switcher when multiple QR codes are detected
 * - Quiet Security Shield banner shown ONLY on CAUTION / DANGER payloads
 * - Monochrome pill primary CTA with 1-tap SBP/Wi-Fi/URL actions
 */
class ResultBottomSheetActivity : AppCompatActivity() {

    private lateinit var prefs: ScreenQRPrefs
    private lateinit var historyStore: ScanHistoryStore

    private lateinit var overlayScrim: FrameLayout
    private lateinit var sheetContainer: LinearLayout
    private lateinit var tvKindBadge: TextView
    private lateinit var copiedIndicator: LinearLayout
    private lateinit var tvCopiedBadge: TextView
    private lateinit var tvLatencyBadge: TextView
    private lateinit var tvMultiCount: TextView
    private lateinit var multiQrScroll: HorizontalScrollView
    private lateinit var chipGroupMultiQr: ChipGroup
    private lateinit var securityBanner: LinearLayout
    private lateinit var tvSecurityTitle: TextView
    private lateinit var tvSecurityReasons: TextView
    private lateinit var tvPayloadTitle: TextView
    private lateinit var tvPayloadSubtitle: TextView
    private lateinit var tvRawPreview: TextView
    private lateinit var btnTogglePassword: MaterialButton
    private lateinit var btnPrimaryAction: MaterialButton
    private lateinit var btnCopy: MaterialButton
    private lateinit var btnShare: MaterialButton
    private lateinit var btnDismiss: MaterialButton

    private var payloads: List<ParsedPayload> = emptyList()
    private var selectedIndex: Int = 0
    private var passwordRevealed: Boolean = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_result_bottom_sheet)

        prefs = ScreenQRPrefs(this)
        historyStore = ScanHistoryStore(this)

        bindViews()
        setupListeners()
        handleIntent(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleIntent(intent)
    }

    override fun onDestroy() {
        historyStore.close()
        super.onDestroy()
    }

    private fun bindViews() {
        overlayScrim = findViewById(R.id.overlayScrim)
        sheetContainer = findViewById(R.id.sheetContainer)
        tvKindBadge = findViewById(R.id.tvKindBadge)
        copiedIndicator = findViewById(R.id.copiedIndicator)
        tvCopiedBadge = findViewById(R.id.tvCopiedBadge)
        tvLatencyBadge = findViewById(R.id.tvLatencyBadge)
        tvMultiCount = findViewById(R.id.tvMultiCount)
        multiQrScroll = findViewById(R.id.multiQrScroll)
        chipGroupMultiQr = findViewById(R.id.chipGroupMultiQr)
        securityBanner = findViewById(R.id.securityBanner)
        tvSecurityTitle = findViewById(R.id.tvSecurityTitle)
        tvSecurityReasons = findViewById(R.id.tvSecurityReasons)
        tvPayloadTitle = findViewById(R.id.tvPayloadTitle)
        tvPayloadSubtitle = findViewById(R.id.tvPayloadSubtitle)
        tvRawPreview = findViewById(R.id.tvRawPreview)
        btnTogglePassword = findViewById(R.id.btnTogglePassword)
        btnPrimaryAction = findViewById(R.id.btnPrimaryAction)
        btnCopy = findViewById(R.id.btnCopy)
        btnShare = findViewById(R.id.btnShare)
        btnDismiss = findViewById(R.id.btnDismiss)
    }

    private fun setupListeners() {
        overlayScrim.setOnClickListener { finish() }
        btnDismiss.setOnClickListener { finish() }

        btnPrimaryAction.setOnClickListener {
            currentPayload()?.let { executePrimaryAction(it) }
        }

        btnCopy.setOnClickListener {
            currentPayload()?.let { payload ->
                val textToCopy = if (payload.kind == PayloadKind.WIFI && !payload.fields["password"].isNullOrEmpty()) {
                    payload.fields["password"]!!
                } else {
                    payload.raw
                }
                val copied = ClipboardHelper.copyText(
                    context = this,
                    label = payload.title,
                    text = textToCopy,
                    sensitive = payload.isSensitive || payload.kind == PayloadKind.WIFI,
                )
                if (copied) {
                    setCopiedVisible(true)
                    Toast.makeText(this, R.string.toast_copied, Toast.LENGTH_SHORT).show()
                }
            }
        }

        btnShare.setOnClickListener {
            currentPayload()?.let { payload ->
                val shareIntent = Intent(Intent.ACTION_SEND).apply {
                    type = "text/plain"
                    putExtra(Intent.EXTRA_TEXT, payload.raw)
                }
                startActivity(Intent.createChooser(shareIntent, getString(R.string.btn_share)))
            }
        }

        btnTogglePassword.setOnClickListener {
            passwordRevealed = !passwordRevealed
            currentPayload()?.let { renderRawPreview(it) }
        }
    }

    private fun handleIntent(intent: Intent?) {
        val rawTexts = intent?.getStringArrayListExtra(EXTRA_RAW_TEXTS).orEmpty()
        val elapsedMs = intent?.getLongExtra(EXTRA_ELAPSED_MS, 0L) ?: 0L
        val recordHistory = intent?.getBooleanExtra(EXTRA_RECORD_HISTORY, true) ?: true

        if (rawTexts.isEmpty()) {
            finish()
            return
        }

        val lang = PayloadParser.defaultLang()
        payloads = rawTexts.map { PayloadParser.parse(it, lang) }
        selectedIndex = 0
        passwordRevealed = false

        if (elapsedMs > 0L) {
            tvLatencyBadge.text = getString(R.string.result_latency_ms, elapsedMs)
            tvLatencyBadge.visibility = View.VISIBLE
        } else {
            tvLatencyBadge.visibility = View.GONE
        }

        // Persist non-sensitive payloads to local SQLite history
        if (recordHistory && prefs.saveHistoryEnabled) {
            payloads.forEach { historyStore.add(it, allowSensitive = false) }
        }

        // Auto-copy first non-sensitive QR code when enabled
        val first = payloads.first()
        if (prefs.autoCopyEnabled && !first.isSensitive) {
            val copied = ClipboardHelper.copyText(this, first.title, first.raw, sensitive = false)
            setCopiedVisible(copied)
        } else {
            setCopiedVisible(false)
        }

        populateMultiQrChips()
        renderSelectedPayload()
        animateSheetIn()
    }

    private fun setCopiedVisible(visible: Boolean) {
        copiedIndicator.visibility = if (visible) View.VISIBLE else View.GONE
        tvCopiedBadge.visibility = if (visible) View.VISIBLE else View.GONE
    }

    private fun populateMultiQrChips() {
        chipGroupMultiQr.removeAllViews()
        if (payloads.size <= 1) {
            multiQrScroll.visibility = View.GONE
            tvMultiCount.visibility = View.GONE
            return
        }

        multiQrScroll.visibility = View.VISIBLE
        tvMultiCount.visibility = View.VISIBLE
        tvMultiCount.text = getString(R.string.result_multi_count, payloads.size)

        val bgColors = ContextCompat.getColorStateList(this, R.color.selector_chip_bg)
        val textColors = ContextCompat.getColorStateList(this, R.color.selector_chip_text)
        val strokeColors = ContextCompat.getColorStateList(this, R.color.selector_chip_stroke)
        val strokePx = dpToPxFloat(1f)
        val radiusPx = dpToPxFloat(16f)
        val minHeightPx = dpToPxFloat(30f)

        payloads.forEachIndexed { index, payload ->
            val chip = Chip(this).apply {
                id = View.generateViewId()
                isCheckable = true
                isChecked = index == selectedIndex
                isCheckedIconVisible = false
                setEnsureMinTouchTargetSize(false)
                chipBackgroundColor = bgColors
                setTextColor(textColors)
                chipStrokeColor = strokeColors
                chipStrokeWidth = strokePx
                chipCornerRadius = radiusPx
                chipMinHeight = minHeightPx
                textSize = 12f
                text = getString(R.string.chip_qr_index, index + 1, formatKindLabel(payload.kind))
                setOnClickListener {
                    selectedIndex = index
                    passwordRevealed = false
                    renderSelectedPayload()
                }
            }
            chipGroupMultiQr.addView(chip)
        }
    }

    private fun renderSelectedPayload() {
        val payload = currentPayload() ?: return
        tvKindBadge.text = formatKindLabel(payload.kind)

        val heroTitle = formatHeroTitle(payload)
        tvPayloadTitle.text = heroTitle

        val quietSubtitle = formatQuietSubtitle(payload, heroTitle)
        if (quietSubtitle.isNullOrBlank()) {
            tvPayloadSubtitle.visibility = View.GONE
        } else {
            tvPayloadSubtitle.text = quietSubtitle
            tvPayloadSubtitle.visibility = View.VISIBLE
        }

        renderSecurityBanner(payload)
        renderRawPreview(payload)
        renderPrimaryButton(payload)
    }

    /**
     * Produces a crisp single-line hero headline without redundant kind prefixes.
     */
    private fun formatHeroTitle(payload: ParsedPayload): String = when (payload.kind) {
        PayloadKind.WIFI -> payload.fields["ssid"].orEmpty().ifBlank { payload.title }
        else -> payload.title
    }

    /**
     * Produces at most ONE quiet secondary line with ZERO redundant domain repetition.
     */
    private fun formatQuietSubtitle(payload: ParsedPayload, heroTitle: String): String? = when (payload.kind) {
        PayloadKind.URL -> {
            if (payload.riskLevel == RiskLevel.DANGER && payload.fields["host"].isNullOrEmpty()) {
                // Non-HTTP dangerous URI (e.g. javascript:, data:) — shown once in raw box + security banner
                null
            } else {
                extractCleanUrlPath(payload.raw)
            }
        }
        PayloadKind.MESSENGER -> {
            val host = runCatching { URI(payload.raw).host?.lowercase() }.getOrNull().orEmpty()
            host.takeIf { it.isNotEmpty() && !heroTitle.contains(it, ignoreCase = true) }
        }
        PayloadKind.SBP -> {
            payload.fields["host"].orEmpty().ifBlank { null }
        }
        PayloadKind.TEXT -> {
            payload.subtitle.takeIf { it.isNotBlank() && it != heroTitle }
        }
        else -> {
            payload.subtitle.takeIf { it.isNotBlank() && !it.equals(heroTitle, ignoreCase = true) }
        }
    }

    /**
     * Extracts ONLY the path, query, and fragment from a URL so the domain shown in the hero
     * headline is never repeated a second time.
     */
    private fun extractCleanUrlPath(rawUrl: String): String? {
        val uri = runCatching { URI(rawUrl.trim()) }.getOrNull()
            ?: runCatching { URI(rawUrl.trim().replace(" ", "%20")) }.getOrNull()
            ?: return null

        val path = uri.rawPath.orEmpty()
        val query = uri.rawQuery.orEmpty()
        val fragment = uri.rawFragment.orEmpty()

        val tail = buildString {
            if (path.isNotEmpty() && path != "/") {
                append(path)
            }
            if (query.isNotEmpty()) {
                if (isEmpty()) append('/')
                append('?').append(query)
            }
            if (fragment.isNotEmpty()) {
                append('#').append(fragment)
            }
        }
        return tail.ifEmpty { null }
    }

    /**
     * Quiet Security Shield banner: strictly shown ONLY when riskLevel is CAUTION or DANGER.
     * Safe payloads stay completely uncluttered.
     */
    private fun renderSecurityBanner(payload: ParsedPayload) {
        if (payload.riskLevel == RiskLevel.SAFE) {
            securityBanner.visibility = View.GONE
            return
        }

        securityBanner.visibility = View.VISIBLE
        when (payload.riskLevel) {
            RiskLevel.CAUTION -> {
                securityBanner.setBackgroundResource(R.drawable.bg_badge_caution)
                tvSecurityTitle.setTextColor(ContextCompat.getColor(this, R.color.sqr_caution))
                tvSecurityTitle.text = getString(R.string.risk_caution_label)
            }
            RiskLevel.DANGER -> {
                securityBanner.setBackgroundResource(R.drawable.bg_badge_danger)
                tvSecurityTitle.setTextColor(ContextCompat.getColor(this, R.color.sqr_danger))
                tvSecurityTitle.text = getString(R.string.risk_danger_label)
            }
            RiskLevel.SAFE -> Unit
        }

        if (payload.riskReasons.isNotEmpty()) {
            tvSecurityReasons.text = payload.riskReasons.joinToString("\n• ", prefix = "• ")
            tvSecurityReasons.visibility = View.VISIBLE
        } else {
            tvSecurityReasons.visibility = View.GONE
        }
    }

    /**
     * Shows the monospace detail box ONLY when it adds non-redundant value
     * (Wi-Fi masked password, 2FA OTP details, GOST bank details, full crypto address,
     * multi-line text, or caution/danger raw URI inspection).
     */
    private fun renderRawPreview(payload: ParsedPayload) {
        val wifiPassword = payload.fields["password"].orEmpty()
        if (payload.kind == PayloadKind.WIFI && wifiPassword.isNotEmpty()) {
            btnTogglePassword.visibility = View.VISIBLE
            btnTogglePassword.text = getString(
                if (passwordRevealed) R.string.btn_hide_password else R.string.btn_reveal_password,
            )
            tvRawPreview.visibility = View.VISIBLE
            tvRawPreview.text = if (passwordRevealed) {
                wifiPassword
            } else {
                "••••••••"
            }
            return
        }

        btnTogglePassword.visibility = View.GONE

        val showDetailBox = when (payload.kind) {
            PayloadKind.OTP,
            PayloadKind.RUSSIAN_BANK,
            PayloadKind.CRYPTO -> true
            PayloadKind.TEXT -> payload.raw.contains('\n') || payload.raw.length > 80
            PayloadKind.URL,
            PayloadKind.MESSENGER,
            PayloadKind.SBP -> payload.riskLevel != RiskLevel.SAFE
            else -> false
        }

        if (showDetailBox) {
            tvRawPreview.text = payload.displayPreview
            tvRawPreview.visibility = View.VISIBLE
        } else {
            tvRawPreview.visibility = View.GONE
        }
    }

    private fun renderPrimaryButton(payload: ParsedPayload) {
        val labelRes = when (payload.primaryAction) {
            PrimaryAction.OPEN_URL -> R.string.btn_open
            PrimaryAction.CONNECT_WIFI -> R.string.btn_connect_wifi
            PrimaryAction.OPEN_SBP -> R.string.btn_open_sbp
            PrimaryAction.COPY_TEXT -> R.string.btn_copy
            PrimaryAction.OPEN_MAILTO -> R.string.btn_email
            PrimaryAction.CALL_PHONE -> R.string.btn_call
            PrimaryAction.SEND_SMS -> R.string.btn_send_sms
            PrimaryAction.OPEN_MAP -> R.string.btn_open_map
            PrimaryAction.OPEN_MESSENGER -> R.string.btn_open_messenger
        }
        btnPrimaryAction.text = getString(labelRes)

        val isDangerousLink = payload.riskLevel == RiskLevel.DANGER &&
            (payload.primaryAction == PrimaryAction.OPEN_URL ||
                payload.primaryAction == PrimaryAction.OPEN_MESSENGER ||
                payload.primaryAction == PrimaryAction.OPEN_SBP)

        if (isDangerousLink) {
            btnPrimaryAction.backgroundTintList =
                ColorStateList.valueOf(ContextCompat.getColor(this, R.color.sqr_danger_soft))
            btnPrimaryAction.setTextColor(ContextCompat.getColor(this, R.color.sqr_danger))
            btnPrimaryAction.strokeColor =
                ColorStateList.valueOf(ContextCompat.getColor(this, R.color.sqr_danger_border))
            btnPrimaryAction.strokeWidth = dpToPxInt(1f)
        } else {
            btnPrimaryAction.backgroundTintList =
                ColorStateList.valueOf(ContextCompat.getColor(this, R.color.sqr_cta_bg))
            btnPrimaryAction.setTextColor(ContextCompat.getColor(this, R.color.sqr_cta_text))
            btnPrimaryAction.strokeWidth = 0
        }
    }

    private fun executePrimaryAction(payload: ParsedPayload) {
        when (payload.primaryAction) {
            PrimaryAction.OPEN_URL,
            PrimaryAction.OPEN_MESSENGER -> openUrlWithSecurityCheck(payload)

            PrimaryAction.OPEN_SBP -> openSbpPayment(payload)
            PrimaryAction.CONNECT_WIFI -> connectWifi(payload)

            PrimaryAction.OPEN_MAILTO -> {
                val email = payload.fields["email"].orEmpty()
                val intent = Intent(Intent.ACTION_SENDTO, Uri.parse("mailto:$email")).apply {
                    payload.fields["subject"]?.let { putExtra(Intent.EXTRA_SUBJECT, it) }
                    payload.fields["body"]?.let { putExtra(Intent.EXTRA_TEXT, it) }
                }
                launchExternalIntent(intent)
            }

            PrimaryAction.CALL_PHONE -> {
                val phone = payload.fields["phone"].orEmpty()
                launchExternalIntent(Intent(Intent.ACTION_DIAL, Uri.parse("tel:${Uri.encode(phone)}")))
            }

            PrimaryAction.SEND_SMS -> {
                val phone = payload.fields["phone"].orEmpty()
                val intent = Intent(Intent.ACTION_SENDTO, Uri.parse("smsto:${Uri.encode(phone)}")).apply {
                    payload.fields["body"]?.let { putExtra("sms_body", it) }
                }
                launchExternalIntent(intent)
            }

            PrimaryAction.OPEN_MAP -> {
                launchExternalIntent(Intent(Intent.ACTION_VIEW, Uri.parse(payload.raw)))
            }

            PrimaryAction.COPY_TEXT -> {
                ClipboardHelper.copyText(this, payload.title, payload.raw, sensitive = payload.isSensitive)
                setCopiedVisible(true)
                Toast.makeText(this, R.string.toast_copied, Toast.LENGTH_SHORT).show()
            }
        }
    }

    private fun openUrlWithSecurityCheck(payload: ParsedPayload) {
        if (payload.riskLevel == RiskLevel.DANGER) {
            val details = payload.riskReasons.joinToString("\n• ", prefix = "• ")
            MaterialAlertDialogBuilder(this)
                .setTitle(R.string.danger_confirm_title)
                .setMessage(getString(R.string.danger_confirm_message, details))
                .setNegativeButton(R.string.btn_cancel, null)
                .setPositiveButton(R.string.danger_confirm_open) { _, _ ->
                    launchExternalIntent(Intent(Intent.ACTION_VIEW, Uri.parse(payload.raw)))
                }
                .show()
            return
        }
        launchExternalIntent(Intent(Intent.ACTION_VIEW, Uri.parse(payload.raw)))
    }

    private fun openSbpPayment(payload: ParsedPayload) {
        if (payload.riskLevel == RiskLevel.DANGER) {
            openUrlWithSecurityCheck(payload)
            return
        }
        // Android automatically resolves https://qr.nspk.ru/... to installed Russian banking apps
        val intent = Intent(Intent.ACTION_VIEW, Uri.parse(payload.raw)).apply {
            addCategory(Intent.CATEGORY_BROWSABLE)
        }
        launchExternalIntent(intent)
    }

    private fun connectWifi(payload: ParsedPayload) {
        val ssid = payload.fields["ssid"].orEmpty()
        val password = payload.fields["password"].orEmpty()
        val security = payload.fields["security"].orEmpty()
        val hidden = payload.fields["hidden"].equals("true", ignoreCase = true)

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R && ssid.isNotEmpty()) {
            val suggestion = runCatching {
                val builder = WifiNetworkSuggestion.Builder()
                    .setSsid(ssid)
                    .setIsHiddenSsid(hidden)
                if (password.isNotEmpty() && security != "OPEN") {
                    builder.setWpa2Passphrase(password)
                }
                builder.build()
            }.getOrNull()

            if (suggestion != null) {
                val intent = Intent(Settings.ACTION_WIFI_ADD_NETWORKS).apply {
                    putParcelableArrayListExtra(Settings.EXTRA_WIFI_NETWORK_LIST, arrayListOf(suggestion))
                }
                if (launchExternalIntent(intent)) {
                    Toast.makeText(this, R.string.toast_wifi_suggestion_sent, Toast.LENGTH_SHORT).show()
                    return
                }
            }
        }

        // Android 7–10 fallback: copy Wi-Fi password privately and open system Wi-Fi settings
        if (password.isNotEmpty()) {
            ClipboardHelper.copyText(this, ssid, password, sensitive = true)
        }
        Toast.makeText(this, R.string.toast_wifi_copied_open_settings, Toast.LENGTH_LONG).show()
        launchExternalIntent(Intent(Settings.ACTION_WIFI_SETTINGS))
    }

    private fun launchExternalIntent(intent: Intent): Boolean {
        return try {
            startActivity(intent)
            true
        } catch (_: ActivityNotFoundException) {
            Toast.makeText(this, R.string.toast_no_handler_app, Toast.LENGTH_SHORT).show()
            false
        } catch (_: SecurityException) {
            Toast.makeText(this, R.string.toast_no_handler_app, Toast.LENGTH_SHORT).show()
            false
        }
    }

    private fun animateSheetIn() {
        sheetContainer.post {
            sheetContainer.translationY = sheetContainer.height.toFloat().coerceAtLeast(360f)
            sheetContainer.animate()
                .translationY(0f)
                .setDuration(220L)
                .setInterpolator(DecelerateInterpolator())
                .start()
        }
    }

    private fun dpToPxFloat(dp: Float): Float =
        TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, dp, resources.displayMetrics)

    private fun dpToPxInt(dp: Float): Int = dpToPxFloat(dp).toInt()

    private fun currentPayload(): ParsedPayload? = payloads.getOrNull(selectedIndex)

    private fun formatKindLabel(kind: PayloadKind): String = when (kind) {
        PayloadKind.SBP -> "СБП"
        PayloadKind.RUSSIAN_BANK -> "ГОСТ Банк"
        PayloadKind.WIFI -> "Wi-Fi"
        PayloadKind.OTP -> "2FA OTP"
        PayloadKind.URL -> "URL"
        PayloadKind.MESSENGER -> "Chat"
        PayloadKind.VCARD -> "Contact"
        PayloadKind.EMAIL -> "Email"
        PayloadKind.PHONE -> "Phone"
        PayloadKind.SMS -> "SMS"
        PayloadKind.GEO -> "Map"
        PayloadKind.CRYPTO -> "Crypto"
        PayloadKind.TEXT -> "Text"
    }

    companion object {
        const val EXTRA_RAW_TEXTS = "extra_raw_texts"
        const val EXTRA_ELAPSED_MS = "extra_elapsed_ms"
        const val EXTRA_RECORD_HISTORY = "extra_record_history"

        fun launch(
            context: Context,
            detections: List<QrDetection>,
            elapsedMs: Long,
            recordHistory: Boolean = true,
        ) {
            launchRaw(
                context = context,
                rawTexts = detections.map { it.rawText },
                elapsedMs = elapsedMs,
                recordHistory = recordHistory,
            )
        }

        fun launchRaw(
            context: Context,
            rawTexts: List<String>,
            elapsedMs: Long = 0L,
            recordHistory: Boolean = true,
        ) {
            val intent = Intent(context, ResultBottomSheetActivity::class.java).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
                putStringArrayListExtra(EXTRA_RAW_TEXTS, ArrayList(rawTexts))
                putExtra(EXTRA_ELAPSED_MS, elapsedMs)
                putExtra(EXTRA_RECORD_HISTORY, recordHistory)
            }
            context.startActivity(intent)
        }
    }
}
