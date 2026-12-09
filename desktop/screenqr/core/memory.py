"""Low-RAM working-set trimming and process priority helpers for ScreenQR.

Provides lightweight, stdlib-only cross-OS runtime utilities:
- ``get_process_rss_mb()``: current process resident set size (working set on Windows)
- ``trim_working_set()``: garbage collection + OS working-set / allocator trim
- ``set_process_priority()``: keep background tray idle priority while boosting active scans
"""

from __future__ import annotations

import ctypes
import gc
import logging
import os
import sys
from typing import Any, Literal

logger = logging.getLogger(__name__)

PriorityLevel = Literal["idle", "normal", "high"]

# Win32 priority class constants
_BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
_NORMAL_PRIORITY_CLASS = 0x00000020
_HIGH_PRIORITY_CLASS = 0x00000080

_WIN32_PRIORITY_MAP: dict[str, int] = {
    "idle": _BELOW_NORMAL_PRIORITY_CLASS,
    "normal": _NORMAL_PRIORITY_CLASS,
    "high": _HIGH_PRIORITY_CLASS,
}

_POSIX_NICE_MAP: dict[str, int] = {
    "idle": 5,
    "normal": 0,
    "high": -5,
}

if sys.platform == "win32":
    from ctypes import wintypes

    class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]


def _win32_current_process() -> tuple[Any, Any]:
    """Return ``(kernel32, current_process_handle)`` with 64-bit safe argtypes."""
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    get_current = kernel32.GetCurrentProcess
    get_current.argtypes = []
    get_current.restype = wintypes.HANDLE
    return kernel32, get_current()


def _get_rss_windows_mb() -> float:
    from ctypes import wintypes

    kernel32, handle = _win32_current_process()
    counters = _PROCESS_MEMORY_COUNTERS()
    counters.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS)

    fn = None
    try:
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        fn = psapi.GetProcessMemoryInfo
    except OSError:
        fn = getattr(kernel32, "K32GetProcessMemoryInfo", None)

    if fn is None:
        return 0.0

    fn.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_PROCESS_MEMORY_COUNTERS),
        wintypes.DWORD,
    ]
    fn.restype = wintypes.BOOL
    ok = fn(handle, ctypes.byref(counters), counters.cb)
    if not ok:
        return 0.0
    return float(counters.WorkingSetSize) / (1024.0 * 1024.0)


def _get_rss_posix_mb() -> float:
    # Linux /proc/self/statm reports live RSS pages (field 1), more accurate than ru_maxrss peak
    if sys.platform.startswith("linux"):
        try:
            with open("/proc/self/statm", "r", encoding="utf-8") as fh:
                parts = fh.read().split()
            if len(parts) >= 2:
                rss_pages = int(parts[1])
                page_size = os.sysconf("SC_PAGE_SIZE")
                if rss_pages > 0 and page_size > 0:
                    return float(rss_pages * page_size) / (1024.0 * 1024.0)
        except (OSError, ValueError, AttributeError):
            pass

    try:
        import resource

        usage = resource.getrusage(resource.RUSAGE_SELF)
        max_rss = float(usage.ru_maxrss)
        if max_rss <= 0.0:
            return 0.0
        # macOS reports ru_maxrss in bytes; Linux / BSD report kilobytes
        if sys.platform == "darwin":
            return max_rss / (1024.0 * 1024.0)
        return max_rss / 1024.0
    except Exception:
        return 0.0


def get_process_rss_mb() -> float:
    """Return current process resident memory (working set) in megabytes."""
    try:
        if sys.platform == "win32":
            return round(_get_rss_windows_mb(), 3)
        return round(_get_rss_posix_mb(), 3)
    except Exception:
        logger.debug("get_process_rss_mb failed", exc_info=True)
        return 0.0


