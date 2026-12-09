"""OS actions and synthesized crystal audio feedback for ScreenQR.

Provides safe clipboard copying (pyperclip + Win32/pbcopy/wl-copy/xclip/tkinter
fallbacks), guarded URL launching, injection-free cross-OS Wi-Fi connection
(Windows ``netsh wlan`` XML, macOS ``networksetup``, Linux ``nmcli``), primary
payload action dispatch with ``dry_run`` support, and in-memory PCM WAV scan
chimes.
"""

from __future__ import annotations

import ctypes
import functools
import io
import math
import shutil
import struct
import subprocess
import sys
import tempfile
import wave
import webbrowser
from pathlib import Path
from typing import Final, Literal
from urllib.parse import quote, urlencode, urlparse
from xml.sax.saxutils import escape as xml_escape

from screenqr.contracts import ActionOutcome, ParsedPayload
from screenqr.core.payload import assess_url_risk

_SAFE_EXTERNAL_SCHEMES: Final[frozenset[str]] = frozenset(
    {"http", "https", "mailto", "tel", "tg", "whatsapp", "viber", "signal", "sbp"}
)

_CONTROL_CHARS: Final[tuple[str, ...]] = ("\x00", "\r", "\n")

_CHIME_SAMPLE_RATE: Final[int] = 44100


# ---------------------------------------------------------------------------
# Localization helper
# ---------------------------------------------------------------------------


def _pick(lang: str, ru: str, en: str) -> str:
    return en if str(lang).lower().startswith("en") else ru


def _has_control_chars(value: str) -> bool:
    return any(ch in value for ch in _CONTROL_CHARS)


def _subprocess_creation_flags() -> int:
    if sys.platform == "win32":
        return getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    return 0


# ---------------------------------------------------------------------------
# Clipboard (pyperclip + native OS + tkinter fallbacks)
# ---------------------------------------------------------------------------


def _copy_win32_ctypes(text: str) -> bool:
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002

    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_bool
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = ctypes.c_bool
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = ctypes.c_bool

    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = ctypes.c_bool
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p

    encoded = text.encode("utf-16-le") + b"\x00\x00"
    if not user32.OpenClipboard(None):
        return False
    hglobal = None
    try:
        user32.EmptyClipboard()
        hglobal = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
        if not hglobal:
            return False
        ptr = kernel32.GlobalLock(hglobal)
        if not ptr:
            kernel32.GlobalFree(hglobal)
            return False
        try:
            ctypes.memmove(ptr, encoded, len(encoded))
        finally:
            kernel32.GlobalUnlock(hglobal)
        if not user32.SetClipboardData(CF_UNICODETEXT, hglobal):
            kernel32.GlobalFree(hglobal)
            return False
        hglobal = None  # Ownership transferred to Windows clipboard
        return True
    finally:
        user32.CloseClipboard()


def _copy_posix_cli(text: str) -> bool:
    candidates: list[list[str]] = []
    if sys.platform == "darwin":
        candidates.append(["pbcopy"])
    else:
        candidates.extend(
            [
                ["wl-copy"],
                ["xclip", "-selection", "clipboard"],
                ["xsel", "--clipboard", "--input"],
            ]
        )

    raw_bytes = text.encode("utf-8")
    for cmd in candidates:
        if not shutil.which(cmd[0]):
            continue
        try:
            proc = subprocess.run(
                cmd,
                input=raw_bytes,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3,
                check=False,
            )
            if proc.returncode == 0:
                return True
        except Exception:
            continue
    return False


def _copy_tkinter(text: str) -> bool:
    try:
        import tkinter as tk

        root = tk.Tk()
        try:
            root.withdraw()
            root.clipboard_clear()
            root.clipboard_append(text)
            root.update()
            return True
        finally:
            root.destroy()
    except Exception:
        return False


