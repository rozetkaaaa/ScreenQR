"""Quiet Glass frozen-screen RegionSnipOverlay for precision QR region selection.

Freezes the captured virtual-desktop CaptureFrame under a calm obsidian scrim
(#050608), renders subtle monochrome hairlines, lets the user drag an ultra-crisp
1px white (#F3F4F6) selection frame with delicate corner ticks and a compact
monochrome W × H pill, and maps the chosen rectangle back into exact virtual
screen BoundingBox coordinates.
"""

from __future__ import annotations

import ctypes
import sys
import time
import tkinter as tk
from tkinter import font as tkfont
from typing import Any, Callable

import numpy as np
from PIL import Image, ImageTk

from screenqr.contracts import BoundingBox, CaptureFrame, MonitorInfo
from screenqr.ui.theme import draw_rounded_rect, get_palette, ui_font

# Win32 positioning constants
_GA_ROOT = 2
_HWND_TOPMOST = -1
_SWP_FRAMECHANGED = 0x0020
_SWP_SHOWWINDOW = 0x0040

# Calm obsidian scrim RGB (#050608)
_SCRIM_HEX = "#050608"
_SCRIM_RGB = (5, 6, 8)


def _set_geometry_virtual(win: tk.Toplevel, x: int, y: int, width: int, height: int) -> None:
    w = max(1, int(width))
    h = max(1, int(height))
    xi = int(x)
    yi = int(y)
    try:
        win.geometry(f"{w}x{h}+{xi}+{yi}")
    except tk.TclError:
        win.geometry(f"{w}x{h}+{max(0, xi)}+{max(0, yi)}")


def _win32_position_fullscreen(win: tk.Toplevel, x: int, y: int, width: int, height: int) -> None:
    """Position fullscreen snip window at exact signed virtual desktop coords on Windows."""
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
            _SWP_SHOWWINDOW | _SWP_FRAMECHANGED,
        )
    except Exception:
        pass


def local_rect_to_virtual_bbox(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    frame: CaptureFrame,
    *,
    canvas_width: int | None = None,
    canvas_height: int | None = None,
) -> BoundingBox:
    """Map canvas-local selection coordinates back into exact virtual screen BoundingBox."""
    frame_w = max(1, int(frame.width))
    frame_h = max(1, int(frame.height))
    cw = max(1, int(canvas_width)) if canvas_width else frame_w
    ch = max(1, int(canvas_height)) if canvas_height else frame_h

    sx = frame_w / float(cw)
    sy = frame_h / float(ch)

    lx1 = int(round(min(x1, x2) * sx))
    ly1 = int(round(min(y1, y2) * sy))
    lx2 = int(round(max(x1, x2) * sx))
    ly2 = int(round(max(y1, y2) * sy))

    lx1 = max(0, min(lx1, frame_w))
    ly1 = max(0, min(ly1, frame_h))
    lx2 = max(0, min(lx2, frame_w))
    ly2 = max(0, min(ly2, frame_h))

    return BoundingBox(
        x=int(frame.origin_x) + lx1,
        y=int(frame.origin_y) + ly1,
        width=max(0, lx2 - lx1),
        height=max(0, ly2 - ly1),
    )


def _dim_frame_rgb(image: np.ndarray, brightness: float = 0.50) -> np.ndarray:
    """Blend RGB frame smoothly toward calm obsidian scrim (#050608) using integer math."""
    arr = np.asarray(image)
    if arr.ndim == 2:
        arr = np.stack([arr, arr, arr], axis=-1)
    elif arr.shape[2] > 3:
        arr = arr[:, :, :3]
    keep = max(0, min(256, int(round(brightness * 256))))
    inv = 256 - keep
    scrim = np.array(_SCRIM_RGB, dtype=np.uint16).reshape((1, 1, 3))
    dimmed = (arr.astype(np.uint16) * keep + scrim * inv) >> 8
    return np.ascontiguousarray(dimmed.astype(np.uint8))


