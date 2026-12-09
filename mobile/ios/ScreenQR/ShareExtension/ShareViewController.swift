import SwiftUI
import UIKit
import UniformTypeIdentifiers

// MARK: - Share Extension View Controller (Screenshot -> Share -> ScreenQR Quiet Glass Overlay)

/// Instant iOS Share Extension enabling zero-save QR decoding directly from the Screenshot preview
/// (`Take Screenshot -> Tap Preview -> Share -> ScreenQR`), Photos, Safari, or Telegram.
@objc(ShareViewController)
final class ShareViewController: UIViewController {

    private var hostingController: UIHostingController<ShareOverlayView>?
    private let state = ShareDecoderState()

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .clear

        let overlay = ShareOverlayView(
            state: state,
            onOpenURL: { [weak self] url in
                self?.openHostURL(url)
            },
            onClose: { [weak self] in
                self?.finishExtension()
            }
        )

        let host = UIHostingController(rootView: overlay)
        host.view.backgroundColor = .clear
        host.view.translatesAutoresizingMaskIntoConstraints = false
        addChild(host)
        view.addSubview(host.view)
        NSLayoutConstraint.activate([
            host.view.topAnchor.constraint(equalTo: view.topAnchor),
            host.view.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            host.view.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            host.view.trailingAnchor.constraint(equalTo: view.trailingAnchor)
        ])
        host.didMove(toParent: self)
        self.hostingController = host

        Task { [weak self] in
            await self?.processSharedItems()
        }
    }

    private func processSharedItems() async {
        let lang = SharedHistoryStore.shared.language
        await MainActor.run {
            state.language = lang
            state.isLoading = true
        }

        guard let items = extensionContext?.inputItems as? [NSExtensionItem] else {
            await MainActor.run {
                state.isLoading = false
                state.errorMessage = lang == .ru ? "Изображение не передано." : "No image shared."
            }
            return
        }

        for item in items {
            guard let attachments = item.attachments else { continue }
            for provider in attachments {
                if let image = await loadImage(from: provider) {
                    await decodeSharedImage(image, lang: lang)
                    return
                }
            }
        }

        await MainActor.run {
            state.isLoading = false
            state.errorMessage = lang == .ru
                ? "Поделитесь скриншотом или картинкой с QR-кодом."
                : "Please share a screenshot or image containing a QR code."
        }
    }

    private func loadImage(from provider: NSItemProvider) async -> UIImage? {
        let candidateTypes: [String] = [
            UTType.image.identifier,
            UTType.png.identifier,
            UTType.jpeg.identifier,
            UTType.heic.identifier,
            UTType.fileURL.identifier
        ]

        for typeId in candidateTypes where provider.hasItemConformingToTypeIdentifier(typeId) {
            let loaded: Any? = await withCheckedContinuation { continuation in
                provider.loadItem(forTypeIdentifier: typeId, options: nil) { item, _ in
                    continuation.resume(returning: item)
                }
            }

            if let image = loaded as? UIImage {
                return image
            }
            if let data = loaded as? Data, let image = UIImage(data: data) {
                return image
            }
            if let url = loaded as? URL,
               let data = try? Data(contentsOf: url),
               let image = UIImage(data: data) {
                return image
            }
        }
        return nil
    }

    private func decodeSharedImage(_ image: UIImage, lang: AppLanguage) async {
        do {
            let batch = try await QRVisionDecoder.shared.decode(image: image, deep: true)
            let parsed = batch.detections.map { PayloadIntelligence.parse($0.rawText, lang: lang) }

            for p in parsed {
                SharedHistoryStore.shared.append(payload: p)
            }

            await MainActor.run {
                state.isLoading = false
                state.elapsedMs = batch.elapsedMs
                state.payloads = parsed

                if let first = parsed.first {
                    if SharedHistoryStore.shared.autoCopyEnabled {
                        UIPasteboard.general.string = first.raw
                        state.copiedBanner = lang == .ru ? "Скопировано" : "Copied"
                    }
                    UINotificationFeedbackGenerator().notificationOccurred(.success)
                } else {
                    state.errorMessage = lang == .ru
                        ? "QR-код на изображении не найден."
                        : "No QR code found in shared image."
                    UINotificationFeedbackGenerator().notificationOccurred(.warning)
                }
            }
        } catch {
            await MainActor.run {
                state.isLoading = false
                state.errorMessage = error.localizedDescription
                UINotificationFeedbackGenerator().notificationOccurred(.error)
            }
        }
    }

    /// Opens an external URL from a Share Extension by walking the UIResponder chain cleanly.
    private func openHostURL(_ url: URL) {
        var responder: UIResponder? = self
        let selector = sel_registerName("openURL:")
        while let current = responder {
            if current.responds(to: selector) {
                current.perform(selector, with: url)
                finishExtension()
                return
            }
            responder = current.next
        }
        extensionContext?.open(url) { [weak self] _ in
            self?.finishExtension()
        }
    }

    private func finishExtension() {
        extensionContext?.completeRequest(returningItems: nil, completionHandler: nil)
    }
}

