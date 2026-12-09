"""Comprehensive tests for screenqr.core.payload and screenqr.core.actions.

Covers all 13 PayloadKind types, URL security shield edge cases, RU/EN
localization, dry-run OS actions, Wi-Fi XML generation & shell-injection
safety, clipboard fallback chain, and synthesized WAV chimes.
"""

from __future__ import annotations

import io
import sys
import wave
import xml.etree.ElementTree as ET
from unittest import mock

import pytest

from screenqr.contracts import ActionOutcome, ParsedPayload, PayloadKind
from screenqr.core.actions import (
    build_windows_wifi_profile_xml,
    connect_wifi,
    copy_to_clipboard,
    execute_primary_action,
    open_url_safely,
    play_scan_chime,
    synthesize_chime_wav,
)
from screenqr.core.payload import assess_url_risk, parse_payload


# ---------------------------------------------------------------------------
# 1. All 13 PayloadKinds
# ---------------------------------------------------------------------------


class TestAllPayloadKinds:
    def test_sbp_qr_and_sub(self) -> None:
        url = "https://qr.nspk.ru/AD10006K8ABCDEF?type=02&bank=100000000111&sum=250050&cur=RUB&crc=AB12"
        p_ru = parse_payload(url, lang="ru")
        p_en = parse_payload(url, lang="en")

        assert p_ru.kind == "sbp"
        assert p_ru.primary_action == "open_sbp"
        assert p_ru.risk_level == "safe"
        assert p_ru.fields["host"] == "qr.nspk.ru"
        assert p_ru.fields["amount"] == "2 500.50 ₽"
        assert p_ru.fields["bank_id"] == "100000000111"
        assert "СБП" in p_ru.title
        assert "SBP" in p_en.title

        sub = parse_payload("https://sub.nspk.ru/AB123456789?type=01&bank=100000000004", lang="ru")
        assert sub.kind == "sbp"
        assert "Подписка" in sub.title

        # Spoofed lookalike host MUST NOT be classified as SBP
        spoof = parse_payload("https://qr.nspk.ru.evil.com/pay", lang="en")
        assert spoof.kind == "url"
        assert spoof.risk_level in ("caution", "danger")

    def test_russian_bank_gost_r_56042(self) -> None:
        raw = (
            "ST00012|Name=ООО Ромашка|PersonalAcc=40702810100000000001|"
            "BankName=ПАО Сбербанк|BIC=044525225|CorrespAcc=30101810400000000225|"
            "PayeeINN=7701234567|Sum=150075|Purpose=Оплата заказа №42"
        )
        p_ru = parse_payload(raw, lang="ru")
        p_en = parse_payload(raw, lang="en")

        assert p_ru.kind == "russian_bank"
        assert p_ru.primary_action == "copy_text"
        assert p_ru.risk_level == "safe"
        assert p_ru.fields["name"] == "ООО Ромашка"
        assert p_ru.fields["sum_kopecks"] == "150075"
        assert p_ru.fields["amount"] == "1 500.75 ₽"
        assert p_ru.fields["purpose"] == "Оплата заказа №42"
        assert p_ru.fields["bic"] == "044525225"
        assert p_ru.fields["inn"] == "7701234567"
        assert "ООО Ромашка" in p_ru.title
        assert "1 500.75 ₽" in p_ru.subtitle
        assert "Bank Payment" in p_en.title

        # Alternate encoding header ST00011 with custom separator ';'
        alt = parse_payload("ST00011;Name=ИП Иванов;Sum=50000;Purpose=Услуги", lang="ru")
        assert alt.kind == "russian_bank"
        assert alt.fields["name"] == "ИП Иванов"
        assert alt.fields["amount"] == "500.00 ₽"

    def test_wifi_with_escaped_special_chars(self) -> None:
        raw = r"WIFI:T:WPA2;S:Cafe\:Home\;WiFi\\5G;P:p\;a\:ss\\word\"1;H:true;;"
        p_ru = parse_payload(raw, lang="ru")
        p_en = parse_payload(raw, lang="en")

        assert p_ru.kind == "wifi"
        assert p_ru.primary_action == "connect_wifi"
        assert p_ru.fields["ssid"] == r"Cafe:Home;WiFi\5G"
        assert p_ru.fields["password"] == 'p;a:ss\\word"1'
        assert p_ru.fields["security"] == "WPA2"
        assert p_ru.fields["hidden"] == "true"
        assert "Скрытая" in p_ru.subtitle
        assert "Hidden" in p_en.subtitle
        # Password must NOT leak in subtitle
        assert 'p;a:ss\\word"1' not in p_ru.subtitle

        open_net = parse_payload("WIFI:T:nopass;S:GuestFree;;", lang="en")
        assert open_net.kind == "wifi"
        assert open_net.fields["security"] == "nopass"
        assert open_net.fields["password"] == ""
        assert "Open network" in open_net.subtitle

    def test_otp_totp_and_hotp_masked_and_sensitive(self) -> None:
        secret = "JBSWY3DPEHPK3PXP"
        raw = (
            f"otpauth://totp/GitHub:alice%40example.com"
            f"?secret={secret}&issuer=GitHub&algorithm=SHA256&digits=6&period=30"
        )
        p_ru = parse_payload(raw, lang="ru")
        p_en = parse_payload(raw, lang="en")

        assert p_ru.kind == "otp"
        assert p_ru.is_sensitive is True
        assert p_ru.primary_action == "copy_text"
        assert p_ru.fields["type"] == "TOTP"
        assert p_ru.fields["issuer"] == "GitHub"
        assert p_ru.fields["account"] == "alice@example.com"
        assert p_ru.fields["algorithm"] == "SHA256"

        # Secret must NEVER appear unmasked in display fields or parsed secret field
        assert secret not in p_ru.title
        assert secret not in p_ru.subtitle
        assert secret not in p_ru.fields["secret"]
        assert "•" in p_ru.fields["secret"]
        assert "Секрет скрыт" in p_ru.subtitle
        assert "Secret masked" in p_en.subtitle

        hotp = parse_payload("otpauth://hotp/Corp:bob?secret=ABCD1234&counter=7", lang="en")
        assert hotp.kind == "otp"
        assert hotp.is_sensitive is True
        assert hotp.fields["type"] == "HOTP"
        assert hotp.fields["counter"] == "7"
        assert "ABCD1234" not in hotp.fields["secret"]

    @pytest.mark.parametrize(
        ("raw", "expected_platform", "expected_target"),
        [
            ("https://t.me/screenqr_bot", "Telegram", "@screenqr_bot"),
            ("tg://resolve?domain=durov", "Telegram", "@durov"),
            ("https://wa.me/79991234567", "WhatsApp", "+79991234567"),
            ("whatsapp://send?phone=+79991234567", "WhatsApp", "+79991234567"),
            ("https://vk.com/durov", "VK", "durov"),
        ],
    )
    def test_messenger_variants(
        self, raw: str, expected_platform: str, expected_target: str
    ) -> None:
        p = parse_payload(raw, lang="ru")
        assert p.kind == "messenger"
        assert p.primary_action == "open_messenger"
        assert p.fields["platform"] == expected_platform
        assert p.fields["target"] == expected_target
        assert expected_platform in p.title

    @pytest.mark.parametrize(
        ("raw", "expected_network", "expected_addr"),
        [
            (
                "bitcoin:1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa?amount=0.05",
                "Bitcoin",
                "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa",
            ),
            (
                "ethereum:0x742d35Cc6634C0532925a3b844Bc454e4438f44e@1?value=100",
                "Ethereum",
                "0x742d35Cc6634C0532925a3b844Bc454e4438f44e",
            ),
            (
                "ton://transfer/EQCD39VS5jcptHL8vMjEXrzGaRcCVYto7HUn4bpAOg8xqB2N?amount=1000000000&text=Tip",
                "TON",
                "EQCD39VS5jcptHL8vMjEXrzGaRcCVYto7HUn4bpAOg8xqB2N",
            ),
            (
                "tron:TNPeeaaFB7K9cmo4uQpcU32zGK8G1NYqeL?amount=10",
                "TRON",
                "TNPeeaaFB7K9cmo4uQpcU32zGK8G1NYqeL",
            ),
        ],
    )
    def test_crypto_variants(
        self, raw: str, expected_network: str, expected_addr: str
    ) -> None:
        p = parse_payload(raw, lang="en")
        assert p.kind == "crypto"
        assert p.primary_action == "copy_text"
        assert p.fields["network"] == expected_network
        assert p.fields["address"] == expected_addr
        assert expected_network in p.title

    def test_vcard_and_mecard(self) -> None:
        vc = (
            "BEGIN:VCARD\n"
            "VERSION:3.0\n"
            "FN:Иван Петров\n"
            "ORG:ScreenQR Labs\n"
            "TEL;TYPE=CELL:+79990001122\n"
            "EMAIL:ivan@example.org\n"
            "END:VCARD"
        )
        p_vc = parse_payload(vc, lang="ru")
        assert p_vc.kind == "vcard"
        assert p_vc.primary_action == "copy_text"
        assert p_vc.fields["format"] == "vCard"
        assert p_vc.fields["name"] == "Иван Петров"
        assert p_vc.fields["phone"] == "+79990001122"
        assert p_vc.fields["email"] == "ivan@example.org"
        assert p_vc.title == "Иван Петров"

        mc = "MECARD:N:Doe,Jane;TEL:+15551234567;EMAIL:jane@example.com;ORG:Acme;;"
        p_mc = parse_payload(mc, lang="en")
        assert p_mc.kind == "vcard"
        assert p_mc.fields["format"] == "MeCard"
        assert p_mc.fields["name"] == "Jane Doe"
        assert p_mc.fields["phone"] == "+15551234567"
        assert p_mc.fields["email"] == "jane@example.com"

    def test_email_mailto_matmsg_and_plain(self) -> None:
        p1 = parse_payload("mailto:support@screenqr.app?subject=Hello&body=Test", lang="ru")
        assert p1.kind == "email"
        assert p1.primary_action == "open_mailto"
        assert p1.fields["email"] == "support@screenqr.app"
        assert p1.fields["subject"] == "Hello"
        assert p1.fields["body"] == "Test"

        p2 = parse_payload("MATMSG:TO:sales@example.com;SUB:Order #7;BODY:Hi!;;", lang="en")
        assert p2.kind == "email"
        assert p2.fields["email"] == "sales@example.com"
        assert p2.fields["subject"] == "Order #7"

        p3 = parse_payload("alice.smith@example.org", lang="en")
        assert p3.kind == "email"
        assert p3.fields["email"] == "alice.smith@example.org"

    def test_phone(self) -> None:
        p_ru = parse_payload("tel:+79998887766", lang="ru")
        p_en = parse_payload("tel:+79998887766", lang="en")
        assert p_ru.kind == "phone"
        assert p_ru.primary_action == "call_phone"
        assert p_ru.fields["phone"] == "+79998887766"
        assert p_ru.primary_label == "Позвонить"
        assert p_en.primary_label == "Call"

    def test_sms_variants(self) -> None:
        p1 = parse_payload("SMSTO:+79991112233:Привет мир", lang="ru")
        assert p1.kind == "sms"
        assert p1.primary_action == "copy_text"
        assert p1.fields["phone"] == "+79991112233"
        assert p1.fields["body"] == "Привет мир"

        p2 = parse_payload("sms:+15550009999?body=Confirm+code", lang="en")
        assert p2.kind == "sms"
        assert p2.fields["phone"] == "+15550009999"
        assert p2.fields["body"] == "Confirm code"

    def test_geo(self) -> None:
        p_ru = parse_payload("geo:55.7558,37.6173?q=Moscow", lang="ru")
        p_en = parse_payload("geo:55.7558,37.6173", lang="en")
        assert p_ru.kind == "geo"
        assert p_ru.primary_action == "open_map"
        assert p_ru.fields["lat"] == "55.7558"
        assert p_ru.fields["lon"] == "37.6173"
        assert "maps.google.com" in p_ru.fields["maps_url"]
        assert "Координаты" in p_ru.title
        assert "Location" in p_en.title

    def test_url_safe(self) -> None:
        p_ru = parse_payload("https://docs.python.org/3/", lang="ru")
        p_en = parse_payload("https://docs.python.org/3/", lang="en")
        assert p_ru.kind == "url"
        assert p_ru.primary_action == "open_url"
        assert p_ru.risk_level == "safe"
        assert p_ru.risk_reasons == []
        assert p_ru.fields["host"] == "docs.python.org"
        assert p_ru.primary_label == "Открыть ссылку"
        assert p_en.primary_label == "Open link"

    def test_plain_text_and_empty(self) -> None:
        p_ru = parse_payload("Просто заметка\nВторая строка", lang="ru")
        assert p_ru.kind == "text"
        assert p_ru.primary_action == "copy_text"
        assert p_ru.title == "Просто заметка"
        assert p_ru.subtitle == "Вторая строка"

        p_empty = parse_payload("   ", lang="en")
        assert p_empty.kind == "text"
        assert "Empty" in p_empty.title

    def test_all_13_contract_kinds_covered(self) -> None:
        samples: dict[PayloadKind, str] = {
            "url": "https://example.com",
            "wifi": "WIFI:T:WPA;S:Home;P:secret123;;",
            "sbp": "https://qr.nspk.ru/AD1000001?type=01",
            "russian_bank": "ST00012|Name=Тест|Sum=10000",
            "otp": "otpauth://totp/App:user?secret=JBSWY3DPEHPK3PXP",
            "vcard": "BEGIN:VCARD\nFN:Test\nEND:VCARD",
            "email": "mailto:a@b.co",
            "phone": "tel:+79990000000",
            "sms": "SMSTO:+79990000000:hi",
            "geo": "geo:55.75,37.61",
            "messenger": "https://t.me/testuser",
            "crypto": "bitcoin:1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa",
            "text": "hello world",
        }
        seen: set[str] = set()
        for expected_kind, raw in samples.items():
            parsed = parse_payload(raw, lang="ru")
            assert parsed.kind == expected_kind, f"Expected {expected_kind} for {raw!r}"
            seen.add(parsed.kind)
        assert len(seen) == 13


