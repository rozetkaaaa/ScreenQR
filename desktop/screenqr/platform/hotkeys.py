"""Global hotkey listener and Hold-to-Scan live radar state machine.

Supports:
  1. Instant full-screen scan hotkey (`hotkey_scan`, default ctrl+shift+q / cmd+shift+q)
  2. Hold-to-Scan live radar (`hotkey_hold`, default ctrl+alt+q / cmd+alt+q):
     pressing fires `on_hold_start()`, holding polls at `hold_poll_hz` calling
     `on_hold_tick()`, releasing fires `on_hold_end()`.
  3. Region snip hotkey (`hotkey_snip`, default ctrl+shift+a / cmd+shift+a).

Backends:
  - Windows (`win32`): Native Win32 `RegisterHotKey` on a dedicated daemon
    message-pump thread (zero CPU idle, layout-independent VK codes, works over
    fullscreen/elevated windows) paired with on-demand `GetAsyncKeyState` polling
    strictly while `hotkey_hold` is held down.
  - macOS / Linux (or fallback): `pynput.keyboard.Listener` with normalized
    pressed-key tracking for both instant and Hold-to-Scan chords.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import queue
import sys
import threading
import time
from typing import Any, Callable, Literal

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

logger = logging.getLogger(__name__)

# Canonical modifier order for formatting
_MODIFIER_ORDER: tuple[str, ...] = ("ctrl", "cmd", "alt", "shift")

_MODIFIER_ALIASES: dict[str, str] = {
    "ctrl": "ctrl",
    "control": "ctrl",
    "lctrl": "ctrl",
    "rctrl": "ctrl",
    "ctrl_l": "ctrl",
    "ctrl_r": "ctrl",
    "shift": "shift",
    "lshift": "shift",
    "rshift": "shift",
    "shift_l": "shift",
    "shift_r": "shift",
    "alt": "alt",
    "option": "alt",
    "opt": "alt",
    "lalt": "alt",
    "ralt": "alt",
    "alt_l": "alt",
    "alt_r": "alt",
    "alt_gr": "alt",
    "cmd": "cmd",
    "command": "cmd",
    "win": "cmd",
    "windows": "cmd",
    "super": "cmd",
    "meta": "cmd",
    "cmd_l": "cmd",
    "cmd_r": "cmd",
    "lwin": "cmd",
    "rwin": "cmd",
}

_KEY_ALIASES: dict[str, str] = {
    "space": "space",
    "spacebar": "space",
    "enter": "enter",
    "return": "enter",
    "tab": "tab",
    "esc": "esc",
    "escape": "esc",
    "backspace": "backspace",
    "bksp": "backspace",
    "delete": "delete",
    "del": "delete",
    "insert": "insert",
    "ins": "insert",
    "home": "home",
    "end": "end",
    "pageup": "pageup",
    "page_up": "pageup",
    "pgup": "pageup",
    "pagedown": "pagedown",
    "page_down": "pagedown",
    "pgdn": "pagedown",
    "up": "up",
    "down": "down",
    "left": "left",
    "right": "right",
    "printscreen": "printscreen",
    "print_screen": "printscreen",
    "prtsc": "printscreen",
    "snapshot": "printscreen",
    "pause": "pause",
    "break": "pause",
    "-": "minus",
    "minus": "minus",
    "=": "equal",
    "equal": "equal",
    "equals": "equal",
    "plus": "plus",
    ",": "comma",
    "comma": "comma",
    ".": "period",
    "period": "period",
    "/": "slash",
    "slash": "slash",
    "\\": "backslash",
    "backslash": "backslash",
    ";": "semicolon",
    "semicolon": "semicolon",
    "'": "quote",
    "quote": "quote",
    "`": "grave",
    "grave": "grave",
    "tilde": "grave",
    "[": "lbracket",
    "lbracket": "lbracket",
    "]": "rbracket",
    "rbracket": "rbracket",
}

# Standard Russian ЙЦУКЕН -> physical QWERTY fallback for layout-independent
# hotkeys on macOS / Wayland where pynput may only deliver localized chars.
_CYRILLIC_TO_LATIN: dict[str, str] = {
    "й": "q",
    "ц": "w",
    "у": "e",
    "к": "r",
    "е": "t",
    "н": "y",
    "г": "u",
    "ш": "i",
    "щ": "o",
    "з": "p",
    "ф": "a",
    "ы": "s",
    "в": "d",
    "а": "f",
    "п": "g",
    "р": "h",
    "о": "j",
    "л": "k",
    "д": "l",
    "я": "z",
    "ч": "x",
    "с": "c",
    "м": "v",
    "и": "b",
    "т": "n",
    "ь": "m",
}

# Win32 constants
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

WM_QUIT = 0x0012
WM_HOTKEY = 0x0312
WM_APP_UPDATE = 0x8001
WM_APP_STOP = 0x8002
PM_NOREMOVE = 0x0000

_WIN32_MOD_FLAGS: dict[str, int] = {
    "alt": MOD_ALT,
    "ctrl": MOD_CONTROL,
    "shift": MOD_SHIFT,
    "cmd": MOD_WIN,
}

_WIN32_MOD_VKS: dict[str, tuple[int, ...]] = {
    "ctrl": (0x11, 0xA2, 0xA3),  # VK_CONTROL, VK_LCONTROL, VK_RCONTROL
    "shift": (0x10, 0xA0, 0xA1),  # VK_SHIFT, VK_LSHIFT, VK_RSHIFT
    "alt": (0x12, 0xA4, 0xA5),  # VK_MENU, VK_LMENU, VK_RMENU
    "cmd": (0x5B, 0x5C),  # VK_LWIN, VK_RWIN
}

_WIN32_NAMED_VKS: dict[str, int] = {
    "backspace": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "pause": 0x13,
    "esc": 0x1B,
    "space": 0x20,
    "pageup": 0x21,
    "pagedown": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "printscreen": 0x2C,
    "insert": 0x2D,
    "delete": 0x2E,
    "semicolon": 0xBA,
    "equal": 0xBB,
    "plus": 0xBB,
    "comma": 0xBC,
    "minus": 0xBD,
    "period": 0xBE,
    "slash": 0xBF,
    "grave": 0xC0,
    "lbracket": 0xDB,
    "backslash": 0xDC,
    "rbracket": 0xDD,
    "quote": 0xDE,
}

_HOTKEY_IDS: dict[str, int] = {
    "scan": 1,
    "hold": 2,
    "snip": 3,
}
_ID_TO_ACTION: dict[int, str] = {v: k for k, v in _HOTKEY_IDS.items()}


def _default_scan_hotkey() -> str:
    return "cmd+shift+q" if sys.platform == "darwin" else "ctrl+shift+q"


def _default_hold_hotkey() -> str:
    return "cmd+alt+q" if sys.platform == "darwin" else "ctrl+alt+q"


def _default_snip_hotkey() -> str:
    return "cmd+shift+a" if sys.platform == "darwin" else "ctrl+shift+a"


def parse_hotkey(spec: str) -> tuple[frozenset[str], str]:
    """Parse a human-readable hotkey string into `(frozenset(modifiers), main_key)`.

    Examples:
        `parse_hotkey("ctrl+shift+q")` -> `(frozenset({"ctrl", "shift"}), "q")`
        `parse_hotkey("Cmd + Alt + Q")` -> `(frozenset({"cmd", "alt"}), "q")`
        `parse_hotkey("F9")` -> `(frozenset(), "f9")`

    Raises:
        ValueError: If `spec` is empty, missing a main key, has multiple main
            keys, or contains an unrecognized key token.
    """
    if not isinstance(spec, str) or not spec.strip():
        raise ValueError("Hotkey specification must be a non-empty string.")

    raw_parts = [part.strip() for part in spec.split("+")]
    if any(not part for part in raw_parts):
        raise ValueError(f"Malformed hotkey specification: {spec!r}")

    modifiers: set[str] = set()
    keys: list[str] = []

    for part in raw_parts:
        token = part.lower()
        if token.startswith("<") and token.endswith(">") and len(token) > 2:
            token = token[1:-1].strip()

        if token in _MODIFIER_ALIASES:
            modifiers.add(_MODIFIER_ALIASES[token])
            continue

        normalized_key = _normalize_main_key(token)
        if normalized_key is None:
            raise ValueError(f"Unsupported key token {part!r} in hotkey {spec!r}")
        keys.append(normalized_key)

    if len(keys) == 0:
        raise ValueError(f"Hotkey specification {spec!r} must include a non-modifier key.")
    if len(keys) > 1:
        raise ValueError(
            f"Hotkey specification {spec!r} contains multiple main keys: {keys!r}"
        )

    return (frozenset(modifiers), keys[0])


def _normalize_main_key(token: str) -> str | None:
    if token in _KEY_ALIASES:
        return _KEY_ALIASES[token]
    if len(token) == 1 and token.isascii() and token.isalnum():
        return token.lower()
    if token.startswith("f") and token[1:].isdigit():
        num = int(token[1:])
        if 1 <= num <= 24:
            return f"f{num}"
    return None


def format_hotkey(modifiers: frozenset[str], key: str) -> str:
    """Format a parsed hotkey back into canonical string form."""
    ordered = [m for m in _MODIFIER_ORDER if m in modifiers]
    return "+".join([*ordered, key])


def key_to_win32_vk(key: str) -> int:
    """Translate a canonical main key name into a Win32 virtual-key code."""
    if len(key) == 1 and "a" <= key <= "z":
        return ord(key.upper())
    if len(key) == 1 and "0" <= key <= "9":
        return ord(key)
    if key.startswith("f") and key[1:].isdigit():
        num = int(key[1:])
        if 1 <= num <= 24:
            return 0x70 + (num - 1)
    if key in _WIN32_NAMED_VKS:
        return _WIN32_NAMED_VKS[key]
    raise ValueError(f"Key {key!r} has no Win32 virtual-key mapping.")


def modifiers_to_win32_flags(modifiers: frozenset[str], norepeat: bool = True) -> int:
    """Translate canonical modifier names into Win32 `RegisterHotKey` flags."""
    flags = MOD_NOREPEAT if norepeat else 0
    for mod in modifiers:
        if mod not in _WIN32_MOD_FLAGS:
            raise ValueError(f"Unknown modifier {mod!r}")
        flags |= _WIN32_MOD_FLAGS[mod]
    return flags


def _safe_call(cb: Callable[[], Any] | None, label: str) -> None:
    if cb is None:
        return
    try:
        cb()
    except Exception:
        logger.exception("Unhandled exception in hotkey callback %s", label)


class HoldToScanStateMachine:
    """Thread-safe Hold-to-Scan live radar state machine.

    Transitions:
        IDLE --(trigger_press)--> HOLDING  [fires `on_hold_start()`, then polls
                                            `is_held_fn()` at `poll_hz` calling
                                            `on_hold_tick()` while held]
        HOLDING --(released / trigger_release / stop)--> IDLE [fires `on_hold_end()`
                                                               exactly once]

    Consumes zero CPU while IDLE (background poll thread blocks on a Condition
    until a press occurs and exits cleanly on `stop()`).
    """

    def __init__(
        self,
        is_held_fn: Callable[[], bool],
        on_hold_start: Callable[[], Any] | None = None,
        on_hold_tick: Callable[[], Any] | None = None,
        on_hold_end: Callable[[], Any] | None = None,
        poll_hz: int = 10,
        enabled: bool = True,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._is_held_fn = is_held_fn
        self._on_hold_start = on_hold_start
        self._on_hold_tick = on_hold_tick
        self._on_hold_end = on_hold_end
        self._poll_hz = max(1, int(poll_hz))
        self._enabled = bool(enabled)
        self._monotonic = monotonic

        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._state: Literal["idle", "holding"] = "idle"
        self._stopped = False
        self._release_requested = False
        self._session_id = 0
        self._thread: threading.Thread | None = None

    @property
    def state(self) -> Literal["idle", "holding"]:
        with self._lock:
            return self._state

    @property
    def is_holding(self) -> bool:
        with self._lock:
            return self._state == "holding"

    @property
    def poll_hz(self) -> int:
        with self._lock:
            return self._poll_hz

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    def configure(
        self,
        *,
        poll_hz: int | None = None,
        enabled: bool | None = None,
    ) -> None:
        with self._lock:
            if poll_hz is not None:
                self._poll_hz = max(1, int(poll_hz))
            if enabled is not None:
                self._enabled = bool(enabled)
                if not self._enabled and self._state == "holding":
                    self._release_requested = True
                    self._cond.notify_all()

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stopped = False
            self._state = "idle"
            self._release_requested = False
            self._thread = threading.Thread(
                target=self._run_loop,
                name="ScreenQR-HoldRadar",
                daemon=True,
            )
            self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        with self._lock:
            self._stopped = True
            self._release_requested = True
            self._cond.notify_all()
            thread = self._thread
        if thread is not None and thread.is_alive():
            if threading.current_thread() is not thread:
                thread.join(timeout=timeout)
        with self._lock:
            self._thread = None

    def trigger_press(self) -> bool:
        """Enter HOLDING state if currently IDLE and enabled.

        Returns True if a new hold session was started, False otherwise.
        """
        with self._lock:
            if self._stopped or not self._enabled or self._state == "holding":
                return False
            if self._thread is None or not self._thread.is_alive():
                # Auto-start loop if caller invoked trigger_press directly
                self._thread = threading.Thread(
                    target=self._run_loop,
                    name="ScreenQR-HoldRadar",
                    daemon=True,
                )
                self._thread.start()
            self._state = "holding"
            self._release_requested = False
            self._session_id += 1
            self._cond.notify_all()
            return True

    def trigger_release(self) -> bool:
        """Signal that the hold chord has been released.

        Returns True if currently HOLDING and release was queued.
        """
        with self._lock:
            if self._state != "holding":
                return False
            self._release_requested = True
            self._cond.notify_all()
            return True

    def _run_loop(self) -> None:
        while True:
            with self._lock:
                while not self._stopped and self._state != "holding":
                    self._cond.wait()
                if self._stopped:
                    return
                session_id = self._session_id

            # Entered HOLDING state: fire on_hold_start once
            _safe_call(self._on_hold_start, "on_hold_start")

            try:
                while True:
                    with self._lock:
                        if (
                            self._stopped
                            or self._release_requested
                            or self._session_id != session_id
                        ):
                            break
                        period = 1.0 / max(1, self._poll_hz)

                    try:
                        still_held = bool(self._is_held_fn())
                    except Exception:
                        logger.exception("Error polling hold chord state")
                        still_held = False

                    if not still_held:
                        break

                    tick_start = self._monotonic()
                    _safe_call(self._on_hold_tick, "on_hold_tick")
                    elapsed = self._monotonic() - tick_start
                    remaining = period - elapsed

                    with self._lock:
                        if (
                            self._stopped
                            or self._release_requested
                            or self._session_id != session_id
                        ):
                            break
                        if remaining > 0:
                            self._cond.wait(timeout=remaining)
            finally:
                should_emit_end = False
                with self._lock:
                    if self._state == "holding" and self._session_id == session_id:
                        self._state = "idle"
                        self._release_requested = False
                        should_emit_end = True
                if should_emit_end:
                    _safe_call(self._on_hold_end, "on_hold_end")


_WIN32_APIS_CACHE: tuple[Any, Any] | None = None


def _get_win32_apis() -> tuple[Any, Any]:
    global _WIN32_APIS_CACHE
    if _WIN32_APIS_CACHE is not None:
        return _WIN32_APIS_CACHE

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.RegisterHotKey.argtypes = [
        wintypes.HWND,
        ctypes.c_int,
        wintypes.UINT,
        wintypes.UINT,
    ]
    user32.RegisterHotKey.restype = wintypes.BOOL

    user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.UnregisterHotKey.restype = wintypes.BOOL

    user32.PeekMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG),
        wintypes.HWND,
        wintypes.UINT,
        wintypes.UINT,
        wintypes.UINT,
    ]
    user32.PeekMessageW.restype = wintypes.BOOL

    user32.GetMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG),
        wintypes.HWND,
        wintypes.UINT,
        wintypes.UINT,
    ]
    user32.GetMessageW.restype = ctypes.c_int

    user32.PostThreadMessageW.argtypes = [
        wintypes.DWORD,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.PostThreadMessageW.restype = wintypes.BOOL

    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short

    kernel32.GetCurrentThreadId.argtypes = []
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD

    _WIN32_APIS_CACHE = (user32, kernel32)
    return _WIN32_APIS_CACHE


@dataclass(frozen=True)
class _ParsedBindings:
    scan: tuple[frozenset[str], str] | None
    hold: tuple[frozenset[str], str] | None
    snip: tuple[frozenset[str], str] | None


class HotkeyManager:
    """Cross-platform global hotkey manager with Hold-to-Scan live radar support."""

    def __init__(
        self,
        hotkey_scan: str | None = None,
        hotkey_hold: str | None = None,
        hotkey_snip: str | None = None,
        on_scan: Callable[[], Any] | None = None,
        on_hold_start: Callable[[], Any] | None = None,
        on_hold_tick: Callable[[], Any] | None = None,
        on_hold_end: Callable[[], Any] | None = None,
        on_snip: Callable[[], Any] | None = None,
        hold_enabled: bool | None = None,
        hold_poll_hz: int = 10,
        backend: Literal["auto", "win32", "pynput"] = "auto",
        hold_scan_enabled: bool | None = None,
        on_instant_scan: Callable[[], Any] | None = None,
        on_snip_scan: Callable[[], Any] | None = None,
    ) -> None:
        self._scan_spec: str = (
            _default_scan_hotkey() if hotkey_scan is None else hotkey_scan
        )
        self._hold_spec: str = (
            _default_hold_hotkey() if hotkey_hold is None else hotkey_hold
        )
        self._snip_spec: str = (
            _default_snip_hotkey() if hotkey_snip is None else hotkey_snip
        )

        self._on_scan = on_scan if on_scan is not None else on_instant_scan
        self._on_hold_start = on_hold_start
        self._on_hold_tick = on_hold_tick
        self._on_hold_end = on_hold_end
        self._on_snip = on_snip if on_snip is not None else on_snip_scan

        if hold_enabled is not None:
            resolved_hold_enabled = bool(hold_enabled)
        elif hold_scan_enabled is not None:
            resolved_hold_enabled = bool(hold_scan_enabled)
        else:
            resolved_hold_enabled = True

        self._hold_enabled = resolved_hold_enabled
        self._hold_poll_hz = max(1, int(hold_poll_hz))
        self._requested_backend = backend

        self._lock = threading.RLock()
        self._lifecycle_lock = threading.RLock()
        self._paused = False
        self._running = False
        self._active_backend: str | None = None
        self._registration_errors: dict[str, str] = {}
        self._bindings = self._parse_all(
            self._scan_spec, self._hold_spec, self._snip_spec
        )

        # Callback dispatcher thread (keeps message pump / hook non-blocking)
        self._dispatch_queue: queue.Queue[tuple[str, Callable[[], Any]] | None] = (
            queue.Queue()
        )
        self._dispatch_thread: threading.Thread | None = None

        # Win32 backend state
        self._win32_thread: threading.Thread | None = None
        self._win32_tid: int | None = None
        self._win32_ready = threading.Event()
        self._win32_update_done = threading.Event()
        self._win32_registered_ids: set[int] = set()

        # pynput backend state
        self._pynput_listener: Any = None
        self._pressed_keys: set[str] = set()
        self._fired_instant: set[str] = set()

        # Hold-to-Scan state machine
        self._hold_machine = HoldToScanStateMachine(
            is_held_fn=self._is_hold_chord_currently_pressed,
            on_hold_start=self._on_hold_start,
            on_hold_tick=self._on_hold_tick,
            on_hold_end=self._on_hold_end,
            poll_hz=self._hold_poll_hz,
            enabled=self._hold_enabled,
        )

    @property
    def active_backend(self) -> str | None:
        with self._lock:
            return self._active_backend

    @property
    def registration_errors(self) -> dict[str, str]:
        with self._lock:
            return dict(self._registration_errors)

    @property
    def hold_state_machine(self) -> HoldToScanStateMachine:
        return self._hold_machine

    def is_running(self) -> bool:
        with self._lock:
            return self._running

    def is_paused(self) -> bool:
        with self._lock:
            return self._paused

    def is_holding(self) -> bool:
        return self._hold_machine.is_holding

    def pause(self) -> None:
        with self._lock:
            self._paused = True
        self._hold_machine.trigger_release()

    def resume(self) -> None:
        with self._lock:
            self._paused = False

    def set_paused(self, paused: bool) -> None:
        if paused:
            self.pause()
        else:
            self.resume()

    def start(self) -> bool:
        """Start listening for configured global hotkeys. Idempotent."""
        with self._lifecycle_lock:
            with self._lock:
                if self._running:
                    return True
                self._registration_errors.clear()
                hold_poll_hz = self._hold_poll_hz
                hold_enabled = self._hold_enabled

            # Start instant-callback dispatcher
            self._dispatch_queue = queue.Queue()
            self._dispatch_thread = threading.Thread(
                target=self._dispatch_loop,
                name="ScreenQR-HotkeyDispatch",
                daemon=True,
            )
            self._dispatch_thread.start()

            # Start Hold-to-Scan machine
            self._hold_machine.configure(
                poll_hz=hold_poll_hz,
                enabled=hold_enabled,
            )
            self._hold_machine.start()

            backend_choice = self._resolve_backend()
            started = False
            if backend_choice == "win32":
                started = self._start_win32()
                if not started and self._requested_backend == "auto":
                    logger.warning(
                        "Win32 hotkey pump failed to start; falling back to pynput."
                    )
                    started = self._start_pynput()
            else:
                started = self._start_pynput()

            if not started:
                self._stop_helpers()
                with self._lock:
                    self._running = False
                    self._active_backend = None
                return False

            with self._lock:
                self._running = True
            return True

    def stop(self) -> None:
        """Stop all hotkey listeners and join all background threads cleanly."""
        with self._lifecycle_lock:
            with self._lock:
                backend = self._active_backend
                self._running = False
                self._active_backend = None

            # End any active hold session first so on_hold_end fires cleanly
            self._hold_machine.stop(timeout=2.0)

            if backend == "win32":
                self._stop_win32()
            elif backend == "pynput":
                self._stop_pynput()

            self._stop_dispatch()

    def update_hotkeys(
        self,
        hotkey_scan: str | None = None,
        hotkey_hold: str | None = None,
        hotkey_snip: str | None = None,
        hold_enabled: bool | None = None,
        hold_poll_hz: int | None = None,
        hold_scan_enabled: bool | None = None,
    ) -> bool:
        """Update active hotkey bindings and Hold-to-Scan settings live."""
        with self._lifecycle_lock:
            with self._lock:
                new_scan = self._scan_spec if hotkey_scan is None else hotkey_scan
                new_hold = self._hold_spec if hotkey_hold is None else hotkey_hold
                new_snip = self._snip_spec if hotkey_snip is None else hotkey_snip
                # Validate before mutating state
                new_bindings = self._parse_all(new_scan, new_hold, new_snip)

                self._scan_spec = new_scan
                self._hold_spec = new_hold
                self._snip_spec = new_snip
                self._bindings = new_bindings

                if hold_enabled is not None:
                    self._hold_enabled = bool(hold_enabled)
                elif hold_scan_enabled is not None:
                    self._hold_enabled = bool(hold_scan_enabled)

                if hold_poll_hz is not None:
                    self._hold_poll_hz = max(1, int(hold_poll_hz))

                self._hold_machine.configure(
                    poll_hz=self._hold_poll_hz,
                    enabled=self._hold_enabled,
                )

                if not self._running:
                    return True

                backend = self._active_backend
                tid = self._win32_tid
                win32_thread = self._win32_thread

            if backend == "win32" and tid is not None and win32_thread is not None:
                self._win32_update_done.clear()
                posted = self._post_win32_thread_message(tid, WM_APP_UPDATE)
                if posted:
                    return self._win32_update_done.wait(timeout=2.0)
                return False

            if backend == "pynput":
                with self._lock:
                    self._fired_instant.clear()
                return True

            return True

    def __enter__(self) -> "HotkeyManager":
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()

    # ------------------------------------------------------------------
    # Internal parsing & dispatching
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_optional(spec: str) -> tuple[frozenset[str], str] | None:
        if not spec or not spec.strip():
            return None
        return parse_hotkey(spec)

    def _parse_all(
        self, scan_spec: str, hold_spec: str, snip_spec: str
    ) -> _ParsedBindings:
        return _ParsedBindings(
            scan=self._parse_optional(scan_spec),
            hold=self._parse_optional(hold_spec),
            snip=self._parse_optional(snip_spec),
        )

    def _resolve_backend(self) -> Literal["win32", "pynput"]:
        if self._requested_backend == "win32":
            if sys.platform != "win32":
                raise RuntimeError("Win32 hotkey backend is only supported on Windows.")
            return "win32"
        if self._requested_backend == "pynput":
            return "pynput"
        return "win32" if sys.platform == "win32" else "pynput"

    def _dispatch_loop(self) -> None:
        while True:
            item = self._dispatch_queue.get()
            if item is None:
                return
            label, cb = item
            _safe_call(cb, label)

    def _enqueue_callback(self, label: str, cb: Callable[[], Any] | None) -> None:
        if cb is None:
            return
        self._dispatch_queue.put((label, cb))

    def _stop_dispatch(self) -> None:
        thread = self._dispatch_thread
        if thread is not None and thread.is_alive():
            self._dispatch_queue.put(None)
            if threading.current_thread() is not thread:
                thread.join(timeout=2.0)
        self._dispatch_thread = None

    def _stop_helpers(self) -> None:
        self._hold_machine.stop(timeout=2.0)
        self._stop_dispatch()

    def _handle_triggered_action(self, action: str) -> None:
        with self._lock:
            if self._paused or not self._running:
                return
            hold_enabled = self._hold_enabled

        if action == "scan":
            self._enqueue_callback("on_scan", self._on_scan)
        elif action == "snip":
            self._enqueue_callback("on_snip", self._on_snip)
        elif action == "hold" and hold_enabled:
            self._hold_machine.trigger_press()

    # ------------------------------------------------------------------
    # Win32 RegisterHotKey + GetAsyncKeyState backend
    # ------------------------------------------------------------------

    @staticmethod
    def _configure_win32_apis() -> tuple[Any, Any]:
        return _get_win32_apis()

    def _start_win32(self) -> bool:
        if sys.platform != "win32":
            return False
        self._win32_ready.clear()
        self._win32_tid = None
        self._win32_thread = threading.Thread(
            target=self._win32_message_pump,
            name="ScreenQR-Win32Hotkeys",
            daemon=True,
        )
        self._win32_thread.start()
        if not self._win32_ready.wait(timeout=3.0):
            logger.error("Timed out waiting for Win32 hotkey message pump startup.")
            self._stop_win32()
            return False
        if self._win32_tid is None or not self._win32_thread.is_alive():
            return False
        with self._lock:
            self._active_backend = "win32"
        return True

    def _post_win32_thread_message(self, tid: int, msg: int) -> bool:
        if sys.platform != "win32":
            return False
        user32, _ = self._configure_win32_apis()
        for _ in range(5):
            if user32.PostThreadMessageW(tid, msg, 0, 0):
                return True
            time.sleep(0.01)
        return False

    def _stop_win32(self) -> None:
        tid = self._win32_tid
        thread = self._win32_thread
        if tid is not None and thread is not None and thread.is_alive():
            self._post_win32_thread_message(tid, WM_APP_STOP)
            self._post_win32_thread_message(tid, WM_QUIT)
            if threading.current_thread() is not thread:
                thread.join(timeout=2.5)
        self._win32_thread = None
        self._win32_tid = None

    def _win32_register_all(self, user32: Any) -> None:
        self._win32_unregister_all(user32)
        with self._lock:
            bindings = self._bindings
            hold_enabled = self._hold_enabled
            self._registration_errors.clear()

        entries: list[tuple[str, tuple[frozenset[str], str] | None]] = [
            ("scan", bindings.scan),
            ("hold", bindings.hold if hold_enabled else None),
            ("snip", bindings.snip),
        ]

        for action, parsed in entries:
            if parsed is None:
                continue
            mods, key = parsed
            hk_id = _HOTKEY_IDS[action]
            try:
                mod_flags = modifiers_to_win32_flags(mods, norepeat=True)
                vk = key_to_win32_vk(key)
            except ValueError as exc:
                with self._lock:
                    self._registration_errors[action] = str(exc)
                logger.warning("Invalid Win32 hotkey for %s: %s", action, exc)
                continue

            ok = bool(user32.RegisterHotKey(None, hk_id, mod_flags, vk))
            if ok:
                self._win32_registered_ids.add(hk_id)
            else:
                err_code = ctypes.get_last_error()
                msg = f"RegisterHotKey failed for {action} ({format_hotkey(mods, key)}): WinError {err_code}"
                with self._lock:
                    self._registration_errors[action] = msg
                logger.warning(msg)

    def _win32_unregister_all(self, user32: Any) -> None:
        for hk_id in list(self._win32_registered_ids):
            try:
                user32.UnregisterHotKey(None, hk_id)
            except Exception:
                logger.debug("UnregisterHotKey error for id=%s", hk_id, exc_info=True)
        self._win32_registered_ids.clear()

    def _win32_message_pump(self) -> None:
        try:
            user32, kernel32 = self._configure_win32_apis()
            self._win32_tid = int(kernel32.GetCurrentThreadId())

            # Force creation of this thread's message queue before signaling ready
            msg = wintypes.MSG()
            user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_NOREMOVE)
            self._win32_register_all(user32)
        except Exception:
            logger.exception("Failed to initialize Win32 hotkey pump.")
            self._win32_tid = None
            self._win32_ready.set()
            return

        self._win32_ready.set()

        try:
            while True:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                if msg.message == WM_APP_STOP:
                    break
                if msg.message == WM_APP_UPDATE:
                    self._win32_register_all(user32)
                    self._win32_update_done.set()
                    continue
                if msg.message == WM_HOTKEY:
                    action = _ID_TO_ACTION.get(int(msg.wParam))
                    if action is not None:
                        self._handle_triggered_action(action)
        finally:
            self._win32_unregister_all(user32)
            self._win32_update_done.set()

    def _win32_is_chord_pressed(self, parsed: tuple[frozenset[str], str]) -> bool:
        if sys.platform != "win32":
            return False
        user32, _ = self._configure_win32_apis()
        mods, key = parsed
        try:
            main_vk = key_to_win32_vk(key)
        except ValueError:
            return False

        if (user32.GetAsyncKeyState(main_vk) & 0x8000) == 0:
            return False

        for mod in mods:
            vks = _WIN32_MOD_VKS.get(mod, ())
            if not any((user32.GetAsyncKeyState(vk) & 0x8000) != 0 for vk in vks):
                return False
        return True

    # ------------------------------------------------------------------
    # pynput fallback backend (macOS / Linux / explicit backend="pynput")
    # ------------------------------------------------------------------

    def _start_pynput(self) -> bool:
        try:
            from pynput import keyboard as pynput_keyboard
        except Exception as exc:
            logger.error("Failed to import pynput keyboard backend: %s", exc)
            return False

        with self._lock:
            self._pressed_keys.clear()
            self._fired_instant.clear()

        listener = pynput_keyboard.Listener(
            on_press=self._pynput_on_press,
            on_release=self._pynput_on_release,
        )
        listener.daemon = True
        try:
            listener.start()
        except Exception as exc:
            logger.error("Failed to start pynput listener: %s", exc)
            return False

        self._pynput_listener = listener
        with self._lock:
            self._active_backend = "pynput"
        return True

    def _stop_pynput(self) -> None:
        listener = self._pynput_listener
        self._pynput_listener = None
        if listener is not None:
            try:
                listener.stop()
            except Exception:
                logger.debug("Error stopping pynput listener", exc_info=True)
            try:
                if threading.current_thread() is not listener:
                    listener.join(timeout=2.0)
            except Exception:
                logger.debug("Error joining pynput listener", exc_info=True)
        with self._lock:
            self._pressed_keys.clear()
            self._fired_instant.clear()

    @staticmethod
    def _normalize_pynput_key(key: Any) -> str | None:
        # Special Key enum (e.g. Key.ctrl_l, Key.shift, Key.f9)
        name = getattr(key, "name", None)
        if isinstance(name, str) and name:
            lower = name.lower()
            if lower in _MODIFIER_ALIASES:
                return _MODIFIER_ALIASES[lower]
            return _normalize_main_key(lower)

        # KeyCode with vk / char
        vk = getattr(key, "vk", None)
        char = getattr(key, "char", None)

        # On Windows / Linux, prefer ASCII virtual-key code for A-Z / 0-9
        # so hotkeys remain layout-independent (e.g. Cyrillic keyboard layouts).
        if sys.platform != "darwin" and isinstance(vk, int):
            if 0x41 <= vk <= 0x5A:
                return chr(vk).lower()
            if 0x30 <= vk <= 0x39:
                return chr(vk)

        if isinstance(char, str) and len(char) == 1:
            code = ord(char)
            if 1 <= code <= 26:
                return chr(code + 96)
            lower_char = char.lower()
            if lower_char in _CYRILLIC_TO_LATIN:
                return _CYRILLIC_TO_LATIN[lower_char]
            return _normalize_main_key(lower_char)

        return None

    def _chord_matches_pressed(
        self, parsed: tuple[frozenset[str], str] | None, pressed: set[str]
    ) -> bool:
        if parsed is None:
            return False
        mods, main_key = parsed
        return main_key in pressed and mods.issubset(pressed)

    def _pynput_on_press(self, key: Any) -> None:
        token = self._normalize_pynput_key(key)
        if token is None:
            return

        to_trigger: list[str] = []
        with self._lock:
            self._pressed_keys.add(token)
            if self._paused or not self._running:
                return
            pressed = set(self._pressed_keys)
            bindings = self._bindings
            hold_enabled = self._hold_enabled

            for action, parsed in (("scan", bindings.scan), ("snip", bindings.snip)):
                if self._chord_matches_pressed(parsed, pressed):
                    if action not in self._fired_instant:
                        self._fired_instant.add(action)
                        to_trigger.append(action)

            if hold_enabled and self._chord_matches_pressed(bindings.hold, pressed):
                to_trigger.append("hold")

        for action in to_trigger:
            self._handle_triggered_action(action)

    def _pynput_on_release(self, key: Any) -> None:
        token = self._normalize_pynput_key(key)
        if token is None:
            return

        should_release_hold = False
        with self._lock:
            self._pressed_keys.discard(token)
            pressed = set(self._pressed_keys)
            bindings = self._bindings

            for action, parsed in (("scan", bindings.scan), ("snip", bindings.snip)):
                if not self._chord_matches_pressed(parsed, pressed):
                    self._fired_instant.discard(action)

            if not self._chord_matches_pressed(bindings.hold, pressed):
                should_release_hold = True

        if should_release_hold:
            self._hold_machine.trigger_release()

    def _is_hold_chord_currently_pressed(self) -> bool:
        with self._lock:
            if not self._running or self._paused or not self._hold_enabled:
                return False
            parsed = self._bindings.hold
            backend = self._active_backend
            pressed_snapshot = set(self._pressed_keys)

        if parsed is None:
            return False
        if backend == "win32":
            return self._win32_is_chord_pressed(parsed)
        return self._chord_matches_pressed(parsed, pressed_snapshot)
