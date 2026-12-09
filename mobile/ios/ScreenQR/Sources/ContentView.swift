import AppIntents
import PhotosUI
import SwiftUI
import UIKit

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
                        ? "Найдено QR: \(parsed.count) • Скопировано (\(Int(batch.elapsedMs.rounded())) мс)"
                        : "Found \(parsed.count) QR • Copied (\(Int(batch.elapsedMs.rounded())) ms)"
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
        showToast(language == .ru ? "Скопировано в буфер обмена" : "Copied to clipboard")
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
        showToast(language == .ru ? "История очищена (закреплённые сохранены)" : "History cleared (pinned kept)")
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
        withAnimation(.spring(response: 0.3, dampingFraction: 0.85)) {
            toastBanner = text
        }
        Task {
            try? await Task.sleep(nanoseconds: 2_800_000_000)
            if toastBanner == text {
                withAnimation(.easeOut(duration: 0.25)) {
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

// MARK: - Main Dark-Glass Dashboard View

public struct ContentView: View {
    @ObservedObject var viewModel: ScreenQRViewModel
    @StateObject private var updateChecker = UpdateChecker()
    @State private var photoPickerItem: PhotosPickerItem?

    public init(viewModel: ScreenQRViewModel) {
        self.viewModel = viewModel
    }

    private var ru: Bool { viewModel.language == .ru }

    public var body: some View {
        ZStack(alignment: .top) {
            backgroundGradient.ignoresSafeArea()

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
                    .padding(.top, 12)
                    .padding(.bottom, 32)
                }
            }

            if let toast = viewModel.toastBanner {
                toastPill(toast)
                    .padding(.top, 12)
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

    // MARK: Visual Foundation

    private var backgroundGradient: some View {
        ZStack {
            Color(red: 0.04, green: 0.05, blue: 0.09)
            RadialGradient(
                colors: [Color.cyan.opacity(0.22), Color.clear],
                center: .topLeading,
                startRadius: 20,
                endRadius: 340
            )
            RadialGradient(
                colors: [Color.teal.opacity(0.16), Color.clear],
                center: .bottomTrailing,
                startRadius: 30,
                endRadius: 380
            )
        }
    }

    private var headerBar: some View {
        HStack(spacing: 12) {
            ZStack {
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .fill(
                        LinearGradient(
                            colors: [Color.cyan, Color.teal],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        )
                    )
                    .frame(width: 40, height: 40)
                Image(systemName: "qrcode.viewfinder")
                    .font(.title3.weight(.bold))
                    .foregroundStyle(.black)
            }

            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Text("ScreenQR")
                        .font(.title3.weight(.bold))
                        .foregroundStyle(.white)
                    Text("v\(updateChecker.currentVersion)")
                        .font(.caption2.monospaced().weight(.semibold))
                        .foregroundStyle(.cyan.opacity(0.9))
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .background(Color.cyan.opacity(0.14), in: Capsule())
                }
                Text(ru ? "Мгновенный QR-сканер экрана • Vision" : "Instant Screen QR • Apple Vision")
                    .font(.caption)
                    .foregroundStyle(.white.opacity(0.65))
            }

            Spacer()

            Button {
                viewModel.toggleLanguage()
            } label: {
                Text(ru ? "RU" : "EN")
                    .font(.caption.weight(.bold))
                    .foregroundStyle(.cyan)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 6)
                    .background(.ultraThinMaterial, in: Capsule())
                    .overlay(Capsule().stroke(Color.cyan.opacity(0.45), lineWidth: 1))
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
    }

    private var segmentedTabs: some View {
        HStack(spacing: 8) {
            tabButton(.scanner, icon: "qrcode.viewfinder", title: ru ? "Сканер" : "Scan")
            tabButton(.triggers, icon: "hand.tap.fill", title: ru ? "Триггеры" : "Instant Setup")
            tabButton(.history, icon: "clock.arrow.circlepath", title: ru ? "История" : "History")
        }
        .padding(4)
        .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .stroke(Color.white.opacity(0.10), lineWidth: 1)
        )
        .padding(.horizontal, 16)
        .padding(.bottom, 6)
    }

    private func tabButton(_ tab: ScreenQRViewModel.Tab, icon: String, title: String) -> some View {
        let active = (viewModel.selectedTab == tab)
        return Button {
            withAnimation(.spring(response: 0.25, dampingFraction: 0.85)) {
                viewModel.selectedTab = tab
            }
            if tab == .history {
                viewModel.reloadHistory()
            }
        } label: {
            HStack(spacing: 6) {
                Image(systemName: icon)
                    .font(.caption.weight(.semibold))
                Text(title)
                    .font(.caption.weight(.semibold))
                    .lineLimit(1)
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, 9)
            .foregroundStyle(active ? .black : .white.opacity(0.75))
            .background(
                active
                    ? AnyShapeStyle(LinearGradient(colors: [.cyan, .teal], startPoint: .leading, endPoint: .trailing))
                    : AnyShapeStyle(Color.clear),
                in: RoundedRectangle(cornerRadius: 10, style: .continuous)
            )
        }
    }

    // MARK: Tab 1 — Scanner Dashboard

    private var scannerSection: some View {
        VStack(spacing: 14) {
            // Dual Hero Action Buttons
            HStack(spacing: 12) {
                Button {
                    Task { await viewModel.scanClipboard() }
                } label: {
                    VStack(spacing: 8) {
                        Image(systemName: "doc.on.clipboard.fill")
                            .font(.title2)
                            .foregroundStyle(.cyan)
                        Text(ru ? "Из буфера" : "Clipboard")
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(.white)
                        Text(ru ? "Скриншот / текст" : "Image / text")
                            .font(.caption2)
                            .foregroundStyle(.white.opacity(0.6))
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 18)
                    .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
                    .overlay(
                        RoundedRectangle(cornerRadius: 18, style: .continuous)
                            .stroke(Color.cyan.opacity(0.35), lineWidth: 1)
                    )
                }

                PhotosPicker(selection: $photoPickerItem, matching: .images, photoLibrary: .shared()) {
                    VStack(spacing: 8) {
                        Image(systemName: "photo.on.rectangle.angled")
                            .font(.title2)
                            .foregroundStyle(.teal)
                        Text(ru ? "Скриншот / Фото" : "Pick Photo")
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(.white)
                        Text(ru ? "Без лишних прав" : "Private picker")
                            .font(.caption2)
                            .foregroundStyle(.white.opacity(0.6))
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 18)
                    .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
                    .overlay(
                        RoundedRectangle(cornerRadius: 18, style: .continuous)
                            .stroke(Color.teal.opacity(0.35), lineWidth: 1)
                    )
                }
            }

            if viewModel.isScanning {
                HStack(spacing: 10) {
                    ProgressView().tint(.cyan)
                    Text(ru ? "Apple Vision анализирует изображение..." : "Apple Vision scanning...")
                        .font(.subheadline)
                        .foregroundStyle(.white.opacity(0.85))
                }
                .frame(maxWidth: .infinity)
                .padding(14)
                .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 14))
            }

            if let status = viewModel.statusMessage {
                HStack(spacing: 10) {
                    Image(systemName: "info.circle.fill").foregroundStyle(.orange)
                    Text(status)
                        .font(.footnote)
                        .foregroundStyle(.white.opacity(0.9))
                    Spacer()
                }
                .padding(14)
                .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 14))
                .overlay(RoundedRectangle(cornerRadius: 14).stroke(Color.orange.opacity(0.35), lineWidth: 1))
            }

            // Annotated Screenshot Preview with Laser Bounding Boxes
            if let img = viewModel.lastImage {
                QRAnnotatedImageCard(
                    image: img,
                    detections: viewModel.detections,
                    selectedIndex: $viewModel.selectedDetectionIndex,
                    elapsedMs: viewModel.elapsedMs,
                    lang: viewModel.language
                )
            }

            // Decoded Payload Cards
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

            // Preferences Strip
            glassCard {
                VStack(spacing: 12) {
                    Toggle(isOn: $viewModel.autoCopyEnabled) {
                        Label(
                            ru ? "Автокопирование в буфер обмена" : "Auto-copy decoded result",
                            systemImage: "doc.on.clipboard"
                        )
                        .font(.subheadline)
                    }
                    .tint(.cyan)

                    Divider().overlay(Color.white.opacity(0.1))

                    Toggle(isOn: $viewModel.saveSensitiveHistory) {
                        Label(
                            ru ? "Сохранять 2FA/OTP ключи в историю" : "Store 2FA/OTP secrets in history",
                            systemImage: "lock.shield"
                        )
                        .font(.subheadline)
                    }
                    .tint(.orange)
                }
            }
        }
    }

    private var emptyHeroHintCard: some View {
        glassCard {
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    Image(systemName: "bolt.shield.fill")
                        .foregroundStyle(.cyan)
                    Text(ru ? "Сканирование < 0.5с из любого приложения" : "< 0.5s Scanning From Any App")
                        .font(.subheadline.weight(.semibold))
                }
                Text(
                    ru
                        ? "Настройте двойной стук по задней крышке (Back Tap), кнопку действия или iOS 18 Control Center во вкладке «Триггеры» — срабатывает мгновенно и сохраняется после каждой перезагрузки iPhone."
                        : "Set up Back Tap, Action Button, or iOS 18 Control Center in the Instant Setup tab — triggers from any app and survives every iPhone reboot forever."
                )
                .font(.footnote)
                .foregroundStyle(.white.opacity(0.75))

                HStack(spacing: 10) {
                    Button {
                        withAnimation { viewModel.selectedTab = .triggers }
                    } label: {
                        Label(ru ? "Настроить за 30 сек" : "30-Sec Setup", systemImage: "arrow.right.circle.fill")
                            .font(.caption.weight(.semibold))
                            .padding(.horizontal, 12)
                            .padding(.vertical, 8)
                            .background(Color.cyan, in: Capsule())
                            .foregroundStyle(.black)
                    }

                    if #available(iOS 16.0, *) {
                        ShortcutsLink()
                            .shortcutsLinkStyle(.darkOutline)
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
                    Image(systemName: "checkmark.seal.fill")
                        .font(.title2)
                        .foregroundStyle(.green)
                    VStack(alignment: .leading, spacing: 4) {
                        Text(ru ? "Работает после каждой перезагрузки iOS" : "Survives Every iOS Reboot Forever")
                            .font(.subheadline.weight(.bold))
                        Text(
                            ru
                                ? "iOS запрещает скрытый захват экрана в фоне, поэтому ScreenQR использует системные триггеры Apple: Back Tap, Кнопка действия, Пункт управления iOS 18 и Share Sheet — 100% локально и без слежки."
                                : "iOS sandboxes silent background screen recording. ScreenQR pairs Apple Vision with native system triggers (Back Tap, Action Button, iOS 18 Control Center & Share Sheet) for <0.5s 100% offline scanning."
                        )
                        .font(.caption)
                        .foregroundStyle(.white.opacity(0.72))
                    }
                }
            }

            triggerChecklistCard(
                stepNumber: "1",
                title: ru ? "Касание задней панели (Back Tap)" : "Back Tap (All iPhones 8+)",
                badge: ru ? "Хит • < 0.5с" : "Best • < 0.5s",
                steps: ru
                    ? [
                        "Откройте «Команды» -> добавьте быструю команду ScreenQR (Снимок экрана -> Scan Screen QR).",
                        "Откройте Настройки -> Универсальный доступ -> Касание -> Касание задней панели.",
                        "Выберите «Двойное касание» -> «ScreenQR»."
                    ]
                    : [
                        "Open Apple Shortcuts -> confirm the ScreenQR shortcut (Take Screenshot -> Scan Screen QR).",
                        "Open Settings -> Accessibility -> Touch -> Back Tap.",
                        "Pick Double Tap -> select \"ScreenQR\"."
                    ],
                isChecked: $viewModel.checklistBackTapDone
            )

            triggerChecklistCard(
                stepNumber: "2",
                title: ru ? "Кнопка действия (Action Button)" : "Action Button (iPhone 15 Pro / 16+)",
                badge: "1-Click Hardware",
                steps: ru
                    ? [
                        "Откройте Настройки -> Кнопка действия.",
                        "Пролистайте до пункта «Быстрая команда».",
                        "Выберите «ScreenQR» — теперь зажатие боковой кнопки мгновенно считывает QR с экрана."
                    ]
                    : [
                        "Open Settings -> Action Button.",
                        "Swipe to \"Shortcut\".",
                        "Select \"ScreenQR\" — holding the side button instantly decodes any QR on screen."
                    ],
                isChecked: $viewModel.checklistActionButtonDone
            )

            triggerChecklistCard(
                stepNumber: "3",
                title: ru ? "Пункт управления iOS 18 и Share Sheet" : "iOS 18 Control Center & Share Sheet",
                badge: "iOS 16–18",
                steps: ru
                    ? [
                        "Share Sheet (везде): сделайте скриншот -> нажмите миниатюру -> Поделиться -> ScreenQR.",
                        "iOS 18 Пункт управления: свайп сверху-справа -> «+» -> «Добавить элемент» -> ScreenQR."
                    ]
                    : [
                        "Share Sheet (all iOS): take a screenshot -> tap preview -> Share -> ScreenQR.",
                        "iOS 18 Control Center: swipe top-right -> '+' -> Add a Control -> ScreenQR."
                    ],
                isChecked: $viewModel.checklistControlCenterDone
            )

            HStack(spacing: 12) {
                Button {
                    viewModel.openShortcutsApp()
                } label: {
                    Label(ru ? "Открыть «Команды»" : "Open Shortcuts", systemImage: "square.stack.3d.up.fill")
                        .font(.subheadline.weight(.semibold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 12)
                        .background(Color.cyan, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                        .foregroundStyle(.black)
                }

                Button {
                    viewModel.openIOSSettings()
                } label: {
                    Label(ru ? "Настройки iOS" : "iOS Settings", systemImage: "gearshape.fill")
                        .font(.subheadline.weight(.semibold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 12)
                        .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                        .overlay(RoundedRectangle(cornerRadius: 12).stroke(Color.white.opacity(0.18), lineWidth: 1))
                        .foregroundStyle(.white)
                }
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
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    Button {
                        withAnimation(.spring(response: 0.25)) {
                            isChecked.wrappedValue.toggle()
                        }
                    } label: {
                        Image(systemName: isChecked.wrappedValue ? "checkmark.circle.fill" : "circle")
                            .font(.title3)
                            .foregroundStyle(isChecked.wrappedValue ? .green : .cyan)
                    }

                    Text("\(stepNumber). \(title)")
                        .font(.subheadline.weight(.bold))
                        .foregroundStyle(.white)

                    Spacer()

                    Text(badge)
                        .font(.caption2.weight(.bold))
                        .padding(.horizontal, 8)
                        .padding(.vertical, 4)
                        .background(Color.cyan.opacity(0.18), in: Capsule())
                        .foregroundStyle(.cyan)
                }

                VStack(alignment: .leading, spacing: 6) {
                    ForEach(Array(steps.enumerated()), id: \.offset) { idx, line in
                        HStack(alignment: .top, spacing: 8) {
                            Text("\(idx + 1).")
                                .font(.caption.monospacedDigit().weight(.bold))
                                .foregroundStyle(.teal)
                            Text(line)
                                .font(.caption)
                                .foregroundStyle(.white.opacity(0.82))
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
                HStack {
                    Image(systemName: "magnifyingglass").foregroundStyle(.white.opacity(0.5))
                    TextField(ru ? "Поиск по истории..." : "Search history...", text: $viewModel.searchQuery)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 10)
                .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 12))

                if !viewModel.history.isEmpty {
                    Button {
                        viewModel.clearUnpinnedHistory()
                    } label: {
                        Image(systemName: "trash")
                            .foregroundStyle(.red.opacity(0.9))
                            .padding(10)
                            .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 12))
                    }
                }
            }

            if viewModel.filteredHistory.isEmpty {
                glassCard {
                    VStack(spacing: 8) {
                        Image(systemName: "clock.badge.questionmark")
                            .font(.largeTitle)
                            .foregroundStyle(.white.opacity(0.35))
                        Text(ru ? "История пуста" : "No scan history yet")
                            .font(.subheadline.weight(.semibold))
                        Text(ru ? "Сканы из приложения, Share Sheet и Быстрых команд появятся здесь." : "Scans from App, Share Extension, and Shortcuts appear here.")
                            .font(.caption)
                            .foregroundStyle(.white.opacity(0.6))
                            .multilineTextAlignment(.center)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 18)
                }
            } else {
                ForEach(viewModel.filteredHistory) { record in
                    glassCard {
                        VStack(alignment: .leading, spacing: 8) {
                            HStack(spacing: 10) {
                                Image(systemName: record.payload.kind.sfSymbol)
                                    .foregroundStyle(.cyan)
                                    .frame(width: 28, height: 28)
                                    .background(Color.cyan.opacity(0.14), in: RoundedRectangle(cornerRadius: 8))

                                VStack(alignment: .leading, spacing: 2) {
                                    HStack(spacing: 5) {
                                        if record.isPinned {
                                            Image(systemName: "pin.fill")
                                                .font(.caption2)
                                                .foregroundStyle(.yellow)
                                        }
                                        Text(record.payload.title)
                                            .font(.subheadline.weight(.semibold))
                                            .lineLimit(1)
                                    }
                                    Text(record.payload.displayRaw)
                                        .font(.caption.monospaced())
                                        .foregroundStyle(.white.opacity(0.65))
                                        .lineLimit(2)
                                }

                                Spacer()

                                Button {
                                    viewModel.togglePin(record)
                                } label: {
                                    Image(systemName: record.isPinned ? "pin.slash" : "pin")
                                        .font(.caption)
                                        .foregroundStyle(.yellow)
                                }

                                Button {
                                    viewModel.deleteHistory(record)
                                } label: {
                                    Image(systemName: "xmark.circle.fill")
                                        .font(.caption)
                                        .foregroundStyle(.white.opacity(0.45))
                                }
                            }

                            HStack(spacing: 10) {
                                Text(record.timestamp, style: .relative)
                                    .font(.caption2)
                                    .foregroundStyle(.white.opacity(0.45))
                                Spacer()
                                Button(ru ? "Копировать" : "Copy") {
                                    viewModel.copyPayload(record.payload)
                                }
                                .font(.caption.weight(.semibold))
                                .foregroundStyle(.cyan)

                                if record.payload.actionURL != nil || record.payload.kind == .wifi {
                                    Button(record.payload.primaryLabel) {
                                        viewModel.executePrimaryAction(for: record.payload)
                                    }
                                    .font(.caption.weight(.semibold))
                                    .padding(.horizontal, 10)
                                    .padding(.vertical, 4)
                                    .background(Color.cyan.opacity(0.2), in: Capsule())
                                    .foregroundStyle(.cyan)
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    private func updateAvailableBanner(_ info: UpdateReleaseInfo) -> some View {
        HStack(spacing: 10) {
            Image(systemName: "arrow.down.circle.fill")
                .font(.title3)
                .foregroundStyle(.cyan)

            VStack(alignment: .leading, spacing: 2) {
                Text(
                    ru
                        ? "Доступна новая версия ScreenQR v\(info.latestVersion)"
                        : "ScreenQR v\(info.latestVersion) is available"
                )
                .font(.caption.weight(.bold))
                .foregroundStyle(.white)

                if !info.releaseNotes.isEmpty {
                    Text(info.releaseNotes)
                        .font(.caption2)
                        .foregroundStyle(.white.opacity(0.72))
                        .lineLimit(2)
                }
            }

            Spacer(minLength: 6)

            if let targetURL = info.releasePageURL ?? info.pwaURL {
                Button {
                    UIApplication.shared.open(targetURL)
                } label: {
                    Text(ru ? "Обновить" : "Update")
                        .font(.caption2.weight(.bold))
                        .padding(.horizontal, 10)
                        .padding(.vertical, 6)
                        .background(Color.cyan, in: Capsule())
                        .foregroundStyle(.black)
                }
            }

            Button {
                withAnimation(.easeOut(duration: 0.2)) {
                    updateChecker.dismissBanner()
                }
            } label: {
                Image(systemName: "xmark")
                    .font(.caption2.weight(.bold))
                    .foregroundStyle(.white.opacity(0.55))
                    .padding(6)
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
        .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .stroke(Color.cyan.opacity(0.42), lineWidth: 1)
        )
    }

    // MARK: Shared Glass Helpers

    private func glassCard<Content: View>(@ViewBuilder content: () -> Content) -> some View {
        content()
            .padding(14)
            .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 18, style: .continuous)
                    .stroke(Color.white.opacity(0.10), lineWidth: 1)
            )
    }

    private func toastPill(_ message: String) -> some View {
        HStack(spacing: 8) {
            Image(systemName: "checkmark.circle.fill").foregroundStyle(.cyan)
            Text(message)
                .font(.caption.weight(.semibold))
                .foregroundStyle(.white)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 9)
        .background(.ultraThinMaterial, in: Capsule())
        .overlay(Capsule().stroke(Color.cyan.opacity(0.5), lineWidth: 1))
        .shadow(color: .black.opacity(0.35), radius: 12, y: 6)
    }
}

// MARK: - Annotated Screenshot Preview with Laser Bounding Boxes

public struct QRAnnotatedImageCard: View {
    public let image: UIImage
    public let detections: [QRDetectionResult]
    @Binding public var selectedIndex: Int
    public let elapsedMs: Double
    public let lang: AppLanguage

    public var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Label(
                    lang == .ru ? "Найдено QR: \(detections.count)" : "Detected QR: \(detections.count)",
                    systemImage: "viewfinder"
                )
                .font(.caption.weight(.bold))
                .foregroundStyle(.cyan)
                Spacer()
                Text("\(Int(elapsedMs.rounded())) ms • Vision")
                    .font(.caption2.monospacedDigit())
                    .foregroundStyle(.white.opacity(0.6))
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
                            width: max(18, det.boundingBox.width * fittedSize.width),
                            height: max(18, det.boundingBox.height * fittedSize.height)
                        )
                        let isSelected = idx == selectedIndex
                        RoundedRectangle(cornerRadius: 6)
                            .stroke(isSelected ? Color.cyan : Color.green.opacity(0.85), lineWidth: isSelected ? 3 : 2)
                            .background(
                                RoundedRectangle(cornerRadius: 6)
                                    .fill((isSelected ? Color.cyan : Color.green).opacity(0.16))
                            )
                            .frame(width: rect.width, height: rect.height)
                            .position(x: rect.midX, y: rect.midY)
                            .onTapGesture {
                                withAnimation(.spring(response: 0.25)) {
                                    selectedIndex = idx
                                }
                            }
                    }
                }
            }
            .frame(height: 220)
        }
        .padding(14)
        .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 18, style: .continuous)
                .stroke(Color.cyan.opacity(0.25), lineWidth: 1)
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

