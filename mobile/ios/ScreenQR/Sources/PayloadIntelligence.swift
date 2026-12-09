import Foundation
import UIKit

#if canImport(NetworkExtension)
import NetworkExtension
#endif

// MARK: - Domain Types

public enum AppLanguage: String, Codable, CaseIterable, Sendable {
    case ru
    case en

    public static var systemDefault: AppLanguage {
        let preferred = Locale.preferredLanguages.first?.lowercased() ?? "en"
        return preferred.hasPrefix("ru") ? .ru : .en
    }
}

public enum PayloadKind: String, Codable, CaseIterable, Sendable {
    case url
    case wifi
    case sbp
    case russianBank = "russian_bank"
    case otp
    case messenger
    case vcard
    case phone
    case sms
    case email
    case geo
    case crypto
    case text

    public var sfSymbol: String {
        switch self {
        case .url: return "safari.fill"
        case .wifi: return "wifi"
        case .sbp: return "rublesign.circle.fill"
        case .russianBank: return "building.columns.fill"
        case .otp: return "key.fill"
        case .messenger: return "paperplane.fill"
        case .vcard: return "person.crop.rectangle.fill"
        case .phone: return "phone.fill"
        case .sms: return "message.fill"
        case .email: return "envelope.fill"
        case .geo: return "map.fill"
        case .crypto: return "bitcoinsign.circle.fill"
        case .text: return "doc.text.fill"
        }
    }

    public func displayName(lang: AppLanguage) -> String {
        switch (self, lang) {
        case (.url, .ru): return "Ссылка"
        case (.url, .en): return "Web Link"
        case (.wifi, .ru): return "Wi-Fi сеть"
        case (.wifi, .en): return "Wi-Fi Network"
        case (.sbp, .ru): return "Оплата СБП"
        case (.sbp, .en): return "SBP Payment"
        case (.russianBank, .ru): return "Банковский реквизит (ГОСТ)"
        case (.russianBank, .en): return "Bank Transfer (ST00012)"
        case (.otp, .ru): return "2FA / OTP Ключ"
        case (.otp, .en): return "2FA / OTP Secret"
        case (.messenger, .ru): return "Мессенджер"
        case (.messenger, .en): return "Messenger"
        case (.vcard, .ru): return "Контакт"
        case (.vcard, .en): return "Contact"
        case (.phone, .ru): return "Телефон"
        case (.phone, .en): return "Phone"
        case (.sms, .ru): return "SMS"
        case (.sms, .en): return "SMS"
        case (.email, .ru): return "Почта"
        case (.email, .en): return "Email"
        case (.geo, .ru): return "Геолокация"
        case (.geo, .en): return "Location"
        case (.crypto, .ru): return "Криптокошелёк"
        case (.crypto, .en): return "Crypto Wallet"
        case (.text, .ru): return "Текст"
        case (.text, .en): return "Text"
        }
    }
}

public enum RiskLevel: String, Codable, Sendable {
    case safe
    case caution
    case danger

    public func badgeLabel(lang: AppLanguage) -> String {
        switch (self, lang) {
        case (.safe, .ru): return "Безопасно"
        case (.safe, .en): return "Safe"
        case (.caution, .ru): return "Проверьте"
        case (.caution, .en): return "Caution"
        case (.danger, .ru): return "Опасно"
        case (.danger, .en): return "Danger"
        }
    }
}

public enum PrimaryActionKind: String, Codable, Sendable {
    case openURL = "open_url"
    case connectWiFi = "connect_wifi"
    case openSBP = "open_sbp"
    case openMessenger = "open_messenger"
    case callPhone = "call_phone"
    case sendSMS = "send_sms"
    case openMail = "open_mailto"
    case openMap = "open_map"
    case copyText = "copy_text"
}

public struct WiFiCredentials: Codable, Sendable, Hashable {
    public let ssid: String
    public let password: String
    public let security: String // "WPA", "WEP", "nopass"
    public let isHidden: Bool

    public init(ssid: String, password: String, security: String, isHidden: Bool) {
        self.ssid = ssid
        self.password = password
        self.security = security
        self.isHidden = isHidden
    }
}

public struct ParsedPayload: Identifiable, Codable, Sendable, Hashable {
    public let id: UUID
    public let kind: PayloadKind
    public let raw: String
    public let displayRaw: String
    public let title: String
    public let subtitle: String
    public let primaryAction: PrimaryActionKind
    public let primaryLabel: String
    public let fields: [String: String]
    public let riskLevel: RiskLevel
    public let riskReasons: [String]
    public let isSensitive: Bool
    public let actionURLString: String?
    public let wifi: WiFiCredentials?

    public var actionURL: URL? {
        guard let actionURLString else { return nil }
        return URL(string: actionURLString)
    }

    public init(
        id: UUID = UUID(),
        kind: PayloadKind,
        raw: String,
        displayRaw: String? = nil,
        title: String,
        subtitle: String,
        primaryAction: PrimaryActionKind,
        primaryLabel: String,
        fields: [String: String] = [:],
        riskLevel: RiskLevel = .safe,
        riskReasons: [String] = [],
        isSensitive: Bool = false,
        actionURLString: String? = nil,
        wifi: WiFiCredentials? = nil
    ) {
        self.id = id
        self.kind = kind
        self.raw = raw
        self.displayRaw = displayRaw ?? raw
        self.title = title
        self.subtitle = subtitle
        self.primaryAction = primaryAction
        self.primaryLabel = primaryLabel
        self.fields = fields
        self.riskLevel = riskLevel
        self.riskReasons = riskReasons
        self.isSensitive = isSensitive
        self.actionURLString = actionURLString
        self.wifi = wifi
    }
}

