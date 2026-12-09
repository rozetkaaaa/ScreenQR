package com.screenqr.core

import java.net.URI
import java.net.URLDecoder
import java.util.Locale

/**
 * Semantic QR payload classifier and URL Security Shield.
 * Pure Kotlin (zero android.* imports) so unit tests run directly on JVM.
 */
object PayloadParser {

    private val DANGEROUS_SCHEMES = setOf("javascript", "data", "file", "vbscript", "intent")
    private val DANGEROUS_EXTENSIONS = setOf(
        ".apk", ".exe", ".msi", ".bat", ".cmd", ".scr", ".ps1", ".vbs", ".sh", ".jar", ".dmg",
    )
    private val SHORTENER_HOSTS = setOf(
        "bit.ly", "tinyurl.com", "t.co", "clck.ru", "goo.gl", "is.gd", "rb.gy", "cutt.ly", "ow.ly", "vk.cc",
    )
    private val SENSITIVE_PATH_KEYWORDS = listOf(
        "login", "signin", "auth", "password", "passwd", "verify", "bank", "pay", "wallet", "card", "gosuslugi", "sber",
    )
    private val SBP_HOSTS = setOf("qr.nspk.ru", "sub.nspk.ru", "web.qr.nspk.ru")
    private val MESSENGER_HOSTS = setOf(
        "t.me", "telegram.me", "telegram.dog",
        "wa.me", "api.whatsapp.com", "chat.whatsapp.com",
        "vk.com", "vk.me",
    )
    private val IPV4_REGEX = Regex("""^\d{1,3}(\.\d{1,3}){3}$""")
    private val EMAIL_PLAIN_REGEX = Regex("""^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$""")
    private val PHONE_PLAIN_REGEX = Regex("""^\+?[0-9][0-9\-\s()]{6,18}[0-9]$""")
    private val GOST_BANK_PREFIX_REGEX = Regex("""^ST0001[123](.)""")
    private val CRYPTO_SCHEMES = mapOf(
        "bitcoin:" to "Bitcoin",
        "ethereum:" to "Ethereum",
        "ton://" to "TON",
        "tron:" to "TRON",
        "solana:" to "Solana",
        "litecoin:" to "Litecoin",
    )

    fun defaultLang(): UiLang {
        return if (Locale.getDefault().language.equals("ru", ignoreCase = true)) UiLang.RU else UiLang.EN
    }

