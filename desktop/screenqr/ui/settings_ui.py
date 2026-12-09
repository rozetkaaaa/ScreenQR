"""Quiet Glass Settings, Scan History, Mobile Pairing, and Test QR windows for ScreenQR."""

from __future__ import annotations

from datetime import datetime
import inspect
import logging
import sys
import threading
import tkinter as tk
from typing import Any, Callable

from PIL import Image, ImageDraw, ImageTk
import qrcode
from qrcode.constants import ERROR_CORRECT_M

from screenqr import __app_name__, __default_pwa_url__, __version__
from screenqr.companion.server import CompanionServer
from screenqr.contracts import ActionOutcome, AppConfig, AutostartStatus, HistoryEntry, UpdateInfo
from screenqr.core.i18n import t
from screenqr.ui.theme import (
    LAYOUT,
    MinimalToggle,
    PillButton,
    SegmentedTabs,
    THEME_DARK,
    apply_native_window_chrome,
    draw_rounded_rect,
    get_palette,
    normalize_theme,
    ui_font,
)

logger = logging.getLogger(__name__)

# Canonical Quiet Glass dark defaults (kept as module constants for compatibility)
BG_SURFACE = THEME_DARK["bg_canvas"]
BG_CARD = THEME_DARK["bg_surface"]
BG_ELEVATED = THEME_DARK["bg_elevated"]
BG_HOVER = THEME_DARK["bg_hover"]
BORDER_SUBTLE = THEME_DARK["border_subtle"]
TEXT_PRIMARY = THEME_DARK["text_primary"]
TEXT_SECONDARY = THEME_DARK["text_secondary"]
TEXT_MUTED = THEME_DARK["text_muted"]

TEST_QR_URL: str = __default_pwa_url__
TEST_QR_WIFI: str = "WIFI:T:WPA;S:ScreenQR_Demo_5G;P:FastScan2026;;"


def _ui_font(size: int | float = 10, weight: str = "normal") -> tuple[str, int, str]:
    return ui_font(size, weight=weight, mono=False)


def _mono_font(size: int | float = 10, weight: str = "normal") -> tuple[str, int, str]:
    return ui_font(size, weight=weight, mono=True)


def render_pairing_qr_image(
    url: str,
    target_size: int = 216,
    *,
    theme: str = "dark",
) -> Image.Image:
    """Render a crisp Quiet Glass scannable pairing QR card as a PIL RGB image."""
    size = max(128, int(target_size))
    qr = qrcode.QRCode(
        version=None,
        error_correction=ERROR_CORRECT_M,
        box_size=8,
        border=4,
    )
    qr.add_data(url)
    qr.make(fit=True)
    qr_img = qr.make_image(fill_color="#0C0D10", back_color="#FFFFFF").convert("RGB")

    pad = 8
    inner_size = max(112, size - pad * 2)
    qr_resized = qr_img.resize((inner_size, inner_size), Image.Resampling.NEAREST)

    card = Image.new("RGB", (size, size), "#FFFFFF")
    card.paste(qr_resized, (pad, pad))

    outline = "#E4E7EC" if normalize_theme(theme) == "light" else "#D1D5DB"
    ImageDraw.Draw(card).rectangle([0, 0, size - 1, size - 1], outline=outline, width=1)
    return card


def render_test_qr_images(target_size: int = 224) -> tuple[Image.Image, Image.Image]:
    """Render two crisp Quiet Glass test QR cards: standard URL QR and dark-mode inverted Wi-Fi QR."""
    size = max(140, int(target_size))
    pad = 8
    inner_size = max(120, size - pad * 2)

    # 1. Standard high-contrast URL QR (obsidian modules on clean white quiet zone)
    qr_std = qrcode.QRCode(
        version=None,
        error_correction=ERROR_CORRECT_M,
        box_size=8,
        border=4,
    )
    qr_std.add_data(TEST_QR_URL)
    qr_std.make(fit=True)
    std_raw = qr_std.make_image(fill_color="#0C0D10", back_color="#FFFFFF").convert("RGB")
    std_resized = std_raw.resize((inner_size, inner_size), Image.Resampling.NEAREST)
    std_card = Image.new("RGB", (size, size), "#FFFFFF")
    std_card.paste(std_resized, (pad, pad))
    ImageDraw.Draw(std_card).rectangle([0, 0, size - 1, size - 1], outline="#E4E7EC", width=1)

    # 2. Dark-mode inverted Wi-Fi QR (crisp white modules on obsidian quiet zone)
    qr_inv = qrcode.QRCode(
        version=None,
        error_correction=ERROR_CORRECT_M,
        box_size=8,
        border=4,
    )
    qr_inv.add_data(TEST_QR_WIFI)
    qr_inv.make(fit=True)
    inv_raw = qr_inv.make_image(fill_color="#F3F4F6", back_color="#0C0D10").convert("RGB")
    inv_resized = inv_raw.resize((inner_size, inner_size), Image.Resampling.NEAREST)
    inv_card = Image.new("RGB", (size, size), "#0C0D10")
    inv_card.paste(inv_resized, (pad, pad))
    ImageDraw.Draw(inv_card).rectangle([0, 0, size - 1, size - 1], outline="#242832", width=1)

    return std_card, inv_card


def _pretty_hotkey(spec: str) -> str:
    parts = [p.strip() for p in (spec or "").split("+") if p.strip()]
    out: list[str] = []
    for part in parts:
        low = part.lower()
        if low in ("ctrl", "control"):
            out.append("Ctrl")
        elif low in ("cmd", "command", "super", "win"):
            out.append("Cmd")
        elif low in ("alt", "option"):
            out.append("Alt")
        elif low == "shift":
            out.append("Shift")
        else:
            out.append(part.upper() if len(part) <= 3 else part.capitalize())
    return "+".join(out)


def _apply_window_icon(win: tk.Toplevel | tk.Tk) -> None:
    try:
        from screenqr.ui.tray import create_tray_icon_image

        icon_photo = ImageTk.PhotoImage(create_tray_icon_image(size=32, state="idle"), master=win)
        win.iconphoto(False, icon_photo)
        win._screenqr_icon_ref = icon_photo  # type: ignore[attr-defined]
    except Exception:
        pass


class _MinimalScrollbar(tk.Canvas):
    """Subtle Quiet Glass pill scrollbar replacing retro light-grey Windows scrollbars."""

    def __init__(
        self,
        master: tk.Misc,
        command: Callable[..., Any],
        *,
        theme: str = "dark",
        width: int = 8,
    ) -> None:
        self._command = command
        self._theme = normalize_theme(theme)
        self._palette = get_palette(self._theme)
        self._first = 0.0
        self._last = 1.0
        self._hovered = False
        self._dragging = False
        self._drag_offset = 0.0

        super().__init__(
            master,
            width=width,
            bg=self._palette["bg_canvas"],
            highlightthickness=0,
            bd=0,
            relief=tk.FLAT,
            takefocus=0,
        )
        self.bind("<Configure>", lambda _e: self._redraw(), add="+")
        self.bind("<Enter>", self._on_enter, add="+")
        self.bind("<Leave>", self._on_leave, add="+")
        self.bind("<ButtonPress-1>", self._on_press, add="+")
        self.bind("<B1-Motion>", self._on_drag, add="+")
        self.bind("<ButtonRelease-1>", self._on_release, add="+")

    def set(self, first: str | float, last: str | float) -> None:
        try:
            self._first = max(0.0, min(1.0, float(first)))
            self._last = max(self._first, min(1.0, float(last)))
        except (TypeError, ValueError):
            self._first, self._last = 0.0, 1.0
        self._redraw()

    def _redraw(self) -> None:
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        self.delete("all")
        if self._last - self._first >= 0.995:
            return

        w = max(6, int(self.winfo_width()))
        h = max(20, int(self.winfo_height()))
        pad_y = 6.0
        track_h = max(12.0, h - pad_y * 2.0)
        thumb_h = max(28.0, (self._last - self._first) * track_h)
        max_top = track_h - thumb_h
        top_frac = self._first / max(1e-6, 1.0 - (self._last - self._first))
        y1 = pad_y + max(0.0, min(1.0, top_frac)) * max_top
        y2 = y1 + thumb_h

        fill = (
            self._palette["text_muted"]
            if (self._hovered or self._dragging)
            else self._palette["border_strong"]
        )
        draw_rounded_rect(
            self,
            1.5,
            y1,
            max(4.5, w - 1.5),
            y2,
            radius=3.0,
            fill=fill,
            outline="",
            width=0.0,
            tags=("thumb",),
        )

    def _on_enter(self, _e: tk.Event[Any]) -> None:
        self._hovered = True
        self._redraw()

    def _on_leave(self, _e: tk.Event[Any]) -> None:
        self._hovered = False
        self._redraw()

    def _on_press(self, event: tk.Event[Any]) -> None:
        if self._last - self._first >= 0.995:
            return
        h = max(20.0, float(self.winfo_height()))
        frac = max(0.0, min(1.0, float(event.y) / h))
        span = self._last - self._first
        if self._first <= frac <= self._last:
            self._dragging = True
            self._drag_offset = frac - self._first
        else:
            self._dragging = True
            self._drag_offset = span / 2.0
            target = max(0.0, min(1.0 - span, frac - self._drag_offset))
            self._command("moveto", str(target))
        self._redraw()

    def _on_drag(self, event: tk.Event[Any]) -> None:
        if not self._dragging or self._last - self._first >= 0.995:
            return
        h = max(20.0, float(self.winfo_height()))
        span = self._last - self._first
        frac = float(event.y) / h
        target = max(0.0, min(1.0 - span, frac - self._drag_offset))
        self._command("moveto", str(target))

    def _on_release(self, _e: tk.Event[Any]) -> None:
        self._dragging = False
        self._redraw()


