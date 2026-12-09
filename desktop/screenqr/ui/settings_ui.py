"""Tabbed dark-glass Settings, Scan History, and Mobile Pairing window for ScreenQR."""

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

logger = logging.getLogger(__name__)

# Pure dark-glass design tokens (matching ActionHUD & LaserOverlay)
BG_SURFACE = "#0B0F17"
BG_CARD = "#131A26"
BG_ELEVATED = "#1B2434"
BG_HOVER = "#233046"
BORDER_SUBTLE = "#243044"
ACCENT_EMERALD = "#10B981"
ACCENT_EMERALD_HOVER = "#059669"
ACCENT_CYAN = "#22D3EE"
ACCENT_AMBER = "#F59E0B"
ACCENT_DANGER = "#EF4444"
TEXT_PRIMARY = "#F8FAFC"
TEXT_SECONDARY = "#CBD5E1"
TEXT_MUTED = "#94A3B8"

_KIND_ICONS: dict[str, str] = {
    "url": "🔗",
    "wifi": "📶",
    "sbp": "₽",
    "russian_bank": "🏦",
    "otp": "🔐",
    "vcard": "👤",
    "email": "✉️",
    "phone": "📞",
    "sms": "💬",
    "geo": "📍",
    "messenger": "✈️",
    "crypto": "₿",
    "text": "📝",
}


def _ui_font(size: int = 10, weight: str = "normal") -> tuple[str, int, str]:
    if sys.platform == "darwin":
        family = "SF Pro Text"
    elif sys.platform == "win32":
        family = "Segoe UI"
    else:
        family = "Ubuntu"
    return (family, size, weight)


def _mono_font(size: int = 10) -> tuple[str, int]:
    if sys.platform == "darwin":
        return ("Menlo", size)
    if sys.platform == "win32":
        return ("Consolas", size)
    return ("DejaVu Sans Mono", size)