// MARK: - Payload Parser & Phishing Shield

public enum PayloadIntelligence {

    private static let sbpHosts: Set<String> = [
        "qr.nspk.ru",
        "sub.nspk.ru",
        "web.qr.nspk.ru",
        "c2b.nspk.ru"
    ]

    private static let messengerHosts: [String: String] = [
        "t.me": "Telegram",
        "telegram.me": "Telegram",
        "telegram.dog": "Telegram",
        "wa.me": "WhatsApp",
        "api.whatsapp.com": "WhatsApp",
        "chat.whatsapp.com": "WhatsApp",
        "vk.com": "VK",
        "vk.me": "VK",
        "signal.me": "Signal",
        "discord.gg": "Discord",
        "discord.com": "Discord"
    ]

    private static let urlShorteners: Set<String> = [
        "bit.ly", "tinyurl.com", "t.co", "goo.gl", "clck.ru",
        "cutt.ly", "rb.gy", "is.gd", "vk.cc", "ow.ly", "shorturl.at", "qrfy.io"
    ]

    private static let dangerousExtensions: Set<String> = [
        "exe", "bat", "cmd", "scr", "msi", "apk", "dmg", "pkg",
        "sh", "ps1", "vbs", "jar", "mobileconfig", "ipa"
    ]

    private static let authKeywords: [String] = [
        "login", "signin", "auth", "verify", "password", "passwd", "bank",
        "pay", "wallet", "sber", "tinkoff", "tbank", "alfabank", "vtb",
        "gosuslugi", "appleid", "icloud", "oauth", "token"
    ]

    // MARK: Primary Entry Point

    public static func parse(_ rawText: String, lang: AppLanguage = .systemDefault) -> ParsedPayload {
        let trimmed = rawText.trimmingCharacters(in: .whitespacesAndNewlines)
        let lower = trimmed.lowercased()

        // 1. Dangerous inline schemes (Phishing / XSS / Local File Shield)
        if lower.hasPrefix("javascript:") || lower.hasPrefix("data:") || lower.hasPrefix("file://") || lower.hasPrefix("vbscript:") {
            let (risk, reasons) = assessURLRisk(trimmed, lang: lang)
            return ParsedPayload(
                kind: .url,
                raw: trimmed,
                title: lang == .ru ? "Опасная схема URL" : "Dangerous URL Scheme",
                subtitle: String(trimmed.prefix(80)),
                primaryAction: .copyText,
                primaryLabel: lang == .ru ? "Копировать как текст" : "Copy as Plain Text",
                fields: ["url": trimmed],
                riskLevel: risk,
                riskReasons: reasons,
                isSensitive: false,
                actionURLString: nil
            )
        }

        // 2. Wi-Fi (WIFI:T:WPA;S:MyNet;P:Secret;H:false;;)
        if lower.hasPrefix("wifi:") {
            return parseWiFi(trimmed, lang: lang)
        }

        // 3. Russian Bank Standard (ГОСТ Р 56042 — ST00012|Name=...)
        if trimmed.hasPrefix("ST00012") || trimmed.hasPrefix("ST00011") {
            return parseRussianBank(trimmed, lang: lang)
        }

        // 4. 2FA / OTP (otpauth://totp/... or otpauth://hotp/...)
        if lower.hasPrefix("otpauth://") {
            return parseOTP(trimmed, lang: lang)
        }

        // 5. vCard / MeCard
        if lower.hasPrefix("begin:vcard") || lower.hasPrefix("mecard:") {
            return parseContact(trimmed, lang: lang)
        }

        // 6. Email (mailto: / MATMSG:)
        if lower.hasPrefix("mailto:") || lower.hasPrefix("matmsg:") {
            return parseEmail(trimmed, lang: lang)
        }

        // 7. Phone (tel:)
        if lower.hasPrefix("tel:") {
            return parsePhone(trimmed, lang: lang)
        }

        // 8. SMS (SMSTO: / sms:)
        if lower.hasPrefix("smsto:") || lower.hasPrefix("sms:") {
            return parseSMS(trimmed, lang: lang)
        }

        // 9. Geo (geo:lat,lon)
        if lower.hasPrefix("geo:") {
            return parseGeo(trimmed, lang: lang)
        }

        // 10. Crypto URIs
        if let cryptoPayload = parseCryptoIfMatched(trimmed, lang: lang) {
            return cryptoPayload
        }

        // 11. Messenger native schemes (tg://, whatsapp://, viber://)
        if lower.hasPrefix("tg://") || lower.hasPrefix("whatsapp://") || lower.hasPrefix("viber://") {
            let service = lower.hasPrefix("tg://") ? "Telegram" : (lower.hasPrefix("whatsapp://") ? "WhatsApp" : "Viber")
            return ParsedPayload(
                kind: .messenger,
                raw: trimmed,
                title: service,
                subtitle: trimmed,
                primaryAction: .openMessenger,
                primaryLabel: lang == .ru ? "Открыть \(service)" : "Open \(service)",
                fields: ["service": service, "url": trimmed],
                riskLevel: .safe,
                actionURLString: trimmed
            )
        }

        // 12. HTTP/HTTPS URLs (SBP, Messengers, or General Web URL with Phishing Shield)
        if lower.hasPrefix("http://") || lower.hasPrefix("https://") {
            return parseWebURL(trimmed, lang: lang)
        }

        // 13. Bare email address
        if isLikelyEmail(trimmed) {
            return ParsedPayload(
                kind: .email,
                raw: trimmed,
                title: trimmed,
                subtitle: lang == .ru ? "Электронная почта" : "Email Address",
                primaryAction: .openMail,
                primaryLabel: lang == .ru ? "Написать письмо" : "Compose Email",
                fields: ["email": trimmed],
                riskLevel: .safe,
                actionURLString: "mailto:\(trimmed)"
            )
        }

        // 14. Plain text fallback
        let firstLine = trimmed.components(separatedBy: .newlines).first ?? trimmed
        return ParsedPayload(
            kind: .text,
            raw: trimmed,
            title: String(firstLine.prefix(64)),
            subtitle: lang == .ru ? "Текст (\(trimmed.count) симв.)" : "Plain Text (\(trimmed.count) chars)",
            primaryAction: .copyText,
            primaryLabel: lang == .ru ? "Скопировать текст" : "Copy Text",
            fields: ["text": trimmed],
            riskLevel: .safe
        )
    }

