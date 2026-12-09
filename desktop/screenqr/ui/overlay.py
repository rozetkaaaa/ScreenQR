"""Click-through emerald laser bounding-box overlay and Hold-to-Scan radar pulse.

Draws zero-focus-steal, click-through transparent Tkinter overlays positioned directly
in virtual screen coordinates over detected QR codes, plus a lightweight floating radar
reticle near the cursor during Hold-to-Scan mode.
"""

from __future__ import annotations

import ctypes
import math
import sys
import time
import tkinter as tk
from typing import Sequence

from screenqr.contracts import BoundingBox, MonitorInfo, Point, QRDetection

# Pure dark-glass visual palette (locked across ScreenQR UI)
SURFACE_BG = "#0B0F17"
CARD_BG = "#131A26"
CARD_BORDER = "#1E293B"
EMERALD = "#10B981"
EMERALD_BRIGHT = "#34D399"
EMERALD_DIM = "#059669"
EMERALD_GLOW = "#064E3B"
CYAN = "#22D3EE"
CYAN_BRIGHT = "#67E8F9"
CYAN_DIM = "#0891B2"
CYAN_GLOW = "#164E63"
CAUTION = "#F59E0B"
DANGER = "#EF4444"
TEXT_PRIMARY = "#F8FAFC"
TEXT_MUTED = "#94A3B8"

# Near-black transparency colorkey used on Windows (-transparentcolor)
TRANSPARENT_KEY = "#010101"

# Win32 extended window styles & SetWindowPos flags
_GWL_EXSTYLE = -20
_WS_EX_TOPMOST = 0x00000008
_WS_EX_TRANSPARENT = 0x00000020
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_LAYERED = 0x00080000
_WS_EX_NOACTIVATE = 0x08000000
_GA_ROOT = 2
_HWND_TOPMOST = -1
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOACTIVATE = 0x0010
_SWP_FRAMECHANGED = 0x0020
_SWP_SHOWWINDOW = 0x0040


def _ui_font_family() -> str:
    if sys.platform == "win32":
        return "Segoe UI"
    if sys.platform == "darwin":
        return "SF Pro Display"
    return "Ubuntu"


def _normalize_point(pos: Point | tuple[int, int] | None) -> Point:
    if pos is None:
        return Point(0, 0)
    if isinstance(pos, Point):
        return pos
    return Point(int(pos[0]), int(pos[1]))


def _get_work_area_for_point(root: tk.Misc, pt: Point) -> tuple[int, int, int, int]:
    """Resolve active monitor work area via screenqr.platform.dpi with safe fallback."""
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


def _win32_get_root_hwnd(widget: tk.Misc) -> int:
    """Resolve the true top-level Win32 HWND for a Tk Toplevel."""
    raw_hwnd = int(widget.winfo_id())
    if sys.platform != "win32":
        return raw_hwnd
    try:
        user32 = ctypes.windll.user32
        user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        user32.GetAncestor.restype = ctypes.c_void_p
        ancestor = user32.GetAncestor(ctypes.c_void_p(raw_hwnd), _GA_ROOT)
        return int(ancestor) if ancestor else raw_hwnd
    except Exception:
        return raw_hwnd


