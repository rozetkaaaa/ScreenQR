import AppIntents
import Foundation
import SwiftUI
import UIKit
import UniformTypeIdentifiers

#if canImport(WidgetKit)
import WidgetKit
#endif

// MARK: - AppEntity for Multi-QR Disambiguation

@available(iOS 16.0, *)
public struct DetectedQREntity: AppEntity, Identifiable, Hashable, Sendable {
    public static var typeDisplayRepresentation: TypeDisplayRepresentation = TypeDisplayRepresentation(
        name: LocalizedStringResource("QR Code")
    )

    public static var defaultQuery = DetectedQRQuery()

    public let id: String
    public let rawValue: String
    public let title: String
    public let subtitle: String
    public let kindRaw: String
    public let riskRaw: String

    public init(payload: ParsedPayload) {
        self.id = payload.id.uuidString
        self.rawValue = payload.raw
        self.title = payload.title
        self.subtitle = payload.subtitle
        self.kindRaw = payload.kind.rawValue
        self.riskRaw = payload.riskLevel.rawValue
    }

    public var displayRepresentation: DisplayRepresentation {
        let kind = PayloadKind(rawValue: kindRaw) ?? .text
        return DisplayRepresentation(
            title: "\(title)",
            subtitle: "\(subtitle)",
            image: .init(systemName: kind.sfSymbol)
        )
    }
}

@available(iOS 16.0, *)
public struct DetectedQRQuery: EntityQuery {
    public init() {}

    public func entities(for identifiers: [String]) async throws -> [DetectedQREntity] {
        let history = SharedHistoryStore.shared.loadHistory()
        return history
            .filter { identifiers.contains($0.payload.id.uuidString) }
            .map { DetectedQREntity(payload: $0.payload) }
    }

    public func suggestedEntities() async throws -> [DetectedQREntity] {
        SharedHistoryStore.shared.loadHistory()
            .prefix(5)
            .map { DetectedQREntity(payload: $0.payload) }
    }
}

// MARK: - Main Instant Screen QR AppIntent (Back Tap / Action Button / Control Center / Shortcuts)

/// Instant on-screen QR decoder exposed to iOS Shortcuts, Back Tap, Action Button, and iOS 18 Control Center.
///
/// Recommended Shortcut chain (< 0.5s, reboot-persistent forever):
/// `Take Screenshot` -> `Scan Screen QR (ScreenQR)` -> (optional) Delete Temporary Screenshot.
/// When invoked standalone without a piped image, falls back to checking the system clipboard image.
@available(iOS 16.0, *)
public struct ScanScreenQRIntent: AppIntent {
    public static var title: LocalizedStringResource = "Scan Screen QR"

    public static var description = IntentDescription(
        "Decodes QR codes from a screenshot or clipboard image via Apple Vision, checks phishing risk, copies to clipboard, and opens safe links.",
        categoryName: "QR Scanner"
    )

    /// Keeps execution ultra-fast in the background without foregrounding the host app unless opening a link.
    public static var openAppWhenRun: Bool = false

    @Parameter(
        title: "Screenshot or Image",
        description: "Pipe 'Take Screenshot' output here for instant <0.5s scanning. Leave empty to scan the clipboard image.",
        supportedTypeIdentifiers: ["public.image"],
        inputConnectionBehavior: .connectToPreviousIntentResult
    )
    public var image: IntentFile?

    @Parameter(
        title: "Copy Result to Clipboard",
        default: true
    )
    public var copyToClipboard: Bool

    @Parameter(
        title: "Auto-Open Safe Links",
        description: "Automatically opens verified safe HTTPS/SBP/Messenger links. Dangerous phishing URLs are never auto-opened.",
        default: false
    )
    public var autoOpenSafeLinks: Bool

    @Parameter(
        title: "Selected QR",
        description: "Used automatically to prompt an interactive picker when multiple QR codes are detected on screen."
    )
    public var selectedQR: DetectedQREntity?

    public init() {}

    public init(
        image: IntentFile? = nil,
        copyToClipboard: Bool = true,
        autoOpenSafeLinks: Bool = false,
        selectedQR: DetectedQREntity? = nil
    ) {
        self.image = image
        self.copyToClipboard = copyToClipboard
        self.autoOpenSafeLinks = autoOpenSafeLinks
        self.selectedQR = selectedQR
    }