    fun parse(rawText: String, lang: UiLang = defaultLang()): ParsedPayload {
        val text = rawText.trim()
        val lower = text.lowercase(Locale.ROOT)

        // 1. OTP 2FA (sensitive — mask secret!)
        if (lower.startsWith("otpauth://")) {
            return parseOtp(text, lang)
        }

        // 2. Wi-Fi configuration
        if (lower.startsWith("wifi:")) {
            return parseWifi(text, lang)
        }

        // 3. Russian Bank ГОСТ Р 56042 (ST00012|Name=... etc.)
        if (GOST_BANK_PREFIX_REGEX.containsMatchIn(text)) {
            return parseRussianBank(text, lang)
        }

        // 4. vCard / MeCard contact
        if (lower.startsWith("begin:vcard") || lower.startsWith("mecard:")) {
            return parseVcard(text, lang)
        }

        // 5. Email (mailto: / MATMSG:)
        if (lower.startsWith("mailto:") || lower.startsWith("matmsg:")) {
            return parseEmail(text, lang)
        }

        // 6. SMS (SMSTO: / sms: / mmsto:)
        if (lower.startsWith("smsto:") || lower.startsWith("sms:") || lower.startsWith("mmsto:")) {
            return parseSms(text, lang)
        }

        // 7. Phone (tel:)
        if (lower.startsWith("tel:")) {
            return parsePhone(text, lang)
        }

        // 8. Geo coordinates (geo:lat,lon)
        if (lower.startsWith("geo:")) {
            return parseGeo(text, lang)
        }

        // 9. Messenger deep links (tg://, whatsapp://)
        if (lower.startsWith("tg://") || lower.startsWith("whatsapp://")) {
            return parseMessengerUri(text, lang)
        }

        // 10. Crypto URIs
        for ((prefix, currency) in CRYPTO_SCHEMES) {
            if (lower.startsWith(prefix)) {
                return parseCrypto(text, prefix, currency, lang)
            }
        }

        // 11. Dangerous URI schemes
        val scheme = extractScheme(text)
        if (scheme != null && scheme in DANGEROUS_SCHEMES) {
            return parseUrlOrSpecial(text, lang)
        }

        // 12. HTTP / HTTPS URLs (including SBP & Messengers)
        if (lower.startsWith("http://") || lower.startsWith("https://")) {
            return parseUrlOrSpecial(text, lang)
        }

        // 13. Plain email address
        if (EMAIL_PLAIN_REGEX.matches(text)) {
            return parseEmail("mailto:$text", lang, originalRaw = text)
        }

        // 14. Plain phone number
        if (PHONE_PLAIN_REGEX.matches(text)) {
            return parsePhone("tel:$text", lang, originalRaw = text)
        }

        // 15. Plain text fallback
        val firstLine = text.lineSequence().firstOrNull()?.take(80).orEmpty()
        val title = if (firstLine.isNotEmpty()) firstLine else tr(lang, "Текст QR-кода", "QR Text")
        val subtitle = tr(
            lang,
            "Текст · ${text.length} симв.",
            "Plain text · ${text.length} chars",
        )
        return ParsedPayload(
            kind = PayloadKind.TEXT,
            raw = text,
            title = title,
            subtitle = subtitle,
            displayPreview = text,
            primaryAction = PrimaryAction.COPY_TEXT,
            riskLevel = RiskLevel.SAFE,
        )
    }

    /**
     * Evaluates URL security risks (phishing, dangerous schemes, punycode, raw IP, executables, HTTP auth).
     */
    fun assessUrlRisk(url: String, lang: UiLang = defaultLang()): RiskAssessment {
        val trimmed = url.trim()
        val scheme = extractScheme(trimmed)
        val reasons = mutableListOf<String>()
        var level = RiskLevel.SAFE

        if (scheme != null && scheme in DANGEROUS_SCHEMES) {
            level = RiskLevel.DANGER
            reasons.add(
                when (scheme) {
                    "javascript" -> tr(lang, "Исполняемая схема javascript: — возможна XSS-атака", "Executable javascript: scheme — potential script injection")
                    "data" -> tr(lang, "Схема data: может скрывать вредоносный HTML/скрипт", "data: URI can embed malicious HTML or scripts")
                    "file" -> tr(lang, "Схема file:// обращается к локальным файлам устройства", "file:// URI targets local device files")
                    "intent" -> tr(lang, "Схема intent:// может запускать скрытые компоненты Android", "intent:// URI can invoke arbitrary Android components")
                    else -> tr(lang, "Опасная схема ссылки: $scheme:", "Dangerous URI scheme: $scheme:")
                },
            )
            return RiskAssessment(level, reasons)
        }

        val parsed = safeParseUri(trimmed)
        val host = parsed?.host?.lowercase(Locale.ROOT).orEmpty()
        val userInfo = parsed?.rawUserInfo.orEmpty()
        val path = parsed?.path?.lowercase(Locale.ROOT).orEmpty()
        val query = parsed?.query?.lowercase(Locale.ROOT).orEmpty()

        // Credentials embedded in URL (classic spoofing: https://bank.ru@evil.com)
        if (userInfo.isNotEmpty()) {
            level = RiskLevel.DANGER
            reasons.add(
                tr(
                    lang,
                    "Ссылка содержит логин/символ @ перед доменом (маскировка адреса)",
                    "URL contains embedded credentials (@) — classic domain spoofing",
                ),
            )
        }

        // Direct executable / APK download
        val matchedExt = DANGEROUS_EXTENSIONS.firstOrNull { path.endsWith(it) }
        if (matchedExt != null) {
            level = RiskLevel.DANGER
            reasons.add(
                tr(
                    lang,
                    "Прямая загрузка исполняемого файла ($matchedExt)",
                    "Direct download of executable/installer file ($matchedExt)",
                ),
            )
        }

        // Punycode / IDN homograph check
        if (host.split('.').any { it.startsWith("xn--") }) {
            if (level == RiskLevel.SAFE) level = RiskLevel.CAUTION
            reasons.add(
                tr(
                    lang,
                    "Домен использует Punycode (xn--) — возможна подмена похожих символов",
                    "Domain uses Punycode (xn--) — possible homograph spoofing",
                ),
            )
        }

        // Raw IPv4 or IPv6 literal host
        if (isRawIpHost(host)) {
            if (level == RiskLevel.SAFE) level = RiskLevel.CAUTION
            reasons.add(
                tr(
                    lang,
                    "Ссылка ведёт напрямую на IP-адрес ($host) вместо доменного имени",
                    "Link points directly to a raw IP address ($host) instead of a domain",
                ),
            )
        }

        // Unencrypted HTTP
        if (scheme == "http") {
            val combined = "$path?$query"
            val hasSensitiveKeyword = SENSITIVE_PATH_KEYWORDS.any { combined.contains(it) }
            if (hasSensitiveKeyword) {
                level = RiskLevel.DANGER
                reasons.add(
                    tr(
                        lang,
                        "Незащищённый HTTP на странице входа/оплаты — данные не шифруются",
                        "Unencrypted HTTP with login/payment keywords — traffic is exposed",
                    ),
                )
            } else {
                if (level == RiskLevel.SAFE) level = RiskLevel.CAUTION
                reasons.add(
                    tr(
                        lang,
                        "Незащищённое соединение HTTP (без шифрования HTTPS)",
                        "Unencrypted HTTP connection (no HTTPS TLS)",
                    ),
                )
            }
        }

        // Known URL shorteners
        if (host in SHORTENER_HOSTS) {
            if (level == RiskLevel.SAFE) level = RiskLevel.CAUTION
            reasons.add(
                tr(
                    lang,
                    "Сокращённая ссылка ($host) скрывает конечный адрес",
                    "Shortened URL ($host) hides the final destination",
                ),
            )
        }

        return RiskAssessment(level, reasons)
    }

