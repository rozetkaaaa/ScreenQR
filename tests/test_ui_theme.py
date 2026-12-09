"""Unit and live-Tk tests for ScreenQR Quiet Glass theme, DWM chrome, and custom widgets."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tkinter as tk
from typing import Any
from unittest.mock import MagicMock

import pytest

from screenqr.ui import theme as ui_theme
from screenqr.ui.theme import (
    DWMWA_BORDER_COLOR,
    DWMWA_CAPTION_COLOR,
    DWMWA_USE_IMMERSIVE_DARK_MODE,
    DWMWA_USE_IMMERSIVE_DARK_MODE_BEFORE_20H1,
    DWMWA_WINDOW_CORNER_PREFERENCE,
    LAYOUT,
    MinimalToggle,
    PillButton,
    RADIUS,
    SPACING,
    SegmentedTabs,
    THEME_DARK,
    THEME_LIGHT,
    apply_native_window_chrome,
    blend_hex,
    draw_rounded_rect,
    get_palette,
    hex_to_colorref,
    hex_to_rgb,
    normalize_theme,
    reset_font_cache,
    ui_font,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
TOKENS_PATH = REPO_ROOT / "design" / "tokens.json"


@pytest.fixture()
def tk_root():
    """Provide an isolated withdrawn Tk root for widget and DWM tests."""
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    root.withdraw()
    reset_font_cache()
    try:
        yield root
    finally:
        try:
            root.update_idletasks()
            root.destroy()
        except Exception:
            pass
        reset_font_cache()


# ---------------------------------------------------------------------------
# 1. Design Token Parity (design/tokens.json) & Color Utilities
# ---------------------------------------------------------------------------


def test_palettes_match_tokens_json_exactly() -> None:
    tokens = json.loads(TOKENS_PATH.read_text(encoding="utf-8"))
    assert THEME_DARK == tokens["color"]["dark"]
    assert THEME_LIGHT == tokens["color"]["light"]
    assert RADIUS == tokens["radius"]
    assert SPACING == tokens["spacing"]
    assert LAYOUT == tokens["layout"]


def test_get_palette_normalization_and_isolation() -> None:
    assert normalize_theme("dark") == "dark"
    assert normalize_theme("LIGHT") == "light"
    assert normalize_theme("  Light ") == "light"
    assert normalize_theme("unknown") == "dark"
    assert normalize_theme(None) == "dark"

    dark = get_palette("dark")
    light = get_palette("light")
    assert dark == THEME_DARK
    assert light == THEME_LIGHT

    # Returned dict must be isolated from module globals
    dark["bg_canvas"] = "#123456"
    assert THEME_DARK["bg_canvas"] == "#0C0D10"
    assert get_palette("invalid")["bg_canvas"] == "#0C0D10"


def test_hex_to_rgb_and_colorref_conversion() -> None:
    assert hex_to_rgb("#0C0D10") == (0x0C, 0x0D, 0x10)
    assert hex_to_rgb("F3F4F6") == (0xF3, 0xF4, 0xF6)
    assert hex_to_rgb("#0F8") == (0x00, 0xFF, 0x88)

    # COLORREF is 0x00BBGGRR
    assert hex_to_colorref("#FF0000") == 0x000000FF
    assert hex_to_colorref("#00FF00") == 0x0000FF00
    assert hex_to_colorref("#0000FF") == 0x00FF0000
    assert hex_to_colorref("#0C0D10") == 0x00100D0C
    assert hex_to_colorref("#242832") == 0x00322824
    assert hex_to_colorref("#F7F8FA") == 0x00FAF8F7

    for bad in ("", "#12", "#12345", "#GGGGGG", "not-a-color"):
        with pytest.raises(ValueError):
            hex_to_colorref(bad)


def test_blend_hex() -> None:
    assert blend_hex("#000000", "#FFFFFF", 0.0) == "#000000"
    assert blend_hex("#000000", "#FFFFFF", 1.0) == "#FFFFFF"
    assert blend_hex("#000000", "#FFFFFF", 0.5) == "#808080"
    # Clamping outside [0, 1]
    assert blend_hex("#102030", "#405060", -2.0) == "#102030"
    assert blend_hex("#102030", "#405060", 5.0) == "#405060"


# ---------------------------------------------------------------------------
# 2. Cross-OS Typography Resolution
# ---------------------------------------------------------------------------


def test_ui_font_cross_platform_fallbacks(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_font_cache()
    monkeypatch.setattr(ui_theme, "_get_installed_tk_families", lambda: None)

    monkeypatch.setattr(sys, "platform", "win32")
    assert ui_font(10) == ("Segoe UI Variable Text", 10, "normal")
    assert ui_font(14, "bold") == ("Segoe UI Variable Text", 14, "bold")
    assert ui_font(9.5, "semibold") == ("Segoe UI Variable Text", 10, "bold")
    assert ui_font(9, mono=True) == ("Cascadia Mono", 9, "normal")

    monkeypatch.setattr(sys, "platform", "darwin")
    assert ui_font(12, "semibold") == ("SF Pro Text", 12, "bold")
    assert ui_font(10, mono=True) == ("SF Mono", 10, "normal")

    monkeypatch.setattr(sys, "platform", "linux")
    assert ui_font(11) == ("Inter", 11, "normal")
    assert ui_font(10, mono=True) == ("JetBrains Mono", 10, "normal")


def test_ui_font_respects_installed_tk_families_and_renders_in_tk(
    tk_root: tk.Tk,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Real Tk label must accept every weight variant without TclError
    for weight in ("normal", "bold", "semibold", "medium", "italic", "unknown"):
        spec = ui_font(11, weight=weight)
        assert isinstance(spec, tuple) and len(spec) == 3
        assert isinstance(spec[0], str) and len(spec[0]) > 0
        assert isinstance(spec[1], int) and spec[1] == 11
        lbl = tk.Label(tk_root, text="Ссылка · Wi-Fi", font=spec)
        assert lbl.cget("text") == "Ссылка · Wi-Fi"
        lbl.destroy()

    # Simulated fallback when Segoe UI Variable Text is absent on older Windows
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(
        ui_theme,
        "_get_installed_tk_families",
        lambda: {"segoe ui": "Segoe UI", "segoe ui semibold": "Segoe UI Semibold", "consolas": "Consolas"},
    )
    assert ui_font(10) == ("Segoe UI", 10, "normal")
    assert ui_font(14, "semibold") == ("Segoe UI Semibold", 14, "normal")
    assert ui_font(9, mono=True) == ("Consolas", 9, "normal")


# ---------------------------------------------------------------------------
# 3. Native OS Window Chrome (Windows 10/11 DWM + Safe Fallbacks)
# ---------------------------------------------------------------------------


def test_apply_native_window_chrome_non_windows_and_invalid_safe(
    tk_root: tk.Tk,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert apply_native_window_chrome(None) is False  # type: ignore[arg-type]

    monkeypatch.setattr(sys, "platform", "linux")
    assert apply_native_window_chrome(tk_root, theme="dark") is False

    monkeypatch.setattr(sys, "platform", "darwin")
    assert apply_native_window_chrome(tk_root, theme="light") is False

    # Headless / destroyed / broken object never raises
    monkeypatch.setattr(sys, "platform", "win32")
    broken = MagicMock()
    broken.winfo_toplevel.side_effect = tk.TclError("destroyed")
    assert apply_native_window_chrome(broken, theme="dark") is False


@pytest.mark.skipif(sys.platform != "win32", reason="Real Win32 DWM attributes require Windows")
def test_apply_native_window_chrome_real_tk_windows(tk_root: tk.Tk) -> None:
    # 1. Withdrawn standard Toplevel
    win = tk.Toplevel(tk_root)
    win.withdraw()
    win.title("Quiet Glass Chrome Test")
    assert apply_native_window_chrome(win, theme="dark", rounded=True, border=True) is True

    # 2. Mapped Toplevel (positioned off-screen to avoid flashing desktop) + live light switch
    win.geometry("260x140+-3200+-3200")
    win.deiconify()
    win.update()
    assert apply_native_window_chrome(
        win,
        theme="light",
        rounded="small",
        border=THEME_LIGHT["border_subtle"],
        caption_color=THEME_LIGHT["bg_canvas"],
    ) is True
    assert apply_native_window_chrome(win, theme="dark", rounded=False, border=False) is True
    win.destroy()

    # 3. Overrideredirect frameless Toplevel (like ActionHUD & EmptyToast)
    hud = tk.Toplevel(tk_root)
    hud.withdraw()
    hud.overrideredirect(True)
    hud.geometry("368x140+-3200+-3200")
    assert apply_native_window_chrome(hud, theme="dark", rounded=True, border=True) is True
    hud.deiconify()
    hud.update()
    assert apply_native_window_chrome(hud, theme="dark", rounded=True, border=True) is True
    hud.destroy()


def test_apply_native_window_chrome_fallback_attr_19(
    tk_root: tk.Tk,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify fallback from DWMWA_USE_IMMERSIVE_DARK_MODE (20) to legacy (19)."""
    if sys.platform != "win32":
        pytest.skip("Win32 ctypes DWM path only")

    recorded: list[tuple[int, int]] = []

    class FakeDwmApi:
        def DwmSetWindowAttribute(self, _hwnd: Any, attr: Any, pv: Any, _cb: Any) -> int:
            attr_id = int(attr.value)
            val = ui_theme.ctypes.cast(pv, ui_theme.ctypes.POINTER(ui_theme.ctypes.c_uint32)).contents.value
            recorded.append((attr_id, int(val)))
            if attr_id == DWMWA_USE_IMMERSIVE_DARK_MODE:
                return -2147024809  # E_INVALIDARG (pre-20H1 Windows 10)
            return 0

    fake_dwm = FakeDwmApi()
    real_windll = ui_theme.ctypes.WinDLL

    def patched_windll(name: str, *args: Any, **kwargs: Any) -> Any:
        if name.lower() == "dwmapi":
            return fake_dwm
        return real_windll(name, *args, **kwargs)

    monkeypatch.setattr(ui_theme.ctypes, "WinDLL", patched_windll)

    win = tk.Toplevel(tk_root)
    win.withdraw()
    ok = apply_native_window_chrome(win, theme="dark", rounded=True, border=True)
    assert ok is True
    attrs = [a for a, _ in recorded]
    assert DWMWA_USE_IMMERSIVE_DARK_MODE in attrs
    assert DWMWA_USE_IMMERSIVE_DARK_MODE_BEFORE_20H1 in attrs
    assert DWMWA_WINDOW_CORNER_PREFERENCE in attrs
    assert DWMWA_BORDER_COLOR in attrs
    assert DWMWA_CAPTION_COLOR in attrs

    attr_map = dict(recorded)
    assert attr_map[DWMWA_USE_IMMERSIVE_DARK_MODE_BEFORE_20H1] == 1
    assert attr_map[DWMWA_BORDER_COLOR] == hex_to_colorref(THEME_DARK["border_subtle"])
    assert attr_map[DWMWA_CAPTION_COLOR] == hex_to_colorref(THEME_DARK["bg_canvas"])
    win.destroy()