    // MARK: Security & Phishing Shield

    public static func assessURLRisk(_ urlString: String, lang: AppLanguage = .systemDefault) -> (RiskLevel, [String]) {
        let lower = urlString.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        var risk: RiskLevel = .safe
        var reasons: [String] = []

        func escalate(_ level: RiskLevel, ru: String, en: String) {
            if level == .danger {
                risk = .danger
            } else if level == .caution && risk == .safe {
                risk = .caution
            }
            reasons.append(lang == .ru ? ru : en)
        }

        // 1. Dangerous non-web schemes
        if lower.hasPrefix("javascript:") {
            escalate(.danger, ru: "Заблокирована опасная схема javascript: (риск XSS).", en: "Blocked dangerous javascript: scheme (XSS risk).")
            return (risk, reasons)
        }
        if lower.hasPrefix("data:") {
            escalate(.danger, ru: "Схема data: может скрывать вредоносный HTML/скрипт.", en: "data: URI can embed malicious HTML or scripts.")
            return (risk, reasons)
        }
        if lower.hasPrefix("file://") {
            escalate(.danger, ru: "Локальная схема file:// заблокирована из соображений безопасности.", en: "Local file:// scheme is blocked for security.")
            return (risk, reasons)
        }
        if lower.hasPrefix("vbscript:") {
            escalate(.danger, ru: "Заблокирована скриптовая схема vbscript:.", en: "Blocked vbscript: scheme.")
            return (risk, reasons)
        }

        guard let components = URLComponents(string: urlString),
              let host = components.host?.lowercased(), !host.isEmpty else {
            escalate(.caution, ru: "Нестандартный формат URL — проверьте перед открытием.", en: "Malformed URL structure — inspect carefully.")
            return (risk, reasons)
        }

        // 2. Embedded credentials (user:pass@host)
        if components.user != nil || components.password != nil {
            escalate(.danger, ru: "URL содержит скрытые учётные данные (@) — частый признак фишинга.", en: "URL embeds credentials (@) — classic phishing trick.")
        }

        // 3. Punycode / IDN Homograph attack (xn--)
        if host.split(separator: ".").contains(where: { $0.hasPrefix("xn--") }) {
            escalate(.danger, ru: "Обнаружен Punycode-домен (\(host)) — возможна подмена символов (фишинг).", en: "Punycode/IDN domain (\(host)) detected — possible homograph phishing.")
        }

        // 4. Raw IPv4 / IPv6 host
        if isIPAddress(host) {
            escalate(.caution, ru: "Ссылка ведёт на прямой IP-адрес (\(host)) без доменного имени.", en: "Link points directly to raw IP address (\(host)).")
        }

        // 5. Executable / iOS configuration profile downloads
        let ext = (components.path as NSString).pathExtension.lowercased()
        if dangerousExtensions.contains(ext) {
            escalate(
                .danger,
                ru: "Ссылка ведёт на потенциально опасный файл .\(ext) (профиль или исполняемый файл).",
                en: "Link points to potentially dangerous .\(ext) payload or configuration profile."
            )
        }

        // 6. URL shorteners hiding destination
        if urlShorteners.contains(host) {
            escalate(.caution, ru: "Сокращённая ссылка (\(host)) скрывает конечный адрес.", en: "URL shortener (\(host)) masks final destination.")
        }

        // 7. Plain HTTP (no TLS) + escalation if financial/auth keywords present
        if components.scheme?.lowercased() == "http" {
            let fullLower = (host + components.path + (components.query ?? "")).lowercased()
            let hasSensitiveWord = authKeywords.contains(where: { fullLower.contains($0) })
            if hasSensitiveWord {
                escalate(
                    .danger,
                    ru: "Незащищённое HTTP-соединение с ключевыми словами входа/оплаты.",
                    en: "Unencrypted HTTP link containing login/payment keywords."
                )
            } else {
                escalate(
                    .caution,
                    ru: "Незащищённое соединение HTTP (без HTTPS-шифрования).",
                    en: "Unencrypted HTTP connection (missing HTTPS)."
                )
            }
        }

        // 8. Suspicious subdomain depth (e.g., sberbank.login.secure.evil.example)
        if host.split(separator: ".").count >= 5 {
            escalate(.caution, ru: "Подозрительно глубокий поддомен (\(host)).", en: "Unusually deep subdomain chain (\(host)).")
        }

        return (risk, reasons)
    }

