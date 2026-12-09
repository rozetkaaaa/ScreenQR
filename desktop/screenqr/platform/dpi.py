"""Cross-OS DPI awareness, cursor tracking, and monitor work-area enumeration.

All coordinates returned by this module live in the physical virtual-desktop
coordinate space (matching CaptureFrame.origin_x / origin_y and QRDetection).
"""

from __future__ import annotations

import ctypes
import logging
import os
import re
import shutil
import subprocess
import sys
from typing import Any

from screenqr.contracts import MonitorInfo, Point

logger = logging.getLogger(__name__)

_DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
_PROCESS_PER_MONITOR_DPI_AWARE = 2
_MDT_EFFECTIVE_DPI = 0
_MONITORINFOF_PRIMARY = 0x00000001
_ERROR_ACCESS_DENIED = 5
_E_ACCESSDENIED = 0x80070005

_dpi_awareness_done: bool = False


def _default_monitor() -> MonitorInfo:
    return MonitorInfo(
        index=0,
        left=0,
        top=0,
        width=1920,
        height=1080,
        scale_factor=1.0,
        is_primary=True,
        work_left=0,
        work_top=0,
        work_width=1920,
        work_height=1080,
    )


def enable_dpi_awareness() -> bool:
    """Enable per-monitor DPI awareness so capture and overlay coordinates match 1:1.

    On Windows:
      1. SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4)
      2. Fallback to shcore.SetProcessDpiAwareness(PROCESS_PER_MONITOR_DPI_AWARE = 2)
      3. Fallback to user32.SetProcessDPIAware()

    On macOS/Linux this is a safe no-op returning True.
    """
    global _dpi_awareness_done

    if sys.platform != "win32":
        return True

    if _dpi_awareness_done:
        return True

    from ctypes import wintypes

    # 1. Windows 10 1703+: Per-Monitor V2 DPI Awareness Context (-4)
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        set_ctx = getattr(user32, "SetProcessDpiAwarenessContext", None)
        if set_ctx is not None:
            set_ctx.argtypes = [ctypes.c_void_p]
            set_ctx.restype = wintypes.BOOL
            ok = bool(set_ctx(ctypes.c_void_p(_DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)))
            if ok:
                _dpi_awareness_done = True
                return True
            err = ctypes.get_last_error()
            if err == _ERROR_ACCESS_DENIED:
                # Process DPI awareness is already locked (manifest or earlier call).
                _dpi_awareness_done = True
                return True
    except Exception as exc:
        logger.debug("SetProcessDpiAwarenessContext failed: %s", exc)

    # 2. Windows 8.1+: shcore.SetProcessDpiAwareness(PROCESS_PER_MONITOR_DPI_AWARE = 2)
    try:
        shcore = ctypes.WinDLL("shcore", use_last_error=True)
        set_awareness = getattr(shcore, "SetProcessDpiAwareness", None)
        if set_awareness is not None:
            set_awareness.argtypes = [ctypes.c_int]
            set_awareness.restype = ctypes.c_long
            hr = int(set_awareness(_PROCESS_PER_MONITOR_DPI_AWARE))
            if hr == 0 or (hr & 0xFFFFFFFF) == _E_ACCESSDENIED:
                _dpi_awareness_done = True
                return True
    except Exception as exc:
        logger.debug("SetProcessDpiAwareness failed: %s", exc)

    # 3. Windows Vista+: user32.SetProcessDPIAware()
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        set_legacy = getattr(user32, "SetProcessDPIAware", None)
        if set_legacy is not None:
            set_legacy.argtypes = []
            set_legacy.restype = wintypes.BOOL
            if bool(set_legacy()):
                _dpi_awareness_done = True
                return True
    except Exception as exc:
        logger.debug("SetProcessDPIAware failed: %s", exc)

    return False


def _get_cursor_windows() -> Point | None:
    from ctypes import wintypes

    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        pt = wintypes.POINT()
        user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        user32.GetCursorPos.restype = wintypes.BOOL
        if user32.GetCursorPos(ctypes.byref(pt)):
            return Point(int(pt.x), int(pt.y))
    except Exception as exc:
        logger.debug("Win32 GetCursorPos failed: %s", exc)
    return None