def _draw_rounded_pill(
    canvas: tk.Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    radius: float,
    *,
    fill: str,
    outline: str,
    width: float = 1.0,
    tags: str | tuple[str, ...] = (),
) -> int:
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


class RegionSnipOverlay:
    """Minimalist Quiet Glass frozen-desktop region snip overlay."""

    MIN_SELECTION_PX = 8
    DIM_BRIGHTNESS = 0.50  # Calm obsidian scrim blend

    def __init__(self, tk_root: tk.Misc, lang: str = "ru", theme: str = "dark") -> None:
        self.tk_root = tk_root
        self.lang = "en" if str(lang).lower().startswith("en") else "ru"
        self.theme = "light" if str(theme).lower() == "light" else "dark"

        self._window: tk.Toplevel | None = None
        self._canvas: tk.Canvas | None = None
        self._frame: CaptureFrame | None = None
        self._on_selected: Callable[[BoundingBox], Any] | None = None
        self._on_cancel: Callable[[], Any] | None = None

        self._orig_pil: Image.Image | None = None
        self._dimmed_photo: ImageTk.PhotoImage | None = None
        self._cutout_photo: ImageTk.PhotoImage | None = None
        self._cutout_item_id: int | None = None

        self._dragging: bool = False
        self._start_x: int = 0
        self._start_y: int = 0
        self._cur_x: int = 0
        self._cur_y: int = 0
        self._last_cutout_ts: float = 0.0
        self._finished: bool = False

        # Canvas item IDs
        self._cross_h_id: int | None = None
        self._cross_v_id: int | None = None
        self._hint_tags = "snip_hint"
        self._sel_tags = "snip_selection"
        self._badge_tags = "snip_badge"

    def set_language(self, lang: str) -> None:
        self.lang = "en" if str(lang).lower().startswith("en") else "ru"

    def set_theme(self, theme: str) -> None:
        self.theme = "light" if str(theme).lower() == "light" else "dark"

    def _tr(self, ru: str, en: str) -> str:
        return en if self.lang == "en" else ru

    def _measure_text(self, text: str, font_spec: tuple[Any, ...]) -> int:
        try:
            f = tkfont.Font(root=self.tk_root, font=font_spec)
            return int(f.measure(text))
        except Exception:
            return len(text) * 7

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def start_snip(
        self,
        frame: CaptureFrame,
        on_selected: Callable[[BoundingBox], Any],
        on_cancel: Callable[[], Any] | None = None,
    ) -> None:
        """Freeze the captured frame under a calm scrim and let user drag a QR box."""
        self.hide()

        self._frame = frame
        self._on_selected = on_selected
        self._on_cancel = on_cancel
        self._dragging = False
        self._finished = False
        self._last_cutout_ts = 0.0

        img = np.asarray(frame.image)
        if img.ndim == 2:
            img = np.stack([img, img, img], axis=-1)
        elif img.ndim == 3 and img.shape[2] > 3:
            img = img[:, :, :3]
        img = np.ascontiguousarray(img, dtype=np.uint8)

        img_h, img_w = int(img.shape[0]), int(img.shape[1])
        win_w = max(1, int(frame.width) if frame.width > 0 else img_w)
        win_h = max(1, int(frame.height) if frame.height > 0 else img_h)

        orig_pil = Image.fromarray(img, mode="RGB")
        if orig_pil.size != (win_w, win_h):
            orig_pil = orig_pil.resize((win_w, win_h), Image.Resampling.BILINEAR)
        self._orig_pil = orig_pil

        dimmed_arr = _dim_frame_rgb(np.asarray(orig_pil), brightness=self.DIM_BRIGHTNESS)
        dimmed_pil = Image.fromarray(dimmed_arr, mode="RGB")

        # Snip scrim and chrome stay obsidian-high-contrast over any desktop content
        dark_pal = get_palette("dark")
        scrim_bg = dark_pal.get("scrim", _SCRIM_HEX)
        guide_color = dark_pal.get("border_strong", "#343A46")

        try:
            win = tk.Toplevel(self.tk_root)
            win.withdraw()
            win.overrideredirect(True)
            win.configure(bg=scrim_bg)
            try:
                win.attributes("-topmost", True)
            except tk.TclError:
                pass

            canvas = tk.Canvas(
                win,
                width=win_w,
                height=win_h,
                bg=scrim_bg,
                highlightthickness=0,
                bd=0,
                cursor="crosshair",
            )
            canvas.pack(fill="both", expand=True)

            self._dimmed_photo = ImageTk.PhotoImage(dimmed_pil, master=win)
            canvas.create_image(0, 0, anchor="nw", image=self._dimmed_photo, tags="backdrop")

            # Subtle monochrome crosshair hairlines (hidden until pointer moves)
            self._cross_h_id = canvas.create_line(
                0, -10, win_w, -10, fill=guide_color, width=1, dash=(3, 3)
            )
            self._cross_v_id = canvas.create_line(
                -10, 0, -10, win_h, fill=guide_color, width=1, dash=(3, 3)
            )

            self._draw_instruction_banner(canvas, frame, win_w, win_h)

            # Bind mouse & keyboard events
            canvas.bind("<Motion>", self._on_motion)
            canvas.bind("<ButtonPress-1>", self._on_press)
            canvas.bind("<B1-Motion>", self._on_drag)
            canvas.bind("<ButtonRelease-1>", self._on_release)
            canvas.bind("<Button-3>", lambda _e: self._trigger_cancel())
            canvas.bind("<Button-2>", lambda _e: self._trigger_cancel())
            win.bind("<Escape>", lambda _e: self._trigger_cancel())
            win.bind("<KeyPress-Escape>", lambda _e: self._trigger_cancel())
            win.bind("<Button-3>", lambda _e: self._trigger_cancel())

            _set_geometry_virtual(win, frame.origin_x, frame.origin_y, win_w, win_h)
            win.update_idletasks()
            win.deiconify()
            _win32_position_fullscreen(win, frame.origin_x, frame.origin_y, win_w, win_h)

            try:
                win.lift()
                win.focus_force()
            except tk.TclError:
                pass
            try:
                win.grab_set()
            except tk.TclError:
                pass

            self._window = win
            self._canvas = canvas
        except tk.TclError:
            self.hide()
            if on_cancel is not None:
                on_cancel()

    def cancel(self) -> None:
        """Programmatically cancel an active snip session."""
        self._trigger_cancel()

    def hide(self) -> None:
        """Close the snip window and free all image buffers immediately."""
        if self._window is not None:
            try:
                self._window.grab_release()
            except tk.TclError:
                pass
            try:
                if self._window.winfo_exists():
                    self._window.destroy()
            except tk.TclError:
                pass

        self._window = None
        self._canvas = None
        self._frame = None
        self._orig_pil = None
        self._dimmed_photo = None
        self._cutout_photo = None
        self._cutout_item_id = None
        self._cross_h_id = None
        self._cross_v_id = None
        self._dragging = False

    # ------------------------------------------------------------------
    # Instruction Pill & Interactive Rendering
    # ------------------------------------------------------------------

    def _primary_banner_center_x(self, frame: CaptureFrame, win_w: int) -> tuple[int, int]:
        """Place instruction pill centered at the top of the primary monitor."""
        primary: MonitorInfo | None = None
        if frame.monitors:
            for mon in frame.monitors:
                if mon.is_primary:
                    primary = mon
                    break
            if primary is None:
                primary = frame.monitors[0]

        if primary is not None:
            wa_left, wa_top, wa_w, _wa_h = primary.effective_work_area()
            cx = (wa_left - frame.origin_x) + wa_w // 2
            top_y = (wa_top - frame.origin_y) + 20
            cx = max(180, min(cx, max(180, win_w - 180)))
            top_y = max(14, top_y)
            return (int(cx), int(top_y))

        return (win_w // 2, 22)

    def _draw_instruction_banner(
        self,
        canvas: tk.Canvas,
        frame: CaptureFrame,
        win_w: int,
        _win_h: int,
    ) -> None:
        dark_pal = get_palette("dark")
        hint = self._tr(
            "Выделите область с QR  ·  Esc отмена",
            "Select QR region  ·  Esc cancel",
        )
        hint_font = ui_font(9, "normal")
        text_w = self._measure_text(hint, hint_font)
        pill_w = min(max(120, win_w - 32), max(220, text_w + 32))
        pill_h = 32
        cx, top_y = self._primary_banner_center_x(frame, win_w)

        x1 = cx - pill_w // 2
        y1 = top_y
        x2 = x1 + pill_w
        y2 = y1 + pill_h

        _draw_rounded_pill(
            canvas,
            x1,
            y1,
            x2,
            y2,
            radius=10,
            fill=dark_pal["bg_surface"],
            outline=dark_pal["border_subtle"],
            width=1.0,
            tags=self._hint_tags,
        )
        canvas.create_text(
            cx,
            (y1 + y2) / 2.0,
            text=hint,
            fill=dark_pal["text_primary"],
            font=hint_font,
            tags=self._hint_tags,
        )

    def _canvas_dimensions(self) -> tuple[int, int]:
        canvas = self._canvas
        frame = self._frame
        fw = max(1, int(frame.width)) if frame is not None else 1
        fh = max(1, int(frame.height)) if frame is not None else 1
        if canvas is None:
            return (fw, fh)
        cw = int(canvas.winfo_width())
        ch = int(canvas.winfo_height())
        return (cw if cw > 1 else fw, ch if ch > 1 else fh)

    def _update_crosshair(self, x: int, y: int) -> None:
        canvas = self._canvas
        if canvas is None or self._frame is None:
            return
        w, h = self._canvas_dimensions()
        try:
            if self._cross_h_id is not None:
                canvas.coords(self._cross_h_id, 0, y, w, y)
            if self._cross_v_id is not None:
                canvas.coords(self._cross_v_id, x, 0, x, h)
        except tk.TclError:
            pass

    def _on_motion(self, event: tk.Event) -> None:
        self._cur_x = int(event.x)
        self._cur_y = int(event.y)
        self._update_crosshair(self._cur_x, self._cur_y)

    def _on_press(self, event: tk.Event) -> None:
        if self._finished:
            return
        self._dragging = True
        self._start_x = int(event.x)
        self._start_y = int(event.y)
        self._cur_x = self._start_x
        self._cur_y = self._start_y
        self._update_crosshair(self._cur_x, self._cur_y)
        self._redraw_selection(force_cutout=True)

    def _on_drag(self, event: tk.Event) -> None:
        if not self._dragging or self._finished:
            return
        self._cur_x = int(event.x)
        self._cur_y = int(event.y)
        self._update_crosshair(self._cur_x, self._cur_y)
        self._redraw_selection(force_cutout=False)

    def _on_release(self, event: tk.Event) -> None:
        if not self._dragging or self._finished:
            return
        self._dragging = False
        self._cur_x = int(event.x)
        self._cur_y = int(event.y)
        self._finalize_selection(self._start_x, self._start_y, self._cur_x, self._cur_y)

    def _redraw_selection(self, *, force_cutout: bool = False) -> None:
        canvas = self._canvas
        frame = self._frame
        if canvas is None or frame is None:
            return

        cw, ch = self._canvas_dimensions()

        x1 = max(0, min(self._start_x, self._cur_x, cw))
        y1 = max(0, min(self._start_y, self._cur_y, ch))
        x2 = max(0, min(max(self._start_x, self._cur_x), cw))
        y2 = max(0, min(max(self._start_y, self._cur_y), ch))
        bw = x2 - x1
        bh = y2 - y1

        try:
            canvas.delete(self._sel_tags)
            canvas.delete(self._badge_tags)
        except tk.TclError:
            return

        if bw < 2 or bh < 2:
            if self._cutout_item_id is not None:
                try:
                    canvas.delete(self._cutout_item_id)
                except tk.TclError:
                    pass
                self._cutout_item_id = None
            return

        # Bright un-dimmed live cutout inside selection (throttled ~60 FPS)
        now = time.perf_counter()
        if (
            self._orig_pil is not None
            and self._window is not None
            and (force_cutout or (now - self._last_cutout_ts) >= 0.016)
        ):
            try:
                crop = self._orig_pil.crop((x1, y1, x2, y2))
                self._cutout_photo = ImageTk.PhotoImage(crop, master=self._window)
                if self._cutout_item_id is not None:
                    canvas.delete(self._cutout_item_id)
                self._cutout_item_id = canvas.create_image(
                    x1,
                    y1,
                    anchor="nw",
                    image=self._cutout_photo,
                    tags="cutout",
                )
                self._last_cutout_ts = now
            except Exception:
                pass

        dark_pal = get_palette("dark")
        frame_white = dark_pal["text_primary"]  # #F3F4F6

        # Ultra-crisp 1px white selection frame
        canvas.create_rectangle(
            x1,
            y1,
            x2,
            y2,
            outline=frame_white,
            width=1,
            tags=self._sel_tags,
        )

        # Delicate 2px white corner ticks
        arm = max(8, min(16, int(min(bw, bh) * 0.22)))
        corners = [
            (x1, y1 + arm, x1, y1, x1 + arm, y1),
            (x2 - arm, y1, x2, y1, x2, y1 + arm),
            (x2, y2 - arm, x2, y2, x2 - arm, y2),
            (x1 + arm, y2, x1, y2, x1, y2 - arm),
        ]
        for coords in corners:
            canvas.create_line(
                *coords,
                fill=frame_white,
                width=2,
                capstyle="round",
                joinstyle="miter",
                tags=self._sel_tags,
            )

        # Compact monochrome pixel-size pill (e.g. "320 × 320")
        badge_text = f"{bw} × {bh}"
        badge_font = ui_font(9, "normal", mono=True)
        badge_w = max(76, self._measure_text(badge_text, badge_font) + 18)
        badge_h = 24
        bx1 = min(max(8, x1), max(8, cw - badge_w - 8))
        by1 = y1 - badge_h - 8 if y1 >= badge_h + 14 else min(ch - badge_h - 8, y2 + 8)
        bx2 = bx1 + badge_w
        by2 = by1 + badge_h

        _draw_rounded_pill(
            canvas,
            bx1,
            by1,
            bx2,
            by2,
            radius=7,
            fill=dark_pal["bg_surface"],
            outline=dark_pal["border_subtle"],
            width=1.0,
            tags=self._badge_tags,
        )
        canvas.create_text(
            (bx1 + bx2) / 2.0,
            (by1 + by2) / 2.0,
            text=badge_text,
            fill=dark_pal["text_primary"],
            font=badge_font,
            tags=self._badge_tags,
        )

        canvas.tag_raise(self._sel_tags)
        canvas.tag_raise(self._badge_tags)

    def _finalize_selection(self, x1: float, y1: float, x2: float, y2: float) -> None:
        if self._finished:
            return
        frame = self._frame
        canvas = self._canvas
        if frame is None:
            self._trigger_cancel()
            return

        cw = int(canvas.winfo_width()) if canvas is not None else frame.width
        ch = int(canvas.winfo_height()) if canvas is not None else frame.height
        if cw <= 1:
            cw = frame.width
        if ch <= 1:
            ch = frame.height

        bbox = local_rect_to_virtual_bbox(
            x1,
            y1,
            x2,
            y2,
            frame,
            canvas_width=cw,
            canvas_height=ch,
        )

        if bbox.width < self.MIN_SELECTION_PX or bbox.height < self.MIN_SELECTION_PX:
            self._trigger_cancel()
            return

        self._finished = True
        cb = self._on_selected
        self.hide()
        if cb is not None:
            cb(bbox)

    def _trigger_cancel(self) -> None:
        if self._finished:
            return
        self._finished = True
        cb = self._on_cancel
        self.hide()
        if cb is not None:
            cb()