    public func perform() async throws -> some IntentResult & ReturnsValue<String> & ProvidesDialog & ShowsSnippetView {
        let lang = SharedHistoryStore.shared.language
        let imageData = try await resolveInputImageData(lang: lang)

        let batch = try await QRVisionDecoder.shared.decode(data: imageData, deep: true)
        guard !batch.detections.isEmpty else {
            let emptyMsg = lang == .ru
                ? "QR-код на экране не найден."
                : "No QR code found on screen."
            return .result(
                value: "",
                dialog: IntentDialog(stringLiteral: emptyMsg),
                view: ScanResultSnippetView(payload: nil, elapsedMs: batch.elapsedMs, lang: lang)
            )
        }

        let parsedPayloads = batch.detections.map { PayloadIntelligence.parse($0.rawText, lang: lang) }

        // If multiple QR codes exist on screen, prompt an instant interactive iOS picker via `$selectedQR`.
        let selectedPayload: ParsedPayload
        if parsedPayloads.count == 1 {
            selectedPayload = parsedPayloads[0]
        } else if let preselected = selectedQR,
                  let matched = parsedPayloads.first(where: { $0.id.uuidString == preselected.id || $0.raw == preselected.rawValue }) {
            selectedPayload = matched
        } else {
            let entities = parsedPayloads.map { DetectedQREntity(payload: $0) }
            let promptText = lang == .ru
                ? "Найдено QR-кодов: \(entities.count). Выберите нужный:"
                : "Found \(entities.count) QR codes. Choose one:"
            let chosen = try await $selectedQR.requestDisambiguation(
                among: entities,
                dialog: IntentDialog(stringLiteral: promptText)
            )
            selectedPayload = parsedPayloads.first(where: { $0.id.uuidString == chosen.id }) ?? parsedPayloads[0]
        }

        let dialogText = await Self.finalizeSideEffectsAndFormatDialog(
            selectedPayload: selectedPayload,
            elapsedMs: batch.elapsedMs,
            copyToClipboard: copyToClipboard,
            autoOpenSafeLinks: autoOpenSafeLinks,
            lang: lang
        )
        return .result(
            value: selectedPayload.raw,
            dialog: IntentDialog(stringLiteral: dialogText),
            view: ScanResultSnippetView(payload: selectedPayload, elapsedMs: batch.elapsedMs, lang: lang)
        )
    }

    internal static func finalizeSideEffectsAndFormatDialog(
        selectedPayload: ParsedPayload,
        elapsedMs: Double,
        copyToClipboard: Bool,
        autoOpenSafeLinks: Bool,
        lang: AppLanguage
    ) async -> String {
        // Persist in shared App Group history (OTP secrets are skipped automatically unless opted in).
        SharedHistoryStore.shared.append(payload: selectedPayload)

        // Copy to clipboard unless disabled.
        if copyToClipboard {
            await MainActor.run {
                UIPasteboard.general.string = selectedPayload.raw
            }
        }

        // Open verified safe URL if user enabled auto-open (NEVER auto-open danger/caution links).
        #if !APP_EXTENSION
        if autoOpenSafeLinks,
           selectedPayload.riskLevel == .safe,
           let url = selectedPayload.actionURL {
            await MainActor.run {
                UIApplication.shared.open(url, options: [:], completionHandler: nil)
            }
        }
        #endif

        return buildDialogSummary(
            payload: selectedPayload,
            copied: copyToClipboard,
            elapsedMs: elapsedMs,
            lang: lang
        )
    }

    private func resolveInputImageData(lang: AppLanguage) async throws -> Data {
        if let provided = image {
            return provided.data
        }
        return try await Self.resolveClipboardImageData(lang: lang)
    }

    internal static func resolveClipboardImageData(lang: AppLanguage) async throws -> Data {
        let clipboardData: Data? = await MainActor.run {
            if let img = UIPasteboard.general.image {
                return img.pngData() ?? img.jpegData(compressionQuality: 0.95)
            }
            return nil
        }
        if let clipboardData {
            return clipboardData
        }

        let errMsg = lang == .ru
            ? "Передайте скриншот из действия «Сделать снимок экрана» или скопируйте изображение в буфер обмена."
            : "Pass an image from 'Take Screenshot' in Shortcuts, or copy an image to the clipboard first."
        throw ScreenQRIntentError.missingImage(errMsg)
    }