    private fun parseUrlOrSpecial(text: String, lang: UiLang): ParsedPayload {
        val risk = assessUrlRisk(text, lang)
        val uri = safeParseUri(text)
        val host = uri?.host?.lowercase(Locale.ROOT).orEmpty()

        // Russian SBP (System of Fast Payments)
        if (host in SBP_HOSTS || host.endsWith(".nspk.ru")) {
            val queryParams = parseQueryParams(uri?.rawQuery.orEmpty())
            val sumKopecks = queryParams["sum"]?.toLongOrNull()
            val formattedSum = sumKopecks?.let { formatRublesFromKopecks(it, lang) }
            val fields = buildMap {
                put("url", text)
                put("host", host)
                queryParams["bank"]?.let { put("bank", it) }
                queryParams["cur"]?.let { put("currency", it) }
                if (formattedSum != null) put("amount", formattedSum)
            }
            val title = if (formattedSum != null) {
                tr(lang, "Оплата СБП · $formattedSum", "SBP Payment · $formattedSum")
            } else {
                tr(lang, "Платёж СБП (НСПК)", "Russian SBP Payment")
            }
            val subtitle = tr(
                lang,
                "Система быстрых платежей · $host",
                "Fast Payment System · $host",
            )
            return ParsedPayload(
                kind = PayloadKind.SBP,
                raw = text,
                title = title,
                subtitle = subtitle,
                displayPreview = text,
                primaryAction = PrimaryAction.OPEN_SBP,
                fields = fields,
                riskLevel = risk.level,
                riskReasons = risk.reasons,
            )
        }

        // Messengers (Telegram / WhatsApp / VK)
        if (host in MESSENGER_HOSTS) {
            val platform = when {
                host.contains("t.me") || host.contains("telegram") -> "Telegram"
                host.contains("wa.me") || host.contains("whatsapp") -> "WhatsApp"
                else -> "VK"
            }
            val handle = uri?.path?.trim('/').orEmpty()
            val title = if (handle.isNotEmpty()) "$platform · @$handle" else platform
            return ParsedPayload(
                kind = PayloadKind.MESSENGER,
                raw = text,
                title = title,
                subtitle = text,
                displayPreview = text,
                primaryAction = PrimaryAction.OPEN_MESSENGER,
                fields = mapOf("platform" to platform, "handle" to handle, "url" to text),
                riskLevel = risk.level,
                riskReasons = risk.reasons,
            )
        }

        // Generic URL or dangerous scheme
        val displayHost = host.ifEmpty { extractScheme(text)?.plus(":") ?: text.take(48) }
        val subtitle = when (risk.level) {
            RiskLevel.DANGER -> risk.reasons.firstOrNull() ?: text
            RiskLevel.CAUTION -> risk.reasons.firstOrNull() ?: text
            RiskLevel.SAFE -> text
        }
        return ParsedPayload(
            kind = PayloadKind.URL,
            raw = text,
            title = displayHost,
            subtitle = subtitle,
            displayPreview = text,
            primaryAction = PrimaryAction.OPEN_URL,
            fields = mapOf("url" to text, "host" to host),
            riskLevel = risk.level,
            riskReasons = risk.reasons,
        )
    }

