"""System tray icon rendering and pystray controller for ScreenQR."""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable

from PIL import Image, ImageDraw

from screenqr import __app_name__
from screenqr.contracts import UpdateInfo

logger = logging.getLogger(__name__)

# Pure dark-glass palette matching desktop UI contract
_BG_DARK = (11, 15, 23, 255)          # #0B0F17
_BORDER_SLATE = (30, 41, 59, 255)     # #1E293B
_EMERALD = (16, 185, 129, 255)        # #10B981
_EMERALD_GLOW = (52, 211, 153, 255)   # #34D399
_CYAN = (34, 211, 238, 255)           # #22D3EE
_AMBER = (245, 158, 11, 255)          # #F59E0B
_DANGER = (239, 68, 68, 255)          # #EF4444
_SLATE_MUTED = (100, 116, 139, 255)   # #64748B
_WHITE_SOFT = (248, 250, 252, 255)    # #F8FAFC


def _tr(key: str, lang: str, fallback_ru: str, fallback_en: str, **kwargs: Any) -> str:
    """Resolve localized label via screenqr.core.i18n with resilient fallback."""
    try:
        from screenqr.core.i18n import t

        val = t(key, lang=lang, **kwargs)
        if val and val != key:
            return val
    except Exception:
        pass
    template = fallback_ru if lang == "ru" else fallback_en
    try:
        return template.format(**kwargs)
    except Exception:
        return template