def _bind_canvas_wheel(canvas: tk.Canvas, container: tk.Widget) -> None:
    """Attach smooth vertical wheel scrolling to ``canvas`` while pointer hovers ``container``."""

    def _on_wheel(event: tk.Event[Any]) -> str | None:
        try:
            if not canvas.winfo_exists():
                return None
            first, last = canvas.yview()
            if last - first >= 0.995:
                return None
            if getattr(event, "num", None) == 4:
                delta = -2
            elif getattr(event, "num", None) == 5:
                delta = 2
            else:
                raw = int(getattr(event, "delta", 0))
                if raw == 0:
                    return None
                if sys.platform == "darwin":
                    delta = -1 if raw > 0 else 1
                else:
                    delta = -int(raw / 120) if abs(raw) >= 120 else (-1 if raw > 0 else 1)
            canvas.yview_scroll(delta * 2, "units")
            return "break"
        except tk.TclError:
            return None

    def _enter(_e: tk.Event[Any]) -> None:
        try:
            top = canvas.winfo_toplevel()
            top.bind("<MouseWheel>", _on_wheel)
            top.bind("<Button-4>", _on_wheel)
            top.bind("<Button-5>", _on_wheel)
        except tk.TclError:
            pass

    def _leave(_e: tk.Event[Any]) -> None:
        try:
            top = canvas.winfo_toplevel()
            top.unbind("<MouseWheel>")
            top.unbind("<Button-4>")
            top.unbind("<Button-5>")
        except tk.TclError:
            pass

    container.bind("<Enter>", _enter, add="+")
    container.bind("<Leave>", _leave, add="+")


