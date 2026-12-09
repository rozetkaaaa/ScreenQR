"""Cross-OS low-latency screen capture engine for ScreenQR.

Primary and fallback backends by OS:
- Windows:
    1. `mss` (thread-local reused instance, <25 ms on interactive desktops)
    2. `pillow_imagegrab` (`PIL.ImageGrab.grab(all_screens=True)`)
    3. `win32_printwindow` (own-desktop `EnumWindows` + `PrintWindow` composite
       fallback for locked / headless / CI / non-interactive Windows desktops)
- macOS:
    1. `mss` (thread-local reused instance)
    2. `macos_screencapture` (`screencapture -x` CLI fallback)
    3. `pillow_imagegrab`
    Plus `CGPreflightScreenCaptureAccess` check in `check_permissions()`.
- Linux X11:
    1. `mss` (thread-local reused instance)
    2. `pillow_imagegrab`
- Linux Wayland (`XDG_SESSION_TYPE=wayland` or `WAYLAND_DISPLAY`):
    Auto-cascading:
    1. `grim`
    2. `spectacle -b -n -o <file>`
    3. `gnome-screenshot -f <file>`
    4. `xdg-desktop-portal` DBus Screenshot helper
    5. XWayland `mss` / `pillow_imagegrab` fallback if `DISPLAY` is set

Every returned `CaptureFrame` guarantees:
- `image`: contiguous `H x W x 3` `uint8` RGB numpy array
- `origin_x`, `origin_y`: exact virtual-screen top-left coordinates
- `width`, `height`: exact pixel dimensions matching `image.shape[1], image.shape[0]`
- `capture_ms`: measured wall-clock capture duration in milliseconds
- `monitors`: active `MonitorInfo` snapshot
"""

from __future__ import annotations

import ctypes
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from urllib.request import url2pathname

import numpy as np

from screenqr.contracts import BoundingBox, CaptureFrame, MonitorInfo
from screenqr.platform.dpi import (
    enable_dpi_awareness,
    get_monitor_for_point,
    get_monitors,
    get_virtual_desktop_bounds,
)

try:
    from PIL import ImageGrab as _PIL_IMAGEGRAB
except Exception:  # pragma: no cover - optional in minimal environments
    _PIL_IMAGEGRAB = None

logger = logging.getLogger(__name__)

_ACCESS_DENIED_COOLDOWN_SEC = 5.0
_SUBPROCESS_TIMEOUT_SEC = 5.0
_PORTAL_URI_RE = re.compile(r"file://[^\s'\"<>)\]]+")


class CaptureError(RuntimeError):
    """Raised when every available screen capture backend fails."""


def is_wayland_session() -> bool:
    """Return True if running inside a Linux Wayland session."""
    if not sys.platform.startswith("linux"):
        return False
    session_type = os.environ.get("XDG_SESSION_TYPE", "").strip().lower()
    if session_type == "wayland":
        return True
    return bool(os.environ.get("WAYLAND_DISPLAY", "").strip())


def _bgra_to_rgb(bgra: np.ndarray) -> np.ndarray:
    """Convert HxWx4 BGRA buffer into contiguous HxWx3 RGB uint8 array."""
    cv2_mod = sys.modules.get("cv2")
    if cv2_mod is not None and bgra.ndim == 3 and bgra.shape[2] == 4:
        return np.ascontiguousarray(cv2_mod.cvtColor(bgra, cv2_mod.COLOR_BGRA2RGB))
    if bgra.ndim == 3 and bgra.shape[2] >= 3:
        return np.ascontiguousarray(bgra[:, :, 2::-1], dtype=np.uint8)
    return _ensure_rgb_contiguous(bgra)


def _ensure_rgb_contiguous(arr: np.ndarray) -> np.ndarray:
    """Normalize any image array into a contiguous HxWx3 uint8 RGB array."""
    if arr.dtype != np.uint8:
        arr = np.clip(arr, 0, 255).astype(np.uint8)
    if arr.ndim == 2:
        arr = np.stack([arr, arr, arr], axis=-1)
    elif arr.ndim == 3 and arr.shape[2] == 4:
        arr = arr[:, :, :3]
    elif arr.ndim != 3 or arr.shape[2] != 3:
        raise CaptureError(f"Unexpected captured image shape: {arr.shape}")
    return np.ascontiguousarray(arr)


def _load_rgb_image_file(path: str | Path) -> np.ndarray:
    """Read a captured PNG/image file into a contiguous HxWx3 uint8 RGB array."""
    from PIL import Image

    with Image.open(path) as img:
        rgb = img.convert("RGB")
        return np.ascontiguousarray(np.asarray(rgb, dtype=np.uint8))