def copy_to_clipboard(text: str) -> ActionOutcome:
    """Copy *text* to the system clipboard with resilient cross-OS fallbacks."""
    payload_text = "" if text is None else str(text)

    # 1. Primary: pyperclip
    try:
        import pyperclip

        pyperclip.copy(payload_text)
        return ActionOutcome(
            ok=True,
            action="copy_text",
            message="Copied to clipboard (pyperclip)",
            copied=True,
        )
    except Exception:
        pass

    # 2. Native OS backend
    if sys.platform == "win32":
        try:
            if _copy_win32_ctypes(payload_text):
                return ActionOutcome(
                    ok=True,
                    action="copy_text",
                    message="Copied to clipboard (win32)",
                    copied=True,
                )
        except Exception:
            pass
    else:
        if _copy_posix_cli(payload_text):
            return ActionOutcome(
                ok=True,
                action="copy_text",
                message="Copied to clipboard (cli)",
                copied=True,
            )

    # 3. Tkinter fallback
    if _copy_tkinter(payload_text):
        return ActionOutcome(
            ok=True,
            action="copy_text",
            message="Copied to clipboard (tkinter)",
            copied=True,
        )

    return ActionOutcome(
        ok=False,
        action="copy_text",
        message="Failed to copy text to clipboard: no available backend",
        copied=False,
    )


# ---------------------------------------------------------------------------
# Safe URL Opening
# ---------------------------------------------------------------------------


def open_url_safely(
    url: str,
    allow_unsafe: bool = False,
    dry_run: bool = False,
) -> ActionOutcome:
    """Open *url* in the default handler after enforcing scheme & risk checks.

    Dangerous non-network schemes (``javascript:``, ``data:``, ``file://``,
    ``vbscript:``, etc.) and control characters are unconditionally blocked.
    HTTP(S) URLs flagged as ``danger`` by ``assess_url_risk`` are blocked unless
    ``allow_unsafe=True``.
    """
    target = (url or "").strip()
    if not target:
        return ActionOutcome(ok=False, action="open_url", message="Empty URL", copied=False)

    if _has_control_chars(target):
        return ActionOutcome(
            ok=False,
            action="open_url",
            message="Blocked URL containing control characters",
            copied=False,
        )

    if target.lower().startswith("www."):
        target = f"https://{target}"

    try:
        parsed = urlparse(target)
    except ValueError as exc:
        return ActionOutcome(
            ok=False,
            action="open_url",
            message=f"Malformed URL: {exc}",
            copied=False,
        )

    scheme = (parsed.scheme or "").lower()
    if scheme not in _SAFE_EXTERNAL_SCHEMES:
        return ActionOutcome(
            ok=False,
            action="open_url",
            message=f"Blocked unsafe URL scheme '{scheme or 'none'}'",
            copied=False,
        )

    if scheme in ("http", "https"):
        risk, reasons = assess_url_risk(target, lang="en")
        if risk == "danger" and not allow_unsafe:
            reason_summary = "; ".join(reasons) if reasons else "High-risk URL"
            return ActionOutcome(
                ok=False,
                action="open_url",
                message=f"Blocked by Security Shield: {reason_summary}",
                copied=False,
            )

    if dry_run:
        return ActionOutcome(
            ok=True,
            action="open_url",
            message=f"[dry-run] Would open {target}",
            copied=False,
        )

    try:
        opened = webbrowser.open(target, new=2)
        if not opened:
            return ActionOutcome(
                ok=False,
                action="open_url",
                message=f"OS browser/handler declined to open {target}",
                copied=False,
            )
        return ActionOutcome(
            ok=True,
            action="open_url",
            message=f"Opened {target}",
            copied=False,
        )
    except Exception as exc:
        return ActionOutcome(
            ok=False,
            action="open_url",
            message=f"Failed to open URL: {exc}",
            copied=False,
        )


# ---------------------------------------------------------------------------
# Cross-OS Wi-Fi Connection (zero shell injection)
# ---------------------------------------------------------------------------