def _trim_windows_working_set() -> bool:
    from ctypes import wintypes

    kernel32, handle = _win32_current_process()

    # Primary: psapi.EmptyWorkingSet (or kernel32.K32EmptyWorkingSet)
    try:
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        empty_ws = psapi.EmptyWorkingSet
        empty_ws.argtypes = [wintypes.HANDLE]
        empty_ws.restype = wintypes.BOOL
        if empty_ws(handle):
            return True
    except OSError:
        pass

    # Fallback 1: SetProcessWorkingSetSizeEx(-1, -1, 0)
    try:
        set_ws_ex = kernel32.SetProcessWorkingSetSizeEx
        set_ws_ex.argtypes = [
            wintypes.HANDLE,
            ctypes.c_size_t,
            ctypes.c_size_t,
            wintypes.DWORD,
        ]
        set_ws_ex.restype = wintypes.BOOL
        neg_one = ctypes.c_size_t(-1)
        if set_ws_ex(handle, neg_one, neg_one, wintypes.DWORD(0)):
            return True
    except (OSError, AttributeError):
        pass

    # Fallback 2: legacy SetProcessWorkingSetSize(-1, -1)
    try:
        set_ws = kernel32.SetProcessWorkingSetSize
        set_ws.argtypes = [wintypes.HANDLE, ctypes.c_size_t, ctypes.c_size_t]
        set_ws.restype = wintypes.BOOL
        neg_one = ctypes.c_size_t(-1)
        return bool(set_ws(handle, neg_one, neg_one))
    except (OSError, AttributeError):
        return False


def _trim_linux_malloc() -> bool:
    try:
        libc = ctypes.CDLL("libc.so.6")
        malloc_trim = libc.malloc_trim
        malloc_trim.argtypes = [ctypes.c_size_t]
        malloc_trim.restype = ctypes.c_int
        return bool(malloc_trim(0))
    except (OSError, AttributeError):
        return False


def trim_working_set(*, run_gc: bool = True) -> dict[str, float]:
    """Run Python GC and ask the OS to reclaim unused working-set pages.

    Safe no-op on platforms or environments where OS trimming is unsupported.
    Returns ``{"before_mb": ..., "after_mb": ..., "reclaimed_mb": ...}``.
    """
    before_mb = get_process_rss_mb()

    if run_gc:
        try:
            gc.collect()
        except Exception:
            logger.debug("gc.collect failed during trim_working_set", exc_info=True)

    try:
        if sys.platform == "win32":
            _trim_windows_working_set()
        elif sys.platform.startswith("linux"):
            _trim_linux_malloc()
    except Exception:
        logger.debug("OS working-set trim failed", exc_info=True)

    after_mb = get_process_rss_mb()
    reclaimed_mb = round(max(0.0, before_mb - after_mb), 3)
    return {
        "before_mb": round(before_mb, 3),
        "after_mb": round(after_mb, 3),
        "reclaimed_mb": reclaimed_mb,
    }


def set_process_priority(level: PriorityLevel = "idle") -> bool:
    """Adjust process scheduling priority for zero-interference idle vs fast scans.

    - ``"idle"``: ``BELOW_NORMAL_PRIORITY_CLASS`` on Windows, nice +5 on POSIX
    - ``"normal"``: ``NORMAL_PRIORITY_CLASS`` on Windows, nice 0 on POSIX
    - ``"high"``: ``HIGH_PRIORITY_CLASS`` on Windows, nice -5 (best-effort) on POSIX
    """
    key = str(level or "idle").strip().lower()
    if key not in _WIN32_PRIORITY_MAP:
        raise ValueError(f"Unsupported process priority level: {level!r}")

    try:
        if sys.platform == "win32":
            from ctypes import wintypes

            kernel32, handle = _win32_current_process()
            set_prio = kernel32.SetPriorityClass
            set_prio.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            set_prio.restype = wintypes.BOOL
            return bool(set_prio(handle, wintypes.DWORD(_WIN32_PRIORITY_MAP[key])))

        target_nice = _POSIX_NICE_MAP[key]
        if hasattr(os, "setpriority") and hasattr(os, "PRIO_PROCESS"):
            try:
                os.setpriority(os.PRIO_PROCESS, 0, target_nice)
                return True
            except PermissionError:
                # Non-root POSIX processes cannot lower nice below current value
                return False
            except OSError:
                return False

        if hasattr(os, "nice"):
            try:
                current = os.nice(0)
                delta = target_nice - current
                if delta != 0:
                    os.nice(delta)
                return True
            except OSError:
                return False
    except Exception:
        logger.debug("set_process_priority(%r) failed", level, exc_info=True)
    return False
