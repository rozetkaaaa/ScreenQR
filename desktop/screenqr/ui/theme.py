"""ScreenQR Quiet Glass — Cross-OS Minimalist UI Theme & Native Chrome Toolkit.

Provides canonical Dark/Light color tokens aligned with ``design/tokens.json``,
platform-aware typography resolution, Windows 10/11 native DWM chrome
(immersive dark titlebar, crisp rounded corners, hairline border, matching
caption color), and minimalist canvas-drawn custom Tkinter widgets
(``PillButton``, ``SegmentedTabs``, ``MinimalToggle``).
"""

from __future__ import annotations

import ctypes
import logging
import math
import sys
import tkinter as tk
from tkinter import font as tkfont
from typing import Any, Callable, Mapping

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Canonical Quiet Glass Tokens (exact mirror of design/tokens.json v1.2.0)
# ---------------------------------------------------------------------------

THEME_DARK: dict[str, str] = {
    "bg_canvas": "#0C0D10",
    "bg_surface": "#13151A",
    "bg_elevated": "#1A1D24",
    "bg_hover": "#22262F",
    "bg_active": "#2A2F3A",
    "border_subtle": "#242832",
    "border_strong": "#343A46",
    "text_primary": "#F3F4F6",
    "text_secondary": "#9CA3AF",
    "text_muted": "#6B7280",
    "cta_bg": "#F3F4F6",
    "cta_bg_hover": "#FFFFFF",
    "cta_text": "#0C0D10",
    "accent_success": "#34D399",
    "accent_success_soft": "#102820",
    "accent_caution": "#FBBF24",
    "accent_caution_soft": "#241D0F",
    "accent_caution_border": "#4A3916",
    "accent_danger": "#F87171",
    "accent_danger_soft": "#271316",
    "accent_danger_border": "#542127",
    "laser_primary": "#34D399",
    "laser_secondary": "#9CA3AF",
    "scrim": "#050608",
}

THEME_LIGHT: dict[str, str] = {
    "bg_canvas": "#F7F8FA",
    "bg_surface": "#FFFFFF",
    "bg_elevated": "#F1F3F6",
    "bg_hover": "#E8EBF0",
    "bg_active": "#DDE1E8",
    "border_subtle": "#E4E7EC",
    "border_strong": "#CFD5DF",
    "text_primary": "#111318",
    "text_secondary": "#4B5563",
    "text_muted": "#7C8594",
    "cta_bg": "#111318",
    "cta_bg_hover": "#232732",
    "cta_text": "#FFFFFF",
    "accent_success": "#059669",
    "accent_success_soft": "#ECFDF5",
    "accent_caution": "#D97706",
    "accent_caution_soft": "#FFFBEB",
    "accent_caution_border": "#FDE68A",
    "accent_danger": "#DC2626",
    "accent_danger_soft": "#FEF2F2",
    "accent_danger_border": "#FECACA",
    "laser_primary": "#10B981",
    "laser_secondary": "#6B7280",
    "scrim": "#0C0D10",
}

RADIUS: dict[str, int] = {
    "xs": 6,
    "sm": 8,
    "md": 12,
    "lg": 16,
    "pill": 999,
}

SPACING: dict[str, int] = {
    "xs": 4,
    "sm": 8,
    "md": 12,
    "lg": 16,
    "xl": 20,
    "2xl": 24,
}

LAYOUT: dict[str, int] = {
    "hud_width_px": 368,
    "hud_padding_px": 16,
    "toast_width_px": 300,
    "settings_min_width_px": 640,
    "settings_min_height_px": 560,
    "test_qr_min_width_px": 620,
    "test_qr_min_height_px": 430,
}

FONT_SCALE: dict[str, int] = {
    "hero": 14,
    "title": 12,
    "body": 10,
    "caption": 9,
    "micro": 8,
}

# Win32 DWM attribute constants
DWMWA_USE_IMMERSIVE_DARK_MODE_BEFORE_20H1 = 19
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWA_CAPTION_COLOR = 35
DWMWA_TEXT_COLOR = 36

DWMWCP_DEFAULT = 0
DWMWCP_DONOTROUND = 1
DWMWCP_ROUND = 2
DWMWCP_ROUNDSMALL = 3

DWMWA_COLOR_NONE = 0xFFFFFFFE
DWMWA_COLOR_DEFAULT = 0xFFFFFFFF

_GA_ROOT = 2
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOZORDER = 0x0004
_SWP_NOACTIVATE = 0x0010
_SWP_FRAMECHANGED = 0x0020

# Cached Tk font family index (lowercase -> canonical Tk family name)
_TK_FAMILIES_CACHE: dict[str, str] | None = None


# ---------------------------------------------------------------------------
# Theme & Color Utilities
# ---------------------------------------------------------------------------


def normalize_theme(theme: str | None) -> str:
    """Normalize theme identifier to ``'dark'`` or ``'light'``."""
    if isinstance(theme, str) and theme.strip().lower() == "light":
        return "light"
    return "dark"


def get_palette(theme: str = "dark") -> dict[str, str]:
    """Return a mutable copy of the Quiet Glass color palette for ``theme``."""
    if normalize_theme(theme) == "light":
        return dict(THEME_LIGHT)
    return dict(THEME_DARK)


def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    """Parse ``#RRGGBB`` (or ``#RGB``) hex color into ``(r, g, b)`` integers."""
    if not isinstance(hex_color, str):
        raise ValueError(f"Expected hex color string, got {type(hex_color).__name__}")
    raw = hex_color.strip().lstrip("#")
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    if len(raw) != 6:
        raise ValueError(f"Invalid hex color: {hex_color!r}")
    try:
        r = int(raw[0:2], 16)
        g = int(raw[2:4], 16)
        b = int(raw[4:6], 16)
    except ValueError as exc:
        raise ValueError(f"Invalid hex color: {hex_color!r}") from exc
    return (r, g, b)


def hex_to_colorref(hex_color: str) -> int:
    """Convert ``#RRGGBB`` hex color to Win32 ``COLORREF`` (``0x00BBGGRR``)."""
    r, g, b = hex_to_rgb(hex_color)
    return (b << 16) | (g << 8) | r


def blend_hex(color_a: str, color_b: str, t: float) -> str:
    """Linearly interpolate between two ``#RRGGBB`` colors with ``t`` in ``[0, 1]``."""
    ratio = max(0.0, min(1.0, float(t)))
    r1, g1, b1 = hex_to_rgb(color_a)
    r2, g2, b2 = hex_to_rgb(color_b)
    r = int(round(r1 + (r2 - r1) * ratio))
    g = int(round(g1 + (g2 - g1) * ratio))
    b = int(round(b1 + (b2 - b1) * ratio))
    return f"#{r:02X}{g:02X}{b:02X}"


# ---------------------------------------------------------------------------
# Cross-OS Typography Resolution
# ---------------------------------------------------------------------------