    // MARK: Specific Parsers

    private static func parseWebURL(_ raw: String, lang: AppLanguage) -> ParsedPayload {
        let components = URLComponents(string: raw)
        let host = components?.host?.lowercased() ?? ""

        // SBP Payment (Система Быстрых Платежей)
        if sbpHosts.contains(host) {
            var fields: [String: String] = ["host": host, "url": raw]
            var subtitleParts: [String] = [host]
            if let queryItems = components?.queryItems {
                for item in queryItems {
                    guard let val = item.value, !val.isEmpty else { continue }
                    fields[item.name] = val
                    if item.name.lowercased() == "sum", let kopecks = Double(val) {
                        let rubles = String(format: "%.2f ₽", kopecks / 100.0)
                        fields["amount_formatted"] = rubles
                        subtitleParts.insert(rubles, at: 0)
                    }
                }
            }
            return ParsedPayload(
                kind: .sbp,
                raw: raw,
                title: lang == .ru ? "Оплата по СБП" : "SBP Payment",
                subtitle: subtitleParts.joined(separator: " • "),
                primaryAction: .openSBP,
                primaryLabel: lang == .ru ? "Оплатить через СБП" : "Pay via SBP",
                fields: fields,
                riskLevel: .safe,
                actionURLString: raw
            )
        }

        // Messengers over HTTPS (t.me, wa.me, vk.com, etc.)
        if let service = messengerHosts[host] {
            let handle = components?.path.trimmingCharacters(in: CharacterSet(charactersIn: "/")) ?? ""
            let (risk, reasons) = assessURLRisk(raw, lang: lang)
            return ParsedPayload(
                kind: .messenger,
                raw: raw,
                title: handle.isEmpty ? service : "\(service): @\(handle)",
                subtitle: raw,
                primaryAction: .openMessenger,
                primaryLabel: lang == .ru ? "Открыть \(service)" : "Open \(service)",
                fields: ["service": service, "handle": handle, "url": raw],
                riskLevel: risk,
                riskReasons: reasons,
                actionURLString: risk == .danger ? nil : raw
            )
        }

        // Standard URL
        let (risk, reasons) = assessURLRisk(raw, lang: lang)
        let cleanHost = host.isEmpty ? String(raw.prefix(48)) : host
        let primaryAction: PrimaryActionKind = (risk == .danger) ? .copyText : .openURL
        let primaryLabel: String
        if risk == .danger {
            primaryLabel = lang == .ru ? "Опасно — только копировать" : "Dangerous — Copy Only"
        } else {
            primaryLabel = lang == .ru ? "Открыть в Safari" : "Open in Safari"
        }

        return ParsedPayload(
            kind: .url,
            raw: raw,
            title: cleanHost,
            subtitle: raw,
            primaryAction: primaryAction,
            primaryLabel: primaryLabel,
            fields: ["host": cleanHost, "url": raw],
            riskLevel: risk,
            riskReasons: reasons,
            actionURLString: raw
        )
    }

    private static func parseWiFi(_ raw: String, lang: AppLanguage) -> ParsedPayload {
        let body = String(raw.dropFirst(5))
        let tokens = splitEscaped(body, separator: ";")
        var ssid = ""
        var password = ""
        var security = "WPA"
        var hidden = false

        for token in tokens where !token.isEmpty {
            guard let colonIdx = token.firstIndex(of: ":") else { continue }
            let key = String(token[..<colonIdx]).uppercased()
            let value = unescapeWiFiValue(String(token[token.index(after: colonIdx)...]))
            switch key {
            case "S": ssid = value
            case "P": password = value
            case "T": security = value.isEmpty ? "nopass" : value.uppercased()
            case "H": hidden = (value.lowercased() == "true" || value == "1")
            default: break
            }
        }

        if password.isEmpty && security == "WPA" {
            security = "nopass"
        }

        let creds = WiFiCredentials(ssid: ssid, password: password, security: security, isHidden: hidden)
        let secLabel = (security == "NOPASS" || security == "nopass")
            ? (lang == .ru ? "Открытая сеть" : "Open Network")
            : security
        var fields: [String: String] = ["ssid": ssid, "security": security, "hidden": hidden ? "true" : "false"]
        if !password.isEmpty {
            fields["password"] = password
        }

        return ParsedPayload(
            kind: .wifi,
            raw: raw,
            displayRaw: "SSID: \(ssid) • \(secLabel)",
            title: ssid.isEmpty ? (lang == .ru ? "Wi-Fi сеть" : "Wi-Fi Network") : ssid,
            subtitle: password.isEmpty
                ? secLabel
                : (lang == .ru ? "\(secLabel) • Пароль готов" : "\(secLabel) • Password ready"),
            primaryAction: .connectWiFi,
            primaryLabel: lang == .ru ? "Подключиться к Wi-Fi" : "Join Wi-Fi Network",
            fields: fields,
            riskLevel: security.lowercased() == "nopass" ? .caution : .safe,
            riskReasons: security.lowercased() == "nopass"
                ? [lang == .ru ? "Открытая Wi-Fi сеть без шифрования." : "Open Wi-Fi network without encryption."]
                : [],
            isSensitive: !password.isEmpty,
            wifi: creds
        )
    }