def _get_cursor_macos() -> Point | None:
    try:
        cg_path = "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
        cf_path = "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
        cg = ctypes.CDLL(cg_path)
        cf = ctypes.CDLL(cf_path)

        class _CGPoint(ctypes.Structure):
            _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

        cg.CGEventCreate.argtypes = [ctypes.c_void_p]
        cg.CGEventCreate.restype = ctypes.c_void_p
        cg.CGEventGetLocation.argtypes = [ctypes.c_void_p]
        cg.CGEventGetLocation.restype = _CGPoint
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        cf.CFRelease.restype = None

        event = cg.CGEventCreate(None)
        if event:
            try:
                loc = cg.CGEventGetLocation(event)
                return Point(int(round(loc.x)), int(round(loc.y)))
            finally:
                cf.CFRelease(event)
    except Exception as exc:
        logger.debug("macOS CoreGraphics cursor query failed: %s", exc)
    return None


def _get_cursor_x11() -> Point | None:
    try:
        libx11 = ctypes.CDLL("libX11.so.6")
        libx11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        libx11.XOpenDisplay.restype = ctypes.c_void_p
        libx11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        libx11.XDefaultRootWindow.restype = ctypes.c_ulong
        libx11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        libx11.XCloseDisplay.restype = ctypes.c_int
        libx11.XQueryPointer.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_uint),
        ]
        libx11.XQueryPointer.restype = ctypes.c_int

        display = libx11.XOpenDisplay(None)
        if not display:
            return None
        try:
            root = libx11.XDefaultRootWindow(display)
            root_ret = ctypes.c_ulong()
            child_ret = ctypes.c_ulong()
            root_x = ctypes.c_int()
            root_y = ctypes.c_int()
            win_x = ctypes.c_int()
            win_y = ctypes.c_int()
            mask = ctypes.c_uint()
            ok = libx11.XQueryPointer(
                display,
                root,
                ctypes.byref(root_ret),
                ctypes.byref(child_ret),
                ctypes.byref(root_x),
                ctypes.byref(root_y),
                ctypes.byref(win_x),
                ctypes.byref(win_y),
                ctypes.byref(mask),
            )
            if ok:
                return Point(int(root_x.value), int(root_y.value))
        finally:
            libx11.XCloseDisplay(display)
    except Exception as exc:
        logger.debug("X11 cursor query failed: %s", exc)
    return None


def _get_cursor_pynput() -> Point | None:
    try:
        from pynput.mouse import Controller  # type: ignore[import-untyped]

        pos = Controller().position
        if pos is not None and len(pos) >= 2:
            return Point(int(round(pos[0])), int(round(pos[1])))
    except Exception as exc:
        logger.debug("pynput cursor fallback failed: %s", exc)
    return None


def get_cursor_position() -> Point:
    """Return the current pointer location in virtual screen coordinates."""
    pt: Point | None = None
    if sys.platform == "win32":
        pt = _get_cursor_windows()
    elif sys.platform == "darwin":
        pt = _get_cursor_macos() or _get_cursor_pynput()
    else:
        pt = _get_cursor_x11() or _get_cursor_pynput()

    if pt is not None:
        return pt

    # Safe fallback (e.g., locked desktop / Wayland / headless session):
    # return center of primary monitor so HUD & ROI heuristics stay valid.
    monitors = get_monitors()
    if monitors:
        primary = next((m for m in monitors if m.is_primary), monitors[0])
        return Point(
            primary.left + primary.width // 2,
            primary.top + primary.height // 2,
        )
    return Point(0, 0)