def build_test_qr_window(
    parent: tk.Misc | None,
    config: AppConfig,
) -> tk.Toplevel | tk.Tk:
    """Create a Quiet Glass Test QR window with native DWM chrome and DPI-safe zero-clip layout."""
    lang = "en" if getattr(config, "language", "ru") == "en" else "ru"
    theme = normalize_theme(getattr(config, "theme", "dark"))
    p = get_palette(theme)

    is_standalone = parent is None
    win: tk.Toplevel | tk.Tk = tk.Tk() if is_standalone else tk.Toplevel(parent)
    win.title(t("test_qr.title", lang=lang))
    win.configure(bg=p["bg_canvas"])

    def _close(_event: Any = None) -> None:
        try:
            win.destroy()
        except tk.TclError:
            pass

    win.protocol("WM_DELETE_WINDOW", _close)
    win.bind("<Escape>", _close)
    win.bind("<Return>", _close)

    _apply_window_icon(win)
    apply_native_window_chrome(win, theme, rounded=True, border=True, caption_color=p["bg_canvas"])

    # Clean Quiet Glass header
    header = tk.Frame(win, bg=p["bg_canvas"], padx=24, pady=16)
    header.pack(fill="x")

    title_group = tk.Frame(header, bg=p["bg_canvas"])
    title_group.pack(side="left")
    tk.Label(
        title_group,
        text=__app_name__,
        font=_ui_font(12, "semibold"),
        fg=p["text_primary"],
        bg=p["bg_canvas"],
    ).pack(side="left")
    subtitle_text = "Тестовые QR" if lang == "ru" else "Test QR Codes"
    tk.Label(
        title_group,
        text=f"  ·  {subtitle_text}",
        font=_ui_font(10),
        fg=p["text_secondary"],
        bg=p["bg_canvas"],
    ).pack(side="left", pady=(1, 0))

    tk.Label(
        header,
        text=f"v{__version__}",
        font=_mono_font(9),
        fg=p["text_muted"],
        bg=p["bg_canvas"],
    ).pack(side="right", pady=(2, 0))

    tk.Frame(win, bg=p["border_subtle"], height=1).pack(fill="x")

    # Centered 2-column QR card deck (generous 20px padding, concise labels, zero clipping)
    std_img, inv_img = render_test_qr_images(target_size=224)
    std_photo = ImageTk.PhotoImage(std_img, master=win)
    inv_photo = ImageTk.PhotoImage(inv_img, master=win)
    win._screenqr_test_photos = (std_photo, inv_photo)  # type: ignore[attr-defined]

    deck = tk.Frame(win, bg=p["bg_canvas"], padx=24, pady=20)
    deck.pack(fill="both", expand=True)
    deck.columnconfigure(0, weight=1, uniform="test_qr_card")
    deck.columnconfigure(1, weight=1, uniform="test_qr_card")
    deck.rowconfigure(0, weight=1)

    card_specs = (
        (
            "Ссылка" if lang == "ru" else "Link",
            std_photo,
            "rozetkaaaa.github.io/ScreenQR",
            (0, 10),
        ),
        (
            "Wi-Fi · Тёмная тема" if lang == "ru" else "Wi-Fi · Dark Mode",
            inv_photo,
            "ScreenQR-Demo",
            (10, 0),
        ),
    )

    for col, (card_title, photo, footer_text, col_padx) in enumerate(card_specs):
        border = tk.Frame(deck, bg=p["border_subtle"], padx=1, pady=1)
        border.grid(row=0, column=col, sticky="nsew", padx=col_padx)

        card = tk.Frame(border, bg=p["bg_surface"], padx=20, pady=18)
        card.pack(fill="both", expand=True)

        tk.Label(
            card,
            text=card_title,
            font=_ui_font(10, "semibold"),
            fg=p["text_primary"],
            bg=p["bg_surface"],
            anchor="center",
        ).pack(fill="x", pady=(0, 14))

        qr_holder = tk.Frame(card, bg=p["bg_surface"])
        qr_holder.pack(expand=True)
        tk.Label(
            qr_holder,
            image=photo,
            bg=p["bg_surface"],
            bd=0,
            highlightthickness=0,
        ).pack()

        tk.Label(
            card,
            text=footer_text,
            font=_mono_font(9),
            fg=p["text_muted"],
            bg=p["bg_surface"],
            anchor="center",
        ).pack(fill="x", pady=(14, 0))

    # Quiet bottom bar with hotkeys + monochrome primary CTA
    tk.Frame(win, bg=p["border_subtle"], height=1).pack(fill="x")
    footer = tk.Frame(win, bg=p["bg_canvas"], padx=24, pady=14)
    footer.pack(fill="x")

    scan_hk = _pretty_hotkey(config.hotkey_scan) or "Ctrl+Shift+Q"
    hold_hk = _pretty_hotkey(config.hotkey_hold) or "Ctrl+Alt+Q"
    snip_hk = _pretty_hotkey(config.hotkey_snip) or "Ctrl+Shift+A"
    if lang == "ru":
        legend = f"{scan_hk} скан  ·  {hold_hk} радар  ·  {snip_hk} область"
        done_label = "Готово"
    else:
        legend = f"{scan_hk} scan  ·  {hold_hk} radar  ·  {snip_hk} region"
        done_label = "Done"

    tk.Label(
        footer,
        text=legend,
        font=_ui_font(9),
        fg=p["text_muted"],
        bg=p["bg_canvas"],
        anchor="w",
        justify="left",
    ).pack(side="left", fill="x", expand=True, padx=(0, 16))

    PillButton(
        footer,
        text=done_label,
        command=_close,
        variant="primary",
        theme=theme,
        height=34,
        radius=8,
        font_size=10,
        pad_x=20,
        bg=p["bg_canvas"],
    ).pack(side="right")

    # DPI-safe auto-fit: measure actual widget requirements so NOTHING clips at 100%-200% DPI
    win.update_idletasks()
    min_w = max(640, LAYOUT.get("test_qr_min_width_px", 620))
    min_h = max(440, LAYOUT.get("test_qr_min_height_px", 430))
    req_w = max(min_w, int(win.winfo_reqwidth()) + 12)
    req_h = max(min_h, int(win.winfo_reqheight()) + 12)

    try:
        scr_w = int(win.winfo_screenwidth())
        scr_h = int(win.winfo_screenheight())
        final_w = min(req_w, max(min_w, scr_w - 64))
        final_h = min(req_h, max(min_h, scr_h - 80))
        pos_x = max(16, (scr_w - final_w) // 2)
        pos_y = max(16, (scr_h - final_h) // 2)
        win.minsize(min(req_w, final_w), min(req_h, final_h))
        win.geometry(f"{final_w}x{final_h}+{pos_x}+{pos_y}")
    except tk.TclError:
        win.minsize(req_w, req_h)
        win.geometry(f"{req_w}x{req_h}")

    win.resizable(True, True)
    win.update_idletasks()
    apply_native_window_chrome(win, theme, rounded=True, border=True, caption_color=p["bg_canvas"])
    return win


def _format_timestamp(iso_str: str) -> str:
    if not iso_str:
        return ""
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.strftime("%d.%m %H:%M")
    except ValueError:
        return iso_str[:16].replace("T", " ")


def _query_history(store: Any, search: str, limit: int = 150) -> list[HistoryEntry]:
    """Call HistoryStore.list_recent across minor parameter naming variations."""
    if store is None:
        return []
    fn = getattr(store, "list_recent", None)
    if fn is None:
        return []
    try:
        sig = inspect.signature(fn)
        params = sig.parameters
        kwargs: dict[str, Any] = {}
        if "limit" in params:
            kwargs["limit"] = limit
        if search:
            if "search" in params:
                kwargs["search"] = search
            elif "query" in params:
                kwargs["query"] = search
        entries = list(fn(**kwargs))
    except Exception:
        logger.debug("HistoryStore.list_recent call fallback", exc_info=True)
        try:
            entries = list(fn(limit))
        except Exception:
            return []

    if search and not any(k in inspect.signature(fn).parameters for k in ("search", "query")):
        needle = search.lower()
        entries = [
            e
            for e in entries
            if needle in (e.title or "").lower()
            or needle in (e.subtitle or "").lower()
            or needle in (e.raw_text or "").lower()
            or needle in (e.kind or "").lower()
        ]
    return entries


def _clear_unpinned(store: Any) -> int:
    """Clear non-pinned items from HistoryStore safely."""
    if store is None:
        return 0
    fn = getattr(store, "clear", None)
    if fn is None:
        return 0
    try:
        params = inspect.signature(fn).parameters
        if "include_pinned" in params:
            res = fn(include_pinned=False)
        elif "keep_pinned" in params:
            res = fn(keep_pinned=True)
        else:
            res = fn()
        return int(res) if isinstance(res, int) else 0
    except Exception:
        logger.warning("Failed to clear history entries", exc_info=True)
        return 0


class SettingsHistoryWindow:
    """Quiet Glass tabbed Tkinter window for Settings, Scan History, and Mobile Pairing."""

    def __init__(
        self,
        tk_root: tk.Misc,
        config: AppConfig,
        history_store: Any | None = None,
        companion_server: CompanionServer | None = None,
        *,
        on_config_saved: Callable[[AppConfig], None] | None = None,
        on_autostart_changed: Callable[[bool], AutostartStatus | None] | None = None,
        on_copy_text: Callable[[str], Any] | None = None,
        on_open_entry: Callable[[HistoryEntry], Any] | None = None,
        on_check_updates: Callable[[], UpdateInfo | None] | None = None,
        on_apply_update: Callable[[UpdateInfo], ActionOutcome | None] | None = None,
        on_show_test_qr: Callable[[], None] | None = None,
    ) -> None:
        self._root = tk_root
        self._config = AppConfig.from_dict(config.to_dict())
        self._history_store = history_store
        self._companion = companion_server
        self._owns_companion = False

        self._on_config_saved = on_config_saved
        self._on_autostart_changed = on_autostart_changed
        self._on_copy_text = on_copy_text
        self._on_open_entry = on_open_entry
        self._on_check_updates = on_check_updates
        self._on_apply_update = on_apply_update
        self._on_show_test_qr = on_show_test_qr

        self._win: tk.Toplevel | None = None
        self._active_tab: str = "settings"
        self._nav_tabs: SegmentedTabs | None = None
        self._tab_frames: dict[str, tk.Frame] = {}

        # Settings Tk variables (created lazily inside _build_window)
        self._var_hotkey_scan: tk.StringVar | None = None
        self._var_hotkey_hold: tk.StringVar | None = None
        self._var_hotkey_snip: tk.StringVar | None = None
        self._var_hold_enabled: tk.BooleanVar | None = None
        self._var_auto_copy: tk.BooleanVar | None = None
        self._var_auto_open: tk.BooleanVar | None = None
        self._var_play_sound: tk.BooleanVar | None = None
        self._var_show_laser: tk.BooleanVar | None = None
        self._var_autostart: tk.BooleanVar | None = None
        self._var_save_history: tk.BooleanVar | None = None
        self._var_save_sensitive: tk.BooleanVar | None = None
        self._var_auto_update: tk.BooleanVar | None = None
        self._var_language: tk.StringVar | None = None
        self._var_theme: tk.StringVar | None = None
        self._theme_tabs: SegmentedTabs | None = None
        self._lang_tabs: SegmentedTabs | None = None
        self._lbl_autostart_detail: tk.Label | None = None
        self._lbl_settings_status: tk.Label | None = None

        # Update & diagnostics widgets
        self._lbl_update_version: tk.Label | None = None
        self._lbl_update_repo: tk.Label | None = None
        self._lbl_update_status: tk.Label | None = None
        self._btn_check_update: PillButton | None = None
        self._btn_install_update: PillButton | None = None
        self._btn_test_qr: PillButton | None = None
        self._latest_update_info: UpdateInfo | None = None
        self._update_busy: bool = False

        # History tab widgets
        self._var_search: tk.StringVar | None = None
        self._history_list_frame: tk.Frame | None = None
        self._history_canvas: tk.Canvas | None = None
        self._lbl_history_count: tk.Label | None = None

        # Mobile tab widgets
        self._mobile_mode_tabs: SegmentedTabs | None = None
        self._lbl_mobile_status: tk.Label | None = None
        self._lbl_mobile_url: tk.Label | None = None
        self._lbl_global_url: tk.Label | None = None
        self._lbl_qr_image: tk.Label | None = None
        self._lbl_qr_caption: tk.Label | None = None
        self._btn_server_toggle: PillButton | None = None
        self._qr_photo: ImageTk.PhotoImage | None = None
        self._current_pairing_url: str = ""
        self._global_pwa_url: str = __default_pwa_url__
        self._mobile_qr_mode: str = "lan"

    @property
    def lang(self) -> str:
        return self._config.language

    @property
    def theme(self) -> str:
        return normalize_theme(getattr(self._config, "theme", "dark"))

    @property
    def _p(self) -> dict[str, str]:
        return get_palette(self.theme)

    def update_config(self, config: AppConfig) -> None:
        """Sync external config changes into the window (live-rebuilding on theme/language change)."""
        old_lang = self.lang
        old_theme = self.theme
        self._config = AppConfig.from_dict(config.to_dict())
        if self.is_open():
            if self.lang != old_lang or self.theme != old_theme:
                self._rebuild_preserving_state()
            else:
                self._sync_vars_from_config()

    def is_open(self) -> bool:
        try:
            return self._win is not None and bool(self._win.winfo_exists())
        except tk.TclError:
            return False

    def show(self, tab: str = "settings") -> None:
        """Open (or raise) the window and activate the requested tab."""
        norm_tab = tab if tab in ("settings", "history", "mobile") else "settings"
        if not self.is_open():
            self._build_window()
        else:
            self._sync_vars_from_config()

        self.select_tab(norm_tab)

        if self._win is not None:
            try:
                self._win.deiconify()
                self._win.lift()
                self._win.focus_force()
                apply_native_window_chrome(
                    self._win,
                    self.theme,
                    rounded=True,
                    border=True,
                    caption_color=self._p["bg_canvas"],
                )
            except tk.TclError:
                pass

    def close(self) -> None:
        """Close the window cleanly without destroying the parent root."""
        if self._win is not None:
            try:
                self._win.destroy()
            except tk.TclError:
                pass
            self._win = None
        self._qr_photo = None
        self._nav_tabs = None
        self._tab_frames.clear()

    def _capture_form_draft(self) -> dict[str, Any]:
        if self._var_hotkey_scan is None:
            return {}
        return {
            "hotkey_scan": self._var_hotkey_scan.get(),
            "hotkey_hold": self._var_hotkey_hold.get() if self._var_hotkey_hold else self._config.hotkey_hold,
            "hotkey_snip": self._var_hotkey_snip.get() if self._var_hotkey_snip else self._config.hotkey_snip,
            "hold_scan_enabled": bool(self._var_hold_enabled.get()) if self._var_hold_enabled else self._config.hold_scan_enabled,
            "auto_copy": bool(self._var_auto_copy.get()) if self._var_auto_copy else self._config.auto_copy,
            "auto_open_safe_urls": bool(self._var_auto_open.get()) if self._var_auto_open else self._config.auto_open_safe_urls,
            "play_sound": bool(self._var_play_sound.get()) if self._var_play_sound else self._config.play_sound,
            "show_laser_overlay": bool(self._var_show_laser.get()) if self._var_show_laser else self._config.show_laser_overlay,
            "save_history": bool(self._var_save_history.get()) if self._var_save_history else self._config.save_history,
            "save_sensitive_history": bool(self._var_save_sensitive.get()) if self._var_save_sensitive else self._config.save_sensitive_history,
            "auto_update_enabled": bool(self._var_auto_update.get()) if self._var_auto_update else self._config.auto_update_enabled,
            "search": self._var_search.get() if self._var_search else "",
        }

    def _restore_form_draft(self, draft: dict[str, Any]) -> None:
        if not draft or self._var_hotkey_scan is None:
            return
        self._var_hotkey_scan.set(draft.get("hotkey_scan", self._config.hotkey_scan))
        if self._var_hotkey_hold is not None:
            self._var_hotkey_hold.set(draft.get("hotkey_hold", self._config.hotkey_hold))
        if self._var_hotkey_snip is not None:
            self._var_hotkey_snip.set(draft.get("hotkey_snip", self._config.hotkey_snip))
        if self._var_hold_enabled is not None:
            self._var_hold_enabled.set(bool(draft.get("hold_scan_enabled", self._config.hold_scan_enabled)))
        if self._var_auto_copy is not None:
            self._var_auto_copy.set(bool(draft.get("auto_copy", self._config.auto_copy)))
        if self._var_auto_open is not None:
            self._var_auto_open.set(bool(draft.get("auto_open_safe_urls", self._config.auto_open_safe_urls)))
        if self._var_play_sound is not None:
            self._var_play_sound.set(bool(draft.get("play_sound", self._config.play_sound)))
        if self._var_show_laser is not None:
            self._var_show_laser.set(bool(draft.get("show_laser_overlay", self._config.show_laser_overlay)))
        if self._var_save_history is not None:
            self._var_save_history.set(bool(draft.get("save_history", self._config.save_history)))
        if self._var_save_sensitive is not None:
            self._var_save_sensitive.set(bool(draft.get("save_sensitive_history", self._config.save_sensitive_history)))
        if self._var_auto_update is not None:
            self._var_auto_update.set(bool(draft.get("auto_update_enabled", self._config.auto_update_enabled)))
        if self._var_search is not None and draft.get("search"):
            self._var_search.set(str(draft["search"]))

    def _rebuild_preserving_state(self) -> None:
        """Rebuild widgets cleanly on live Dark/Light theme or RU/EN language switch."""
        if not self.is_open() or self._win is None:
            return
        draft = self._capture_form_draft()
        active = self._active_tab
        geom = ""
        try:
            geom = self._win.geometry()
        except tk.TclError:
            pass

        self._build_window_contents(self._win, geometry_override=geom)
        self._restore_form_draft(draft)
        self.select_tab(active)

    def _build_window(self) -> None:
        win = tk.Toplevel(self._root)
        self._win = win
        win.protocol("WM_DELETE_WINDOW", self.close)
        win.bind("<Escape>", lambda _e: self.close())
        _apply_window_icon(win)
        self._build_window_contents(win, geometry_override=None)

    def _build_window_contents(
        self,
        win: tk.Toplevel,
        *,
        geometry_override: str | None = None,
    ) -> None:
        p = self._p
        theme = self.theme
        lang = self.lang

        for child in win.winfo_children():
            child.destroy()
        self._tab_frames.clear()

        win.title(t("settings.window_title", lang=lang))
        win.configure(bg=p["bg_canvas"])
        min_w = LAYOUT.get("settings_min_width_px", 640)
        min_h = LAYOUT.get("settings_min_height_px", 560)
        win.minsize(min_w, min_h)

        if geometry_override:
            try:
                win.geometry(geometry_override)
            except tk.TclError:
                win.geometry("780x690")
        else:
            init_w, init_h = 780, 690
            try:
                scr_w = int(win.winfo_screenwidth())
                scr_h = int(win.winfo_screenheight())
                pos_x = max(20, (scr_w - init_w) // 2)
                pos_y = max(20, (scr_h - init_h) // 2)
                win.geometry(f"{init_w}x{init_h}+{pos_x}+{pos_y}")
            except tk.TclError:
                win.geometry(f"{init_w}x{init_h}")

        apply_native_window_chrome(win, theme, rounded=True, border=True, caption_color=p["bg_canvas"])

        # Clean single-row Quiet Glass header: wordmark + muted version | SegmentedTabs
        header = tk.Frame(win, bg=p["bg_canvas"], padx=24, pady=14)
        header.pack(fill="x")

        brand = tk.Frame(header, bg=p["bg_canvas"])
        brand.pack(side="left")
        tk.Label(
            brand,
            text=__app_name__,
            font=_ui_font(13, "semibold"),
            fg=p["text_primary"],
            bg=p["bg_canvas"],
        ).pack(side="left")
        tk.Label(
            brand,
            text=f"v{__version__}",
            font=_mono_font(9),
            fg=p["text_muted"],
            bg=p["bg_canvas"],
        ).pack(side="left", padx=(8, 0), pady=(2, 0))

        self._nav_tabs = SegmentedTabs(
            header,
            options=[
                ("settings", t("settings.tab_general", lang=lang)),
                ("history", t("settings.tab_history", lang=lang)),
                ("mobile", t("settings.tab_mobile", lang=lang)),
            ],
            on_change=self.select_tab,
            active_key=self._active_tab,
            theme=theme,
            compact=False,
            bg=p["bg_canvas"],
        )
        self._nav_tabs.pack(side="right")

        tk.Frame(win, bg=p["border_subtle"], height=1).pack(fill="x")

        # Main tab body
        body = tk.Frame(win, bg=p["bg_canvas"])
        body.pack(fill="both", expand=True)

        self._tab_frames["settings"] = self._build_settings_tab(body)
        self._tab_frames["history"] = self._build_history_tab(body)
        self._tab_frames["mobile"] = self._build_mobile_tab(body)

        self._sync_vars_from_config()
        win.update_idletasks()
        apply_native_window_chrome(win, theme, rounded=True, border=True, caption_color=p["bg_canvas"])

    def select_tab(self, tab_id: str) -> None:
        """Switch active tab and refresh dynamic content (history / companion QR)."""
        if tab_id not in self._tab_frames:
            return
        self._active_tab = tab_id
        if self._nav_tabs is not None:
            self._nav_tabs.set_active(tab_id, notify=False)

        for frame in self._tab_frames.values():
            frame.pack_forget()
        self._tab_frames[tab_id].pack(fill="both", expand=True)

        if tab_id == "history":
            self.refresh_history()
        elif tab_id == "mobile":
            self._ensure_companion_started(auto_start=True)
            self._refresh_mobile_tab()
        elif tab_id == "settings":
            self._refresh_autostart_status()

    # ------------------------------------------------------------------
    # Tab 1: Settings
    # ------------------------------------------------------------------
    def _build_settings_tab(self, parent: tk.Frame) -> tk.Frame:
        p = self._p
        theme = self.theme
        lang = self.lang

        outer = tk.Frame(parent, bg=p["bg_canvas"])

        # Scrollable cards area
        scroll_wrap = tk.Frame(outer, bg=p["bg_canvas"])
        scroll_wrap.pack(fill="both", expand=True)

        canvas = tk.Canvas(scroll_wrap, bg=p["bg_canvas"], highlightthickness=0, bd=0)
        scrollbar = _MinimalScrollbar(scroll_wrap, command=canvas.yview, theme=theme, width=8)
        scroll_frame = tk.Frame(canvas, bg=p["bg_canvas"], padx=24, pady=14)

        scroll_frame.bind(
            "<Configure>",
            lambda _e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        win_id = canvas.create_window((0, 0), window=scroll_frame, anchor="nw")
        canvas.bind(
            "<Configure>",
            lambda e: canvas.itemconfigure(win_id, width=e.width),
        )
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y", padx=(0, 4))
        _bind_canvas_wheel(canvas, scroll_wrap)

        # Tk Variables
        self._var_hotkey_scan = tk.StringVar(master=self._win)
        self._var_hotkey_hold = tk.StringVar(master=self._win)
        self._var_hotkey_snip = tk.StringVar(master=self._win)
        self._var_hold_enabled = tk.BooleanVar(master=self._win)
        self._var_auto_copy = tk.BooleanVar(master=self._win)
        self._var_auto_open = tk.BooleanVar(master=self._win)
        self._var_play_sound = tk.BooleanVar(master=self._win)
        self._var_show_laser = tk.BooleanVar(master=self._win)
        self._var_autostart = tk.BooleanVar(master=self._win)
        self._var_save_history = tk.BooleanVar(master=self._win)
        self._var_save_sensitive = tk.BooleanVar(master=self._win)
        self._var_auto_update = tk.BooleanVar(master=self._win)
        self._var_language = tk.StringVar(master=self._win)
        self._var_theme = tk.StringVar(master=self._win)

        # Card 1: Global Hotkeys
        hk_card = self._make_card(scroll_frame, t("settings.section_hotkeys", lang=lang))
        self._add_entry_row(hk_card, t("settings.hotkey_scan", lang=lang), self._var_hotkey_scan)
        self._add_divider(hk_card)
        self._add_entry_row(hk_card, t("settings.hotkey_hold", lang=lang), self._var_hotkey_hold)
        self._add_divider(hk_card)
        self._add_entry_row(hk_card, t("settings.hotkey_snip", lang=lang), self._var_hotkey_snip)
        self._add_divider(hk_card)
        self._add_toggle_row(hk_card, t("settings.hold_enabled", lang=lang), self._var_hold_enabled)

        # Card 2: Scan Behavior (MinimalToggle switches)
        beh_card = self._make_card(scroll_frame, t("settings.section_behavior", lang=lang))
        self._add_toggle_row(beh_card, t("settings.auto_copy", lang=lang), self._var_auto_copy)
        self._add_divider(beh_card)
        self._add_toggle_row(beh_card, t("settings.auto_open_safe", lang=lang), self._var_auto_open)
        self._add_divider(beh_card)
        self._add_toggle_row(beh_card, t("settings.play_sound", lang=lang), self._var_play_sound)
        self._add_divider(beh_card)
        self._add_toggle_row(beh_card, t("settings.show_laser", lang=lang), self._var_show_laser)

        # Card 3: Appearance (Dark / Light + RU / EN)
        app_title = "Внешний вид" if lang == "ru" else "Appearance"
        app_card = self._make_card(scroll_frame, app_title)

        theme_row = tk.Frame(app_card, bg=p["bg_surface"])
        theme_row.pack(fill="x", pady=6)
        tk.Label(
            theme_row,
            text=t("settings.theme", lang=lang),
            font=_ui_font(10),
            fg=p["text_primary"],
            bg=p["bg_surface"],
            anchor="w",
        ).pack(side="left", fill="x", expand=True)
        self._theme_tabs = SegmentedTabs(
            theme_row,
            options=[
                ("dark", t("settings.theme_dark", lang=lang)),
                ("light", t("settings.theme_light", lang=lang)),
            ],
            on_change=self._on_theme_selected,
            active_key=theme,
            theme=theme,
            compact=True,
            bg=p["bg_surface"],
        )
        self._theme_tabs.pack(side="right")

        self._add_divider(app_card)

        lang_row = tk.Frame(app_card, bg=p["bg_surface"])
        lang_row.pack(fill="x", pady=6)
        tk.Label(
            lang_row,
            text=t("settings.language", lang=lang),
            font=_ui_font(10),
            fg=p["text_primary"],
            bg=p["bg_surface"],
            anchor="w",
        ).pack(side="left", fill="x", expand=True)
        self._lang_tabs = SegmentedTabs(
            lang_row,
            options=[("ru", "RU"), ("en", "EN")],
            on_change=self._on_language_selected,
            active_key=lang,
            theme=theme,
            compact=True,
            bg=p["bg_surface"],
        )
        self._lang_tabs.pack(side="right")

        # Card 4: System, Autostart & Privacy
        sys_title = "Система и автозапуск" if lang == "ru" else "System & Autostart"
        sys_card = self._make_card(scroll_frame, sys_title)
        self._add_toggle_row(
            sys_card,
            t("settings.autostart", lang=lang),
            self._var_autostart,
            on_change=lambda _v: self._on_autostart_toggle_clicked(),
        )
        self._lbl_autostart_detail = tk.Label(
            sys_card,
            text="",
            font=_ui_font(8.5),
            fg=p["text_muted"],
            bg=p["bg_surface"],
            anchor="w",
        )
        self._lbl_autostart_detail.pack(fill="x", pady=(0, 6))
        self._add_divider(sys_card)
        self._add_toggle_row(sys_card, t("settings.save_history", lang=lang), self._var_save_history)
        self._add_divider(sys_card)
        self._add_toggle_row(sys_card, t("settings.save_sensitive", lang=lang), self._var_save_sensitive)

        # Card 5: Updates & Diagnostics
        upd_card = self._make_card(scroll_frame, t("update.section_title", lang=lang))
        upd_meta = tk.Frame(upd_card, bg=p["bg_surface"])
        upd_meta.pack(fill="x", pady=(2, 8))
        self._lbl_update_version = tk.Label(
            upd_meta,
            text=t("update.current_version", lang=lang, version=__version__),
            font=_ui_font(10, "semibold"),
            fg=p["text_primary"],
            bg=p["bg_surface"],
            anchor="w",
        )
        self._lbl_update_version.pack(side="left")
        self._lbl_update_repo = tk.Label(
            upd_meta,
            text=f"{t('update.repo_label', lang=lang)}: {self._config.update_repo}",
            font=_mono_font(8.5),
            fg=p["text_muted"],
            bg=p["bg_surface"],
            anchor="e",
        )
        self._lbl_update_repo.pack(side="right")

        self._add_divider(upd_card)
        self._add_toggle_row(
            upd_card,
            t("update.auto_toggle", lang=lang),
            self._var_auto_update,
        )

        upd_btns = tk.Frame(upd_card, bg=p["bg_surface"])
        upd_btns.pack(fill="x", pady=(10, 4))

        self._btn_check_update = PillButton(
            upd_btns,
            text=t("update.check", lang=lang),
            command=self._handle_check_updates,
            variant="secondary",
            theme=theme,
            height=32,
            radius=8,
            font_size=9,
            pad_x=14,
            bg=p["bg_surface"],
        )
        self._btn_check_update.pack(side="left", padx=(0, 8))

        self._btn_install_update = PillButton(
            upd_btns,
            text=t("update.install_now", lang=lang),
            command=self._handle_install_update,
            variant="primary",
            theme=theme,
            height=32,
            radius=8,
            font_size=9,
            pad_x=14,
            bg=p["bg_surface"],
        )
        # Shown dynamically via _render_update_status() when an update is available

        self._btn_test_qr = PillButton(
            upd_btns,
            text=t("tray.test_qr", lang=lang),
            command=self._handle_show_test_qr,
            variant="ghost",
            theme=theme,
            height=32,
            radius=8,
            font_size=9,
            pad_x=12,
            bg=p["bg_surface"],
        )
        self._btn_test_qr.pack(side="right")

        self._lbl_update_status = tk.Label(
            upd_card,
            text="",
            font=_ui_font(9),
            fg=p["text_muted"],
            bg=p["bg_surface"],
            anchor="w",
            justify="left",
            wraplength=620,
        )
        self._lbl_update_status.pack(fill="x", pady=(6, 0))

        # Pinned Save & Apply footer bar (always reachable without scrolling)
        tk.Frame(outer, bg=p["border_subtle"], height=1).pack(fill="x")
        footer = tk.Frame(outer, bg=p["bg_canvas"], padx=24, pady=12)
        footer.pack(fill="x")

        self._lbl_settings_status = tk.Label(
            footer,
            text="",
            font=_ui_font(9),
            fg=p["accent_success"],
            bg=p["bg_canvas"],
            anchor="w",
        )
        self._lbl_settings_status.pack(side="left", fill="x", expand=True, padx=(0, 12))

        PillButton(
            footer,
            text=t("settings.btn_save", lang=lang),
            command=self._handle_save_settings,
            variant="primary",
            theme=theme,
            height=36,
            radius=8,
            font_size=10,
            pad_x=20,
            bg=p["bg_canvas"],
        ).pack(side="right")

        return outer

    def _make_card(self, parent: tk.Frame, title: str) -> tk.Frame:
        p = self._p
        section = tk.Frame(parent, bg=p["bg_canvas"])
        section.pack(fill="x", pady=(0, 14))

        tk.Label(
            section,
            text=title.upper(),
            font=_ui_font(8, "semibold"),
            fg=p["text_muted"],
            bg=p["bg_canvas"],
            anchor="w",
        ).pack(fill="x", padx=(2, 0), pady=(0, 6))

        wrapper = tk.Frame(section, bg=p["border_subtle"], padx=1, pady=1)
        wrapper.pack(fill="x")
        card = tk.Frame(wrapper, bg=p["bg_surface"], padx=16, pady=8)
        card.pack(fill="x")
        return card

    def _add_divider(self, parent: tk.Frame) -> None:
        tk.Frame(parent, bg=self._p["border_subtle"], height=1).pack(fill="x", pady=3)

    def _add_entry_row(self, parent: tk.Frame, label: str, var: tk.StringVar) -> tk.Entry:
        p = self._p
        row = tk.Frame(parent, bg=p["bg_surface"])
        row.pack(fill="x", pady=4)
        tk.Label(
            row,
            text=label,
            font=_ui_font(10),
            fg=p["text_primary"],
            bg=p["bg_surface"],
            anchor="w",
        ).pack(side="left", fill="x", expand=True, padx=(0, 12))

        entry = tk.Entry(
            row,
            textvariable=var,
            font=_mono_font(9.5),
            fg=p["text_primary"],
            bg=p["bg_elevated"],
            insertbackground=p["text_primary"],
            relief="flat",
            highlightthickness=1,
            highlightbackground=p["border_subtle"],
            highlightcolor=p["border_strong"],
            width=20,
            justify="center",
        )
        entry.pack(side="right", ipady=4)
        return entry

    def _add_toggle_row(
        self,
        parent: tk.Frame,
        label: str,
        var: tk.BooleanVar,
        on_change: Callable[[bool], None] | None = None,
    ) -> MinimalToggle:
        p = self._p
        row = tk.Frame(parent, bg=p["bg_surface"])
        row.pack(fill="x", pady=4)

        lbl = tk.Label(
            row,
            text=label,
            font=_ui_font(10),
            fg=p["text_primary"],
            bg=p["bg_surface"],
            anchor="w",
            cursor="hand2",
        )
        lbl.pack(side="left", fill="x", expand=True, padx=(0, 16))

        toggle = MinimalToggle(
            row,
            var,
            theme=self.theme,
            on_change=on_change,
            bg=p["bg_surface"],
        )
        toggle.pack(side="right")
        lbl.bind("<ButtonRelease-1>", lambda _e, tg=toggle: tg.toggle(), add="+")
        return toggle

    def _on_theme_selected(self, new_theme: str) -> None:
        norm = normalize_theme(new_theme)
        if self._var_theme is not None:
            self._var_theme.set(norm)
        if norm == self.theme:
            return
        self._config.theme = norm  # type: ignore[assignment]
        self._rebuild_preserving_state()

    def _on_language_selected(self, new_lang: str) -> None:
        norm = "en" if new_lang == "en" else "ru"
        if self._var_language is not None:
            self._var_language.set(norm)
        if norm == self.lang:
            return
        self._config.language = norm  # type: ignore[assignment]
        self._rebuild_preserving_state()

    def _sync_vars_from_config(self) -> None:
        if self._var_hotkey_scan is None:
            return
        self._var_hotkey_scan.set(self._config.hotkey_scan)
        self._var_hotkey_hold.set(self._config.hotkey_hold)  # type: ignore[union-attr]
        self._var_hotkey_snip.set(self._config.hotkey_snip)  # type: ignore[union-attr]
        self._var_hold_enabled.set(self._config.hold_scan_enabled)  # type: ignore[union-attr]
        self._var_auto_copy.set(self._config.auto_copy)  # type: ignore[union-attr]
        self._var_auto_open.set(self._config.auto_open_safe_urls)  # type: ignore[union-attr]
        self._var_play_sound.set(self._config.play_sound)  # type: ignore[union-attr]
        self._var_show_laser.set(self._config.show_laser_overlay)  # type: ignore[union-attr]
        self._var_save_history.set(self._config.save_history)  # type: ignore[union-attr]
        self._var_save_sensitive.set(self._config.save_sensitive_history)  # type: ignore[union-attr]
        if self._var_auto_update is not None:
            self._var_auto_update.set(self._config.auto_update_enabled)
        if self._lbl_update_repo is not None:
            self._lbl_update_repo.configure(
                text=f"{t('update.repo_label', lang=self.lang)}: {self._config.update_repo}"
            )
        if self._var_language is not None:
            self._var_language.set(self._config.language)
        if self._var_theme is not None:
            self._var_theme.set(self.theme)
        if self._theme_tabs is not None:
            self._theme_tabs.set_active(self.theme, notify=False)
        if self._lang_tabs is not None:
            self._lang_tabs.set_active(self.lang, notify=False)
        self._refresh_autostart_status()
        self._render_update_status()

    def _refresh_autostart_status(self) -> None:
        if self._var_autostart is None:
            return
        p = self._p
        try:
            from screenqr.platform.autostart import get_autostart_status

            status = get_autostart_status()
            self._var_autostart.set(bool(status.enabled))
            if self._lbl_autostart_detail is not None:
                if not status.supported:
                    self._lbl_autostart_detail.configure(
                        text=t("settings.autostart_unsupported", lang=self.lang),
                        fg=p["text_muted"],
                    )
                elif status.enabled:
                    self._lbl_autostart_detail.configure(
                        text=f"●  {t('settings.autostart_active', lang=self.lang, mechanism=status.mechanism)}",
                        fg=p["accent_success"],
                    )
                else:
                    self._lbl_autostart_detail.configure(
                        text=t("settings.autostart_inactive", lang=self.lang),
                        fg=p["text_muted"],
                    )
        except Exception as exc:
            logger.debug("Autostart status check unavailable: %s", exc)
            self._var_autostart.set(self._config.autostart_enabled)
            if self._lbl_autostart_detail is not None:
                self._lbl_autostart_detail.configure(text="", fg=p["text_muted"])

    def _on_autostart_toggle_clicked(self) -> None:
        if self._var_autostart is None:
            return
        p = self._p
        desired = bool(self._var_autostart.get())
        try:
            if self._on_autostart_changed is not None:
                status = self._on_autostart_changed(desired)
            else:
                from screenqr.platform.autostart import disable_autostart, enable_autostart

                status = enable_autostart() if desired else disable_autostart()

            if status is not None and self._lbl_autostart_detail is not None:
                if status.enabled:
                    self._lbl_autostart_detail.configure(
                        text=f"●  {t('autostart.enabled', lang=self.lang, mechanism=status.mechanism)}",
                        fg=p["accent_success"],
                    )
                else:
                    self._lbl_autostart_detail.configure(
                        text=t("autostart.disabled", lang=self.lang),
                        fg=p["text_muted"],
                    )
            self._config.autostart_enabled = desired
        except Exception as exc:
            logger.warning("Live autostart toggle failed: %s", exc)
            if self._lbl_autostart_detail is not None:
                self._lbl_autostart_detail.configure(
                    text=t("autostart.error", lang=self.lang, error=str(exc)),
                    fg=p["accent_danger"],
                )

    def _handle_save_settings(self) -> None:
        if self._var_hotkey_scan is None:
            return
        old_lang = self._config.language
        old_theme = self.theme
        new_lang = self._var_language.get() if self._var_language is not None else old_lang
        if new_lang not in ("ru", "en"):
            new_lang = "ru"
        new_theme = normalize_theme(self._var_theme.get() if self._var_theme is not None else old_theme)

        updated = AppConfig.from_dict(self._config.to_dict())
        updated.hotkey_scan = self._var_hotkey_scan.get().strip() or updated.hotkey_scan
        updated.hotkey_hold = self._var_hotkey_hold.get().strip() or updated.hotkey_hold  # type: ignore[union-attr]
        updated.hotkey_snip = self._var_hotkey_snip.get().strip() or updated.hotkey_snip  # type: ignore[union-attr]
        updated.hold_scan_enabled = bool(self._var_hold_enabled.get())  # type: ignore[union-attr]
        updated.auto_copy = bool(self._var_auto_copy.get())  # type: ignore[union-attr]
        updated.auto_open_safe_urls = bool(self._var_auto_open.get())  # type: ignore[union-attr]
        updated.play_sound = bool(self._var_play_sound.get())  # type: ignore[union-attr]
        updated.show_laser_overlay = bool(self._var_show_laser.get())  # type: ignore[union-attr]
        updated.autostart_enabled = bool(self._var_autostart.get())  # type: ignore[union-attr]
        updated.save_history = bool(self._var_save_history.get())  # type: ignore[union-attr]
        updated.save_sensitive_history = bool(self._var_save_sensitive.get())  # type: ignore[union-attr]
        if self._var_auto_update is not None:
            updated.auto_update_enabled = bool(self._var_auto_update.get())
        updated.language = new_lang  # type: ignore[assignment]
        updated.theme = new_theme  # type: ignore[assignment]

        self._config = updated

        try:
            if self._on_config_saved is not None:
                self._on_config_saved(updated)
            else:
                from screenqr.core.config import save_config

                save_config(updated)

            if (old_lang != new_lang or old_theme != new_theme) and self.is_open():
                self._rebuild_preserving_state()
            if self._lbl_settings_status is not None and self.is_open():
                self._lbl_settings_status.configure(
                    text=f"●  {t('settings.saved_ok', lang=self.lang)}",
                    fg=self._p["accent_success"],
                )
        except Exception as exc:
            logger.warning("Failed to save settings: %s", exc)
            if self._lbl_settings_status is not None and self.is_open():
                self._lbl_settings_status.configure(
                    text=t("settings.save_failed", lang=self.lang, error=str(exc)),
                    fg=self._p["accent_danger"],
                )

    def set_update_info(self, info: UpdateInfo | None) -> None:
        """Update the Settings tab live update status line and Install button."""
        self._latest_update_info = info
        self._update_busy = False
        self._render_update_status()

    def _render_update_status(self) -> None:
        if not self.is_open():
            return
        p = self._p
        if self._btn_check_update is not None:
            self._btn_check_update.set_disabled(False)
        info = self._latest_update_info
        if info is None:
            if self._btn_install_update is not None:
                self._btn_install_update.pack_forget()
            if self._lbl_update_status is not None:
                self._lbl_update_status.configure(text="", fg=p["text_muted"])
            return

        if info.error:
            if self._btn_install_update is not None:
                self._btn_install_update.pack_forget()
            if self._lbl_update_status is not None:
                self._lbl_update_status.configure(
                    text=t("update.failed", lang=self.lang, error=info.error),
                    fg=p["accent_danger"],
                )
            return

        if info.update_available:
            clean_ver = (info.latest_version or "").lstrip("vV")
            if self._btn_install_update is not None:
                self._btn_install_update.set_text(
                    f"{t('update.install_now', lang=self.lang)} (v{clean_ver})"
                )
                self._btn_install_update.set_disabled(False)
                if not self._btn_install_update.winfo_ismapped():
                    self._btn_install_update.pack(side="left", padx=(0, 8))
            status_msg = f"●  {t('update.available', lang=self.lang, version=clean_ver)}"
            if info.release_notes:
                snippet = info.release_notes.replace("\n", " ").strip()[:110]
                status_msg = f"{status_msg} — {snippet}"
            if self._lbl_update_status is not None:
                self._lbl_update_status.configure(text=status_msg, fg=p["accent_success"])
        else:
            if self._btn_install_update is not None:
                self._btn_install_update.pack_forget()
            clean_cur = (info.current_version or __version__).lstrip("vV")
            if self._lbl_update_status is not None:
                self._lbl_update_status.configure(
                    text=f"●  {t('update.up_to_date', lang=self.lang)} (v{clean_cur})",
                    fg=p["text_secondary"],
                )

    def _schedule_ui(self, fn: Callable[[], None]) -> None:
        win = self._win
        if win is None:
            return
        try:
            win.after(0, fn)
        except tk.TclError:
            pass

    def _handle_check_updates(self) -> None:
        if self._update_busy:
            return
        self._update_busy = True
        if self._btn_check_update is not None:
            self._btn_check_update.set_disabled(True)
        if self._lbl_update_status is not None:
            self._lbl_update_status.configure(
                text=t("update.checking", lang=self.lang),
                fg=self._p["text_secondary"],
            )

        def _worker() -> None:
            try:
                if self._on_check_updates is not None:
                    info = self._on_check_updates()
                else:
                    from screenqr.core.updater import AutoUpdater

                    info = AutoUpdater(self._config).check_for_update()
            except Exception as exc:
                info = UpdateInfo(
                    current_version=__version__,
                    latest_version=__version__,
                    update_available=False,
                    tag=f"v{__version__}",
                    error=str(exc),
                )
            self._schedule_ui(lambda res=info: self.set_update_info(res))

        threading.Thread(target=_worker, name="ScreenQR-UpdateCheckUI", daemon=True).start()

    def _handle_install_update(self) -> None:
        info = self._latest_update_info
        if self._update_busy or info is None or not info.update_available:
            return
        self._update_busy = True
        if self._btn_install_update is not None:
            self._btn_install_update.set_disabled(True)
        if self._btn_check_update is not None:
            self._btn_check_update.set_disabled(True)
        if self._lbl_update_status is not None:
            self._lbl_update_status.configure(
                text=t("update.downloading", lang=self.lang),
                fg=self._p["text_secondary"],
            )

        def _worker() -> None:
            try:
                if self._on_apply_update is not None:
                    outcome = self._on_apply_update(info)
                else:
                    from screenqr.core.updater import AutoUpdater

                    updater = AutoUpdater(self._config)
                    outcome = updater.apply_update(info, dry_run=False)
            except Exception as exc:
                outcome = ActionOutcome(ok=False, action="apply_update", message=str(exc))

            def _finish() -> None:
                self._update_busy = False
                if not self.is_open():
                    return
                if self._btn_check_update is not None:
                    self._btn_check_update.set_disabled(False)
                if outcome is not None and outcome.ok:
                    if self._lbl_update_status is not None:
                        self._lbl_update_status.configure(
                            text=f"●  {outcome.message or t('update.applying', lang=self.lang)}",
                            fg=self._p["accent_success"],
                        )
                else:
                    err_msg = outcome.message if outcome is not None else "unknown error"
                    if self._btn_install_update is not None:
                        self._btn_install_update.set_disabled(False)
                    if self._lbl_update_status is not None:
                        self._lbl_update_status.configure(
                            text=t("update.failed", lang=self.lang, error=err_msg),
                            fg=self._p["accent_danger"],
                        )

            self._schedule_ui(_finish)

        threading.Thread(target=_worker, name="ScreenQR-UpdateApplyUI", daemon=True).start()

    def _handle_show_test_qr(self) -> None:
        if self._on_show_test_qr is not None:
            self._on_show_test_qr()
            return
        win = build_test_qr_window(self._root, self._config)
        try:
            win.lift()
            win.focus_force()
        except tk.TclError:
            pass

    # ------------------------------------------------------------------
    # Tab 2: History
    # ------------------------------------------------------------------
    def _build_history_tab(self, parent: tk.Frame) -> tk.Frame:
        p = self._p
        theme = self.theme
        lang = self.lang

        outer = tk.Frame(parent, bg=p["bg_canvas"], padx=24, pady=16)

        # Minimal search bar + count + clear ghost action
        toolbar = tk.Frame(outer, bg=p["bg_canvas"])
        toolbar.pack(fill="x", pady=(0, 8))

        search_border = tk.Frame(toolbar, bg=p["border_subtle"], padx=1, pady=1)
        search_border.pack(side="left", fill="x", expand=True, padx=(0, 10))
        search_inner = tk.Frame(search_border, bg=p["bg_surface"], padx=10, pady=2)
        search_inner.pack(fill="x")

        self._var_search = tk.StringVar(master=self._win)
        search_box = tk.Entry(
            search_inner,
            textvariable=self._var_search,
            font=_ui_font(10),
            fg=p["text_primary"],
            bg=p["bg_surface"],
            insertbackground=p["text_primary"],
            relief="flat",
            bd=0,
            highlightthickness=0,
        )
        search_box.pack(fill="x", ipady=5)
        search_box.bind("<KeyRelease>", lambda _e: self.refresh_history())

        PillButton(
            toolbar,
            text=t("history.btn_clear", lang=lang),
            command=self._handle_clear_unpinned,
            variant="ghost",
            theme=theme,
            height=32,
            radius=8,
            font_size=9,
            pad_x=10,
            bg=p["bg_canvas"],
        ).pack(side="right")

        meta_row = tk.Frame(outer, bg=p["bg_canvas"])
        meta_row.pack(fill="x", pady=(0, 10))
        tk.Label(
            meta_row,
            text=t("history.search_placeholder", lang=lang),
            font=_ui_font(8.5),
            fg=p["text_muted"],
            bg=p["bg_canvas"],
        ).pack(side="left")
        self._lbl_history_count = tk.Label(
            meta_row,
            text="",
            font=_ui_font(8.5),
            fg=p["text_muted"],
            bg=p["bg_canvas"],
        )
        self._lbl_history_count.pack(side="right")

        # Scrollable single-row cards area
        list_wrap = tk.Frame(outer, bg=p["bg_canvas"])
        list_wrap.pack(fill="both", expand=True)

        canvas = tk.Canvas(list_wrap, bg=p["bg_canvas"], highlightthickness=0, bd=0)
        scrollbar = _MinimalScrollbar(list_wrap, command=canvas.yview, theme=theme, width=8)
        list_frame = tk.Frame(canvas, bg=p["bg_canvas"])

        list_frame.bind(
            "<Configure>",
            lambda _e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        win_id = canvas.create_window((0, 0), window=list_frame, anchor="nw")
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win_id, width=e.width))
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y", padx=(4, 0))
        _bind_canvas_wheel(canvas, list_wrap)

        self._history_canvas = canvas
        self._history_list_frame = list_frame
        return outer

    def refresh_history(self) -> None:
        """Reload recent scan entries matching the current search filter."""
        if self._history_list_frame is None or not self.is_open():
            return
        p = self._p

        for child in self._history_list_frame.winfo_children():
            child.destroy()

        query = self._var_search.get().strip() if self._var_search is not None else ""
        entries = _query_history(self._history_store, query, limit=150)

        if self._lbl_history_count is not None:
            self._lbl_history_count.configure(
                text=t("history.count", lang=self.lang, count=len(entries))
            )

        if not entries:
            msg_key = "history.no_matches" if query else "history.empty"
            tk.Label(
                self._history_list_frame,
                text=t(msg_key, lang=self.lang),
                font=_ui_font(10),
                fg=p["text_muted"],
                bg=p["bg_canvas"],
                pady=44,
            ).pack(fill="x")
            return

        for entry in entries:
            self._render_history_row(self._history_list_frame, entry)

    def _render_history_row(self, parent: tk.Frame, entry: HistoryEntry) -> None:
        p = self._p
        theme = self.theme
        lang = self.lang

        border_col = p["border_strong"] if entry.pinned else p["border_subtle"]
        wrap = tk.Frame(parent, bg=border_col, padx=1, pady=1)
        wrap.pack(fill="x", pady=(0, 8))

        row = tk.Frame(wrap, bg=p["bg_surface"], padx=14, pady=10)
        row.pack(fill="x")

        # Pack right-side ghost actions FIRST so they NEVER clip regardless of title width
        actions = tk.Frame(row, bg=p["bg_surface"])
        actions.pack(side="right", padx=(8, 0))

        pin_key = "history.btn_unpin" if entry.pinned else "history.btn_pin"
        action_specs: tuple[tuple[str, Callable[[], None], str], ...] = (
            (t("history.btn_copy", lang=lang), lambda e=entry: self._handle_copy_text(e.raw_text), "ghost"),
            (t("history.btn_open", lang=lang), lambda e=entry: self._handle_open_entry(e), "ghost"),
            (t(pin_key, lang=lang), lambda eid=entry.id: self._handle_toggle_pin(eid), "ghost"),
            ("×", lambda eid=entry.id: self._handle_delete_entry(eid), "ghost"),
        )
        for label, cmd, variant in action_specs:
            PillButton(
                actions,
                text=label,
                command=cmd,
                variant=variant,
                theme=theme,
                height=26,
                radius=6,
                font_size=8.5,
                pad_x=6,
                bg=p["bg_surface"],
            ).pack(side="left", padx=(2, 0))

        # Subtle monochrome type tag + optional 6px emerald pin indicator
        left_meta = tk.Frame(row, bg=p["bg_surface"])
        left_meta.pack(side="left", padx=(0, 10))

        kind_label = t(f"kind.{entry.kind}", lang=lang)
        tag_text = f"● {kind_label}" if entry.pinned else kind_label
        if entry.risk_level == "danger":
            tag_fg = p["accent_danger"]
            tag_bg = p["accent_danger_soft"]
        elif entry.risk_level == "caution":
            tag_fg = p["accent_caution"]
            tag_bg = p["accent_caution_soft"]
        elif entry.pinned:
            tag_fg = p["accent_success"]
            tag_bg = p["bg_elevated"]
        else:
            tag_fg = p["text_secondary"]
            tag_bg = p["bg_elevated"]

        tk.Label(
            left_meta,
            text=tag_text,
            font=_ui_font(8, "semibold"),
            fg=tag_fg,
            bg=tag_bg,
            padx=8,
            pady=3,
        ).pack(side="left")

        # Payload summary + quiet timestamp on middle expanding column
        info = tk.Frame(row, bg=p["bg_surface"])
        info.pack(side="left", fill="x", expand=True)

        title_text = (entry.title or entry.raw_text or "").replace("\n", " ").strip()
        if len(title_text) > 36:
            title_text = title_text[:35] + "…"

        tk.Label(
            info,
            text=title_text,
            font=_ui_font(9.5, "semibold"),
            fg=p["accent_danger"] if entry.risk_level == "danger" else p["text_primary"],
            bg=p["bg_surface"],
            anchor="w",
        ).pack(fill="x")

        sub_raw = (entry.subtitle or "").replace("\n", " ").strip()
        if entry.kind == "url":
            for prefix in ("https://", "http://"):
                if sub_raw.lower().startswith(prefix):
                    sub_raw = sub_raw[len(prefix) :]
                    break
            if title_text and sub_raw.lower().startswith(title_text.lower()):
                remainder = sub_raw[len(title_text) :].lstrip("/")
                sub_raw = f"/{remainder}" if remainder else ""
        ts = _format_timestamp(entry.timestamp_iso)
        if sub_raw and sub_raw != title_text:
            sub_short = sub_raw if len(sub_raw) <= 24 else sub_raw[:23] + "…"
            meta_line = f"{sub_short}  ·  {ts}" if ts else sub_short
        else:
            meta_line = ts

        if meta_line:
            tk.Label(
                info,
                text=meta_line,
                font=_ui_font(8.5),
                fg=p["text_muted"],
                bg=p["bg_surface"],
                anchor="w",
            ).pack(fill="x", pady=(2, 0))

    def _handle_copy_text(self, text: str) -> None:
        if self._on_copy_text is not None:
            self._on_copy_text(text)
            return
        try:
            from screenqr.core.actions import copy_to_clipboard

            copy_to_clipboard(text)
        except Exception:
            try:
                self._root.clipboard_clear()
                self._root.clipboard_append(text)
            except tk.TclError:
                pass

    def _handle_open_entry(self, entry: HistoryEntry) -> None:
        if self._on_open_entry is not None:
            self._on_open_entry(entry)
            return
        try:
            from screenqr.core.actions import execute_primary_action
            from screenqr.core.payload import parse_payload

            parsed = parse_payload(entry.raw_text, lang=self.lang)
            execute_primary_action(parsed, lang=self.lang)
        except Exception:
            logger.warning("Failed to open history entry %s", entry.id, exc_info=True)

    def _handle_toggle_pin(self, entry_id: int) -> None:
        if self._history_store is not None and hasattr(self._history_store, "toggle_pin"):
            try:
                self._history_store.toggle_pin(entry_id)
            except Exception:
                logger.warning("toggle_pin failed", exc_info=True)
        self.refresh_history()

    def _handle_delete_entry(self, entry_id: int) -> None:
        if self._history_store is not None and hasattr(self._history_store, "delete"):
            try:
                self._history_store.delete(entry_id)
            except Exception:
                logger.warning("delete failed", exc_info=True)
        self.refresh_history()

    def _handle_clear_unpinned(self) -> None:
        _clear_unpinned(self._history_store)
        self.refresh_history()

    # ------------------------------------------------------------------
    # Tab 3: Mobile Pairing (Online HTTPS PWA + Local Wi-Fi Companion)
    # ------------------------------------------------------------------
    def _build_mobile_tab(self, parent: tk.Frame) -> tk.Frame:
        p = self._p
        theme = self.theme
        lang = self.lang

        outer = tk.Frame(parent, bg=p["bg_canvas"])

        canvas = tk.Canvas(outer, bg=p["bg_canvas"], highlightthickness=0, bd=0)
        scrollbar = _MinimalScrollbar(outer, command=canvas.yview, theme=theme, width=8)
        scroll_frame = tk.Frame(canvas, bg=p["bg_canvas"], padx=24, pady=18)

        scroll_frame.bind(
            "<Configure>",
            lambda _e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        win_id = canvas.create_window((0, 0), window=scroll_frame, anchor="nw")
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win_id, width=e.width))
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y", padx=(0, 4))
        _bind_canvas_wheel(canvas, outer)

        # Top segmented mode switch: Online PWA (anywhere) vs Local Wi-Fi Network
        top_bar = tk.Frame(scroll_frame, bg=p["bg_canvas"])
        top_bar.pack(fill="x", pady=(0, 16))

        mode_options = (
            [
                ("global", "Онлайн PWA (везде)"),
                ("lan", "Локальная Wi-Fi сеть"),
            ]
            if lang == "ru"
            else [
                ("global", "Online PWA (Anywhere)"),
                ("lan", "Local Wi-Fi Network"),
            ]
        )
        self._mobile_mode_tabs = SegmentedTabs(
            top_bar,
            options=mode_options,
            on_change=self.set_mobile_qr_mode,
            active_key=self._mobile_qr_mode,
            theme=theme,
            compact=False,
            bg=p["bg_canvas"],
        )
        self._mobile_mode_tabs.pack(side="left")

        # 2-column content layout: Left QR card | Right URLs + iOS/Android guides
        content = tk.Frame(scroll_frame, bg=p["bg_canvas"])
        content.pack(fill="both", expand=True)

        # Left QR card on subtle elevated surface
        qr_border = tk.Frame(content, bg=p["border_subtle"], padx=1, pady=1)
        qr_border.pack(side="left", anchor="n", padx=(0, 16))
        qr_card = tk.Frame(qr_border, bg=p["bg_surface"], padx=16, pady=16)
        qr_card.pack(fill="both")

        qr_stage = tk.Frame(qr_card, bg=p["bg_elevated"], padx=10, pady=10)
        qr_stage.pack()
        self._lbl_qr_image = tk.Label(qr_stage, bg=p["bg_elevated"], bd=0, highlightthickness=0)
        self._lbl_qr_image.pack()

        self._lbl_qr_caption = tk.Label(
            qr_card,
            text=t("mobile.scan_qr_hint", lang=lang),
            font=_mono_font(7.5),
            fg=p["text_muted"],
            bg=p["bg_surface"],
            wraplength=228,
            justify="center",
        )
        self._lbl_qr_caption.pack(pady=(10, 12))

        PillButton(
            qr_card,
            text=t("mobile.copy_url", lang=lang),
            command=self._copy_pairing_url,
            variant="secondary",
            theme=theme,
            height=32,
            radius=8,
            font_size=9,
            fill_x=True,
            bg=p["bg_surface"],
        ).pack(fill="x")

        # Right column: Global PWA + Local LAN + Concise iOS/Android guides
        right = tk.Frame(content, bg=p["bg_canvas"])
        right.pack(side="left", fill="both", expand=True)

        # Card A: Global HTTPS PWA
        global_title = "Онлайн PWA (везде)" if lang == "ru" else "Online PWA (Anywhere)"
        global_card = self._make_card(right, global_title)
        self._lbl_global_url = tk.Label(
            global_card,
            text=self._global_pwa_url,
            font=_mono_font(8.5),
            fg=p["text_primary"],
            bg=p["bg_elevated"],
            anchor="w",
            padx=10,
            pady=6,
        )
        self._lbl_global_url.pack(fill="x", pady=(2, 6))

        global_row = tk.Frame(global_card, bg=p["bg_surface"])
        global_row.pack(fill="x")
        tk.Label(
            global_row,
            text=t("mobile.global_hint", lang=lang),
            font=_ui_font(8.5),
            fg=p["text_muted"],
            bg=p["bg_surface"],
            wraplength=280,
            justify="left",
            anchor="w",
        ).pack(side="left", fill="x", expand=True, padx=(0, 8))
        PillButton(
            global_row,
            text=t("history.btn_copy", lang=lang),
            command=lambda: self._handle_copy_text(self._global_pwa_url),
            variant="ghost",
            theme=theme,
            height=28,
            radius=6,
            font_size=8.5,
            pad_x=10,
            bg=p["bg_surface"],
        ).pack(side="right")

        # Card B: Local Wi-Fi Companion Server
        srv_card = self._make_card(right, t("mobile.lan_url", lang=lang))
        self._lbl_mobile_status = tk.Label(
            srv_card,
            text=f"○  {t('mobile.server_stopped', lang=lang)}",
            font=_ui_font(9, "semibold"),
            fg=p["text_muted"],
            bg=p["bg_surface"],
            anchor="w",
        )
        self._lbl_mobile_status.pack(fill="x", pady=(2, 6))

        self._lbl_mobile_url = tk.Label(
            srv_card,
            text="—",
            font=_mono_font(8.5),
            fg=p["text_secondary"],
            bg=p["bg_elevated"],
            anchor="w",
            padx=10,
            pady=6,
        )
        self._lbl_mobile_url.pack(fill="x", pady=(0, 8))

        btn_row = tk.Frame(srv_card, bg=p["bg_surface"])
        btn_row.pack(fill="x")
        self._btn_server_toggle = PillButton(
            btn_row,
            text=t("mobile.start_server", lang=lang),
            command=self._toggle_companion_server,
            variant="secondary",
            theme=theme,
            height=30,
            radius=8,
            font_size=9,
            pad_x=12,
            bg=p["bg_surface"],
        )
        self._btn_server_toggle.pack(side="left", padx=(0, 8))

        PillButton(
            btn_row,
            text=t("mobile.copy_url", lang=lang),
            command=self._copy_pairing_url,
            variant="ghost",
            theme=theme,
            height=30,
            radius=8,
            font_size=9,
            pad_x=10,
            bg=p["bg_surface"],
        ).pack(side="left")

        # Card C: Concise iOS Back-Tap & Android Quick Tile notes
        guides_title = "Быстрый запуск на телефоне" if lang == "ru" else "Mobile Quick Triggers"
        guides_card = self._make_card(right, guides_title)

        ios_heading = "iOS · Back-Tap / Action Button"
        ios_note = (
            "Safari → «На экран Домой». Назначьте быструю команду ScreenQR на двойное касание задней панели (Back-Tap)."
            if lang == "ru"
            else "Safari → Add to Home Screen. Bind the ScreenQR Shortcut to Back-Tap or Action Button."
        )
        tk.Label(
            guides_card,
            text=ios_heading,
            font=_ui_font(9.5, "semibold"),
            fg=p["text_primary"],
            bg=p["bg_surface"],
            anchor="w",
        ).pack(fill="x", pady=(2, 2))
        tk.Label(
            guides_card,
            text=ios_note,
            font=_ui_font(8.5),
            fg=p["text_secondary"],
            bg=p["bg_surface"],
            wraplength=390,
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(0, 6))

        self._add_divider(guides_card)

        android_heading = "Android · Quick Settings Tile / Share"
        android_note = (
            "Chrome → «Установить приложение» для Share, или APK с плиткой быстрых настроек в шторке."
            if lang == "ru"
            else "Chrome → Install App for Share Sheet, or install the APK for a Quick Settings Tile."
        )
        tk.Label(
            guides_card,
            text=android_heading,
            font=_ui_font(9.5, "semibold"),
            fg=p["text_primary"],
            bg=p["bg_surface"],
            anchor="w",
        ).pack(fill="x", pady=(4, 2))
        tk.Label(
            guides_card,
            text=android_note,
            font=_ui_font(8.5),
            fg=p["text_secondary"],
            bg=p["bg_surface"],
            wraplength=390,
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(0, 2))

        tk.Label(
            scroll_frame,
            text=t("mobile.offline_note", lang=lang),
            font=_ui_font(8.5),
            fg=p["text_muted"],
            bg=p["bg_canvas"],
            anchor="w",
        ).pack(fill="x", pady=(2, 0))

        return outer

    def set_mobile_qr_mode(self, mode: str) -> None:
        """Toggle Mobile tab QR between local LAN server (`lan`) and global HTTPS PWA (`global`)."""
        self._mobile_qr_mode = "global" if mode == "global" else "lan"
        self._refresh_mobile_tab()

    def _ensure_companion_started(self, auto_start: bool = True) -> None:
        if self._companion is None:
            self._companion = CompanionServer(port=self._config.companion_port)
            self._owns_companion = True
        if auto_start and not self._companion.is_running():
            try:
                self._companion.start()
            except Exception as exc:
                logger.warning("Failed to start CompanionServer: %s", exc)

    def _toggle_companion_server(self) -> None:
        if self._companion is None:
            self._ensure_companion_started(auto_start=True)
        elif self._companion.is_running():
            self._companion.stop()
        else:
            try:
                self._companion.start()
            except Exception as exc:
                logger.warning("Failed to restart CompanionServer: %s", exc)
        self._refresh_mobile_tab()

    def _refresh_mobile_tab(self) -> None:
        if not self.is_open() or self._lbl_mobile_status is None:
            return
        p = self._p
        running = self._companion is not None and self._companion.is_running()
        lan_url = ""
        if running and self._companion is not None:
            lan_url = self._companion.get_pairing_url()
            self._lbl_mobile_status.configure(
                text=f"●  {t('mobile.server_running', lang=self.lang)}",
                fg=p["accent_success"],
            )
            if self._lbl_mobile_url is not None:
                self._lbl_mobile_url.configure(text=lan_url, fg=p["text_primary"])
            if self._btn_server_toggle is not None:
                self._btn_server_toggle.set_text(t("mobile.stop_server", lang=self.lang))
                self._btn_server_toggle.set_variant("secondary")
        else:
            self._lbl_mobile_status.configure(
                text=f"○  {t('mobile.server_stopped', lang=self.lang)}",
                fg=p["text_muted"],
            )
            if self._lbl_mobile_url is not None:
                self._lbl_mobile_url.configure(text="—", fg=p["text_muted"])
            if self._btn_server_toggle is not None:
                self._btn_server_toggle.set_text(t("mobile.start_server", lang=self.lang))
                self._btn_server_toggle.set_variant("primary")

        if self._mobile_mode_tabs is not None:
            self._mobile_mode_tabs.set_active(self._mobile_qr_mode, notify=False)

        is_global = self._mobile_qr_mode == "global"
        if is_global:
            qr_url = self._global_pwa_url
            self._current_pairing_url = self._global_pwa_url
            caption = self._global_pwa_url.replace("https://", "").replace("http://", "").rstrip("/")
        else:
            self._current_pairing_url = lan_url
            qr_url = lan_url or self._global_pwa_url
            raw_cap = lan_url if lan_url else self._global_pwa_url
            caption = raw_cap.replace("https://", "").replace("http://", "").rstrip("/")

        if self._lbl_qr_caption is not None:
            self._lbl_qr_caption.configure(text=caption)

        if qr_url:
            try:
                qr_pil = render_pairing_qr_image(qr_url, target_size=204, theme=self.theme)
                self._qr_photo = ImageTk.PhotoImage(qr_pil, master=self._win)
                if self._lbl_qr_image is not None:
                    self._lbl_qr_image.configure(image=self._qr_photo, text="")
            except Exception as exc:
                logger.warning("Failed to render pairing QR: %s", exc)

    def _copy_pairing_url(self) -> None:
        target = self._current_pairing_url or self._global_pwa_url
        if target:
            self._handle_copy_text(target)

    def shutdown(self) -> None:
        """Close window and stop companion server if owned by this window."""
        self.close()
        if self._owns_companion and self._companion is not None:
            self._companion.stop()
