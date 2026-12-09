"""Floating dark-glass ActionHUD and empty-scan toast for ScreenQR.

Displays decoded QR payloads in an ergonomic, monitor-clamped, zero-focus-steal
floating card with security banners, Wi-Fi password reveal toggle, SBP/bank fields,
multi-QR pill tabs (1..9), latency indicator, hover-paused auto-hide countdown,
and one-click / hotkey actions.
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

# Pure dark-glass visual palette
SURFACE_BG = "#0B0F17"
CARD_BG = "#131A26"
CARD_ELEVATED = "#1A2333"
BORDER_SUBTLE = "#243044"
EMERALD = "#10B981"
EMERALD_HOVER = "#059669"
EMERALD_BG = "#064E3B"
CYAN = "#22D3EE"
CYAN_BG = "#0E3A4A"
CAUTION = "#F59E0B"
CAUTION_HOVER = "#D97706"
CAUTION_BG = "#2A1E0B"
DANGER = "#EF4444"
DANGER_HOVER = "#DC2626"
DANGER_BG = "#2C1116"
TEXT_PRIMARY = "#F8FAFC"
TEXT_MUTED = "#94A3B8"
TEXT_DIM = "#64748B"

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

_KIND_META: dict[str, tuple[str, str, str, str]] = {
    # kind: (icon, label_ru, label_en, accent_hex)
    "url": ("🔗", "Ссылка", "URL", CYAN),
    "wifi": ("📶", "Wi-Fi", "Wi-Fi", EMERALD),
    "sbp": ("⚡", "СБП", "SBP Pay", EMERALD),
    "russian_bank": ("🏦", "Банк РФ", "Bank QR", EMERALD),
    "otp": ("🔐", "2FA / OTP", "2FA / OTP", CAUTION),
    "vcard": ("👤", "Контакт", "Contact", CYAN),
    "email": ("✉", "Почта", "Email", CYAN),
    "phone": ("📞", "Телефон", "Phone", EMERALD),
    "sms": ("💬", "SMS", "SMS", CYAN),
    "geo": ("📍", "Геопозиция", "Location", EMERALD),
    "messenger": ("✈", "Мессенджер", "Messenger", CYAN),
    "crypto": ("₿", "Крипто", "Crypto", CAUTION),
    "text": ("📝", "Текст", "Text", TEXT_MUTED),
}


def _ui_font() -> str:
    if sys.platform == "win32":
        return "Segoe UI"
    if sys.platform == "darwin":
        return "SF Pro Display"
    return "Ubuntu"


def _mono_font() -> str:
    if sys.platform == "win32":
        return "Consolas"
    if sys.platform == "darwin":
        return "Menlo"
    return "DejaVu Sans Mono"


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
        if is_64 and hasattr(user32, "GetWindowLongPtrW") and hasattr(user32, "SetWindowLongPtrW"):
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


def _extract_domain(payload: ParsedPayload) -> str:
    for key in ("domain", "host", "hostname"):
        val = payload.fields.get(key)
        if val:
            return str(val)
    try:
        parsed = urlparse(payload.raw.strip())
        if parsed.netloc:
            return parsed.netloc
    except Exception:
        pass
    return ""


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
        # Used for on_copy: pass str by default, or ParsedPayload if parameter clearly expects it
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


class ActionHUD:
    """Floating dark-glass QR result card and compact empty-scan toast.

    Callback contracts:
    - ``on_primary(payload: ParsedPayload)``
    - ``on_copy(text: str)`` (also tolerates ``on_copy(payload: ParsedPayload)``)
    - ``on_rescan_snip()``
    - ``on_open_history()``
    - optional ``on_select_index(index: int)`` when user switches multi-QR tabs
    """

    HUD_WIDTH = 424
    TOAST_WIDTH = 392
    TOAST_DURATION_MS = 2500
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

        self._font = _ui_font()
        self._mono = _mono_font()

        self._window: tk.Toplevel | None = None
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
        self._status_pill_label: tk.Label | None = None
        self._drag_origin: tuple[int, int] | None = None

    def update_config(self, config: AppConfig) -> None:
        self.config = config

    @property
    def selected_index(self) -> int:
        return self._selected_index

    def _lang(self) -> str:
        raw = getattr(self.config, "language", "ru")
        return "en" if str(raw).lower().startswith("en") else "ru"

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
        """Show floating dark-glass action card for one or more decoded QR codes."""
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
        total_ms: float,
    ) -> None:
        """Show compact 2.5s dark-glass toast when no QR code was detected."""
        self.hide()
        self._cursor_pos = _normalize_point(cursor_pos)
        self._total_timeout_ms = float(self.TOAST_DURATION_MS)
        self._remaining_ms = self._total_timeout_ms
        self._hover_paused = False

        try:
            win = tk.Toplevel(self.tk_root)
            win.withdraw()
            win.overrideredirect(True)
            win.configure(bg=BORDER_SUBTLE)
            try:
                win.attributes("-topmost", True)
            except tk.TclError:
                pass
            try:
                win.attributes("-alpha", 0.96)
            except tk.TclError:
                pass

            shell = tk.Frame(win, bg=SURFACE_BG, bd=0, highlightthickness=0)
            shell.pack(fill="both", expand=True, padx=1, pady=1)

            # Subtle cyan top hairline
            tk.Frame(shell, bg=CYAN, height=2).pack(fill="x")

            body = tk.Frame(shell, bg=SURFACE_BG, padx=12, pady=10)
            body.pack(fill="both", expand=True)

            top_row = tk.Frame(body, bg=SURFACE_BG)
            top_row.pack(fill="x")

            msg = self._tr(
                "QR-код не найден — нажмите R для области",
                "No QR code found — press R to snip region",
            )
            tk.Label(
                top_row,
                text="◎",
                fg=CYAN,
                bg=SURFACE_BG,
                font=(self._font, 11, "bold"),
            ).pack(side="left", padx=(0, 8))

            tk.Label(
                top_row,
                text=msg,
                fg=TEXT_PRIMARY,
                bg=SURFACE_BG,
                font=(self._font, 9, "bold"),
                anchor="w",
                justify="left",
                wraplength=260,
            ).pack(side="left", fill="x", expand=True)

            latency_text = f"⚡ {max(1, int(round(total_ms)))} ms"
            tk.Label(
                top_row,
                text=latency_text,
                fg=TEXT_MUTED,
                bg=CARD_BG,
                font=(self._font, 8),
                padx=6,
                pady=2,
            ).pack(side="left", padx=(6, 4))

            close_lbl = tk.Label(
                top_row,
                text="✕",
                fg=TEXT_MUTED,
                bg=SURFACE_BG,
                font=(self._font, 9, "bold"),
                cursor="hand2",
                padx=4,
            )
            close_lbl.pack(side="right")
            close_lbl.bind("<Button-1>", lambda _e: self.hide())
            close_lbl.bind("<Enter>", lambda _e: close_lbl.configure(fg=TEXT_PRIMARY))
            close_lbl.bind("<Leave>", lambda _e: close_lbl.configure(fg=TEXT_MUTED))

            # Action strip with clickable "Выделить область" button
            action_row = tk.Frame(body, bg=SURFACE_BG)
            action_row.pack(fill="x", pady=(8, 0))

            snip_btn = self._make_button(
                action_row,
                text=self._tr("✂ Выделить область  [R]", "✂ Select region  [R]"),
                bg=EMERALD,
                hover_bg=EMERALD_HOVER,
                fg="#031510",
                bold=True,
                command=self._handle_snip,
                padx=12,
                pady=5,
            )
            snip_btn.pack(side="left")

            # Thin countdown progress bar
            self._progress_canvas = tk.Canvas(
                shell,
                height=2,
                bg=CARD_BG,
                highlightthickness=0,
                bd=0,
            )
            self._progress_canvas.pack(fill="x")
            self._progress_bar_id = self._progress_canvas.create_rectangle(
                0, 0, self.TOAST_WIDTH, 2, fill=CYAN, outline=""
            )

            self._bind_hover_and_keys(win, include_result_keys=False)
            self._window = win
            self._place_and_show(win, min_width=self.TOAST_WIDTH)
            self._schedule_countdown_tick()
        except tk.TclError:
            self.hide()

    def hide(self) -> None:
        """Immediately hide and clean up active HUD/toast windows and timers."""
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
        self._status_pill_label = None
        self._drag_origin = None

    # ------------------------------------------------------------------
    # Result Card Construction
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

        # Destroy existing card frame cleanly when switching tabs
        old_win = self._window
        if old_win is not None:
            try:
                if old_win.winfo_exists():
                    old_win.destroy()
            except tk.TclError:
                pass
            self._window = None

        risk = payload.risk_level
        if risk == "danger":
            accent_color = DANGER
            border_color = DANGER
        elif risk == "caution":
            accent_color = CAUTION
            border_color = CAUTION
        else:
            accent_color = EMERALD
            border_color = BORDER_SUBTLE

        try:
            win = tk.Toplevel(self.tk_root)
            win.withdraw()
            win.overrideredirect(True)
            win.configure(bg=border_color)
            try:
                win.attributes("-topmost", True)
            except tk.TclError:
                pass
            try:
                win.attributes("-alpha", 0.97)
            except tk.TclError:
                pass

            shell = tk.Frame(win, bg=SURFACE_BG, bd=0, highlightthickness=0)
            shell.pack(fill="both", expand=True, padx=1, pady=1)

            # Top accent hairline bar
            tk.Frame(shell, bg=accent_color, height=3).pack(fill="x")

            content_wrap = tk.Frame(shell, bg=SURFACE_BG, padx=14, pady=12)
            content_wrap.pack(fill="both", expand=True)

            # 1) Header row (kind badge, auto-copied badge, latency pill, close button)
            header = tk.Frame(content_wrap, bg=SURFACE_BG)
            header.pack(fill="x")
            self._enable_drag(header, win)

            kind_icon, label_ru, label_en, kind_color = _KIND_META.get(
                payload.kind, ("📝", "Текст", "Text", TEXT_MUTED)
            )
            kind_label = label_en if self._lang() == "en" else label_ru

            badge = tk.Frame(
                header,
                bg=CARD_BG,
                highlightbackground=kind_color,
                highlightthickness=1,
            )
            badge.pack(side="left")
            tk.Label(
                badge,
                text=f"{kind_icon} {kind_label}",
                fg=kind_color,
                bg=CARD_BG,
                font=(self._font, 8, "bold"),
                padx=8,
                pady=2,
            ).pack()

            # Right side status pills
            close_btn = tk.Label(
                header,
                text="✕",
                fg=TEXT_MUTED,
                bg=SURFACE_BG,
                font=(self._font, 10, "bold"),
                cursor="hand2",
                padx=4,
            )
            close_btn.pack(side="right", padx=(6, 0))
            close_btn.bind("<Button-1>", lambda _e: self.hide())
            close_btn.bind("<Enter>", lambda _e: close_btn.configure(fg=TEXT_PRIMARY))
            close_btn.bind("<Leave>", lambda _e: close_btn.configure(fg=TEXT_MUTED))

            latency_ms = max(1, int(round(self._result.total_ms)))
            tk.Label(
                header,
                text=f"⚡ {latency_ms} ms",
                fg=CYAN,
                bg=CARD_BG,
                font=(self._font, 8, "bold"),
                padx=7,
                pady=2,
            ).pack(side="right", padx=(4, 0))

            status_text = (
                self._tr("✓ Скопировано", "✓ Copied") if self._auto_copied else ""
            )
            status_lbl = tk.Label(
                header,
                text=status_text,
                fg=EMERALD,
                bg=EMERALD_BG if status_text else SURFACE_BG,
                font=(self._font, 8, "bold"),
                padx=7 if status_text else 0,
                pady=2 if status_text else 0,
            )
            status_lbl.pack(side="right", padx=(4, 0))
            self._status_pill_label = status_lbl

            # 2) Multi-QR pill tabs (1..9) when multiple QRs were detected
            total_qrs = min(len(self._result.detections), len(self._result.payloads))
            if total_qrs > 1:
                tabs_row = tk.Frame(content_wrap, bg=SURFACE_BG)
                tabs_row.pack(fill="x", pady=(10, 0))

                tk.Label(
                    tabs_row,
                    text=self._tr(f"Найдено {total_qrs}:", f"Found {total_qrs}:"),
                    fg=TEXT_MUTED,
                    bg=SURFACE_BG,
                    font=(self._font, 8),
                ).pack(side="left", padx=(0, 6))

                shown = min(9, total_qrs)
                for idx in range(shown):
                    p_i = self._result.payloads[idx]
                    icon_i = _KIND_META.get(p_i.kind, ("📝", "", "", TEXT_MUTED))[0]
                    active = idx == self._selected_index
                    tab_bg = EMERALD_BG if active else CARD_BG
                    tab_fg = TEXT_PRIMARY if active else TEXT_MUTED
                    tab_border = EMERALD if active else BORDER_SUBTLE

                    tab_frame = tk.Frame(
                        tabs_row,
                        bg=tab_bg,
                        highlightbackground=tab_border,
                        highlightthickness=1,
                        cursor="hand2",
                    )
                    tab_frame.pack(side="left", padx=(0, 4))

                    tab_text = f"{idx + 1} {icon_i}" if shown <= 6 else f"{idx + 1}"
                    tab_lbl = tk.Label(
                        tab_frame,
                        text=tab_text,
                        fg=tab_fg,
                        bg=tab_bg,
                        font=(self._font, 8, "bold"),
                        padx=7,
                        pady=2,
                        cursor="hand2",
                    )
                    tab_lbl.pack()
                    tab_frame.bind("<Button-1>", lambda _e, i=idx: self._select_qr(i))
                    tab_lbl.bind("<Button-1>", lambda _e, i=idx: self._select_qr(i))

            # 3) Security risk banner when caution / danger
            if risk in ("caution", "danger"):
                self._build_risk_banner(content_wrap, payload)

            # 4) Main dark-glass info card (title, subtitle, smart kind fields)
            card = tk.Frame(
                content_wrap,
                bg=CARD_BG,
                highlightbackground=BORDER_SUBTLE,
                highlightthickness=1,
                padx=12,
                pady=10,
            )
            card.pack(fill="x", pady=(10, 0))

            tk.Label(
                card,
                text=_truncate(payload.title or payload.raw, 120),
                fg=TEXT_PRIMARY,
                bg=CARD_BG,
                font=(self._font, 11, "bold"),
                anchor="w",
                justify="left",
                wraplength=self.HUD_WIDTH - 56,
            ).pack(fill="x")

            if payload.subtitle:
                tk.Label(
                    card,
                    text=_truncate(payload.subtitle, 160),
                    fg=TEXT_MUTED,
                    bg=CARD_BG,
                    font=(self._font, 9),
                    anchor="w",
                    justify="left",
                    wraplength=self.HUD_WIDTH - 56,
                ).pack(fill="x", pady=(3, 0))

            self._build_payload_fields(card, payload)

            # 5) Action CTA & secondary ergonomic buttons
            cta_row = tk.Frame(content_wrap, bg=SURFACE_BG)
            cta_row.pack(fill="x", pady=(12, 0))

            if risk == "danger":
                cta_bg, cta_hover, cta_fg = DANGER, DANGER_HOVER, TEXT_PRIMARY
            elif risk == "caution":
                cta_bg, cta_hover, cta_fg = CAUTION, CAUTION_HOVER, "#1A1204"
            else:
                cta_bg, cta_hover, cta_fg = EMERALD, EMERALD_HOVER, "#031510"

            primary_caption = payload.primary_label or self._tr("Выполнить", "Open")
            primary_btn = self._make_button(
                cta_row,
                text=f"{primary_caption}   [Enter]",
                bg=cta_bg,
                hover_bg=cta_hover,
                fg=cta_fg,
                bold=True,
                command=self._handle_primary,
                padx=14,
                pady=7,
            )
            primary_btn.pack(fill="x")

            sec_row = tk.Frame(content_wrap, bg=SURFACE_BG)
            sec_row.pack(fill="x", pady=(8, 0))

            copy_btn = self._make_button(
                sec_row,
                text=self._tr("Копировать [C]", "Copy [C]"),
                bg=CARD_BG,
                hover_bg=CARD_ELEVATED,
                fg=TEXT_PRIMARY,
                border=BORDER_SUBTLE,
                command=self._handle_copy,
            )
            copy_btn.pack(side="left", fill="x", expand=True, padx=(0, 5))

            snip_btn = self._make_button(
                sec_row,
                text=self._tr("Область [R]", "Snip [R]"),
                bg=CARD_BG,
                hover_bg=CARD_ELEVATED,
                fg=TEXT_PRIMARY,
                border=BORDER_SUBTLE,
                command=self._handle_snip,
            )
            snip_btn.pack(side="left", fill="x", expand=True, padx=(0, 5))

            hist_btn = self._make_button(
                sec_row,
                text=self._tr("История [H]", "History [H]"),
                bg=CARD_BG,
                hover_bg=CARD_ELEVATED,
                fg=TEXT_PRIMARY,
                border=BORDER_SUBTLE,
                command=self._handle_history,
            )
            hist_btn.pack(side="left", fill="x", expand=True, padx=(0, 5))

            esc_btn = self._make_button(
                sec_row,
                text="Esc",
                bg=CARD_BG,
                hover_bg=CARD_ELEVATED,
                fg=TEXT_MUTED,
                border=BORDER_SUBTLE,
                command=self.hide,
                padx=8,
            )
            esc_btn.pack(side="left")

            # 6) Subtle bottom auto-hide progress bar
            self._progress_canvas = tk.Canvas(
                shell,
                height=2,
                bg=CARD_BG,
                highlightthickness=0,
                bd=0,
            )
            self._progress_canvas.pack(fill="x")
            self._progress_bar_id = self._progress_canvas.create_rectangle(
                0, 0, self.HUD_WIDTH, 2, fill=accent_color, outline=""
            )

            self._bind_hover_and_keys(win, include_result_keys=True)
            self._window = win
            self._place_and_show(
                win,
                min_width=self.HUD_WIDTH,
                fixed_pos=preserve_position,
            )
        except tk.TclError:
            self.hide()

    def _build_risk_banner(self, parent: tk.Frame, payload: ParsedPayload) -> None:
        is_danger = payload.risk_level == "danger"
        bg = DANGER_BG if is_danger else CAUTION_BG
        accent = DANGER if is_danger else CAUTION
        heading = (
            self._tr("⛔ Опасный QR-код", "⛔ Dangerous QR detected")
            if is_danger
            else self._tr("⚠ Проверьте перед открытием", "⚠ Caution — verify before opening")
        )

        banner = tk.Frame(
            parent,
            bg=bg,
            highlightbackground=accent,
            highlightthickness=1,
        )
        banner.pack(fill="x", pady=(10, 0))

        tk.Frame(banner, bg=accent, width=3).pack(side="left", fill="y")

        inner = tk.Frame(banner, bg=bg, padx=10, pady=7)
        inner.pack(side="left", fill="both", expand=True)

        tk.Label(
            inner,
            text=heading,
            fg=accent,
            bg=bg,
            font=(self._font, 9, "bold"),
            anchor="w",
        ).pack(fill="x")

        reasons = payload.risk_reasons[:3] if payload.risk_reasons else []
        for reason in reasons:
            tk.Label(
                inner,
                text=f"• {reason}",
                fg=TEXT_PRIMARY,
                bg=bg,
                font=(self._font, 8),
                anchor="w",
                justify="left",
                wraplength=self.HUD_WIDTH - 64,
            ).pack(fill="x", pady=(2, 0))

    def _build_payload_fields(self, card: tk.Frame, payload: ParsedPayload) -> None:
        fields = payload.fields or {}

        if payload.kind == "wifi":
            self._render_wifi_fields(card, fields)
            return

        if payload.kind in ("sbp", "russian_bank"):
            self._render_payment_fields(card, fields, payload)
            return

        if payload.kind in ("url", "messenger"):
            domain = _extract_domain(payload)
            if domain:
                row = tk.Frame(card, bg=CARD_BG)
                row.pack(fill="x", pady=(8, 0))
                tk.Label(
                    row,
                    text=self._tr("Домен", "Domain"),
                    fg=TEXT_DIM,
                    bg=CARD_BG,
                    font=(self._font, 8),
                ).pack(side="left")
                tk.Label(
                    row,
                    text=domain,
                    fg=CYAN if payload.risk_level == "safe" else CAUTION,
                    bg=SURFACE_BG,
                    font=(self._mono, 9, "bold"),
                    padx=7,
                    pady=2,
                ).pack(side="left", padx=(8, 0))
            return

        if payload.kind == "otp":
            self._render_otp_fields(card, fields)
            return

        # Generic compact structured fields (up to 4 entries)
        shown = 0
        for key, value in fields.items():
            if not value or shown >= 4:
                continue
            self._add_kv_row(card, str(key).capitalize(), _truncate(str(value), 80))
            shown += 1

    def _render_wifi_fields(self, card: tk.Frame, fields: dict[str, str]) -> None:
        ssid = fields.get("ssid") or fields.get("SSID") or ""
        security = fields.get("security") or fields.get("auth") or fields.get("encryption") or ""
        password = fields.get("password") or fields.get("pass") or ""

        if ssid:
            self._add_kv_row(card, self._tr("Сеть", "Network"), ssid, value_color=TEXT_PRIMARY)
        if security:
            self._add_kv_row(card, self._tr("Защита", "Security"), security, value_color=CYAN)

        if password:
            row = tk.Frame(card, bg=CARD_BG)
            row.pack(fill="x", pady=(6, 0))

            tk.Label(
                row,
                text=self._tr("Пароль", "Password"),
                fg=TEXT_DIM,
                bg=CARD_BG,
                font=(self._font, 8),
                width=9,
                anchor="w",
            ).pack(side="left")

            masked = "•" * min(14, max(6, len(password)))
            pw_lbl = tk.Label(
                row,
                text=password if self._secret_revealed else masked,
                fg=EMERALD if self._secret_revealed else TEXT_MUTED,
                bg=SURFACE_BG,
                font=(self._mono, 9),
                padx=7,
                pady=2,
                anchor="w",
            )
            pw_lbl.pack(side="left", fill="x", expand=True, padx=(4, 6))

            toggle_btn = tk.Label(
                row,
                text=self._tr(
                    "Скрыть" if self._secret_revealed else "Показать",
                    "Hide" if self._secret_revealed else "Reveal",
                ),
                fg=CYAN,
                bg=CARD_ELEVATED,
                font=(self._font, 8, "bold"),
                padx=7,
                pady=2,
                cursor="hand2",
            )
            toggle_btn.pack(side="right")

            def _toggle(_e: Any = None) -> None:
                self._secret_revealed = not self._secret_revealed
                if self._secret_revealed:
                    pw_lbl.configure(text=password, fg=EMERALD)
                    toggle_btn.configure(text=self._tr("Скрыть", "Hide"))
                else:
                    pw_lbl.configure(text=masked, fg=TEXT_MUTED)
                    toggle_btn.configure(text=self._tr("Показать", "Reveal"))

            toggle_btn.bind("<Button-1>", _toggle)

    def _render_payment_fields(
        self,
        card: tk.Frame,
        fields: dict[str, str],
        payload: ParsedPayload,
    ) -> None:
        recipient = (
            fields.get("recipient")
            or fields.get("name")
            or fields.get("Name")
            or fields.get("payee")
            or ""
        )
        amount = (
            fields.get("amount")
            or fields.get("sum")
            or fields.get("Sum")
            or ""
        )
        purpose = fields.get("purpose") or fields.get("Purpose") or ""
        bank = (
            fields.get("bank_name")
            or fields.get("bank")
            or fields.get("BankName")
            or fields.get("bank_id")
            or ""
        )

        if amount:
            self._add_kv_row(
                card,
                self._tr("Сумма", "Amount"),
                amount,
                value_color=EMERALD,
                bold_value=True,
            )
        if recipient:
            self._add_kv_row(
                card,
                self._tr("Получатель", "Recipient"),
                _truncate(recipient, 72),
                value_color=TEXT_PRIMARY,
            )
        if bank:
            self._add_kv_row(card, self._tr("Банк", "Bank"), _truncate(bank, 60), value_color=CYAN)
        if purpose:
            self._add_kv_row(
                card,
                self._tr("Назначение", "Purpose"),
                _truncate(purpose, 84),
                value_color=TEXT_MUTED,
            )
        if not (amount or recipient or bank or purpose):
            domain = _extract_domain(payload)
            if domain:
                self._add_kv_row(card, self._tr("Сервис", "Service"), domain, value_color=CYAN)

    def _render_otp_fields(self, card: tk.Frame, fields: dict[str, str]) -> None:
        issuer = fields.get("issuer") or ""
        account = fields.get("account") or fields.get("label") or ""
        masked = fields.get("secret_masked") or ""
        if issuer:
            self._add_kv_row(card, self._tr("Сервис", "Issuer"), issuer, value_color=TEXT_PRIMARY)
        if account:
            self._add_kv_row(card, self._tr("Аккаунт", "Account"), account, value_color=CYAN)
        secret_display = (
            f"{masked}  •  " + self._tr("конфиденциально", "sensitive")
            if masked
            else self._tr("Скрыт (конфиденциально)", "Masked (sensitive)")
        )
        self._add_kv_row(
            card,
            self._tr("Секрет", "Secret"),
            secret_display,
            value_color=CAUTION,
        )

    def _add_kv_row(
        self,
        parent: tk.Frame,
        label: str,
        value: str,
        *,
        value_color: str = TEXT_PRIMARY,
        bold_value: bool = False,
    ) -> None:
        row = tk.Frame(parent, bg=CARD_BG)
        row.pack(fill="x", pady=(6, 0))
        tk.Label(
            row,
            text=label,
            fg=TEXT_DIM,
            bg=CARD_BG,
            font=(self._font, 8),
            width=11,
            anchor="w",
        ).pack(side="left")
        tk.Label(
            row,
            text=value,
            fg=value_color,
            bg=CARD_BG,
            font=(self._font, 9, "bold" if bold_value else "normal"),
            anchor="w",
            justify="left",
            wraplength=self.HUD_WIDTH - 140,
        ).pack(side="left", fill="x", expand=True)

    # ------------------------------------------------------------------
    # Button Factory, Dragging & Placement
    # ------------------------------------------------------------------

    def _make_button(
        self,
        parent: tk.Misc,
        *,
        text: str,
        bg: str,
        hover_bg: str,
        fg: str,
        command: Callable[[], None],
        border: str | None = None,
        bold: bool = False,
        padx: int = 10,
        pady: int = 6,
    ) -> tk.Frame:
        frame = tk.Frame(
            parent,
            bg=bg,
            highlightbackground=border or bg,
            highlightthickness=1 if border else 0,
            cursor="hand2",
        )
        lbl = tk.Label(
            frame,
            text=text,
            fg=fg,
            bg=bg,
            font=(self._font, 9, "bold" if bold else "normal"),
            padx=padx,
            pady=pady,
            cursor="hand2",
        )
        lbl.pack(fill="both", expand=True)

        def _enter(_e: Any) -> None:
            frame.configure(bg=hover_bg)
            lbl.configure(bg=hover_bg)

        def _leave(_e: Any) -> None:
            frame.configure(bg=bg)
            lbl.configure(bg=bg)

        def _click(_e: Any) -> None:
            command()

        for widget in (frame, lbl):
            widget.bind("<Enter>", _enter)
            widget.bind("<Leave>", _leave)
            widget.bind("<Button-1>", _click)
        return frame

    def _enable_drag(self, handle: tk.Widget, win: tk.Toplevel) -> None:
        def _start(e: tk.Event) -> None:
            self._drag_origin = (e.x_root - win.winfo_x(), e.y_root - win.winfo_y())

        def _move(e: tk.Event) -> None:
            if self._drag_origin is None:
                return
            nx = e.x_root - self._drag_origin[0]
            ny = e.y_root - self._drag_origin[1]
            _set_geometry_virtual(win, nx, ny, win.winfo_width(), win.winfo_height())

        def _end(_e: tk.Event) -> None:
            self._drag_origin = None

        handle.bind("<Button-1>", _start)
        handle.bind("<B1-Motion>", _move)
        handle.bind("<ButtonRelease-1>", _end)

    def _place_and_show(
        self,
        win: tk.Toplevel,
        *,
        min_width: int,
        fixed_pos: tuple[int, int] | None = None,
    ) -> None:
        win.update_idletasks()
        w = max(min_width, int(win.winfo_reqwidth()))
        h = max(64, int(win.winfo_reqheight()))

        work_area = _get_work_area(self.tk_root, self._cursor_pos)
        wa_left, wa_top, wa_w, wa_h = work_area

        if fixed_pos is not None:
            raw_x, raw_y = fixed_pos
        else:
            # Prefer slightly offset down-right from cursor; flip above/left if near edges
            offset = 20
            raw_x = self._cursor_pos.x + offset
            raw_y = self._cursor_pos.y + offset
            if raw_x + w + 14 > wa_left + wa_w:
                raw_x = self._cursor_pos.x - w - offset
            if raw_y + h + 14 > wa_top + wa_h:
                raw_y = self._cursor_pos.y - h - offset

        x, y = clamp_rect_to_work_area(raw_x, raw_y, w, h, work_area, margin=14)
        _set_geometry_virtual(win, x, y, w, h)
        win.update_idletasks()
        _win32_style_hud(win, x=x, y=y, width=w, height=h, no_activate=True, show=False)
        win.deiconify()
        _win32_style_hud(win, x=x, y=y, width=w, height=h, no_activate=True, show=True)

    # ------------------------------------------------------------------
    # Hover Pause, Countdown & Keyboard Bindings
    # ------------------------------------------------------------------

    def _bind_hover_and_keys(self, win: tk.Toplevel, *, include_result_keys: bool) -> None:
        win.bind("<Enter>", lambda _e: self._set_hover(True))
        win.bind("<Leave>", lambda _e: self._refresh_hover_from_pointer())
        win.bind("<Escape>", lambda _e: self.hide())
        win.bind("<KeyPress-r>", lambda _e: self._handle_snip())
        win.bind("<KeyPress-R>", lambda _e: self._handle_snip())
        win.bind("<KeyPress-Cyrillic_ka>", lambda _e: self._handle_snip())
        win.bind("<KeyPress-Cyrillic_KA>", lambda _e: self._handle_snip())

        if include_result_keys:
            win.bind("<Return>", lambda _e: self._handle_primary())
            win.bind("<KP_Enter>", lambda _e: self._handle_primary())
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

        # Re-check live pointer bounds to avoid false child-widget <Leave> unpausing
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

    def _flash_status_pill(self, text: str, fg: str = EMERALD, bg: str = EMERALD_BG) -> None:
        lbl = self._status_pill_label
        if lbl is None:
            return
        try:
            if lbl.winfo_exists():
                lbl.configure(text=text, fg=fg, bg=bg, padx=7, pady=2)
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
        outcome = _invoke_flexible(self.on_primary, payload=payload, detection=det)
        ok = getattr(outcome, "ok", True) if outcome is not None else True
        if ok:
            self._flash_status_pill(
                self._tr("✓ Выполнено", "✓ Done"),
                fg=EMERALD,
                bg=EMERALD_BG,
            )
            # Hide shortly after executing primary action unless user is inspecting text
            if payload.primary_action != "copy_text":
                try:
                    self._feedback_after_id = self.tk_root.after(220, self.hide)
                except tk.TclError:
                    self.hide()
        else:
            self._flash_status_pill(
                self._tr("⚠ Ошибка", "⚠ Failed"),
                fg=DANGER,
                bg=DANGER_BG,
            )

    def _handle_copy(self) -> None:
        pair = self._current_pair()
        if pair is None:
            return
        _det, payload = pair
        _invoke_flexible(self.on_copy, payload=payload, text=payload.raw)
        self._auto_copied = True
        self._flash_status_pill(self._tr("✓ Скопировано", "✓ Copied"))
        self._remaining_ms = self._total_timeout_ms

    def _handle_snip(self) -> None:
        self.hide()
        if self.on_rescan_snip is not None:
            self.on_rescan_snip()

    def _handle_history(self) -> None:
        self.hide()
        if self.on_open_history is not None:
            self.on_open_history()