# ---------------------------------------------------------------------------
# 2. Security Shield Edge Cases (RU & EN)
# ---------------------------------------------------------------------------


class TestSecurityShield:
    @pytest.mark.parametrize(
        "dangerous_url",
        [
            "javascript:alert(document.cookie)",
            "JAVASCRIPT:void(0)",
            "data:text/html,<script>alert(1)</script>",
            "file:///C:/Windows/System32/calc.exe",
            "vbscript:MsgBox(1)",
        ],
    )
    def test_dangerous_schemes(self, dangerous_url: str) -> None:
        risk_ru, reasons_ru = assess_url_risk(dangerous_url, lang="ru")
        risk_en, reasons_en = assess_url_risk(dangerous_url, lang="en")
        assert risk_ru == "danger"
        assert risk_en == "danger"
        assert reasons_ru and reasons_en
        assert reasons_ru[0] != reasons_en[0]

        payload = parse_payload(dangerous_url, lang="ru")
        assert payload.kind == "url"
        assert payload.risk_level == "danger"
        assert "Заблокировано" in payload.primary_label

    def test_punycode_homograph(self) -> None:
        url = "https://xn--80ak6aa92e.com/signin"
        risk_ru, reasons_ru = assess_url_risk(url, lang="ru")
        risk_en, reasons_en = assess_url_risk(url, lang="en")
        assert risk_ru in ("caution", "danger")
        assert risk_en == risk_ru
        assert any("Punycode" in r for r in reasons_ru)
        assert any("Punycode" in r for r in reasons_en)

    @pytest.mark.parametrize(
        "ip_url",
        [
            "https://185.12.34.56/portal",
            "http://192.168.1.10:8080/page",
            "https://[2001:db8::1]/test",
            "http://2130706433/",
        ],
    )
    def test_raw_ip_flagged(self, ip_url: str) -> None:
        risk_ru, reasons_ru = assess_url_risk(ip_url, lang="ru")
        risk_en, reasons_en = assess_url_risk(ip_url, lang="en")
        assert risk_ru in ("caution", "danger")
        assert any("IP" in r for r in reasons_ru)
        assert any("IP" in r for r in reasons_en)

    @pytest.mark.parametrize(
        "exe_url",
        [
            "https://cdn.example.com/files/update.exe",
            "https://cdn.example.com/script.bat",
            "https://cdn.example.com/screensaver.scr",
            "https://cdn.example.com/setup.msi",
            "https://cdn.example.com/app.apk",
            "https://cdn.example.com/download?file=payload.exe",
        ],
    )
    def test_executable_downloads_flagged_danger(self, exe_url: str) -> None:
        risk_ru, reasons_ru = assess_url_risk(exe_url, lang="ru")
        risk_en, reasons_en = assess_url_risk(exe_url, lang="en")
        assert risk_ru == "danger"
        assert risk_en == "danger"
        assert reasons_ru and reasons_en

    def test_non_tls_http_with_auth_keywords(self) -> None:
        risk_ru, reasons_ru = assess_url_risk("http://evil-portal.com/login?next=/bank", lang="ru")
        risk_en, reasons_en = assess_url_risk("http://evil-portal.com/login?next=/bank", lang="en")
        assert risk_ru in ("caution", "danger")
        assert risk_en == risk_ru
        assert any("HTTP" in r for r in reasons_ru)
        assert any("HTTP" in r for r in reasons_en)

        # Benign plain HTTP blog without auth keywords remains safe
        benign_risk, benign_reasons = assess_url_risk("http://example.com/display/article", lang="en")
        assert benign_risk == "safe"
        assert benign_reasons == []

    def test_embedded_credentials_at_spoofing(self) -> None:
        risk, reasons = assess_url_risk("https://sberbank.ru@evil.example/steal", lang="en")
        assert risk == "danger"
        assert any("@" in r for r in reasons)

    def test_url_shortener_caution(self) -> None:
        risk, reasons = assess_url_risk("https://bit.ly/3xyzABC", lang="ru")
        assert risk == "caution"
        assert any("bit.ly" in r for r in reasons)