def _get_monitors_windows() -> list[MonitorInfo]:
    from ctypes import wintypes

    enable_dpi_awareness()

    class _RECT(ctypes.Structure):
        _fields_ = [
            ("left", ctypes.c_long),
            ("top", ctypes.c_long),
            ("right", ctypes.c_long),
            ("bottom", ctypes.c_long),
        ]

    class _MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", _RECT),
            ("rcWork", _RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    monitor_enum_proc = ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HMONITOR,
        wintypes.HDC,
        ctypes.POINTER(_RECT),
        wintypes.LPARAM,
    )

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]
    user32.GetMonitorInfoW.restype = wintypes.BOOL
    user32.EnumDisplayMonitors.argtypes = [
        wintypes.HDC,
        ctypes.POINTER(_RECT),
        monitor_enum_proc,
        wintypes.LPARAM,
    ]
    user32.EnumDisplayMonitors.restype = wintypes.BOOL

    shcore: Any = None
    get_dpi_for_monitor: Any = None
    try:
        shcore = ctypes.WinDLL("shcore", use_last_error=True)
        get_dpi_for_monitor = getattr(shcore, "GetDpiForMonitor", None)
        if get_dpi_for_monitor is not None:
            get_dpi_for_monitor.argtypes = [
                wintypes.HMONITOR,
                ctypes.c_int,
                ctypes.POINTER(wintypes.UINT),
                ctypes.POINTER(wintypes.UINT),
            ]
            get_dpi_for_monitor.restype = ctypes.c_long
    except Exception:
        get_dpi_for_monitor = None

    raw_monitors: list[MonitorInfo] = []

    def _callback(hmon: Any, _hdc: Any, _lprect: Any, _lparam: Any) -> bool:
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(_MONITORINFO)
        if not user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            return True

        left = int(info.rcMonitor.left)
        top = int(info.rcMonitor.top)
        width = max(1, int(info.rcMonitor.right - info.rcMonitor.left))
        height = max(1, int(info.rcMonitor.bottom - info.rcMonitor.top))

        work_left = int(info.rcWork.left)
        work_top = int(info.rcWork.top)
        work_width = max(1, int(info.rcWork.right - info.rcWork.left))
        work_height = max(1, int(info.rcWork.bottom - info.rcWork.top))

        is_primary = bool(info.dwFlags & _MONITORINFOF_PRIMARY)

        scale_factor = 1.0
        if get_dpi_for_monitor is not None:
            try:
                dpi_x = wintypes.UINT(96)
                dpi_y = wintypes.UINT(96)
                hr = int(
                    get_dpi_for_monitor(
                        hmon,
                        _MDT_EFFECTIVE_DPI,
                        ctypes.byref(dpi_x),
                        ctypes.byref(dpi_y),
                    )
                )
                if hr == 0 and dpi_x.value > 0:
                    scale_factor = round(dpi_x.value / 96.0, 4)
            except Exception:
                scale_factor = 1.0

        raw_monitors.append(
            MonitorInfo(
                index=len(raw_monitors),
                left=left,
                top=top,
                width=width,
                height=height,
                scale_factor=scale_factor,
                is_primary=is_primary,
                work_left=work_left,
                work_top=work_top,
                work_width=work_width,
                work_height=work_height,
            )
        )
        return True

    cb = monitor_enum_proc(_callback)
    user32.EnumDisplayMonitors(None, None, cb, 0)

    if not raw_monitors:
        return []

    raw_monitors.sort(key=lambda m: (not m.is_primary, m.left, m.top))
    return [
        MonitorInfo(
            index=i,
            left=m.left,
            top=m.top,
            width=m.width,
            height=m.height,
            scale_factor=m.scale_factor,
            is_primary=m.is_primary,
            work_left=m.work_left,
            work_top=m.work_top,
            work_width=m.work_width,
            work_height=m.work_height,
        )
        for i, m in enumerate(raw_monitors)
    ]


def _get_monitors_macos_appkit() -> list[MonitorInfo]:
    try:
        from AppKit import NSScreen  # type: ignore[import-not-found]
    except Exception:
        return []

    try:
        screens = list(NSScreen.screens())
        if not screens:
            return []
        primary_frame = screens[0].frame()
        primary_h = float(primary_frame.size.height)

        monitors: list[MonitorInfo] = []
        for i, scr in enumerate(screens):
            frame = scr.frame()
            vis = scr.visibleFrame()
            scale = float(getattr(scr, "backingScaleFactor", lambda: 1.0)())
            left = int(round(frame.origin.x))
            top = int(round(primary_h - (frame.origin.y + frame.size.height)))
            width = max(1, int(round(frame.size.width)))
            height = max(1, int(round(frame.size.height)))

            w_left = int(round(vis.origin.x))
            w_top = int(round(primary_h - (vis.origin.y + vis.size.height)))
            w_width = max(1, int(round(vis.size.width)))
            w_height = max(1, int(round(vis.size.height)))

            monitors.append(
                MonitorInfo(
                    index=i,
                    left=left,
                    top=top,
                    width=width,
                    height=height,
                    scale_factor=round(scale, 4) if scale > 0 else 1.0,
                    is_primary=(i == 0),
                    work_left=w_left,
                    work_top=w_top,
                    work_width=w_width,
                    work_height=w_height,
                )
            )
        return monitors
    except Exception as exc:
        logger.debug("AppKit NSScreen enumeration failed: %s", exc)
        return []


