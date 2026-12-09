"""Quiet Glass click-through laser detection ticks and Hold-to-Scan radar pill.

Draws surgical 2px emerald corner ticks positioned in virtual screen coordinates
over detected QR codes with smooth opacity fade, plus a minimalist compact
Hold-to-Scan status pill with a quiet pulsing emerald dot and native Windows 11
DWM rounded corners. Zero focus steal, click-through across all monitors.
"""

from __future__ import annotations

import ctypes
import math
import sys
import time
import tkinter as tk
from tkinter import font as tkfont
from typing import Sequence

from screenqr.contracts import BoundingBox, MonitorInfo, Point, QRDetection
from screenqr.ui.theme import (
    apply_native_window_chrome,
    blend_hex,
    draw_rounded_rect,
    get_palette,
    ui_font,
)

# Near-black transparency colorkey used on Windows (-transparentcolor) for corner ticks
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
    layered: bool = True,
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
        if (
            is_64bit
            and hasattr(user32, "GetWindowLongPtrW")
            and hasattr(user32, "SetWindowLongPtrW")
        ):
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
        ex_style |= _WS_EX_TOOLWINDOW | _WS_EX_TOPMOST
        if layered:
            ex_style |= _WS_EX_LAYERED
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


def _configure_transparent_window(win: tk.Toplevel, fallback_bg: str) -> str:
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
            win.configure(bg=fallback_bg)
            return fallback_bg

    if sys.platform == "darwin":
        try:
            win.attributes("-transparent", True)
            win.configure(bg="systemTransparent")
            return "systemTransparent"
        except tk.TclError:
            try:
                win.attributes("-alpha", 0.90)
            except tk.TclError:
                pass
            win.configure(bg=fallback_bg)
            return fallback_bg

    try:
        win.attributes("-type", "splash")
    except tk.TclError:
        pass
    try:
        win.attributes("-alpha", 0.90)
    except tk.TclError:
        pass
    win.configure(bg=fallback_bg)
    return fallback_bg


def _set_geometry_virtual(win: tk.Toplevel, x: int, y: int, width: int, height: int) -> None:
    """Apply virtual screen geometry safely, handling negative multi-monitor offsets."""
    w = max(1, int(width))
    h = max(1, int(height))
    xi = int(x)
    yi = int(y)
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
    """Draw a crisp circular-corner rounded rectangle on a Tkinter Canvas."""
    return draw_rounded_rect(
        canvas,
        x1,
        y1,
        x2,
        y2,
        radius,
        fill=fill,
        outline=outline,
        width=width,
        tags=tags,
    )


class _DetectionOverlayItem:
    """Internal state for one detected QR corner-tick overlay window."""

    __slots__ = (
        "window",
        "canvas",
        "detection",
        "win_x",
        "win_y",
        "win_w",
        "win_h",
        "is_selected",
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
        is_selected: bool,
    ) -> None:
        self.window = window
        self.canvas = canvas
        self.detection = detection
        self.win_x = win_x
        self.win_y = win_y
        self.win_w = win_w
        self.win_h = win_h
        self.is_selected = is_selected