def _normalize_wifi_security(security: str, password: str) -> str:
    sec = (security or "").strip().upper()
    if not sec:
        return "WPA" if password else "NOPASS"
    if sec in ("NOPASS", "NONE", "OPEN"):
        return "NOPASS"
    if "WPA3" in sec:
        return "WPA3"
    if "WEP" in sec:
        return "WEP"
    return "WPA"


def build_windows_wifi_profile_xml(
    ssid: str,
    password: str,
    security: str = "WPA",
    hidden: bool = False,
) -> str:
    """Render a valid Windows WLANProfile XML document with XML escaping."""
    sec = _normalize_wifi_security(security, password)
    ssid_xml = xml_escape(ssid)
    ssid_hex = ssid.encode("utf-8").hex().upper()
    non_broadcast = "true" if hidden else "false"

    if sec == "NOPASS":
        auth = "open"
        encryption = "none"
        shared_key_block = ""
    elif sec == "WEP":
        auth = "open"
        encryption = "WEP"
        shared_key_block = (
            "            <sharedKey>\n"
            "                <keyType>networkKey</keyType>\n"
            "                <protected>false</protected>\n"
            f"                <keyMaterial>{xml_escape(password)}</keyMaterial>\n"
            "            </sharedKey>\n"
        )
    elif sec == "WPA3":
        auth = "WPA3SAE"
        encryption = "AES"
        shared_key_block = (
            "            <sharedKey>\n"
            "                <keyType>passPhrase</keyType>\n"
            "                <protected>false</protected>\n"
            f"                <keyMaterial>{xml_escape(password)}</keyMaterial>\n"
            "            </sharedKey>\n"
        )
    else:
        auth = "WPA2PSK"
        encryption = "AES"
        shared_key_block = (
            "            <sharedKey>\n"
            "                <keyType>passPhrase</keyType>\n"
            "                <protected>false</protected>\n"
            f"                <keyMaterial>{xml_escape(password)}</keyMaterial>\n"
            "            </sharedKey>\n"
        )

    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">\n'
        f"    <name>{ssid_xml}</name>\n"
        "    <SSIDConfig>\n"
        "        <SSID>\n"
        f"            <hex>{ssid_hex}</hex>\n"
        f"            <name>{ssid_xml}</name>\n"
        "        </SSID>\n"
        f"        <nonBroadcast>{non_broadcast}</nonBroadcast>\n"
        "    </SSIDConfig>\n"
        "    <connectionType>ESS</connectionType>\n"
        "    <connectionMode>auto</connectionMode>\n"
        "    <MSM>\n"
        "        <security>\n"
        "            <authEncryption>\n"
        f"                <authentication>{auth}</authentication>\n"
        f"                <encryption>{encryption}</encryption>\n"
        "                <useOneX>false</useOneX>\n"
        "            </authEncryption>\n"
        f"{shared_key_block}"
        "        </security>\n"
        "    </MSM>\n"
        "</WLANProfile>\n"
    )