// MARK: - Rich Payload Result Card

public struct PayloadResultCard: View {
    public let payload: ParsedPayload
    public let isHighlighted: Bool
    public let lang: AppLanguage
    public let onPrimary: () -> Void
    public let onCopy: () -> Void

    private var riskColor: Color {
        switch payload.riskLevel {
        case .safe: return .green
        case .caution: return .orange
        case .danger: return .red
        }
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 10) {
                Image(systemName: payload.kind.sfSymbol)
                    .font(.headline)
                    .foregroundStyle(riskColor)
                    .frame(width: 36, height: 36)
                    .background(riskColor.opacity(0.16), in: RoundedRectangle(cornerRadius: 10))

                VStack(alignment: .leading, spacing: 2) {
                    Text(payload.title)
                        .font(.headline)
                        .foregroundStyle(.white)
                        .lineLimit(2)
                    Text(payload.kind.displayName(lang: lang))
                        .font(.caption)
                        .foregroundStyle(.white.opacity(0.65))
                }

                Spacer()

                Text(payload.riskLevel.badgeLabel(lang: lang))
                    .font(.caption2.weight(.bold))
                    .padding(.horizontal, 9)
                    .padding(.vertical, 4)
                    .foregroundStyle(riskColor)
                    .background(riskColor.opacity(0.16), in: Capsule())
            }

