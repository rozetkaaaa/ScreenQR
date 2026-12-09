import AppIntents
import PhotosUI
import SwiftUI
import UIKit

// MARK: - Quiet Glass Appearance & Token Palette (design/tokens.json v1.2.0)

public enum AppAppearanceMode: String, Codable, CaseIterable, Sendable {
    case system
    case dark
    case light

    public var colorScheme: ColorScheme? {
        switch self {
        case .system: return nil
        case .dark: return .dark
        case .light: return .light
        }
    }

    public var next: AppAppearanceMode {
        switch self {
        case .system: return .dark
        case .dark: return .light
        case .light: return .system
        }
    }

    public var sfSymbol: String {
        switch self {
        case .system: return "circle.lefthalf.filled"
        case .dark: return "moon.fill"
        case .light: return "sun.max.fill"
        }
    }

    public func accessibilityLabel(lang: AppLanguage) -> String {
        switch (self, lang) {
        case (.system, .ru): return "Тема: системная"
        case (.system, .en): return "Theme: System"
        case (.dark, .ru): return "Тема: тёмная"
        case (.dark, .en): return "Theme: Dark"
        case (.light, .ru): return "Тема: светлая"
        case (.light, .en): return "Theme: Light"
        }
    }
}

/// Canonical ScreenQR Quiet Glass token palette synced with `design/tokens.json` (v1.2.0).
public struct QuietGlassPalette: Sendable {
    public let isDark: Bool
    public let bgCanvas: Color
    public let bgSurface: Color
    public let bgElevated: Color
    public let bgHover: Color
    public let bgActive: Color
    public let borderSubtle: Color
    public let borderStrong: Color
    public let textPrimary: Color
    public let textSecondary: Color
    public let textMuted: Color
    public let ctaBg: Color
    public let ctaBgHover: Color
    public let ctaText: Color
    public let accentSuccess: Color
    public let accentSuccessSoft: Color
    public let accentCaution: Color
    public let accentCautionSoft: Color
    public let accentCautionBorder: Color
    public let accentDanger: Color
    public let accentDangerSoft: Color
    public let accentDangerBorder: Color
    public let laserPrimary: Color
    public let laserSecondary: Color
    public let scrim: Color

    public static func resolve(for colorScheme: ColorScheme) -> QuietGlassPalette {
        colorScheme == .dark ? .dark : .light
    }

    public static let dark = QuietGlassPalette(
        isDark: true,
        bgCanvas: Color(quietGlassHex: 0x0C0D10),
        bgSurface: Color(quietGlassHex: 0x13151A),
        bgElevated: Color(quietGlassHex: 0x1A1D24),
        bgHover: Color(quietGlassHex: 0x22262F),
        bgActive: Color(quietGlassHex: 0x2A2F3A),
        borderSubtle: Color(quietGlassHex: 0x242832),
        borderStrong: Color(quietGlassHex: 0x343A46),
        textPrimary: Color(quietGlassHex: 0xF3F4F6),
        textSecondary: Color(quietGlassHex: 0x9CA3AF),
        textMuted: Color(quietGlassHex: 0x6B7280),
        ctaBg: Color(quietGlassHex: 0xF3F4F6),
        ctaBgHover: Color(quietGlassHex: 0xFFFFFF),
        ctaText: Color(quietGlassHex: 0x0C0D10),
        accentSuccess: Color(quietGlassHex: 0x34D399),
        accentSuccessSoft: Color(quietGlassHex: 0x102820),
        accentCaution: Color(quietGlassHex: 0xFBBF24),
        accentCautionSoft: Color(quietGlassHex: 0x241D0F),
        accentCautionBorder: Color(quietGlassHex: 0x4A3916),
        accentDanger: Color(quietGlassHex: 0xF87171),
        accentDangerSoft: Color(quietGlassHex: 0x271316),
        accentDangerBorder: Color(quietGlassHex: 0x542127),
        laserPrimary: Color(quietGlassHex: 0x34D399),
        laserSecondary: Color(quietGlassHex: 0x9CA3AF),
        scrim: Color(quietGlassHex: 0x050608)
    )

    public static let light = QuietGlassPalette(
        isDark: false,
        bgCanvas: Color(quietGlassHex: 0xF7F8FA),
        bgSurface: Color(quietGlassHex: 0xFFFFFF),
        bgElevated: Color(quietGlassHex: 0xF1F3F6),
        bgHover: Color(quietGlassHex: 0xE8EBF0),
        bgActive: Color(quietGlassHex: 0xDDE1E8),
        borderSubtle: Color(quietGlassHex: 0xE4E7EC),
        borderStrong: Color(quietGlassHex: 0xCFD5DF),
        textPrimary: Color(quietGlassHex: 0x111318),
        textSecondary: Color(quietGlassHex: 0x4B5563),
        textMuted: Color(quietGlassHex: 0x7C8594),
        ctaBg: Color(quietGlassHex: 0x111318),
        ctaBgHover: Color(quietGlassHex: 0x232732),
        ctaText: Color(quietGlassHex: 0xFFFFFF),
        accentSuccess: Color(quietGlassHex: 0x059669),
        accentSuccessSoft: Color(quietGlassHex: 0xECFDF5),
        accentCaution: Color(quietGlassHex: 0xD97706),
        accentCautionSoft: Color(quietGlassHex: 0xFFFBEB),
        accentCautionBorder: Color(quietGlassHex: 0xFDE68A),
        accentDanger: Color(quietGlassHex: 0xDC2626),
        accentDangerSoft: Color(quietGlassHex: 0xFEF2F2),
        accentDangerBorder: Color(quietGlassHex: 0xFECACA),
        laserPrimary: Color(quietGlassHex: 0x10B981),
        laserSecondary: Color(quietGlassHex: 0x6B7280),
        scrim: Color(quietGlassHex: 0x0C0D10)
    )

    public func riskAccent(for level: RiskLevel) -> Color {
        switch level {
        case .safe: return accentSuccess
        case .caution: return accentCaution
        case .danger: return accentDanger
        }
    }

    public func riskSoftBackground(for level: RiskLevel) -> Color {
        switch level {
        case .safe: return accentSuccessSoft
        case .caution: return accentCautionSoft
        case .danger: return accentDangerSoft
        }
    }

    public func riskBorder(for level: RiskLevel) -> Color {
        switch level {
        case .safe: return borderSubtle
        case .caution: return accentCautionBorder
        case .danger: return accentDangerBorder
        }
    }
}

private extension Color {
    init(quietGlassHex hex: UInt32) {
        let r = Double((hex >> 16) & 0xFF) / 255.0
        let g = Double((hex >> 8) & 0xFF) / 255.0
        let b = Double(hex & 0xFF) / 255.0
        self.init(.sRGB, red: r, green: g, blue: b, opacity: 1.0)
    }
}