def create_tray_icon_image(size: int = 64, state: str = "idle") -> Image.Image:
    """Generate a crisp vector-drawn emerald/slate QR tray icon using PIL.

    Args:
        size: Output square icon dimensions in pixels (default 64).
        state: Visual status badge ("idle", "scanning", "paused", "error").

    Returns:
        RGBA PIL.Image.Image of shape `(size, size)`.
    """
    out_size = max(16, int(size))
    scale = 4
    canvas_size = out_size * scale
    img = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    state_norm = (state or "idle").strip().lower()
    if state_norm in ("scanning", "active", "radar"):
        primary = _EMERALD_GLOW
        accent = _CYAN
        border = _EMERALD
    elif state_norm == "paused":
        primary = _SLATE_MUTED
        accent = _AMBER
        border = _BORDER_SLATE
    elif state_norm == "error":
        primary = _DANGER
        accent = _AMBER
        border = _DANGER
    else:
        primary = _EMERALD
        accent = _CYAN
        border = _BORDER_SLATE

    pad = max(2, int(canvas_size * 0.04))
    radius = max(4, int(canvas_size * 0.22))
    stroke = max(2, int(canvas_size * 0.032))

    # Rounded dark-glass tile background
    draw.rounded_rectangle(
        [pad, pad, canvas_size - pad, canvas_size - pad],
        radius=radius,
        fill=_BG_DARK,
        outline=border,
        width=stroke,
    )

    # Inner QR grid coordinate system (9x9 virtual modules inside safe margin)
    margin = int(canvas_size * 0.17)
    inner = canvas_size - 2 * margin
    unit = inner / 9.0

    def _rect(col: float, row: float, w_units: float, h_units: float) -> list[int]:
        x0 = int(round(margin + col * unit))
        y0 = int(round(margin + row * unit))
        x1 = int(round(margin + (col + w_units) * unit))
        y1 = int(round(margin + (row + h_units) * unit))
        return [x0, y0, x1, y1]

    def _draw_finder(col: float, row: float, color: tuple[int, int, int, int]) -> None:
        r_outer = max(2, int(unit * 0.45))
        r_inner = max(1, int(unit * 0.25))
        draw.rounded_rectangle(_rect(col, row, 3.2, 3.2), radius=r_outer, fill=color)
        draw.rounded_rectangle(_rect(col + 0.65, row + 0.65, 1.9, 1.9), radius=r_inner, fill=_BG_DARK)
        draw.rounded_rectangle(_rect(col + 1.15, row + 1.15, 0.9, 0.9), radius=max(1, r_inner // 2), fill=color)

    # Three iconic QR finder squares
    _draw_finder(0.0, 0.0, primary)
    _draw_finder(5.8, 0.0, primary)
    _draw_finder(0.0, 5.8, primary)

    # Crisp data modules in bottom-right quadrant + center bridge
    module_r = max(1, int(unit * 0.25))
    data_cells = [
        (4.1, 4.1, 1.0, 1.0, accent),
        (5.8, 5.8, 1.1, 1.1, primary),
        (7.7, 5.8, 1.2, 1.1, accent),
        (5.8, 7.7, 1.1, 1.2, accent),
        (7.6, 7.6, 1.3, 1.3, primary),
        (4.1, 1.2, 0.9, 0.9, accent),
        (1.2, 4.1, 0.9, 0.9, accent),
    ]
    for col, row, w_u, h_u, color in data_cells:
        draw.rounded_rectangle(_rect(col, row, w_u, h_u), radius=module_r, fill=color)

    # State-specific visual cue
    if state_norm in ("scanning", "active", "radar"):
        mid_y = canvas_size // 2
        beam_h = max(3, int(canvas_size * 0.055))
        draw.rounded_rectangle(
            [pad + stroke * 2, mid_y - beam_h, canvas_size - pad - stroke * 2, mid_y + beam_h],
            radius=beam_h,
            fill=(34, 211, 238, 220),
        )
    elif state_norm in ("paused", "error"):
        badge_d = int(canvas_size * 0.34)
        bx0 = canvas_size - pad - badge_d
        by0 = canvas_size - pad - badge_d
        bx1 = canvas_size - pad
        by1 = canvas_size - pad
        badge_color = _AMBER if state_norm == "paused" else _DANGER
        draw.ellipse([bx0, by0, bx1, by1], fill=badge_color, outline=_BG_DARK, width=max(2, stroke))
        if state_norm == "paused":
            bar_w = max(2, int(badge_d * 0.16))
            bar_h = int(badge_d * 0.44)
            cx = (bx0 + bx1) // 2
            cy = (by0 + by1) // 2
            gap = max(2, int(badge_d * 0.12))
            draw.rectangle([cx - gap - bar_w, cy - bar_h // 2, cx - gap, cy + bar_h // 2], fill=_BG_DARK)
            draw.rectangle([cx + gap, cy - bar_h // 2, cx + gap + bar_w, cy + bar_h // 2], fill=_BG_DARK)
        else:
            cx = (bx0 + bx1) // 2
            cy = (by0 + by1) // 2
            ex_w = max(2, int(badge_d * 0.14))
            draw.rectangle([cx - ex_w // 2, by0 + int(badge_d * 0.22), cx + ex_w // 2, cy + int(badge_d * 0.08)], fill=_WHITE_SOFT)
            draw.ellipse([cx - ex_w, cy + int(badge_d * 0.16), cx + ex_w, cy + int(badge_d * 0.32)], fill=_WHITE_SOFT)

    return img.resize((out_size, out_size), Image.Resampling.LANCZOS)


class TrayController:
    """Cross-platform pystray wrapper running on a background daemon thread."""

    def __init__(
        self,
        *,
        lang: str = "ru",
        on_scan_now: Callable[[], None] | None = None,
        on_snip: Callable[[], None] | None = None,
        on_open_settings: Callable[[], None] | None = None,
        on_pair_phone: Callable[[], None] | None = None,
        on_toggle_autostart: Callable[[bool], Any] | None = None,
        on_toggle_pause: Callable[[bool], None] | None = None,
        on_exit: Callable[[], None] | None = None,
        on_check_updates: Callable[[], None] | None = None,
        on_show_test_qr: Callable[[], None] | None = None,
        on_install_update: Callable[[UpdateInfo], None] | None = None,
        get_autostart_enabled: Callable[[], bool] | None = None,
        get_paused: Callable[[], bool] | None = None,
        hotkey_scan_label: str = "Ctrl+Shift+Q",
        hotkey_snip_label: str = "Ctrl+Shift+A",
    ) -> None:
        self._lang = lang
        self._on_scan_now = on_scan_now
        self._on_snip = on_snip
        self._on_open_settings = on_open_settings
        self._on_pair_phone = on_pair_phone
        self._on_toggle_autostart = on_toggle_autostart
        self._on_toggle_pause = on_toggle_pause
        self._on_exit = on_exit
        self._on_check_updates = on_check_updates
        self._on_show_test_qr = on_show_test_qr
        self._on_install_update = on_install_update
        self._get_autostart_enabled = get_autostart_enabled or (lambda: False)
        self._get_paused = get_paused or (lambda: False)
        self._hotkey_scan_label = hotkey_scan_label
        self._hotkey_snip_label = hotkey_snip_label

        self._lock = threading.Lock()
        self._state = "idle"
        self._available_update: UpdateInfo | None = None
        self._icon: Any = None
        self._thread: threading.Thread | None = None
        self._running = False

    def _build_tooltip(self, state: str | None = None) -> str:
        st = state or self._state
        if st == "paused":
            return _tr("tray.tooltip_paused", self._lang, f"{__app_name__} — на паузе", f"{__app_name__} — Paused")
        if st == "scanning":
            suffix = _tr("radar.scanning", self._lang, "Сканирую экран...", "Scanning screen...")
            return f"{__app_name__} — {suffix}"
        return _tr(
            "tray.tooltip",
            self._lang,
            f"{__app_name__} — сканер QR с экрана ({{hotkey}})",
            f"{__app_name__} — On-Screen QR Scanner ({{hotkey}})",
            hotkey=self._hotkey_scan_label,
        )

    def _safe_invoke(self, callback: Callable[..., Any] | None, *args: Any) -> None:
        if callback is None:
            return
        try:
            callback(*args)
        except Exception:
            logger.exception("Tray menu callback failed")

    def _handle_autostart_click(self, _icon: Any, _item: Any) -> None:
        current = bool(self._get_autostart_enabled())
        self._safe_invoke(self._on_toggle_autostart, not current)
        self.update_menu()

    def _handle_pause_click(self, _icon: Any, _item: Any) -> None:
        current = bool(self._get_paused())
        next_paused = not current
        self._safe_invoke(self._on_toggle_pause, next_paused)
        self.set_state("paused" if next_paused else "idle")
        self.update_menu()

    def _handle_exit_click(self, _icon: Any, _item: Any) -> None:
        self._safe_invoke(self._on_exit)

    def _handle_update_click(self, _icon: Any, _item: Any) -> None:
        with self._lock:
            avail = self._available_update
        if avail is not None and avail.update_available and self._on_install_update is not None:
            self._safe_invoke(self._on_install_update, avail)
        else:
            self._safe_invoke(self._on_check_updates)

    def _build_menu(self) -> Any:
        import pystray

        item = pystray.MenuItem
        sep = pystray.Menu.SEPARATOR

        scan_base = _tr(
            "tray.scan_now",
            self._lang,
            "Сканировать экран сейчас",
            "Scan Screen Now",
        )
        scan_label = f"{scan_base} ({self._hotkey_scan_label})" if self._hotkey_scan_label else scan_base
        snip_base = _tr(
            "tray.snip_region",
            self._lang,
            "Выделить область экрана",
            "Snip Screen Region",
        )
        snip_label = f"{snip_base} ({self._hotkey_snip_label})" if self._hotkey_snip_label else snip_base
        test_qr_label = _tr(
            "tray.test_qr",
            self._lang,
            "Показать тестовый QR",
            "Show Test QR",
        )
        settings_label = _tr(
            "tray.history_settings",
            self._lang,
            "История и настройки",
            "History & Settings",
        )
        pair_label = _tr(
            "tray.pair_phone",
            self._lang,
            "Подключить телефон (QR)",
            "Pair Phone (QR)",
        )
        with self._lock:
            avail = self._available_update
        if avail is not None and avail.update_available:
            clean_ver = (avail.latest_version or "").lstrip("vV")
            update_label = _tr(
                "tray.update_available",
                self._lang,
                "⬇ Обновить до v{version}",
                "⬇ Update to v{version}",
                version=clean_ver,
            )
        else:
            update_label = _tr(
                "tray.check_updates",
                self._lang,
                "Проверить обновления",
                "Check for Updates",
            )
        autostart_label = _tr(
            "tray.autostart",
            self._lang,
            "Автозапуск с системой",
            "Start on Boot",
        )

        def _pause_text(_menu_item: Any) -> str:
            if self._get_paused():
                return _tr("tray.resume", self._lang, "Возобновить хоткеи", "Resume Hotkeys")
            return _tr("tray.pause", self._lang, "Пауза хоткеев", "Pause Hotkeys")

        exit_label = _tr("tray.exit", self._lang, "Выход", "Exit")

        return pystray.Menu(
            item(scan_label, lambda _i, _m: self._safe_invoke(self._on_scan_now), default=True),
            item(snip_label, lambda _i, _m: self._safe_invoke(self._on_snip)),
            item(test_qr_label, lambda _i, _m: self._safe_invoke(self._on_show_test_qr)),
            sep,
            item(settings_label, lambda _i, _m: self._safe_invoke(self._on_open_settings)),
            item(pair_label, lambda _i, _m: self._safe_invoke(self._on_pair_phone)),
            item(update_label, self._handle_update_click),
            sep,
            item(
                autostart_label,
                self._handle_autostart_click,
                checked=lambda _m: bool(self._get_autostart_enabled()),
            ),
            item(
                _pause_text,
                self._handle_pause_click,
                checked=lambda _m: bool(self._get_paused()),
            ),
            sep,
            item(exit_label, self._handle_exit_click),
        )

    def start(self) -> bool:
        """Start the system tray icon inside a background daemon thread."""
        with self._lock:
            if self._running:
                return True

        try:
            import pystray
        except Exception as exc:
            logger.warning("pystray unavailable; tray icon disabled: %s", exc)
            return False

        try:
            icon = pystray.Icon(
                name="screenqr",
                icon=create_tray_icon_image(size=64, state=self._state),
                title=self._build_tooltip(),
                menu=self._build_menu(),
            )
        except Exception as exc:
            logger.warning("Failed to initialize pystray.Icon: %s", exc)
            return False

        def _runner() -> None:
            try:
                icon.run()
            except Exception:
                logger.debug("pystray run loop terminated", exc_info=True)
            finally:
                with self._lock:
                    self._running = False

        thread = threading.Thread(target=_runner, name="ScreenQR-Tray", daemon=True)
        with self._lock:
            self._icon = icon
            self._thread = thread
            self._running = True
        thread.start()
        return True

    def stop(self) -> None:
        """Stop and remove the tray icon cleanly."""
        with self._lock:
            icon = self._icon
            thread = self._thread
            self._icon = None
            self._thread = None
            self._running = False

        if icon is not None:
            try:
                icon.visible = False
            except Exception:
                pass
            try:
                icon.stop()
            except Exception:
                logger.debug("Tray icon stop ignored", exc_info=True)

        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)

    def is_running(self) -> bool:
        with self._lock:
            return self._running

    @property
    def available_update(self) -> UpdateInfo | None:
        with self._lock:
            return self._available_update

    def set_update_available(self, info: UpdateInfo | None) -> None:
        """Store detected update info and refresh the tray menu item label."""
        with self._lock:
            self._available_update = (
                info if (info is not None and bool(info.update_available)) else None
            )
        self.update_menu()

    def set_state(self, state: str, tooltip: str | None = None) -> None:
        """Update tray icon appearance (`idle`, `scanning`, `paused`, `error`)."""
        with self._lock:
            self._state = state
            icon = self._icon
        if icon is None:
            return
        try:
            icon.icon = create_tray_icon_image(size=64, state=state)
            icon.title = tooltip or self._build_tooltip(state)
        except Exception:
            logger.debug("Failed to update tray state", exc_info=True)

    def update_menu(
        self,
        *,
        lang: str | None = None,
        hotkey_scan_label: str | None = None,
        hotkey_snip_label: str | None = None,
    ) -> None:
        """Rebuild tray menu after config, language, or state changes."""
        with self._lock:
            if lang is not None:
                self._lang = lang
            if hotkey_scan_label is not None:
                self._hotkey_scan_label = hotkey_scan_label
            if hotkey_snip_label is not None:
                self._hotkey_snip_label = hotkey_snip_label
            icon = self._icon
        if icon is None:
            return
        try:
            icon.menu = self._build_menu()
            icon.title = self._build_tooltip()
            icon.update_menu()
        except Exception:
            logger.debug("Failed to refresh tray menu", exc_info=True)

    def notify(self, title: str, message: str) -> None:
        """Show a non-blocking OS tray notification when supported."""
        with self._lock:
            icon = self._icon
        if icon is None:
            return
        try:
            icon.notify(message, title)
        except Exception:
            logger.debug("Tray notification unsupported on this backend", exc_info=True)