// MARK: - Quiet Glass Adaptive Tokens for Share Extension Target

private struct ShareQuietGlassPalette {
    let isDark: Bool
    let bgSurface: Color
    let bgElevated: Color
    let borderSubtle: Color
    let borderStrong: Color
    let textPrimary: Color
    let textSecondary: Color
    let textMuted: Color
    let ctaBg: Color
    let ctaText: Color
    let accentSuccess: Color
    let accentCaution: Color
    let accentCautionSoft: Color
    let accentCautionBorder: Color
    let accentDanger: Color
    let accentDangerSoft: Color
    let accentDangerBorder: Color
    let scrim: Color

    static func resolve(for colorScheme: ColorScheme) -> ShareQuietGlassPalette {
        if colorScheme == .dark {
            return ShareQuietGlassPalette(
                isDark: true,
                bgSurface: Color(shareHex: 0x13151A),
                bgElevated: Color(shareHex: 0x1A1D24),
                borderSubtle: Color(shareHex: 0x242832),
                borderStrong: Color(shareHex: 0x343A46),
                textPrimary: Color(shareHex: 0xF3F4F6),
                textSecondary: Color(shareHex: 0x9CA3AF),
                textMuted: Color(shareHex: 0x6B7280),
                ctaBg: Color(shareHex: 0xF3F4F6),
                ctaText: Color(shareHex: 0x0C0D10),
                accentSuccess: Color(shareHex: 0x34D399),
                accentCaution: Color(shareHex: 0xFBBF24),
                accentCautionSoft: Color(shareHex: 0x241D0F),
                accentCautionBorder: Color(shareHex: 0x4A3916),
                accentDanger: Color(shareHex: 0xF87171),
                accentDangerSoft: Color(shareHex: 0x271316),
                accentDangerBorder: Color(shareHex: 0x542127),
                scrim: Color(shareHex: 0x050608)
            )
        } else {
            return ShareQuietGlassPalette(
                isDark: false,
                bgSurface: Color(shareHex: 0xFFFFFF),
                bgElevated: Color(shareHex: 0xF1F3F6),
                borderSubtle: Color(shareHex: 0xE4E7EC),
                borderStrong: Color(shareHex: 0xCFD5DF),
                textPrimary: Color(shareHex: 0x111318),
                textSecondary: Color(shareHex: 0x4B5563),
                textMuted: Color(shareHex: 0x7C8594),
                ctaBg: Color(shareHex: 0x111318),
                ctaText: Color(shareHex: 0xFFFFFF),
                accentSuccess: Color(shareHex: 0x059669),
                accentCaution: Color(shareHex: 0xD97706),
                accentCautionSoft: Color(shareHex: 0xFFFBEB),
                accentCautionBorder: Color(shareHex: 0xFDE68A),
                accentDanger: Color(shareHex: 0xDC2626),
                accentDangerSoft: Color(shareHex: 0xFEF2F2),
                accentDangerBorder: Color(shareHex: 0xFECACA),
                scrim: Color(shareHex: 0x0C0D10)
            )
        }
    }

    func riskAccent(for level: RiskLevel) -> Color {
        switch level {
        case .safe: return accentSuccess
        case .caution: return accentCaution
        case .danger: return accentDanger
        }
    }

    func riskSoftBackground(for level: RiskLevel) -> Color {
        switch level {
        case .safe: return bgElevated
        case .caution: return accentCautionSoft
        case .danger: return accentDangerSoft
        }
    }

    func riskBorder(for level: RiskLevel) -> Color {
        switch level {
        case .safe: return borderSubtle
        case .caution: return accentCautionBorder
        case .danger: return accentDangerBorder
        }
    }
}

private extension Color {
    init(shareHex hex: UInt32) {
        let r = Double((hex >> 16) & 0xFF) / 255.0
        let g = Double((hex >> 8) & 0xFF) / 255.0
        let b = Double(hex & 0xFF) / 255.0
        self.init(.sRGB, red: r, green: g, blue: b, opacity: 1.0)
    }
}