            Text(payload.displayRaw)
                .font(.system(.caption, design: .monospaced))
                .foregroundStyle(.white.opacity(0.88))
                .textSelection(.enabled)
                .padding(10)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(Color.black.opacity(0.32), in: RoundedRectangle(cornerRadius: 10))

            if !payload.riskReasons.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(payload.riskReasons, id: \.self) { reason in
                        Label(reason, systemImage: "exclamationmark.shield.fill")
                            .font(.caption)
                            .foregroundStyle(riskColor)
                    }
                }
                .padding(10)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(riskColor.opacity(0.12), in: RoundedRectangle(cornerRadius: 10))
            }

            HStack(spacing: 10) {
                Button(action: onPrimary) {
                    Text(payload.primaryLabel)
                        .font(.subheadline.weight(.semibold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 10)
                        .background(
                            payload.riskLevel == .danger ? Color.red.opacity(0.85) : Color.cyan,
                            in: RoundedRectangle(cornerRadius: 11, style: .continuous)
                        )
                        .foregroundStyle(payload.riskLevel == .danger ? .white : .black)
                }

                Button(action: onCopy) {
                    Image(systemName: "doc.on.clipboard")
                        .font(.subheadline.weight(.semibold))
                        .padding(.horizontal, 14)
                        .padding(.vertical, 10)
                        .background(Color.white.opacity(0.12), in: RoundedRectangle(cornerRadius: 11))
                        .foregroundStyle(.white)
                }

                ShareLink(item: payload.raw) {
                    Image(systemName: "square.and.arrow.up")
                        .font(.subheadline.weight(.semibold))
                        .padding(.horizontal, 14)
                        .padding(.vertical, 10)
                        .background(Color.white.opacity(0.12), in: RoundedRectangle(cornerRadius: 11))
                        .foregroundStyle(.white)
                }
            }
        }
        .padding(14)
        .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 18, style: .continuous)
                .stroke(isHighlighted ? Color.cyan.opacity(0.65) : Color.white.opacity(0.10), lineWidth: isHighlighted ? 1.5 : 1)
        )
    }
}