def render_pairing_qr_image(url: str, target_size: int = 216) -> Image.Image:
    """Render a crisp, high-contrast scannable pairing QR card as a PIL RGB image."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=ERROR_CORRECT_M,
        box_size=8,
        border=3,
    )
    qr.add_data(url)
    qr.make(fit=True)
    qr_img = qr.make_image(fill_color="#0B0F17", back_color="#FFFFFF").convert("RGB")

    pad = 12
    inner_size = max(120, target_size - pad * 2)
    qr_resized = qr_img.resize((inner_size, inner_size), Image.Resampling.NEAREST)

    card = Image.new("RGB", (target_size, target_size), "#FFFFFF")
    card.paste(qr_resized, (pad, pad))

    draw = ImageDraw.Draw(card)
    draw.rectangle(
        [0, 0, target_size - 1, target_size - 1],
        outline=ACCENT_EMERALD,
        width=3,
    )
    return card


TEST_QR_URL: str = __default_pwa_url__
TEST_QR_WIFI: str = "WIFI:T:WPA;S:ScreenQR_Demo_5G;P:FastScan2026;;"


def render_test_qr_images(target_size: int = 224) -> tuple[Image.Image, Image.Image]:
    """Render two scannable test QR cards: standard URL QR and dark-mode inverted Wi-Fi QR."""
    pad = 12
    inner_size = max(128, target_size - pad * 2)

    # 1. Standard high-contrast URL QR (dark modules on white quiet zone)
    qr_std = qrcode.QRCode(
        version=None,
        error_correction=ERROR_CORRECT_M,
        box_size=8,
        border=4,
    )
    qr_std.add_data(TEST_QR_URL)
    qr_std.make(fit=True)
    std_raw = qr_std.make_image(fill_color="#0B0F17", back_color="#FFFFFF").convert("RGB")
    std_resized = std_raw.resize((inner_size, inner_size), Image.Resampling.NEAREST)
    std_card = Image.new("RGB", (target_size, target_size), "#FFFFFF")
    std_card.paste(std_resized, (pad, pad))
    ImageDraw.Draw(std_card).rectangle(
        [0, 0, target_size - 1, target_size - 1],
        outline=ACCENT_EMERALD,
        width=2,
    )

    # 2. Dark-mode inverted Wi-Fi QR (bright modules on dark quiet zone)
    qr_inv = qrcode.QRCode(
        version=None,
        error_correction=ERROR_CORRECT_M,
        box_size=8,
        border=4,
    )
    qr_inv.add_data(TEST_QR_WIFI)
    qr_inv.make(fit=True)
    inv_raw = qr_inv.make_image(fill_color="#FFFFFF", back_color="#0B0F17").convert("RGB")
    inv_resized = inv_raw.resize((inner_size, inner_size), Image.Resampling.NEAREST)
    inv_card = Image.new("RGB", (target_size, target_size), "#0B0F17")
    inv_card.paste(inv_resized, (pad, pad))
    ImageDraw.Draw(inv_card).rectangle(
        [0, 0, target_size - 1, target_size - 1],
        outline=ACCENT_CYAN,
        width=2,
    )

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


def build_test_qr_window(
    parent: tk.Misc | None,
    config: AppConfig,
) -> tk.Toplevel | tk.Tk:
    """Create a dark-glass Test QR window with normal URL and dark-mode inverted Wi-Fi QRs."""
    lang = config.language
    is_standalone = parent is None
    win: tk.Toplevel | tk.Tk = tk.Tk() if is_standalone else tk.Toplevel(parent)
    win.title(t("test_qr.title", lang=lang))
    win.configure(bg=BG_SURFACE)
    win.geometry("680x510")
    win.minsize(640, 480)
    win.resizable(False, False)

    def _close(_event: Any = None) -> None:
        try:
            win.destroy()
        except tk.TclError:
            pass

    win.protocol("WM_DELETE_WINDOW", _close)
    win.bind("<Escape>", _close)

    try:
        from screenqr.ui.tray import create_tray_icon_image

        icon_photo = ImageTk.PhotoImage(create_tray_icon_image(size=32, state="idle"), master=win)
        win.iconphoto(False, icon_photo)
        win._screenqr_icon_ref = icon_photo  # type: ignore[attr-defined]
    except Exception:
        pass

    # Header
    header = tk.Frame(win, bg=BG_CARD, padx=20, pady=12)
    header.pack(fill="x")
    tk.Label(
        header,
        text=f"◈ {t('test_qr.title', lang=lang)}",
        font=_ui_font(13, "bold"),
        fg=ACCENT_EMERALD,
        bg=BG_CARD,
    ).pack(side="left")
    tk.Label(
        header,
        text=f"v{__version__}",
        font=_mono_font(9),
        fg=TEXT_MUTED,
        bg=BG_CARD,
    ).pack(side="right")
    tk.Frame(win, bg=BORDER_SUBTLE, height=1).pack(fill="x")

    # Instructions banner
    hint_wrap = tk.Frame(win, bg=BG_SURFACE, padx=20, pady=12)
    hint_wrap.pack(fill="x")
    hint_box = tk.Frame(hint_wrap, bg=BG_ELEVATED, padx=14, pady=10)
    hint_box.pack(fill="x")
    hint_text = t(
        "test_qr.hint",
        lang=lang,
        scan_hotkey=_pretty_hotkey(config.hotkey_scan) or "Ctrl+Shift+Q",
        hold_hotkey=_pretty_hotkey(config.hotkey_hold) or "Ctrl+Alt+Q",
        snip_hotkey=_pretty_hotkey(config.hotkey_snip) or "Ctrl+Shift+A",
    )
    tk.Label(
        hint_box,
        text=f"⚡ {hint_text}",
        font=_ui_font(10, "bold"),
        fg=TEXT_PRIMARY,
        bg=BG_ELEVATED,
        wraplength=610,
        justify="left",
        anchor="w",
    ).pack(fill="x")

    # Two scannable QR cards side-by-side
    std_img, inv_img = render_test_qr_images(target_size=224)
    std_photo = ImageTk.PhotoImage(std_img, master=win)
    inv_photo = ImageTk.PhotoImage(inv_img, master=win)
    win._screenqr_test_photos = (std_photo, inv_photo)  # type: ignore[attr-defined]

    cards = tk.Frame(win, bg=BG_SURFACE, padx=20)
    cards.pack(fill="both", expand=True)

    for idx, (label_key, photo, caption, accent) in enumerate(
        (
            ("test_qr.standard_label", std_photo, TEST_QR_URL, ACCENT_EMERALD),
            ("test_qr.inverted_label", inv_photo, "Wi-Fi: ScreenQR_Demo_5G", ACCENT_CYAN),
        )
    ):
        border = tk.Frame(cards, bg=BORDER_SUBTLE, padx=1, pady=1)
        border.pack(side="left", fill="both", expand=True, padx=(0, 12 if idx == 0 else 0))
        card = tk.Frame(border, bg=BG_CARD, padx=16, pady=12)
        card.pack(fill="both", expand=True)
        tk.Label(
            card,
            text=t(label_key, lang=lang),
            font=_ui_font(10, "bold"),
            fg=accent,
            bg=BG_CARD,
        ).pack(pady=(0, 10))
        tk.Label(card, image=photo, bg=BG_CARD).pack()
        tk.Label(
            card,
            text=caption,
            font=_mono_font(8),
            fg=TEXT_MUTED,
            bg=BG_CARD,
            wraplength=260,
        ).pack(pady=(8, 0))

    # Footer
    footer = tk.Frame(win, bg=BG_SURFACE, padx=20, pady=12)
    footer.pack(fill="x")
    tk.Button(
        footer,
        text=t("test_qr.close", lang=lang),
        font=_ui_font(9, "bold"),
        fg=TEXT_PRIMARY,
        bg=BG_ELEVATED,
        activeforeground=TEXT_PRIMARY,
        activebackground=BG_HOVER,
        bd=0,
        padx=18,
        pady=6,
        cursor="hand2",
        command=_close,
    ).pack(side="right")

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
    """Dark-glass tabbed Tkinter window for Settings, History, and Mobile Pairing."""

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
        self._tab_buttons: dict[str, tk.Button] = {}
        self._tab_underlines: dict[str, tk.Frame] = {}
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
        self._lbl_autostart_detail: tk.Label | None = None
        self._lbl_settings_status: tk.Label | None = None

        # Update & diagnostics widgets
        self._lbl_update_version: tk.Label | None = None
        self._lbl_update_repo: tk.Label | None = None
        self._lbl_update_status: tk.Label | None = None
        self._btn_check_update: tk.Button | None = None
        self._btn_install_update: tk.Button | None = None
        self._btn_test_qr: tk.Button | None = None
        self._latest_update_info: UpdateInfo | None = None
        self._update_busy: bool = False

        # History tab widgets
        self._var_search: tk.StringVar | None = None
        self._history_list_frame: tk.Frame | None = None
        self._history_canvas: tk.Canvas | None = None
        self._lbl_history_count: tk.Label | None = None

        # Mobile tab widgets
        self._lbl_mobile_status: tk.Label | None = None
        self._lbl_mobile_url: tk.Label | None = None
        self._lbl_global_url: tk.Label | None = None
        self._lbl_qr_image: tk.Label | None = None
        self._lbl_qr_caption: tk.Label | None = None
        self._btn_server_toggle: tk.Button | None = None
        self._btn_mode_lan: tk.Button | None = None
        self._btn_mode_global: tk.Button | None = None
        self._qr_photo: ImageTk.PhotoImage | None = None
        self._current_pairing_url: str = ""
        self._global_pwa_url: str = __default_pwa_url__
        self._mobile_qr_mode: str = "lan"

    @property
    def lang(self) -> str:
        return self._config.language

    def update_config(self, config: AppConfig) -> None:
        """Sync external config changes into the window."""
        self._config = AppConfig.from_dict(config.to_dict())
        if self.is_open():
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

    def _build_window(self) -> None:
        win = tk.Toplevel(self._root)
        self._win = win
        win.title(t("settings.window_title", lang=self.lang))
        win.configure(bg=BG_SURFACE)
        win.geometry("760x640")
        win.minsize(680, 560)
        win.protocol("WM_DELETE_WINDOW", self.close)
        win.bind("<Escape>", lambda _e: self.close())

        # Apply tray icon as window icon if supported
        try:
            from screenqr.ui.tray import create_tray_icon_image

            icon_photo = ImageTk.PhotoImage(create_tray_icon_image(size=32, state="idle"))
            win.iconphoto(False, icon_photo)
            win._screenqr_icon_ref = icon_photo  # type: ignore[attr-defined]
        except Exception:
            pass

        # Header bar
        header = tk.Frame(win, bg=BG_CARD, padx=20, pady=14)
        header.pack(fill="x")

        title_row = tk.Frame(header, bg=BG_CARD)
        title_row.pack(fill="x")
        tk.Label(
            title_row,
            text=f"◈ {__app_name__}",
            font=_ui_font(14, "bold"),
            fg=ACCENT_EMERALD,
            bg=BG_CARD,
        ).pack(side="left")
        tk.Label(
            title_row,
            text=f"v{__version__} · {t('app.tagline', lang=self.lang)}",
            font=_ui_font(9),
            fg=TEXT_MUTED,
            bg=BG_CARD,
        ).pack(side="left", padx=(10, 0), pady=(3, 0))

        # Custom dark-glass tab strip
        tab_bar = tk.Frame(win, bg=BG_CARD, padx=16)
        tab_bar.pack(fill="x")
        tk.Frame(win, bg=BORDER_SUBTLE, height=1).pack(fill="x")

        self._tab_buttons.clear()
        self._tab_underlines.clear()
        self._tab_frames.clear()

        tabs = [
            ("settings", f"⚙  {t('settings.tab_general', lang=self.lang)}"),
            ("history", f"🕘  {t('settings.tab_history', lang=self.lang)}"),
            ("mobile", f"📱  {t('settings.tab_mobile', lang=self.lang)}"),
        ]
        for tab_id, label in tabs:
            holder = tk.Frame(tab_bar, bg=BG_CARD)
            holder.pack(side="left", padx=(0, 8))
            btn = tk.Button(
                holder,
                text=label,
                font=_ui_font(10, "bold"),
                fg=TEXT_MUTED,
                bg=BG_CARD,
                activeforeground=TEXT_PRIMARY,
                activebackground=BG_CARD,
                bd=0,
                padx=14,
                pady=10,
                cursor="hand2",
                command=lambda tid=tab_id: self.select_tab(tid),
            )
            btn.pack(side="top")
            underline = tk.Frame(holder, bg=BG_CARD, height=2)
            underline.pack(fill="x", side="bottom")
            self._tab_buttons[tab_id] = btn
            self._tab_underlines[tab_id] = underline

        # Content container
        body = tk.Frame(win, bg=BG_SURFACE)
        body.pack(fill="both", expand=True)

        self._tab_frames["settings"] = self._build_settings_tab(body)
        self._tab_frames["history"] = self._build_history_tab(body)
        self._tab_frames["mobile"] = self._build_mobile_tab(body)

        self._sync_vars_from_config()

    def select_tab(self, tab_id: str) -> None:
        """Switch active tab and refresh dynamic content (history / companion QR)."""
        if tab_id not in self._tab_frames:
            return
        self._active_tab = tab_id
        for tid, frame in self._tab_frames.items():
            frame.pack_forget()
            btn = self._tab_buttons[tid]
            ul = self._tab_underlines[tid]
            if tid == tab_id:
                btn.configure(fg=TEXT_PRIMARY)
                ul.configure(bg=ACCENT_EMERALD)
            else:
                btn.configure(fg=TEXT_MUTED)
                ul.configure(bg=BG_CARD)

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
        outer = tk.Frame(parent, bg=BG_SURFACE)

        canvas = tk.Canvas(outer, bg=BG_SURFACE, highlightthickness=0, bd=0)
        scrollbar = tk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        scroll_frame = tk.Frame(canvas, bg=BG_SURFACE, padx=22, pady=16)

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
        scrollbar.pack(side="right", fill="y")

        # Variables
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

        # Card 1: Global Hotkeys
        hk_card = self._make_card(scroll_frame, t("settings.section_hotkeys", lang=self.lang))
        self._add_entry_row(hk_card, t("settings.hotkey_scan", lang=self.lang), self._var_hotkey_scan)
        self._add_entry_row(hk_card, t("settings.hotkey_hold", lang=self.lang), self._var_hotkey_hold)
        self._add_entry_row(hk_card, t("settings.hotkey_snip", lang=self.lang), self._var_hotkey_snip)
        self._add_checkbox(hk_card, t("settings.hold_enabled", lang=self.lang), self._var_hold_enabled)

        # Card 2: Scan Behavior
        beh_card = self._make_card(scroll_frame, t("settings.section_behavior", lang=self.lang))
        self._add_checkbox(beh_card, t("settings.auto_copy", lang=self.lang), self._var_auto_copy)
        self._add_checkbox(beh_card, t("settings.auto_open_safe", lang=self.lang), self._var_auto_open)
        self._add_checkbox(beh_card, t("settings.play_sound", lang=self.lang), self._var_play_sound)
        self._add_checkbox(beh_card, t("settings.show_laser", lang=self.lang), self._var_show_laser)

        # Card 3: System & Language (Live Autostart Toggle)
        sys_card = self._make_card(scroll_frame, t("settings.section_system", lang=self.lang))
        self._add_checkbox(
            sys_card,
            t("settings.autostart", lang=self.lang),
            self._var_autostart,
            command=self._on_autostart_toggle_clicked,
        )
        self._lbl_autostart_detail = tk.Label(
            sys_card,
            text="",
            font=_ui_font(9),
            fg=ACCENT_CYAN,
            bg=BG_CARD,
            anchor="w",
        )
        self._lbl_autostart_detail.pack(fill="x", padx=(24, 0), pady=(0, 8))

        lang_row = tk.Frame(sys_card, bg=BG_CARD)
        lang_row.pack(fill="x", pady=(4, 4))
        tk.Label(
            lang_row,
            text=t("settings.language", lang=self.lang),
            font=_ui_font(10),
            fg=TEXT_SECONDARY,
            bg=BG_CARD,
        ).pack(side="left")
        for code, lbl_key in (("ru", "settings.lang_ru"), ("en", "settings.lang_en")):
            tk.Radiobutton(
                lang_row,
                text=t(lbl_key, lang=self.lang),
                variable=self._var_language,
                value=code,
                font=_ui_font(10),
                fg=TEXT_PRIMARY,
                bg=BG_CARD,
                activeforeground=TEXT_PRIMARY,
                activebackground=BG_CARD,
                selectcolor=BG_ELEVATED,
                highlightthickness=0,
                cursor="hand2",
            ).pack(side="right", padx=(12, 0))

        # Card 4: Privacy
        priv_card = self._make_card(scroll_frame, t("settings.section_privacy", lang=self.lang))
        self._add_checkbox(priv_card, t("settings.save_history", lang=self.lang), self._var_save_history)
        self._add_checkbox(priv_card, t("settings.save_sensitive", lang=self.lang), self._var_save_sensitive)

        # Card 5: Updates & Diagnostics
        upd_card = self._make_card(scroll_frame, t("update.section_title", lang=self.lang))
        upd_meta = tk.Frame(upd_card, bg=BG_CARD)
        upd_meta.pack(fill="x", pady=(0, 6))
        self._lbl_update_version = tk.Label(
            upd_meta,
            text=t("update.current_version", lang=self.lang, version=__version__),
            font=_ui_font(10, "bold"),
            fg=ACCENT_EMERALD,
            bg=BG_CARD,
            anchor="w",
        )
        self._lbl_update_version.pack(side="left")
        self._lbl_update_repo = tk.Label(
            upd_meta,
            text=f"{t('update.repo_label', lang=self.lang)}: {self._config.update_repo}",
            font=_mono_font(9),
            fg=TEXT_MUTED,
            bg=BG_CARD,
            anchor="e",
        )
        self._lbl_update_repo.pack(side="right")

        self._add_checkbox(
            upd_card,
            t("update.auto_toggle", lang=self.lang),
            self._var_auto_update,
        )

        upd_btns = tk.Frame(upd_card, bg=BG_CARD)
        upd_btns.pack(fill="x", pady=(8, 4))

        self._btn_check_update = tk.Button(
            upd_btns,
            text=t("update.check", lang=self.lang),
            font=_ui_font(9, "bold"),
            fg=TEXT_PRIMARY,
            bg=BG_ELEVATED,
            activeforeground=TEXT_PRIMARY,
            activebackground=BG_HOVER,
            bd=0,
            padx=14,
            pady=6,
            cursor="hand2",
            command=self._handle_check_updates,
        )
        self._btn_check_update.pack(side="left", padx=(0, 8))

        self._btn_install_update = tk.Button(
            upd_btns,
            text=f"⬇ {t('update.install_now', lang=self.lang)}",
            font=_ui_font(9, "bold"),
            fg="#052E16",
            bg=ACCENT_EMERALD,
            activeforeground="#052E16",
            activebackground=ACCENT_EMERALD_HOVER,
            bd=0,
            padx=14,
            pady=6,
            cursor="hand2",
            command=self._handle_install_update,
        )
        # Shown dynamically via _render_update_status() when an update is available

        self._btn_test_qr = tk.Button(
            upd_btns,
            text=f"◈ {t('tray.test_qr', lang=self.lang)}",
            font=_ui_font(9, "bold"),
            fg=ACCENT_CYAN,
            bg=BG_ELEVATED,
            activeforeground=TEXT_PRIMARY,
            activebackground=BG_HOVER,
            bd=0,
            padx=14,
            pady=6,
            cursor="hand2",
            command=self._handle_show_test_qr,
        )
        self._btn_test_qr.pack(side="right")

        self._lbl_update_status = tk.Label(
            upd_card,
            text="",
            font=_ui_font(9),
            fg=TEXT_MUTED,
            bg=BG_CARD,
            anchor="w",
            justify="left",
            wraplength=640,
        )
        self._lbl_update_status.pack(fill="x", pady=(4, 0))

        # Footer Save & Apply bar
        footer = tk.Frame(scroll_frame, bg=BG_SURFACE, pady=10)
        footer.pack(fill="x")

        self._lbl_settings_status = tk.Label(
            footer,
            text="",
            font=_ui_font(9, "bold"),
            fg=ACCENT_EMERALD,
            bg=BG_SURFACE,
            anchor="w",
        )
        self._lbl_settings_status.pack(side="left", fill="x", expand=True)

        tk.Button(
            footer,
            text=t("settings.btn_save", lang=self.lang),
            font=_ui_font(10, "bold"),
            fg="#052E16",
            bg=ACCENT_EMERALD,
            activeforeground="#052E16",
            activebackground=ACCENT_EMERALD_HOVER,
            bd=0,
            padx=20,
            pady=9,
            cursor="hand2",
            command=self._handle_save_settings,
        ).pack(side="right")

        return outer

    def _make_card(self, parent: tk.Frame, title: str) -> tk.Frame:
        wrapper = tk.Frame(parent, bg=BORDER_SUBTLE, padx=1, pady=1)
        wrapper.pack(fill="x", pady=(0, 12))
        card = tk.Frame(wrapper, bg=BG_CARD, padx=16, pady=12)
        card.pack(fill="x")
        tk.Label(
            card,
            text=title.upper(),
            font=_ui_font(9, "bold"),
            fg=ACCENT_CYAN,
            bg=BG_CARD,
            anchor="w",
        ).pack(fill="x", pady=(0, 8))
        return card

    def _add_entry_row(self, parent: tk.Frame, label: str, var: tk.StringVar) -> None:
        row = tk.Frame(parent, bg=BG_CARD)
        row.pack(fill="x", pady=4)
        tk.Label(
            row,
            text=label,
            font=_ui_font(10),
            fg=TEXT_SECONDARY,
            bg=BG_CARD,
            anchor="w",
        ).pack(side="left")
        entry = tk.Entry(
            row,
            textvariable=var,
            font=_mono_font(10),
            fg=TEXT_PRIMARY,
            bg=BG_ELEVATED,
            insertbackground=ACCENT_EMERALD,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER_SUBTLE,
            highlightcolor=ACCENT_EMERALD,
            width=22,
        )
        entry.pack(side="right", ipady=4, padx=(8, 0))

    def _add_checkbox(
        self,
        parent: tk.Frame,
        label: str,
        var: tk.BooleanVar,
        command: Callable[[], None] | None = None,
    ) -> tk.Checkbutton:
        cb = tk.Checkbutton(
            parent,
            text=label,
            variable=var,
            command=command,
            font=_ui_font(10),
            fg=TEXT_PRIMARY,
            bg=BG_CARD,
            activeforeground=TEXT_PRIMARY,
            activebackground=BG_CARD,
            selectcolor=BG_ELEVATED,
            highlightthickness=0,
            anchor="w",
            cursor="hand2",
        )
        cb.pack(fill="x", pady=3)
        return cb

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
        self._var_language.set(self._config.language)  # type: ignore[union-attr]
        self._refresh_autostart_status()
        self._render_update_status()

    def _refresh_autostart_status(self) -> None:
        if self._var_autostart is None:
            return
        try:
            from screenqr.platform.autostart import get_autostart_status

            status = get_autostart_status()
            self._var_autostart.set(bool(status.enabled))
            if self._lbl_autostart_detail is not None:
                if not status.supported:
                    self._lbl_autostart_detail.configure(
                        text=t("settings.autostart_unsupported", lang=self.lang),
                        fg=TEXT_MUTED,
                    )
                elif status.enabled:
                    self._lbl_autostart_detail.configure(
                        text=t("settings.autostart_active", lang=self.lang, mechanism=status.mechanism),
                        fg=ACCENT_EMERALD,
                    )
                else:
                    self._lbl_autostart_detail.configure(
                        text=t("settings.autostart_inactive", lang=self.lang),
                        fg=TEXT_MUTED,
                    )
        except Exception as exc:
            logger.debug("Autostart status check unavailable: %s", exc)
            self._var_autostart.set(self._config.autostart_enabled)
            if self._lbl_autostart_detail is not None:
                self._lbl_autostart_detail.configure(text="", fg=TEXT_MUTED)

    def _on_autostart_toggle_clicked(self) -> None:
        if self._var_autostart is None:
            return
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
                        text=t("autostart.enabled", lang=self.lang, mechanism=status.mechanism),
                        fg=ACCENT_EMERALD,
                    )
                else:
                    self._lbl_autostart_detail.configure(
                        text=t("autostart.disabled", lang=self.lang),
                        fg=TEXT_MUTED,
                    )
            self._config.autostart_enabled = desired
        except Exception as exc:
            logger.warning("Live autostart toggle failed: %s", exc)
            if self._lbl_autostart_detail is not None:
                self._lbl_autostart_detail.configure(
                    text=t("autostart.error", lang=self.lang, error=str(exc)),
                    fg=ACCENT_DANGER,
                )

    def _handle_save_settings(self) -> None:
        if self._var_hotkey_scan is None:
            return
        old_lang = self._config.language
        new_lang = self._var_language.get() if self._var_language is not None else old_lang
        if new_lang not in ("ru", "en"):
            new_lang = "ru"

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

        self._config = updated

        try:
            if self._on_config_saved is not None:
                self._on_config_saved(updated)
            else:
                from screenqr.core.config import save_config

                save_config(updated)

            if old_lang != new_lang and self.is_open():
                active = self._active_tab
                self.close()
                self.show(tab=active)
            if self._lbl_settings_status is not None and self.is_open():
                self._lbl_settings_status.configure(
                    text=f"✓ {t('settings.saved_ok', lang=self.lang)}",
                    fg=ACCENT_EMERALD,
                )
        except Exception as exc:
            logger.warning("Failed to save settings: %s", exc)
            if self._lbl_settings_status is not None and self.is_open():
                self._lbl_settings_status.configure(
                    text=t("settings.save_failed", lang=self.lang, error=str(exc)),
                    fg=ACCENT_DANGER,
                )

    def set_update_info(self, info: UpdateInfo | None) -> None:
        """Update the Settings tab live update status line and Install button."""
        self._latest_update_info = info
        self._update_busy = False
        self._render_update_status()

    def _render_update_status(self) -> None:
        if not self.is_open():
            return
        if self._btn_check_update is not None:
            self._btn_check_update.configure(state="normal")
        info = self._latest_update_info
        if info is None:
            if self._btn_install_update is not None:
                self._btn_install_update.pack_forget()
            if self._lbl_update_status is not None:
                self._lbl_update_status.configure(text="", fg=TEXT_MUTED)
            return

        if info.error:
            if self._btn_install_update is not None:
                self._btn_install_update.pack_forget()
            if self._lbl_update_status is not None:
                self._lbl_update_status.configure(
                    text=f"⚠ {t('update.failed', lang=self.lang, error=info.error)}",
                    fg=ACCENT_DANGER,
                )
            return

        if info.update_available:
            clean_ver = (info.latest_version or "").lstrip("vV")
            if self._btn_install_update is not None:
                self._btn_install_update.configure(
                    text=f"⬇ {t('update.install_now', lang=self.lang)} (v{clean_ver})",
                    state="normal",
                )
                if not self._btn_install_update.winfo_ismapped():
                    self._btn_install_update.pack(side="left", padx=(0, 8))
            status_msg = f"✨ {t('update.available', lang=self.lang, version=clean_ver)}"
            if info.release_notes:
                snippet = info.release_notes.replace("\n", " ").strip()[:120]
                status_msg = f"{status_msg} — {snippet}"
            if self._lbl_update_status is not None:
                self._lbl_update_status.configure(text=status_msg, fg=ACCENT_EMERALD)
        else:
            if self._btn_install_update is not None:
                self._btn_install_update.pack_forget()
            clean_cur = (info.current_version or __version__).lstrip("vV")
            if self._lbl_update_status is not None:
                self._lbl_update_status.configure(
                    text=f"✓ {t('update.up_to_date', lang=self.lang)} (v{clean_cur})",
                    fg=ACCENT_EMERALD,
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
            self._btn_check_update.configure(state="disabled")
        if self._lbl_update_status is not None:
            self._lbl_update_status.configure(
                text=f"⟳ {t('update.checking', lang=self.lang)}",
                fg=ACCENT_CYAN,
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
            self._btn_install_update.configure(state="disabled")
        if self._btn_check_update is not None:
            self._btn_check_update.configure(state="disabled")
        if self._lbl_update_status is not None:
            self._lbl_update_status.configure(
                text=f"⬇ {t('update.downloading', lang=self.lang)}",
                fg=ACCENT_CYAN,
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
                    self._btn_check_update.configure(state="normal")
                if outcome is not None and outcome.ok:
                    if self._lbl_update_status is not None:
                        self._lbl_update_status.configure(
                            text=f"✓ {outcome.message or t('update.applying', lang=self.lang)}",
                            fg=ACCENT_EMERALD,
                        )
                else:
                    err_msg = outcome.message if outcome is not None else "unknown error"
                    if self._btn_install_update is not None:
                        self._btn_install_update.configure(state="normal")
                    if self._lbl_update_status is not None:
                        self._lbl_update_status.configure(
                            text=f"⚠ {t('update.failed', lang=self.lang, error=err_msg)}",
                            fg=ACCENT_DANGER,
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
        outer = tk.Frame(parent, bg=BG_SURFACE, padx=20, pady=14)

        # Toolbar: live search + count + clear non-pinned
        toolbar = tk.Frame(outer, bg=BG_SURFACE)
        toolbar.pack(fill="x", pady=(0, 10))

        self._var_search = tk.StringVar(master=self._win)
        search_box = tk.Entry(
            toolbar,
            textvariable=self._var_search,
            font=_ui_font(10),
            fg=TEXT_PRIMARY,
            bg=BG_ELEVATED,
            insertbackground=ACCENT_EMERALD,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER_SUBTLE,
            highlightcolor=ACCENT_EMERALD,
        )
        search_box.pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 10))
        search_box.bind("<KeyRelease>", lambda _e: self.refresh_history())

        tk.Button(
            toolbar,
            text=t("history.btn_clear", lang=self.lang),
            font=_ui_font(9, "bold"),
            fg=TEXT_SECONDARY,
            bg=BG_ELEVATED,
            activeforeground=TEXT_PRIMARY,
            activebackground=BG_HOVER,
            bd=0,
            padx=12,
            pady=6,
            cursor="hand2",
            command=self._handle_clear_unpinned,
        ).pack(side="right")

        meta_row = tk.Frame(outer, bg=BG_SURFACE)
        meta_row.pack(fill="x", pady=(0, 8))
        tk.Label(
            meta_row,
            text=f"🔍 {t('history.search_placeholder', lang=self.lang)}",
            font=_ui_font(8),
            fg=TEXT_MUTED,
            bg=BG_SURFACE,
        ).pack(side="left")
        self._lbl_history_count = tk.Label(
            meta_row,
            text="",
            font=_ui_font(9),
            fg=TEXT_MUTED,
            bg=BG_SURFACE,
        )
        self._lbl_history_count.pack(side="right")

        # Scrollable list area
        list_wrap = tk.Frame(outer, bg=BG_SURFACE)
        list_wrap.pack(fill="both", expand=True)

        canvas = tk.Canvas(list_wrap, bg=BG_SURFACE, highlightthickness=0, bd=0)
        scrollbar = tk.Scrollbar(list_wrap, orient="vertical", command=canvas.yview)
        list_frame = tk.Frame(canvas, bg=BG_SURFACE)

        list_frame.bind(
            "<Configure>",
            lambda _e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        win_id = canvas.create_window((0, 0), window=list_frame, anchor="nw")
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win_id, width=e.width))
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        self._history_canvas = canvas
        self._history_list_frame = list_frame
        return outer

    def refresh_history(self) -> None:
        """Reload recent scan entries matching the current search filter."""
        if self._history_list_frame is None or not self.is_open():
            return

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
                font=_ui_font(11),
                fg=TEXT_MUTED,
                bg=BG_SURFACE,
                pady=40,
            ).pack(fill="x")
            return

        for entry in entries:
            self._render_history_row(self._history_list_frame, entry)

    def _render_history_row(self, parent: tk.Frame, entry: HistoryEntry) -> None:
        border_col = ACCENT_EMERALD if entry.pinned else BORDER_SUBTLE
        wrap = tk.Frame(parent, bg=border_col, padx=1, pady=1)
        wrap.pack(fill="x", pady=(0, 8))

        row = tk.Frame(wrap, bg=BG_CARD, padx=12, pady=10)
        row.pack(fill="x")

        # Top line: icon + kind + title + pin badge + timestamp
        top = tk.Frame(row, bg=BG_CARD)
        top.pack(fill="x")

        icon = _KIND_ICONS.get(entry.kind, "◈")
        tk.Label(
            top,
            text=icon,
            font=_ui_font(12),
            fg=ACCENT_CYAN,
            bg=BG_CARD,
        ).pack(side="left", padx=(0, 8))

        title_text = (entry.title or entry.raw_text or "").replace("\n", " ")[:64]
        tk.Label(
            top,
            text=title_text,
            font=_ui_font(10, "bold"),
            fg=TEXT_PRIMARY,
            bg=BG_CARD,
            anchor="w",
        ).pack(side="left", fill="x", expand=True)

        if entry.pinned:
            tk.Label(
                top,
                text=f"📌 {t('history.pinned_badge', lang=self.lang)}",
                font=_ui_font(8, "bold"),
                fg=ACCENT_EMERALD,
                bg=BG_CARD,
            ).pack(side="right", padx=(8, 0))

        if entry.risk_level in ("caution", "danger"):
            r_col = ACCENT_DANGER if entry.risk_level == "danger" else ACCENT_AMBER
            tk.Label(
                top,
                text=f"⚠ {t(f'security.{entry.risk_level}', lang=self.lang)}",
                font=_ui_font(8, "bold"),
                fg=r_col,
                bg=BG_CARD,
            ).pack(side="right", padx=(8, 0))

        tk.Label(
            top,
            text=_format_timestamp(entry.timestamp_iso),
            font=_mono_font(8),
            fg=TEXT_MUTED,
            bg=BG_CARD,
        ).pack(side="right", padx=(8, 0))

        # Subtitle / raw snippet
        sub_text = (entry.subtitle or entry.raw_text or "").replace("\n", " ")[:110]
        if sub_text:
            tk.Label(
                row,
                text=sub_text,
                font=_ui_font(9),
                fg=TEXT_MUTED,
                bg=BG_CARD,
                anchor="w",
            ).pack(fill="x", padx=(26, 0), pady=(3, 6))

        # Action bar: Copy, Open, Pin, Delete
        actions = tk.Frame(row, bg=BG_CARD)
        actions.pack(fill="x", padx=(24, 0))

        self._make_row_btn(
            actions,
            t("history.btn_copy", lang=self.lang),
            lambda e=entry: self._handle_copy_text(e.raw_text),
            accent=True,
        )
        self._make_row_btn(
            actions,
            t("history.btn_open", lang=self.lang),
            lambda e=entry: self._handle_open_entry(e),
        )
        pin_key = "history.btn_unpin" if entry.pinned else "history.btn_pin"
        self._make_row_btn(
            actions,
            t(pin_key, lang=self.lang),
            lambda eid=entry.id: self._handle_toggle_pin(eid),
        )
        self._make_row_btn(
            actions,
            t("history.btn_delete", lang=self.lang),
            lambda eid=entry.id: self._handle_delete_entry(eid),
            danger=True,
        )

    def _make_row_btn(
        self,
        parent: tk.Frame,
        label: str,
        command: Callable[[], None],
        *,
        accent: bool = False,
        danger: bool = False,
    ) -> tk.Button:
        fg = ACCENT_EMERALD if accent else (ACCENT_DANGER if danger else TEXT_SECONDARY)
        btn = tk.Button(
            parent,
            text=label,
            font=_ui_font(8, "bold"),
            fg=fg,
            bg=BG_ELEVATED,
            activeforeground=TEXT_PRIMARY,
            activebackground=BG_HOVER,
            bd=0,
            padx=10,
            pady=4,
            cursor="hand2",
            command=command,
        )
        btn.pack(side="left", padx=(0, 6))
        return btn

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
    # Tab 3: Mobile Pairing (CompanionServer + Global HTTPS PWA + QR guides)
    # ------------------------------------------------------------------
    def _build_mobile_tab(self, parent: tk.Frame) -> tk.Frame:
        outer = tk.Frame(parent, bg=BG_SURFACE)

        canvas = tk.Canvas(outer, bg=BG_SURFACE, highlightthickness=0, bd=0)
        scrollbar = tk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        scroll_frame = tk.Frame(canvas, bg=BG_SURFACE, padx=22, pady=16)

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
        scrollbar.pack(side="right", fill="y")

        tk.Label(
            scroll_frame,
            text=t("mobile.title", lang=self.lang),
            font=_ui_font(13, "bold"),
            fg=TEXT_PRIMARY,
            bg=BG_SURFACE,
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            scroll_frame,
            text=t("mobile.subtitle", lang=self.lang),
            font=_ui_font(9),
            fg=TEXT_MUTED,
            bg=BG_SURFACE,
            anchor="w",
            wraplength=680,
            justify="left",
        ).pack(fill="x", pady=(4, 14))

        # Split layout: Left = QR code card + LAN/Global toggle, Right = LAN & Global URL cards + guides
        content = tk.Frame(scroll_frame, bg=BG_SURFACE)
        content.pack(fill="both", expand=True)

        left = tk.Frame(content, bg=BG_CARD, padx=14, pady=14)
        left.pack(side="left", fill="y", padx=(0, 14))

        mode_row = tk.Frame(left, bg=BG_CARD)
        mode_row.pack(fill="x", pady=(0, 10))
        self._btn_mode_lan = tk.Button(
            mode_row,
            text=t("mobile.mode_lan", lang=self.lang),
            font=_ui_font(8, "bold"),
            fg="#052E16",
            bg=ACCENT_EMERALD,
            activeforeground="#052E16",
            activebackground=ACCENT_EMERALD_HOVER,
            bd=0,
            padx=8,
            pady=5,
            cursor="hand2",
            command=lambda: self.set_mobile_qr_mode("lan"),
        )
        self._btn_mode_lan.pack(fill="x", pady=(0, 4))

        self._btn_mode_global = tk.Button(
            mode_row,
            text=t("mobile.mode_global", lang=self.lang),
            font=_ui_font(8, "bold"),
            fg=TEXT_SECONDARY,
            bg=BG_ELEVATED,
            activeforeground=TEXT_PRIMARY,
            activebackground=BG_HOVER,
            bd=0,
            padx=8,
            pady=5,
            cursor="hand2",
            command=lambda: self.set_mobile_qr_mode("global"),
        )
        self._btn_mode_global.pack(fill="x")

        self._lbl_qr_image = tk.Label(left, bg=BG_CARD)
        self._lbl_qr_image.pack(pady=(4, 8))

        self._lbl_qr_caption = tk.Label(
            left,
            text=t("mobile.scan_qr_hint", lang=self.lang),
            font=_ui_font(9),
            fg=TEXT_MUTED,
            bg=BG_CARD,
            wraplength=216,
            justify="center",
        )
        self._lbl_qr_caption.pack()

        right = tk.Frame(content, bg=BG_SURFACE)
        right.pack(side="left", fill="both", expand=True)

        # Card A: Global HTTPS PWA (4G/5G without PC LAN)
        global_card = self._make_card(right, f"🌐  {t('mobile.global_url', lang=self.lang)}")
        self._lbl_global_url = tk.Label(
            global_card,
            text=self._global_pwa_url,
            font=_mono_font(10),
            fg=ACCENT_EMERALD,
            bg=BG_ELEVATED,
            anchor="w",
            padx=10,
            pady=7,
        )
        self._lbl_global_url.pack(fill="x", pady=(0, 6))
        tk.Label(
            global_card,
            text=t("mobile.global_hint", lang=self.lang),
            font=_ui_font(8),
            fg=TEXT_MUTED,
            bg=BG_CARD,
            wraplength=400,
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(0, 8))
        global_btns = tk.Frame(global_card, bg=BG_CARD)
        global_btns.pack(fill="x")
        tk.Button(
            global_btns,
            text="QR",
            font=_ui_font(9, "bold"),
            fg="#052E16",
            bg=ACCENT_EMERALD,
            activeforeground="#052E16",
            activebackground=ACCENT_EMERALD_HOVER,
            bd=0,
            padx=14,
            pady=5,
            cursor="hand2",
            command=lambda: self.set_mobile_qr_mode("global"),
        ).pack(side="left", padx=(0, 8))
        tk.Button(
            global_btns,
            text=t("mobile.copy_url", lang=self.lang),
            font=_ui_font(9, "bold"),
            fg=TEXT_PRIMARY,
            bg=BG_ELEVATED,
            activeforeground=TEXT_PRIMARY,
            activebackground=BG_HOVER,
            bd=0,
            padx=14,
            pady=5,
            cursor="hand2",
            command=lambda: self._handle_copy_text(self._global_pwa_url),
        ).pack(side="left")

        # Card B: Local LAN Companion Server & URL
        srv_card = self._make_card(right, t("mobile.lan_url", lang=self.lang))
        self._lbl_mobile_status = tk.Label(
            srv_card,
            text=f"● {t('mobile.server_stopped', lang=self.lang)}",
            font=_ui_font(9, "bold"),
            fg=TEXT_MUTED,
            bg=BG_CARD,
            anchor="w",
        )
        self._lbl_mobile_status.pack(fill="x", pady=(0, 6))

        self._lbl_mobile_url = tk.Label(
            srv_card,
            text="—",
            font=_mono_font(10),
            fg=ACCENT_CYAN,
            bg=BG_ELEVATED,
            anchor="w",
            padx=10,
            pady=7,
        )
        self._lbl_mobile_url.pack(fill="x", pady=(0, 8))

        btn_row = tk.Frame(srv_card, bg=BG_CARD)
        btn_row.pack(fill="x")
        self._btn_server_toggle = tk.Button(
            btn_row,
            text=t("mobile.start_server", lang=self.lang),
            font=_ui_font(9, "bold"),
            fg="#052E16",
            bg=ACCENT_EMERALD,
            activeforeground="#052E16",
            activebackground=ACCENT_EMERALD_HOVER,
            bd=0,
            padx=12,
            pady=5,
            cursor="hand2",
            command=self._toggle_companion_server,
        )
        self._btn_server_toggle.pack(side="left", padx=(0, 8))

        tk.Button(
            btn_row,
            text=t("mobile.copy_url", lang=self.lang),
            font=_ui_font(9, "bold"),
            fg=TEXT_PRIMARY,
            bg=BG_ELEVATED,
            activeforeground=TEXT_PRIMARY,
            activebackground=BG_HOVER,
            bd=0,
            padx=12,
            pady=5,
            cursor="hand2",
            command=self._copy_pairing_url,
        ).pack(side="left")

        # iOS Back-Tap / Action Button quick guide
        ios_card = self._make_card(right, f"🍎  {t('mobile.ios_title', lang=self.lang)}")
        tk.Label(
            ios_card,
            text=t("mobile.ios_steps", lang=self.lang),
            font=_ui_font(9),
            fg=TEXT_SECONDARY,
            bg=BG_CARD,
            wraplength=400,
            justify="left",
            anchor="w",
        ).pack(fill="x")

        # Android Quick Settings Tile / Share Sheet quick guide
        android_card = self._make_card(right, f"🤖  {t('mobile.android_title', lang=self.lang)}")
        tk.Label(
            android_card,
            text=t("mobile.android_steps", lang=self.lang),
            font=_ui_font(9),
            fg=TEXT_SECONDARY,
            bg=BG_CARD,
            wraplength=400,
            justify="left",
            anchor="w",
        ).pack(fill="x")

        tk.Label(
            scroll_frame,
            text=f"🛡  {t('mobile.offline_note', lang=self.lang)}",
            font=_ui_font(8),
            fg=TEXT_MUTED,
            bg=BG_SURFACE,
            anchor="w",
        ).pack(fill="x", pady=(8, 0))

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
        running = self._companion is not None and self._companion.is_running()
        lan_url = ""
        if running and self._companion is not None:
            lan_url = self._companion.get_pairing_url()
            self._lbl_mobile_status.configure(
                text=f"● {t('mobile.server_running', lang=self.lang)}",
                fg=ACCENT_EMERALD,
            )
            if self._lbl_mobile_url is not None:
                self._lbl_mobile_url.configure(text=lan_url)
            if self._btn_server_toggle is not None:
                self._btn_server_toggle.configure(
                    text=t("mobile.stop_server", lang=self.lang),
                    fg=TEXT_PRIMARY,
                    bg=BG_ELEVATED,
                )
        else:
            self._lbl_mobile_status.configure(
                text=f"○ {t('mobile.server_stopped', lang=self.lang)}",
                fg=TEXT_MUTED,
            )
            if self._lbl_mobile_url is not None:
                self._lbl_mobile_url.configure(text="—")
            if self._btn_server_toggle is not None:
                self._btn_server_toggle.configure(
                    text=t("mobile.start_server", lang=self.lang),
                    fg="#052E16",
                    bg=ACCENT_EMERALD,
                )

        # Highlight active QR toggle button
        is_global = self._mobile_qr_mode == "global"
        if self._btn_mode_lan is not None and self._btn_mode_global is not None:
            if is_global:
                self._btn_mode_global.configure(fg="#052E16", bg=ACCENT_EMERALD)
                self._btn_mode_lan.configure(fg=TEXT_SECONDARY, bg=BG_ELEVATED)
            else:
                self._btn_mode_lan.configure(fg="#052E16", bg=ACCENT_EMERALD)
                self._btn_mode_global.configure(fg=TEXT_SECONDARY, bg=BG_ELEVATED)

        if is_global:
            qr_url = self._global_pwa_url
            self._current_pairing_url = self._global_pwa_url
            caption = f"{t('mobile.mode_global', lang=self.lang)}\n{self._global_pwa_url}"
        else:
            self._current_pairing_url = lan_url
            qr_url = lan_url or self._global_pwa_url
            caption = (
                f"{t('mobile.mode_lan', lang=self.lang)}\n{lan_url}"
                if lan_url
                else f"{t('mobile.mode_global', lang=self.lang)}\n{self._global_pwa_url}"
            )

        if self._lbl_qr_caption is not None:
            self._lbl_qr_caption.configure(text=caption)

        if qr_url:
            try:
                qr_pil = render_pairing_qr_image(qr_url, target_size=216)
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