/// Formats a single concise secondary line for a payload without ever repeating the hero domain/title.
private func quietGlassSecondaryDetail(for payload: ParsedPayload) -> String? {
    switch payload.kind {
    case .url:
        if payload.riskLevel == .danger && payload.actionURL == nil {
            let snippet = payload.subtitle.trimmingCharacters(in: .whitespacesAndNewlines)
            return (snippet.isEmpty || snippet == payload.title) ? nil : snippet
        }
        guard let comps = URLComponents(string: payload.raw) else {
            return nil
        }
        var detail = comps.path
        if let query = comps.percentEncodedQuery, !query.isEmpty {
            detail += "?\(query)"
        }
        if let fragment = comps.percentEncodedFragment, !fragment.isEmpty {
            detail += "#\(fragment)"
        }
        let cleaned = detail.trimmingCharacters(in: .whitespacesAndNewlines)
        if cleaned.isEmpty || cleaned == "/" {
            return nil
        }
        return cleaned

    case .messenger:
        if let handle = payload.fields["handle"], !handle.isEmpty {
            if let host = URLComponents(string: payload.raw)?.host, !host.isEmpty {
                return host
            }
            return nil
        }
        let sub = payload.subtitle.trimmingCharacters(in: .whitespacesAndNewlines)
        return (sub.isEmpty || sub == payload.title) ? nil : sub

    case .wifi:
        let sub = payload.subtitle.trimmingCharacters(in: .whitespacesAndNewlines)
        return sub.isEmpty ? nil : sub

    case .text:
        if payload.displayRaw != payload.title {
            return payload.displayRaw
        }
        let sub = payload.subtitle.trimmingCharacters(in: .whitespacesAndNewlines)
        return sub.isEmpty ? nil : sub

    default:
        let sub = payload.subtitle.trimmingCharacters(in: .whitespacesAndNewlines)
        return (sub.isEmpty || sub == payload.title) ? nil : sub
    }
}

// MARK: - View Model

@MainActor
public final class ScreenQRViewModel: ObservableObject {
    public enum Tab: String, CaseIterable, Identifiable {
        case scanner
        case triggers
        case history

        public var id: String { rawValue }
    }

    @Published public var selectedTab: Tab = .scanner
    @Published public var language: AppLanguage {
        didSet { SharedHistoryStore.shared.language = language }
    }
    @Published public var appearanceMode: AppAppearanceMode {
        didSet { UserDefaults.standard.set(appearanceMode.rawValue, forKey: "screenqr.appearance.mode") }
    }
    @Published public var autoCopyEnabled: Bool {
        didSet { SharedHistoryStore.shared.autoCopyEnabled = autoCopyEnabled }
    }
    @Published public var saveSensitiveHistory: Bool {
        didSet { SharedHistoryStore.shared.saveSensitiveHistory = saveSensitiveHistory }
    }

    @Published public var lastImage: UIImage?
    @Published public var detections: [QRDetectionResult] = []
    @Published public var payloads: [ParsedPayload] = []
    @Published public var selectedDetectionIndex: Int = 0
    @Published public var elapsedMs: Double = 0
    @Published public var isScanning: Bool = false
    @Published public var statusMessage: String?
    @Published public var toastBanner: String?

    @Published public var history: [ScanHistoryRecord] = []
    @Published public var searchQuery: String = ""

    @Published public var dangerousPendingPayload: ParsedPayload?
    @Published public var showDangerConfirmation: Bool = false

    // Interactive setup checklist persistence
    @Published public var checklistBackTapDone: Bool = false {
        didSet { UserDefaults.standard.set(checklistBackTapDone, forKey: "screenqr.check.backtap") }
    }
    @Published public var checklistActionButtonDone: Bool = false {
        didSet { UserDefaults.standard.set(checklistActionButtonDone, forKey: "screenqr.check.actionbtn") }
    }
    @Published public var checklistControlCenterDone: Bool = false {
        didSet { UserDefaults.standard.set(checklistControlCenterDone, forKey: "screenqr.check.controlcenter") }
    }

    public init() {
        let store = SharedHistoryStore.shared
        self.language = store.language
        if let savedMode = UserDefaults.standard.string(forKey: "screenqr.appearance.mode"),
           let parsedMode = AppAppearanceMode(rawValue: savedMode) {
            self.appearanceMode = parsedMode
        } else {
            self.appearanceMode = .system
        }
        self.autoCopyEnabled = store.autoCopyEnabled
        self.saveSensitiveHistory = store.saveSensitiveHistory
        self.history = store.loadHistory()
        self.checklistBackTapDone = UserDefaults.standard.bool(forKey: "screenqr.check.backtap")
        self.checklistActionButtonDone = UserDefaults.standard.bool(forKey: "screenqr.check.actionbtn")
        self.checklistControlCenterDone = UserDefaults.standard.bool(forKey: "screenqr.check.controlcenter")
    }

    public var filteredHistory: [ScanHistoryRecord] {
        let trimmed = searchQuery.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !trimmed.isEmpty else { return history }
        return history.filter { item in
            item.payload.title.lowercased().contains(trimmed)
                || item.payload.subtitle.lowercased().contains(trimmed)
                || item.payload.displayRaw.lowercased().contains(trimmed)
                || item.payload.kind.rawValue.lowercased().contains(trimmed)
        }
    }

    public func reloadHistory() {
        history = SharedHistoryStore.shared.loadHistory()
    }

    public func toggleLanguage() {
        language = (language == .ru) ? .en : .ru
        // Re-parse active detections in the newly chosen language
        if !detections.isEmpty {
            payloads = detections.map { PayloadIntelligence.parse($0.rawText, lang: language) }
        }
    }

    public func cycleAppearance() {
        appearanceMode = appearanceMode.next
    }

    // MARK: Deep Link Routing (screenqr://scan, screenqr://clipboard, screenqr://open?url=...)

    public func handleIncomingURL(_ url: URL) {
        guard url.scheme?.lowercased() == "screenqr" else { return }
        switch url.host?.lowercased() {
        case "clipboard", "scan":
            selectedTab = .scanner
            Task { await scanClipboard() }
        case "history":
            reloadHistory()
            selectedTab = .history
        case "setup", "triggers":
            selectedTab = .triggers
        case "open":
            if let comps = URLComponents(url: url, resolvingAgainstBaseURL: false),
               let targetStr = comps.queryItems?.first(where: { $0.name == "url" })?.value {
                let parsed = PayloadIntelligence.parse(targetStr, lang: language)
                payloads = [parsed]
                detections = []
                selectedTab = .scanner
                executePrimaryAction(for: parsed)
            }
        default:
            break
        }
    }

    // MARK: Scanning Actions

    public func scanClipboard() async {
        isScanning = true
        statusMessage = nil
        defer { isScanning = false }

        if let img = UIPasteboard.general.image {
            await decodeUIImage(img)
            return
        }

        if let text = UIPasteboard.general.string?.trimmingCharacters(in: .whitespacesAndNewlines),
           !text.isEmpty {
            let parsed = PayloadIntelligence.parse(text, lang: language)
            lastImage = nil
            detections = []
            payloads = [parsed]
            elapsedMs = 1.0
            SharedHistoryStore.shared.append(payload: parsed)
            reloadHistory()
            showToast(language == .ru ? "Разобран текст из буфера обмена" : "Parsed text from clipboard")
            return
        }

        statusMessage = language == .ru
            ? "В буфере обмена нет изображения скриншота. Сделайте скриншот -> Копировать, либо выберите фото."
            : "No screenshot image in clipboard. Take a screenshot -> Copy, or pick a photo below."
        triggerHaptic(.warning)
    }