def _win32_apply_overlay_styles(
    widget: tk.Misc,
    *,
    click_through: bool = True,
    no_activate: bool = True,
    x: int | None = None,
    y: int | None = None,
    width: int | None = None,
    height: int | None = None,
    show: bool = False,
) -> bool:
    """Apply Win32 layered, click-through, toolwindow, no-activate styles and exact coords."""
    if sys.platform != "win32":
        return False
    try:
        user32 = ctypes.windll.user32
        hwnd = _win32_get_root_hwnd(widget)
        if not hwnd:
            return False

        is_64bit = ctypes.sizeof(ctypes.c_void_p) == 8
        if is_64bit and hasattr(user32, "GetWindowLongPtrW") and hasattr(user32, "SetWindowLongPtrW"):
            get_long = user32.GetWindowLongPtrW
            set_long = user32.SetWindowLongPtrW
            long_type = ctypes.c_ssize_t
        else:
            get_long = user32.GetWindowLongW
            set_long = user32.SetWindowLongW
            long_type = ctypes.c_long

        get_long.argtypes = [ctypes.c_void_p, ctypes.c_int]
        get_long.restype = long_type
        set_long.argtypes = [ctypes.c_void_p, ctypes.c_int, long_type]
        set_long.restype = long_type

        ex_style = int(get_long(ctypes.c_void_p(hwnd), _GWL_EXSTYLE))
        ex_style |= _WS_EX_LAYERED | _WS_EX_TOOLWINDOW | _WS_EX_TOPMOST
        if click_through:
            ex_style |= _WS_EX_TRANSPARENT
        if no_activate:
            ex_style |= _WS_EX_NOACTIVATE
        set_long(ctypes.c_void_p(hwnd), _GWL_EXSTYLE, ex_style)

        flags = _SWP_NOACTIVATE | _SWP_FRAMECHANGED
        if show:
            flags |= _SWP_SHOWWINDOW
        pos_x = 0 if x is None else int(x)
        pos_y = 0 if y is None else int(y)
        pos_w = 0 if width is None else int(width)
        pos_h = 0 if height is None else int(height)
        if x is None or y is None:
            flags |= _SWP_NOMOVE
        if width is None or height is None:
            flags |= _SWP_NOSIZE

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
            pos_x,
            pos_y,
            pos_w,
            pos_h,
            flags,
        )
        return True
    except Exception:
        return False


def _configure_transparent_window(win: tk.Toplevel) -> str:
    """Configure borderless transparent topmost window cross-OS and return canvas bg color."""
    win.overrideredirect(True)
    try:
        win.attributes("-topmost", True)
    except tk.TclError:
        pass

    if sys.platform == "win32":
        try:
            win.configure(bg=TRANSPARENT_KEY)
            win.attributes("-transparentcolor", TRANSPARENT_KEY)
            return TRANSPARENT_KEY
        except tk.TclError:
            win.configure(bg=SURFACE_BG)
            return SURFACE_BG

    if sys.platform == "darwin":
        try:
            win.attributes("-transparent", True)
            win.configure(bg="systemTransparent")
            return "systemTransparent"
        except tk.TclError:
            try:
                win.attributes("-alpha", 0.85)
            except tk.TclError:
                pass
            win.configure(bg=SURFACE_BG)
            return SURFACE_BG

    # Linux / other X11/Wayland compositors: graceful translucent fallback
    try:
        win.attributes("-type", "splash")
    except tk.TclError:
        pass
    try:
        win.attributes("-alpha", 0.85)
    except tk.TclError:
        pass
    win.configure(bg=SURFACE_BG)
    return SURFACE_BG


def _set_geometry_virtual(win: tk.Toplevel, x: int, y: int, width: int, height: int) -> None:
    """Apply virtual screen geometry safely, handling negative multi-monitor offsets."""
    w = max(1, int(width))
    h = max(1, int(height))
    xi = int(x)
    yi = int(y)
    # In Tk, "+-100" anchors relative to primary origin (negative left monitor),
    # whereas "-100" anchors relative to right edge.
    try:
        win.geometry(f"{w}x{h}+{xi}+{yi}")
    except tk.TclError:
        win.geometry(f"{w}x{h}+{max(0, xi)}+{max(0, yi)}")