    private fun parseMessengerUri(text: String, lang: UiLang): ParsedPayload {
        val lower = text.lowercase(Locale.ROOT)
        val platform = if (lower.startsWith("tg://")) "Telegram" else "WhatsApp"
        val subtitle = tr(lang, "Прямая ссылка $platform", "$platform deep link")
        return ParsedPayload(
            kind = PayloadKind.MESSENGER,
            raw = text,
            title = platform,
            subtitle = subtitle,
            displayPreview = text,
            primaryAction = PrimaryAction.OPEN_MESSENGER,
            fields = mapOf("platform" to platform, "url" to text),
            riskLevel = RiskLevel.SAFE,
        )
    }

    private fun parseWifi(text: String, lang: UiLang): ParsedPayload {
        val body = text.substring(5) // strip "WIFI:"
        val params = parseEscapedWifiFields(body)
        val ssid = params["S"].orEmpty()
        val securityRaw = params["T"].orEmpty().uppercase(Locale.ROOT)
        val security = when {
            securityRaw.isEmpty() || securityRaw == "NOPASS" -> "OPEN"
            securityRaw.contains("WPA") -> "WPA"
            securityRaw.contains("WEP") -> "WEP"
            else -> securityRaw
        }
        val password = params["P"].orEmpty()
        val hidden = params["H"].equals("true", ignoreCase = true)

        val title = if (ssid.isNotEmpty()) {
            tr(lang, "Wi-Fi: $ssid", "Wi-Fi: $ssid")
        } else {
            tr(lang, "Сеть Wi-Fi", "Wi-Fi Network")
        }
        val secLabel = if (security == "OPEN") tr(lang, "Открытая сеть", "Open network") else security
        val hiddenTag = if (hidden) tr(lang, " · Скрытая", " · Hidden") else ""
        val subtitle = "$secLabel$hiddenTag"

        val maskedPreview = buildString {
            append("SSID: ").append(ssid.ifEmpty { "—" })
            append("\n").append(tr(lang, "Защита: ", "Security: ")).append(secLabel)
            if (password.isNotEmpty()) {
                append("\n").append(tr(lang, "Пароль: ", "Password: ")).append("••••••••")
            }
        }

        val fields = buildMap {
            put("ssid", ssid)
            put("security", security)
            put("password", password)
            put("hidden", hidden.toString())
        }

        return ParsedPayload(
            kind = PayloadKind.WIFI,
            raw = text,
            title = title,
            subtitle = subtitle,
            displayPreview = maskedPreview,
            primaryAction = PrimaryAction.CONNECT_WIFI,
            fields = fields,
            riskLevel = RiskLevel.SAFE,
        )
    }