# ---------------------------------------------------------------------------
# 4. Custom Minimalist Widgets: PillButton, SegmentedTabs, MinimalToggle
# ---------------------------------------------------------------------------


def test_draw_rounded_rect_creates_canvas_item(tk_root: tk.Tk) -> None:
    canvas = tk.Canvas(tk_root, width=120, height=40, bg=THEME_DARK["bg_surface"])
    item_id = draw_rounded_rect(
        canvas,
        2,
        2,
        118,
        38,
        radius=10,
        fill=THEME_DARK["cta_bg"],
        outline=THEME_DARK["border_subtle"],
        width=1,
        tags=("pill",),
    )
    assert item_id > 0
    assert canvas.type(item_id) == "polygon"
    assert canvas.itemcget(item_id, "fill") == THEME_DARK["cta_bg"]

    rect_id = draw_rounded_rect(canvas, 0, 0, 20, 20, radius=0, fill="#FFFFFF")
    assert canvas.type(rect_id) == "rectangle"
    canvas.destroy()


def test_pill_button_variants_callbacks_and_theme_switch(tk_root: tk.Tk) -> None:
    container = tk.Frame(tk_root, bg=THEME_DARK["bg_surface"])
    container.pack()

    clicks: list[str] = []
    btn = PillButton(
        container,
        "Открыть ссылку",
        command=lambda: clicks.append("clicked"),
        variant="primary",
        keycap="↵",
        theme="dark",
        height=34,
        radius=8,
        font_size=10,
        fill_x=True,
    )
    btn.pack(fill=tk.X)
    tk_root.update_idletasks()

    # Verify monochrome Quiet Glass CTA colors in dark mode
    bg_items = btn.find_withtag("bg")
    lbl_items = btn.find_withtag("label")
    kc_items = btn.find_withtag("keycap")
    assert bg_items and lbl_items and kc_items
    assert btn.itemcget(bg_items[0], "fill").upper() == THEME_DARK["cta_bg"]
    assert btn.itemcget(lbl_items[0], "fill").upper() == THEME_DARK["cta_text"]
    assert btn.itemcget(kc_items[0], "text") == "↵"

    # Mouse press + release invokes command
    btn._on_press(MagicMock())
    btn._on_release(MagicMock(x=10, y=10))
    assert clicks == ["clicked"]

    # Direct invoke works
    btn.invoke()
    assert len(clicks) == 2

    # Disabled blocks both mouse release and invoke
    btn.set_disabled(True)
    assert btn.disabled is True
    btn._on_press(MagicMock())
    btn._on_release(MagicMock(x=10, y=10))
    btn.invoke()
    assert len(clicks) == 2

    btn.set_disabled(False)
    btn.invoke()
    assert len(clicks) == 3

    # Text, variant, hover, and Light theme switch
    btn.set_text("Копировать")
    assert btn.text == "Копировать"
    assert btn.itemcget(btn.find_withtag("label")[0], "text") == "Копировать"

    btn.set_theme("light")
    assert btn.theme == "light"
    assert btn.itemcget(btn.find_withtag("bg")[0], "fill").upper() == THEME_LIGHT["cta_bg"]
    assert btn.itemcget(btn.find_withtag("label")[0], "fill").upper() == THEME_LIGHT["cta_text"]
    assert btn.cget("bg").upper() == THEME_LIGHT["bg_surface"]

    # All variants render cleanly without error
    for variant in ("primary", "secondary", "subtle", "ghost", "danger", "caution"):
        btn.set_variant(variant)
        btn._on_enter(MagicMock())
        btn._on_leave(MagicMock())

    container.destroy()