    public func scanPhotoPickerItem(_ item: PhotosPickerItem?) async {
        guard let item else { return }
        isScanning = true
        statusMessage = nil
        defer { isScanning = false }

        do {
            guard let data = try await item.loadTransferable(type: Data.self),
                  let image = UIImage(data: data) else {
                statusMessage = language == .ru ? "Не удалось загрузить изображение." : "Could not load selected image."
                return
            }
            await decodeUIImage(image)
        } catch {
            statusMessage = error.localizedDescription
            triggerHaptic(.error)
        }
    }

    public func decodeUIImage(_ image: UIImage) async {
        lastImage = image
        isScanning = true
        statusMessage = nil
        defer { isScanning = false }

        do {
            let batch = try await QRVisionDecoder.shared.decode(image: image, deep: true)
            elapsedMs = batch.elapsedMs
            detections = batch.detections
            selectedDetectionIndex = 0

            if batch.detections.isEmpty {
                payloads = []
                statusMessage = language == .ru
                    ? "QR-коды не найдены (\(Int(batch.elapsedMs.rounded())) мс). Попробуйте более чёткий фрагмент."
                    : "No QR codes detected (\(Int(batch.elapsedMs.rounded())) ms). Try cropping closer."
                triggerHaptic(.warning)
                return
            }

            let parsed = batch.detections.map { PayloadIntelligence.parse($0.rawText, lang: language) }
            payloads = parsed

            for p in parsed {
                SharedHistoryStore.shared.append(payload: p)
            }
            reloadHistory()

            if autoCopyEnabled, let first = parsed.first {
                UIPasteboard.general.string = first.raw
                showToast(
                    language == .ru
                        ? "Скопировано · \(Int(batch.elapsedMs.rounded())) мс"
                        : "Copied · \(Int(batch.elapsedMs.rounded())) ms"
                )
            }
            triggerHaptic(.success)
        } catch {
            statusMessage = error.localizedDescription
            triggerHaptic(.error)
        }
    }

    // MARK: Payload Execution & History Mutations

    public func copyPayload(_ payload: ParsedPayload) {
        UIPasteboard.general.string = payload.raw
        triggerHaptic(.success)
        showToast(language == .ru ? "Скопировано" : "Copied")
    }

    public func executePrimaryAction(for payload: ParsedPayload) {
        if payload.riskLevel == .danger && payload.actionURL != nil {
            dangerousPendingPayload = payload
            showDangerConfirmation = true
            triggerHaptic(.warning)
            return
        }
        performVerifiedAction(for: payload)
    }

    public func confirmDangerousOpen() {
        guard let payload = dangerousPendingPayload else { return }
        dangerousPendingPayload = nil
        showDangerConfirmation = false
        performVerifiedAction(for: payload)
    }

    private func performVerifiedAction(for payload: ParsedPayload) {
        if payload.kind == .wifi, let creds = payload.wifi {
            Task {
                let result = await WiFiHotspotConnector.connect(to: creds, lang: language)
                switch result {
                case .success(let msg):
                    showToast(msg)
                    triggerHaptic(.success)
                case .failure(let err):
                    showToast(err.localizedDescription)
                    triggerHaptic(.error)
                }
            }
            return
        }

        if let url = payload.actionURL {
            UIApplication.shared.open(url, options: [:], completionHandler: nil)
            triggerHaptic(.success)
        } else {
            copyPayload(payload)
        }
    }

    public func togglePin(_ record: ScanHistoryRecord) {
        SharedHistoryStore.shared.togglePin(id: record.id)
        reloadHistory()
    }

    public func deleteHistory(_ record: ScanHistoryRecord) {
        SharedHistoryStore.shared.delete(id: record.id)
        reloadHistory()
    }

    public func clearUnpinnedHistory() {
        SharedHistoryStore.shared.clearUnpinned()
        reloadHistory()
        showToast(language == .ru ? "История очищена" : "History cleared")
    }

    public func openIOSSettings() {
        if let url = URL(string: UIApplication.openSettingsURLString) {
            UIApplication.shared.open(url)
        }
    }

    public func openShortcutsApp() {
        if let url = URL(string: "shortcuts://") {
            UIApplication.shared.open(url)
        }
    }

    private func showToast(_ text: String) {
        withAnimation(.spring(response: 0.28, dampingFraction: 0.88)) {
            toastBanner = text
        }
        Task {
            try? await Task.sleep(nanoseconds: 2_400_000_000)
            if toastBanner == text {
                withAnimation(.easeOut(duration: 0.22)) {
                    toastBanner = nil
                }
            }
        }
    }

    private func triggerHaptic(_ type: UINotificationFeedbackGenerator.FeedbackType) {
        let generator = UINotificationFeedbackGenerator()
        generator.notificationOccurred(type)
    }
}

// MARK: - Main Quiet Glass Apple HIG Dashboard View

public struct ContentView: View {
    @ObservedObject var viewModel: ScreenQRViewModel
    @StateObject private var updateChecker = UpdateChecker()
    @State private var photoPickerItem: PhotosPickerItem?
    @Environment(\.colorScheme) private var colorScheme

    public init(viewModel: ScreenQRViewModel) {
        self.viewModel = viewModel
    }

    private var ru: Bool { viewModel.language == .ru }
    private var palette: QuietGlassPalette { QuietGlassPalette.resolve(for: colorScheme) }

    public var body: some View {
        ZStack(alignment: .top) {
            palette.bgCanvas.ignoresSafeArea()

            VStack(spacing: 0) {
                headerBar
                segmentedTabs

                ScrollView(showsIndicators: false) {
                    VStack(spacing: 16) {
                        if let update = updateChecker.availableUpdate, !updateChecker.isDismissed {
                            updateAvailableBanner(update)
                        }

                        switch viewModel.selectedTab {
                        case .scanner:
                            scannerSection
                        case .triggers:
                            triggersChecklistSection
                        case .history:
                            historySection
                        }
                    }
                    .padding(.horizontal, 16)
                    .padding(.top, 14)
                    .padding(.bottom, 36)
                }
            }

            if let toast = viewModel.toastBanner {
                toastPill(toast)
                    .padding(.top, 10)
                    .transition(.move(edge: .top).combined(with: .opacity))
                    .zIndex(10)
            }
        }
        .onChange(of: photoPickerItem) { newItem in
            Task {
                await viewModel.scanPhotoPickerItem(newItem)
                photoPickerItem = nil
            }
        }
        .alert(
            ru ? "Потенциально опасная ссылка" : "Potentially Dangerous Link",
            isPresented: $viewModel.showDangerConfirmation,
            presenting: viewModel.dangerousPendingPayload
        ) { payload in
            Button(ru ? "Отмена" : "Cancel", role: .cancel) {
                viewModel.dangerousPendingPayload = nil
            }
            Button(ru ? "Копировать безопасно" : "Copy Safely") {
                viewModel.copyPayload(payload)
                viewModel.dangerousPendingPayload = nil
            }
            Button(ru ? "Открыть всё равно" : "Open Anyway", role: .destructive) {
                viewModel.confirmDangerousOpen()
            }
        } message: { payload in
            Text(payload.riskReasons.joined(separator: "\n"))
        }
        .task {
            await updateChecker.checkForUpdates()
        }
        .onReceive(NotificationCenter.default.publisher(for: UIApplication.willEnterForegroundNotification)) { _ in
            viewModel.reloadHistory()
            Task { await updateChecker.checkForUpdates() }
        }
    }