def _get_monitors_macos_quartz() -> list[MonitorInfo]:
    try:
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")

        class _CGPoint(ctypes.Structure):
            _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

        class _CGSize(ctypes.Structure):
            _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]

        class _CGRect(ctypes.Structure):
            _fields_ = [("origin", _CGPoint), ("size", _CGSize)]

        cg.CGMainDisplayID.argtypes = []
        cg.CGMainDisplayID.restype = ctypes.c_uint32
        cg.CGGetActiveDisplayList.argtypes = [
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.POINTER(ctypes.c_uint32),
        ]
        cg.CGGetActiveDisplayList.restype = ctypes.c_int32
        cg.CGDisplayBounds.argtypes = [ctypes.c_uint32]
        cg.CGDisplayBounds.restype = _CGRect
        cg.CGDisplayCopyDisplayMode.argtypes = [ctypes.c_uint32]
        cg.CGDisplayCopyDisplayMode.restype = ctypes.c_void_p
        cg.CGDisplayModeGetPixelWidth.argtypes = [ctypes.c_void_p]
        cg.CGDisplayModeGetPixelWidth.restype = ctypes.c_size_t
        cg.CGDisplayModeRelease.argtypes = [ctypes.c_void_p]
        cg.CGDisplayModeRelease.restype = None

        max_displays = 32
        ids = (ctypes.c_uint32 * max_displays)()
        count = ctypes.c_uint32(0)
        if cg.CGGetActiveDisplayList(max_displays, ids, ctypes.byref(count)) != 0 or count.value == 0:
            return []

        main_id = cg.CGMainDisplayID()
        raw: list[MonitorInfo] = []
        for idx in range(int(count.value)):
            did = int(ids[idx])
            rect = cg.CGDisplayBounds(did)
            left = int(round(rect.origin.x))
            top = int(round(rect.origin.y))
            width = max(1, int(round(rect.size.width)))
            height = max(1, int(round(rect.size.height)))
            scale = 1.0
            mode = cg.CGDisplayCopyDisplayMode(did)
            if mode:
                try:
                    pixel_w = int(cg.CGDisplayModeGetPixelWidth(mode))
                    if pixel_w > 0 and width > 0:
                        scale = round(pixel_w / float(width), 4)
                finally:
                    cg.CGDisplayModeRelease(mode)
            raw.append(
                MonitorInfo(
                    index=idx,
                    left=left,
                    top=top,
                    width=width,
                    height=height,
                    scale_factor=scale,
                    is_primary=(did == main_id),
                    work_left=left,
                    work_top=top,
                    work_width=width,
                    work_height=height,
                )
            )

        raw.sort(key=lambda m: (not m.is_primary, m.left, m.top))
        return [
            MonitorInfo(
                index=i,
                left=m.left,
                top=m.top,
                width=m.width,
                height=m.height,
                scale_factor=m.scale_factor,
                is_primary=m.is_primary,
                work_left=m.work_left,
                work_top=m.work_top,
                work_width=m.work_width,
                work_height=m.work_height,
            )
            for i, m in enumerate(raw)
        ]
    except Exception as exc:
        logger.debug("macOS Quartz monitor enumeration failed: %s", exc)
        return []


def _get_monitors_mss() -> list[MonitorInfo]:
    try:
        import mss

        cls = getattr(mss, "MSS", None) or mss.mss
        with cls() as sct:
            raw_list = list(sct.monitors[1:]) if len(sct.monitors) > 1 else list(sct.monitors)
            monitors: list[MonitorInfo] = []
            for i, item in enumerate(raw_list):
                left = int(item.get("left", 0))
                top = int(item.get("top", 0))
                width = max(1, int(item.get("width", 1920)))
                height = max(1, int(item.get("height", 1080)))
                is_primary = bool(item.get("is_primary", i == 0 or (left == 0 and top == 0)))
                monitors.append(
                    MonitorInfo(
                        index=i,
                        left=left,
                        top=top,
                        width=width,
                        height=height,
                        scale_factor=1.0,
                        is_primary=is_primary,
                        work_left=left,
                        work_top=top,
                        work_width=width,
                        work_height=height,
                    )
                )
            if monitors and not any(m.is_primary for m in monitors):
                first = monitors[0]
                monitors[0] = MonitorInfo(
                    index=0,
                    left=first.left,
                    top=first.top,
                    width=first.width,
                    height=first.height,
                    scale_factor=first.scale_factor,
                    is_primary=True,
                    work_left=first.work_left,
                    work_top=first.work_top,
                    work_width=first.work_width,
                    work_height=first.work_height,
                )
            return monitors
    except Exception as exc:
        logger.debug("mss monitor enumeration failed: %s", exc)
        return []


_XRANDR_MODE_RE = re.compile(
    r"^\S+\s+connected\s+(?P<primary>primary\s+)?(?P<w>\d+)x(?P<h>\d+)\+(?P<x>-?\d+)\+(?P<y>-?\d+)"
)