    private fun parseRussianBank(text: String, lang: UiLang): ParsedPayload {
        // Per ГОСТ Р 56042-2014, character at index 7 is the field separator (typically '|')
        val delimiter = if (text.length > 7) text[7] else '|'
        val parts = text.split(delimiter)
        val fields = linkedMapOf<String, String>()
        for (part in parts.drop(1)) {
            val idx = part.indexOf('=')
            if (idx > 0) {
                val k = part.substring(0, idx).trim()
                val v = part.substring(idx + 1).trim()
                fields[k] = v
            }
        }
        val name = fields["Name"].orEmpty()
        val purpose = fields["Purpose"].orEmpty()
        val bankName = fields["BankName"].orEmpty()
        val sumKopecks = fields["Sum"]?.toLongOrNull()
        val formattedSum = sumKopecks?.let { formatRublesFromKopecks(it, lang) }
        if (formattedSum != null) fields["amount"] = formattedSum

        val title = buildString {
            append(name.ifEmpty { tr(lang, "Банковский перевод (ГОСТ)", "Russian Bank Transfer") })
            if (formattedSum != null) append(" · ").append(formattedSum)
        }
        val subtitleParts = listOfNotNull(
            purpose.takeIf { it.isNotEmpty() },
            bankName.takeIf { it.isNotEmpty() },
            fields["PersonalAcc"]?.takeIf { it.isNotEmpty() }?.let { acc ->
                tr(lang, "Счёт $acc", "Acc $acc")
            },
        )
        val subtitle = subtitleParts.joinToString(" · ").ifEmpty {
            tr(lang, "Платёжные реквизиты ГОСТ Р 56042", "GOST R 56042 Payment Details")
        }
        val preview = buildString {
            if (name.isNotEmpty()) append(tr(lang, "Получатель: ", "Payee: ")).append(name).append('\n')
            if (formattedSum != null) append(tr(lang, "Сумма: ", "Amount: ")).append(formattedSum).append('\n')
            if (purpose.isNotEmpty()) append(tr(lang, "Назначение: ", "Purpose: ")).append(purpose).append('\n')
            fields["PayeeINN"]?.let { append(tr(lang, "ИНН: ", "INN: ")).append(it).append('\n') }
            fields["PersonalAcc"]?.let { append(tr(lang, "Р/с: ", "Acc: ")).append(it) }
        }.trim()

        return ParsedPayload(
            kind = PayloadKind.RUSSIAN_BANK,
            raw = text,
            title = title,
            subtitle = subtitle,
            displayPreview = preview.ifEmpty { text },
            primaryAction = PrimaryAction.COPY_TEXT,
            fields = fields,
            riskLevel = RiskLevel.SAFE,
        )
    }

