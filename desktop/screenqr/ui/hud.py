"""Quiet Glass floating ActionHUD and EmptyToast for ScreenQR.

Apple Spotlight / Raycast / Linear-inspired monochrome floating card:
- Compact 368px surface with 1px hairline border and native Windows 11 DWM
  rounded corners (zero focus steal, multi-monitor work-area clamped).
- Max 3 calm visual zones:
  1. Quiet 9pt meta header (type · latency · 6px emerald copied dot, inline
     multi-QR switcher, minimal close icon).
  2. Clean 14pt semibold hero payload + at most 1 muted secondary line (zero
     domain or field repetition; inline Wi-Fi password reveal link; soft-tinted
     Security Shield banner only when risk_level != "safe").
  3. Crisp monochrome full-width primary PillButton + quiet ghost footer row.
- Sleek single-row 300px EmptyToast pill auto-fading cleanly in 2.2s.
"""

from __future__ import annotations

import ctypes
import inspect
import sys
import tkinter as tk
from typing import Any, Callable
from urllib.parse import urlparse

from screenqr.contracts import (
    AppConfig,
    MonitorInfo,
    ParsedPayload,
    Point,
    QRDetection,
    ScanResult,
)
from screenqr.ui.theme import (
    LAYOUT,
    PillButton,
    SegmentedTabs,
    apply_native_window_chrome,
    get_palette,
    normalize_theme,
    ui_font,
)

# Win32 window styling constants
_GWL_EXSTYLE = -20
_WS_EX_TOPMOST = 0x00000008
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_NOACTIVATE = 0x08000000
_GA_ROOT = 2
_HWND_TOPMOST = -1
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOACTIVATE = 0x0010
_SWP_FRAMECHANGED = 0x0020
_SWP_SHOWWINDOW = 0x0040

# Monochrome payload kind labels (ru, en) — no noisy color badges or emojis
_KIND_LABELS: dict[str, tuple[str, str]] = {
    "url": ("Ссылка", "Link"),
    "wifi": ("Wi-Fi", "Wi-Fi"),
    "sbp": ("СБП", "SBP"),
    "russian_bank": ("Банк РФ", "Bank QR"),
    "otp": ("2FA", "2FA"),
    "vcard": ("Контакт", "Contact"),
    "email": ("Почта", "Email"),
    "phone": ("Телефон", "Phone"),
    "sms": ("SMS", "SMS"),
    "geo": ("Геопозиция", "Location"),
    "messenger": ("Мессенджер", "Messenger"),
    "crypto": ("Крипто", "Crypto"),
    "text": ("Текст", "Text"),
}


def _normalize_point(pos: Point | tuple[int, int] | None) -> Point:
    if pos is None:
        return Point(0, 0)
    if isinstance(pos, Point):
        return pos
    return Point(int(pos[0]), int(pos[1]))


def _get_work_area(root: tk.Misc, pt: Point) -> tuple[int, int, int, int]:
    """Return active monitor work area (left, top, width, height) with safe fallback."""
    try:
        from screenqr.platform.dpi import get_monitor_for_point

        mon: MonitorInfo | None = get_monitor_for_point(pt)
        if mon is not None:
            left, top, width, height = mon.effective_work_area()
            if width > 0 and height > 0:
                return (int(left), int(top), int(width), int(height))
    except Exception:
        pass

    try:
        sw = max(640, int(root.winfo_screenwidth()))
        sh = max(480, int(root.winfo_screenheight()))
        return (0, 0, sw, sh)
    except Exception:
        return (0, 0, 1920, 1080)