    internal static func buildDialogSummary(
        payload: ParsedPayload,
        copied: Bool,
        elapsedMs: Double,
        lang: AppLanguage
    ) -> String {
        let ms = Int(elapsedMs.rounded())
        if payload.riskLevel == .danger {
            let warning = payload.riskReasons.first ?? (lang == .ru ? "Обнаружена потенциально опасная ссылка." : "Potentially dangerous link detected.")
            return lang == .ru
                ? "⚠️ ОПАСНО (\(ms) мс): \(payload.title). \(warning)"
                : "⚠️ DANGER (\(ms) ms): \(payload.title). \(warning)"
        }
        let copySuffix = copied
            ? (lang == .ru ? " — скопировано в буфер" : " — copied to clipboard")
            : ""
        return "\(payload.kind.displayName(lang: lang)): \(payload.title)\(copySuffix) (\(ms) ms)"
    }
}

// MARK: - Clipboard One-Tap AppIntent

@available(iOS 16.0, *)
public struct ScanClipboardQRIntent: AppIntent {
    public static var title: LocalizedStringResource = "Scan Clipboard QR"
    public static var description = IntentDescription("Decodes any QR code image currently in the iOS clipboard.")
    public static var openAppWhenRun: Bool = false

    @Parameter(title: "Selected QR")
    public var selectedQR: DetectedQREntity?

    public init() {}

    public func perform() async throws -> some IntentResult & ReturnsValue<String> & ProvidesDialog & ShowsSnippetView {
        let lang = SharedHistoryStore.shared.language
        let imageData = try await ScanScreenQRIntent.resolveClipboardImageData(lang: lang)
        let batch = try await QRVisionDecoder.shared.decode(data: imageData, deep: true)

        guard !batch.detections.isEmpty else {
            let emptyMsg = lang == .ru
                ? "QR-код в буфере обмена не найден."
                : "No QR code found in clipboard image."
            return .result(
                value: "",
                dialog: IntentDialog(stringLiteral: emptyMsg),
                view: ScanResultSnippetView(payload: nil, elapsedMs: batch.elapsedMs, lang: lang)
            )
        }

        let parsedPayloads = batch.detections.map { PayloadIntelligence.parse($0.rawText, lang: lang) }
        let selectedPayload: ParsedPayload
        if parsedPayloads.count == 1 {
            selectedPayload = parsedPayloads[0]
        } else {
            let entities = parsedPayloads.map { DetectedQREntity(payload: $0) }
            let promptText = lang == .ru
                ? "Найдено QR-кодов: \(entities.count). Выберите нужный:"
                : "Found \(entities.count) QR codes. Choose one:"
            let chosen = try await $selectedQR.requestDisambiguation(
                among: entities,
                dialog: IntentDialog(stringLiteral: promptText)
            )
            selectedPayload = parsedPayloads.first(where: { $0.id.uuidString == chosen.id }) ?? parsedPayloads[0]
        }

        let dialogText = await ScanScreenQRIntent.finalizeSideEffectsAndFormatDialog(
            selectedPayload: selectedPayload,
            elapsedMs: batch.elapsedMs,
            copyToClipboard: true,
            autoOpenSafeLinks: false,
            lang: lang
        )
        return .result(
            value: selectedPayload.raw,
            dialog: IntentDialog(stringLiteral: dialogText),
            view: ScanResultSnippetView(payload: selectedPayload, elapsedMs: batch.elapsedMs, lang: lang)
        )
    }
}

public enum ScreenQRIntentError: LocalizedError, Sendable {
    case missingImage(String)

    public var errorDescription: String? {
        switch self {
        case .missingImage(let msg): return msg
        }
    }
}

// MARK: - Interactive Rich Snippet View (Rendered Directly by iOS Shortcuts / Siri / Dynamic Island)

@available(iOS 16.0, *)
public struct ScanResultSnippetView: View {
    public let payload: ParsedPayload?
    public let elapsedMs: Double
    public let lang: AppLanguage