def test_segmented_tabs_selection_callbacks_compact_and_theme(tk_root: tk.Tk) -> None:
    container = tk.Frame(tk_root, bg=THEME_DARK["bg_canvas"])
    container.pack()

    selected: list[str] = []
    tabs = SegmentedTabs(
        container,
        [("settings", "Настройки"), ("history", "История"), ("mobile", "Телефон")],
        on_change=selected.append,
        active_key="settings",
        theme="dark",
        compact=False,
    )
    tabs.pack()
    tk_root.update_idletasks()

    assert tabs.active_key == "settings"
    assert len(tabs._segment_boxes) == 3

    # Click second segment ("history") via its computed hit box
    key, x1, y1, x2, y2 = tabs._segment_boxes[1]
    assert key == "history"
    tabs._on_click(MagicMock(x=(x1 + x2) / 2.0, y=(y1 + y2) / 2.0))
    assert tabs.active_key == "history"
    assert selected == ["history"]

    # Clicking already-active segment does not fire duplicate callback
    tabs._on_click(MagicMock(x=(x1 + x2) / 2.0, y=(y1 + y2) / 2.0))
    assert selected == ["history"]

    # Programmatic set_active updates state without firing callback by default
    tabs.set_active("mobile")
    assert tabs.active_key == "mobile"
    assert selected == ["history"]

    # Dynamic options update & Light theme switch
    tabs.set_options([("0", "1"), ("1", "2")], active_key="1")
    assert tabs.active_key == "1"
    tabs.set_theme("light")
    assert tabs.theme == "light"
    assert tabs.cget("bg").upper() == THEME_LIGHT["bg_canvas"]

    # Compact multi-QR mode creation
    compact_tabs = SegmentedTabs(
        container,
        [("0", "1"), ("1", "2"), ("2", "3")],
        on_change=selected.append,
        theme="dark",
        compact=True,
    )
    compact_tabs.pack()
    tk_root.update_idletasks()
    assert compact_tabs.active_key == "0"
    compact_tabs.select("2")
    assert compact_tabs.active_key == "2"
    assert selected[-1] == "2"

    container.destroy()