    private static func parseRussianBank(_ raw: String, lang: AppLanguage) -> ParsedPayload {
        // Format: ST00012|<key>=<val>|<key>=<val>... (index 7 is delimiter char)
        var delimiter: Character = "|"
        var content = raw
        if raw.count > 7 {
            let delimIdx = raw.index(raw.startIndex, offsetBy: 7)
            delimiter = raw[delimIdx]
            content = String(raw[raw.index(after: delimIdx)...])
        }

        var fields: [String: String] = ["format": String(raw.prefix(7))]
        for part in content.split(separator: delimiter) {
            if let eqIdx = part.firstIndex(of: "=") {
                let key = String(part[..<eqIdx])
                let val = String(part[part.index(after: eqIdx)...])
                fields[key] = val
            }
        }

        let payee = fields["Name"] ?? (lang == .ru ? "Платёж по реквизитам" : "Russian Bank Transfer")
        var subParts: [String] = []
        if let sumStr = fields["Sum"], let kopecks = Double(sumStr) {
            let formatted = String(format: "%.2f ₽", kopecks / 100.0)
            fields["AmountFormatted"] = formatted
            subParts.append(formatted)
        }
        if let purpose = fields["Purpose"], !purpose.isEmpty {
            subParts.append(purpose)
        } else if let bank = fields["BankName"], !bank.isEmpty {
            subParts.append(bank)
        }

        return ParsedPayload(
            kind: .russianBank,
            raw: raw,
            title: payee,
            subtitle: subParts.isEmpty ? (lang == .ru ? "Стандарт ГОСТ Р 56042" : "GOST R 56042 Payment") : subParts.joined(separator: " • "),
            primaryAction: .copyText,
            primaryLabel: lang == .ru ? "Копировать реквизиты" : "Copy Bank Details",
            fields: fields,
            riskLevel: .safe
        )
    }

    private static func parseOTP(_ raw: String, lang: AppLanguage) -> ParsedPayload {
        let components = URLComponents(string: raw)
        let otpType = components?.host?.uppercased() ?? "TOTP"
        let label = components?.path.trimmingCharacters(in: CharacterSet(charactersIn: "/")) ?? ""
        var issuer = ""
        var account = label
        if let colon = label.firstIndex(of: ":") {
            issuer = String(label[..<colon]).trimmingCharacters(in: .whitespaces)
            account = String(label[label.index(after: colon)...]).trimmingCharacters(in: .whitespaces)
        }

        var fields: [String: String] = ["type": otpType]
        var maskedRaw = raw
        if let items = components?.queryItems {
            for item in items {
                guard let val = item.value else { continue }
                let lowerKey = item.name.lowercased()
                if lowerKey == "secret" {
                    fields["secret"] = "••••••••"
                    maskedRaw = raw.replacingOccurrences(of: val, with: "••••••••")
                } else {
                    fields[lowerKey] = val
                    if lowerKey == "issuer" && issuer.isEmpty {
                        issuer = val
                    }
                }
            }
        }
        if !issuer.isEmpty { fields["issuer"] = issuer }
        if !account.isEmpty { fields["account"] = account }

        let title = issuer.isEmpty ? "2FA (\(otpType))" : "\(issuer) (\(otpType))"
        let subtitle = account.isEmpty
            ? (lang == .ru ? "Секрет скрыт • не сохраняется в историю" : "Secret masked • excluded from history")
            : "\(account) • ••••••••"

        return ParsedPayload(
            kind: .otp,
            raw: raw,
            displayRaw: maskedRaw,
            title: title,
            subtitle: subtitle,
            primaryAction: .copyText,
            primaryLabel: lang == .ru ? "Копировать 2FA URI" : "Copy 2FA URI",
            fields: fields,
            riskLevel: .caution,
            riskReasons: [
                lang == .ru
                    ? "Содержит секретный 2FA-ключ. Секрет замаскирован и не сохраняется в историю."
                    : "Contains a private 2FA secret. Masked in UI and excluded from history."
            ],
            isSensitive: true
        )
    }

    private static func parseContact(_ raw: String, lang: AppLanguage) -> ParsedPayload {
        var name = ""
        var phone = ""
        var email = ""
        var org = ""

        if raw.lowercased().hasPrefix("mecard:") {
            let body = String(raw.dropFirst(7))
            for part in splitEscaped(body, separator: ";") {
                guard let idx = part.firstIndex(of: ":") else { continue }
                let k = String(part[..<idx]).uppercased()
                let v = String(part[part.index(after: idx)...])
                switch k {
                case "N": name = v.replacingOccurrences(of: ",", with: " ").trimmingCharacters(in: .whitespaces)
                case "TEL": if phone.isEmpty { phone = v }
                case "EMAIL": if email.isEmpty { email = v }
                case "ORG": org = v
                default: break
                }
            }
        } else {
            for line in raw.components(separatedBy: .newlines) {
                let upper = line.uppercased()
                if upper.hasPrefix("FN:") || upper.hasPrefix("FN;") {
                    name = line.split(separator: ":", maxSplits: 1).last.map(String.init) ?? name
                } else if (upper.hasPrefix("TEL:") || upper.hasPrefix("TEL;")) && phone.isEmpty {
                    phone = line.split(separator: ":", maxSplits: 1).last.map(String.init) ?? phone
                } else if (upper.hasPrefix("EMAIL:") || upper.hasPrefix("EMAIL;")) && email.isEmpty {
                    email = line.split(separator: ":", maxSplits: 1).last.map(String.init) ?? email
                } else if upper.hasPrefix("ORG:") || upper.hasPrefix("ORG;") {
                    org = line.split(separator: ":", maxSplits: 1).last.map(String.init) ?? org
                }
            }
        }

        var fields: [String: String] = [:]
        if !name.isEmpty { fields["name"] = name }
        if !phone.isEmpty { fields["phone"] = phone }
        if !email.isEmpty { fields["email"] = email }
        if !org.isEmpty { fields["org"] = org }

        let sub = [phone, email, org].filter { !$0.isEmpty }.joined(separator: " • ")
        return ParsedPayload(
            kind: .vcard,
            raw: raw,
            title: name.isEmpty ? (lang == .ru ? "Карточка контакта" : "Contact Card") : name,
            subtitle: sub.isEmpty ? "vCard" : sub,
            primaryAction: phone.isEmpty ? .copyText : .callPhone,
            primaryLabel: phone.isEmpty
                ? (lang == .ru ? "Копировать контакт" : "Copy Contact")
                : (lang == .ru ? "Позвонить \(phone)" : "Call \(phone)"),
            fields: fields,
            riskLevel: .safe,
            actionURLString: phone.isEmpty ? nil : "tel:\(phone.filter { $0.isNumber || $0 == "+" })"
        )
    }