    private fun parseOtp(text: String, lang: UiLang): ParsedPayload {
        val uri = runCatching { URI(text) }.getOrNull()
        val otpType = uri?.host?.uppercase(Locale.ROOT).orEmpty().ifEmpty { "TOTP" }
        val rawLabel = uri?.rawPath?.trimStart('/').orEmpty()
        val decodedLabel = decodePercent(rawLabel)
        val query = parseQueryParams(uri?.rawQuery.orEmpty())

        val colonIdx = decodedLabel.indexOf(':')
        val labelIssuer = if (colonIdx > 0) decodedLabel.substring(0, colonIdx).trim() else ""
        val account = if (colonIdx > 0) decodedLabel.substring(colonIdx + 1).trim() else decodedLabel
        val issuer = query["issuer"]?.takeIf { it.isNotBlank() } ?: labelIssuer
        val secret = query["secret"].orEmpty()
        val maskedSecret = if (secret.length >= 4) {
            "${secret.take(2)}••••••${secret.takeLast(2)}"
        } else {
            "••••••"
        }

        val title = buildString {
            append("2FA ").append(otpType)
            if (issuer.isNotEmpty()) append(" · ").append(issuer)
        }
        val subtitle = buildString {
            if (account.isNotEmpty()) append(account).append(" · ")
            append(tr(lang, "Секрет скрыт ($maskedSecret)", "Secret masked ($maskedSecret)"))
        }
        val preview = buildString {
            append(tr(lang, "Тип: ", "Type: ")).append(otpType)
            if (issuer.isNotEmpty()) append('\n').append(tr(lang, "Сервис: ", "Issuer: ")).append(issuer)
            if (account.isNotEmpty()) append('\n').append(tr(lang, "Аккаунт: ", "Account: ")).append(account)
            append('\n').append(tr(lang, "Секрет: ", "Secret: ")).append(maskedSecret)
            append('\n').append(tr(lang, "Не сохраняется в истории", "Excluded from scan history"))
        }

        val fields = buildMap {
            put("type", otpType)
            if (issuer.isNotEmpty()) put("issuer", issuer)
            if (account.isNotEmpty()) put("account", account)
            put("secret_masked", maskedSecret)
        }

        return ParsedPayload(
            kind = PayloadKind.OTP,
            raw = text,
            title = title,
            subtitle = subtitle,
            displayPreview = preview,
            primaryAction = PrimaryAction.COPY_TEXT,
            fields = fields,
            riskLevel = RiskLevel.CAUTION,
            riskReasons = listOf(
                tr(
                    lang,
                    "Конфиденциальный ключ 2FA — не делитесь им с третьими лицами",
                    "Sensitive 2FA secret key — keep private",
                ),
            ),
            isSensitive = true,
        )
    }

    private fun parseVcard(text: String, lang: UiLang): ParsedPayload {
        val fields = linkedMapOf<String, String>()
        if (text.lowercase(Locale.ROOT).startsWith("mecard:")) {
            val body = text.substring(7)
            val parsed = parseEscapedWifiFields(body)
            parsed["N"]?.let { fields["name"] = it.replace(",", " ").trim() }
            parsed["TEL"]?.let { fields["phone"] = it }
            parsed["EMAIL"]?.let { fields["email"] = it }
            parsed["ORG"]?.let { fields["org"] = it }
        } else {
            for (line in text.lineSequence()) {
                val trimmed = line.trim()
                val idx = trimmed.indexOf(':')
                if (idx <= 0) continue
                val key = trimmed.substring(0, idx).uppercase(Locale.ROOT)
                val value = trimmed.substring(idx + 1).trim()
                when {
                    key == "FN" || key.startsWith("FN;") -> fields["name"] = value
                    key == "N" || key.startsWith("N;") -> if ("name" !in fields) {
                        fields["name"] = value.split(';').filter { it.isNotBlank() }.joinToString(" ")
                    }
                    key == "TEL" || key.startsWith("TEL;") -> if ("phone" !in fields) fields["phone"] = value
                    key == "EMAIL" || key.startsWith("EMAIL;") -> if ("email" !in fields) fields["email"] = value
                    key == "ORG" || key.startsWith("ORG;") -> fields["org"] = value.replace(";", " ").trim()
                }
            }
        }
        val name = fields["name"].orEmpty().ifEmpty { tr(lang, "Контакт", "Contact") }
        val subtitle = listOfNotNull(fields["org"], fields["phone"], fields["email"])
            .filter { it.isNotBlank() }
            .joinToString(" · ")
            .ifEmpty { "vCard" }
        return ParsedPayload(
            kind = PayloadKind.VCARD,
            raw = text,
            title = name,
            subtitle = subtitle,
            displayPreview = subtitle,
            primaryAction = if (fields.containsKey("phone")) PrimaryAction.CALL_PHONE else PrimaryAction.COPY_TEXT,
            fields = fields,
            riskLevel = RiskLevel.SAFE,
        )
    }