    // MARK: Quiet Header & Linear Segmented Control

    private var headerBar: some View {
        HStack(spacing: 12) {
            ZStack(alignment: .bottomTrailing) {
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .fill(palette.bgSurface)
                    .frame(width: 36, height: 36)
                    .overlay(
                        RoundedRectangle(cornerRadius: 10, style: .continuous)
                            .stroke(palette.borderSubtle, lineWidth: 1)
                    )
                Image(systemName: "qrcode.viewfinder")
                    .font(.system(size: 16, weight: .semibold))
                    .foregroundStyle(palette.textPrimary)
                    .frame(width: 36, height: 36)
                Circle()
                    .fill(palette.accentSuccess)
                    .frame(width: 6, height: 6)
                    .offset(x: -5, y: -5)
            }

            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text("ScreenQR")
                    .font(.system(size: 18, weight: .semibold))
                    .foregroundStyle(palette.textPrimary)
                Text("v\(updateChecker.currentVersion)")
                    .font(.caption2.monospaced().weight(.medium))
                    .foregroundStyle(palette.textMuted)
                    .padding(.horizontal, 7)
                    .padding(.vertical, 2)
                    .background(palette.bgElevated, in: Capsule())
                    .overlay(Capsule().stroke(palette.borderSubtle, lineWidth: 1))
            }

            Spacer()

            HStack(spacing: 8) {
                Button {
                    withAnimation(.easeInOut(duration: 0.2)) {
                        viewModel.cycleAppearance()
                    }
                } label: {
                    Image(systemName: viewModel.appearanceMode.sfSymbol)
                        .font(.system(size: 13, weight: .medium))
                        .foregroundStyle(palette.textSecondary)
                        .frame(width: 32, height: 30)
                        .background(palette.bgSurface, in: Capsule())
                        .overlay(Capsule().stroke(palette.borderSubtle, lineWidth: 1))
                }
                .accessibilityLabel(viewModel.appearanceMode.accessibilityLabel(lang: viewModel.language))

                Button {
                    viewModel.toggleLanguage()
                } label: {
                    Text(ru ? "RU" : "EN")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(palette.textSecondary)
                        .padding(.horizontal, 10)
                        .frame(height: 30)
                        .background(palette.bgSurface, in: Capsule())
                        .overlay(Capsule().stroke(palette.borderSubtle, lineWidth: 1))
                }
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
    }

    private var segmentedTabs: some View {
        HStack(spacing: 4) {
            tabButton(.scanner, icon: "qrcode.viewfinder", title: ru ? "Сканер" : "Scan")
            tabButton(.triggers, icon: "hand.tap", title: ru ? "Триггеры" : "Triggers")
            tabButton(.history, icon: "clock", title: ru ? "История" : "History")
        }
        .padding(4)
        .background(palette.bgElevated, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .stroke(palette.borderSubtle, lineWidth: 1)
        )
        .padding(.horizontal, 16)
        .padding(.bottom, 6)
    }

    private func tabButton(_ tab: ScreenQRViewModel.Tab, icon: String, title: String) -> some View {
        let active = (viewModel.selectedTab == tab)
        return Button {
            withAnimation(.spring(response: 0.24, dampingFraction: 0.88)) {
                viewModel.selectedTab = tab
            }
            if tab == .history {
                viewModel.reloadHistory()
            }
        } label: {
            HStack(spacing: 6) {
                Image(systemName: icon)
                    .font(.caption.weight(.medium))
                Text(title)
                    .font(.caption.weight(active ? .semibold : .medium))
                    .lineLimit(1)
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, 8)
            .foregroundStyle(active ? palette.textPrimary : palette.textSecondary)
            .background(
                active ? palette.bgSurface : Color.clear,
                in: RoundedRectangle(cornerRadius: 8, style: .continuous)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 8, style: .continuous)
                    .stroke(active ? palette.borderSubtle : Color.clear, lineWidth: 1)
            )
            .shadow(color: active && !palette.isDark ? Color.black.opacity(0.05) : .clear, radius: 2, y: 1)
        }
        .buttonStyle(.plain)
    }

    // MARK: Tab 1 — Scanner Dashboard