    private static func parseEmail(_ raw: String, lang: AppLanguage) -> ParsedPayload {
        var address = ""
        var subject = ""
        var body = ""

        if raw.lowercased().hasPrefix("matmsg:") {
            let inner = String(raw.dropFirst(7))
            for token in splitEscaped(inner, separator: ";") {
                guard let idx = token.firstIndex(of: ":") else { continue }
                let k = String(token[..<idx]).uppercased()
                let v = String(token[token.index(after: idx)...])
                switch k {
                case "TO": address = v
                case "SUB": subject = v
                case "BODY": body = v
                default: break
                }
            }
        } else if let comps = URLComponents(string: raw) {
            address = comps.path
            subject = comps.queryItems?.first(where: { $0.name.lowercased() == "subject" })?.value ?? ""
            body = comps.queryItems?.first(where: { $0.name.lowercased() == "body" })?.value ?? ""
        }

        var mailto = "mailto:\(address)"
        if !subject.isEmpty, let encoded = subject.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) {
            mailto += "?subject=\(encoded)"
        }

        var fields: [String: String] = ["email": address]
        if !subject.isEmpty { fields["subject"] = subject }
        if !body.isEmpty { fields["body"] = body }

        return ParsedPayload(
            kind: .email,
            raw: raw,
            title: address.isEmpty ? (lang == .ru ? "Письмо" : "Email") : address,
            subtitle: subject.isEmpty ? (lang == .ru ? "Электронная почта" : "Email Message") : subject,
            primaryAction: .openMail,
            primaryLabel: lang == .ru ? "Написать письмо" : "Send Email",
            fields: fields,
            riskLevel: .safe,
            actionURLString: mailto
        )
    }

    private static func parsePhone(_ raw: String, lang: AppLanguage) -> ParsedPayload {
        let number = String(raw.dropFirst(4)).trimmingCharacters(in: .whitespacesAndNewlines)
        let dialable = number.filter { $0.isNumber || $0 == "+" }
        return ParsedPayload(
            kind: .phone,
            raw: raw,
            title: number,
            subtitle: lang == .ru ? "Номер телефона" : "Phone Number",
            primaryAction: .callPhone,
            primaryLabel: lang == .ru ? "Позвонить" : "Call",
            fields: ["phone": number],
            riskLevel: .safe,
            actionURLString: "tel:\(dialable)"
        )
    }

    private static func parseSMS(_ raw: String, lang: AppLanguage) -> ParsedPayload {
        let lowered = raw.lowercased()
        let rest = lowered.hasPrefix("smsto:") ? String(raw.dropFirst(6)) : String(raw.dropFirst(4))
        let parts = rest.split(separator: ":", maxSplits: 1, omittingEmptySubsequences: false)
        let number = parts.first.map(String.init) ?? ""
        let message = parts.count > 1 ? String(parts[1]) : ""
        let dialable = number.filter { $0.isNumber || $0 == "+" }

        var smsURL = "sms:\(dialable)"
        if !message.isEmpty, let enc = message.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) {
            smsURL += "&body=\(enc)"
        }

        return ParsedPayload(
            kind: .sms,
            raw: raw,
            title: number.isEmpty ? "SMS" : "SMS: \(number)",
            subtitle: message.isEmpty ? (lang == .ru ? "Отправить SMS" : "Send SMS") : message,
            primaryAction: .sendSMS,
            primaryLabel: lang == .ru ? "Открыть Сообщения" : "Open Messages",
            fields: ["phone": number, "body": message],
            riskLevel: .safe,
            actionURLString: smsURL
        )
    }

    private static func parseGeo(_ raw: String, lang: AppLanguage) -> ParsedPayload {
        let rest = String(raw.dropFirst(4))
        let coordPart = rest.split(separator: "?").first.map(String.init) ?? rest
        let coords = coordPart.split(separator: ",").map { String($0).trimmingCharacters(in: .whitespaces) }
        let lat = coords.count > 0 ? coords[0] : "0"
        let lon = coords.count > 1 ? coords[1] : "0"
        let mapsURL = "https://maps.apple.com/?ll=\(lat),\(lon)"

        return ParsedPayload(
            kind: .geo,
            raw: raw,
            title: "\(lat), \(lon)",
            subtitle: lang == .ru ? "Координаты на карте" : "Geographic Coordinates",
            primaryAction: .openMap,
            primaryLabel: lang == .ru ? "Открыть на карте" : "Open in Apple Maps",
            fields: ["lat": lat, "lon": lon],
            riskLevel: .safe,
            actionURLString: mapsURL
        )
    }

    private static func parseCryptoIfMatched(_ raw: String, lang: AppLanguage) -> ParsedPayload? {
        let lower = raw.lowercased()
        let schemes: [(prefix: String, name: String)] = [
            ("bitcoin:", "Bitcoin (BTC)"),
            ("ethereum:", "Ethereum (ETH)"),
            ("ton://", "TON"),
            ("tron:", "TRON (TRX)"),
            ("solana:", "Solana (SOL)"),
            ("litecoin:", "Litecoin (LTC)")
        ]
        guard let matched = schemes.first(where: { lower.hasPrefix($0.prefix) }) else {
            return nil
        }

        let afterScheme = String(raw.dropFirst(matched.prefix.count))
        let address = afterScheme.split(separator: "?").first.map(String.init) ?? afterScheme
        return ParsedPayload(
            kind: .crypto,
            raw: raw,
            title: matched.name,
            subtitle: address,
            primaryAction: .copyText,
            primaryLabel: lang == .ru ? "Копировать адрес" : "Copy Wallet Address",
            fields: ["network": matched.name, "address": address],
            riskLevel: .caution,
            riskReasons: [
                lang == .ru
                    ? "Проверьте адрес криптокошелька перед переводом — транзакции необратимы."
                    : "Verify crypto wallet address before sending — transactions are irreversible."
            ]
        )
    }

    // MARK: Utility Helpers

    private static func splitEscaped(_ input: String, separator: Character) -> [String] {
        var parts: [String] = []
        var current = ""
        var escaped = false
        for ch in input {
            if escaped {
                current.append("\\")
                current.append(ch)
                escaped = false
            } else if ch == "\\" {
                escaped = true
            } else if ch == separator {
                parts.append(current)
                current = ""
            } else {
                current.append(ch)
            }
        }
        if !current.isEmpty {
            parts.append(current)
        }
        return parts
    }

    private static func unescapeWiFiValue(_ value: String) -> String {
        var result = ""
        var escaped = false
        for ch in value {
            if escaped {
                result.append(ch)
                escaped = false
            } else if ch == "\\" {
                escaped = true
            } else {
                result.append(ch)
            }
        }
        return result
    }

    private static func isIPAddress(_ host: String) -> Bool {
        let cleaned = host.trimmingCharacters(in: CharacterSet(charactersIn: "[]"))
        if cleaned.contains(":") { return true } // IPv6 literal
        let octets = cleaned.split(separator: ".")
        guard octets.count == 4 else { return false }
        return octets.allSatisfy { part in
            if let num = Int(part), num >= 0 && num <= 255 { return true }
            return false
        }
    }

    private static func isLikelyEmail(_ text: String) -> Bool {
        guard !text.contains(" "), text.contains("@") else { return false }
        let parts = text.split(separator: "@")
        return parts.count == 2 && !parts[0].isEmpty && parts[1].contains(".")
    }
}

