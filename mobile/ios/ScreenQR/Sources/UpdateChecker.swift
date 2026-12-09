import Foundation
import Combine

// MARK: - OTA Update Release Info

public struct UpdateReleaseInfo: Equatable, Sendable {
    public let currentVersion: String
    public let latestVersion: String
    public let tag: String
    public let releaseNotes: String
    public let releasePageURL: URL?
    public let pwaURL: URL?
    public let shortcutURL: URL?

    public init(
        currentVersion: String,
        latestVersion: String,
        tag: String,
        releaseNotes: String,
        releasePageURL: URL?,
        pwaURL: URL?,
        shortcutURL: URL?
    ) {
        self.currentVersion = currentVersion
        self.latestVersion = latestVersion
        self.tag = tag
        self.releaseNotes = releaseNotes
        self.releasePageURL = releasePageURL
        self.pwaURL = pwaURL
        self.shortcutURL = shortcutURL
    }
}

// MARK: - Canonical Manifest & Fallback Decodables

private struct VersionManifestDTO: Decodable {
    struct AssetDTO: Decodable {
        let name: String?
        let url: String?
        let sha256: String?
        let size: Int64?
    }

    struct AssetsMapDTO: Decodable {
        let iosShortcut: AssetDTO?

        enum CodingKeys: String, CodingKey {
            case iosShortcut = "ios_shortcut"
        }
    }

    let schemaVersion: Int?
    let app: String?
    let version: String
    let tag: String?
    let releasePageURL: String?
    let pwaURL: String?
    let releaseNotes: String?
    let assets: AssetsMapDTO?

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case app
        case version
        case tag
        case releasePageURL = "release_page_url"
        case pwaURL = "pwa_url"
        case releaseNotes = "release_notes"
        case assets
    }
}

private struct GitHubReleaseDTO: Decodable {
    let tagName: String
    let htmlURL: String?
    let body: String?

    enum CodingKeys: String, CodingKey {
        case tagName = "tag_name"
        case htmlURL = "html_url"
        case body
    }
}

// MARK: - Native iOS Update Checker

@MainActor
public final class UpdateChecker: ObservableObject {
    public static let canonicalManifestURLString = "https://rozetkaaaa.github.io/ScreenQR/version.json"
    public static let fallbackGitHubAPIURLString = "https://api.github.com/repos/rozetkaaaa/ScreenQR/releases/latest"
    public static let defaultReleasesURLString = "https://github.com/rozetkaaaa/ScreenQR/releases/latest"
    public static let defaultPWAURLString = "https://rozetkaaaa.github.io/ScreenQR/"
    public static let defaultShortcutURLString = "https://rozetkaaaa.github.io/ScreenQR/ios/ScreenQR-BackTap.shortcut"

    @Published public private(set) var availableUpdate: UpdateReleaseInfo?
    @Published public private(set) var isChecking: Bool = false
    @Published public var isDismissed: Bool = false

    public let currentVersion: String
    private let session: URLSession
    private var lastCheckedAt: Date?

    public init(
        currentVersion: String = UpdateChecker.bundleAppVersion(),
        session: URLSession = .shared
    ) {
        self.currentVersion = currentVersion
        self.session = session
    }