def _get_monitors_linux_xrandr() -> list[MonitorInfo]:
    xrandr = shutil.which("xrandr")
    if not xrandr:
        return []
    try:
        proc = subprocess.run(
            [xrandr, "--query"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if proc.returncode != 0:
            return []
        monitors: list[MonitorInfo] = []
        for line in proc.stdout.splitlines():
            match = _XRANDR_MODE_RE.match(line.strip())
            if not match:
                continue
            w = max(1, int(match.group("w")))
            h = max(1, int(match.group("h")))
            x = int(match.group("x"))
            y = int(match.group("y"))
            is_primary = bool(match.group("primary"))
            monitors.append(
                MonitorInfo(
                    index=len(monitors),
                    left=x,
                    top=y,
                    width=w,
                    height=h,
                    scale_factor=1.0,
                    is_primary=is_primary,
                    work_left=x,
                    work_top=y,
                    work_width=w,
                    work_height=h,
                )
            )
        if not monitors:
            return []
        if not any(m.is_primary for m in monitors):
            first = monitors[0]
            monitors[0] = MonitorInfo(
                index=0,
                left=first.left,
                top=first.top,
                width=first.width,
                height=first.height,
                scale_factor=1.0,
                is_primary=True,
                work_left=first.work_left,
                work_top=first.work_top,
                work_width=first.work_width,
                work_height=first.work_height,
            )
        monitors.sort(key=lambda m: (not m.is_primary, m.left, m.top))
        return [
            MonitorInfo(
                index=i,
                left=m.left,
                top=m.top,
                width=m.width,
                height=m.height,
                scale_factor=m.scale_factor,
                is_primary=m.is_primary,
                work_left=m.work_left,
                work_top=m.work_top,
                work_width=m.work_width,
                work_height=m.work_height,
            )
            for i, m in enumerate(monitors)
        ]
    except Exception as exc:
        logger.debug("xrandr monitor enumeration failed: %s", exc)
        return []


def get_monitors() -> list[MonitorInfo]:
    """Return all active displays in virtual-desktop coordinates with work areas."""
    monitors: list[MonitorInfo] = []

    if sys.platform == "win32":
        try:
            monitors = _get_monitors_windows()
        except Exception as exc:
            logger.debug("Win32 monitor enumeration failed: %s", exc)
        if not monitors:
            monitors = _get_monitors_mss()
    elif sys.platform == "darwin":
        monitors = _get_monitors_macos_appkit() or _get_monitors_macos_quartz() or _get_monitors_mss()
    else:
        # On Wayland without XWayland DISPLAY, mss may fail; fall back cleanly to xrandr.
        if os.environ.get("DISPLAY"):
            monitors = _get_monitors_mss() or _get_monitors_linux_xrandr()
        else:
            monitors = _get_monitors_linux_xrandr() or _get_monitors_mss()

    return monitors if monitors else [_default_monitor()]


def get_virtual_desktop_bounds(monitors: list[MonitorInfo] | None = None) -> tuple[int, int, int, int]:
    """Return (left, top, width, height) bounding box covering all active monitors."""
    mons = monitors if monitors is not None else get_monitors()
    if not mons:
        d = _default_monitor()
        return (d.left, d.top, d.width, d.height)
    min_x = min(m.left for m in mons)
    min_y = min(m.top for m in mons)
    max_x = max(m.left + m.width for m in mons)
    max_y = max(m.top + m.height for m in mons)
    return (min_x, min_y, max(1, max_x - min_x), max(1, max_y - min_y))


def get_monitor_for_point(pt: Point, monitors: list[MonitorInfo] | None = None) -> MonitorInfo:
    """Find the monitor containing `pt`, or the closest monitor if outside bounds."""
    mons = monitors if monitors is not None else get_monitors()
    if not mons:
        return _default_monitor()

    if isinstance(pt, Point):
        px, py = pt.x, pt.y
    else:
        px, py = int(pt[0]), int(pt[1])  # type: ignore[index]

    for mon in mons:
        if mon.left <= px < (mon.left + mon.width) and mon.top <= py < (mon.top + mon.height):
            return mon

    def _dist_sq(mon: MonitorInfo) -> tuple[int, int, int]:
        cx = max(mon.left, min(px, mon.left + mon.width - 1))
        cy = max(mon.top, min(py, mon.top + mon.height - 1))
        dx = px - cx
        dy = py - cy
        return (dx * dx + dy * dy, 0 if mon.is_primary else 1, mon.index)

    return min(mons, key=_dist_sq)