def _draw_rounded_rect(
    canvas: tk.Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    radius: float,
    *,
    fill: str,
    outline: str = "",
    width: float = 1.0,
    tags: str | tuple[str, ...] = (),
) -> int:
    """Draw a smooth rounded rectangle polygon on a Tkinter Canvas."""
    r = max(0.0, min(radius, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    pts = [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1,
    ]
    return canvas.create_polygon(
        pts,
        smooth=True,
        splinesteps=12,
        fill=fill,
        outline=outline,
        width=width,
        tags=tags,
    )


class _DetectionOverlayItem:
    """Internal state for one detected QR bounding-box overlay window."""

    __slots__ = (
        "window",
        "canvas",
        "detection",
        "win_x",
        "win_y",
        "win_w",
        "win_h",
        "box_x1",
        "box_y1",
        "box_x2",
        "box_y2",
        "is_selected",
        "scan_band_ids",
    )

    def __init__(
        self,
        window: tk.Toplevel,
        canvas: tk.Canvas,
        detection: QRDetection,
        win_x: int,
        win_y: int,
        win_w: int,
        win_h: int,
        box_x1: int,
        box_y1: int,
        box_x2: int,
        box_y2: int,
        is_selected: bool,
    ) -> None:
        self.window = window
        self.canvas = canvas
        self.detection = detection
        self.win_x = win_x
        self.win_y = win_y
        self.win_w = win_w
        self.win_h = win_h
        self.box_x1 = box_x1
        self.box_y1 = box_y1
        self.box_x2 = box_x2
        self.box_y2 = box_y2
        self.is_selected = is_selected
        self.scan_band_ids: list[int] = []


class LaserOverlay:
    """Click-through laser detection highlight and Hold-to-Scan radar reticle.

    Parameters
    ----------
    tk_root:
        Main Tk root window (owns event loop and timers).
    lang:
        Optional UI language ("ru" or "en") for radar pulse label.
    """

    def __init__(self, tk_root: tk.Misc, lang: str = "ru") -> None:
        self.tk_root = tk_root
        self.lang = "en" if str(lang).lower().startswith("en") else "ru"
        self._font_family = _ui_font_family()

        # Active flash detection overlays
        self._flash_items: list[_DetectionOverlayItem] = []
        self._flash_anim_after_id: str | None = None
        self._flash_hide_after_id: str | None = None
        self._flash_started_at: float = 0.0
        self._flash_duration_ms: int = 1100

        # Active Hold-to-Scan radar reticle
        self._radar_window: tk.Toplevel | None = None
        self._radar_canvas: tk.Canvas | None = None
        self._radar_after_id: str | None = None
        self._radar_phase: float = 0.0
        self._radar_text: str = ""
        self._radar_w: int = 216
        self._radar_h: int = 44

    def set_language(self, lang: str) -> None:
        self.lang = "en" if str(lang).lower().startswith("en") else "ru"

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def flash_detections(
        self,
        detections: Sequence[QRDetection],
        duration_ms: int = 1100,
        selected_index: int = 0,
    ) -> None:
        """Flash crisp click-through emerald corner brackets over detected QR bboxes."""
        self._clear_flash_overlays()
        if not detections:
            return

        duration = max(250, int(duration_ms))
        self._flash_duration_ms = duration
        self._flash_started_at = time.perf_counter()
        multi = len(detections) > 1
        sel_idx = max(0, min(int(selected_index), len(detections) - 1))

        for idx, det in enumerate(detections):
            item = self._create_detection_window(
                det=det,
                index=idx,
                is_selected=(idx == sel_idx),
                show_badge=multi,
            )
            if item is not None:
                self._flash_items.append(item)

        if not self._flash_items:
            return

        self._schedule_flash_frame()
        try:
            self._flash_hide_after_id = self.tk_root.after(
                duration, self._clear_flash_overlays
            )
        except tk.TclError:
            self._flash_hide_after_id = None

    def show_radar_pulse(
        self,
        cursor_pos: Point | tuple[int, int],
        active: bool = True,
        text: str | None = None,
    ) -> None:
        """Show, move, or hide floating translucent Hold-to-Scan radar reticle near cursor."""
        if not active:
            self._clear_radar()
            return

        pt = _normalize_point(cursor_pos)
        label = text if text is not None else (
            "Scanning..." if self.lang == "en" else "Сканирую экран..."
        )
        self._radar_text = label

        # Dynamic width based on label length so RU/EN never truncates
        self._radar_w = max(188, min(280, 58 + len(label) * 8))
        self._radar_h = 44

        pos_x, pos_y = self._compute_radar_position(pt, self._radar_w, self._radar_h)

        if self._radar_window is not None:
            try:
                if self._radar_window.winfo_exists():
                    if self._radar_canvas is not None:
                        self._radar_canvas.configure(
                            width=self._radar_w, height=self._radar_h
                        )
                    _set_geometry_virtual(
                        self._radar_window, pos_x, pos_y, self._radar_w, self._radar_h
                    )
                    _win32_apply_overlay_styles(
                        self._radar_window,
                        click_through=True,
                        no_activate=True,
                        x=pos_x,
                        y=pos_y,
                        width=self._radar_w,
                        height=self._radar_h,
                        show=False,
                    )
                    self._render_radar_frame()
                    return
            except tk.TclError:
                self._clear_radar()

        try:
            win = tk.Toplevel(self.tk_root)
            win.withdraw()
            canvas_bg = _configure_transparent_window(win)
            canvas = tk.Canvas(
                win,
                width=self._radar_w,
                height=self._radar_h,
                bg=canvas_bg,
                highlightthickness=0,
                bd=0,
            )
            canvas.pack(fill="both", expand=True)

            _set_geometry_virtual(win, pos_x, pos_y, self._radar_w, self._radar_h)
            win.update_idletasks()
            _win32_apply_overlay_styles(
                win,
                click_through=True,
                no_activate=True,
                x=pos_x,
                y=pos_y,
                width=self._radar_w,
                height=self._radar_h,
                show=False,
            )
            try:
                win.attributes("-alpha", 0.94)
            except tk.TclError:
                pass
            win.deiconify()
            _win32_apply_overlay_styles(
                win,
                click_through=True,
                no_activate=True,
                x=pos_x,
                y=pos_y,
                width=self._radar_w,
                height=self._radar_h,
                show=True,
            )

            self._radar_window = win
            self._radar_canvas = canvas
            self._radar_phase = 0.0
            self._render_radar_frame()
            self._schedule_radar_tick()
        except tk.TclError:
            self._clear_radar()

    def hide(self) -> None:
        """Immediately clean up all overlay windows and pending timers safely."""
        self._clear_flash_overlays()
        self._clear_radar()

    # ------------------------------------------------------------------
    # Detection Overlay Construction & Shimmer Animation
    # ------------------------------------------------------------------

    def _create_detection_window(
        self,
        det: QRDetection,
        index: int,
        is_selected: bool,
        show_badge: bool,
    ) -> _DetectionOverlayItem | None:
        bbox: BoundingBox = det.bbox
        bw = max(24, int(bbox.width))
        bh = max(24, int(bbox.height))

        pad_side = 18
        pad_top = 34 if show_badge else 18
        pad_bottom = 18

        win_x = int(bbox.x) - pad_side
        win_y = int(bbox.y) - pad_top
        win_w = bw + pad_side * 2
        win_h = bh + pad_top + pad_bottom

        box_x1 = pad_side
        box_y1 = pad_top
        box_x2 = pad_side + bw
        box_y2 = pad_top + bh

        try:
            win = tk.Toplevel(self.tk_root)
            win.withdraw()
            canvas_bg = _configure_transparent_window(win)

            canvas = tk.Canvas(
                win,
                width=win_w,
                height=win_h,
                bg=canvas_bg,
                highlightthickness=0,
                bd=0,
            )
            canvas.pack(fill="both", expand=True)

            self._draw_detection_chrome(
                canvas=canvas,
                det=det,
                win_x=win_x,
                win_y=win_y,
                box_x1=box_x1,
                box_y1=box_y1,
                box_x2=box_x2,
                box_y2=box_y2,
                index=index,
                is_selected=is_selected,
                show_badge=show_badge,
            )

            _set_geometry_virtual(win, win_x, win_y, win_w, win_h)
            win.update_idletasks()
            _win32_apply_overlay_styles(
                win,
                click_through=True,
                no_activate=True,
                x=win_x,
                y=win_y,
                width=win_w,
                height=win_h,
                show=False,
            )
            win.deiconify()
            _win32_apply_overlay_styles(
                win,
                click_through=True,
                no_activate=True,
                x=win_x,
                y=win_y,
                width=win_w,
                height=win_h,
                show=True,
            )
            return _DetectionOverlayItem(
                window=win,
                canvas=canvas,
                detection=det,
                win_x=win_x,
                win_y=win_y,
                win_w=win_w,
                win_h=win_h,
                box_x1=box_x1,
                box_y1=box_y1,
                box_x2=box_x2,
                box_y2=box_y2,
                is_selected=is_selected,
            )
        except tk.TclError:
            return None

    def _draw_detection_chrome(
        self,
        *,
        canvas: tk.Canvas,
        det: QRDetection,
        win_x: int,
        win_y: int,
        box_x1: int,
        box_y1: int,
        box_x2: int,
        box_y2: int,
        index: int,
        is_selected: bool,
        show_badge: bool,
    ) -> None:
        bw = max(1, box_x2 - box_x1)
        bh = max(1, box_y2 - box_y1)
        arm = max(12, min(34, int(min(bw, bh) * 0.28)))

        primary = EMERALD if is_selected else CYAN
        bright = EMERALD_BRIGHT if is_selected else CYAN_BRIGHT
        dim = EMERALD_DIM if is_selected else CYAN_DIM
        glow = EMERALD_GLOW if is_selected else CYAN_GLOW

        # Subtle perimeter frame
        canvas.create_rectangle(
            box_x1,
            box_y1,
            box_x2,
            box_y2,
            outline=dim,
            width=1,
            dash=(4, 4),
        )

        # Optional rotated polygon outline when decoder supplied 4+ corner points
        if det.polygon and len(det.polygon) >= 3:
            poly_coords: list[float] = []
            for p in det.polygon:
                poly_coords.extend([p.x - win_x, p.y - win_y])
            canvas.create_polygon(
                poly_coords,
                fill="",
                outline=primary if is_selected else dim,
                width=1.5 if is_selected else 1.0,
            )

        # Outer halo brackets + crisp inner laser brackets at all 4 corners
        corners = [
            # Top-left
            (box_x1, box_y1 + arm, box_x1, box_y1, box_x1 + arm, box_y1),
            # Top-right
            (box_x2 - arm, box_y1, box_x2, box_y1, box_x2, box_y1 + arm),
            # Bottom-right
            (box_x2, box_y2 - arm, box_x2, box_y2, box_x2 - arm, box_y2),
            # Bottom-left
            (box_x1 + arm, box_y2, box_x1, box_y2, box_x1, box_y2 - arm),
        ]
        for coords in corners:
            canvas.create_line(
                *coords,
                fill=glow,
                width=7 if is_selected else 5,
                capstyle="round",
                joinstyle="round",
            )
            canvas.create_line(
                *coords,
                fill=primary,
                width=3.5 if is_selected else 2.5,
                capstyle="round",
                joinstyle="round",
            )
            canvas.create_line(
                *coords,
                fill=bright,
                width=1.2,
                capstyle="round",
                joinstyle="round",
            )

        # Tiny corner reticle anchor dots on selected box
        if is_selected:
            dot_r = 2.5
            for cx, cy in (
                (box_x1, box_y1),
                (box_x2, box_y1),
                (box_x2, box_y2),
                (box_x1, box_y2),
            ):
                canvas.create_oval(
                    cx - dot_r,
                    cy - dot_r,
                    cx + dot_r,
                    cy + dot_r,
                    fill=CYAN_BRIGHT,
                    outline="",
                )

        # Numbered badge (#1, #2, ...) when multiple QR codes are detected
        if show_badge:
            badge_text = f"#{index + 1}"
            badge_w = max(32, 16 + len(badge_text) * 8)
            badge_h = 22
            bx1 = box_x1
            by1 = max(2, box_y1 - badge_h - 6)
            bx2 = bx1 + badge_w
            by2 = by1 + badge_h

            _draw_rounded_rect(
                canvas,
                bx1,
                by1,
                bx2,
                by2,
                radius=7,
                fill=SURFACE_BG if is_selected else CARD_BG,
                outline=primary,
                width=1.5,
            )
            canvas.create_text(
                (bx1 + bx2) / 2,
                (by1 + by2) / 2,
                text=badge_text,
                fill=TEXT_PRIMARY if is_selected else CYAN_BRIGHT,
                font=(self._font_family, 9, "bold"),
            )

    def _schedule_flash_frame(self) -> None:
        if not self._flash_items:
            return

        elapsed_ms = (time.perf_counter() - self._flash_started_at) * 1000.0
        progress = min(1.0, max(0.0, elapsed_ms / max(1.0, float(self._flash_duration_ms))))

        # Smooth ping-pong scanline sweep (0 -> 1 -> 0)
        sweep = 1.0 - abs(2.0 * ((progress * 1.4) % 1.0) - 1.0)
        # Smooth ease-in-out
        sweep = sweep * sweep * (3.0 - 2.0 * sweep)

        # Gentle fade-out in final 28% of duration
        alpha = 1.0
        if progress > 0.72:
            alpha = max(0.05, 1.0 - (progress - 0.72) / 0.28)

        alive_items: list[_DetectionOverlayItem] = []
        for item in self._flash_items:
            try:
                if not item.window.winfo_exists():
                    continue
                self._update_scanline(item, sweep)
                if alpha < 0.99:
                    try:
                        item.window.attributes("-alpha", round(alpha, 3))
                    except tk.TclError:
                        pass
                alive_items.append(item)
            except tk.TclError:
                continue

        self._flash_items = alive_items
        if self._flash_items and progress < 1.0:
            try:
                self._flash_anim_after_id = self.tk_root.after(
                    30, self._schedule_flash_frame
                )
            except tk.TclError:
                self._flash_anim_after_id = None

    def _update_scanline(self, item: _DetectionOverlayItem, sweep: float) -> None:
        canvas = item.canvas
        for cid in item.scan_band_ids:
            try:
                canvas.delete(cid)
            except tk.TclError:
                pass
        item.scan_band_ids.clear()

        bh = item.box_y2 - item.box_y1
        if bh < 16:
            return

        y = item.box_y1 + 4 + sweep * max(1.0, bh - 8)
        x1 = item.box_x1 + 3
        x2 = item.box_x2 - 3
        if x2 <= x1:
            return

        halo_color = EMERALD_GLOW if item.is_selected else CYAN_GLOW
        mid_color = EMERALD if item.is_selected else CYAN_DIM
        core_color = CYAN_BRIGHT if item.is_selected else CYAN

        # Soft 3-layer laser shimmer line
        item.scan_band_ids.append(
            canvas.create_line(x1, y, x2, y, fill=halo_color, width=9)
        )
        item.scan_band_ids.append(
            canvas.create_line(x1, y, x2, y, fill=mid_color, width=3)
        )
        item.scan_band_ids.append(
            canvas.create_line(x1 + 4, y, x2 - 4, y, fill=core_color, width=1.2)
        )

    def _clear_flash_overlays(self) -> None:
        if self._flash_anim_after_id is not None:
            try:
                self.tk_root.after_cancel(self._flash_anim_after_id)
            except tk.TclError:
                pass
            self._flash_anim_after_id = None

        if self._flash_hide_after_id is not None:
            try:
                self.tk_root.after_cancel(self._flash_hide_after_id)
            except tk.TclError:
                pass
            self._flash_hide_after_id = None

        for item in self._flash_items:
            try:
                if item.window.winfo_exists():
                    item.window.destroy()
            except tk.TclError:
                pass
        self._flash_items.clear()

    # ------------------------------------------------------------------
    # Hold-to-Scan Radar Reticle
    # ------------------------------------------------------------------

    def _compute_radar_position(self, pt: Point, width: int, height: int) -> tuple[int, int]:
        wa_left, wa_top, wa_w, wa_h = _get_work_area_for_point(self.tk_root, pt)
        margin = 12
        offset = 22

        x = pt.x + offset
        y = pt.y + offset

        # Flip to left/above cursor if near right/bottom edge of work area
        if x + width + margin > wa_left + wa_w:
            x = pt.x - width - offset
        if y + height + margin > wa_top + wa_h:
            y = pt.y - height - offset

        x = max(wa_left + margin, min(x, wa_left + wa_w - width - margin))
        y = max(wa_top + margin, min(y, wa_top + wa_h - height - margin))
        return (int(x), int(y))

    def _render_radar_frame(self) -> None:
        canvas = self._radar_canvas
        if canvas is None:
            return
        try:
            canvas.delete("all")
        except tk.TclError:
            return

        w = self._radar_w
        h = self._radar_h
        phase = self._radar_phase

        # Dark-glass pill backdrop
        _draw_rounded_rect(
            canvas,
            1,
            1,
            w - 2,
            h - 2,
            radius=13,
            fill=SURFACE_BG,
            outline=EMERALD,
            width=1.4,
        )
        _draw_rounded_rect(
            canvas,
            3,
            3,
            w - 4,
            h - 4,
            radius=11,
            fill=CARD_BG,
            outline="",
            width=0,
        )

        # Animated radar reticle on the left
        cx = 23
        cy = h / 2.0
        base_r = 12.0

        # Static faint reticle ring
        canvas.create_oval(
            cx - base_r,
            cy - base_r,
            cx + base_r,
            cy + base_r,
            outline=EMERALD_GLOW,
            width=1.2,
        )

        # Expanding pulse ring
        pulse_t = (phase / (2.0 * math.pi)) % 1.0
        pulse_r = 3.5 + pulse_t * 10.5
        pulse_color = EMERALD if pulse_t < 0.55 else EMERALD_DIM
        canvas.create_oval(
            cx - pulse_r,
            cy - pulse_r,
            cx + pulse_r,
            cy + pulse_r,
            outline=pulse_color,
            width=1.5,
        )

        # Rotating cyan sweep arc
        start_deg = (math.degrees(phase) * 2.0) % 360.0
        canvas.create_arc(
            cx - base_r,
            cy - base_r,
            cx + base_r,
            cy + base_r,
            start=start_deg,
            extent=95,
            style="arc",
            outline=CYAN,
            width=2.0,
        )

        # Solid emerald core dot
        canvas.create_oval(
            cx - 3.2,
            cy - 3.2,
            cx + 3.2,
            cy + 3.2,
            fill=EMERALD_BRIGHT,
            outline="",
        )

        # Status text
        canvas.create_text(
            44,
            cy,
            anchor="w",
            text=self._radar_text,
            fill=TEXT_PRIMARY,
            font=(self._font_family, 10, "bold"),
        )

    def _schedule_radar_tick(self) -> None:
        if self._radar_window is None:
            return
        try:
            if not self._radar_window.winfo_exists():
                self._clear_radar()
                return
            self._radar_phase = (self._radar_phase + 0.24) % (2.0 * math.pi)
            self._render_radar_frame()
            self._radar_after_id = self.tk_root.after(40, self._schedule_radar_tick)
        except tk.TclError:
            self._clear_radar()

    def _clear_radar(self) -> None:
        if self._radar_after_id is not None:
            try:
                self.tk_root.after_cancel(self._radar_after_id)
            except tk.TclError:
                pass
            self._radar_after_id = None

        if self._radar_window is not None:
            try:
                if self._radar_window.winfo_exists():
                    self._radar_window.destroy()
            except tk.TclError:
                pass
        self._radar_window = None
        self._radar_canvas = None