    private var scannerSection: some View {
        VStack(spacing: 14) {
            // Calm Dual Capture Surface
            HStack(spacing: 12) {
                Button {
                    Task { await viewModel.scanClipboard() }
                } label: {
                    VStack(spacing: 7) {
                        Image(systemName: "doc.on.clipboard")
                            .font(.system(size: 20, weight: .medium))
                            .foregroundStyle(palette.textPrimary)
                        Text(ru ? "Из буфера" : "Clipboard")
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(palette.textPrimary)
                        Text(ru ? "Скриншот / текст" : "Image / text")
                            .font(.caption2)
                            .foregroundStyle(palette.textMuted)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 18)
                    .background(palette.bgSurface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                    .overlay(
                        RoundedRectangle(cornerRadius: 16, style: .continuous)
                            .stroke(palette.borderSubtle, lineWidth: 1)
                    )
                }
                .buttonStyle(.plain)

                PhotosPicker(selection: $photoPickerItem, matching: .images, photoLibrary: .shared()) {
                    VStack(spacing: 7) {
                        Image(systemName: "photo.on.rectangle")
                            .font(.system(size: 20, weight: .medium))
                            .foregroundStyle(palette.textPrimary)
                        Text(ru ? "Скриншот" : "Screenshot")
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(palette.textPrimary)
                        Text(ru ? "Выбрать фото" : "Private picker")
                            .font(.caption2)
                            .foregroundStyle(palette.textMuted)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 18)
                    .background(palette.bgSurface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                    .overlay(
                        RoundedRectangle(cornerRadius: 16, style: .continuous)
                            .stroke(palette.borderSubtle, lineWidth: 1)
                    )
                }
                .buttonStyle(.plain)
            }

            if viewModel.isScanning {
                HStack(spacing: 10) {
                    ProgressView()
                        .tint(palette.textPrimary)
                    Text(ru ? "Распознавание Apple Vision..." : "Decoding with Apple Vision...")
                        .font(.subheadline)
                        .foregroundStyle(palette.textSecondary)
                }
                .frame(maxWidth: .infinity)
                .padding(14)
                .background(palette.bgSurface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: 14, style: .continuous)
                        .stroke(palette.borderSubtle, lineWidth: 1)
                )
            }

            if let status = viewModel.statusMessage {
                HStack(alignment: .top, spacing: 10) {
                    Image(systemName: "info.circle")
                        .font(.subheadline)
                        .foregroundStyle(palette.textSecondary)
                        .padding(.top, 1)
                    Text(status)
                        .font(.footnote)
                        .foregroundStyle(palette.textSecondary)
                    Spacer()
                }
                .padding(14)
                .background(palette.bgSurface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: 14, style: .continuous)
                        .stroke(palette.borderSubtle, lineWidth: 1)
                )
            }

            // Annotated Screenshot Preview with Thin Emerald Laser Brackets
            if let img = viewModel.lastImage {
                QRAnnotatedImageCard(
                    image: img,
                    detections: viewModel.detections,
                    selectedIndex: $viewModel.selectedDetectionIndex,
                    elapsedMs: viewModel.elapsedMs,
                    lang: viewModel.language
                )
            }

            // Decoded Payload Cards (Zero Domain Repetition)
            if !viewModel.payloads.isEmpty {
                ForEach(Array(viewModel.payloads.enumerated()), id: \.element.id) { index, payload in
                    PayloadResultCard(
                        payload: payload,
                        isHighlighted: index == viewModel.selectedDetectionIndex,
                        lang: viewModel.language,
                        onPrimary: { viewModel.executePrimaryAction(for: payload) },
                        onCopy: { viewModel.copyPayload(payload) }
                    )
                }
            } else if viewModel.lastImage == nil && viewModel.statusMessage == nil {
                emptyHeroHintCard
            }

            // Preferences Card
            glassCard {
                VStack(spacing: 12) {
                    Toggle(isOn: $viewModel.autoCopyEnabled) {
                        Label(
                            ru ? "Автокопирование результата" : "Auto-copy decoded result",
                            systemImage: "doc.on.clipboard"
                        )
                        .font(.subheadline)
                        .foregroundStyle(palette.textPrimary)
                    }
                    .tint(palette.accentSuccess)

                    Divider()
                        .overlay(palette.borderSubtle)

                    Toggle(isOn: $viewModel.saveSensitiveHistory) {
                        Label(
                            ru ? "Сохранять 2FA/OTP в историю" : "Store 2FA/OTP secrets in history",
                            systemImage: "lock.shield"
                        )
                        .font(.subheadline)
                        .foregroundStyle(palette.textPrimary)
                    }
                    .tint(palette.accentCaution)
                }
            }
        }
    }