def _pil_to_rgb(img: Any) -> np.ndarray:
    if getattr(img, "mode", None) != "RGB":
        img = img.convert("RGB")
    return _ensure_rgb_contiguous(np.asarray(img, dtype=np.uint8))


def _primary_scale(monitors: list[MonitorInfo], bbox: BoundingBox | None = None) -> float:
    if not monitors:
        return 1.0
    if bbox is not None:
        mon = get_monitor_for_point(bbox.center, monitors)
        return mon.scale_factor
    primary = next((m for m in monitors if m.is_primary), monitors[0])
    return primary.scale_factor


def _clamp_bbox_to_bounds(
    bbox: BoundingBox, bounds: tuple[int, int, int, int]
) -> BoundingBox:
    if bbox.width <= 0 or bbox.height <= 0:
        raise ValueError(f"Region bbox must have positive size, got {bbox}")
    vx, vy, vw, vh = bounds
    rx1 = max(vx, bbox.x)
    ry1 = max(vy, bbox.y)
    rx2 = min(vx + vw, bbox.right)
    ry2 = min(vy + vh, bbox.bottom)
    if rx2 <= rx1 or ry2 <= ry1:
        raise ValueError(
            f"Region bbox {bbox} does not intersect virtual desktop {(vx, vy, vw, vh)}"
        )
    return BoundingBox(x=rx1, y=ry1, width=rx2 - rx1, height=ry2 - ry1)


def _crop_frame(frame: CaptureFrame, bbox: BoundingBox) -> CaptureFrame:
    """Crop a CaptureFrame to virtual-screen `bbox`, handling Retina scale if needed."""
    local_x = bbox.x - frame.origin_x
    local_y = bbox.y - frame.origin_y
    local_w = bbox.width
    local_h = bbox.height

    # Support high-DPI scaled full captures (e.g. macOS screencapture 2x Retina)
    img_h, img_w = frame.image.shape[:2]
    v_left, v_top, v_w, v_h = get_virtual_desktop_bounds(frame.monitors)
    scale_x = img_w / float(v_w) if v_w > 0 and img_w != v_w else 1.0
    scale_y = img_h / float(v_h) if v_h > 0 and img_h != v_h else 1.0

    px1 = max(0, min(img_w, int(round(local_x * scale_x))))
    py1 = max(0, min(img_h, int(round(local_y * scale_y))))
    px2 = max(px1 + 1, min(img_w, int(round((local_x + local_w) * scale_x))))
    py2 = max(py1 + 1, min(img_h, int(round((local_y + local_h) * scale_y))))

    cropped = np.ascontiguousarray(frame.image[py1:py2, px1:px2])
    return CaptureFrame(
        image=cropped,
        origin_x=bbox.x,
        origin_y=bbox.y,
        width=int(cropped.shape[1]),
        height=int(cropped.shape[0]),
        scale_factor=frame.scale_factor,
        backend=frame.backend,
        capture_ms=frame.capture_ms,
        monitors=frame.monitors,
    )


def _cg_preflight_screen_capture_access() -> bool | None:
    """Invoke macOS CoreGraphics CGPreflightScreenCaptureAccess via ctypes.

    Returns True/False on macOS 10.15+, or None if the symbol is unavailable.
    """
    cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    fn = getattr(cg, "CGPreflightScreenCaptureAccess", None)
    if fn is None:
        return None
    fn.argtypes = []
    fn.restype = ctypes.c_bool
    return bool(fn())


def _is_access_denied_error(exc: Exception) -> bool:
    """Detect Windows WinError 5 / non-interactive desktop BitBlt denials."""
    if isinstance(exc, PermissionError):
        return True
    cause = getattr(exc, "__cause__", None)
    if isinstance(cause, PermissionError):
        return True
    if getattr(cause, "winerror", None) in (5, 6):
        return True
    msg = str(exc).lower()
    return any(
        token in msg
        for token in (
            "access is denied",
            "отказано в доступе",
            "bitblt",
            "screen grab failed",
        )
    )