def clamp_rect_to_work_area(
    x: int,
    y: int,
    width: int,
    height: int,
    work_area: tuple[int, int, int, int],
    margin: int = 14,
) -> tuple[int, int]:
    """Clamp a window rectangle strictly inside a monitor work area."""
    wa_left, wa_top, wa_w, wa_h = work_area
    max_x = wa_left + max(0, wa_w - width - margin)
    max_y = wa_top + max(0, wa_h - height - margin)
    min_x = wa_left + margin
    min_y = wa_top + margin

    if min_x > max_x:
        clamped_x = wa_left + max(0, (wa_w - width) // 2)
    else:
        clamped_x = max(min_x, min(int(x), max_x))

    if min_y > max_y:
        clamped_y = wa_top + max(0, (wa_h - height) // 2)
    else:
        clamped_y = max(min_y, min(int(y), max_y))

    return (int(clamped_x), int(clamped_y))


def _set_geometry_virtual(win: tk.Toplevel, x: int, y: int, width: int, height: int) -> None:
    w = max(1, int(width))
    h = max(1, int(height))
    xi = int(x)
    yi = int(y)
    try:
        win.geometry(f"{w}x{h}+{xi}+{yi}")
    except tk.TclError:
        win.geometry(f"{w}x{h}+{max(0, xi)}+{max(0, yi)}")


def _win32_style_hud(
    win: tk.Toplevel,
    *,
    x: int,
    y: int,
    width: int,
    height: int,
    no_activate: bool = True,
    show: bool = False,
) -> None:
    """Apply zero-focus-steal toolwindow topmost style and exact virtual coords on Windows."""
    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.windll.user32
        raw_hwnd = int(win.winfo_id())
        user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        user32.GetAncestor.restype = ctypes.c_void_p
        ancestor = user32.GetAncestor(ctypes.c_void_p(raw_hwnd), _GA_ROOT)
        hwnd = int(ancestor) if ancestor else raw_hwnd
        if not hwnd:
            return

        is_64 = ctypes.sizeof(ctypes.c_void_p) == 8
        if (
            is_64
            and hasattr(user32, "GetWindowLongPtrW")
            and hasattr(user32, "SetWindowLongPtrW")
        ):
            get_long = user32.GetWindowLongPtrW
            set_long = user32.SetWindowLongPtrW
            ltype = ctypes.c_ssize_t
        else:
            get_long = user32.GetWindowLongW
            set_long = user32.SetWindowLongW
            ltype = ctypes.c_long

        get_long.argtypes = [ctypes.c_void_p, ctypes.c_int]
        get_long.restype = ltype
        set_long.argtypes = [ctypes.c_void_p, ctypes.c_int, ltype]
        set_long.restype = ltype

        ex = int(get_long(ctypes.c_void_p(hwnd), _GWL_EXSTYLE))
        ex |= _WS_EX_TOOLWINDOW | _WS_EX_TOPMOST
        if no_activate:
            ex |= _WS_EX_NOACTIVATE
        set_long(ctypes.c_void_p(hwnd), _GWL_EXSTYLE, ex)

        flags = _SWP_NOACTIVATE | _SWP_FRAMECHANGED
        if show:
            flags |= _SWP_SHOWWINDOW

        user32.SetWindowPos.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        user32.SetWindowPos.restype = ctypes.c_bool
        user32.SetWindowPos(
            ctypes.c_void_p(hwnd),
            ctypes.c_void_p(_HWND_TOPMOST),
            int(x),
            int(y),
            int(width),
            int(height),
            flags,
        )
    except Exception:
        pass


def _truncate(text: str, max_len: int) -> str:
    clean = " ".join(str(text).split())
    if len(clean) <= max_len:
        return clean
    return clean[: max(1, max_len - 1)].rstrip() + "…"


def _clean_amount(amount: str) -> str:
    """Format monetary amounts concisely (strip redundant '.00')."""
    text = str(amount or "").strip()
    if text.endswith(".00 ₽"):
        return text[:-5] + " ₽"
    if text.endswith(".00"):
        return text[:-3]
    return text


def _extract_url_parts(payload: ParsedPayload) -> tuple[str, str]:
    """Extract clean (domain, path_and_query) from a URL payload with zero repetition."""
    raw = (payload.fields.get("url") or payload.raw or "").strip()
    domain = ""
    for key in ("domain", "host", "hostname"):
        val = payload.fields.get(key)
        if val:
            domain = str(val).strip()
            break

    path_part = ""
    try:
        parsed = urlparse(raw)
        if not domain and parsed.hostname:
            domain = parsed.hostname
        if domain and parsed.port:
            domain = f"{domain}:{parsed.port}"
        path = parsed.path or ""
        query = f"?{parsed.query}" if parsed.query else ""
        frag = f"#{parsed.fragment}" if parsed.fragment else ""
        combined = f"{path}{query}{frag}"
        if combined and combined != "/":
            path_part = combined
    except Exception:
        pass

    return (domain, path_part)


def _format_hero_and_sub(payload: ParsedPayload, lang: str) -> tuple[str, str]:
    """Return ``(hero_headline, quiet_secondary_line)`` with ZERO redundant repetition."""
    fields = payload.fields or {}
    is_en = lang == "en"
    kind = payload.kind

    if kind == "url":
        domain, path_part = _extract_url_parts(payload)
        if domain:
            return (_truncate(domain, 48), _truncate(path_part, 72) if path_part else "")
        # Non-host schemes like javascript:alert(1) or data:
        return (_truncate(payload.raw.strip() or payload.title, 64), "")

    if kind == "wifi":
        ssid = (fields.get("ssid") or fields.get("SSID") or "").strip()
        if not ssid:
            raw_title = (payload.title or "Wi-Fi").strip()
            ssid = raw_title[6:].strip() if raw_title.lower().startswith("wi-fi:") else raw_title
        return (_truncate(ssid or "Wi-Fi", 48), "")

    if kind == "sbp":
        amount = _clean_amount(fields.get("amount") or fields.get("sum") or "")
        host = (fields.get("host") or "").strip()
        is_sub = host.startswith("sub.")
        tag = ("SBP" if is_en else "СБП")
        if amount:
            hero = f"{amount} · {tag}"
        elif is_sub:
            hero = "SBP Subscription" if is_en else "Подписка СБП"
        else:
            hero = "SBP Payment" if is_en else "Оплата по СБП"
        sub = (
            fields.get("recipient")
            or fields.get("bank_name")
            or fields.get("bank_id")
            or host
            or ""
        )
        return (_truncate(hero, 48), _truncate(sub, 64) if sub and sub != hero else "")

    if kind == "russian_bank":
        amount = _clean_amount(fields.get("amount") or "")
        name = (fields.get("name") or fields.get("recipient") or "").strip()
        purpose = (fields.get("purpose") or "").strip()
        bank = (fields.get("bank_name") or "").strip()
        if amount and name:
            hero = f"{amount} · {_truncate(name, 26)}"
        elif amount:
            hero = amount
        elif name:
            hero = name
        else:
            hero = "Bank Payment" if is_en else "Банковский платёж"
        sub = purpose or bank
        return (_truncate(hero, 48), _truncate(sub, 72) if sub and sub != hero else "")

    if kind == "otp":
        issuer = (fields.get("issuer") or "").strip()
        account = (fields.get("account") or fields.get("label") or "").strip()
        masked = (fields.get("secret_masked") or "••••••••").strip()
        hero = issuer or account or "2FA"
        if account and account != hero:
            sub = f"{account} · {masked}"
        else:
            sub = masked
        return (_truncate(hero, 48), _truncate(sub, 64))

    if kind == "messenger":
        platform = (fields.get("platform") or "").strip()
        target = (fields.get("target") or "").strip()
        hero = target or platform or payload.title
        sub = platform if (platform and platform != hero) else ""
        return (_truncate(hero, 48), _truncate(sub, 64))

    if kind == "vcard":
        name = (fields.get("name") or payload.title or "").strip()
        extras = [v for v in (fields.get("phone"), fields.get("email"), fields.get("org")) if v]
        sub = " · ".join(extras[:2])
        return (_truncate(name, 48), _truncate(sub, 72))

    if kind == "email":
        addr = (fields.get("email") or payload.title or "").strip()
        subject = (fields.get("subject") or "").strip()
        return (_truncate(addr, 48), _truncate(subject, 72))

    if kind == "phone":
        number = (fields.get("phone") or payload.title or "").strip()
        return (_truncate(number, 48), "")

    if kind == "sms":
        phone = (fields.get("phone") or "SMS").strip()
        body = (fields.get("body") or "").strip()
        return (_truncate(phone, 48), _truncate(body, 72))

    if kind == "geo":
        lat = (fields.get("lat") or "").strip()
        lon = (fields.get("lon") or "").strip()
        hero = f"{lat}, {lon}" if (lat and lon) else payload.title
        query_lbl = (fields.get("query") or "").strip()
        return (_truncate(hero, 48), _truncate(query_lbl, 64))

    if kind == "crypto":
        network = (fields.get("network") or "").strip()
        addr = (fields.get("address") or "").strip()
        amount = (fields.get("amount") or "").strip()
        short_addr = f"{addr[:8]}…{addr[-6:]}" if len(addr) > 18 else addr
        hero = f"{amount} {network}".strip() if amount else (short_addr or network or payload.title)
        sub_parts = [p for p in (short_addr if amount else network, fields.get("memo") or "") if p]
        sub = " · ".join(sub_parts)
        return (_truncate(hero, 48), _truncate(sub, 64) if sub and sub != hero else "")

    # Plain text
    raw_lines = [ln.strip() for ln in (payload.raw or "").splitlines() if ln.strip()]
    if not raw_lines:
        return (payload.title or ("Empty QR" if is_en else "Пустой QR"), "")
    hero = _truncate(raw_lines[0], 64)
    if len(raw_lines) > 1:
        sub = _truncate(raw_lines[1], 72)
    elif len(raw_lines[0]) > 64:
        sub = f"{len(payload.raw)} " + ("chars" if is_en else "симв.")
    else:
        sub = ""
    return (hero, sub)


def _invoke_flexible(
    cb: Callable[..., Any] | None,
    *,
    payload: ParsedPayload | None = None,
    detection: QRDetection | None = None,
    text: str | None = None,
) -> Any:
    """Invoke a callback safely, adapting to either ParsedPayload or str conventions."""
    if cb is None:
        return None
    try:
        sig = inspect.signature(cb)
        params = [
            p
            for p in sig.parameters.values()
            if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
        ]
        has_varargs = any(p.kind == p.VAR_POSITIONAL for p in sig.parameters.values())
    except (TypeError, ValueError):
        params = []
        has_varargs = True

    if text is not None and payload is not None:
        if len(params) == 0 and not has_varargs:
            return cb()
        if params:
            pname = params[0].name.lower()
            ann = str(params[0].annotation)
            if "payload" in pname or "ParsedPayload" in ann:
                return cb(payload)
        return cb(text)

    if payload is not None:
        if len(params) == 0 and not has_varargs:
            return cb()
        if len(params) >= 2 and detection is not None:
            return cb(payload, detection)
        return cb(payload)

    return cb()


def _place_floating_window(
    tk_root: tk.Misc,
    win: tk.Toplevel,
    cursor_pos: Point,
    *,
    min_width: int,
    theme: str,
    caption_color: str,
    fixed_pos: tuple[int, int] | None = None,
    alpha: float = 0.98,
) -> tuple[int, int, int, int]:
    """Size, clamp to monitor work area, apply Win11 DWM rounded chrome, and show without focus."""
    win.update_idletasks()
    w = max(min_width, int(win.winfo_reqwidth()))
    h = max(36, int(win.winfo_reqheight()))

    work_area = _get_work_area(tk_root, cursor_pos)
    wa_left, wa_top, wa_w, wa_h = work_area

    if fixed_pos is not None:
        raw_x, raw_y = fixed_pos
    else:
        offset = 18
        raw_x = cursor_pos.x + offset
        raw_y = cursor_pos.y + offset
        if raw_x + w + 14 > wa_left + wa_w:
            raw_x = cursor_pos.x - w - offset
        if raw_y + h + 14 > wa_top + wa_h:
            raw_y = cursor_pos.y - h - offset

    x, y = clamp_rect_to_work_area(raw_x, raw_y, w, h, work_area, margin=14)
    _set_geometry_virtual(win, x, y, w, h)
    win.update_idletasks()

    apply_native_window_chrome(
        win,
        theme,
        rounded=True,
        border=True,
        caption_color=caption_color,
    )
    _win32_style_hud(win, x=x, y=y, width=w, height=h, no_activate=True, show=False)
    try:
        win.attributes("-alpha", alpha)
    except tk.TclError:
        pass
    win.deiconify()
    apply_native_window_chrome(
        win,
        theme,
        rounded=True,
        border=True,
        caption_color=caption_color,
    )
    _win32_style_hud(win, x=x, y=y, width=w, height=h, no_activate=True, show=True)
    return (x, y, w, h)


class EmptyToast:
    """Sleek single-row 300px Quiet Glass empty-scan pill auto-fading cleanly in 2.2s."""

    TOAST_WIDTH = LAYOUT["toast_width_px"]  # 300px
    DURATION_MS = 2200
    FADE_MS = 450
    TICK_MS = 50

    def __init__(
        self,
        tk_root: tk.Misc,
        *,
        lang: str = "ru",
        theme: str = "dark",
        on_snip: Callable[[], Any] | None = None,
    ) -> None:
        self.tk_root = tk_root
        self.lang = "en" if str(lang).lower().startswith("en") else "ru"
        self.theme = normalize_theme(theme)
        self.on_snip = on_snip

        self._window: tk.Toplevel | None = None
        self._remaining_ms: float = 0.0
        self._tick_after_id: str | None = None
        self._hover_paused: bool = False

    def _tr(self, ru: str, en: str) -> str:
        return en if self.lang == "en" else ru

    def show(
        self,
        cursor_pos: Point | tuple[int, int] | None,
        total_ms: float = 0.0,
        *,
        lang: str | None = None,
        theme: str | None = None,
    ) -> None:
        """Display the compact rounded pill near ``cursor_pos`` and fade out in 2.2s."""
        self.hide()
        if lang is not None:
            self.lang = "en" if str(lang).lower().startswith("en") else "ru"
        if theme is not None:
            self.theme = normalize_theme(theme)

        pt = _normalize_point(cursor_pos)
        pal = get_palette(self.theme)
        self._remaining_ms = float(self.DURATION_MS)
        self._hover_paused = False

        try:
            win = tk.Toplevel(self.tk_root)
            win.withdraw()
            win.overrideredirect(True)
            win.configure(bg=pal["border_subtle"])
            try:
                win.attributes("-topmost", True)
            except tk.TclError:
                pass

            shell = tk.Frame(
                win,
                bg=pal["bg_surface"],
                bd=0,
                highlightthickness=0,
                padx=14,
                pady=8,
            )
            shell.pack(fill="both", expand=True, padx=1, pady=1)

            # Subtle muted indicator dot (6px)
            dot = tk.Canvas(
                shell,
                width=8,
                height=8,
                bg=pal["bg_surface"],
                highlightthickness=0,
                bd=0,
            )
            dot.create_oval(1, 1, 7, 7, fill=pal["text_muted"], outline="")
            dot.pack(side="left", padx=(0, 8))

            tk.Label(
                shell,
                text=self._tr("QR не найден", "No QR found"),
                fg=pal["text_primary"],
                bg=pal["bg_surface"],
                font=ui_font(9, "semibold"),
            ).pack(side="left")

            tk.Label(
                shell,
                text="·",
                fg=pal["text_muted"],
                bg=pal["bg_surface"],
                font=ui_font(9, "normal"),
                padx=6,
            ).pack(side="left")

            snip_btn = PillButton(
                shell,
                text=self._tr("Область", "Snip"),
                command=self._handle_snip,
                variant="ghost",
                keycap="R",
                theme=self.theme,
                height=24,
                radius=6,
                font_size=9,
                pad_x=6,
                bg=pal["bg_surface"],
            )
            snip_btn.pack(side="left")

            close_lbl = tk.Label(
                shell,
                text="×",
                fg=pal["text_muted"],
                bg=pal["bg_surface"],
                font=ui_font(12, "normal"),
                cursor="hand2",
                padx=4,
            )
            close_lbl.pack(side="right", padx=(6, 0))
            close_lbl.bind("<Button-1>", lambda _e: self.hide())
            close_lbl.bind("<Enter>", lambda _e: close_lbl.configure(fg=pal["text_primary"]))
            close_lbl.bind("<Leave>", lambda _e: close_lbl.configure(fg=pal["text_muted"]))

            # Bindings
            win.bind("<Enter>", lambda _e: setattr(self, "_hover_paused", True))
            win.bind("<Leave>", lambda _e: self._refresh_hover())
            win.bind("<Escape>", lambda _e: self.hide())
            win.bind("<KeyPress-r>", lambda _e: self._handle_snip())
            win.bind("<KeyPress-R>", lambda _e: self._handle_snip())
            win.bind("<KeyPress-Cyrillic_ka>", lambda _e: self._handle_snip())
            win.bind("<KeyPress-Cyrillic_KA>", lambda _e: self._handle_snip())

            self._window = win
            _place_floating_window(
                self.tk_root,
                win,
                pt,
                min_width=self.TOAST_WIDTH,
                theme=self.theme,
                caption_color=pal["bg_surface"],
                alpha=0.97,
            )
            self._schedule_tick()
        except tk.TclError:
            self.hide()

    def hide(self) -> None:
        if self._tick_after_id is not None:
            try:
                self.tk_root.after_cancel(self._tick_after_id)
            except tk.TclError:
                pass
            self._tick_after_id = None

        if self._window is not None:
            try:
                if self._window.winfo_exists():
                    self._window.destroy()
            except tk.TclError:
                pass
        self._window = None
        self._hover_paused = False

    def _handle_snip(self) -> None:
        self.hide()
        if self.on_snip is not None:
            self.on_snip()

    def _refresh_hover(self) -> bool:
        win = self._window
        if win is None:
            self._hover_paused = False
            return False
        try:
            if not win.winfo_exists():
                self._hover_paused = False
                return False
            px, py = win.winfo_pointerx(), win.winfo_pointery()
            wx, wy = win.winfo_rootx(), win.winfo_rooty()
            inside = wx <= px <= wx + win.winfo_width() and wy <= py <= wy + win.winfo_height()
            self._hover_paused = inside
            return inside
        except tk.TclError:
            self._hover_paused = False
            return False

    def _schedule_tick(self) -> None:
        if self._window is None:
            return
        try:
            if not self._window.winfo_exists():
                self.hide()
                return
        except tk.TclError:
            self.hide()
            return

        if self._refresh_hover():
            # Restore crisp opacity while user hovers to click Snip
            try:
                self._window.attributes("-alpha", 0.97)
            except tk.TclError:
                pass
        else:
            self._remaining_ms = max(0.0, self._remaining_ms - self.TICK_MS)
            if self._remaining_ms < self.FADE_MS:
                ratio = max(0.05, self._remaining_ms / float(self.FADE_MS))
                try:
                    self._window.attributes("-alpha", round(0.97 * ratio, 3))
                except tk.TclError:
                    pass

        if self._remaining_ms <= 0:
            self.hide()
            return

        try:
            self._tick_after_id = self.tk_root.after(self.TICK_MS, self._schedule_tick)
        except tk.TclError:
            self._tick_after_id = None


class ActionHUD:
    """Floating Quiet Glass QR action card and sleek empty-scan toast.

    Callback contracts (100% backward-compatible):
    - ``on_primary(payload: ParsedPayload)``
    - ``on_copy(text: str)`` (also tolerates ``on_copy(payload: ParsedPayload)``)
    - ``on_rescan_snip()``
    - ``on_open_history()``
    - optional ``on_select_index(index: int)`` when user switches multi-QR tabs
    """

    HUD_WIDTH = LAYOUT["hud_width_px"]  # 368px
    TOAST_WIDTH = EmptyToast.TOAST_WIDTH  # 300px
    TOAST_DURATION_MS = EmptyToast.DURATION_MS  # 2200ms
    TICK_MS = 80

    def __init__(
        self,
        tk_root: tk.Misc,
        config: AppConfig,
        on_primary: Callable[..., Any] | None,
        on_copy: Callable[..., Any] | None,
        on_rescan_snip: Callable[[], Any] | None,
        on_open_history: Callable[[], Any] | None,
        *,
        on_select_index: Callable[[int], Any] | None = None,
    ) -> None:
        self.tk_root = tk_root
        self.config = config
        self.on_primary = on_primary
        self.on_copy = on_copy
        self.on_rescan_snip = on_rescan_snip
        self.on_open_history = on_open_history
        self.on_select_index = on_select_index

        self._window: tk.Toplevel | None = None
        self._toast = EmptyToast(
            tk_root,
            lang=self._lang(),
            theme=self._theme(),
            on_snip=self._handle_snip,
        )
        self._result: ScanResult | None = None
        self._cursor_pos: Point = Point(0, 0)
        self._selected_index: int = 0
        self._auto_copied: bool = False
        self._secret_revealed: bool = False

        # Countdown & hover pause state
        self._remaining_ms: float = 0.0
        self._total_timeout_ms: float = 0.0
        self._hover_paused: bool = False
        self._tick_after_id: str | None = None
        self._feedback_after_id: str | None = None

        # Dynamic widget references updated in place
        self._progress_canvas: tk.Canvas | None = None
        self._progress_bar_id: int | None = None
        self._status_wrap: tk.Frame | None = None
        self._status_dot_canvas: tk.Canvas | None = None
        self._status_dot_id: int | None = None
        self._status_label: tk.Label | None = None
        self._drag_origin: tuple[int, int] | None = None

    def update_config(self, config: AppConfig) -> None:
        self.config = config

    @property
    def selected_index(self) -> int:
        return self._selected_index

    def _lang(self) -> str:
        raw = getattr(self.config, "language", "ru")
        return "en" if str(raw).lower().startswith("en") else "ru"

    def _theme(self) -> str:
        return normalize_theme(getattr(self.config, "theme", "dark"))

    def _tr(self, ru: str, en: str) -> str:
        return en if self._lang() == "en" else ru

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def show_result(
        self,
        result: ScanResult,
        cursor_pos: Point | tuple[int, int] | None,
        auto_copied: bool = False,
    ) -> None:
        """Show floating Quiet Glass action card for one or more decoded QR codes."""
        self.hide()
        if not result.detections or not result.payloads:
            self.show_empty_toast(cursor_pos, result.total_ms)
            return

        self._result = result
        self._cursor_pos = _normalize_point(cursor_pos)
        self._selected_index = 0
        self._auto_copied = bool(auto_copied)
        self._secret_revealed = False

        timeout_sec = float(getattr(self.config, "hud_timeout_sec", 12.0))
        self._total_timeout_ms = max(0.0, timeout_sec * 1000.0)
        self._remaining_ms = self._total_timeout_ms
        self._hover_paused = False

        self._build_result_window()
        if self._total_timeout_ms > 0:
            self._schedule_countdown_tick()

    def show_empty_toast(
        self,
        cursor_pos: Point | tuple[int, int] | None,
        total_ms: float = 0.0,
    ) -> None:
        """Show sleek single-row 300px EmptyToast pill when no QR code was detected."""
        self.hide()
        self._cursor_pos = _normalize_point(cursor_pos)
        self._toast.show(
            self._cursor_pos,
            total_ms,
            lang=self._lang(),
            theme=self._theme(),
        )

    def hide(self) -> None:
        """Immediately hide and clean up active HUD/toast windows and timers."""
        self._toast.hide()

        if self._tick_after_id is not None:
            try:
                self.tk_root.after_cancel(self._tick_after_id)
            except tk.TclError:
                pass
            self._tick_after_id = None

        if self._feedback_after_id is not None:
            try:
                self.tk_root.after_cancel(self._feedback_after_id)
            except tk.TclError:
                pass
            self._feedback_after_id = None

        if self._window is not None:
            try:
                if self._window.winfo_exists():
                    self._window.destroy()
            except tk.TclError:
                pass

        self._window = None
        self._progress_canvas = None
        self._progress_bar_id = None
        self._status_wrap = None
        self._status_dot_canvas = None
        self._status_dot_id = None
        self._status_label = None
        self._drag_origin = None

    # ------------------------------------------------------------------
    # Result Card Construction (Max 3 Visual Zones)
    # ------------------------------------------------------------------

    def _current_pair(self) -> tuple[QRDetection, ParsedPayload] | None:
        if self._result is None:
            return None
        count = min(len(self._result.detections), len(self._result.payloads))
        if count <= 0:
            return None
        idx = max(0, min(self._selected_index, count - 1))
        return (self._result.detections[idx], self._result.payloads[idx])

    def _build_result_window(self, preserve_position: tuple[int, int] | None = None) -> None:
        pair = self._current_pair()
        if pair is None or self._result is None:
            return
        _detection, payload = pair

        old_win = self._window
        if old_win is not None:
            try:
                if old_win.winfo_exists():
                    old_win.destroy()
            except tk.TclError:
                pass
            self._window = None

        theme = self._theme()
        pal = get_palette(theme)
        surface = pal["bg_surface"]
        risk = payload.risk_level

        # Hairline 1px border (subtle monochrome; danger uses muted crimson hairline)
        border_color = pal["accent_danger_border"] if risk == "danger" else pal["border_subtle"]

        try:
            win = tk.Toplevel(self.tk_root)
            win.withdraw()
            win.overrideredirect(True)
            win.configure(bg=border_color)
            try:
                win.attributes("-topmost", True)
            except tk.TclError:
                pass

            shell = tk.Frame(win, bg=surface, bd=0, highlightthickness=0)
            shell.pack(fill="both", expand=True, padx=1, pady=1)

            body = tk.Frame(shell, bg=surface, padx=16, pady=13)
            body.pack(fill="both", expand=True)

            # ----------------------------------------------------------
            # ROW 1: Quiet 9pt Header (monochrome meta + 6px dot + [1][2] + ×)
            # ----------------------------------------------------------
            header = tk.Frame(body, bg=surface)
            header.pack(fill="x")
            self._enable_drag(header, win)

            label_ru, label_en = _KIND_LABELS.get(payload.kind, ("Текст", "Text"))
            kind_label = label_en if self._lang() == "en" else label_ru
            latency_ms = max(1, int(round(self._result.total_ms)))
            ms_unit = "ms" if self._lang() == "en" else "мс"

            kind_lbl = tk.Label(
                header,
                text=kind_label,
                fg=pal["text_secondary"],
                bg=surface,
                font=ui_font(9, "normal"),
            )
            kind_lbl.pack(side="left")
            self._enable_drag(kind_lbl, win)

            lat_lbl = tk.Label(
                header,
                text=f" · {latency_ms} {ms_unit}",
                fg=pal["text_muted"],
                bg=surface,
                font=ui_font(9, "normal"),
            )
            lat_lbl.pack(side="left")
            self._enable_drag(lat_lbl, win)

            # Quiet inline status: 6px emerald dot + muted text (NO loud green box)
            status_wrap = tk.Frame(header, bg=surface)
            self._enable_drag(status_wrap, win)
            self._status_wrap = status_wrap

            sep_lbl = tk.Label(
                status_wrap,
                text=" · ",
                fg=pal["text_muted"],
                bg=surface,
                font=ui_font(9, "normal"),
            )
            sep_lbl.pack(side="left")
            self._enable_drag(sep_lbl, win)

            dot_canvas = tk.Canvas(
                status_wrap,
                width=8,
                height=8,
                bg=surface,
                highlightthickness=0,
                bd=0,
            )
            dot_id = dot_canvas.create_oval(
                1, 1, 7, 7, fill=pal["accent_success"], outline=""
            )
            dot_canvas.pack(side="left", padx=(0, 5))
            self._status_dot_canvas = dot_canvas
            self._status_dot_id = dot_id

            status_lbl = tk.Label(
                status_wrap,
                text=self._tr("Скопировано", "Copied"),
                fg=pal["text_secondary"],
                bg=surface,
                font=ui_font(9, "normal"),
            )
            status_lbl.pack(side="left")
            self._enable_drag(status_lbl, win)
            self._status_label = status_lbl

            if self._auto_copied:
                status_wrap.pack(side="left")

            # Right cluster: minimal × close icon + compact inline multi-QR switcher
            close_btn = tk.Label(
                header,
                text="×",
                fg=pal["text_muted"],
                bg=surface,
                font=ui_font(12, "normal"),
                cursor="hand2",
                padx=3,
            )
            close_btn.pack(side="right", padx=(4, 0))
            close_btn.bind("<Button-1>", lambda _e: self.hide())
            close_btn.bind("<Enter>", lambda _e: close_btn.configure(fg=pal["text_primary"]))
            close_btn.bind("<Leave>", lambda _e: close_btn.configure(fg=pal["text_muted"]))

            total_qrs = min(len(self._result.detections), len(self._result.payloads))
            if total_qrs > 1:
                shown = min(9, total_qrs)
                qr_options = [(str(i), str(i + 1)) for i in range(shown)]
                if shown <= 4:
                    tabs = SegmentedTabs(
                        header,
                        qr_options,
                        on_change=lambda key: self._select_qr(int(key)),
                        active_key=str(self._selected_index),
                        theme=theme,
                        compact=True,
                        bg=surface,
                    )
                    tabs.pack(side="right", padx=(6, 4))
                else:
                    # 5..9 QRs: keep Row 1 uncluttered and show compact strip below
                    tabs_row = tk.Frame(body, bg=surface)
                    tabs_row.pack(fill="x", pady=(8, 0))
                    tabs = SegmentedTabs(
                        tabs_row,
                        qr_options,
                        on_change=lambda key: self._select_qr(int(key)),
                        active_key=str(self._selected_index),
                        theme=theme,
                        compact=True,
                        bg=surface,
                    )
                    tabs.pack(side="left")

            # ----------------------------------------------------------
            # ROW 2: Hero Payload — ZERO REPETITION
            # ----------------------------------------------------------
            payload_box = tk.Frame(body, bg=surface)
            payload_box.pack(fill="x", pady=(11, 0))

            hero_text, sub_text = _format_hero_and_sub(payload, self._lang())
            wrap_w = self.HUD_WIDTH - 36

            tk.Label(
                payload_box,
                text=hero_text,
                fg=pal["text_primary"],
                bg=surface,
                font=ui_font(14, "semibold"),
                anchor="w",
                justify="left",
                wraplength=wrap_w,
            ).pack(fill="x")

            if payload.kind == "wifi":
                self._build_wifi_secondary_line(payload_box, payload, pal)
            elif sub_text:
                use_mono = payload.kind in ("url", "otp", "crypto")
                tk.Label(
                    payload_box,
                    text=sub_text,
                    fg=pal["text_secondary"],
                    bg=surface,
                    font=ui_font(9.5, "normal", mono=use_mono),
                    anchor="w",
                    justify="left",
                    wraplength=wrap_w,
                ).pack(fill="x", pady=(3, 0))

            # Optional inline soft-tinted Security Shield banner (ONLY if risk != safe)
            if risk in ("caution", "danger"):
                self._build_risk_banner(body, payload, pal)

            # ----------------------------------------------------------
            # ROW 3: Refined Action Bar (Full-width monochrome CTA + Quiet ghost row)
            # ----------------------------------------------------------
            cta_row = tk.Frame(body, bg=surface)
            cta_row.pack(fill="x", pady=(14, 0))

            if risk == "danger":
                cta_variant = "danger"
            elif risk == "caution":
                cta_variant = "caution"
            else:
                cta_variant = "primary"

            primary_caption = payload.primary_label or self._tr("Открыть", "Open")
            primary_btn = PillButton(
                cta_row,
                text=primary_caption,
                command=self._handle_primary,
                variant=cta_variant,
                keycap="↵",
                theme=theme,
                height=36,
                radius=8,
                font_size=10,
                fill_x=True,
                bg=surface,
            )
            primary_btn.pack(fill="x")

            footer_row = tk.Frame(body, bg=surface)
            footer_row.pack(fill="x", pady=(8, 0))

            PillButton(
                footer_row,
                text=self._tr("Копировать", "Copy"),
                command=self._handle_copy,
                variant="ghost",
                keycap="C",
                theme=theme,
                height=26,
                radius=6,
                font_size=9,
                pad_x=5,
                bg=surface,
            ).pack(side="left", padx=(0, 1))

            PillButton(
                footer_row,
                text=self._tr("Область", "Snip"),
                command=self._handle_snip,
                variant="ghost",
                keycap="R",
                theme=theme,
                height=26,
                radius=6,
                font_size=9,
                pad_x=5,
                bg=surface,
            ).pack(side="left", padx=(0, 1))

            PillButton(
                footer_row,
                text=self._tr("История", "History"),
                command=self._handle_history,
                variant="ghost",
                keycap="H",
                theme=theme,
                height=26,
                radius=6,
                font_size=9,
                pad_x=5,
                bg=surface,
            ).pack(side="left")

            esc_lbl = tk.Label(
                footer_row,
                text="Esc",
                fg=pal["text_muted"],
                bg=surface,
                font=ui_font(8.5, "normal", mono=True),
                cursor="hand2",
                padx=4,
                pady=3,
            )
            esc_lbl.pack(side="right")
            esc_lbl.bind("<Button-1>", lambda _e: self.hide())
            esc_lbl.bind("<Enter>", lambda _e: esc_lbl.configure(fg=pal["text_secondary"]))
            esc_lbl.bind("<Leave>", lambda _e: esc_lbl.configure(fg=pal["text_muted"]))

            # Ultra-subtle 1px monochrome countdown hairline at the bottom edge
            self._progress_canvas = tk.Canvas(
                shell,
                height=2,
                bg=surface,
                highlightthickness=0,
                bd=0,
            )
            self._progress_canvas.pack(fill="x")
            self._progress_bar_id = self._progress_canvas.create_rectangle(
                0, 0, self.HUD_WIDTH, 2, fill=pal["border_strong"], outline=""
            )

            self._bind_hover_and_keys(win)
            self._window = win
            _place_floating_window(
                self.tk_root,
                win,
                self._cursor_pos,
                min_width=self.HUD_WIDTH,
                theme=theme,
                caption_color=surface,
                fixed_pos=preserve_position,
                alpha=0.98,
            )
        except tk.TclError:
            self.hide()

    def _build_wifi_secondary_line(
        self,
        parent: tk.Frame,
        payload: ParsedPayload,
        pal: dict[str, str],
    ) -> None:
        """Render single quiet Wi-Fi security + masked password line with sleek Reveal link."""
        surface = pal["bg_surface"]
        fields = payload.fields or {}
        security = (
            fields.get("security") or fields.get("auth") or fields.get("encryption") or ""
        ).strip()
        password = fields.get("password") or fields.get("pass") or ""
        hidden = str(fields.get("hidden", "")).lower() == "true"

        sec_display = (
            self._tr("Открытая сеть", "Open network")
            if security.lower() in ("nopass", "none", "open")
            else (security or "WPA")
        )
        if hidden:
            sec_display += self._tr(" · Скрытая", " · Hidden")

        row = tk.Frame(parent, bg=surface)
        row.pack(fill="x", pady=(4, 0))

        tk.Label(
            row,
            text=sec_display,
            fg=pal["text_secondary"],
            bg=surface,
            font=ui_font(9.5, "normal"),
        ).pack(side="left")

        if password:
            tk.Label(
                row,
                text="  ·  ",
                fg=pal["text_muted"],
                bg=surface,
                font=ui_font(9.5, "normal"),
            ).pack(side="left")

            masked = "•" * min(12, max(6, len(password)))
            pw_lbl = tk.Label(
                row,
                text=_truncate(password, 26) if self._secret_revealed else masked,
                fg=pal["text_primary"] if self._secret_revealed else pal["text_secondary"],
                bg=surface,
                font=ui_font(9, "normal", mono=True),
                anchor="w",
            )
            pw_lbl.pack(side="left", fill="x", expand=True)

            toggle_lbl = tk.Label(
                row,
                text=self._tr(
                    "Скрыть" if self._secret_revealed else "Показать",
                    "Hide" if self._secret_revealed else "Reveal",
                ),
                fg=pal["text_secondary"],
                bg=surface,
                font=ui_font(9, "normal"),
                cursor="hand2",
                padx=4,
            )
            toggle_lbl.pack(side="right")

            def _toggle(_e: Any = None) -> None:
                self._secret_revealed = not self._secret_revealed
                if self._secret_revealed:
                    pw_lbl.configure(
                        text=_truncate(password, 26), fg=pal["text_primary"]
                    )
                    toggle_lbl.configure(text=self._tr("Скрыть", "Hide"))
                else:
                    pw_lbl.configure(text=masked, fg=pal["text_secondary"])
                    toggle_lbl.configure(text=self._tr("Показать", "Reveal"))

            toggle_lbl.bind("<Button-1>", _toggle)
            toggle_lbl.bind("<Enter>", lambda _e: toggle_lbl.configure(fg=pal["text_primary"]))
            toggle_lbl.bind("<Leave>", lambda _e: toggle_lbl.configure(fg=pal["text_secondary"]))

    def _build_risk_banner(
        self,
        parent: tk.Frame,
        payload: ParsedPayload,
        pal: dict[str, str],
    ) -> None:
        is_danger = payload.risk_level == "danger"
        bg = pal["accent_danger_soft"] if is_danger else pal["accent_caution_soft"]
        border = pal["accent_danger_border"] if is_danger else pal["accent_caution_border"]
        accent = pal["accent_danger"] if is_danger else pal["accent_caution"]

        heading = (
            self._tr("Опасный QR-код", "Dangerous QR code")
            if is_danger
            else self._tr("Проверьте перед открытием", "Verify before opening")
        )

        banner = tk.Frame(
            parent,
            bg=bg,
            highlightbackground=border,
            highlightthickness=1,
            padx=11,
            pady=8,
        )
        banner.pack(fill="x", pady=(10, 0))

        tk.Label(
            banner,
            text=heading,
            fg=accent,
            bg=bg,
            font=ui_font(9, "semibold"),
            anchor="w",
        ).pack(fill="x")

        reasons = payload.risk_reasons[:2] if payload.risk_reasons else []
        for reason in reasons:
            tk.Label(
                banner,
                text=reason,
                fg=pal["text_secondary"],
                bg=bg,
                font=ui_font(8.5, "normal"),
                anchor="w",
                justify="left",
                wraplength=self.HUD_WIDTH - 58,
            ).pack(fill="x", pady=(2, 0))

    # ------------------------------------------------------------------
    # Dragging, Hover Pause, Countdown & Keyboard Bindings
    # ------------------------------------------------------------------

    def _enable_drag(self, handle: tk.Widget, win: tk.Toplevel) -> None:
        def _start(e: tk.Event[Any]) -> None:
            self._drag_origin = (e.x_root - win.winfo_x(), e.y_root - win.winfo_y())

        def _move(e: tk.Event[Any]) -> None:
            if self._drag_origin is None:
                return
            nx = e.x_root - self._drag_origin[0]
            ny = e.y_root - self._drag_origin[1]
            _set_geometry_virtual(win, nx, ny, win.winfo_width(), win.winfo_height())

        def _end(_e: tk.Event[Any]) -> None:
            self._drag_origin = None

        handle.bind("<Button-1>", _start)
        handle.bind("<B1-Motion>", _move)
        handle.bind("<ButtonRelease-1>", _end)

    def _bind_hover_and_keys(self, win: tk.Toplevel) -> None:
        win.bind("<Enter>", lambda _e: self._set_hover(True))
        win.bind("<Leave>", lambda _e: self._refresh_hover_from_pointer())
        win.bind("<Escape>", lambda _e: self.hide())
        win.bind("<Return>", lambda _e: self._handle_primary())
        win.bind("<KP_Enter>", lambda _e: self._handle_primary())
        win.bind("<KeyPress-r>", lambda _e: self._handle_snip())
        win.bind("<KeyPress-R>", lambda _e: self._handle_snip())
        win.bind("<KeyPress-Cyrillic_ka>", lambda _e: self._handle_snip())
        win.bind("<KeyPress-Cyrillic_KA>", lambda _e: self._handle_snip())
        win.bind("<KeyPress-c>", lambda _e: self._handle_copy())
        win.bind("<KeyPress-C>", lambda _e: self._handle_copy())
        win.bind("<KeyPress-Cyrillic_es>", lambda _e: self._handle_copy())
        win.bind("<KeyPress-Cyrillic_ES>", lambda _e: self._handle_copy())
        win.bind("<KeyPress-h>", lambda _e: self._handle_history())
        win.bind("<KeyPress-H>", lambda _e: self._handle_history())
        win.bind("<KeyPress-Cyrillic_er>", lambda _e: self._handle_history())
        win.bind("<KeyPress-Cyrillic_ER>", lambda _e: self._handle_history())
        for digit in range(1, 10):
            win.bind(
                f"<KeyPress-{digit}>",
                lambda _e, idx=digit - 1: self._select_qr(idx),
            )

    def _set_hover(self, hovering: bool) -> None:
        self._hover_paused = hovering

    def _refresh_hover_from_pointer(self) -> bool:
        win = self._window
        if win is None:
            self._hover_paused = False
            return False
        try:
            if not win.winfo_exists():
                self._hover_paused = False
                return False
            px = win.winfo_pointerx()
            py = win.winfo_pointery()
            wx = win.winfo_rootx()
            wy = win.winfo_rooty()
            ww = win.winfo_width()
            wh = win.winfo_height()
            inside = wx <= px <= wx + ww and wy <= py <= wy + wh
            self._hover_paused = inside
            return inside
        except tk.TclError:
            self._hover_paused = False
            return False

    def _schedule_countdown_tick(self) -> None:
        if self._window is None or self._total_timeout_ms <= 0:
            return
        try:
            if not self._window.winfo_exists():
                self.hide()
                return
        except tk.TclError:
            self.hide()
            return

        hovering = self._refresh_hover_from_pointer()
        if not hovering:
            self._remaining_ms = max(0.0, self._remaining_ms - self.TICK_MS)

        self._update_progress_bar()

        if self._remaining_ms <= 0:
            self.hide()
            return

        try:
            self._tick_after_id = self.tk_root.after(
                self.TICK_MS, self._schedule_countdown_tick
            )
        except tk.TclError:
            self._tick_after_id = None

    def _update_progress_bar(self) -> None:
        canvas = self._progress_canvas
        bar_id = self._progress_bar_id
        if canvas is None or bar_id is None or self._total_timeout_ms <= 0:
            return
        try:
            width = max(1, int(canvas.winfo_width()))
            ratio = max(0.0, min(1.0, self._remaining_ms / self._total_timeout_ms))
            canvas.coords(bar_id, 0, 0, int(width * ratio), 2)
        except tk.TclError:
            pass

    # ------------------------------------------------------------------
    # Action Handlers
    # ------------------------------------------------------------------

    def _show_header_status(self, text: str, *, dot_color: str) -> None:
        wrap = self._status_wrap
        lbl = self._status_label
        dot_c = self._status_dot_canvas
        dot_id = self._status_dot_id
        if wrap is None or lbl is None:
            return
        try:
            if not wrap.winfo_exists():
                return
            lbl.configure(text=text)
            if dot_c is not None and dot_id is not None:
                dot_c.itemconfigure(dot_id, fill=dot_color)
            if not wrap.winfo_ismapped():
                wrap.pack(side="left")
        except tk.TclError:
            pass

    def _select_qr(self, index: int) -> None:
        if self._result is None:
            return
        count = min(len(self._result.detections), len(self._result.payloads))
        if index < 0 or index >= count or index == self._selected_index:
            return

        pos: tuple[int, int] | None = None
        if self._window is not None:
            try:
                if self._window.winfo_exists():
                    pos = (int(self._window.winfo_x()), int(self._window.winfo_y()))
            except tk.TclError:
                pos = None

        self._selected_index = index
        self._secret_revealed = False
        self._remaining_ms = self._total_timeout_ms
        self._build_result_window(preserve_position=pos)

        if self.on_select_index is not None:
            try:
                self.on_select_index(index)
            except Exception:
                pass

    def _handle_primary(self) -> None:
        pair = self._current_pair()
        if pair is None:
            return
        det, payload = pair
        pal = get_palette(self._theme())
        outcome = _invoke_flexible(self.on_primary, payload=payload, detection=det)
        ok = getattr(outcome, "ok", True) if outcome is not None else True
        if ok:
            self._show_header_status(
                self._tr("Выполнено", "Done"),
                dot_color=pal["accent_success"],
            )
            if payload.primary_action != "copy_text":
                try:
                    self._feedback_after_id = self.tk_root.after(220, self.hide)
                except tk.TclError:
                    self.hide()
        else:
            self._show_header_status(
                self._tr("Заблокировано" if payload.risk_level == "danger" else "Ошибка",
                         "Blocked" if payload.risk_level == "danger" else "Failed"),
                dot_color=pal["accent_danger"],
            )

    def _handle_copy(self) -> None:
        pair = self._current_pair()
        if pair is None:
            return
        _det, payload = pair
        pal = get_palette(self._theme())
        _invoke_flexible(self.on_copy, payload=payload, text=payload.raw)
        self._auto_copied = True
        self._show_header_status(
            self._tr("Скопировано", "Copied"),
            dot_color=pal["accent_success"],
        )
        self._remaining_ms = self._total_timeout_ms

    def _handle_snip(self) -> None:
        self.hide()
        if self.on_rescan_snip is not None:
            self.on_rescan_snip()

    def _handle_history(self) -> None:
        self.hide()
        if self.on_open_history is not None:
            self.on_open_history()
