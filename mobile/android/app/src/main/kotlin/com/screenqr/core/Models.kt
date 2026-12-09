package com.screenqr.core

import java.io.Serializable

enum class UiLang {
    RU,
    EN,
}

enum class PayloadKind {
    URL,
    WIFI,
    SBP,
    RUSSIAN_BANK,
    OTP,
    VCARD,
    EMAIL,
    PHONE,
    SMS,
    GEO,
    MESSENGER,
    CRYPTO,
    TEXT,
}

enum class RiskLevel {
    SAFE,
    CAUTION,
    DANGER,
}

enum class PrimaryAction {
    OPEN_URL,
    CONNECT_WIFI,
    OPEN_SBP,
    COPY_TEXT,
    OPEN_MAILTO,
    CALL_PHONE,
    SEND_SMS,
    OPEN_MAP,
    OPEN_MESSENGER,
}

data class QrBoundingBox(
    val left: Int,
    val top: Int,
    val right: Int,
    val bottom: Int,
) : Serializable {
    val width: Int get() = (right - left).coerceAtLeast(0)
    val height: Int get() = (bottom - top).coerceAtLeast(0)
    val centerX: Int get() = left + width / 2
    val centerY: Int get() = top + height / 2
    val area: Int get() = width * height
}

data class QrDetection(
    val rawText: String,
    val symbology: String,
    val boundingBox: QrBoundingBox,
    val stage: String,
) : Serializable

data class RiskAssessment(
    val level: RiskLevel,
    val reasons: List<String>,
) : Serializable

data class ParsedPayload(
    val kind: PayloadKind,
    val raw: String,
    val title: String,
    val subtitle: String,
    val displayPreview: String,
    val primaryAction: PrimaryAction,
    val fields: Map<String, String> = emptyMap(),
    val riskLevel: RiskLevel = RiskLevel.SAFE,
    val riskReasons: List<String> = emptyList(),
    val isSensitive: Boolean = false,
) : Serializable

data class DecodeSummary(
    val detections: List<QrDetection>,
    val elapsedMs: Long,
    val imageWidth: Int,
    val imageHeight: Int,
) : Serializable

data class HistoryEntry(
    val id: Long,
    val timestampMs: Long,
    val kind: PayloadKind,
    val rawText: String,
    val title: String,
    val subtitle: String,
    val riskLevel: RiskLevel,
)