def reset_font_cache() -> None:
    """Clear the cached Tk installed-font table (primarily for tests)."""
    global _TK_FAMILIES_CACHE
    _TK_FAMILIES_CACHE = None


def _get_installed_tk_families() -> dict[str, str] | None:
    """Inspect installed Tk font families without spawning a stray Tk root."""
    global _TK_FAMILIES_CACHE
    if _TK_FAMILIES_CACHE is not None:
        return _TK_FAMILIES_CACHE

    default_root = getattr(tk, "_default_root", None)
    if default_root is None:
        return None
    try:
        names = tkfont.families(default_root)
    except Exception:
        return None
    if not names:
        return None

    mapping: dict[str, str] = {}
    for name in names:
        key = str(name).strip().lower()
        if key and key not in mapping:
            mapping[key] = str(name)
    _TK_FAMILIES_CACHE = mapping
    return _TK_FAMILIES_CACHE


def _pick_font_family(candidates: tuple[str, ...], families: Mapping[str, str] | None) -> str:
    if families:
        for candidate in candidates:
            hit = families.get(candidate.lower())
            if hit:
                return hit
    return candidates[0]


def ui_font(
    size: int | float,
    weight: str = "normal",
    mono: bool = False,
) -> tuple[str, int, str]:
    """Return a Tk-safe ``(family, size, style)`` font tuple for the active OS.

    Checks installed Tk font families when a Tk interpreter is active:
    - Windows: ``Segoe UI Variable Text`` -> ``Segoe UI`` (mono: ``Cascadia Mono`` -> ``Consolas``)
    - macOS: ``SF Pro Text`` -> ``Helvetica Neue`` (mono: ``SF Mono`` -> ``Menlo``)
    - Linux: ``Inter`` -> ``Ubuntu`` -> ``Cantarell`` -> ``DejaVu Sans``
      (mono: ``JetBrains Mono`` -> ``Cascadia Mono`` -> ``Ubuntu Mono`` -> ``DejaVu Sans Mono``)

    Gracefully maps ``"semibold"`` / ``"medium"`` weights to a genuine Windows
    Semibold face when installed, or Tk ``"bold"`` fallback, never raising TclError.
    """
    raw_size = float(size)
    if raw_size < 0:
        pt_size = int(round(raw_size))
    else:
        pt_size = max(6, int(round(raw_size)))

    families = _get_installed_tk_families()
    norm_weight = (weight or "normal").strip().lower()

    if mono:
        if sys.platform == "win32":
            candidates = ("Cascadia Mono", "Consolas", "JetBrains Mono", "Courier New")
        elif sys.platform == "darwin":
            candidates = ("SF Mono", "Menlo", "JetBrains Mono", "Monaco")
        else:
            candidates = (
                "JetBrains Mono",
                "Cascadia Mono",
                "Ubuntu Mono",
                "DejaVu Sans Mono",
                "monospace",
            )
        family = _pick_font_family(candidates, families)
    else:
        if sys.platform == "win32":
            candidates = ("Segoe UI Variable Text", "Segoe UI", "Inter", "Arial")
        elif sys.platform == "darwin":
            candidates = ("SF Pro Text", "Helvetica Neue", "Helvetica")
        else:
            candidates = ("Inter", "Ubuntu", "Cantarell", "DejaVu Sans", "Liberation Sans")
        family = _pick_font_family(candidates, families)

    if norm_weight in ("semibold", "demibold", "medium"):
        if not mono and sys.platform == "win32" and families:
            semi_candidate = f"{family} Semibold"
            semi_hit = families.get(semi_candidate.lower()) or families.get("segoe ui semibold")
            if semi_hit:
                return (semi_hit, pt_size, "normal")
        return (family, pt_size, "bold")

    if norm_weight in ("bold", "heavy", "black"):
        return (family, pt_size, "bold")
    if norm_weight == "italic":
        return (family, pt_size, "italic")
    if norm_weight in ("bold italic", "italic bold"):
        return (family, pt_size, "bold italic")
    if norm_weight == "underline":
        return (family, pt_size, "underline")
    return (family, pt_size, "normal")


# ---------------------------------------------------------------------------
# Native OS Window Chrome (Windows 10/11 DWM)
# ---------------------------------------------------------------------------


def _resolve_win32_hwnd(window: tk.Misc) -> int:
    """Resolve the real top-level Win32 HWND for a Tk/Toplevel window."""
    top = window.winfo_toplevel()
    top.update_idletasks()
    wid = int(top.winfo_id())
    if wid <= 0:
        return 0

    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetParent.restype = wintypes.HWND

    parent = int(user32.GetParent(wintypes.HWND(wid)) or 0)
    if parent:
        return parent

    try:
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        ancestor = int(user32.GetAncestor(wintypes.HWND(wid), _GA_ROOT) or 0)
        if ancestor:
            return ancestor
    except Exception:
        pass

    return wid


