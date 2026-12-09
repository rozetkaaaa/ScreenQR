"""System tray icon rendering and pystray controller for ScreenQR."""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable

from PIL import Image, ImageDraw

from screenqr import __app_name__
from screenqr.contracts import UpdateInfo

logger = logging.getLogger(__name__)

# Quiet Glass obsidian monochrome palette (design/tokens.json v1.2.0)
_BG_OBSIDIAN = (19, 21, 26, 255)        # #13151A rounded obsidian tile
_RIM_SUBTLE = (45, 51, 64, 255)         # #2D3340 subtle rim
_RIM_ERROR = (84, 33, 39, 255)          # #542127 error rim
_QR_WHITE = (243, 244, 246, 255)        # #F3F4F6 crisp pure white finders
_QR_MUTED = (156, 163, 175, 255)        # #9CA3AF muted modules / paused finders
_QR_DIM = (107, 114, 128, 255)          # #6B7280 subtle paused modules
_DOT_EMERALD = (52, 211, 153, 255)      # #34D399 single active dot
_DOT_AMBER = (251, 191, 36, 255)        # #FBBF24 paused dot
_DOT_CRIMSON = (248, 113, 113, 255)     # #F87171 error dot
_SCAN_CYAN = (34, 211, 238, 235)        # #22D3EE active scan bar
_SCAN_CYAN_GLOW = (34, 211, 238, 72)    # soft cyan beam halo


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
    """Generate a Quiet Glass monochrome obsidian QR tray icon using PIL.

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
    is_scanning = state_norm in ("scanning", "active", "radar")
    is_paused = state_norm == "paused"
    is_error = state_norm == "error"

    if is_paused:
        finder_color = _QR_MUTED
        module_color = _QR_DIM
        rim_color = _RIM_SUBTLE
        dot_color = _DOT_AMBER
    elif is_error:
        finder_color = _QR_WHITE
        module_color = _QR_MUTED
        rim_color = _RIM_ERROR
        dot_color = _DOT_CRIMSON
    else:
        finder_color = _QR_WHITE
        module_color = _QR_MUTED
        rim_color = _RIM_SUBTLE
        dot_color = _DOT_EMERALD

    pad = max(2, int(round(canvas_size * 0.045)))
    radius = max(4, int(round(canvas_size * 0.24)))
    stroke = max(2, int(round(canvas_size * 0.032)))

    # Rounded Quiet Glass obsidian tile with subtle rim
    draw.rounded_rectangle(
        [pad, pad, canvas_size - pad, canvas_size - pad],
        radius=radius,
        fill=_BG_OBSIDIAN,
        outline=rim_color,
        width=stroke,
    )

    # Inner QR grid coordinate system (9x9 virtual modules inside generous quiet margin)
    margin = int(round(canvas_size * 0.195))
    inner = canvas_size - 2 * margin
    unit = inner / 9.0

    def _rect(col: float, row: float, w_units: float, h_units: float) -> list[int]:
        x0 = int(round(margin + col * unit))
        y0 = int(round(margin + row * unit))
        x1 = int(round(margin + (col + w_units) * unit))
        y1 = int(round(margin + (row + h_units) * unit))
        return [x0, y0, x1, y1]

    def _draw_finder(col: float, row: float, color: tuple[int, int, int, int]) -> None:
        r_outer = max(2, int(round(unit * 0.44)))
        r_inner = max(1, int(round(unit * 0.24)))
        draw.rounded_rectangle(_rect(col, row, 3.35, 3.35), radius=r_outer, fill=color)
        draw.rounded_rectangle(_rect(col + 0.68, row + 0.68, 1.99, 1.99), radius=r_inner, fill=_BG_OBSIDIAN)
        draw.rounded_rectangle(
            _rect(col + 1.22, row + 1.22, 0.91, 0.91),
            radius=max(1, r_inner // 2),
            fill=color,
        )

    # Three crisp monochrome QR finder squares
    _draw_finder(0.0, 0.0, finder_color)
    _draw_finder(5.65, 0.0, finder_color)
    _draw_finder(0.0, 5.65, finder_color)

    # Minimal architectural monochrome data modules (zero visual noise, zero overlap)
    module_r = max(1, int(round(unit * 0.24)))
    data_cells = [
        (4.08, 4.08, 0.86, 0.86, module_color),
        (5.65, 5.65, 1.12, 1.12, finder_color),
    ]
    for col, row, w_u, h_u, color in data_cells:
        draw.rounded_rectangle(_rect(col, row, w_u, h_u), radius=module_r, fill=color)

    # Single tiny semantic status dot in bottom-right corner cell
    dot_cx = margin + 7.98 * unit
    dot_cy = margin + 7.98 * unit
    dot_r = max(3.0, unit * 1.02)
    draw.ellipse(
        [
            int(round(dot_cx - dot_r)),
            int(round(dot_cy - dot_r)),
            int(round(dot_cx + dot_r)),
            int(round(dot_cy + dot_r)),
        ],
        fill=dot_color,
    )

    # Active scanning state: crisp horizontal cyan laser bar across center
    if is_scanning:
        mid_y = canvas_size // 2
        glow_h = max(4, int(round(canvas_size * 0.050)))
        beam_h = max(2, int(round(canvas_size * 0.024)))
        x0 = pad + stroke * 2
        x1 = canvas_size - pad - stroke * 2
        overlay = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
        ov_draw = ImageDraw.Draw(overlay)
        ov_draw.rounded_rectangle(
            [x0, mid_y - glow_h, x1, mid_y + glow_h],
            radius=glow_h,
            fill=_SCAN_CYAN_GLOW,
        )
        ov_draw.rounded_rectangle(
            [x0, mid_y - beam_h, x1, mid_y + beam_h],
            radius=beam_h,
            fill=_SCAN_CYAN,
        )
        img = Image.alpha_composite(img, overlay)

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