def _detect_macos_wifi_device() -> str:
    try:
        res = subprocess.run(
            ["networksetup", "-listallhardwareports"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        lines = res.stdout.splitlines()
        for idx, line in enumerate(lines):
            if "wi-fi" in line.lower() or "airport" in line.lower():
                for sub in lines[idx + 1 : idx + 4]:
                    if sub.strip().lower().startswith("device:"):
                        return sub.split(":", 1)[1].strip()
    except Exception:
        pass
    return "en0"


def connect_wifi(
    ssid: str,
    password: str,
    security: str = "WPA",
    hidden: bool = False,
    dry_run: bool = False,
) -> ActionOutcome:
    """Connect to a Wi-Fi network using safe, argument-list OS commands."""
    clean_ssid = "" if ssid is None else str(ssid)
    clean_password = "" if password is None else str(password)

    if not clean_ssid.strip():
        return ActionOutcome(
            ok=False,
            action="connect_wifi",
            message="Wi-Fi SSID cannot be empty",
            copied=False,
        )

    if _has_control_chars(clean_ssid) or _has_control_chars(clean_password):
        return ActionOutcome(
            ok=False,
            action="connect_wifi",
            message="Wi-Fi SSID or password contains invalid control characters",
            copied=False,
        )

    if len(clean_ssid.encode("utf-8")) > 32:
        return ActionOutcome(
            ok=False,
            action="connect_wifi",
            message="Wi-Fi SSID exceeds 32 UTF-8 bytes",
            copied=False,
        )

    sec = _normalize_wifi_security(security, clean_password)

    # Always validate XML rendering on Windows (and in dry_run)
    if sys.platform == "win32":
        profile_xml = build_windows_wifi_profile_xml(
            clean_ssid, clean_password, security=sec, hidden=hidden
        )
        if dry_run:
            return ActionOutcome(
                ok=True,
                action="connect_wifi",
                message=f"[dry-run] Would connect to Wi-Fi '{clean_ssid}' ({sec}) via netsh wlan ({len(profile_xml)} B XML)",
                copied=False,
            )

        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                suffix=".xml",
                prefix="screenqr_wifi_",
                encoding="utf-8",
                delete=False,
            ) as fh:
                fh.write(profile_xml)
                tmp_path = Path(fh.name)

            flags = _subprocess_creation_flags()
            add_res = subprocess.run(
                ["netsh", "wlan", "add", "profile", f"filename={tmp_path}", "user=current"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
                creationflags=flags,
            )
            if add_res.returncode != 0:
                err = (add_res.stderr or add_res.stdout or "netsh add profile failed").strip()
                return ActionOutcome(
                    ok=False,
                    action="connect_wifi",
                    message=f"Failed to register Wi-Fi profile: {err}",
                    copied=False,
                )

            conn_res = subprocess.run(
                ["netsh", "wlan", "connect", f"name={clean_ssid}", f"ssid={clean_ssid}"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
                creationflags=flags,
            )
            if conn_res.returncode != 0:
                err = (conn_res.stderr or conn_res.stdout or "netsh connect failed").strip()
                return ActionOutcome(
                    ok=False,
                    action="connect_wifi",
                    message=f"Failed to connect to Wi-Fi '{clean_ssid}': {err}",
                    copied=False,
                )

            return ActionOutcome(
                ok=True,
                action="connect_wifi",
                message=f"Connecting to Wi-Fi '{clean_ssid}'",
                copied=False,
            )
        except Exception as exc:
            return ActionOutcome(
                ok=False,
                action="connect_wifi",
                message=f"Windows Wi-Fi connection error: {exc}",
                copied=False,
            )
        finally:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass

    if sys.platform == "darwin":
        if dry_run:
            return ActionOutcome(
                ok=True,
                action="connect_wifi",
                message=f"[dry-run] Would connect to Wi-Fi '{clean_ssid}' ({sec}) via networksetup",
                copied=False,
            )
        device = _detect_macos_wifi_device()
        cmd = ["networksetup", "-setairportnetwork", device, clean_ssid]
        if sec != "NOPASS" and clean_password:
            cmd.append(clean_password)
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=20, check=False)
            if res.returncode != 0:
                err = (res.stderr or res.stdout or "networksetup failed").strip()
                return ActionOutcome(
                    ok=False,
                    action="connect_wifi",
                    message=f"macOS Wi-Fi error: {err}",
                    copied=False,
                )
            return ActionOutcome(
                ok=True,
                action="connect_wifi",
                message=f"Connected to Wi-Fi '{clean_ssid}'",
                copied=False,
            )
        except Exception as exc:
            return ActionOutcome(
                ok=False,
                action="connect_wifi",
                message=f"macOS Wi-Fi connection error: {exc}",
                copied=False,
            )

    # Linux / POSIX (NetworkManager nmcli)
    if dry_run:
        return ActionOutcome(
            ok=True,
            action="connect_wifi",
            message=f"[dry-run] Would connect to Wi-Fi '{clean_ssid}' ({sec}) via nmcli",
            copied=False,
        )

    if not shutil.which("nmcli"):
        return ActionOutcome(
            ok=False,
            action="connect_wifi",
            message="nmcli is not installed; copy Wi-Fi password manually",
            copied=False,
        )

    cmd = ["nmcli", "dev", "wifi", "connect", clean_ssid]
    if sec != "NOPASS" and clean_password:
        cmd.extend(["password", clean_password])
    if hidden:
        cmd.extend(["hidden", "yes"])
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=20, check=False)
        if res.returncode != 0:
            err = (res.stderr or res.stdout or "nmcli failed").strip()
            return ActionOutcome(
                ok=False,
                action="connect_wifi",
                message=f"Linux Wi-Fi error: {err}",
                copied=False,
            )
        return ActionOutcome(
            ok=True,
            action="connect_wifi",
            message=f"Connected to Wi-Fi '{clean_ssid}'",
            copied=False,
        )
    except Exception as exc:
        return ActionOutcome(
            ok=False,
            action="connect_wifi",
            message=f"Linux Wi-Fi connection error: {exc}",
            copied=False,
        )


# ---------------------------------------------------------------------------
# Primary Action Dispatcher
# ---------------------------------------------------------------------------


def _build_mailto_uri(payload: ParsedPayload) -> str:
    raw = payload.raw.strip()
    if raw.lower().startswith("mailto:"):
        return raw
    email = payload.fields.get("email", "").strip()
    params: dict[str, str] = {}
    if payload.fields.get("subject"):
        params["subject"] = payload.fields["subject"]
    if payload.fields.get("body"):
        params["body"] = payload.fields["body"]
    uri = f"mailto:{quote(email, safe='@.+_-')}"
    if params:
        uri = f"{uri}?{urlencode(params)}"
    return uri


def execute_primary_action(
    payload: ParsedPayload,
    lang: str = "ru",
    dry_run: bool = False,
) -> ActionOutcome:
    """Execute the recommended primary action for a ``ParsedPayload``."""
    action = payload.primary_action

    if action == "open_url":
        target = payload.fields.get("url") or payload.raw
        outcome = open_url_safely(target, allow_unsafe=False, dry_run=dry_run)
        if not outcome.ok:
            return ActionOutcome(
                ok=False,
                action="open_url",
                message=_pick(
                    lang,
                    f"Открытие заблокировано: {outcome.message}",
                    outcome.message,
                ),
                copied=False,
            )
        return ActionOutcome(
            ok=True,
            action="open_url",
            message=_pick(lang, f"Открыто: {target}", outcome.message),
            copied=False,
        )

    if action == "open_sbp":
        target = payload.fields.get("url") or payload.raw
        outcome = open_url_safely(target, allow_unsafe=False, dry_run=dry_run)
        return ActionOutcome(
            ok=outcome.ok,
            action="open_sbp",
            message=(
                _pick(lang, f"Ссылка СБП открыта: {target}", outcome.message)
                if outcome.ok
                else _pick(lang, f"Не удалось открыть СБП: {outcome.message}", outcome.message)
            ),
            copied=False,
        )

    if action == "open_messenger":
        target = payload.fields.get("url") or payload.raw
        outcome = open_url_safely(target, allow_unsafe=False, dry_run=dry_run)
        platform = payload.fields.get("platform", "Messenger")
        return ActionOutcome(
            ok=outcome.ok,
            action="open_messenger",
            message=(
                _pick(lang, f"Открыто в {platform}", f"Opened in {platform}")
                if outcome.ok
                else _pick(
                    lang,
                    f"Не удалось открыть в {platform}: {outcome.message}",
                    outcome.message,
                )
            ),
            copied=False,
        )

    if action == "connect_wifi":
        ssid = payload.fields.get("ssid", "")
        password = payload.fields.get("password", "")
        security = payload.fields.get("security", "WPA")
        hidden = payload.fields.get("hidden", "false").lower() == "true"
        outcome = connect_wifi(
            ssid=ssid,
            password=password,
            security=security,
            hidden=hidden,
            dry_run=dry_run,
        )
        return ActionOutcome(
            ok=outcome.ok,
            action="connect_wifi",
            message=(
                _pick(lang, f"Подключение к Wi-Fi «{ssid}»", outcome.message)
                if outcome.ok
                else _pick(lang, f"Ошибка Wi-Fi: {outcome.message}", outcome.message)
            ),
            copied=False,
        )

    if action == "copy_wifi":
        to_copy = payload.fields.get("password") or payload.raw
        if dry_run:
            return ActionOutcome(
                ok=True,
                action="copy_wifi",
                message=_pick(
                    lang,
                    "[dry-run] Данные Wi-Fi скопированы",
                    "[dry-run] Would copy Wi-Fi credentials",
                ),
                copied=True,
            )
        outcome = copy_to_clipboard(to_copy)
        return ActionOutcome(
            ok=outcome.ok,
            action="copy_wifi",
            message=(
                _pick(lang, "Данные Wi-Fi скопированы", "Wi-Fi credentials copied")
                if outcome.ok
                else outcome.message
            ),
            copied=outcome.copied,
        )

    if action == "open_mailto":
        mailto_uri = _build_mailto_uri(payload)
        outcome = open_url_safely(mailto_uri, allow_unsafe=False, dry_run=dry_run)
        return ActionOutcome(
            ok=outcome.ok,
            action="open_mailto",
            message=(
                _pick(lang, f"Открыт почтовый клиент: {mailto_uri}", outcome.message)
                if outcome.ok
                else outcome.message
            ),
            copied=False,
        )

    if action == "call_phone":
        phone = payload.fields.get("phone", "").strip()
        tel_uri = f"tel:{phone}" if phone else payload.raw.strip()
        outcome = open_url_safely(tel_uri, allow_unsafe=False, dry_run=dry_run)
        return ActionOutcome(
            ok=outcome.ok,
            action="call_phone",
            message=(
                _pick(lang, f"Вызов {phone or tel_uri}", outcome.message)
                if outcome.ok
                else outcome.message
            ),
            copied=False,
        )

    if action == "open_map":
        maps_url = payload.fields.get("maps_url") or (
            f"https://maps.google.com/?q={payload.fields.get('lat', '')},{payload.fields.get('lon', '')}"
        )
        outcome = open_url_safely(maps_url, allow_unsafe=False, dry_run=dry_run)
        return ActionOutcome(
            ok=outcome.ok,
            action="open_map",
            message=(
                _pick(lang, "Точка открыта на карте", outcome.message)
                if outcome.ok
                else outcome.message
            ),
            copied=False,
        )

    # Default / copy_text (text, russian_bank, otp, vcard, sms, crypto)
    to_copy = (
        payload.fields.get("address")
        if payload.kind == "crypto" and payload.fields.get("address")
        else payload.raw
    )
    if dry_run:
        return ActionOutcome(
            ok=True,
            action="copy_text",
            message=_pick(
                lang,
                "[dry-run] Скопировано в буфер обмена",
                "[dry-run] Would copy to clipboard",
            ),
            copied=True,
        )
    outcome = copy_to_clipboard(to_copy)
    return ActionOutcome(
        ok=outcome.ok,
        action="copy_text",
        message=(
            _pick(lang, "Скопировано в буфер обмена", "Copied to clipboard")
            if outcome.ok
            else _pick(lang, f"Ошибка копирования: {outcome.message}", outcome.message)
        ),
        copied=outcome.copied,
    )


# ---------------------------------------------------------------------------
# Synthesized In-Memory Crystal Chime
# ---------------------------------------------------------------------------


@functools.lru_cache(maxsize=4)
def synthesize_chime_wav(kind: Literal["found", "empty", "error"] = "found") -> bytes:
    """Synthesize a crisp, subtle PCM 16-bit mono WAV chime in memory.

    Cached so ``winsound.SND_MEMORY | SND_ASYNC`` keeps a pinned buffer alive
    and subsequent triggers have zero synthesis overhead.
    """
    sample_rate = _CHIME_SAMPLE_RATE

    if kind == "found":
        # Two-note ascending crystal bell (C6 -> E6) with subtle overtone
        duration = 0.175
        notes = [
            (0.000, 0.110, 1046.50, 0.20, 22.0),  # C6
            (0.055, 0.120, 1318.51, 0.22, 18.0),  # E6
        ]
    elif kind == "empty":
        # Single soft muted neutral tap (D5)
        duration = 0.095
        notes = [
            (0.000, 0.095, 587.33, 0.14, 34.0),
        ]
    else:
        # Subtle two-note descending caution/error tone (E5 -> C5)
        duration = 0.165
        notes = [
            (0.000, 0.085, 659.25, 0.17, 24.0),
            (0.065, 0.100, 523.25, 0.18, 22.0),
        ]

    total_samples = int(sample_rate * duration)
    samples = [0.0] * total_samples
    attack_sec = 0.004

    for start_s, dur_s, freq, amp, decay in notes:
        start_idx = int(start_s * sample_rate)
        end_idx = min(total_samples, int((start_s + dur_s) * sample_rate))
        for idx in range(start_idx, end_idx):
            t = (idx - start_idx) / sample_rate
            env = min(1.0, t / attack_sec) * math.exp(-decay * t)
            # Fundamental + gentle second harmonic for crystal timbre
            val = (
                0.82 * math.sin(2.0 * math.pi * freq * t)
                + 0.18 * math.sin(2.0 * math.pi * (freq * 2.0) * t)
            )
            samples[idx] += amp * env * val

    pcm = bytearray(total_samples * 2)
    for idx, sample in enumerate(samples):
        clamped = max(-0.98, min(0.98, sample))
        struct.pack_into("<h", pcm, idx * 2, int(clamped * 32767))

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(pcm))
    return buf.getvalue()