// MARK: - Native iOS Wi-Fi Helper (NEHotspotConfigurationManager)

public enum WiFiConnectError: LocalizedError, Sendable {
    case emptySSID
    case unsupportedPlatform
    case systemError(String)

    public var errorDescription: String? {
        switch self {
        case .emptySSID: return "Wi-Fi SSID is empty."
        case .unsupportedPlatform: return "NEHotspotConfigurationManager is unavailable on this platform."
        case .systemError(let msg): return msg
        }
    }
}

public enum WiFiHotspotConnector {
    /// Connects to a scanned Wi-Fi QR network via iOS `NEHotspotConfigurationManager`.
    /// Requires the `com.apple.developer.networking.HotspotConfiguration` entitlement on device.
    @MainActor
    public static func connect(to credentials: WiFiCredentials, lang: AppLanguage = .systemDefault) async -> Result<String, WiFiConnectError> {
        guard !credentials.ssid.isEmpty else {
            return .failure(.emptySSID)
        }

        #if canImport(NetworkExtension) && !targetEnvironment(simulator)
        let configuration: NEHotspotConfiguration
        let sec = credentials.security.uppercased()
        if sec == "NOPASS" || credentials.password.isEmpty {
            configuration = NEHotspotConfiguration(ssid: credentials.ssid)
        } else {
            let isWEP = (sec == "WEP")
            configuration = NEHotspotConfiguration(
                ssid: credentials.ssid,
                passphrase: credentials.password,
                isWEP: isWEP
            )
        }
        configuration.joinOnce = false
        configuration.hidden = credentials.isHidden

        return await withCheckedContinuation { continuation in
            NEHotspotConfigurationManager.shared.apply(configuration) { error in
                if let error {
                    let nsErr = error as NSError
                    // NEHotspotConfigurationError.alreadyAssociated == 13
                    if nsErr.domain == NEHotspotConfigurationErrorDomain && nsErr.code == 13 {
                        let msg = lang == .ru
                            ? "Уже подключено к «\(credentials.ssid)»"
                            : "Already connected to \"\(credentials.ssid)\""
                        continuation.resume(returning: .success(msg))
                    } else {
                        continuation.resume(returning: .failure(.systemError(error.localizedDescription)))
                    }
                } else {
                    let msg = lang == .ru
                        ? "Подключено к «\(credentials.ssid)»"
                        : "Connected to \"\(credentials.ssid)\""
                    continuation.resume(returning: .success(msg))
                }
            }
        }
        #else
        UIPasteboard.general.string = credentials.password.isEmpty ? credentials.ssid : credentials.password
        let msg = lang == .ru
            ? "Пароль Wi-Fi «\(credentials.ssid)» скопирован в буфер (симулятор)"
            : "Wi-Fi password for \"\(credentials.ssid)\" copied (Simulator)"
        return .success(msg)
        #endif
    }
}