    private var emptyHeroHintCard: some View {
        glassCard {
            VStack(alignment: .leading, spacing: 12) {
                HStack(spacing: 8) {
                    Circle()
                        .fill(palette.accentSuccess)
                        .frame(width: 6, height: 6)
                    Text(ru ? "Мгновенный скан из любого приложения" : "Instant Scan From Any App")
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(palette.textPrimary)
                }

                Text(
                    ru
                        ? "Настройте Back Tap, кнопку действия или Пункт управления iOS 18 — срабатывает за полсекунды и сохраняется после каждой перезагрузки iPhone."
                        : "Set up Back Tap, Action Button, or iOS 18 Control Center — decodes in under 0.5s and persists across every iPhone reboot."
                )
                .font(.footnote)
                .foregroundStyle(palette.textSecondary)
                .fixedSize(horizontal: false, vertical: true)

                HStack(spacing: 10) {
                    Button {
                        withAnimation(.spring(response: 0.24, dampingFraction: 0.88)) {
                            viewModel.selectedTab = .triggers
                        }
                    } label: {
                        Text(ru ? "Настроить триггеры" : "Set Up Triggers")
                            .font(.caption.weight(.semibold))
                            .padding(.horizontal, 14)
                            .padding(.vertical, 9)
                            .background(palette.ctaBg, in: Capsule())
                            .foregroundStyle(palette.ctaText)
                    }
                    .buttonStyle(.plain)

                    if #available(iOS 16.0, *) {
                        ShortcutsLink()
                            .shortcutsLinkStyle(palette.isDark ? .darkOutline : .lightOutline)
                    }
                }
            }
        }
    }

    // MARK: Tab 2 — Instant Reboot-Persistent Setup Checklist

    private var triggersChecklistSection: some View {
        VStack(spacing: 14) {
            glassCard {
                HStack(alignment: .top, spacing: 12) {
                    Circle()
                        .fill(palette.accentSuccess)
                        .frame(width: 8, height: 8)
                        .padding(.top, 5)
                    VStack(alignment: .leading, spacing: 4) {
                        Text(ru ? "Работает после перезагрузки iOS" : "Persists Across Every iOS Reboot")
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(palette.textPrimary)
                        Text(
                            ru
                                ? "Системные триггеры Apple (Back Tap, Кнопка действия, Пункт управления и Share Sheet) запускают Vision локально на устройстве — без фонового расхода батареи."
                                : "Native Apple triggers (Back Tap, Action Button, Control Center & Share Sheet) run Apple Vision 100% locally with zero background battery drain."
                        )
                        .font(.caption)
                        .foregroundStyle(palette.textSecondary)
                        .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }

            triggerChecklistCard(
                stepNumber: "1",
                title: ru ? "Касание задней панели" : "Back Tap",
                badge: ru ? "Все iPhone 8+" : "All iPhones 8+",
                steps: ru
                    ? [
                        "Откройте «Команды» и проверьте команду ScreenQR.",
                        "Настройки -> Универсальный доступ -> Касание -> Касание задней панели.",
                        "Назначьте «ScreenQR» на Двойное или Тройное касание."
                    ]
                    : [
                        "Confirm the ScreenQR shortcut in Apple Shortcuts.",
                        "Open Settings -> Accessibility -> Touch -> Back Tap.",
                        "Assign \"ScreenQR\" to Double Tap or Triple Tap."
                    ],
                isChecked: $viewModel.checklistBackTapDone
            )

            triggerChecklistCard(
                stepNumber: "2",
                title: ru ? "Кнопка действия" : "Action Button",
                badge: "15 Pro / 16+",
                steps: ru
                    ? [
                        "Откройте Настройки -> Кнопка действия.",
                        "Свайпните до раздела «Быстрая команда».",
                        "Выберите «ScreenQR» для сканирования удержанием кнопки."
                    ]
                    : [
                        "Open Settings -> Action Button.",
                        "Swipe to \"Shortcut\".",
                        "Pick \"ScreenQR\" to decode on-screen QR with a single hold."
                    ],
                isChecked: $viewModel.checklistActionButtonDone
            )

            triggerChecklistCard(
                stepNumber: "3",
                title: ru ? "Пункт управления и Share Sheet" : "Control Center & Share Sheet",
                badge: "iOS 16–18",
                steps: ru
                    ? [
                        "iOS 18: свайп сверху-справа -> «+» -> «Добавить элемент» -> ScreenQR.",
                        "Share Sheet: скриншот -> миниатюра -> Поделиться -> ScreenQR."
                    ]
                    : [
                        "iOS 18: swipe top-right -> '+' -> Add a Control -> ScreenQR.",
                        "Share Sheet: take a screenshot -> tap preview -> Share -> ScreenQR."
                    ],
                isChecked: $viewModel.checklistControlCenterDone
            )

            HStack(spacing: 10) {
                Button {
                    viewModel.openShortcutsApp()
                } label: {
                    Label(ru ? "Команды" : "Shortcuts", systemImage: "square.stack.3d.up")
                        .font(.subheadline.weight(.semibold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 12)
                        .background(palette.ctaBg, in: Capsule())
                        .foregroundStyle(palette.ctaText)
                }
                .buttonStyle(.plain)

                Button {
                    viewModel.openIOSSettings()
                } label: {
                    Label(ru ? "Настройки" : "Settings", systemImage: "gearshape")
                        .font(.subheadline.weight(.semibold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 12)
                        .background(palette.bgSurface, in: Capsule())
                        .overlay(Capsule().stroke(palette.borderSubtle, lineWidth: 1))
                        .foregroundStyle(palette.textPrimary)
                }
                .buttonStyle(.plain)
            }
        }
    }

    private func triggerChecklistCard(
        stepNumber: String,
        title: String,
        badge: String,
        steps: [String],
        isChecked: Binding<Bool>
    ) -> some View {
        glassCard {
            VStack(alignment: .leading, spacing: 12) {
                HStack(spacing: 10) {
                    Button {
                        withAnimation(.spring(response: 0.24)) {
                            isChecked.wrappedValue.toggle()
                        }
                    } label: {
                        Image(systemName: isChecked.wrappedValue ? "checkmark.circle.fill" : "circle")
                            .font(.system(size: 20))
                            .foregroundStyle(isChecked.wrappedValue ? palette.accentSuccess : palette.textMuted)
                    }
                    .buttonStyle(.plain)

                    Text("\(stepNumber). \(title)")
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(palette.textPrimary)

                    Spacer()

                    Text(badge)
                        .font(.caption2.weight(.medium))
                        .padding(.horizontal, 8)
                        .padding(.vertical, 3)
                        .background(palette.bgElevated, in: Capsule())
                        .overlay(Capsule().stroke(palette.borderSubtle, lineWidth: 1))
                        .foregroundStyle(palette.textMuted)
                }

                VStack(alignment: .leading, spacing: 7) {
                    ForEach(Array(steps.enumerated()), id: \.offset) { idx, line in
                        HStack(alignment: .top, spacing: 8) {
                            Text("\(idx + 1).")
                                .font(.caption.monospacedDigit().weight(.medium))
                                .foregroundStyle(palette.textMuted)
                                .frame(width: 14, alignment: .leading)
                            Text(line)
                                .font(.caption)
                                .foregroundStyle(palette.textSecondary)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
            }
        }
    }

    // MARK: Tab 3 — Live Shared History

    private var historySection: some View {
        VStack(spacing: 12) {
            HStack(spacing: 10) {
                HStack(spacing: 8) {
                    Image(systemName: "magnifyingglass")
                        .font(.subheadline)
                        .foregroundStyle(palette.textMuted)
                    TextField(ru ? "Поиск по истории..." : "Search history...", text: $viewModel.searchQuery)
                        .font(.subheadline)
                        .foregroundStyle(palette.textPrimary)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 10)
                .background(palette.bgSurface, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .stroke(palette.borderSubtle, lineWidth: 1)
                )

                if !viewModel.history.isEmpty {
                    Button {
                        viewModel.clearUnpinnedHistory()
                    } label: {
                        Image(systemName: "trash")
                            .font(.subheadline)
                            .foregroundStyle(palette.textSecondary)
                            .frame(width: 40, height: 40)
                            .background(palette.bgSurface, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                            .overlay(
                                RoundedRectangle(cornerRadius: 12, style: .continuous)
                                    .stroke(palette.borderSubtle, lineWidth: 1)
                            )
                    }
                    .buttonStyle(.plain)
                }
            }

            if viewModel.filteredHistory.isEmpty {
                glassCard {
                    VStack(spacing: 8) {
                        Image(systemName: "clock")
                            .font(.title2)
                            .foregroundStyle(palette.textMuted)
                        Text(ru ? "История пуста" : "No scan history yet")
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(palette.textPrimary)
                        Text(ru ? "Сканы из приложения, Share Sheet и Команд появятся здесь." : "Scans from App, Share Extension, and Shortcuts appear here.")
                            .font(.caption)
                            .foregroundStyle(palette.textSecondary)
                            .multilineTextAlignment(.center)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 18)
                }
            } else {
                ForEach(viewModel.filteredHistory) { record in
                    let secondaryLine = quietGlassSecondaryDetail(for: record.payload)
                    glassCard {
                        VStack(alignment: .leading, spacing: 10) {
                            HStack(spacing: 10) {
                                Image(systemName: record.payload.kind.sfSymbol)
                                    .font(.caption.weight(.medium))
                                    .foregroundStyle(palette.textSecondary)
                                    .frame(width: 30, height: 30)
                                    .background(palette.bgElevated, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                                    .overlay(
                                        RoundedRectangle(cornerRadius: 8, style: .continuous)
                                            .stroke(palette.borderSubtle, lineWidth: 1)
                                    )

                                VStack(alignment: .leading, spacing: 2) {
                                    HStack(spacing: 5) {
                                        if record.isPinned {
                                            Image(systemName: "pin.fill")
                                                .font(.caption2)
                                                .foregroundStyle(palette.textSecondary)
                                        }
                                        Text(record.payload.title)
                                            .font(.subheadline.weight(.semibold))
                                            .foregroundStyle(palette.textPrimary)
                                            .lineLimit(1)
                                    }
                                    if let secondaryLine {
                                        Text(secondaryLine)
                                            .font(.caption)
                                            .foregroundStyle(palette.textSecondary)
                                            .lineLimit(1)
                                    }
                                }

                                Spacer()

                                Button {
                                    viewModel.togglePin(record)
                                } label: {
                                    Image(systemName: record.isPinned ? "pin.slash" : "pin")
                                        .font(.caption)
                                        .foregroundStyle(palette.textMuted)
                                        .padding(6)
                                }
                                .buttonStyle(.plain)

                                Button {
                                    viewModel.deleteHistory(record)
                                } label: {
                                    Image(systemName: "xmark")
                                        .font(.caption2.weight(.semibold))
                                        .foregroundStyle(palette.textMuted)
                                        .padding(6)
                                }
                                .buttonStyle(.plain)
                            }

                            HStack(spacing: 10) {
                                Text(record.payload.kind.displayName(lang: viewModel.language))
                                    .font(.caption2)
                                    .foregroundStyle(palette.textMuted)
                                Text("·")
                                    .font(.caption2)
                                    .foregroundStyle(palette.textMuted)
                                Text(record.timestamp, style: .relative)
                                    .font(.caption2)
                                    .foregroundStyle(palette.textMuted)

                                Spacer()

                                Button(ru ? "Копировать" : "Copy") {
                                    viewModel.copyPayload(record.payload)
                                }
                                .font(.caption.weight(.medium))
                                .foregroundStyle(palette.textSecondary)
                                .buttonStyle(.plain)

                                if record.payload.actionURL != nil || record.payload.kind == .wifi {
                                    Button(record.payload.primaryLabel) {
                                        viewModel.executePrimaryAction(for: record.payload)
                                    }
                                    .font(.caption.weight(.semibold))
                                    .padding(.horizontal, 11)
                                    .padding(.vertical, 5)
                                    .background(palette.ctaBg, in: Capsule())
                                    .foregroundStyle(palette.ctaText)
                                    .buttonStyle(.plain)
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // MARK: Clean UpdateChecker Banner

    private func updateAvailableBanner(_ info: UpdateReleaseInfo) -> some View {
        HStack(spacing: 12) {
            Circle()
                .fill(palette.accentSuccess)
                .frame(width: 7, height: 7)

            VStack(alignment: .leading, spacing: 2) {
                Text(
                    ru
                        ? "Доступна версия \(info.latestVersion)"
                        : "ScreenQR \(info.latestVersion) available"
                )
                .font(.caption.weight(.semibold))
                .foregroundStyle(palette.textPrimary)

                if !info.releaseNotes.isEmpty {
                    Text(info.releaseNotes)
                        .font(.caption2)
                        .foregroundStyle(palette.textSecondary)
                        .lineLimit(2)
                }
            }

            Spacer(minLength: 6)

            if let targetURL = info.releasePageURL ?? info.pwaURL {
                Button {
                    UIApplication.shared.open(targetURL)
                } label: {
                    Text(ru ? "Обновить" : "Update")
                        .font(.caption2.weight(.semibold))
                        .padding(.horizontal, 11)
                        .padding(.vertical, 6)
                        .background(palette.ctaBg, in: Capsule())
                        .foregroundStyle(palette.ctaText)
                }
                .buttonStyle(.plain)
            }

            Button {
                withAnimation(.easeOut(duration: 0.2)) {
                    updateChecker.dismissBanner()
                }
            } label: {
                Image(systemName: "xmark")
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(palette.textMuted)
                    .padding(6)
            }
            .buttonStyle(.plain)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 11)
        .background(palette.bgSurface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .stroke(palette.borderStrong, lineWidth: 1)
        )
    }

    // MARK: Shared Quiet Glass Helpers

    private func glassCard<Content: View>(@ViewBuilder content: () -> Content) -> some View {
        content()
            .padding(16)
            .background(palette.bgSurface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 16, style: .continuous)
                    .stroke(palette.borderSubtle, lineWidth: 1)
            )
    }

    private func toastPill(_ message: String) -> some View {
        HStack(spacing: 8) {
            Circle()
                .fill(palette.accentSuccess)
                .frame(width: 6, height: 6)
            Text(message)
                .font(.caption.weight(.medium))
                .foregroundStyle(palette.textPrimary)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .background(palette.bgElevated, in: Capsule())
        .overlay(Capsule().stroke(palette.borderStrong, lineWidth: 1))
        .shadow(color: Color.black.opacity(palette.isDark ? 0.35 : 0.12), radius: 10, y: 4)
    }
}

// MARK: - Thin Emerald Corner Laser Bracket Shape

private struct QRLaserBracketShape: Shape {
    var cornerLengthRatio: CGFloat = 0.28

    func path(in rect: CGRect) -> Path {
        var path = Path()
        let len = max(8, min(rect.width, rect.height) * cornerLengthRatio)
        let minX = rect.minX
        let maxX = rect.maxX
        let minY = rect.minY
        let maxY = rect.maxY

        // Top-left corner bracket
        path.move(to: CGPoint(x: minX, y: minY + len))
        path.addLine(to: CGPoint(x: minX, y: minY))
        path.addLine(to: CGPoint(x: minX + len, y: minY))

        // Top-right corner bracket
        path.move(to: CGPoint(x: maxX - len, y: minY))
        path.addLine(to: CGPoint(x: maxX, y: minY))
        path.addLine(to: CGPoint(x: maxX, y: minY + len))

        // Bottom-right corner bracket
        path.move(to: CGPoint(x: maxX, y: maxY - len))
        path.addLine(to: CGPoint(x: maxX, y: maxY))
        path.addLine(to: CGPoint(x: maxX - len, y: maxY))

        // Bottom-left corner bracket
        path.move(to: CGPoint(x: minX + len, y: maxY))
        path.addLine(to: CGPoint(x: minX, y: maxY))
        path.addLine(to: CGPoint(x: minX, y: maxY - len))

        return path
    }
}

// MARK: - Annotated Screenshot Preview with Thin Emerald Laser Brackets

public struct QRAnnotatedImageCard: View {
    public let image: UIImage
    public let detections: [QRDetectionResult]
    @Binding public var selectedIndex: Int
    public let elapsedMs: Double
    public let lang: AppLanguage
    @Environment(\.colorScheme) private var colorScheme

    public init(
        image: UIImage,
        detections: [QRDetectionResult],
        selectedIndex: Binding<Int>,
        elapsedMs: Double,
        lang: AppLanguage
    ) {
        self.image = image
        self.detections = detections
        self._selectedIndex = selectedIndex
        self.elapsedMs = elapsedMs
        self.lang = lang
    }

    private var palette: QuietGlassPalette { QuietGlassPalette.resolve(for: colorScheme) }

    public var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 6) {
                Circle()
                    .fill(detections.isEmpty ? palette.textMuted : palette.accentSuccess)
                    .frame(width: 6, height: 6)
                Text(lang == .ru ? "Найдено QR: \(detections.count)" : "Detected QR: \(detections.count)")
                    .font(.caption.weight(.medium))
                    .foregroundStyle(palette.textSecondary)
                Spacer()
                Text("\(Int(elapsedMs.rounded())) \(lang == .ru ? "мс" : "ms") · Vision")
                    .font(.caption2.monospacedDigit())
                    .foregroundStyle(palette.textMuted)
            }

            GeometryReader { geo in
                let aspect = image.size.width / max(image.size.height, 1)
                let fittedSize = fitSize(aspect: aspect, in: geo.size)
                let offsetX = (geo.size.width - fittedSize.width) / 2
                let offsetY = (geo.size.height - fittedSize.height) / 2

                ZStack(alignment: .topLeading) {
                    Image(uiImage: image)
                        .resizable()
                        .aspectRatio(contentMode: .fit)
                        .frame(width: fittedSize.width, height: fittedSize.height)
                        .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                        .position(x: geo.size.width / 2, y: geo.size.height / 2)

                    ForEach(Array(detections.enumerated()), id: \.element.id) { idx, det in
                        let rect = CGRect(
                            x: offsetX + det.boundingBox.x * fittedSize.width,
                            y: offsetY + det.boundingBox.y * fittedSize.height,
                            width: max(22, det.boundingBox.width * fittedSize.width),
                            height: max(22, det.boundingBox.height * fittedSize.height)
                        )
                        let isSelected = idx == selectedIndex
                        ZStack(alignment: .topLeading) {
                            QRLaserBracketShape()
                                .stroke(
                                    isSelected ? palette.laserPrimary : palette.laserSecondary.opacity(0.85),
                                    style: StrokeStyle(
                                        lineWidth: isSelected ? 2.0 : 1.5,
                                        lineCap: .round,
                                        lineJoin: .round
                                    )
                                )
                                .frame(width: rect.width, height: rect.height)

                            if detections.count > 1 {
                                Text("\(idx + 1)")
                                    .font(.system(size: 10, weight: .semibold).monospacedDigit())
                                    .foregroundStyle(isSelected ? palette.ctaText : palette.textPrimary)
                                    .padding(.horizontal, 6)
                                    .padding(.vertical, 2)
                                    .background(
                                        isSelected ? palette.ctaBg : palette.bgSurface.opacity(0.9),
                                        in: Capsule()
                                    )
                                    .overlay(Capsule().stroke(palette.borderSubtle, lineWidth: 1))
                                    .offset(x: 4, y: -10)
                            }
                        }
                        .frame(width: rect.width, height: rect.height)
                        .contentShape(Rectangle())
                        .position(x: rect.midX, y: rect.midY)
                        .onTapGesture {
                            withAnimation(.spring(response: 0.24)) {
                                selectedIndex = idx
                            }
                        }
                    }
                }
            }
            .frame(height: 216)
        }
        .padding(16)
        .background(palette.bgSurface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .stroke(palette.borderSubtle, lineWidth: 1)
        )
    }

    private func fitSize(aspect: CGFloat, in container: CGSize) -> CGSize {
        let containerAspect = container.width / max(container.height, 1)
        if aspect > containerAspect {
            return CGSize(width: container.width, height: container.width / max(aspect, 0.01))
        } else {
            return CGSize(width: container.height * aspect, height: container.height)
        }
    }
}

// MARK: - Quiet Glass Payload Result Card (Zero Domain Repetition)

public struct PayloadResultCard: View {
    public let payload: ParsedPayload
    public let isHighlighted: Bool
    public let lang: AppLanguage
    public let onPrimary: () -> Void
    public let onCopy: () -> Void
    @Environment(\.colorScheme) private var colorScheme

    public init(
        payload: ParsedPayload,
        isHighlighted: Bool,
        lang: AppLanguage,
        onPrimary: @escaping () -> Void,
        onCopy: @escaping () -> Void
    ) {
        self.payload = payload
        self.isHighlighted = isHighlighted
        self.lang = lang
        self.onPrimary = onPrimary
        self.onCopy = onCopy
    }

    private var palette: QuietGlassPalette { QuietGlassPalette.resolve(for: colorScheme) }
    private var secondaryLine: String? { quietGlassSecondaryDetail(for: payload) }

    public var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            // Row 1: Quiet Meta Header
            HStack(spacing: 8) {
                Image(systemName: payload.kind.sfSymbol)
                    .font(.caption.weight(.medium))
                    .foregroundStyle(palette.textSecondary)

                Text(payload.kind.displayName(lang: lang))
                    .font(.caption.weight(.medium))
                    .foregroundStyle(palette.textSecondary)

                Spacer()

                if payload.riskLevel == .safe {
                    HStack(spacing: 5) {
                        Circle()
                            .fill(palette.accentSuccess)
                            .frame(width: 6, height: 6)
                        Text(payload.riskLevel.badgeLabel(lang: lang))
                            .font(.caption2.weight(.medium))
                            .foregroundStyle(palette.textMuted)
                    }
                } else {
                    Text(payload.riskLevel.badgeLabel(lang: lang))
                        .font(.caption2.weight(.semibold))
                        .padding(.horizontal, 8)
                        .padding(.vertical, 3)
                        .foregroundStyle(palette.riskAccent(for: payload.riskLevel))
                        .background(palette.riskSoftBackground(for: payload.riskLevel), in: Capsule())
                        .overlay(Capsule().stroke(palette.riskBorder(for: payload.riskLevel), lineWidth: 1))
                }
            }

            // Row 2: Hero Payload (Shown Once, Zero Repetition)
            VStack(alignment: .leading, spacing: 4) {
                Text(payload.title)
                    .font(.system(size: 16, weight: .semibold))
                    .foregroundStyle(palette.textPrimary)
                    .lineLimit(2)
                    .textSelection(.enabled)

                if let secondaryLine {
                    Text(secondaryLine)
                        .font(.system(size: 12))
                        .foregroundStyle(palette.textSecondary)
                        .lineLimit(2)
                        .textSelection(.enabled)
                }
            }

            // Inline Security Shield Banner (Strictly Caution / Danger Only)
            if payload.riskLevel != .safe && !payload.riskReasons.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(payload.riskReasons, id: \.self) { reason in
                        Label(reason, systemImage: "exclamationmark.shield")
                            .font(.caption)
                            .foregroundStyle(palette.riskAccent(for: payload.riskLevel))
                    }
                }
                .padding(10)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(
                    palette.riskSoftBackground(for: payload.riskLevel),
                    in: RoundedRectangle(cornerRadius: 10, style: .continuous)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                        .stroke(palette.riskBorder(for: payload.riskLevel), lineWidth: 1)
                )
            }

            // Row 3: Monochrome Primary Pill CTA + Quiet Icon Actions
            HStack(spacing: 8) {
                Button(action: onPrimary) {
                    Text(payload.primaryLabel)
                        .font(.subheadline.weight(.semibold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 11)
                        .background(
                            payload.riskLevel == .danger ? palette.accentDangerSoft : palette.ctaBg,
                            in: Capsule()
                        )
                        .overlay(
                            Capsule().stroke(
                                payload.riskLevel == .danger ? palette.accentDangerBorder : Color.clear,
                                lineWidth: 1
                            )
                        )
                        .foregroundStyle(payload.riskLevel == .danger ? palette.accentDanger : palette.ctaText)
                }
                .buttonStyle(.plain)

                Button(action: onCopy) {
                    Image(systemName: "doc.on.clipboard")
                        .font(.subheadline.weight(.medium))
                        .frame(width: 42, height: 40)
                        .background(palette.bgElevated, in: Capsule())
                        .overlay(Capsule().stroke(palette.borderSubtle, lineWidth: 1))
                        .foregroundStyle(palette.textPrimary)
                }
                .buttonStyle(.plain)

                ShareLink(item: payload.raw) {
                    Image(systemName: "square.and.arrow.up")
                        .font(.subheadline.weight(.medium))
                        .frame(width: 42, height: 40)
                        .background(palette.bgElevated, in: Capsule())
                        .overlay(Capsule().stroke(palette.borderSubtle, lineWidth: 1))
                        .foregroundStyle(palette.textPrimary)
                }
                .buttonStyle(.plain)
            }
        }
        .padding(16)
        .background(palette.bgSurface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .stroke(isHighlighted ? palette.borderStrong : palette.borderSubtle, lineWidth: 1)
        )
    }
}