    private fun parseEmail(text: String, lang: UiLang, originalRaw: String = text): ParsedPayload {
        val lower = text.lowercase(Locale.ROOT)
        var address = ""
        var subject = ""
        var body = ""
        if (lower.startsWith("matmsg:")) {
            val fields = parseEscapedWifiFields(text.substring(7))
            address = fields["TO"].orEmpty()
            subject = fields["SUB"].orEmpty()
            body = fields["BODY"].orEmpty()
        } else {
            val afterScheme = text.substringAfter(":", "")
            val qIdx = afterScheme.indexOf('?')
            address = decodePercent(if (qIdx >= 0) afterScheme.substring(0, qIdx) else afterScheme)
            if (qIdx >= 0) {
                val qp = parseQueryParams(afterScheme.substring(qIdx + 1))
                subject = qp["subject"].orEmpty()
                body = qp["body"].orEmpty()
            }
        }
        val fields = buildMap {
            put("email", address)
            if (subject.isNotEmpty()) put("subject", subject)
            if (body.isNotEmpty()) put("body", body)
        }
        return ParsedPayload(
            kind = PayloadKind.EMAIL,
            raw = originalRaw,
            title = address.ifEmpty { tr(lang, "Электронная почта", "Email") },
            subtitle = subject.ifEmpty { tr(lang, "Отправить письмо", "Send email") },
            displayPreview = originalRaw,
            primaryAction = PrimaryAction.OPEN_MAILTO,
            fields = fields,
            riskLevel = RiskLevel.SAFE,
        )
    }

    private fun parseSms(text: String, lang: UiLang): ParsedPayload {
        val after = text.substringAfter(":", "")
        val parts = after.split(":", limit = 2)
        val number = parts.getOrNull(0).orEmpty().trim()
        val message = parts.getOrNull(1).orEmpty().trim()
        val fields = buildMap {
            put("phone", number)
            if (message.isNotEmpty()) put("body", message)
        }
        return ParsedPayload(
            kind = PayloadKind.SMS,
            raw = text,
            title = "SMS · ${number.ifEmpty { "—" }}",
            subtitle = message.ifEmpty { tr(lang, "Отправить SMS", "Send SMS") },
            displayPreview = text,
            primaryAction = PrimaryAction.SEND_SMS,
            fields = fields,
            riskLevel = RiskLevel.SAFE,
        )
    }

    private fun parsePhone(text: String, lang: UiLang, originalRaw: String = text): ParsedPayload {
        val phone = text.substringAfter(":", text).trim()
        return ParsedPayload(
            kind = PayloadKind.PHONE,
            raw = originalRaw,
            title = phone,
            subtitle = tr(lang, "Номер телефона", "Phone number"),
            displayPreview = phone,
            primaryAction = PrimaryAction.CALL_PHONE,
            fields = mapOf("phone" to phone),
            riskLevel = RiskLevel.SAFE,
        )
    }

    private fun parseGeo(text: String, lang: UiLang): ParsedPayload {
        val body = text.substring(4) // strip "geo:"
        val coordsPart = body.substringBefore('?')
        val queryPart = body.substringAfter('?', "")
        val coords = coordsPart.split(',')
        val lat = coords.getOrNull(0)?.trim().orEmpty()
        val lon = coords.getOrNull(1)?.trim().orEmpty()
        val q = parseQueryParams(queryPart)["q"].orEmpty()
        val title = q.ifEmpty { tr(lang, "Точка на карте", "Map Location") }
        val subtitle = "$lat, $lon"
        return ParsedPayload(
            kind = PayloadKind.GEO,
            raw = text,
            title = title,
            subtitle = subtitle,
            displayPreview = text,
            primaryAction = PrimaryAction.OPEN_MAP,
            fields = buildMap {
                put("lat", lat)
                put("lon", lon)
                if (q.isNotEmpty()) put("query", q)
            },
            riskLevel = RiskLevel.SAFE,
        )
    }

