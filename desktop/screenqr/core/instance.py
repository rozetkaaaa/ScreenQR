"""Single-instance lock and authenticated localhost TCP IPC wakeup for ScreenQR.

Ensures only one ScreenQR daemon runs per user session:
- Windows: Win32 ``CreateMutexW`` (``Local\\<app_id>_SingleInstance_Mutex``)
- macOS / Linux: ``fcntl.flock(LOCK_EX | LOCK_NB)`` lock file
- Authenticated localhost TCP IPC (``127.0.0.1``) protected by a per-session
  random shared secret token stored in the user's ScreenQR config directory,
  allowing a second launch to wake the active daemon with commands such as
  ``"SCAN"``, ``"SNIP"``, or ``"SETTINGS"``.
"""

from __future__ import annotations

import ctypes
import hmac
import json
import logging
import os
from pathlib import Path
import re
import secrets
import selectors
import socket
import socketserver
import sys
import tempfile
import threading
from typing import Any, Callable, IO

from screenqr.core.config import get_config_dir

logger = logging.getLogger(__name__)

_WIN32_ERROR_ALREADY_EXISTS = 183
_WIN32_ERROR_ACCESS_DENIED = 5
_MAX_IPC_LINE_BYTES = 4096


def _sanitize_app_id(app_id: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", app_id.strip()).strip("_")
    return cleaned or "ScreenQR"


def _write_private_json_atomic(path: Path, data: dict[str, Any]) -> None:
    """Atomically write JSON with restrictive permissions where supported."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False) + "\n"
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=str(path.parent),
            prefix=".ipc_",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            if sys.platform != "win32":
                try:
                    os.chmod(tmp_path, 0o600)
                except OSError:
                    pass
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


class _IPCServer(socketserver.ThreadingTCPServer):
    """Localhost-only threaded TCP server for waking the primary daemon.

    Uses a selector + socketpair wakeup so idle listening consumes 0% CPU
    (zero polling) while `shutdown()` completes in <5 ms.
    """

    daemon_threads = True
    request_queue_size = 16
    allow_reuse_address = sys.platform != "win32"

    def __init__(
        self,
        server_address: tuple[str, int],
        token: str,
        on_command: Callable[[str], Any],
    ) -> None:
        self.ipc_token = token
        self.on_command = on_command
        self._stop_event = threading.Event()
        self._stopped_event = threading.Event()
        self._stopped_event.set()
        self._wake_r: socket.socket | None = None
        self._wake_w: socket.socket | None = None
        try:
            r_sock, w_sock = socket.socketpair()
            r_sock.setblocking(False)
            w_sock.setblocking(False)
            self._wake_r, self._wake_w = r_sock, w_sock
        except OSError:
            self._wake_r = self._wake_w = None
        super().__init__(server_address, _IPCRequestHandler)

    def serve_forever(self, poll_interval: float = 0.5) -> None:
        if self._wake_r is None or self._wake_w is None:
            super().serve_forever(poll_interval=poll_interval)
            return

        self._stop_event.clear()
        self._stopped_event.clear()
        try:
            with selectors.DefaultSelector() as sel:
                sel.register(self.socket, selectors.EVENT_READ, data="accept")
                sel.register(self._wake_r, selectors.EVENT_READ, data="wake")
                while not self._stop_event.is_set():
                    try:
                        ready = sel.select()
                    except OSError:
                        break
                    if self._stop_event.is_set():
                        break
                    for key, _events in ready:
                        if key.data == "accept":
                            self._handle_request_noblock()
                        else:
                            try:
                                self._wake_r.recv(64)
                            except OSError:
                                pass
        finally:
            self._stopped_event.set()

    def shutdown(self) -> None:
        if self._wake_r is None or self._wake_w is None:
            super().shutdown()
            return
        self._stop_event.set()
        try:
            self._wake_w.send(b"\x01")
        except OSError:
            pass
        self._stopped_event.wait(timeout=2.0)

    def server_close(self) -> None:
        for sock_attr in ("_wake_r", "_wake_w"):
            sock = getattr(self, sock_attr, None)
            setattr(self, sock_attr, None)
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
        super().server_close()


class _IPCRequestHandler(socketserver.StreamRequestHandler):
    """Handle one authenticated JSON-line IPC command."""

    def handle(self) -> None:
        server: _IPCServer = self.server  # type: ignore[assignment]
        self.request.settimeout(2.0)
        try:
            raw_line = self.rfile.readline(_MAX_IPC_LINE_BYTES + 1)
        except OSError:
            return

        if not raw_line or len(raw_line) > _MAX_IPC_LINE_BYTES:
            self._send_json({"ok": False, "error": "invalid_request"})
            return

        try:
            msg = json.loads(raw_line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json({"ok": False, "error": "malformed_json"})
            return

        if not isinstance(msg, dict):
            self._send_json({"ok": False, "error": "invalid_payload"})
            return

        provided_token = msg.get("token")
        if not isinstance(provided_token, str) or not hmac.compare_digest(
            provided_token, server.ipc_token
        ):
            self._send_json({"ok": False, "error": "unauthorized"})
            return

        raw_cmd = msg.get("command")
        if not isinstance(raw_cmd, str) or not raw_cmd.strip():
            self._send_json({"ok": False, "error": "empty_command"})
            return

        cmd = raw_cmd.strip().upper()
        try:
            server.on_command(cmd)
        except Exception as exc:  # noqa: BLE001
            logger.exception("IPC command callback failed for %r: %s", cmd, exc)
            self._send_json({"ok": False, "error": "callback_error"})
            return

        self._send_json({"ok": True, "command": cmd})

    def _send_json(self, payload: dict[str, Any]) -> None:
        try:
            encoded = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
            self.wfile.write(encoded)
            self.wfile.flush()
        except OSError:
            pass


class SingleInstanceGuard:
    """Cross-platform single-instance mutex/lock plus authenticated localhost IPC."""

    def __init__(
        self,
        app_id: str = "ScreenQR",
        ipc_port: int = 18741,
        state_dir: Path | str | None = None,
    ) -> None:
        self.app_id: str = app_id
        self._safe_id: str = _sanitize_app_id(app_id)
        self.ipc_port: int = int(ipc_port)
        self._state_dir_override: Path | None = (
            Path(state_dir).expanduser() if state_dir is not None else None
        )

        self._lock = threading.RLock()
        self._acquired: bool = False
        self._mutex_handle: int | None = None
        self._posix_lock_file: IO[str] | None = None

        self._ipc_server: _IPCServer | None = None
        self._ipc_thread: threading.Thread | None = None
        self._ipc_token: str | None = None
        self._bound_port: int = 0
        self._owns_token_file: bool = False

    def _get_state_dir(self, create: bool = True) -> Path:
        if self._state_dir_override is not None:
            if create:
                self._state_dir_override.mkdir(parents=True, exist_ok=True)
            return self._state_dir_override
        return get_config_dir(create=create)

    @property
    def token_path(self) -> Path:
        return self._get_state_dir(create=False) / f"{self._safe_id}.ipc.json"

    @property
    def lock_path(self) -> Path:
        return self._get_state_dir(create=False) / f"{self._safe_id}.lock"

    @property
    def bound_port(self) -> int:
        return self._bound_port

    @property
    def is_acquired(self) -> bool:
        return self._acquired

    def __enter__(self) -> "SingleInstanceGuard":
        self.acquire()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.release()

    def acquire(self) -> bool:
        """Acquire the process-wide single-instance lock.

        Returns ``True`` if this instance is the primary daemon, or ``False``
        if another instance already holds the lock.
        """
        with self._lock:
            if self._acquired:
                return True

            if sys.platform == "win32":
                acquired = self._acquire_windows_mutex()
            else:
                acquired = self._acquire_posix_lock()

            self._acquired = acquired
            return acquired

    def _acquire_windows_mutex(self) -> bool:
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create_mutex = kernel32.CreateMutexW
        create_mutex.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        create_mutex.restype = wintypes.HANDLE

        close_handle = kernel32.CloseHandle
        close_handle.argtypes = [wintypes.HANDLE]
        close_handle.restype = wintypes.BOOL

        mutex_name = f"Local\\{self._safe_id}_SingleInstance_Mutex"
        ctypes.set_last_error(0)
        handle = create_mutex(None, False, mutex_name)
        last_err = ctypes.get_last_error()

        if not handle:
            if last_err == _WIN32_ERROR_ACCESS_DENIED:
                return False
            raise OSError(f"CreateMutexW failed with Win32 error {last_err}")

        if last_err == _WIN32_ERROR_ALREADY_EXISTS:
            close_handle(handle)
            return False

        self._mutex_handle = int(handle)
        return True

    def _release_windows_mutex(self) -> None:
        if self._mutex_handle is None:
            return
        from ctypes import wintypes

        handle = self._mutex_handle
        self._mutex_handle = None
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            close_handle = kernel32.CloseHandle
            close_handle.argtypes = [wintypes.HANDLE]
            close_handle.restype = wintypes.BOOL
            close_handle(wintypes.HANDLE(handle))
        except OSError:
            pass

    def _acquire_posix_lock(self) -> bool:
        import fcntl

        state_dir = self._get_state_dir(create=True)
        lock_file_path = state_dir / f"{self._safe_id}.lock"
        fh = open(lock_file_path, "a+", encoding="utf-8")
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False

        try:
            fh.seek(0)
            fh.truncate()
            fh.write(f"{os.getpid()}\n")
            fh.flush()
        except OSError:
            pass

        self._posix_lock_file = fh
        return True

    def _release_posix_lock(self) -> None:
        if self._posix_lock_file is None:
            return
        fh = self._posix_lock_file
        self._posix_lock_file = None
        try:
            import fcntl

            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            try:
                fh.close()
            except OSError:
                pass

    def start_ipc_listener(self, on_command: Callable[[str], Any]) -> int:
        """Start the authenticated localhost TCP listener and write the token file.

        Returns the actual bound TCP port on ``127.0.0.1``.
        """
        with self._lock:
            if self._ipc_server is not None:
                return self._bound_port

            token = secrets.token_hex(32)
            try:
                server = _IPCServer(("127.0.0.1", self.ipc_port), token, on_command)
            except OSError:
                if self.ipc_port == 0:
                    raise
                logger.warning(
                    "IPC port %d unavailable; falling back to an ephemeral localhost port.",
                    self.ipc_port,
                )
                server = _IPCServer(("127.0.0.1", 0), token, on_command)

            actual_port = int(server.server_address[1])
            thread = threading.Thread(
                target=server.serve_forever,
                kwargs={"poll_interval": 2.0},
                name=f"{self._safe_id}-ipc",
                daemon=True,
            )
            thread.start()

            self._ipc_server = server
            self._ipc_thread = thread
            self._ipc_token = token
            self._bound_port = actual_port

            state_dir = self._get_state_dir(create=True)
            token_file = state_dir / f"{self._safe_id}.ipc.json"
            _write_private_json_atomic(
                token_file,
                {
                    "token": token,
                    "port": actual_port,
                    "pid": os.getpid(),
                },
            )
            self._owns_token_file = True
            return actual_port

    def signal_existing(self, command: str = "SCAN", timeout: float = 2.0) -> bool:
        """Send an authenticated wakeup command (e.g. ``SCAN``, ``SNIP``, ``SETTINGS``)
        to the already-running instance.

        Returns ``True`` if the running instance accepted and acknowledged the command.
        """
        token_file = self.token_path
        if not token_file.is_file():
            return False

        try:
            meta = json.loads(token_file.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return False

        if not isinstance(meta, dict):
            return False

        token = meta.get("token")
        port = meta.get("port", self.ipc_port)
        if not isinstance(token, str) or not token:
            return False
        if not isinstance(port, int) or not (1 <= port <= 65535):
            return False

        cmd = command.strip().upper()
        if not cmd:
            return False

        request_bytes = (
            json.dumps({"token": token, "command": cmd}, ensure_ascii=False) + "\n"
        ).encode("utf-8")

        try:
            with socket.create_connection(("127.0.0.1", port), timeout=timeout) as sock:
                sock.settimeout(timeout)
                sock.sendall(request_bytes)
                reader = sock.makefile("rb")
                try:
                    raw_resp = reader.readline(_MAX_IPC_LINE_BYTES)
                finally:
                    reader.close()
        except OSError:
            return False

        if not raw_resp:
            return False

        try:
            resp = json.loads(raw_resp.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return False

        return isinstance(resp, dict) and bool(resp.get("ok"))

    def release(self) -> None:
        """Stop the IPC listener, remove the token file if owned, and release the lock."""
        with self._lock:
            server = self._ipc_server
            thread = self._ipc_thread
            self._ipc_server = None
            self._ipc_thread = None
            self._ipc_token = None
            self._bound_port = 0

            if server is not None:
                try:
                    server.shutdown()
                except OSError:
                    pass
                try:
                    server.server_close()
                except OSError:
                    pass

            if thread is not None and thread.is_alive():
                thread.join(timeout=2.0)

            if self._owns_token_file:
                self._owns_token_file = False
                token_file = self.token_path
                try:
                    if token_file.exists():
                        token_file.unlink()
                except OSError:
                    pass

            if sys.platform == "win32":
                self._release_windows_mutex()
            else:
                self._release_posix_lock()

            self._acquired = False