def _apply_dwm_attributes_win32(
    window: tk.Misc,
    theme: str,
    rounded: bool | str,
    border: bool | str,
    caption_color: str | None,
) -> bool:
    """Apply Windows 10/11 DWM attributes to ``window``; returns True if any succeeded."""
    from ctypes import wintypes

    hwnd = _resolve_win32_hwnd(window)
    if hwnd <= 0:
        return False

    palette = get_palette(theme)
    is_dark = 1 if normalize_theme(theme) == "dark" else 0

    dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
    dwm_set = dwmapi.DwmSetWindowAttribute
    try:
        dwm_set.argtypes = [
            wintypes.HWND,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        dwm_set.restype = ctypes.c_long
    except (AttributeError, TypeError):
        pass

    def _set_u32(attr: int, value: int) -> bool:
        buf = ctypes.c_uint32(value & 0xFFFFFFFF)
        hr = int(
            dwm_set(
                wintypes.HWND(hwnd),
                wintypes.DWORD(attr),
                ctypes.byref(buf),
                wintypes.DWORD(ctypes.sizeof(buf)),
            )
        )
        return hr == 0

    any_ok = False

    # 1. Immersive dark mode (Windows 10 20H1+ attr 20, fallback pre-20H1 attr 19)
    if _set_u32(DWMWA_USE_IMMERSIVE_DARK_MODE, is_dark):
        any_ok = True
    elif _set_u32(DWMWA_USE_IMMERSIVE_DARK_MODE_BEFORE_20H1, is_dark):
        any_ok = True

    # 2. Windows 11 crisp rounded corners (attr 33)
    if isinstance(rounded, str):
        r_mode = rounded.strip().lower()
        if r_mode == "small":
            corner_pref = DWMWCP_ROUNDSMALL
        elif r_mode in ("none", "off", "false", "square"):
            corner_pref = DWMWCP_DONOTROUND
        elif r_mode == "default":
            corner_pref = DWMWCP_DEFAULT
        else:
            corner_pref = DWMWCP_ROUND
    else:
        corner_pref = DWMWCP_ROUND if rounded else DWMWCP_DONOTROUND

    if _set_u32(DWMWA_WINDOW_CORNER_PREFERENCE, corner_pref):
        any_ok = True

    # 3. Windows 11 hairline 1px border color (attr 34)
    if border is False:
        border_ref = DWMWA_COLOR_NONE
    elif isinstance(border, str):
        border_ref = hex_to_colorref(border)
    else:
        border_ref = hex_to_colorref(palette["border_subtle"])
    if _set_u32(DWMWA_BORDER_COLOR, border_ref):
        any_ok = True

    # 4. Windows 11 seamless caption bar & title text color (attrs 35 & 36)
    cap_hex = caption_color if isinstance(caption_color, str) and caption_color.strip() else palette["bg_canvas"]
    if _set_u32(DWMWA_CAPTION_COLOR, hex_to_colorref(cap_hex)):
        any_ok = True
    if _set_u32(DWMWA_TEXT_COLOR, hex_to_colorref(palette["text_primary"])):
        any_ok = True

    # Nudge non-client frame repaint if window is already mapped (live Dark <-> Light switch)
    try:
        top = window.winfo_toplevel()
        if top.winfo_ismapped():
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.SetWindowPos.argtypes = [
                wintypes.HWND,
                wintypes.HWND,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                wintypes.UINT,
            ]
            user32.SetWindowPos.restype = wintypes.BOOL
            user32.SetWindowPos(
                wintypes.HWND(hwnd),
                wintypes.HWND(0),
                0,
                0,
                0,
                0,
                _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOZORDER | _SWP_NOACTIVATE | _SWP_FRAMECHANGED,
            )
    except Exception:
        pass

    return any_ok


def apply_native_window_chrome(
    window: tk.Misc,
    theme: str = "dark",
    *,
    rounded: bool | str = True,
    border: bool | str = True,
    caption_color: str | None = None,
) -> bool:
    """Apply native OS window chrome (Windows 10/11 DWM dark titlebar, corners, hairline border).

    Safe no-op returning ``False`` on non-Windows platforms, headless Tk,
    or destroyed/invalid windows — never raises.
    """
    if sys.platform != "win32" or window is None:
        return False

    norm_theme = normalize_theme(theme)
    try:
        top = window.winfo_toplevel()
        if not top.winfo_exists():
            return False

        # Remember settings so a deferred <Map> (e.g. withdraw -> deiconify / transient)
        # re-applies chrome onto the final mapped frame HWND seamlessly.
        setattr(top, "_screenqr_chrome_cfg", (norm_theme, rounded, border, caption_color))
        if not getattr(top, "_screenqr_chrome_map_bound", False):
            setattr(top, "_screenqr_chrome_map_bound", True)

            def _on_map(event: tk.Event[Any]) -> None:
                if event.widget is not top:
                    return
                cfg = getattr(top, "_screenqr_chrome_cfg", None)
                if cfg is None:
                    return
                try:
                    _apply_dwm_attributes_win32(top, *cfg)
                except Exception:
                    pass

            top.bind("<Map>", _on_map, add="+")

        return _apply_dwm_attributes_win32(top, norm_theme, rounded, border, caption_color)
    except Exception as exc:
        logger.debug("apply_native_window_chrome skipped: %s", exc)
        return False


# ---------------------------------------------------------------------------
# Canvas Rounded-Rectangle Geometry Helper
# ---------------------------------------------------------------------------


def _rounded_rect_points(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    radius: float,
    steps: int | None = None,
) -> list[float]:
    """Compute exact circular-arc polygon vertices for a rounded rectangle."""
    w = max(0.0, x2 - x1)
    h = max(0.0, y2 - y1)
    r = max(0.0, min(float(radius), w / 2.0, h / 2.0))
    if r <= 0.5:
        return [x1, y1, x2, y1, x2, y2, x1, y2]

    seg = steps if steps is not None else max(6, min(14, int(round(r * 1.35))))
    pts: list[float] = []

    # Corners clockwise in screen coordinates (+x right, +y down):
    # top-right, bottom-right, bottom-left, top-left
    corners = (
        (x2 - r, y1 + r, -math.pi / 2.0, 0.0),
        (x2 - r, y2 - r, 0.0, math.pi / 2.0),
        (x1 + r, y2 - r, math.pi / 2.0, math.pi),
        (x1 + r, y1 + r, math.pi, 1.5 * math.pi),
    )
    for cx, cy, start_a, end_a in corners:
        for i in range(seg + 1):
            angle = start_a + (end_a - start_a) * (i / seg)
            pts.append(cx + r * math.cos(angle))
            pts.append(cy + r * math.sin(angle))
    return pts


def draw_rounded_rect(
    canvas: tk.Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    radius: float,
    *,
    fill: str = "",
    outline: str = "",
    width: float = 1.0,
    tags: str | tuple[str, ...] = (),
) -> int:
    """Draw a crisp circular-corner rounded rectangle on ``canvas``."""
    stroke_w = float(width) if outline else 0.0
    if radius <= 0.5:
        return int(
            canvas.create_rectangle(
                x1,
                y1,
                x2,
                y2,
                fill=fill,
                outline=outline,
                width=stroke_w,
                tags=tags,
            )
        )
    pts = _rounded_rect_points(x1, y1, x2, y2, radius)
    return int(
        canvas.create_polygon(
            pts,
            fill=fill,
            outline=outline,
            width=stroke_w,
            smooth=False,
            joinstyle=tk.ROUND,
            tags=tags,
        )
    )


def _resolve_parent_bg(master: tk.Misc | None, fallback: str) -> str:
    """Read ``master``'s background color safely so canvas corners blend seamlessly."""
    if master is not None:
        try:
            bg = str(master.cget("bg"))
            if bg and bg.startswith("#"):
                return bg
        except Exception:
            pass
    return fallback


def _resolve_theme_bg(
    master: tk.Misc | None,
    old_palette: Mapping[str, str],
    new_palette: Mapping[str, str],
    fallback_key: str,
    explicit_bg: str | None,
) -> str:
    """Resolve canvas background on theme switch even if parent bg updates after child."""
    if explicit_bg is not None:
        return explicit_bg
    surface_keys = ("bg_canvas", "bg_surface", "bg_elevated", "bg_hover")
    parent_bg = _resolve_parent_bg(master, "")
    if parent_bg:
        low = parent_bg.lower()
        new_surface_values = {new_palette[k].lower() for k in surface_keys if k in new_palette}
        if low in new_surface_values:
            return parent_bg
        for key in surface_keys:
            if old_palette.get(key, "").lower() == low:
                return new_palette[key]
        return parent_bg
    return new_palette[fallback_key]


# ---------------------------------------------------------------------------
# Widget 1: PillButton
# ---------------------------------------------------------------------------

_VALID_VARIANTS = frozenset({"primary", "secondary", "subtle", "ghost", "danger", "caution"})


class PillButton(tk.Canvas):
    """Minimalist rounded pill button with hover state, variants, and optional keycap.

    Variants:
    - ``"primary"``: crisp inverted monochrome CTA (``#F3F4F6``/``#0C0D10`` dark,
      ``#111318``/``#FFFFFF`` light).
    - ``"secondary"`` / ``"subtle"``: quiet elevated surface with ``1px`` hairline border.
    - ``"ghost"``: borderless transparent action button with subtle hover fill.
    - ``"danger"``: soft-tinted crimson destructive/warning action button.
    - ``"caution"``: soft-tinted amber caution action button.
    """

    def __init__(
        self,
        master: tk.Misc,
        text: str,
        command: Callable[[], Any] | None = None,
        *,
        variant: str = "primary",
        keycap: str = "",
        theme: str = "dark",
        height: int = 34,
        radius: int = 8,
        font_size: int = 10,
        fill_x: bool = False,
        disabled: bool = False,
        bg: str | None = None,
        width: int | None = None,
        pad_x: int | None = None,
        weight: str | None = None,
    ) -> None:
        self._text = str(text)
        self._command = command
        self._variant = self._normalize_variant(variant)
        self._keycap = str(keycap or "")
        self._theme = normalize_theme(theme)
        self._palette = get_palette(self._theme)
        self._height = max(20, int(height))
        self._radius = max(0, int(radius))
        self._font_size = int(round(font_size))
        self._fill_x = bool(fill_x)
        self._disabled = bool(disabled)
        self._explicit_bg = bg
        self._explicit_width = int(width) if width is not None else None
        self._explicit_pad_x = int(pad_x) if pad_x is not None else None
        self._explicit_weight = weight

        self._hovered = False
        self._pressed = False
        self._hover_t = 0.0
        self._anim_after_id: str | None = None

        parent_bg = bg if bg is not None else _resolve_parent_bg(master, self._palette["bg_surface"])
        super().__init__(
            master,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            relief=tk.FLAT,
            takefocus=0,
            cursor="" if self._disabled else "hand2",
        )

        self._rebuild_fonts()
        self._sync_requested_size()

        self.bind("<Enter>", self._on_enter, add="+")
        self.bind("<Leave>", self._on_leave, add="+")
        self.bind("<ButtonPress-1>", self._on_press, add="+")
        self.bind("<ButtonRelease-1>", self._on_release, add="+")
        self.bind("<Return>", self._on_key_invoke, add="+")
        self.bind("<space>", self._on_key_invoke, add="+")
        self.bind("<Configure>", self._on_configure, add="+")
        self.bind("<Destroy>", self._on_destroy, add="+")

        self._redraw()

    # -- Properties --

    @property
    def text(self) -> str:
        return self._text

    @property
    def keycap(self) -> str:
        return self._keycap

    @property
    def variant(self) -> str:
        return self._variant

    @property
    def theme(self) -> str:
        return self._theme

    @property
    def disabled(self) -> bool:
        return self._disabled

    # -- Public API --

    def invoke(self) -> Any:
        """Programmatically activate the button if enabled."""
        if self._disabled or self._command is None:
            return None
        return self._command()

    def set_text(self, text: str) -> None:
        self._text = str(text)
        self._sync_requested_size()
        self._redraw()

    def set_keycap(self, keycap: str) -> None:
        self._keycap = str(keycap or "")
        self._sync_requested_size()
        self._redraw()

    def set_disabled(self, disabled: bool) -> None:
        self._disabled = bool(disabled)
        if self._disabled:
            self._hovered = False
            self._pressed = False
            self._hover_t = 0.0
            self._cancel_anim()
        try:
            self.configure(cursor="" if self._disabled else "hand2")
        except tk.TclError:
            pass
        self._redraw()

    def set_variant(self, variant: str) -> None:
        self._variant = self._normalize_variant(variant)
        self._rebuild_fonts()
        self._sync_requested_size()
        self._redraw()

    def set_theme(self, theme: str, *, bg: str | None = None) -> None:
        old_palette = self._palette
        self._theme = normalize_theme(theme)
        self._palette = get_palette(self._theme)
        if bg is not None:
            self._explicit_bg = bg
        canvas_bg = _resolve_theme_bg(
            self.master, old_palette, self._palette, "bg_surface", self._explicit_bg
        )
        try:
            self.configure(bg=canvas_bg)
        except tk.TclError:
            pass
        self._redraw()

    def set_command(self, command: Callable[[], Any] | None) -> None:
        self._command = command

    # -- Internal helpers --

    @staticmethod
    def _normalize_variant(variant: str) -> str:
        v = (variant or "primary").strip().lower()
        if v == "subtle":
            return "secondary"
        if v not in _VALID_VARIANTS:
            return "secondary"
        return v

    def _rebuild_fonts(self) -> None:
        if self._explicit_weight is not None:
            w = self._explicit_weight
        elif self._variant == "primary":
            w = "semibold"
        else:
            w = "normal"
        self._font_spec = ui_font(self._font_size, weight=w)
        self._keycap_font_spec = ui_font(max(7, self._font_size - 2), weight="normal", mono=True)
        try:
            self._tk_font = tkfont.Font(root=self, font=self._font_spec)
            self._tk_kc_font = tkfont.Font(root=self, font=self._keycap_font_spec)
        except Exception:
            self._tk_font = None
            self._tk_kc_font = None

    def _pad_x(self) -> int:
        if self._explicit_pad_x is not None:
            return self._explicit_pad_x
        return 8 if self._variant == "ghost" else 14

    def _measure_text(self, text: str, font_obj: tkfont.Font | None, fallback_pt: int) -> int:
        if not text:
            return 0
        if font_obj is not None:
            try:
                return int(font_obj.measure(text))
            except Exception:
                pass
        return int(len(text) * max(6, fallback_pt * 0.72))

    def _compute_metrics(self) -> tuple[int, int, int, int]:
        """Return ``(natural_width, actual_height, text_width, keycap_box_width)``."""
        text_w = self._measure_text(self._text, self._tk_font, self._font_size)
        kc_w = 0
        if self._keycap:
            kc_text_w = self._measure_text(self._keycap, self._tk_kc_font, max(7, self._font_size - 2))
            kc_w = max(18, kc_text_w + 10) if self._variant != "ghost" else max(14, kc_text_w + 6)

        pad_x = self._pad_x()
        gap = 8 if (self._text and kc_w > 0) else 0
        natural_w = text_w + gap + kc_w + pad_x * 2
        if self._explicit_width is not None:
            natural_w = max(natural_w, self._explicit_width)
        elif self._variant == "primary" and not self._fill_x:
            natural_w = max(natural_w, 72)

        line_h = self._font_size + 6
        if self._tk_font is not None:
            try:
                line_h = int(self._tk_font.metrics("linespace"))
            except Exception:
                pass
        v_pad = 6 if self._variant == "ghost" else 10
        actual_h = max(self._height, line_h + v_pad)
        return (max(24, natural_w), max(20, actual_h), text_w, kc_w)

    def _sync_requested_size(self) -> None:
        nat_w, actual_h, _, _ = self._compute_metrics()
        self._natural_w = nat_w
        self._actual_h = actual_h
        try:
            self.configure(width=nat_w, height=actual_h)
        except tk.TclError:
            pass

    def _resolve_colors(self) -> tuple[str, str, str, str, str, str]:
        """Return ``(fill, border, fg, kc_bg, kc_border, kc_fg)`` for current state."""
        p = self._palette
        is_dark = self._theme == "dark"
        v = self._variant
        surface_bg = str(self.cget("bg")) if self.winfo_exists() else p["bg_surface"]
        if not surface_bg.startswith("#"):
            surface_bg = p["bg_surface"]

        if self._disabled:
            fill = "" if v == "ghost" else p["bg_elevated"]
            border = "" if v == "ghost" else p["border_subtle"]
            return (fill, border, p["text_muted"], "", "", p["text_muted"])

        if v == "primary":
            base_fill = p["cta_bg"]
            hover_fill = p["cta_bg_hover"]
            press_fill = "#E2E5EA" if is_dark else "#090A0D"
            fill = press_fill if self._pressed else blend_hex(base_fill, hover_fill, self._hover_t)
            border = ""
            fg = p["cta_text"]
            kc_bg = "#E2E5EA" if is_dark else "#232732"
            kc_border = "#D1D5DB" if is_dark else "#343A46"
            kc_fg = "#374151" if is_dark else "#D1D5DB"
            return (fill, border, fg, kc_bg, kc_border, kc_fg)

        if v == "danger":
            base_fill = p["accent_danger_soft"]
            hover_fill = "#38181D" if is_dark else "#FEE2E2"
            press_fill = "#451D23" if is_dark else "#FECACA"
            fill = press_fill if self._pressed else blend_hex(base_fill, hover_fill, self._hover_t)
            border = p["accent_danger"] if (self._hovered or self._pressed) else p["accent_danger_border"]
            fg = p["accent_danger"]
            kc_bg = p["bg_surface"]
            kc_border = p["accent_danger_border"]
            kc_fg = p["accent_danger"]
            return (fill, border, fg, kc_bg, kc_border, kc_fg)

        if v == "caution":
            base_fill = p["accent_caution_soft"]
            hover_fill = "#332813" if is_dark else "#FEF3C7"
            press_fill = "#3E3016" if is_dark else "#FDE68A"
            fill = press_fill if self._pressed else blend_hex(base_fill, hover_fill, self._hover_t)
            border = p["accent_caution"] if (self._hovered or self._pressed) else p["accent_caution_border"]
            fg = p["accent_caution"]
            kc_bg = p["bg_surface"]
            kc_border = p["accent_caution_border"]
            kc_fg = p["accent_caution"]
            return (fill, border, fg, kc_bg, kc_border, kc_fg)

        if v == "ghost":
            if self._pressed:
                fill = p["bg_active"]
            elif self._hover_t > 0.02:
                fill = blend_hex(surface_bg, p["bg_hover"], self._hover_t)
            else:
                fill = ""
            fg = p["text_primary"] if (self._hovered or self._pressed) else p["text_secondary"]
            kc_bg = p["bg_elevated"] if not self._hovered else p["bg_active"]
            kc_border = ""
            kc_fg = p["text_muted"]
            return (fill, "", fg, kc_bg, kc_border, kc_fg)

        # secondary / subtle
        base_fill = p["bg_elevated"]
        hover_fill = p["bg_hover"]
        press_fill = p["bg_active"]
        fill = press_fill if self._pressed else blend_hex(base_fill, hover_fill, self._hover_t)
        border = p["border_strong"] if (self._hovered or self._pressed) else p["border_subtle"]
        fg = p["text_primary"]
        kc_bg = p["bg_surface"]
        kc_border = p["border_subtle"]
        kc_fg = p["text_muted"]
        return (fill, border, fg, kc_bg, kc_border, kc_fg)

    def _redraw(self) -> None:
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return

        self.delete("all")
        nat_w, actual_h, text_w, kc_w = self._compute_metrics()
        cur_w = int(self.winfo_width())
        cur_h = int(self.winfo_height())
        w = cur_w if cur_w > 1 else nat_w
        h = cur_h if cur_h > 1 else actual_h

        fill, border, fg, kc_bg, kc_border, kc_fg = self._resolve_colors()
        radius = min(self._radius, int(h // 2))

        if fill or border:
            draw_rounded_rect(
                self,
                1.0,
                1.0,
                max(2.0, w - 1.5),
                max(2.0, h - 1.5),
                radius,
                fill=fill,
                outline=border,
                width=1.0 if border else 0.0,
                tags=("bg",),
            )

        cy = h / 2.0
        pad_x = self._pad_x()
        gap = 8 if (self._text and kc_w > 0) else 0

        if self._fill_x and kc_w > 0:
            # Spotlight/Raycast full-width CTA: centered label + right-aligned subtle keycap
            kc_x2 = w - pad_x
            kc_x1 = kc_x2 - kc_w
            kc_cx = (kc_x1 + kc_x2) / 2.0
            label_cx = w / 2.0
            if label_cx + text_w / 2.0 + 10 > kc_x1:
                label_cx = max(pad_x + text_w / 2.0, (pad_x + kc_x1 - 6) / 2.0)
            if self._text:
                self.create_text(
                    label_cx,
                    cy,
                    text=self._text,
                    fill=fg,
                    font=self._font_spec,
                    anchor=tk.CENTER,
                    tags=("label",),
                )
            self._draw_keycap(kc_cx, cy, kc_w, h, kc_bg, kc_border, kc_fg)
        elif kc_w > 0:
            total_w = text_w + gap + kc_w
            start_x = max(float(pad_x), (w - total_w) / 2.0)
            if self._text:
                self.create_text(
                    start_x + text_w / 2.0,
                    cy,
                    text=self._text,
                    fill=fg,
                    font=self._font_spec,
                    anchor=tk.CENTER,
                    tags=("label",),
                )
            kc_cx = start_x + text_w + gap + kc_w / 2.0
            self._draw_keycap(kc_cx, cy, kc_w, h, kc_bg, kc_border, kc_fg)
        elif self._text:
            self.create_text(
                w / 2.0,
                cy,
                text=self._text,
                fill=fg,
                font=self._font_spec,
                anchor=tk.CENTER,
                tags=("label",),
            )

    def _draw_keycap(
        self,
        cx: float,
        cy: float,
        kc_w: int,
        btn_h: int,
        kc_bg: str,
        kc_border: str,
        kc_fg: str,
    ) -> None:
        kc_h = min(18, max(14, btn_h - 10))
        x1 = cx - kc_w / 2.0
        y1 = cy - kc_h / 2.0
        x2 = cx + kc_w / 2.0
        y2 = cy + kc_h / 2.0
        if kc_bg or kc_border:
            draw_rounded_rect(
                self,
                x1,
                y1,
                x2,
                y2,
                4.0,
                fill=kc_bg,
                outline=kc_border,
                width=1.0 if kc_border else 0.0,
                tags=("keycap_bg",),
            )
        self.create_text(
            cx,
            cy,
            text=self._keycap,
            fill=kc_fg,
            font=self._keycap_font_spec,
            anchor=tk.CENTER,
            tags=("keycap",),
        )

    # -- Hover micro-animation & event handlers --

    def _cancel_anim(self) -> None:
        if self._anim_after_id is not None:
            try:
                self.after_cancel(self._anim_after_id)
            except Exception:
                pass
            self._anim_after_id = None

    def _animate_hover(self, target: float) -> None:
        self._cancel_anim()
        step = 0.34 if target > self._hover_t else -0.34
        self._hover_t = max(0.0, min(1.0, self._hover_t + step))
        self._redraw()
        if abs(self._hover_t - target) > 0.02:
            try:
                self._anim_after_id = self.after(16, lambda: self._animate_hover(target))
            except Exception:
                self._hover_t = target
                self._redraw()
        else:
            self._hover_t = target
            self._redraw()

    def _on_enter(self, _event: tk.Event[Any]) -> None:
        if self._disabled:
            return
        self._hovered = True
        self._animate_hover(1.0)

    def _on_leave(self, _event: tk.Event[Any]) -> None:
        self._hovered = False
        self._pressed = False
        self._animate_hover(0.0)

    def _on_press(self, _event: tk.Event[Any]) -> None:
        if self._disabled:
            return
        self._pressed = True
        self._redraw()

    def _on_release(self, event: tk.Event[Any]) -> None:
        if self._disabled:
            return
        was_pressed = self._pressed
        self._pressed = False
        self._redraw()
        if not was_pressed:
            return
        w = max(int(self.winfo_width()), self._natural_w)
        h = max(int(self.winfo_height()), self._actual_h)
        if 0 <= event.x <= w and 0 <= event.y <= h:
            self.invoke()

    def _on_key_invoke(self, _event: tk.Event[Any]) -> str:
        self.invoke()
        return "break"

    def _on_configure(self, _event: tk.Event[Any]) -> None:
        self._redraw()

    def _on_destroy(self, _event: tk.Event[Any]) -> None:
        self._cancel_anim()


# ---------------------------------------------------------------------------
# Widget 2: SegmentedTabs
# ---------------------------------------------------------------------------


class SegmentedTabs(tk.Frame):
    """Minimalist Linear/Apple-style segmented pill switcher.

    Designed for both Settings navigation tabs (``compact=False``) and
    compact ActionHUD multi-QR switchers (``compact=True``).
    """

    def __init__(
        self,
        master: tk.Misc,
        options: list[tuple[str, str]],
        on_change: Callable[[str], Any] | None = None,
        *,
        active_key: str | None = None,
        theme: str = "dark",
        compact: bool = False,
        bg: str | None = None,
    ) -> None:
        self._tab_options: list[tuple[str, str]] = [(str(k), str(lbl)) for k, lbl in options]
        self._on_change = on_change
        self._theme = normalize_theme(theme)
        self._palette = get_palette(self._theme)
        self._compact = bool(compact)
        self._explicit_bg = bg

        keys = [k for k, _ in self._tab_options]
        if active_key is not None and str(active_key) in keys:
            self._active_key: str | None = str(active_key)
        else:
            self._active_key = keys[0] if keys else None

        self._hover_key: str | None = None
        self._segment_boxes: list[tuple[str, float, float, float, float]] = []

        parent_bg = bg if bg is not None else _resolve_parent_bg(master, self._palette["bg_canvas"])
        super().__init__(master, bg=parent_bg, highlightthickness=0, bd=0)

        self._canvas = tk.Canvas(
            self,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            relief=tk.FLAT,
            cursor="hand2",
            takefocus=0,
        )
        self._canvas.pack(fill=tk.BOTH, expand=True)

        self._rebuild_fonts()
        self._sync_size_and_redraw()

        self._canvas.bind("<Motion>", self._on_motion, add="+")
        self._canvas.bind("<Leave>", self._on_leave, add="+")
        self._canvas.bind("<ButtonRelease-1>", self._on_click, add="+")
        self._canvas.bind("<Configure>", self._on_configure, add="+")

    # -- Properties --

    @property
    def active_key(self) -> str | None:
        return self._active_key

    @property
    def options(self) -> list[tuple[str, str]]:
        return list(self._tab_options)

    @property
    def theme(self) -> str:
        return self._theme

    # -- Public API --

    def get_active(self) -> str | None:
        return self._active_key

    def set_active(self, key: str, *, notify: bool = False) -> None:
        target = str(key)
        valid_keys = {k for k, _ in self._tab_options}
        if target not in valid_keys:
            return
        changed = target != self._active_key
        self._active_key = target
        self._redraw()
        if notify and changed and self._on_change is not None:
            self._on_change(target)

    def select(self, key: str) -> None:
        """Select ``key`` as if clicked by the user (invoking ``on_change`` on change)."""
        self.set_active(key, notify=True)

    def set_options(
        self,
        options: list[tuple[str, str]],
        *,
        active_key: str | None = None,
    ) -> None:
        self._tab_options = [(str(k), str(lbl)) for k, lbl in options]
        keys = [k for k, _ in self._tab_options]
        if active_key is not None and str(active_key) in keys:
            self._active_key = str(active_key)
        elif self._active_key not in keys:
            self._active_key = keys[0] if keys else None
        self._hover_key = None
        self._sync_size_and_redraw()

    def set_theme(self, theme: str, *, bg: str | None = None) -> None:
        old_palette = self._palette
        self._theme = normalize_theme(theme)
        self._palette = get_palette(self._theme)
        if bg is not None:
            self._explicit_bg = bg
        parent_bg = _resolve_theme_bg(
            self.master, old_palette, self._palette, "bg_canvas", self._explicit_bg
        )
        try:
            self.configure(bg=parent_bg)
            self._canvas.configure(bg=parent_bg)
        except tk.TclError:
            pass
        self._redraw()

    # -- Internal layout & rendering --

    def _rebuild_fonts(self) -> None:
        pt = 8 if self._compact else 9
        self._font_normal = ui_font(pt, weight="normal")
        self._font_active = ui_font(pt, weight="semibold")
        try:
            self._tk_font = tkfont.Font(root=self, font=self._font_active)
        except Exception:
            self._tk_font = None

    def _measure_label(self, label: str) -> int:
        if self._tk_font is not None:
            try:
                return int(self._tk_font.measure(label))
            except Exception:
                pass
        return int(len(label) * (6.5 if self._compact else 7.5))

    def _compute_layout(self) -> tuple[int, int, list[int]]:
        pad_outer = 2 if self._compact else 3
        seg_pad_x = 8 if self._compact else 13
        min_seg_w = 22 if self._compact else 44
        seg_widths: list[int] = []
        for _, label in self._tab_options:
            w = max(min_seg_w, self._measure_label(label) + seg_pad_x * 2)
            seg_widths.append(w)

        gap = 2
        inner_w = sum(seg_widths) + gap * max(0, len(seg_widths) - 1)
        total_w = max(28, inner_w + pad_outer * 2 + 2)

        line_h = 14
        if self._tk_font is not None:
            try:
                line_h = int(self._tk_font.metrics("linespace"))
            except Exception:
                pass
        base_h = 22 if self._compact else 32
        total_h = max(base_h, line_h + (8 if self._compact else 12))
        return (total_w, total_h, seg_widths)

    def _sync_size_and_redraw(self) -> None:
        total_w, total_h, _ = self._compute_layout()
        self._natural_w = total_w
        self._actual_h = total_h
        try:
            self._canvas.configure(width=total_w, height=total_h)
        except tk.TclError:
            pass
        self._redraw()

    def _redraw(self) -> None:
        try:
            if not self._canvas.winfo_exists():
                return
        except tk.TclError:
            return

        c = self._canvas
        c.delete("all")
        self._segment_boxes.clear()

        if not self._tab_options:
            return

        nat_w, actual_h, seg_widths = self._compute_layout()
        cur_w = int(c.winfo_width())
        cur_h = int(c.winfo_height())
        w = cur_w if cur_w > 1 else nat_w
        h = cur_h if cur_h > 1 else actual_h

        p = self._palette
        is_dark = self._theme == "dark"

        outer_radius = 6 if self._compact else 9
        pill_radius = max(4, outer_radius - 2)
        pad = 2.0 if self._compact else 3.0
        gap = 2.0

        track_bg = p["bg_canvas"] if is_dark else p["bg_elevated"]
        track_border = p["border_subtle"]
        active_bg = p["bg_hover"] if is_dark else p["bg_surface"]
        active_border = p["border_strong"] if is_dark else p["border_subtle"]
        hover_bg = p["bg_elevated"] if is_dark else p["bg_hover"]

        # Outer rounded track
        draw_rounded_rect(
            c,
            1.0,
            1.0,
            max(2.0, w - 1.5),
            max(2.0, h - 1.5),
            outer_radius,
            fill=track_bg,
            outline=track_border,
            width=1.0,
            tags=("track",),
        )

        # Distribute any extra width evenly across segments if parent stretched the bar
        n = len(seg_widths)
        used = sum(seg_widths) + gap * max(0, n - 1) + (pad + 1.0) * 2
        extra = max(0.0, w - used)
        per_extra = extra / n if n > 0 else 0.0

        x = 1.0 + pad
        y1 = 1.0 + pad
        y2 = max(y1 + 4.0, h - 1.5 - pad)
        cy = (y1 + y2) / 2.0

        for (key, label), base_w in zip(self._tab_options, seg_widths):
            seg_w = base_w + per_extra
            x1 = x
            x2 = x + seg_w
            self._segment_boxes.append((key, x1, y1, x2, y2))

            is_active = key == self._active_key
            is_hover = key == self._hover_key and not is_active

            if is_active:
                draw_rounded_rect(
                    c,
                    x1,
                    y1,
                    x2,
                    y2,
                    pill_radius,
                    fill=active_bg,
                    outline=active_border,
                    width=1.0,
                    tags=("seg_active",),
                )
                fg = p["text_primary"]
                font_spec = self._font_active
            else:
                if is_hover:
                    draw_rounded_rect(
                        c,
                        x1,
                        y1,
                        x2,
                        y2,
                        pill_radius,
                        fill=hover_bg,
                        outline="",
                        width=0.0,
                        tags=("seg_hover",),
                    )
                fg = p["text_primary"] if is_hover else p["text_secondary"]
                font_spec = self._font_normal

            c.create_text(
                (x1 + x2) / 2.0,
                cy,
                text=label,
                fill=fg,
                font=font_spec,
                anchor=tk.CENTER,
                tags=("seg_label",),
            )
            x = x2 + gap

    def _hit_test(self, x: float, y: float) -> str | None:
        for key, x1, y1, x2, y2 in self._segment_boxes:
            if x1 <= x <= x2 and y1 <= y <= y2:
                return key
        return None

    def _on_motion(self, event: tk.Event[Any]) -> None:
        hit = self._hit_test(float(event.x), float(event.y))
        if hit != self._hover_key:
            self._hover_key = hit
            self._redraw()

    def _on_leave(self, _event: tk.Event[Any]) -> None:
        if self._hover_key is not None:
            self._hover_key = None
            self._redraw()

    def _on_click(self, event: tk.Event[Any]) -> None:
        hit = self._hit_test(float(event.x), float(event.y))
        if hit is not None:
            self.select(hit)

    def _on_configure(self, _event: tk.Event[Any]) -> None:
        self._redraw()


# ---------------------------------------------------------------------------
# Widget 3: MinimalToggle
# ---------------------------------------------------------------------------


class MinimalToggle(tk.Canvas):
    """Smooth 38x20 Quiet Glass pill toggle switch bound to a ``tk.BooleanVar``."""

    def __init__(
        self,
        master: tk.Misc,
        variable: tk.BooleanVar,
        *,
        theme: str = "dark",
        on_change: Callable[[bool], Any] | None = None,
        width: int = 38,
        height: int = 20,
        disabled: bool = False,
        bg: str | None = None,
    ) -> None:
        self._variable = variable
        self._theme = normalize_theme(theme)
        self._palette = get_palette(self._theme)
        self._on_change = on_change
        self._toggle_w = max(28, int(width))
        self._toggle_h = max(16, int(height))
        self._disabled = bool(disabled)
        self._explicit_bg = bg

        self._hovered = False
        self._updating_var = False
        self._progress = 1.0 if bool(self._variable.get()) else 0.0
        self._anim_after_id: str | None = None
        self._trace_id: str | None = None

        parent_bg = bg if bg is not None else _resolve_parent_bg(master, self._palette["bg_surface"])
        super().__init__(
            master,
            width=self._toggle_w,
            height=self._toggle_h,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            relief=tk.FLAT,
            takefocus=0,
            cursor="" if self._disabled else "hand2",
        )

        try:
            self._trace_id = self._variable.trace_add("write", self._on_var_write)
        except Exception:
            self._trace_id = None

        self.bind("<Enter>", self._on_enter, add="+")
        self.bind("<Leave>", self._on_leave, add="+")
        self.bind("<ButtonRelease-1>", self._on_click, add="+")
        self.bind("<space>", self._on_key_toggle, add="+")
        self.bind("<Return>", self._on_key_toggle, add="+")
        self.bind("<Destroy>", self._on_destroy, add="+")

        self._redraw()

    # -- Properties --

    @property
    def variable(self) -> tk.BooleanVar:
        return self._variable

    @property
    def theme(self) -> str:
        return self._theme

    @property
    def disabled(self) -> bool:
        return self._disabled

    # -- Public API --

    def get(self) -> bool:
        return bool(self._variable.get())

    def set(self, value: bool, *, notify: bool = False) -> None:
        target = bool(value)
        changed = target != self.get()
        self._updating_var = True
        try:
            self._variable.set(target)
        finally:
            self._updating_var = False
        self._animate_to(1.0 if target else 0.0)
        if notify and changed and self._on_change is not None:
            self._on_change(target)

    def toggle(self) -> bool:
        """Flip switch state (if enabled), update ``variable``, and fire ``on_change``."""
        if self._disabled:
            return self.get()
        new_val = not self.get()
        self._updating_var = True
        try:
            self._variable.set(new_val)
        finally:
            self._updating_var = False
        self._animate_to(1.0 if new_val else 0.0)
        if self._on_change is not None:
            self._on_change(new_val)
        return new_val

    def set_disabled(self, disabled: bool) -> None:
        self._disabled = bool(disabled)
        if self._disabled:
            self._hovered = False
        try:
            self.configure(cursor="" if self._disabled else "hand2")
        except tk.TclError:
            pass
        self._redraw()

    def set_theme(self, theme: str, *, bg: str | None = None) -> None:
        old_palette = self._palette
        self._theme = normalize_theme(theme)
        self._palette = get_palette(self._theme)
        if bg is not None:
            self._explicit_bg = bg
        canvas_bg = _resolve_theme_bg(
            self.master, old_palette, self._palette, "bg_surface", self._explicit_bg
        )
        try:
            self.configure(bg=canvas_bg)
        except tk.TclError:
            pass
        self._redraw()

    # -- Internal rendering & animation --

    def _redraw(self) -> None:
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return

        self.delete("all")
        p = self._palette
        is_dark = self._theme == "dark"
        t = max(0.0, min(1.0, self._progress))

        w = float(self._toggle_w)
        h = float(self._toggle_h)
        radius = (h - 2.0) / 2.0

        off_track = p["bg_elevated"] if is_dark else p["bg_active"]
        on_track = p["cta_bg"]
        off_border = p["border_strong"]
        on_border = p["cta_bg"]

        off_thumb = (p["text_primary"] if self._hovered else p["text_secondary"]) if is_dark else "#FFFFFF"
        on_thumb = p["cta_text"]

        if self._disabled:
            track_fill = p["bg_elevated"]
            track_border = p["border_subtle"]
            thumb_fill = p["text_muted"]
        else:
            track_fill = blend_hex(off_track, on_track, t)
            track_border = blend_hex(off_border, on_border, t)
            thumb_fill = blend_hex(off_thumb, on_thumb, t)

        # Pill track
        draw_rounded_rect(
            self,
            1.0,
            1.0,
            w - 1.5,
            h - 1.5,
            radius,
            fill=track_fill,
            outline=track_border,
            width=1.0,
            tags=("track",),
        )

        # Circular sliding thumb
        inset = 3.0
        thumb_d = max(8.0, h - inset * 2.0)
        thumb_r = thumb_d / 2.0
        min_cx = inset + thumb_r
        max_cx = w - inset - thumb_r - 0.5
        cx = min_cx + (max_cx - min_cx) * t
        cy = (h - 0.5) / 2.0

        self.create_oval(
            cx - thumb_r,
            cy - thumb_r,
            cx + thumb_r,
            cy + thumb_r,
            fill=thumb_fill,
            outline="",
            width=0,
            tags=("thumb",),
        )

    def _cancel_anim(self) -> None:
        if self._anim_after_id is not None:
            try:
                self.after_cancel(self._anim_after_id)
            except Exception:
                pass
            self._anim_after_id = None

    def _animate_to(self, target: float) -> None:
        self._cancel_anim()
        delta = target - self._progress
        if abs(delta) <= 0.04:
            self._progress = target
            self._redraw()
            return
        # Smooth ease-out step (~5 frames / 90ms)
        step = delta * 0.42
        if abs(step) < 0.08:
            step = 0.08 if delta > 0 else -0.08
        self._progress = max(0.0, min(1.0, self._progress + step))
        self._redraw()
        try:
            self._anim_after_id = self.after(18, lambda: self._animate_to(target))
        except Exception:
            self._progress = target
            self._redraw()

    def _on_var_write(self, *_args: Any) -> None:
        if self._updating_var:
            return
        try:
            if not self.winfo_exists():
                return
            self._animate_to(1.0 if bool(self._variable.get()) else 0.0)
        except Exception:
            pass

    def _on_enter(self, _event: tk.Event[Any]) -> None:
        if not self._disabled:
            self._hovered = True
            self._redraw()

    def _on_leave(self, _event: tk.Event[Any]) -> None:
        self._hovered = False
        self._redraw()

    def _on_click(self, event: tk.Event[Any]) -> None:
        if self._disabled:
            return
        if 0 <= event.x <= self._toggle_w and 0 <= event.y <= self._toggle_h:
            self.toggle()

    def _on_key_toggle(self, _event: tk.Event[Any]) -> str:
        self.toggle()
        return "break"

    def _on_destroy(self, _event: tk.Event[Any]) -> None:
        self._cancel_anim()
        if self._trace_id is not None:
            try:
                self._variable.trace_remove("write", self._trace_id)
            except Exception:
                pass
            self._trace_id = None


__all__ = [
    "DWMWA_BORDER_COLOR",
    "DWMWA_CAPTION_COLOR",
    "DWMWA_COLOR_DEFAULT",
    "DWMWA_COLOR_NONE",
    "DWMWA_TEXT_COLOR",
    "DWMWA_USE_IMMERSIVE_DARK_MODE",
    "DWMWA_USE_IMMERSIVE_DARK_MODE_BEFORE_20H1",
    "DWMWA_WINDOW_CORNER_PREFERENCE",
    "DWMWCP_DEFAULT",
    "DWMWCP_DONOTROUND",
    "DWMWCP_ROUND",
    "DWMWCP_ROUNDSMALL",
    "FONT_SCALE",
    "LAYOUT",
    "MinimalToggle",
    "PillButton",
    "RADIUS",
    "SPACING",
    "SegmentedTabs",
    "THEME_DARK",
    "THEME_LIGHT",
    "apply_native_window_chrome",
    "blend_hex",
    "draw_rounded_rect",
    "get_palette",
    "hex_to_colorref",
    "hex_to_rgb",
    "normalize_theme",
    "reset_font_cache",
    "ui_font",
]
