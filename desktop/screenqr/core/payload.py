"""Semantic payload parser and URL security shield for ScreenQR.

Classifies raw decoded QR payloads into all 13 contract ``PayloadKind`` types,
extracts structured display/action fields, masks sensitive 2FA/OTP secrets, and
evaluates URL phishing/malware risk with localized RU/EN explanations.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Final
from urllib.parse import parse_qs, unquote, urlparse

from screenqr.contracts import ParsedPayload, PayloadKind, PrimaryAction, RiskLevel

# ---------------------------------------------------------------------------
# Constants & security heuristics
# ---------------------------------------------------------------------------

_DANGEROUS_SCHEMES: Final[frozenset[str]] = frozenset(
    {"javascript", "vbscript", "data", "file", "ms-msdt", "shell", "cmd"}
)

_EXECUTABLE_EXTENSIONS: Final[tuple[str, ...]] = (
    ".exe",
    ".bat",
    ".cmd",
    ".scr",
    ".msi",
    ".apk",
    ".ps1",
    ".vbs",
    ".hta",
    ".com",
    ".pif",
    ".jar",
    ".dmg",
    ".pkg",
    ".sh",
    ".appimage",
)

_AUTH_SUBSTR_KEYWORDS: Final[tuple[str, ...]] = (
    "login",
    "signin",
    "sign-in",
    "log-in",
    "oauth",
    "password",
    "passwd",
    "account",
    "verify",
    "payment",
    "checkout",
    "wallet",
    "billing",
    "confirm",
    "sber",
    "tinkoff",
    "gosuslugi",
)

_AUTH_TOKEN_KEYWORDS: Final[frozenset[str]] = frozenset(
    {
        "auth",
        "bank",
        "pay",
        "token",
        "admin",
        "sso",
        "2fa",
        "otp",
        "card",
        "session",
    }
)

_SHORTENER_HOSTS: Final[frozenset[str]] = frozenset(
    {
        "bit.ly",
        "tinyurl.com",
        "t.co",
        "goo.gl",
        "clck.ru",
        "rb.gy",
        "is.gd",
        "cutt.ly",
        "shorturl.at",
        "ow.ly",
        "buff.ly",
        "vk.cc",
        "ya.cc",
        "qps.ru",
        "rebrand.ly",
    }
)

_SBP_HOSTS: Final[frozenset[str]] = frozenset({"qr.nspk.ru", "sub.nspk.ru", "web.qr.nspk.ru"})

_MESSENGER_HOSTS: Final[dict[str, str]] = {
    "t.me": "Telegram",
    "telegram.me": "Telegram",
    "telegram.dog": "Telegram",
    "wa.me": "WhatsApp",
    "api.whatsapp.com": "WhatsApp",
    "chat.whatsapp.com": "WhatsApp",
    "vk.com": "VK",
    "m.vk.com": "VK",
    "vk.me": "VK",
}

_MESSENGER_SCHEMES: Final[dict[str, str]] = {
    "tg": "Telegram",
    "whatsapp": "WhatsApp",
    "viber": "Viber",
    "signal": "Signal",
}

_CRYPTO_SCHEMES: Final[dict[str, str]] = {
    "bitcoin": "Bitcoin",
    "ethereum": "Ethereum",
    "ton": "TON",
    "tron": "TRON",
    "litecoin": "Litecoin",
    "solana": "Solana",
    "dogecoin": "Dogecoin",
    "bitcoincash": "Bitcoin Cash",
    "monero": "Monero",
}

_PLAIN_EMAIL_RE: Final[re.Pattern[str]] = re.compile(
    r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$"
)

_RUSSIAN_BANK_RE: Final[re.Pattern[str]] = re.compile(r"^ST0001[123](.)", re.DOTALL)

_GEO_RE: Final[re.Pattern[str]] = re.compile(
    r"^geo:([+-]?\d+(?:\.\d+)?),([+-]?\d+(?:\.\d+)?)(?:,([+-]?\d+(?:\.\d+)?))?(?:\?(.*))?$",
    re.IGNORECASE,
)

_WWW_URL_RE: Final[re.Pattern[str]] = re.compile(
    r"^www\.[A-Za-z0-9.\-]+\.[A-Za-z]{2,}(?:/\S*)?$",
    re.IGNORECASE,
)

_RISK_ORDER: Final[dict[RiskLevel, int]] = {"safe": 0, "caution": 1, "danger": 2}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _norm_lang(lang: str) -> str:
    return "en" if str(lang).lower().startswith("en") else "ru"


def _pick(lang: str, ru: str, en: str) -> str:
    return en if _norm_lang(lang) == "en" else ru


def _escalate(current: RiskLevel, candidate: RiskLevel) -> RiskLevel:
    return candidate if _RISK_ORDER[candidate] > _RISK_ORDER[current] else current


def _truncate(text: str, limit: int = 64) -> str:
    clean = " ".join(text.split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


def _format_kopecks(value: str, currency: str = "RUB") -> str:
    raw = value.strip().replace(" ", "")
    if not raw:
        return ""
    symbol = "₽" if currency.upper() in ("RUB", "RUR", "643", "") else currency.upper()
    try:
        if "." in raw or "," in raw:
            amount = float(raw.replace(",", "."))
        else:
            amount = int(raw) / 100.0
        formatted = f"{amount:,.2f}".replace(",", " ")
        return f"{formatted} {symbol}"
    except ValueError:
        return raw


def _mask_secret(secret: str) -> str:
    cleaned = secret.strip()
    if not cleaned:
        return "••••••••"
    if len(cleaned) >= 8:
        return f"{cleaned[:2]}••••••{cleaned[-2:]}"
    return "••••••••"


def _split_unescaped(text: str, delimiter: str) -> list[str]:
    """Split *text* on unescaped *delimiter*, respecting backslash escapes."""
    parts: list[str] = []
    buf: list[str] = []
    escaped = False
    for ch in text:
        if escaped:
            buf.append("\\")
            buf.append(ch)
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == delimiter:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    if escaped:
        buf.append("\\")
    parts.append("".join(buf))
    return parts


def _split_first_unescaped(text: str, delimiter: str) -> tuple[str, str] | None:
    """Split *text* on the first unescaped *delimiter*."""
    escaped = False
    for idx, ch in enumerate(text):
        if escaped:
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == delimiter:
            return text[:idx], text[idx + 1 :]
    return None


def _unescape_qr_value(value: str) -> str:
    """Unescape QR structured-field escapes (\\;, \\:, \\,, \\\", \\\\)."""
    out: list[str] = []
    i = 0
    length = len(value)
    while i < length:
        ch = value[i]
        if ch == "\\" and i + 1 < length:
            nxt = value[i + 1]
            if nxt in ("\\", ";", ":", ",", '"'):
                out.append(nxt)
                i += 2
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def _is_raw_ip(hostname: str) -> bool:
    if not hostname:
        return False
    host = hostname.strip("[]")
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    # Obfuscated decimal / hex integer IP (e.g. http://2130706433 or http://0x7f000001)
    if host.isdigit():
        return True
    if host.lower().startswith("0x") and all(c in "0123456789abcdef" for c in host[2:].lower()):
        return True
    return False


def _has_auth_keywords(url: str, parsed_host: str, parsed_path: str, parsed_query: str) -> bool:
    haystack = f"{parsed_host}/{parsed_path}?{parsed_query}".lower()
    tokens = set(re.split(r"[^a-z0-9]+", haystack))
    if tokens & _AUTH_TOKEN_KEYWORDS:
        return True
    path_and_query = f"{parsed_path}?{parsed_query}".lower()
    for kw in _AUTH_SUBSTR_KEYWORDS:
        if kw in tokens or kw in path_and_query or kw in parsed_host.lower():
            return True
    return False


# ---------------------------------------------------------------------------
# Security Shield
# ---------------------------------------------------------------------------


def assess_url_risk(url: str, lang: str = "ru") -> tuple[RiskLevel, list[str]]:
    """Evaluate a URL for phishing, malware, and scheme-injection risks.

    Returns ``(risk_level, reasons)`` with human-readable explanations in RU/EN.
    """
    text = (url or "").strip()
    if not text:
        return ("safe", [])

    # Normalize bare www. URLs for parsing
    parse_target = f"https://{text}" if _WWW_URL_RE.match(text) else text

    risk: RiskLevel = "safe"
    reasons: list[str] = []

    # Quick scheme check before urlparse to catch whitespace-obfuscated schemes
    scheme_match = re.match(r"^([A-Za-z][A-Za-z0-9+.\-]*):", parse_target)
    scheme = scheme_match.group(1).lower() if scheme_match else ""

    if scheme == "javascript":
        return (
            "danger",
            [
                _pick(
                    lang,
                    "Опасная схема javascript: — риск выполнения вредоносного кода",
                    "Dangerous javascript: scheme — potential malicious code execution",
                )
            ],
        )

    if scheme == "vbscript":
        return (
            "danger",
            [
                _pick(
                    lang,
                    "Опасная схема vbscript: — риск выполнения скрипта",
                    "Dangerous vbscript: scheme — potential script execution",
                )
            ],
        )

    if scheme == "data":
        return (
            "danger",
            [
                _pick(
                    lang,
                    "Опасная схема data: — встроенное содержимое может использоваться для фишинга",
                    "Dangerous data: URI — embedded content may be used for phishing",
                )
            ],
        )

    if scheme == "file":
        return (
            "danger",
            [
                _pick(
                    lang,
                    "Локальная схема file:// — попытка открыть файл на устройстве",
                    "Local file:// scheme — attempts to access local files on the device",
                )
            ],
        )

    if scheme in _DANGEROUS_SCHEMES:
        return (
            "danger",
            [
                _pick(
                    lang,
                    f"Опасная системная схема {scheme}: — возможный запуск команд",
                    f"Dangerous system scheme {scheme}: — potential command execution",
                )
            ],
        )

    try:
        parsed = urlparse(parse_target)
        _ = parsed.port  # Validates port range
    except ValueError:
        return (
            "caution",
            [
                _pick(
                    lang,
                    "Некорректный формат URL — проверьте адрес перед открытием",
                    "Malformed URL syntax — inspect carefully before opening",
                )
            ],
        )

    hostname = (parsed.hostname or "").lower()
    path = unquote(parsed.path or "")
    query = unquote(parsed.query or "")

    # 1. Embedded credentials / '@' spoofing (e.g. https://trusted.com@evil.com)
    if parsed.username is not None or parsed.password is not None:
        risk = _escalate(risk, "danger")
        reasons.append(
            _pick(
                lang,
                "URL содержит символ '@' (учётные данные в адресе) — частый приём фишинга",
                "URL embeds credentials with '@' — common phishing host-spoofing technique",
            )
        )

    # 2. Punycode / IDN homograph check
    if hostname:
        labels = hostname.split(".")
        puny_labels = [lbl for lbl in labels if lbl.startswith("xn--")]
        if puny_labels:
            decoded_host = ""
            try:
                decoded_host = hostname.encode("ascii").decode("idna")
            except UnicodeError:
                decoded_host = ""
            risk = _escalate(risk, "caution")
            if decoded_host and decoded_host != hostname:
                reasons.append(
                    _pick(
                        lang,
                        f"Punycode-домен ({hostname} → {decoded_host}) — проверьте подмену символов",
                        f"Punycode/IDN domain ({hostname} → {decoded_host}) — check for homograph spoofing",
                    )
                )
            else:
                reasons.append(
                    _pick(
                        lang,
                        f"Punycode-домен ({hostname}) — возможна подмена похожих символов",
                        f"Punycode/IDN domain ({hostname}) — possible lookalike character spoofing",
                    )
                )

    # 3. Raw IP address host
    if _is_raw_ip(hostname):
        risk = _escalate(risk, "caution")
        reasons.append(
            _pick(
                lang,
                f"Прямой IP-адрес ({hostname}) вместо доменного имени",
                f"Raw IP address ({hostname}) used instead of a domain name",
            )
        )

    # 4. Executable / installer file download (in path or query filename)
    lower_path = path.lower().rstrip("/")
    matched_ext = next((ext for ext in _EXECUTABLE_EXTENSIONS if lower_path.endswith(ext)), None)
    if matched_ext is None and query:
        for values in parse_qs(query).values():
            for val in values:
                vlow = val.strip().lower()
                matched_ext = next(
                    (ext for ext in _EXECUTABLE_EXTENSIONS if vlow.endswith(ext)), None
                )
                if matched_ext is not None:
                    break
            if matched_ext is not None:
                break
    if matched_ext is not None:
        risk = _escalate(risk, "danger")
        reasons.append(
            _pick(
                lang,
                f"Ссылка ведёт на исполняемый файл ({matched_ext}) — риск загрузки вредоносного ПО",
                f"Link points to an executable/installer ({matched_ext}) — malware download risk",
            )
        )

    # 5. Non-TLS HTTP with authentication / payment keywords
    if scheme == "http" and hostname not in ("localhost", "127.0.0.1", "::1"):
        if _has_auth_keywords(parse_target, hostname, path, query):
            risk = _escalate(risk, "danger")
            reasons.append(
                _pick(
                    lang,
                    "Незащищённый HTTP со словами входа/оплаты — данные передаются без шифрования",
                    "Unencrypted HTTP with login/payment keywords — credentials could be intercepted",
                )
            )

    # 6. Known URL shorteners
    if hostname in _SHORTENER_HOSTS:
        risk = _escalate(risk, "caution")
        reasons.append(
            _pick(
                lang,
                f"Сокращённая ссылка ({hostname}) — конечный адрес скрыт",
                f"Shortened URL ({hostname}) — final destination is hidden",
            )
        )

    # 7. Deeply nested suspicious subdomains (e.g. bank.ru.login.verify.evil.xyz)
    if hostname and not _is_raw_ip(hostname) and len(hostname.split(".")) >= 5:
        risk = _escalate(risk, "caution")
        reasons.append(
            _pick(
                lang,
                "Подозрительно глубокий поддомен — проверьте основной домен",
                "Suspiciously deep subdomain chain — verify the real root domain",
            )
        )

    return (risk, reasons)


# ---------------------------------------------------------------------------
# Individual Payload Parsers
# ---------------------------------------------------------------------------


def _parse_wifi(raw: str, text: str, lang: str) -> ParsedPayload:
    body = text[5:]  # strip "WIFI:"
    tokens = _split_unescaped(body, ";")
    params: dict[str, str] = {}
    for token in tokens:
        if not token:
            continue
        pair = _split_first_unescaped(token, ":")
        if pair is None:
            continue
        key, val = pair
        params[key.strip().upper()] = _unescape_qr_value(val)

    ssid = params.get("S", "")
    password = params.get("P", "")
    raw_sec = params.get("T", "").strip()
    if not raw_sec:
        security = "WPA" if password else "nopass"
    elif raw_sec.lower() in ("nopass", "none", "open"):
        security = "nopass"
    else:
        security = raw_sec.upper()

    hidden_raw = params.get("H", "").strip().lower()
    hidden = hidden_raw in ("true", "1", "yes")

    fields: dict[str, str] = {
        "ssid": ssid,
        "password": password,
        "security": security,
        "hidden": "true" if hidden else "false",
    }
    if password:
        fields["password_masked"] = "•" * min(max(len(password), 6), 12)

    if security == "nopass":
        sec_label = _pick(lang, "Открытая сеть", "Open network")
    else:
        sec_label = f"{security}" + (
            _pick(lang, " • С паролем", " • Password protected") if password else ""
        )
    if hidden:
        sec_label += _pick(lang, " • Скрытая", " • Hidden")

    action: PrimaryAction = "connect_wifi" if ssid else "copy_wifi"
    label = (
        _pick(lang, "Подключиться к Wi-Fi", "Connect to Wi-Fi")
        if action == "connect_wifi"
        else _pick(lang, "Копировать данные Wi-Fi", "Copy Wi-Fi details")
    )

    return ParsedPayload(
        kind="wifi",
        raw=raw,
        title=f"Wi-Fi: {ssid}" if ssid else "Wi-Fi",
        subtitle=sec_label,
        primary_action=action,
        primary_label=label,
        fields=fields,
        risk_level="safe",
        risk_reasons=[],
        is_sensitive=False,
    )


def _parse_otp(raw: str, text: str, lang: str) -> ParsedPayload:
    parsed = urlparse(text)
    otp_type = (parsed.netloc or "totp").lower()
    if parsed.scheme.lower() == "otpauth-migration":
        otp_type = "migration"

    label_path = unquote(parsed.path.lstrip("/"))
    query = parse_qs(parsed.query)

    label_issuer = ""
    account = label_path
    if ":" in label_path:
        label_issuer, account = [part.strip() for part in label_path.split(":", 1)]

    issuer = (query.get("issuer", [""])[0] or label_issuer).strip()
    secret_raw = query.get("secret", [""])[0]
    masked_secret = _mask_secret(secret_raw)
    digits = query.get("digits", ["6"])[0]
    period = query.get("period", ["30"])[0]
    algorithm = query.get("algorithm", ["SHA1"])[0].upper()

    fields: dict[str, str] = {
        "type": otp_type.upper(),
        "secret": masked_secret,
        "secret_masked": masked_secret,
        "digits": digits,
        "algorithm": algorithm,
    }
    if issuer:
        fields["issuer"] = issuer
    if account:
        fields["account"] = account
    if otp_type == "totp":
        fields["period"] = period
    elif "counter" in query:
        fields["counter"] = query["counter"][0]

    display_name = issuer or account or "OTP"
    title = f"2FA ({otp_type.upper()}): {display_name}"
    secret_note = _pick(
        lang,
        f"Секрет скрыт ({masked_secret})",
        f"Secret masked ({masked_secret})",
    )
    subtitle = f"{account} • {secret_note}" if account and account != display_name else secret_note

    return ParsedPayload(
        kind="otp",
        raw=raw,
        title=title,
        subtitle=subtitle,
        primary_action="copy_text",
        primary_label=_pick(lang, "Копировать OTP-ссылку", "Copy OTP URI"),
        fields=fields,
        risk_level="safe",
        risk_reasons=[],
        is_sensitive=True,
    )


def _parse_russian_bank(raw: str, text: str, lang: str, delimiter: str) -> ParsedPayload:
    parts = text.split(delimiter)
    header = parts[0].strip()
    kv_ci: dict[str, str] = {}
    for segment in parts[1:]:
        if "=" not in segment:
            continue
        key, val = segment.split("=", 1)
        k_clean = key.strip()
        if k_clean:
            kv_ci[k_clean.lower()] = val.strip()

    name = kv_ci.get("name", "")
    sum_raw = kv_ci.get("sum", "")
    purpose = kv_ci.get("purpose", "")
    bank_name = kv_ci.get("bankname", "")
    account = kv_ci.get("personalacc", "")
    bic = kv_ci.get("bic", "")
    corresp_acc = kv_ci.get("correspacc", "")
    inn = kv_ci.get("payeeinn", "")
    kpp = kv_ci.get("kpp", "")

    amount = _format_kopecks(sum_raw, "RUB") if sum_raw else ""

    fields: dict[str, str] = {"standard": header}
    if name:
        fields["name"] = name
    if sum_raw:
        fields["sum_kopecks"] = sum_raw
    if amount:
        fields["amount"] = amount
    if purpose:
        fields["purpose"] = purpose
    if bank_name:
        fields["bank_name"] = bank_name
    if account:
        fields["account"] = account
    if bic:
        fields["bic"] = bic
    if corresp_acc:
        fields["corresp_acc"] = corresp_acc
    if inn:
        fields["inn"] = inn
    if kpp:
        fields["kpp"] = kpp

    title = (
        _pick(lang, f"Платёж: {_truncate(name, 48)}", f"Bank Payment: {_truncate(name, 48)}")
        if name
        else _pick(lang, "Банковский платёж (ГОСТ Р 56042)", "Russian Bank Payment (GOST)")
    )

    sub_parts = [p for p in (amount, _truncate(purpose, 56) if purpose else "", bank_name) if p]
    subtitle = " • ".join(sub_parts[:2]) if sub_parts else header

    return ParsedPayload(
        kind="russian_bank",
        raw=raw,
        title=title,
        subtitle=subtitle,
        primary_action="copy_text",
        primary_label=_pick(lang, "Копировать реквизиты", "Copy payment details"),
        fields=fields,
        risk_level="safe",
        risk_reasons=[],
        is_sensitive=False,
    )


def _parse_sbp(raw: str, text: str, lang: str) -> ParsedPayload:
    parsed = urlparse(text)
    host = (parsed.hostname or "").lower()
    query = parse_qs(parsed.query)

    sum_raw = query.get("sum", [""])[0]
    currency = query.get("cur", ["RUB"])[0] or "RUB"
    bank_id = query.get("bank", [""])[0]
    qr_type = query.get("type", [""])[0]
    amount = _format_kopecks(sum_raw, currency) if sum_raw else ""

    fields: dict[str, str] = {"url": text, "host": host}
    if amount:
        fields["amount"] = amount
    if sum_raw:
        fields["sum_kopecks"] = sum_raw
    if currency:
        fields["currency"] = currency
    if bank_id:
        fields["bank_id"] = bank_id
    if qr_type:
        fields["qr_type"] = qr_type

    is_sub = host == "sub.nspk.ru" or host.startswith("sub.")
    title = (
        _pick(lang, "Подписка СБП (НСПК)", "SBP Subscription (NSPK)")
        if is_sub
        else _pick(lang, "Оплата по СБП (НСПК)", "SBP Payment (NSPK)")
    )
    subtitle = f"{amount} • {host}" if amount else host

    risk, reasons = assess_url_risk(text, lang=lang)
    if parsed.scheme.lower() == "http":
        risk = _escalate(risk, "caution")
        reasons.append(
            _pick(
                lang,
                "Ссылка СБП использует HTTP вместо HTTPS",
                "SBP link uses HTTP instead of HTTPS",
            )
        )

    return ParsedPayload(
        kind="sbp",
        raw=raw,
        title=title,
        subtitle=subtitle,
        primary_action="open_sbp",
        primary_label=_pick(lang, "Открыть платёж СБП", "Open SBP payment"),
        fields=fields,
        risk_level=risk,
        risk_reasons=reasons,
        is_sensitive=False,
    )


def _parse_messenger(raw: str, text: str, lang: str, platform: str) -> ParsedPayload:
    parsed = urlparse(text)
    scheme = parsed.scheme.lower()
    query = parse_qs(parsed.query)

    target = ""
    if scheme in ("http", "https"):
        path_clean = parsed.path.strip("/")
        if platform == "Telegram" and path_clean:
            first = path_clean.split("/")[0]
            target = first if first.startswith("+") else f"@{first.lstrip('@')}"
        elif platform == "WhatsApp":
            if path_clean and path_clean.lstrip("+").isdigit():
                target = f"+{path_clean.lstrip('+')}"
            elif "phone" in query:
                raw_phone = query["phone"][0].strip().lstrip("+")
                target = f"+{raw_phone}" if raw_phone.isdigit() else query["phone"][0].strip()
            else:
                target = path_clean
        else:
            target = path_clean
    elif scheme == "tg":
        if "domain" in query:
            target = f"@{query['domain'][0].lstrip('@')}"
        elif "invite" in query:
            target = _pick(lang, "Приглашение", "Invite link")
        else:
            target = parsed.netloc or parsed.path.lstrip("/")
    elif scheme == "whatsapp":
        if "phone" in query and query["phone"][0].strip():
            raw_phone = query["phone"][0].strip().lstrip("+")
            target = f"+{raw_phone}" if raw_phone.isdigit() else query["phone"][0].strip()
        else:
            target = parsed.netloc or parsed.path.lstrip("/")
    else:
        target = parsed.netloc or parsed.path.lstrip("/")

    fields: dict[str, str] = {"platform": platform, "url": text}
    if target:
        fields["target"] = target

    title = f"{platform}: {target}" if target else platform
    subtitle = _truncate(text, 64)

    risk: RiskLevel = "safe"
    reasons: list[str] = []
    if scheme in ("http", "https"):
        risk, reasons = assess_url_risk(text, lang=lang)

    return ParsedPayload(
        kind="messenger",
        raw=raw,
        title=title,
        subtitle=subtitle,
        primary_action="open_messenger",
        primary_label=_pick(lang, f"Открыть в {platform}", f"Open in {platform}"),
        fields=fields,
        risk_level=risk,
        risk_reasons=reasons,
        is_sensitive=False,
    )


def _parse_crypto(raw: str, text: str, lang: str, network: str) -> ParsedPayload:
    parsed = urlparse(text)
    scheme = parsed.scheme.lower()
    query = parse_qs(parsed.query)

    if scheme == "ton" and parsed.netloc.lower() == "transfer":
        address = parsed.path.lstrip("/")
    elif parsed.netloc and not parsed.path.strip("/"):
        address = parsed.netloc
    elif parsed.netloc and parsed.path.strip("/"):
        address = parsed.path.lstrip("/")
    else:
        address = parsed.path.lstrip("/")

    # Handle ethereum:<addr>@<chain_id>
    chain_id = ""
    if "@" in address:
        address, chain_id = address.split("@", 1)

    amount = query.get("amount", query.get("value", [""]))[0]
    memo = query.get("text", query.get("message", query.get("label", [""])))[0]

    fields: dict[str, str] = {"network": network, "address": address}
    if amount:
        fields["amount"] = amount
    if chain_id:
        fields["chain_id"] = chain_id
    if memo:
        fields["memo"] = memo

    short_addr = (
        f"{address[:8]}…{address[-6:]}" if len(address) > 18 else (address or network)
    )
    title = f"{network}: {short_addr}"
    sub_parts = [p for p in (f"{amount}" if amount else "", memo, address if len(address) <= 36 else "") if p]
    subtitle = " • ".join(sub_parts) if sub_parts else _pick(lang, "Криптоадрес", "Crypto address")

    return ParsedPayload(
        kind="crypto",
        raw=raw,
        title=title,
        subtitle=_truncate(subtitle, 64),
        primary_action="copy_text",
        primary_label=_pick(lang, "Копировать адрес", "Copy address"),
        fields=fields,
        risk_level="safe",
        risk_reasons=[],
        is_sensitive=False,
    )


def _parse_vcard(raw: str, text: str, lang: str) -> ParsedPayload:
    fields: dict[str, str] = {"format": "vCard"}
    # Unfold folded vCard lines (CRLF/LF followed by single space or tab)
    unfolded = re.sub(r"\r?\n[ \t]", "", text)
    name = ""
    n_fallback = ""
    phone = ""
    email = ""
    org = ""
    url = ""

    for line in unfolded.splitlines():
        if ":" not in line:
            continue
        prop, val = line.split(":", 1)
        prop_name = prop.split(";", 1)[0].strip().upper()
        val_clean = val.strip()
        if not val_clean:
            continue
        if prop_name == "FN" and not name:
            name = val_clean
        elif prop_name == "N" and not n_fallback:
            parts = [p.strip() for p in val_clean.split(";") if p.strip()]
            # N is Last;First;Middle...
            n_fallback = " ".join(reversed(parts[:2])) if len(parts) >= 2 else (parts[0] if parts else "")
        elif prop_name == "TEL" and not phone:
            phone = val_clean
        elif prop_name == "EMAIL" and not email:
            email = val_clean
        elif prop_name == "ORG" and not org:
            org = val_clean.replace(";", " ").strip()
        elif prop_name == "URL" and not url:
            url = val_clean

    display_name = name or n_fallback
    if display_name:
        fields["name"] = display_name
    if phone:
        fields["phone"] = phone
    if email:
        fields["email"] = email
    if org:
        fields["org"] = org
    if url:
        fields["url"] = url

    title = display_name or _pick(lang, "Контакт (vCard)", "Contact (vCard)")
    sub_parts = [p for p in (phone, email, org) if p]
    subtitle = " • ".join(sub_parts[:2]) if sub_parts else "vCard"

    return ParsedPayload(
        kind="vcard",
        raw=raw,
        title=_truncate(title, 60),
        subtitle=_truncate(subtitle, 64),
        primary_action="copy_text",
        primary_label=_pick(lang, "Копировать контакт", "Copy contact"),
        fields=fields,
        risk_level="safe",
        risk_reasons=[],
        is_sensitive=False,
    )


def _parse_mecard(raw: str, text: str, lang: str) -> ParsedPayload:
    body = text[7:]  # strip "MECARD:"
    tokens = _split_unescaped(body, ";")
    params: dict[str, str] = {}
    for token in tokens:
        if not token:
            continue
        pair = _split_first_unescaped(token, ":")
        if pair is None:
            continue
        key, val = pair
        k = key.strip().upper()
        if k not in params:
            params[k] = _unescape_qr_value(val).strip()

    raw_name = params.get("N", "")
    if "," in raw_name:
        last, first = [p.strip() for p in raw_name.split(",", 1)]
        display_name = f"{first} {last}".strip()
    else:
        display_name = raw_name

    phone = params.get("TEL", "")
    email = params.get("EMAIL", "")
    org = params.get("ORG", "")
    url = params.get("URL", "")

    fields: dict[str, str] = {"format": "MeCard"}
    if display_name:
        fields["name"] = display_name
    if phone:
        fields["phone"] = phone
    if email:
        fields["email"] = email
    if org:
        fields["org"] = org
    if url:
        fields["url"] = url

    title = display_name or _pick(lang, "Контакт (MeCard)", "Contact (MeCard)")
    sub_parts = [p for p in (phone, email, org) if p]
    subtitle = " • ".join(sub_parts[:2]) if sub_parts else "MeCard"

    return ParsedPayload(
        kind="vcard",
        raw=raw,
        title=_truncate(title, 60),
        subtitle=_truncate(subtitle, 64),
        primary_action="copy_text",
        primary_label=_pick(lang, "Копировать контакт", "Copy contact"),
        fields=fields,
        risk_level="safe",
        risk_reasons=[],
        is_sensitive=False,
    )


def _parse_email(raw: str, text: str, lang: str) -> ParsedPayload:
    address = ""
    subject = ""
    body = ""

    lower = text.lower()
    if lower.startswith("mailto:"):
        parsed = urlparse(text)
        address = unquote(parsed.path or "").strip()
        query = parse_qs(parsed.query)
        subject = query.get("subject", [""])[0]
        body = query.get("body", [""])[0]
    elif lower.startswith("matmsg:"):
        content = text[7:]
        tokens = _split_unescaped(content, ";")
        params: dict[str, str] = {}
        for token in tokens:
            if not token:
                continue
            pair = _split_first_unescaped(token, ":")
            if pair is None:
                continue
            key, val = pair
            params[key.strip().upper()] = _unescape_qr_value(val).strip()
        address = params.get("TO", "")
        subject = params.get("SUB", "")
        body = params.get("BODY", "")
    else:
        address = text

    fields: dict[str, str] = {"email": address}
    if subject:
        fields["subject"] = subject
    if body:
        fields["body"] = body

    title = address or _pick(lang, "Электронная почта", "Email")
    subtitle = (
        _truncate(subject, 64)
        if subject
        else _pick(lang, "Электронная почта", "Email address")
    )

    return ParsedPayload(
        kind="email",
        raw=raw,
        title=_truncate(title, 60),
        subtitle=subtitle,
        primary_action="open_mailto",
        primary_label=_pick(lang, "Написать письмо", "Send email"),
        fields=fields,
        risk_level="safe",
        risk_reasons=[],
        is_sensitive=False,
    )


def _parse_phone(raw: str, text: str, lang: str) -> ParsedPayload:
    number = unquote(text[4:]).strip()
    return ParsedPayload(
        kind="phone",
        raw=raw,
        title=number or _pick(lang, "Телефон", "Phone"),
        subtitle=_pick(lang, "Номер телефона", "Phone number"),
        primary_action="call_phone",
        primary_label=_pick(lang, "Позвонить", "Call"),
        fields={"phone": number},
        risk_level="safe",
        risk_reasons=[],
        is_sensitive=False,
    )


def _parse_sms(raw: str, text: str, lang: str) -> ParsedPayload:
    lower = text.lower()
    phone = ""
    body = ""

    if lower.startswith("smsto:"):
        rest = text[6:]
        if ":" in rest:
            phone, body = rest.split(":", 1)
        else:
            phone = rest
    else:
        # sms:+123456?body=... or sms:+123456:hello
        parsed = urlparse(text)
        rest = unquote(parsed.path or "")
        query = parse_qs(parsed.query)
        if "body" in query:
            phone = rest
            body = query["body"][0]
        elif ":" in rest:
            phone, body = rest.split(":", 1)
        else:
            phone = rest

    phone = phone.strip()
    body = body.strip()
    fields: dict[str, str] = {}
    if phone:
        fields["phone"] = phone
    if body:
        fields["body"] = body

    title = f"SMS: {phone}" if phone else "SMS"
    subtitle = _truncate(body, 64) if body else _pick(lang, "SMS-сообщение", "SMS message")

    return ParsedPayload(
        kind="sms",
        raw=raw,
        title=title,
        subtitle=subtitle,
        primary_action="copy_text",
        primary_label=_pick(lang, "Копировать SMS", "Copy SMS"),
        fields=fields,
        risk_level="safe",
        risk_reasons=[],
        is_sensitive=False,
    )


def _parse_geo(raw: str, text: str, lang: str, match: re.Match[str]) -> ParsedPayload:
    lat = match.group(1)
    lon = match.group(2)
    alt = match.group(3) or ""
    query_str = match.group(4) or ""
    query_map = parse_qs(query_str) if query_str else {}
    label_q = query_map.get("q", [""])[0]

    maps_url = f"https://maps.google.com/?q={lat},{lon}"
    fields: dict[str, str] = {"lat": lat, "lon": lon, "maps_url": maps_url}
    if alt:
        fields["alt"] = alt
    if label_q:
        fields["query"] = label_q

    title = _pick(lang, f"Координаты: {lat}, {lon}", f"Location: {lat}, {lon}")
    subtitle = _truncate(label_q, 64) if label_q else f"{lat}, {lon}"

    return ParsedPayload(
        kind="geo",
        raw=raw,
        title=title,
        subtitle=subtitle,
        primary_action="open_map",
        primary_label=_pick(lang, "Открыть на карте", "Open on map"),
        fields=fields,
        risk_level="safe",
        risk_reasons=[],
        is_sensitive=False,
    )


def _parse_url(raw: str, text: str, lang: str) -> ParsedPayload:
    normalized = f"https://{text}" if _WWW_URL_RE.match(text) else text
    risk, reasons = assess_url_risk(normalized, lang=lang)

    try:
        parsed = urlparse(normalized)
        scheme = parsed.scheme.lower()
        host = parsed.hostname or ""
    except ValueError:
        scheme = ""
        host = ""

    fields: dict[str, str] = {"url": normalized}
    if scheme:
        fields["scheme"] = scheme
    if host:
        fields["host"] = host

    if host:
        title = host
    elif scheme in _DANGEROUS_SCHEMES:
        title = _pick(
            lang,
            f"Опасная ссылка ({scheme}:)",
            f"Dangerous link ({scheme}:)",
        )
    else:
        title = _truncate(text, 56)

    subtitle = _truncate(text, 64)

    if risk == "danger":
        primary_label = _pick(lang, "Заблокировано защитой", "Blocked by Security Shield")
    else:
        primary_label = _pick(lang, "Открыть ссылку", "Open link")

    return ParsedPayload(
        kind="url",
        raw=raw,
        title=title,
        subtitle=subtitle,
        primary_action="open_url",
        primary_label=primary_label,
        fields=fields,
        risk_level=risk,
        risk_reasons=reasons,
        is_sensitive=False,
    )


def _parse_text(raw: str, text: str, lang: str) -> ParsedPayload:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        title = _pick(lang, "Пустой QR-код", "Empty QR code")
        subtitle = _pick(lang, "Нет содержимого", "No content")
    else:
        title = _truncate(lines[0], 60)
        if len(lines) > 1:
            subtitle = _truncate(lines[1], 64)
        else:
            subtitle = _pick(
                lang,
                f"Текст • {len(text)} симв.",
                f"Text • {len(text)} chars",
            )

    return ParsedPayload(
        kind="text",
        raw=raw,
        title=title,
        subtitle=subtitle,
        primary_action="copy_text",
        primary_label=_pick(lang, "Копировать текст", "Copy text"),
        fields={"text": text, "length": str(len(text))},
        risk_level="safe",
        risk_reasons=[],
        is_sensitive=False,
    )


# ---------------------------------------------------------------------------
# Public Entry Point
# ---------------------------------------------------------------------------


def parse_payload(raw_text: str, lang: str = "ru") -> ParsedPayload:
    """Classify *raw_text* into a structured, security-assessed ``ParsedPayload``."""
    raw = "" if raw_text is None else str(raw_text)
    text = raw.strip()
    if not text:
        return _parse_text(raw, text, lang)

    upper = text.upper()
    lower = text.lower()

    # 1. Wi-Fi
    if upper.startswith("WIFI:"):
        return _parse_wifi(raw, text, lang)

    # 2. OTP / 2FA (sensitive!)
    if lower.startswith(("otpauth://", "otpauth-migration://")):
        return _parse_otp(raw, text, lang)

    # 3. Russian Bank GOST R 56042 (ST00011 / ST00012 / ST00013)
    bank_match = _RUSSIAN_BANK_RE.match(text)
    if bank_match:
        return _parse_russian_bank(raw, text, lang, bank_match.group(1))

    # 4. vCard / MeCard
    if upper.startswith("BEGIN:VCARD"):
        return _parse_vcard(raw, text, lang)
    if upper.startswith("MECARD:"):
        return _parse_mecard(raw, text, lang)

    # 5. Email (mailto:, MATMSG:, or plain email)
    if lower.startswith(("mailto:", "matmsg:")) or _PLAIN_EMAIL_RE.match(text):
        return _parse_email(raw, text, lang)

    # 6. SMS
    if lower.startswith(("smsto:", "sms:")):
        return _parse_sms(raw, text, lang)

    # 7. Phone
    if lower.startswith("tel:"):
        return _parse_phone(raw, text, lang)

    # 8. Geo coordinates
    geo_match = _GEO_RE.match(text)
    if geo_match:
        try:
            lat_f = float(geo_match.group(1))
            lon_f = float(geo_match.group(2))
            if -90.0 <= lat_f <= 90.0 and -180.0 <= lon_f <= 180.0:
                return _parse_geo(raw, text, lang, geo_match)
        except ValueError:
            pass

    # 9. Scheme-based dispatch: SBP, Messengers, Crypto, URLs
    scheme_match = re.match(r"^([A-Za-z][A-Za-z0-9+.\-]*):", text)
    if scheme_match:
        scheme = scheme_match.group(1).lower()

        if scheme in _MESSENGER_SCHEMES:
            return _parse_messenger(raw, text, lang, _MESSENGER_SCHEMES[scheme])

        if scheme in _CRYPTO_SCHEMES:
            return _parse_crypto(raw, text, lang, _CRYPTO_SCHEMES[scheme])

        if scheme == "sbp":
            return _parse_sbp(raw, text, lang)

        if scheme in ("http", "https"):
            try:
                parsed = urlparse(text)
                host = (parsed.hostname or "").lower()
            except ValueError:
                host = ""

            # SBP: qr.nspk.ru / sub.nspk.ru / *.nspk.ru
            if host in _SBP_HOSTS or host.endswith(".nspk.ru"):
                return _parse_sbp(raw, text, lang)

            # Messengers over HTTPS/HTTP
            if host in _MESSENGER_HOSTS:
                return _parse_messenger(raw, text, lang, _MESSENGER_HOSTS[host])
            # Also handle www.vk.com / www.t.me
            stripped_host = host[4:] if host.startswith("www.") else host
            if stripped_host in _MESSENGER_HOSTS:
                return _parse_messenger(raw, text, lang, _MESSENGER_HOSTS[stripped_host])

            return _parse_url(raw, text, lang)

        if scheme in _DANGEROUS_SCHEMES or scheme in ("ftp", "ftps"):
            return _parse_url(raw, text, lang)

    # 10. Bare www.example.com URL
    if _WWW_URL_RE.match(text):
        return _parse_url(raw, text, lang)

    # 11. Default: plain text
    return _parse_text(raw, text, lang)


__all__ = ["parse_payload", "assess_url_risk"]