    private fun parseCrypto(
        text: String,
        prefix: String,
        currency: String,
        lang: UiLang,
    ): ParsedPayload {
        val rest = text.substring(prefix.length)
        val address = rest.substringBefore('?').trim('/')
        val params = parseQueryParams(rest.substringAfter('?', ""))
        val amount = params["amount"] ?: params["value"]
        val title = if (!amount.isNullOrEmpty()) "$currency · $amount" else currency
        val shortAddr = if (address.length > 22) "${address.take(10)}…${address.takeLast(8)}" else address
        val subtitle = tr(lang, "Криптоадрес · $shortAddr", "Crypto address · $shortAddr")
        return ParsedPayload(
            kind = PayloadKind.CRYPTO,
            raw = text,
            title = title,
            subtitle = subtitle,
            displayPreview = address.ifEmpty { text },
            primaryAction = PrimaryAction.COPY_TEXT,
            fields = buildMap {
                put("currency", currency)
                put("address", address)
                if (!amount.isNullOrEmpty()) put("amount", amount)
            },
            riskLevel = RiskLevel.SAFE,
        )
    }

    /**
     * Parses semicolon-separated key:value strings (WIFI:, MECARD:, MATMSG:) honoring backslash escapes.
     */
    internal fun parseEscapedWifiFields(body: String): Map<String, String> {
        val result = linkedMapOf<String, String>()
        var i = 0
        val n = body.length
        while (i < n) {
            // Skip stray semicolons
            while (i < n && body[i] == ';') i++
            if (i >= n) break

            val keyStart = i
            while (i < n && body[i] != ':' && body[i] != ';') i++
            if (i >= n || body[i] == ';') {
                i++
                continue
            }
            val key = body.substring(keyStart, i).trim().uppercase(Locale.ROOT)
            i++ // skip ':'

            val valueBuilder = StringBuilder()
            while (i < n) {
                val ch = body[i]
                if (ch == '\\' && i + 1 < n) {
                    valueBuilder.append(body[i + 1])
                    i += 2
                } else if (ch == ';') {
                    i++
                    break
                } else {
                    valueBuilder.append(ch)
                    i++
                }
            }
            if (key.isNotEmpty()) {
                result[key] = valueBuilder.toString()
            }
        }
        return result
    }

    private fun safeParseUri(raw: String): URI? {
        return runCatching { URI(raw) }.getOrNull()
            ?: runCatching { URI(raw.replace(" ", "%20")) }.getOrNull()
    }

    private fun extractScheme(text: String): String? {
        val colon = text.indexOf(':')
        if (colon <= 0) return null
        val candidate = text.substring(0, colon)
        if (!candidate[0].isLetter()) return null
        if (!candidate.all { it.isLetterOrDigit() || it == '+' || it == '-' || it == '.' }) return null
        return candidate.lowercase(Locale.ROOT)
    }

    private fun isRawIpHost(host: String): Boolean {
        if (host.isEmpty()) return false
        if (host.startsWith("[") && host.endsWith("]") && host.contains(":")) return true
        if (!IPV4_REGEX.matches(host)) return false
        return host.split('.').all { octet ->
            val v = octet.toIntOrNull()
            v != null && v in 0..255
        }
    }

    private fun parseQueryParams(rawQuery: String): Map<String, String> {
        if (rawQuery.isEmpty()) return emptyMap()
        val map = linkedMapOf<String, String>()
        for (pair in rawQuery.split('&')) {
            if (pair.isEmpty()) continue
            val idx = pair.indexOf('=')
            if (idx > 0) {
                val k = decodePercent(pair.substring(0, idx)).lowercase(Locale.ROOT)
                val v = decodePercent(pair.substring(idx + 1))
                map[k] = v
            }
        }
        return map
    }

    private fun decodePercent(value: String): String {
        return runCatching { URLDecoder.decode(value, "UTF-8") }.getOrDefault(value)
    }

    private fun formatRublesFromKopecks(kopecks: Long, lang: UiLang): String {
        val rubles = kopecks / 100
        val kop = kotlin.math.abs(kopecks % 100)
        val currency = if (lang == UiLang.RU) "₽" else "RUB"
        return if (kop == 0L) {
            "$rubles $currency"
        } else {
            String.format(Locale.US, "%d.%02d %s", rubles, kop, currency)
        }
    }

    private fun tr(lang: UiLang, ru: String, en: String): String {
        return if (lang == UiLang.RU) ru else en
    }
}