def _write_chime_temp_file(kind: Literal["found", "empty", "error"]) -> Path:
    wav_bytes = synthesize_chime_wav(kind)
    target = Path(tempfile.gettempdir()) / f"screenqr_chime_{kind}.wav"
    if not target.exists() or target.stat().st_size != len(wav_bytes):
        target.write_bytes(wav_bytes)
    return target


def play_scan_chime(kind: Literal["found", "empty", "error"] = "found") -> None:
    """Play a subtle non-blocking scan feedback chime (silent no-op if headless)."""
    norm_kind: Literal["found", "empty", "error"] = (
        kind if kind in ("found", "empty", "error") else "found"
    )
    try:
        wav_bytes = synthesize_chime_wav(norm_kind)
        if sys.platform == "win32":
            import winsound

            winsound.PlaySound(
                wav_bytes,
                winsound.SND_MEMORY | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
            )
            return

        if sys.platform == "darwin":
            player = shutil.which("afplay")
            if player:
                wav_path = _write_chime_temp_file(norm_kind)
                subprocess.Popen(
                    [player, str(wav_path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            return

        # Linux / BSD non-blocking fallback
        for candidate in ("paplay", "aplay", "pw-play"):
            player = shutil.which(candidate)
            if player:
                wav_path = _write_chime_temp_file(norm_kind)
                subprocess.Popen(
                    [player, str(wav_path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return
    except Exception:
        # Silently degrade in headless/CI/no-audio environments
        return


__all__ = [
    "copy_to_clipboard",
    "execute_primary_action",
    "open_url_safely",
    "connect_wifi",
    "play_scan_chime",
    "build_windows_wifi_profile_xml",
    "synthesize_chime_wav",
]