def test_minimal_toggle_state_callbacks_var_sync_and_cleanup(tk_root: tk.Tk) -> None:
    container = tk.Frame(tk_root, bg=THEME_DARK["bg_surface"])
    container.pack()

    var = tk.BooleanVar(master=tk_root, value=False)
    changes: list[bool] = []
    toggle = MinimalToggle(container, var, theme="dark", on_change=changes.append)
    toggle.pack()
    tk_root.update_idletasks()

    assert int(toggle.cget("width")) == 38
    assert int(toggle.cget("height")) == 20
    assert toggle.get() is False

    # Click flips to True and fires on_change once
    toggle._on_click(MagicMock(x=18, y=10))
    assert var.get() is True
    assert toggle.get() is True
    assert changes == [True]

    # Second click flips back to False
    toggle._on_click(MagicMock(x=18, y=10))
    assert var.get() is False
    assert changes == [True, False]

    # External BooleanVar mutation updates toggle cleanly without firing on_change
    var.set(True)
    assert toggle.get() is True
    assert changes == [True, False]

    # Disabled blocks user clicks
    toggle.set_disabled(True)
    toggle._on_click(MagicMock(x=18, y=10))
    assert var.get() is True
    assert changes == [True, False]

    # Theme switch works cleanly
    toggle.set_disabled(False)
    toggle.set_theme("light")
    assert toggle.theme == "light"
    assert toggle.cget("bg").upper() == THEME_LIGHT["bg_surface"]

    # Destroying widget cleans up animation & BooleanVar trace cleanly
    toggle.destroy()
    var.set(False)
    var.set(True)
    container.destroy()