# ---------------------------------------------------------------------------
# 3. OS Actions, Dry-Run, Wi-Fi XML, Clipboard & Audio Chime
# ---------------------------------------------------------------------------


class TestActions:
    def test_open_url_safely_blocks_danger_and_allows_safe_dry_run(self) -> None:
        # Safe URL dry-run
        ok = open_url_safely("https://example.com/docs", dry_run=True)
        assert ok.ok is True
        assert "[dry-run]" in ok.message

        # Dangerous scheme ALWAYS blocked even with allow_unsafe=True
        js_blocked = open_url_safely("javascript:alert(1)", allow_unsafe=True, dry_run=True)
        assert js_blocked.ok is False

        file_blocked = open_url_safely("file:///C:/Windows/win.ini", allow_unsafe=True, dry_run=True)
        assert file_blocked.ok is False

        data_blocked = open_url_safely("data:text/html,hi", allow_unsafe=True, dry_run=True)
        assert data_blocked.ok is False

        # Control-char injection blocked
        ctrl_blocked = open_url_safely("https://example.com/\r\ncalc.exe", dry_run=True)
        assert ctrl_blocked.ok is False

        # Executable URL blocked by default, allowed when allow_unsafe=True
        exe_blocked = open_url_safely("https://example.com/app.exe", allow_unsafe=False, dry_run=True)
        assert exe_blocked.ok is False
        exe_override = open_url_safely("https://example.com/app.exe", allow_unsafe=True, dry_run=True)
        assert exe_override.ok is True

    def test_connect_wifi_dry_run_and_validation(self) -> None:
        res = connect_wifi("Office_5G", "S3cur3&Pass<1>", security="WPA2", hidden=True, dry_run=True)
        assert res.ok is True
        assert res.action == "connect_wifi"
        assert "[dry-run]" in res.message

        # Reject empty SSID, control-character injection, and >32-byte SSID
        assert connect_wifi("", "pass", dry_run=True).ok is False
        assert connect_wifi("Evil\nSSID", "pass", dry_run=True).ok is False
        assert connect_wifi("ValidSSID", "pass\r\n& calc", dry_run=True).ok is False
        assert connect_wifi("A" * 33, "pass", dry_run=True).ok is False

    def test_windows_wifi_profile_xml_is_valid_and_escaped(self) -> None:
        ssid = 'Cafe & <"5G">'
        password = 'p&s<w>o"r\'d'
        xml_str = build_windows_wifi_profile_xml(ssid, password, security="WPA2", hidden=True)

        root = ET.fromstring(xml_str)
        ns = {"w": "http://www.microsoft.com/networking/WLAN/profile/v1"}
        assert root.findtext("w:name", namespaces=ns) == ssid
        assert root.findtext("w:SSIDConfig/w:SSID/w:name", namespaces=ns) == ssid
        assert root.findtext("w:SSIDConfig/w:SSID/w:hex", namespaces=ns) == ssid.encode("utf-8").hex().upper()
        assert root.findtext("w:SSIDConfig/w:nonBroadcast", namespaces=ns) == "true"
        assert root.findtext("w:MSM/w:security/w:sharedKey/w:keyMaterial", namespaces=ns) == password

        # Open network XML has no sharedKey
        open_xml = build_windows_wifi_profile_xml("PublicWiFi", "", security="nopass", hidden=False)
        open_root = ET.fromstring(open_xml)
        assert open_root.find("w:MSM/w:security/w:sharedKey", namespaces=ns) is None
        assert open_root.findtext("w:MSM/w:security/w:authEncryption/w:authentication", namespaces=ns) == "open"

    def test_connect_wifi_linux_and_macos_subprocess_args_no_shell(self) -> None:
        fake_proc = mock.Mock(returncode=0, stdout="ok", stderr="")
        with mock.patch("screenqr.core.actions.sys.platform", "linux"), \
             mock.patch("screenqr.core.actions.shutil.which", return_value="/usr/bin/nmcli"), \
             mock.patch("screenqr.core.actions.subprocess.run", return_value=fake_proc) as mock_run:
            res = connect_wifi("Cafe; rm -rf /", "pw$(id)", security="WPA", hidden=True, dry_run=False)
            assert res.ok is True
            args, kwargs = mock_run.call_args
            assert kwargs.get("shell", False) is False
            assert args[0] == [
                "nmcli",
                "dev",
                "wifi",
                "connect",
                "Cafe; rm -rf /",
                "password",
                "pw$(id)",
                "hidden",
                "yes",
            ]

        with mock.patch("screenqr.core.actions.sys.platform", "darwin"), \
             mock.patch("screenqr.core.actions._detect_macos_wifi_device", return_value="en0"), \
             mock.patch("screenqr.core.actions.subprocess.run", return_value=fake_proc) as mock_run:
            res = connect_wifi("MacNet", "pass123", security="WPA", dry_run=False)
            assert res.ok is True
            args, kwargs = mock_run.call_args
            assert kwargs.get("shell", False) is False
            assert args[0] == ["networksetup", "-setairportnetwork", "en0", "MacNet", "pass123"]

    def test_execute_primary_action_dry_run_all_paths(self) -> None:
        cases = [
            ("https://example.com", "open_url", True),
            ("javascript:alert(1)", "open_url", False),
            ("https://evil.com/virus.exe", "open_url", False),
            ("https://qr.nspk.ru/AD10001?type=01", "open_sbp", True),
            ("https://t.me/screenqr", "open_messenger", True),
            ("WIFI:T:WPA;S:MyNet;P:secret123;;", "connect_wifi", True),
            ("mailto:hi@example.com?subject=Hi", "open_mailto", True),
            ("MATMSG:TO:hi@example.com;SUB:Hi;BODY:Body;;", "open_mailto", True),
            ("tel:+79991234567", "call_phone", True),
            ("geo:55.7558,37.6173", "open_map", True),
            ("ST00012|Name=Тест|Sum=1000", "copy_text", True),
            ("otpauth://totp/App:user?secret=JBSWY3DPEHPK3PXP", "copy_text", True),
            ("bitcoin:1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa", "copy_text", True),
            ("Plain text payload", "copy_text", True),
        ]
        for raw, expected_action, expected_ok in cases:
            payload = parse_payload(raw, lang="ru")
            outcome = execute_primary_action(payload, lang="ru", dry_run=True)
            assert isinstance(outcome, ActionOutcome)
            assert outcome.action == expected_action
            assert outcome.ok is expected_ok, f"Failed for {raw!r}: {outcome}"

        # English localization check
        en_out = execute_primary_action(parse_payload("hello", lang="en"), lang="en", dry_run=True)
        assert en_out.ok is True
        assert en_out.copied is True
        assert "clipboard" in en_out.message.lower()

    def test_copy_to_clipboard_mocked_and_fallback(self) -> None:
        with mock.patch("pyperclip.copy") as mock_copy:
            res = copy_to_clipboard("ScreenQR 123")
            assert res.ok is True
            assert res.copied is True
            mock_copy.assert_called_once_with("ScreenQR 123")

        # Fallback path when pyperclip raises
        with mock.patch("pyperclip.copy", side_effect=RuntimeError("no pyperclip")), \
             mock.patch("screenqr.core.actions._copy_win32_ctypes", return_value=False), \
             mock.patch("screenqr.core.actions._copy_posix_cli", return_value=False), \
             mock.patch("screenqr.core.actions._copy_tkinter", return_value=True) as mock_tk:
            res = copy_to_clipboard("Fallback text")
            assert res.ok is True
            assert res.copied is True
            mock_tk.assert_called_once_with("Fallback text")

    def test_synthesize_chime_wav_and_play_silent_safe(self) -> None:
        wav_found = synthesize_chime_wav("found")
        wav_empty = synthesize_chime_wav("empty")
        wav_error = synthesize_chime_wav("error")

        assert wav_found != wav_empty
        assert wav_found != wav_error

        for wav_data in (wav_found, wav_empty, wav_error):
            assert wav_data[:4] == b"RIFF"
            assert wav_data[8:12] == b"WAVE"
            with wave.open(io.BytesIO(wav_data), "rb") as wf:
                assert wf.getnchannels() == 1
                assert wf.getsampwidth() == 2
                assert wf.getframerate() == 44100
                assert wf.getnframes() > 2000

        # Ensure play_scan_chime never raises even if winsound/players fail
        if sys.platform == "win32":
            with mock.patch("winsound.PlaySound") as mock_play:
                play_scan_chime("found")
                mock_play.assert_called_once()
            with mock.patch("winsound.PlaySound", side_effect=RuntimeError("no audio device")):
                play_scan_chime("error")  # Must not raise
        else:
            with mock.patch("screenqr.core.actions.shutil.which", return_value=None):
                play_scan_chime("found")