    public init(payload: ParsedPayload?, elapsedMs: Double, lang: AppLanguage) {
        self.payload = payload
        self.elapsedMs = elapsedMs
        self.lang = lang
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if let payload {
                HStack(spacing: 10) {
                    Image(systemName: payload.kind.sfSymbol)
                        .font(.title3.weight(.semibold))
                        .foregroundStyle(accentColor(for: payload.riskLevel))
                        .frame(width: 34, height: 34)
                        .background(accentColor(for: payload.riskLevel).opacity(0.16), in: RoundedRectangle(cornerRadius: 10))

                    VStack(alignment: .leading, spacing: 2) {
                        Text(payload.title)
                            .font(.headline)
                            .lineLimit(1)
                        Text(payload.kind.displayName(lang: lang))
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }

                    Spacer()

                    Text(payload.riskLevel.badgeLabel(lang: lang))
                        .font(.caption2.weight(.bold))
                        .padding(.horizontal, 8)
                        .padding(.vertical, 4)
                        .foregroundStyle(accentColor(for: payload.riskLevel))
                        .background(accentColor(for: payload.riskLevel).opacity(0.15), in: Capsule())
                }

                Text(payload.displayRaw)
                    .font(.system(.caption, design: .monospaced))
                    .foregroundStyle(.secondary)
                    .lineLimit(3)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(8)
                    .background(Color(.secondarySystemBackground), in: RoundedRectangle(cornerRadius: 8))

                if !payload.riskReasons.isEmpty {
                    ForEach(payload.riskReasons, id: \.self) { reason in
                        Label(reason, systemImage: "exclamationmark.shield.fill")
                            .font(.caption2)
                            .foregroundStyle(accentColor(for: payload.riskLevel))
                    }
                }

                HStack {
                    Label(
                        lang == .ru ? "Скопировано в буфер" : "Copied to Clipboard",
                        systemImage: "doc.on.clipboard.fill"
                    )
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                    Spacer()
                    Text("\(Int(elapsedMs.rounded())) ms • Vision")
                        .font(.caption2.monospacedDigit())
                        .foregroundStyle(.tertiary)
                }
            } else {
                HStack(spacing: 10) {
                    Image(systemName: "qrcode.viewfinder")
                        .font(.title2)
                        .foregroundStyle(.secondary)
                    Text(lang == .ru ? "QR-код на экране не обнаружен" : "No QR code detected on screen")
                        .font(.subheadline.weight(.medium))
                }
            }
        }
        .padding(14)
    }

    private func accentColor(for risk: RiskLevel) -> Color {
        switch risk {
        case .safe: return .green
        case .caution: return .orange
        case .danger: return .red
        }
    }
}

// MARK: - AppShortcutsProvider (Instant Discovery in Shortcuts, Siri, Back Tap & Action Button)

@available(iOS 16.0, *)
public struct ScreenQRShortcutsProvider: AppShortcutsProvider {
    public static var shortcutTileColor: ShortcutTileColor = .teal

    public static var appShortcuts: [AppShortcut] {
        AppShortcut(
            intent: ScanScreenQRIntent(),
            phrases: [
                "Scan Screen QR with \(.applicationName)",
                "Read QR on screen in \(.applicationName)",
                "Сканировать QR на экране в \(.applicationName)",
                "Распознать QR с экрана в \(.applicationName)"
            ],
            shortTitle: "Scan Screen QR",
            systemImageName: "qrcode.viewfinder"
        )
        AppShortcut(
            intent: ScanClipboardQRIntent(),
            phrases: [
                "Scan clipboard QR with \(.applicationName)",
                "QR из буфера в \(.applicationName)"
            ],
            shortTitle: "Scan Clipboard QR",
            systemImageName: "doc.on.clipboard"
        )
    }
}

// MARK: - iOS 18 Control Center Widget (ControlWidgetButton)

#if canImport(WidgetKit)
/// Ready-to-register iOS 18 Control Center button that survives every reboot forever.
/// Mount this `ControlWidget` inside a `WidgetBundle` extension target (or Control Center Gallery)
/// so users can trigger ScreenQR with a single swipe from the top-right corner on iOS 18+.
@available(iOS 18.0, *)
public struct ScreenQRControlWidget: ControlWidget {
    public static let kind: String = "com.screenqr.ios.control.scan"

    public init() {}

    public var body: some ControlWidgetConfiguration {
        StaticControlConfiguration(kind: Self.kind) {
            ControlWidgetButton(action: ScanScreenQRIntent()) {
                Label("ScreenQR", systemImage: "qrcode.viewfinder")
            }
        }
        .displayName("ScreenQR Scanner")
        .description("Instantly decode QR codes from screen or clipboard.")
    }
}
#endif