// MARK: - Shared App Group History & Preferences Store

public struct ScanHistoryRecord: Identifiable, Codable, Sendable, Hashable {
    public let id: UUID
    public let timestamp: Date
    public let payload: ParsedPayload
    public var isPinned: Bool

    public init(id: UUID = UUID(), timestamp: Date = Date(), payload: ParsedPayload, isPinned: Bool = false) {
        self.id = id
        self.timestamp = timestamp
        self.payload = payload
        self.isPinned = isPinned
    }
}

/// Persists scan history and preferences across the Main App, App Intents, and Share Extension via App Groups.
public final class SharedHistoryStore: @unchecked Sendable {
    public static let appGroupIdentifier = "group.com.screenqr.ios"
    public static let shared = SharedHistoryStore()

    private let defaults: UserDefaults
    private let historyKey = "screenqr.history.v1"
    private let langKey = "screenqr.language.v1"
    private let autoCopyKey = "screenqr.autocopy.v1"
    private let saveSensitiveKey = "screenqr.savesensitive.v1"
    private let maxItems = 150
    private let lock = NSLock()

    public init(suiteName: String = SharedHistoryStore.appGroupIdentifier) {
        self.defaults = UserDefaults(suiteName: suiteName) ?? .standard
    }

    public var language: AppLanguage {
        get {
            if let raw = defaults.string(forKey: langKey), let lang = AppLanguage(rawValue: raw) {
                return lang
            }
            return .systemDefault
        }
        set {
            defaults.set(newValue.rawValue, forKey: langKey)
        }
    }

    public var autoCopyEnabled: Bool {
        get { defaults.object(forKey: autoCopyKey) as? Bool ?? true }
        set { defaults.set(newValue, forKey: autoCopyKey) }
    }

    public var saveSensitiveHistory: Bool {
        get { defaults.object(forKey: saveSensitiveKey) as? Bool ?? false }
        set { defaults.set(newValue, forKey: saveSensitiveKey) }
    }

    public func loadHistory() -> [ScanHistoryRecord] {
        lock.lock()
        defer { lock.unlock() }
        guard let data = defaults.data(forKey: historyKey),
              let records = try? JSONDecoder().decode([ScanHistoryRecord].self, from: data) else {
            return []
        }
        return records.sorted { lhs, rhs in
            if lhs.isPinned != rhs.isPinned { return lhs.isPinned }
            return lhs.timestamp > rhs.timestamp
        }
    }

    @discardableResult
    public func append(payload: ParsedPayload) -> Bool {
        if payload.isSensitive && !saveSensitiveHistory {
            return false
        }
        lock.lock()
        defer { lock.unlock() }
        var items = (try? defaults.data(forKey: historyKey).flatMap {
            try JSONDecoder().decode([ScanHistoryRecord].self, from: $0)
        }) ?? []

        // Deduplicate immediate repeat
        if let first = items.first, first.payload.raw == payload.raw {
            items.removeFirst()
        }
        items.insert(ScanHistoryRecord(payload: payload), at: 0)

        // Trim unpinned oldest records beyond maxItems
        if items.count > maxItems {
            let pinned = items.filter { $0.isPinned }
            let unpinned = items.filter { !$0.isPinned }.prefix(max(0, maxItems - pinned.count))
            items = pinned + unpinned
        }
        saveLocked(items)
        return true
    }

    public func togglePin(id: UUID) {
        lock.lock()
        defer { lock.unlock() }
        var items = (try? defaults.data(forKey: historyKey).flatMap {
            try JSONDecoder().decode([ScanHistoryRecord].self, from: $0)
        }) ?? []
        if let idx = items.firstIndex(where: { $0.id == id }) {
            items[idx].isPinned.toggle()
            saveLocked(items)
        }
    }

    public func delete(id: UUID) {
        lock.lock()
        defer { lock.unlock() }
        var items = (try? defaults.data(forKey: historyKey).flatMap {
            try JSONDecoder().decode([ScanHistoryRecord].self, from: $0)
        }) ?? []
        items.removeAll { $0.id == id }
        saveLocked(items)
    }

    public func clearUnpinned() {
        lock.lock()
        defer { lock.unlock() }
        var items = (try? defaults.data(forKey: historyKey).flatMap {
            try JSONDecoder().decode([ScanHistoryRecord].self, from: $0)
        }) ?? []
        items.removeAll { !$0.isPinned }
        saveLocked(items)
    }

    private func saveLocked(_ items: [ScanHistoryRecord]) {
        if let encoded = try? JSONEncoder().encode(items) {
            defaults.set(encoded, forKey: historyKey)
        }
    }
}