private func conciseShareSecondaryLine(for payload: ParsedPayload) -> String? {
    switch payload.kind {
    case .url:
        if payload.riskLevel == .danger && payload.actionURL == nil {
            let sub = payload.subtitle.trimmingCharacters(in: .whitespacesAndNewlines)
            return (sub.isEmpty || sub == payload.title) ? nil : sub
        }
        guard let comps = URLComponents(string: payload.raw) else { return nil }
        var detail = comps.path
        if let query = comps.percentEncodedQuery, !query.isEmpty {
            detail += "?\(query)"
        }
        if let fragment = comps.percentEncodedFragment, !fragment.isEmpty {
            detail += "#\(fragment)"
        }
        let cleaned = detail.trimmingCharacters(in: .whitespacesAndNewlines)
        return (cleaned.isEmpty || cleaned == "/") ? nil : cleaned

    case .messenger:
        if let handle = payload.fields["handle"], !handle.isEmpty {
            return URLComponents(string: payload.raw)?.host
        }
        let sub = payload.subtitle.trimmingCharacters(in: .whitespacesAndNewlines)
        return (sub.isEmpty || sub == payload.title) ? nil : sub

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

// MARK: - Share Overlay Observable State & Quiet Glass SwiftUI Sheet

@MainActor
private final class ShareDecoderState: ObservableObject {
    @Published var language: AppLanguage = .systemDefault
    @Published var isLoading: Bool = true
    @Published var elapsedMs: Double = 0
    @Published var payloads: [ParsedPayload] = []
    @Published var copiedBanner: String?
    @Published var errorMessage: String?
}

private struct ShareOverlayView: View {
    @ObservedObject var state: ShareDecoderState
    let onOpenURL: (URL) -> Void
    let onClose: () -> Void
    @Environment(\.colorScheme) private var colorScheme

    init(
        state: ShareDecoderState,
        onOpenURL: @escaping (URL) -> Void,
        onClose: @escaping () -> Void
    ) {
        self.state = state
        self.onOpenURL = onOpenURL
        self.onClose = onClose
    }

    private var ru: Bool { state.language == .ru }
    private var palette: ShareQuietGlassPalette { ShareQuietGlassPalette.resolve(for: colorScheme) }

    var body: some View {
        ZStack {
            palette.scrim.opacity(palette.isDark ? 0.56 : 0.32)
                .ignoresSafeArea()
                .onTapGesture(perform: onClose)

            VStack(spacing: 14) {
                // Quiet Header Row
                HStack(spacing: 8) {
                    Image(systemName: "qrcode.viewfinder")
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(palette.textPrimary)
                    Text("ScreenQR")
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(palette.textPrimary)

                    if state.elapsedMs > 0 {
                        Text("·")
                            .font(.caption)
                            .foregroundStyle(palette.textMuted)
                        Text("\(Int(state.elapsedMs.rounded())) \(ru ? "мс" : "ms")")
                            .font(.caption.monospacedDigit())
                            .foregroundStyle(palette.textMuted)
                    }

                    if let banner = state.copiedBanner {
                        Text("·")
                            .font(.caption)
                            .foregroundStyle(palette.textMuted)
                        HStack(spacing: 5) {
                            Circle()
                                .fill(palette.accentSuccess)
                                .frame(width: 6, height: 6)
                            Text(banner)
                                .font(.caption.weight(.medium))
                                .foregroundStyle(palette.textSecondary)
                        }
                    }

                    Spacer()

                    Button(action: onClose) {
                        Image(systemName: "xmark")
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(palette.textMuted)
                            .frame(width: 28, height: 28)
                            .background(palette.bgElevated, in: Circle())
                            .overlay(Circle().stroke(palette.borderSubtle, lineWidth: 1))
                    }
                    .buttonStyle(.plain)
                }

                if state.isLoading {
                    VStack(spacing: 10) {
                        ProgressView()
                            .tint(palette.textPrimary)
                        Text(ru ? "Распознавание Apple Vision..." : "Decoding with Apple Vision...")
                            .font(.subheadline)
                            .foregroundStyle(palette.textSecondary)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 24)
                } else if let error = state.errorMessage {
                    VStack(spacing: 10) {
                        Image(systemName: "qrcode.viewfinder")
                            .font(.title2)
                            .foregroundStyle(palette.textMuted)
                        Text(error)
                            .font(.subheadline)
                            .foregroundStyle(palette.textSecondary)
                            .multilineTextAlignment(.center)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 16)
                } else {
                    ScrollView(showsIndicators: false) {
                        VStack(spacing: 12) {
                            ForEach(state.payloads) { payload in
                                sharePayloadRow(payload)
                            }
                        }
                    }
                    .frame(maxHeight: 360)
                }

                Button(action: onClose) {
                    Text(ru ? "Готово" : "Done")
                        .font(.subheadline.weight(.medium))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 11)
                        .background(palette.bgElevated, in: Capsule())
                        .overlay(Capsule().stroke(palette.borderSubtle, lineWidth: 1))
                        .foregroundStyle(palette.textPrimary)
                }
                .buttonStyle(.plain)
            }
            .padding(18)
            .background(
                RoundedRectangle(cornerRadius: 22, style: .continuous)
                    .fill(palette.bgSurface)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 22, style: .continuous)
                    .stroke(palette.borderSubtle, lineWidth: 1)
            )
            .shadow(color: Color.black.opacity(palette.isDark ? 0.48 : 0.16), radius: 22, y: 10)
            .padding(.horizontal, 18)
        }
    }

    private func sharePayloadRow(_ payload: ParsedPayload) -> some View {
        let secondaryLine = conciseShareSecondaryLine(for: payload)

        return VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 7) {
                Image(systemName: payload.kind.sfSymbol)
                    .font(.caption.weight(.medium))
                    .foregroundStyle(palette.textSecondary)
                Text(payload.kind.displayName(lang: state.language))
                    .font(.caption.weight(.medium))
                    .foregroundStyle(palette.textSecondary)
                Spacer()
                if payload.riskLevel != .safe {
                    Text(payload.riskLevel.badgeLabel(lang: state.language))
                        .font(.caption2.weight(.semibold))
                        .padding(.horizontal, 8)
                        .padding(.vertical, 3)
                        .background(palette.riskSoftBackground(for: payload.riskLevel), in: Capsule())
                        .overlay(Capsule().stroke(palette.riskBorder(for: payload.riskLevel), lineWidth: 1))
                        .foregroundStyle(palette.riskAccent(for: payload.riskLevel))
                }
            }

            VStack(alignment: .leading, spacing: 3) {
                Text(payload.title)
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(palette.textPrimary)
                    .lineLimit(2)

                if let secondaryLine {
                    Text(secondaryLine)
                        .font(.caption)
                        .foregroundStyle(palette.textSecondary)
                        .lineLimit(2)
                }
            }

            if payload.riskLevel != .safe && !payload.riskReasons.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(payload.riskReasons, id: \.self) { reason in
                        Label(reason, systemImage: "exclamationmark.shield")
                            .font(.caption2)
                            .foregroundStyle(palette.riskAccent(for: payload.riskLevel))
                    }
                }
                .padding(9)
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

            HStack(spacing: 8) {
                if let url = payload.actionURL, payload.riskLevel != .danger {
                    Button {
                        onOpenURL(url)
                    } label: {
                        Text(payload.primaryLabel)
                            .font(.caption.weight(.semibold))
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 10)
                            .background(palette.ctaBg, in: Capsule())
                            .foregroundStyle(palette.ctaText)
                    }
                    .buttonStyle(.plain)
                }

                Button {
                    UIPasteboard.general.string = payload.raw
                    state.copiedBanner = ru ? "Скопировано" : "Copied"
                    UINotificationFeedbackGenerator().notificationOccurred(.success)
                } label: {
                    Label(ru ? "Копировать" : "Copy", systemImage: "doc.on.clipboard")
                        .font(.caption.weight(.semibold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 10)
                        .background(
                            (payload.actionURL == nil || payload.riskLevel == .danger) ? palette.ctaBg : palette.bgElevated,
                            in: Capsule()
                        )
                        .overlay(
                            Capsule().stroke(
                                (payload.actionURL == nil || payload.riskLevel == .danger) ? Color.clear : palette.borderSubtle,
                                lineWidth: 1
                            )
                        )
                        .foregroundStyle(
                            (payload.actionURL == nil || payload.riskLevel == .danger) ? palette.ctaText : palette.textPrimary
                        )
                }
                .buttonStyle(.plain)
            }
        }
        .padding(14)
        .background(palette.bgElevated.opacity(0.55), in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .stroke(palette.borderSubtle, lineWidth: 1)
        )
    }
}