    public nonisolated static func bundleAppVersion() -> String {
        if let raw = Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String,
           !raw.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            return raw.trimmingCharacters(in: .whitespacesAndNewlines)
        }
        return "1.2.0"
    }

    /// Checks `https://rozetkaaaa.github.io/ScreenQR/version.json` (with fallback to GitHub Releases API)
    /// and updates `availableUpdate` when a strictly newer SemVer release exists.
    public func checkForUpdates(force: Bool = false) async {
        if isChecking { return }
        if !force, let last = lastCheckedAt, Date().timeIntervalSince(last) < 1800 {
            return
        }

        isChecking = true
        defer { isChecking = false }

        let resolved: UpdateReleaseInfo?
        if let primary = await fetchCanonicalManifest() {
            resolved = primary
        } else {
            resolved = await fetchFallbackGitHubRelease()
        }

        lastCheckedAt = Date()
        guard let info = resolved else { return }

        if Self.isNewerVersion(latest: info.latestVersion, current: currentVersion) {
            if availableUpdate?.latestVersion != info.latestVersion {
                isDismissed = false
            }
            availableUpdate = info
        } else {
            availableUpdate = nil
        }
    }

    public func dismissBanner() {
        isDismissed = true
    }

    // MARK: - SemVer Comparison

    public struct SemVer: Equatable, Sendable {
        public let major: Int
        public let minor: Int
        public let patch: Int
        public let prerelease: String
    }

    public static func parseSemver(_ raw: String) -> SemVer {
        var cleaned = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        if cleaned.hasPrefix("v") || cleaned.hasPrefix("V") {
            cleaned.removeFirst()
        }

        let coreAndPre = cleaned.split(separator: "-", maxSplits: 1, omittingEmptySubsequences: false)
        let corePart = String(coreAndPre.first ?? "")
            .split(separator: "+", maxSplits: 1, omittingEmptySubsequences: true)
            .first
            .map(String.init) ?? ""
        let prePart = coreAndPre.count > 1 ? String(coreAndPre[1]) : ""

        let nums = corePart.split(separator: ".").map { Int($0) ?? 0 }
        let major = nums.count > 0 ? nums[0] : 0
        let minor = nums.count > 1 ? nums[1] : 0
        let patch = nums.count > 2 ? nums[2] : 0
        return SemVer(major: major, minor: minor, patch: patch, prerelease: prePart)
    }

    public static func isNewerVersion(latest: String, current: String) -> Bool {
        let a = parseSemver(latest)
        let b = parseSemver(current)
        if a.major != b.major { return a.major > b.major }
        if a.minor != b.minor { return a.minor > b.minor }
        if a.patch != b.patch { return a.patch > b.patch }
        if a.prerelease == b.prerelease { return false }
        if a.prerelease.isEmpty && !b.prerelease.isEmpty { return true }
        if !a.prerelease.isEmpty && b.prerelease.isEmpty { return false }
        return a.prerelease > b.prerelease
    }

    // MARK: - Network Helpers

    private func fetchCanonicalManifest() async -> UpdateReleaseInfo? {
        guard let url = URL(string: Self.canonicalManifestURLString) else { return nil }
        var req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 10)
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        req.setValue("ScreenQR-iOS/\(currentVersion)", forHTTPHeaderField: "User-Agent")

        do {
            let (data, response) = try await session.data(for: req)
            guard let http = response as? HTTPURLResponse, (200...299).contains(http.statusCode) else {
                return nil
            }
            let dto = try JSONDecoder().decode(VersionManifestDTO.self, from: data)
            let cleanedVer = dto.version.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !cleanedVer.isEmpty else { return nil }

            return UpdateReleaseInfo(
                currentVersion: currentVersion,
                latestVersion: cleanedVer,
                tag: dto.tag ?? "v\(cleanedVer)",
                releaseNotes: (dto.releaseNotes ?? "").trimmingCharacters(in: .whitespacesAndNewlines),
                releasePageURL: safeHTTPSURL(dto.releasePageURL) ?? URL(string: Self.defaultReleasesURLString),
                pwaURL: safeHTTPSURL(dto.pwaURL) ?? URL(string: Self.defaultPWAURLString),
                shortcutURL: safeHTTPSURL(dto.assets?.iosShortcut?.url) ?? URL(string: Self.defaultShortcutURLString)
            )
        } catch {
            return nil
        }
    }

    private func fetchFallbackGitHubRelease() async -> UpdateReleaseInfo? {
        guard let url = URL(string: Self.fallbackGitHubAPIURLString) else { return nil }
        var req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 10)
        req.setValue("application/vnd.github+json", forHTTPHeaderField: "Accept")
        req.setValue("ScreenQR-iOS/\(currentVersion)", forHTTPHeaderField: "User-Agent")

        do {
            let (data, response) = try await session.data(for: req)
            guard let http = response as? HTTPURLResponse, (200...299).contains(http.statusCode) else {
                return nil
            }
            let dto = try JSONDecoder().decode(GitHubReleaseDTO.self, from: data)
            var cleanedVer = dto.tagName.trimmingCharacters(in: .whitespacesAndNewlines)
            if cleanedVer.hasPrefix("v") || cleanedVer.hasPrefix("V") {
                cleanedVer.removeFirst()
            }
            guard !cleanedVer.isEmpty else { return nil }

            return UpdateReleaseInfo(
                currentVersion: currentVersion,
                latestVersion: cleanedVer,
                tag: dto.tagName,
                releaseNotes: (dto.body ?? "").trimmingCharacters(in: .whitespacesAndNewlines),
                releasePageURL: safeHTTPSURL(dto.htmlURL) ?? URL(string: Self.defaultReleasesURLString),
                pwaURL: URL(string: Self.defaultPWAURLString),
                shortcutURL: URL(string: Self.defaultShortcutURLString)
            )
        } catch {
            return nil
        }
    }

    private func safeHTTPSURL(_ raw: String?) -> URL? {
        guard let raw else { return nil }
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let url = URL(string: trimmed),
              url.scheme?.lowercased() == "https",
              url.host != nil else {
            return nil
        }
        return url
    }
}