class LaserOverlay:
    """Quiet Glass click-through QR corner ticks and Hold-to-Scan radar pill.

    Parameters
    ----------
    tk_root:
        Main Tk root window (owns event loop and timers).
    lang:
        Optional UI language ("ru" or "en") for radar pulse label.
    theme:
        Optional theme name ("dark" or "light").
    """

    def __init__(self, tk_root: tk.Misc, lang: str = "ru", theme: str = "dark") -> None:
        self.tk_root = tk_root
        self.lang = "en" if str(lang).lower().startswith("en") else "ru"
        self.theme = "light" if str(theme).lower() == "light" else "dark"

        # Active flash detection overlays
        self._flash_items: list[_DetectionOverlayItem] = []
        self._flash_anim_after_id: str | None = None
        self._flash_hide_after_id: str | None = None
        self._flash_started_at: float = 0.0
        self._flash_duration_ms: int = 1100

        # Active Hold-to-Scan radar pill
        self._radar_window: tk.Toplevel | None = None
        self._radar_dot_canvas: tk.Canvas | None = None
        self._radar_label: tk.Label | None = None
        self._radar_after_id: str | None = None
        self._radar_phase: float = 0.0
        self._radar_text: str = ""
        self._radar_w: int = 148
        self._radar_h: int = 34

    def set_language(self, lang: str) -> None:
        self.lang = "en" if str(lang).lower().startswith("en") else "ru"

    def set_theme(self, theme: str) -> None:
        self.theme = "light" if str(theme).lower() == "light" else "dark"

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def flash_detections(
        self,
        detections: Sequence[QRDetection],
        duration_ms: int = 1100,
        selected_index: int = 0,
    ) -> None:
        """Flash surgical 2px emerald corner ticks over detected QR bboxes."""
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
        """Show, move, or hide minimalist Hold-to-Scan radar pill near cursor."""
        if not active:
            self._clear_radar()
            return

        pt = _normalize_point(cursor_pos)
        label = (
            text
            if text is not None
            else ("Scanning..." if self.lang == "en" else "Сканирую...")
        )
        self._radar_text = label

        pal = get_palette(self.theme)
        label_font = ui_font(9, "normal")
        self._radar_w = self._measure_radar_width(label, label_font)
        self._radar_h = 34

        pos_x, pos_y = self._compute_radar_position(pt, self._radar_w, self._radar_h)

        if self._radar_window is not None:
            try:
                if self._radar_window.winfo_exists():
                    if self._radar_label is not None:
                        self._radar_label.configure(text=label)
                    _set_geometry_virtual(
                        self._radar_window, pos_x, pos_y, self._radar_w, self._radar_h
                    )
                    _win32_apply_overlay_styles(
                        self._radar_window,
                        click_through=True,
                        no_activate=True,
                        layered=True,
                        x=pos_x,
                        y=pos_y,
                        width=self._radar_w,
                        height=self._radar_h,
                        show=False,
                    )
                    self._render_radar_dot()
                    return
            except tk.TclError:
                self._clear_radar()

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
                padx=12,
                pady=6,
            )
            shell.pack(fill="both", expand=True, padx=1, pady=1)

            dot_canvas = tk.Canvas(
                shell,
                width=16,
                height=16,
                bg=pal["bg_surface"],
                highlightthickness=0,
                bd=0,
            )
            dot_canvas.pack(side="left", padx=(0, 8))

            lbl = tk.Label(
                shell,
                text=label,
                fg=pal["text_primary"],
                bg=pal["bg_surface"],
                font=label_font,
                anchor="w",
            )
            lbl.pack(side="left")

            win.update_idletasks()
            req_w = max(self._radar_w, int(win.winfo_reqwidth()) + 4)
            req_h = max(self._radar_h, int(win.winfo_reqheight()))
            self._radar_w = req_w
            self._radar_h = req_h
            pos_x, pos_y = self._compute_radar_position(pt, req_w, req_h)

            _set_geometry_virtual(win, pos_x, pos_y, req_w, req_h)
            win.update_idletasks()
            apply_native_window_chrome(
                win,
                self.theme,
                rounded=True,
                border=True,
                caption_color=pal["bg_surface"],
            )
            _win32_apply_overlay_styles(
                win,
                click_through=True,
                no_activate=True,
                layered=True,
                x=pos_x,
                y=pos_y,
                width=req_w,
                height=req_h,
                show=False,
            )
            try:
                win.attributes("-alpha", 0.96)
            except tk.TclError:
                pass
            win.deiconify()
            apply_native_window_chrome(
                win,
                self.theme,
                rounded=True,
                border=True,
                caption_color=pal["bg_surface"],
            )
            _win32_apply_overlay_styles(
                win,
                click_through=True,
                no_activate=True,
                layered=True,
                x=pos_x,
                y=pos_y,
                width=req_w,
                height=req_h,
                show=True,
            )

            self._radar_window = win
            self._radar_dot_canvas = dot_canvas
            self._radar_label = lbl
            self._radar_phase = 0.0
            self._render_radar_dot()
            self._schedule_radar_tick()
        except tk.TclError:
            self._clear_radar()

    def hide(self) -> None:
        """Immediately clean up all overlay windows and pending timers safely."""
        self._clear_flash_overlays()
        self._clear_radar()

    # ------------------------------------------------------------------
    # Detection Overlay Construction & Smooth Fade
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

        pad_side = 10
        pad_top = 28 if show_badge else 10
        pad_bottom = 10

        win_x = int(bbox.x) - pad_side
        win_y = int(bbox.y) - pad_top
        win_w = bw + pad_side * 2
        win_h = bh + pad_top + pad_bottom

        box_x1 = pad_side
        box_y1 = pad_top
        box_x2 = pad_side + bw
        box_y2 = pad_top + bh

        pal = get_palette(self.theme)

        try:
            win = tk.Toplevel(self.tk_root)
            win.withdraw()
            canvas_bg = _configure_transparent_window(win, pal["bg_canvas"])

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
                layered=True,
                x=win_x,
                y=win_y,
                width=win_w,
                height=win_h,
                show=False,
            )
            try:
                win.attributes("-alpha", 0.96)
            except tk.TclError:
                pass
            win.deiconify()
            _win32_apply_overlay_styles(
                win,
                click_through=True,
                no_activate=True,
                layered=True,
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
                is_selected=is_selected,
            )
        except tk.TclError:
            return None

    def _draw_detection_chrome(
        self,
        *,
        canvas: tk.Canvas,
        box_x1: int,
        box_y1: int,
        box_x2: int,
        box_y2: int,
        index: int,
        is_selected: bool,
        show_badge: bool,
    ) -> None:
        pal = get_palette(self.theme)
        bw = max(1, box_x2 - box_x1)
        bh = max(1, box_y2 - box_y1)
        arm = max(10, min(22, int(min(bw, bh) * 0.22)))

        tick_color = pal["laser_primary"] if is_selected else pal["laser_secondary"]
        tick_width = 2.0 if is_selected else 1.5

        # Surgical 2px corner ticks (no loud boxes or glow halos)
        corners = [
            (box_x1, box_y1 + arm, box_x1, box_y1, box_x1 + arm, box_y1),
            (box_x2 - arm, box_y1, box_x2, box_y1, box_x2, box_y1 + arm),
            (box_x2, box_y2 - arm, box_x2, box_y2, box_x2 - arm, box_y2),
            (box_x1 + arm, box_y2, box_x1, box_y2, box_x1, box_y2 - arm),
        ]
        for coords in corners:
            canvas.create_line(
                *coords,
                fill=tick_color,
                width=tick_width,
                capstyle="round",
                joinstyle="miter",
            )

        # Tiny quiet monochrome #1/#2 pill ONLY when multiple QR codes are detected
        if show_badge:
            badge_text = f"#{index + 1}"
            badge_w = max(26, 12 + len(badge_text) * 7)
            badge_h = 19
            bx1 = box_x1
            by1 = max(2, box_y1 - badge_h - 5)
            bx2 = bx1 + badge_w
            by2 = by1 + badge_h

            if is_selected:
                fill = pal["cta_bg"]
                outline = pal["cta_bg"]
                fg = pal["cta_text"]
            else:
                fill = pal["bg_surface"]
                outline = pal["border_subtle"]
                fg = pal["text_secondary"]

            _draw_rounded_rect(
                canvas,
                bx1,
                by1,
                bx2,
                by2,
                radius=6,
                fill=fill,
                outline=outline,
                width=1.0,
            )
            canvas.create_text(
                (bx1 + bx2) / 2.0,
                (by1 + by2) / 2.0,
                text=badge_text,
                fill=fg,
                font=ui_font(8, "bold"),
            )

    def _schedule_flash_frame(self) -> None:
        if not self._flash_items:
            return

        elapsed_ms = (time.perf_counter() - self._flash_started_at) * 1000.0
        progress = min(1.0, max(0.0, elapsed_ms / max(1.0, float(self._flash_duration_ms))))

        # Hold cleanly, then smooth ease-out fade in final 35% of duration
        alpha = 0.96
        if progress > 0.65:
            t = (progress - 0.65) / 0.35
            eased = 1.0 - (1.0 - t) * (1.0 - t)
            alpha = max(0.04, 0.96 * (1.0 - eased))

        alive_items: list[_DetectionOverlayItem] = []
        for item in self._flash_items:
            try:
                if not item.window.winfo_exists():
                    continue
                if alpha < 0.95:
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
                    33, self._schedule_flash_frame
                )
            except tk.TclError:
                self._flash_anim_after_id = None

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
    # Hold-to-Scan Minimalist Radar Pill
    # ------------------------------------------------------------------

    def _measure_radar_width(self, label: str, font_spec: tuple[Any, ...]) -> int:
        try:
            f = tkfont.Font(root=self.tk_root, font=font_spec)
            text_w = int(f.measure(label))
            return max(124, min(260, text_w + 54))
        except Exception:
            return max(128, min(260, 54 + len(label) * 8))

    def _compute_radar_position(self, pt: Point, width: int, height: int) -> tuple[int, int]:
        wa_left, wa_top, wa_w, wa_h = _get_work_area_for_point(self.tk_root, pt)
        margin = 12
        offset = 20

        x = pt.x + offset
        y = pt.y + offset

        if x + width + margin > wa_left + wa_w:
            x = pt.x - width - offset
        if y + height + margin > wa_top + wa_h:
            y = pt.y - height - offset

        x = max(wa_left + margin, min(x, wa_left + wa_w - width - margin))
        y = max(wa_top + margin, min(y, wa_top + wa_h - height - margin))
        return (int(x), int(y))

    def _render_radar_dot(self) -> None:
        canvas = self._radar_dot_canvas
        if canvas is None:
            return
        try:
            canvas.delete("all")
        except tk.TclError:
            return

        pal = get_palette(self.theme)
        cx, cy = 8.0, 8.0
        pulse = 0.5 + 0.5 * math.sin(self._radar_phase)

        # Quiet breathing halo ring
        ring_r = 4.2 + pulse * 2.8
        ring_color = blend_hex(pal["bg_surface"], pal["accent_success"], 0.22 + 0.35 * (1.0 - pulse))
        canvas.create_oval(
            cx - ring_r,
            cy - ring_r,
            cx + ring_r,
            cy + ring_r,
            fill="",
            outline=ring_color,
            width=1.2,
        )

        # Core 6px emerald status dot
        dot_r = 2.8 + pulse * 0.5
        canvas.create_oval(
            cx - dot_r,
            cy - dot_r,
            cx + dot_r,
            cy + dot_r,
            fill=pal["accent_success"],
            outline="",
        )

    def _schedule_radar_tick(self) -> None:
        if self._radar_window is None:
            return
        try:
            if not self._radar_window.winfo_exists():
                self._clear_radar()
                return
            self._radar_phase = (self._radar_phase + 0.22) % (2.0 * math.pi)
            self._render_radar_dot()
            self._radar_after_id = self.tk_root.after(45, self._schedule_radar_tick)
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
        self._radar_dot_canvas = None
        self._radar_label = None