class ScreenCapturer:
    """High-speed, thread-safe, cross-OS screen capturer."""

    def __init__(
        self,
        *,
        enable_dpi: bool = True,
        preferred_backend: str | None = None,
    ) -> None:
        if enable_dpi:
            enable_dpi_awareness()
        self._tls = threading.local()
        self._preferred_backend = preferred_backend
        self._mss_denied_until: float = 0.0
        self._active_backend: str = self._detect_default_backend()
        # Pre-warm the thread-local mss handle so the very first capture call
        # avoids ~1s one-time GDI/ctypes/device-enumeration cold-start cost.
        if (
            self._active_backend == "mss"
            and not is_wayland_session()
            and self._preferred_backend in (None, "mss")
        ):
            try:
                self._get_thread_mss()
            except Exception:
                pass

    def __enter__(self) -> "ScreenCapturer":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the thread-local mss instance for the calling thread, if open."""
        sct = getattr(self._tls, "sct", None)
        if sct is not None:
            try:
                sct.close()
            except Exception:
                pass
            self._tls.sct = None

    def _detect_default_backend(self) -> str:
        if self._preferred_backend:
            return self._preferred_backend
        if is_wayland_session():
            if shutil.which("grim"):
                return "wayland_grim"
            if shutil.which("spectacle"):
                return "wayland_spectacle"
            if shutil.which("gnome-screenshot"):
                return "wayland_gnome_screenshot"
            if shutil.which("gdbus") or shutil.which("busctl"):
                return "wayland_portal"
            if os.environ.get("DISPLAY"):
                return "mss"
            return "wayland_portal"
        try:
            import mss  # noqa: F401

            return "mss"
        except Exception:
            pass
        if sys.platform == "darwin" and shutil.which("screencapture"):
            return "macos_screencapture"
        return "pillow_imagegrab"

    def active_backend_name(self) -> str:
        """Return the name of the active (or most recently succeeded) capture backend."""
        return self._active_backend

    def check_permissions(self) -> tuple[bool, str]:
        """Verify OS-level screen recording permissions before capture.

        Returns `(allowed, detail_message)`.
        """
        if sys.platform == "darwin":
            try:
                granted = _cg_preflight_screen_capture_access()
            except Exception as exc:
                logger.debug("CGPreflightScreenCaptureAccess lookup failed: %s", exc)
                return (True, "macOS Screen Recording preflight unavailable; assuming permitted")
            if granted is False:
                return (
                    False,
                    "macOS Screen Recording permission is required. "
                    "Enable ScreenQR in System Settings -> Privacy & Security -> Screen Recording.",
                )
            return (True, "macOS Screen Recording permission granted")

        if sys.platform.startswith("linux"):
            if is_wayland_session():
                for binary, label in (
                    ("grim", "wayland_grim"),
                    ("spectacle", "wayland_spectacle"),
                    ("gnome-screenshot", "wayland_gnome_screenshot"),
                    ("gdbus", "wayland_portal"),
                    ("busctl", "wayland_portal"),
                ):
                    if shutil.which(binary):
                        return (True, f"Linux Wayland screen capture available ({label})")
                if os.environ.get("DISPLAY"):
                    return (True, "Linux XWayland DISPLAY available for screen capture")
                return (
                    False,
                    "Linux Wayland session detected but no capture utility found. "
                    "Install grim, spectacle, gnome-screenshot, or xdg-desktop-portal.",
                )
            if os.environ.get("DISPLAY"):
                return (True, "Linux X11 screen capture available")
            return (False, "No Linux DISPLAY or Wayland session detected")

        return (True, "Windows screen capture available")

    # ------------------------------------------------------------------
    # Thread-local MSS management
    # ------------------------------------------------------------------

    def _get_thread_mss(self) -> Any:
        sct = getattr(self._tls, "sct", None)
        if sct is None:
            import mss

            mss_cls = getattr(mss, "MSS", None) or mss.mss
            sct = mss_cls()
            self._tls.sct = sct
        return sct

    def _reset_thread_mss(self) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Backend implementations
    # ------------------------------------------------------------------

    def _capture_mss(
        self, bbox: BoundingBox | None, monitors: list[MonitorInfo]
    ) -> CaptureFrame:
        try:
            sct = self._get_thread_mss()
            virtual = sct.monitors[0]
            if bbox is None:
                region_dict = {
                    "left": int(virtual["left"]),
                    "top": int(virtual["top"]),
                    "width": int(virtual["width"]),
                    "height": int(virtual["height"]),
                }
            else:
                v_bounds = (
                    int(virtual["left"]),
                    int(virtual["top"]),
                    int(virtual["width"]),
                    int(virtual["height"]),
                )
                clamped = _clamp_bbox_to_bounds(bbox, v_bounds)
                region_dict = {
                    "left": clamped.x,
                    "top": clamped.y,
                    "width": clamped.width,
                    "height": clamped.height,
                }

            shot = sct.grab(region_dict)
            raw_arr = np.asarray(shot, dtype=np.uint8)
            rgb = _bgra_to_rgb(raw_arr)
            return CaptureFrame(
                image=rgb,
                origin_x=region_dict["left"],
                origin_y=region_dict["top"],
                width=int(rgb.shape[1]),
                height=int(rgb.shape[0]),
                scale_factor=_primary_scale(monitors, bbox),
                backend="mss",
                capture_ms=0.0,
                monitors=monitors,
            )
        except Exception:
            self._reset_thread_mss()
            raise

    def _capture_pillow(
        self, bbox: BoundingBox | None, monitors: list[MonitorInfo]
    ) -> CaptureFrame:
        image_grab = sys.modules.get("PIL.ImageGrab") or _PIL_IMAGEGRAB
        if image_grab is None:
            from PIL import ImageGrab as image_grab

        v_bounds = get_virtual_desktop_bounds(monitors)
        if bbox is None:
            origin_x, origin_y = v_bounds[0], v_bounds[1]
            try:
                img = image_grab.grab(all_screens=True)
            except TypeError:
                img = image_grab.grab()
        else:
            clamped = _clamp_bbox_to_bounds(bbox, v_bounds)
            origin_x, origin_y = clamped.x, clamped.y
            box = (clamped.x, clamped.y, clamped.right, clamped.bottom)
            try:
                img = image_grab.grab(bbox=box, all_screens=True)
            except TypeError:
                img = image_grab.grab(bbox=box)

        rgb = _pil_to_rgb(img)
        return CaptureFrame(
            image=rgb,
            origin_x=origin_x,
            origin_y=origin_y,
            width=int(rgb.shape[1]),
            height=int(rgb.shape[0]),
            scale_factor=_primary_scale(monitors, bbox),
            backend="pillow_imagegrab",
            capture_ms=0.0,
            monitors=monitors,
        )

    def _capture_win32_printwindow(
        self, bbox: BoundingBox | None, monitors: list[MonitorInfo]
    ) -> CaptureFrame:
        """Composite visible windows on the caller's own Win32 desktop via PrintWindow.

        Used strictly as a fallback when BitBlt from the screen DC fails with
        Access Denied (e.g., locked session, minimized RDP, CI, or isolated desktop).
        Enumerates only top-level windows belonging to the calling thread's desktop.
        """
        if sys.platform != "win32":
            raise CaptureError("win32_printwindow backend is Windows-only")

        from ctypes import wintypes

        v_bounds = get_virtual_desktop_bounds(monitors)
        if bbox is None:
            origin_x, origin_y, width, height = v_bounds
        else:
            clamped = _clamp_bbox_to_bounds(bbox, v_bounds)
            origin_x, origin_y, width, height = (
                clamped.x,
                clamped.y,
                clamped.width,
                clamped.height,
            )

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

        wnd_enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows.argtypes = [wnd_enum_proc, wintypes.LPARAM]
        user32.EnumWindows.restype = wintypes.BOOL
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsWindowVisible.restype = wintypes.BOOL
        user32.IsIconic.argtypes = [wintypes.HWND]
        user32.IsIconic.restype = wintypes.BOOL
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.GetWindowRect.restype = wintypes.BOOL
        user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.GetWindowLongW.restype = ctypes.c_long
        user32.GetLayeredWindowAttributes.argtypes = [
            wintypes.HWND,
            ctypes.POINTER(wintypes.COLORREF),
            ctypes.POINTER(ctypes.c_ubyte),
            ctypes.POINTER(wintypes.DWORD),
        ]
        user32.GetLayeredWindowAttributes.restype = wintypes.BOOL
        user32.GetDC.argtypes = [wintypes.HWND]
        user32.GetDC.restype = wintypes.HDC
        user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        user32.ReleaseDC.restype = ctypes.c_int
        user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
        user32.PrintWindow.restype = wintypes.BOOL

        gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
        gdi32.CreateCompatibleDC.restype = wintypes.HDC
        gdi32.CreateDIBSection.argtypes = [
            wintypes.HDC,
            ctypes.c_void_p,
            wintypes.UINT,
            ctypes.POINTER(ctypes.c_void_p),
            wintypes.HANDLE,
            wintypes.DWORD,
        ]
        gdi32.CreateDIBSection.restype = wintypes.HBITMAP
        gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        gdi32.SelectObject.restype = wintypes.HGDIOBJ
        gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        gdi32.DeleteObject.restype = wintypes.BOOL
        gdi32.DeleteDC.argtypes = [wintypes.HDC]
        gdi32.DeleteDC.restype = wintypes.BOOL

        dwm_get_attr: Any = None
        try:
            dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
            dwm_get_attr = getattr(dwmapi, "DwmGetWindowAttribute", None)
            if dwm_get_attr is not None:
                dwm_get_attr.argtypes = [
                    wintypes.HWND,
                    wintypes.DWORD,
                    ctypes.c_void_p,
                    wintypes.DWORD,
                ]
                dwm_get_attr.restype = ctypes.c_long
        except Exception:
            dwm_get_attr = None

        gwl_exstyle = -20
        ws_ex_layered = 0x00080000
        lwa_alpha = 0x00000002
        dwmwa_cloaked = 14
        pw_renderfullcontent = 2

        target_right = origin_x + width
        target_bottom = origin_y + height
        windows: list[tuple[int, int, int, int, int]] = []

        def _enum_cb(hwnd: int, _lparam: int) -> bool:
            if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                return True
            if dwm_get_attr is not None:
                cloaked = wintypes.DWORD(0)
                if dwm_get_attr(hwnd, dwmwa_cloaked, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0:
                    if cloaked.value != 0:
                        return True
            ex_style = int(user32.GetWindowLongW(hwnd, gwl_exstyle))
            if ex_style & ws_ex_layered:
                cr_key = wintypes.COLORREF(0)
                alpha = ctypes.c_ubyte(255)
                flags = wintypes.DWORD(0)
                if user32.GetLayeredWindowAttributes(
                    hwnd, ctypes.byref(cr_key), ctypes.byref(alpha), ctypes.byref(flags)
                ):
                    if (flags.value & lwa_alpha) and alpha.value == 0:
                        return True

            rc = wintypes.RECT()
            if not user32.GetWindowRect(hwnd, ctypes.byref(rc)):
                return True
            wl, wt, wr, wb = int(rc.left), int(rc.top), int(rc.right), int(rc.bottom)
            if wr <= wl or wb <= wt:
                return True
            if wr <= origin_x or wb <= origin_y or wl >= target_right or wt >= target_bottom:
                return True
            windows.append((hwnd, wl, wt, wr, wb))
            return True

        cb = wnd_enum_proc(_enum_cb)
        user32.EnumWindows(cb, 0)

        canvas = np.zeros((height, width, 3), dtype=np.uint8)
        if not windows:
            return CaptureFrame(
                image=canvas,
                origin_x=origin_x,
                origin_y=origin_y,
                width=width,
                height=height,
                scale_factor=_primary_scale(monitors, bbox),
                backend="win32_printwindow",
                capture_ms=0.0,
                monitors=monitors,
            )

        class _BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD),
                ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        hdc = user32.GetDC(None)
        if not hdc:
            raise CaptureError("Win32 GetDC(None) returned null handle")
        memdc = gdi32.CreateCompatibleDC(hdc)
        if not memdc:
            user32.ReleaseDC(None, hdc)
            raise CaptureError("Win32 CreateCompatibleDC failed")

        try:
            # Draw bottom-to-top so foreground windows correctly occlude background windows.
            for hwnd, wl, wt, wr, wb in reversed(windows):
                ww = wr - wl
                wh = wb - wt
                if ww <= 0 or wh <= 0:
                    continue

                bmi = _BITMAPINFOHEADER()
                bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
                bmi.biWidth = ww
                bmi.biHeight = -wh  # top-down DIB
                bmi.biPlanes = 1
                bmi.biBitCount = 32

                bits = ctypes.c_void_p()
                hbmp = gdi32.CreateDIBSection(
                    memdc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0
                )
                if not hbmp or not bits.value:
                    if hbmp:
                        gdi32.DeleteObject(hbmp)
                    continue

                old_obj = gdi32.SelectObject(memdc, hbmp)
                try:
                    ok = bool(user32.PrintWindow(hwnd, memdc, pw_renderfullcontent))
                    if not ok:
                        ok = bool(user32.PrintWindow(hwnd, memdc, 0))
                    if not ok:
                        continue

                    raw_buf = (ctypes.c_ubyte * (ww * wh * 4)).from_address(bits.value)
                    win_bgra = np.frombuffer(raw_buf, dtype=np.uint8).reshape((wh, ww, 4))
                    win_rgb = _bgra_to_rgb(win_bgra)

                    ix1 = max(origin_x, wl)
                    iy1 = max(origin_y, wt)
                    ix2 = min(target_right, wr)
                    iy2 = min(target_bottom, wb)
                    if ix2 <= ix1 or iy2 <= iy1:
                        continue

                    canvas[
                        iy1 - origin_y : iy2 - origin_y,
                        ix1 - origin_x : ix2 - origin_x,
                    ] = win_rgb[
                        iy1 - wt : iy2 - wt,
                        ix1 - wl : ix2 - wl,
                    ]
                finally:
                    gdi32.SelectObject(memdc, old_obj)
                    gdi32.DeleteObject(hbmp)
        finally:
            gdi32.DeleteDC(memdc)
            user32.ReleaseDC(None, hdc)

        return CaptureFrame(
            image=np.ascontiguousarray(canvas),
            origin_x=origin_x,
            origin_y=origin_y,
            width=width,
            height=height,
            scale_factor=_primary_scale(monitors, bbox),
            backend="win32_printwindow",
            capture_ms=0.0,
            monitors=monitors,
        )

    def _capture_via_cli_png(
        self,
        cmd_builder: Any,
        backend_name: str,
        origin_x: int,
        origin_y: int,
        monitors: list[MonitorInfo],
        bbox: BoundingBox | None = None,
        crop_to_bbox: BoundingBox | None = None,
    ) -> CaptureFrame:
        fd, tmp_path = tempfile.mkstemp(prefix="screenqr_cap_", suffix=".png")
        os.close(fd)
        try:
            cmd = cmd_builder(tmp_path)
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=_SUBPROCESS_TIMEOUT_SEC,
                check=False,
            )
            if proc.returncode != 0:
                stderr = (proc.stderr or "").strip()
                raise CaptureError(f"{backend_name} exited {proc.returncode}: {stderr}")
            if not os.path.exists(tmp_path) or os.path.getsize(tmp_path) == 0:
                raise CaptureError(f"{backend_name} produced no output image")
            rgb = _load_rgb_image_file(tmp_path)
            frame = CaptureFrame(
                image=rgb,
                origin_x=origin_x,
                origin_y=origin_y,
                width=int(rgb.shape[1]),
                height=int(rgb.shape[0]),
                scale_factor=_primary_scale(monitors, bbox),
                backend=backend_name,
                capture_ms=0.0,
                monitors=monitors,
            )
            if crop_to_bbox is not None:
                return _crop_frame(frame, crop_to_bbox)
            return frame
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    def _capture_macos_screencapture(
        self, bbox: BoundingBox | None, monitors: list[MonitorInfo]
    ) -> CaptureFrame:
        exe = shutil.which("screencapture") or "/usr/sbin/screencapture"
        if not os.path.exists(exe) and shutil.which("screencapture") is None:
            raise CaptureError("macOS screencapture binary not found")
        v_bounds = get_virtual_desktop_bounds(monitors)
        if bbox is None:
            origin_x, origin_y = v_bounds[0], v_bounds[1]
            return self._capture_via_cli_png(
                lambda p: [exe, "-x", p],
                "macos_screencapture",
                origin_x,
                origin_y,
                monitors,
                bbox=None,
            )
        clamped = _clamp_bbox_to_bounds(bbox, v_bounds)
        region_arg = f"{clamped.x},{clamped.y},{clamped.width},{clamped.height}"
        return self._capture_via_cli_png(
            lambda p: [exe, "-x", "-R", region_arg, p],
            "macos_screencapture",
            clamped.x,
            clamped.y,
            monitors,
            bbox=clamped,
        )

    def _capture_wayland_grim(
        self, bbox: BoundingBox | None, monitors: list[MonitorInfo]
    ) -> CaptureFrame:
        exe = shutil.which("grim")
        if not exe:
            raise CaptureError("grim is not installed")
        v_bounds = get_virtual_desktop_bounds(monitors)
        if bbox is None:
            origin_x, origin_y = v_bounds[0], v_bounds[1]
            return self._capture_via_cli_png(
                lambda p: [exe, p],
                "wayland_grim",
                origin_x,
                origin_y,
                monitors,
                bbox=None,
            )
        clamped = _clamp_bbox_to_bounds(bbox, v_bounds)
        geom = f"{clamped.x},{clamped.y} {clamped.width}x{clamped.height}"
        return self._capture_via_cli_png(
            lambda p: [exe, "-g", geom, p],
            "wayland_grim",
            clamped.x,
            clamped.y,
            monitors,
            bbox=clamped,
        )

    def _capture_wayland_spectacle(
        self, bbox: BoundingBox | None, monitors: list[MonitorInfo]
    ) -> CaptureFrame:
        exe = shutil.which("spectacle")
        if not exe:
            raise CaptureError("spectacle is not installed")
        v_bounds = get_virtual_desktop_bounds(monitors)
        clamped = _clamp_bbox_to_bounds(bbox, v_bounds) if bbox is not None else None
        return self._capture_via_cli_png(
            lambda p: [exe, "-b", "-n", "-o", p],
            "wayland_spectacle",
            v_bounds[0],
            v_bounds[1],
            monitors,
            bbox=clamped,
            crop_to_bbox=clamped,
        )

    def _capture_wayland_gnome_screenshot(
        self, bbox: BoundingBox | None, monitors: list[MonitorInfo]
    ) -> CaptureFrame:
        exe = shutil.which("gnome-screenshot")
        if not exe:
            raise CaptureError("gnome-screenshot is not installed")
        v_bounds = get_virtual_desktop_bounds(monitors)
        clamped = _clamp_bbox_to_bounds(bbox, v_bounds) if bbox is not None else None
        return self._capture_via_cli_png(
            lambda p: [exe, "-f", p],
            "wayland_gnome_screenshot",
            v_bounds[0],
            v_bounds[1],
            monitors,
            bbox=clamped,
            crop_to_bbox=clamped,
        )

    def _capture_wayland_portal(
        self, bbox: BoundingBox | None, monitors: list[MonitorInfo]
    ) -> CaptureFrame:
        """Invoke org.freedesktop.portal.Screenshot over DBus as Wayland fallback."""
        v_bounds = get_virtual_desktop_bounds(monitors)
        clamped = _clamp_bbox_to_bounds(bbox, v_bounds) if bbox is not None else None

        uri = self._request_xdg_portal_screenshot_uri()
        if not uri:
            raise CaptureError("xdg-desktop-portal Screenshot did not return an image URI")

        parsed = urlparse(uri)
        img_path = Path(url2pathname(parsed.path)) if parsed.scheme == "file" else Path(uri)
        if not img_path.exists():
            raise CaptureError(f"xdg-desktop-portal image missing: {img_path}")

        try:
            rgb = _load_rgb_image_file(img_path)
        finally:
            try:
                img_path.unlink(missing_ok=True)
            except OSError:
                pass

        frame = CaptureFrame(
            image=rgb,
            origin_x=v_bounds[0],
            origin_y=v_bounds[1],
            width=int(rgb.shape[1]),
            height=int(rgb.shape[0]),
            scale_factor=_primary_scale(monitors, clamped),
            backend="wayland_portal",
            capture_ms=0.0,
            monitors=monitors,
        )
        return _crop_frame(frame, clamped) if clamped is not None else frame

    def _request_xdg_portal_screenshot_uri(self) -> str | None:
        """Request a non-interactive screenshot URI from xdg-desktop-portal."""
        # 1. Try python-dbus + GLib if installed
        try:
            import dbus  # type: ignore[import-not-found]
            from dbus.mainloop.glib import DBusGMainLoop  # type: ignore[import-not-found]
            from gi.repository import GLib  # type: ignore[import-not-found]

            DBusGMainLoop(set_as_default=True)
            bus = dbus.SessionBus()
            portal = bus.get_object(
                "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop"
            )
            iface = dbus.Interface(portal, "org.freedesktop.portal.Screenshot")
            token = f"screenqr_{os.getpid()}_{int(time.time() * 1000)}"
            result_uri: list[str] = []
            loop = GLib.MainLoop()

            def _on_response(response: int, results: dict[str, Any]) -> None:
                if int(response) == 0 and "uri" in results:
                    result_uri.append(str(results["uri"]))
                loop.quit()

            req_path = iface.Screenshot(
                "",
                {
                    "handle_token": token,
                    "interactive": dbus.Boolean(False),
                },
            )
            bus.add_signal_receiver(
                _on_response,
                signal_name="Response",
                dbus_interface="org.freedesktop.portal.Request",
                path=str(req_path),
            )
            GLib.timeout_add(int(_SUBPROCESS_TIMEOUT_SEC * 1000), loop.quit)
            loop.run()
            if result_uri:
                return result_uri[0]
        except Exception as exc:
            logger.debug("python-dbus portal helper unavailable: %s", exc)

        # 2. Try gdbus CLI fallback
        gdbus = shutil.which("gdbus")
        if not gdbus:
            raise CaptureError("Neither python-dbus nor gdbus is available for xdg-desktop-portal")

        proc = subprocess.run(
            [
                gdbus,
                "call",
                "--session",
                "--dest",
                "org.freedesktop.portal.Desktop",
                "--object-path",
                "/org/freedesktop/portal/desktop",
                "--method",
                "org.freedesktop.portal.Screenshot.Screenshot",
                "",
                "{'interactive': <false>}",
            ],
            capture_output=True,
            text=True,
            timeout=_SUBPROCESS_TIMEOUT_SEC,
            check=False,
        )
        if proc.returncode != 0:
            raise CaptureError(f"gdbus portal call failed: {(proc.stderr or '').strip()}")
        match = _PORTAL_URI_RE.search(proc.stdout or "")
        return match.group(0) if match else None

    # ------------------------------------------------------------------
    # Unified capture pipeline
    # ------------------------------------------------------------------

    def _build_backend_chain(self) -> list[tuple[str, Any]]:
        chain: list[tuple[str, Any]] = []
        now = time.monotonic()

        if is_wayland_session():
            chain = [
                ("wayland_grim", self._capture_wayland_grim),
                ("wayland_spectacle", self._capture_wayland_spectacle),
                ("wayland_gnome_screenshot", self._capture_wayland_gnome_screenshot),
                ("wayland_portal", self._capture_wayland_portal),
            ]
            if os.environ.get("DISPLAY"):
                chain.append(("mss", self._capture_mss))
                chain.append(("pillow_imagegrab", self._capture_pillow))
        elif sys.platform == "darwin":
            chain = [
                ("mss", self._capture_mss),
                ("macos_screencapture", self._capture_macos_screencapture),
                ("pillow_imagegrab", self._capture_pillow),
            ]
        elif sys.platform == "win32":
            if now >= self._mss_denied_until:
                chain = [
                    ("mss", self._capture_mss),
                    ("pillow_imagegrab", self._capture_pillow),
                    ("win32_printwindow", self._capture_win32_printwindow),
                ]
            else:
                chain = [
                    ("win32_printwindow", self._capture_win32_printwindow),
                    ("mss", self._capture_mss),
                    ("pillow_imagegrab", self._capture_pillow),
                ]
        else:
            chain = [
                ("mss", self._capture_mss),
                ("pillow_imagegrab", self._capture_pillow),
                ("wayland_grim", self._capture_wayland_grim),
                ("wayland_spectacle", self._capture_wayland_spectacle),
                ("wayland_gnome_screenshot", self._capture_wayland_gnome_screenshot),
            ]

        if self._preferred_backend:
            preferred = [item for item in chain if item[0] == self._preferred_backend]
            rest = [item for item in chain if item[0] != self._preferred_backend]
            chain = preferred + rest

        return chain

    def _capture(self, bbox: BoundingBox | None) -> CaptureFrame:
        t0 = time.perf_counter()
        monitors = get_monitors()
        if bbox is not None:
            # Validate bbox upfront so caller gets deterministic ValueError
            # regardless of which backend handles the request.
            v_bounds = get_virtual_desktop_bounds(monitors)
            _clamp_bbox_to_bounds(bbox, v_bounds)

        errors: list[str] = []
        mss_denied = False
        pillow_denied = False

        for name, fn in self._build_backend_chain():
            try:
                frame = fn(bbox, monitors)
                frame.image = _ensure_rgb_contiguous(frame.image)
                frame.height, frame.width = int(frame.image.shape[0]), int(frame.image.shape[1])
                frame.capture_ms = round((time.perf_counter() - t0) * 1000.0, 3)
                frame.backend = name
                frame.monitors = monitors
                self._active_backend = name
                if name == "mss":
                    self._mss_denied_until = 0.0
                return frame
            except ValueError:
                raise
            except Exception as exc:
                logger.debug("Capture backend %s failed: %s", name, exc)
                errors.append(f"{name}: {exc}")
                if sys.platform == "win32" and _is_access_denied_error(exc):
                    if name == "mss":
                        mss_denied = True
                    elif name == "pillow_imagegrab":
                        pillow_denied = True
                    if mss_denied and pillow_denied:
                        self._mss_denied_until = time.monotonic() + _ACCESS_DENIED_COOLDOWN_SEC

        raise CaptureError("All screen capture backends failed: " + " | ".join(errors))

    def capture_full_screen(self) -> CaptureFrame:
        """Capture the entire virtual desktop across all monitors."""
        return self._capture(bbox=None)

    def capture_region(self, bbox: BoundingBox) -> CaptureFrame:
        """Capture a specific sub-rectangle in virtual screen coordinates."""
        return self._capture(bbox=bbox)
