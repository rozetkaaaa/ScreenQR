import SwiftUI
import UIKit
import UniformTypeIdentifiers

// MARK: - Share Extension View Controller (Screenshot -> Share -> ScreenQR Instant Overlay)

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
                        state.copiedBanner = lang == .ru
                            ? "Скопировано в буфер обмена (\(Int(batch.elapsedMs.rounded())) мс)"
                            : "Copied to clipboard (\(Int(batch.elapsedMs.rounded())) ms)"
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

// MARK: - Share Overlay Observable State & SwiftUI Sheet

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

    private var ru: Bool { state.language == .ru }

    var body: some View {
        ZStack {
            Color.black.opacity(0.45)
                .ignoresSafeArea()
                .onTapGesture(perform: onClose)

            VStack(spacing: 14) {
                // Header
                HStack {
                    HStack(spacing: 8) {
                        Image(systemName: "qrcode.viewfinder")
                            .font(.headline)
                            .foregroundStyle(.cyan)
                        Text("ScreenQR")
                            .font(.headline.weight(.bold))
                            .foregroundStyle(.white)
                    }

                    Spacer()

                    if state.elapsedMs > 0 {
                        Text("\(Int(state.elapsedMs.rounded())) ms")
                            .font(.caption2.monospacedDigit())
                            .foregroundStyle(.white.opacity(0.55))
                    }

                    Button(action: onClose) {
                        Image(systemName: "xmark.circle.fill")
                            .font(.title3)
                            .foregroundStyle(.white.opacity(0.65))
                    }
                }

                if state.isLoading {
                    VStack(spacing: 10) {
                        ProgressView().tint(.cyan)
                        Text(ru ? "Распознавание Apple Vision..." : "Decoding with Apple Vision...")
                            .font(.subheadline)
                            .foregroundStyle(.white.opacity(0.8))
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 24)
                } else if let error = state.errorMessage {
                    VStack(spacing: 10) {
                        Image(systemName: "qrcode")
                            .font(.largeTitle)
                            .foregroundStyle(.orange)
                        Text(error)
                            .font(.subheadline)
                            .foregroundStyle(.white)
                            .multilineTextAlignment(.center)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 16)
                } else {
                    if let banner = state.copiedBanner {
                        HStack(spacing: 6) {
                            Image(systemName: "checkmark.circle.fill").foregroundStyle(.green)
                            Text(banner).font(.caption.weight(.semibold))
                            Spacer()
                        }
                        .padding(.horizontal, 10)
                        .padding(.vertical, 7)
                        .background(Color.green.opacity(0.16), in: RoundedRectangle(cornerRadius: 10))
                        .foregroundStyle(.green)
                    }

                    ScrollView {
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
                        .font(.subheadline.weight(.semibold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 11)
                        .background(Color.white.opacity(0.14), in: RoundedRectangle(cornerRadius: 12))
                        .foregroundStyle(.white)
                }
            }
            .padding(18)
            .background(
                RoundedRectangle(cornerRadius: 24, style: .continuous)
                    .fill(Color(red: 0.08, green: 0.10, blue: 0.15).opacity(0.96))
            )
            .overlay(
                RoundedRectangle(cornerRadius: 24, style: .continuous)
                    .stroke(Color.cyan.opacity(0.35), lineWidth: 1)
            )
            .shadow(color: .black.opacity(0.55), radius: 24, y: 12)
            .padding(.horizontal, 18)
        }
        .preferredColorScheme(.dark)
    }

    private func sharePayloadRow(_ payload: ParsedPayload) -> some View {
        let riskColor: Color = payload.riskLevel == .danger ? .red : (payload.riskLevel == .caution ? .orange : .green)

        return VStack(alignment: .leading, spacing: 8) {
            HStack {
                Image(systemName: payload.kind.sfSymbol)
                    .foregroundStyle(riskColor)
                Text(payload.title)
                    .font(.subheadline.weight(.bold))
                    .foregroundStyle(.white)
                    .lineLimit(1)
                Spacer()
                Text(payload.riskLevel.badgeLabel(lang: state.language))
                    .font(.caption2.weight(.bold))
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(riskColor.opacity(0.16), in: Capsule())
                    .foregroundStyle(riskColor)
            }

            Text(payload.displayRaw)
                .font(.system(.caption, design: .monospaced))
                .foregroundStyle(.white.opacity(0.82))
                .lineLimit(4)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(8)
                .background(Color.black.opacity(0.32), in: RoundedRectangle(cornerRadius: 8))

            if !payload.riskReasons.isEmpty {
                ForEach(payload.riskReasons, id: \.self) { reason in
                    Label(reason, systemImage: "exclamationmark.shield.fill")
                        .font(.caption2)
                        .foregroundStyle(riskColor)
                }
            }

            HStack(spacing: 8) {
                Button {
                    UIPasteboard.general.string = payload.raw
                    state.copiedBanner = ru ? "Скопировано!" : "Copied!"
                    UINotificationFeedbackGenerator().notificationOccurred(.success)
                } label: {
                    Label(ru ? "Копировать" : "Copy", systemImage: "doc.on.clipboard")
                        .font(.caption.weight(.semibold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 9)
                        .background(Color.white.opacity(0.12), in: RoundedRectangle(cornerRadius: 10))
                        .foregroundStyle(.white)
                }

                if let url = payload.actionURL, payload.riskLevel != .danger {
                    Button {
                        onOpenURL(url)
                    } label: {
                        Text(payload.primaryLabel)
                            .font(.caption.weight(.semibold))
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 9)
                            .background(Color.cyan, in: RoundedRectangle(cornerRadius: 10))
                            .foregroundStyle(.black)
                    }
                }
            }
        }
        .padding(12)
        .background(Color.white.opacity(0.06), in: RoundedRectangle(cornerRadius: 14))
    }
}
