"""Local LAN Companion HTTP Server for ScreenQR Mobile PWA.

Serves `mobile/pwa/` static files cleanly over the local network with proper
MIME types, `Service-Worker-Allowed: /`, `/api/health`, and
`POST /api/push-to-desktop` so a phone can send decoded QR text directly to
the desktop clipboard.
"""

from __future__ import annotations

from collections import deque
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import mimetypes
import os
from pathlib import Path
import socket
import sys
import threading
from typing import Any, Callable
from urllib.parse import unquote, urlsplit

from screenqr import __app_name__, __version__

logger = logging.getLogger(__name__)

MAX_PUSH_BODY_BYTES = 64 * 1024

_EXPLICIT_MIME_TYPES: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".txt": "text/plain; charset=utf-8",
    ".shortcut": "application/octet-stream",
}


def resolve_pwa_dir(pwa_dir: str | Path | None = None) -> Path:
    """Resolve the `mobile/pwa` directory across env overrides, source tree, and PyInstaller bundles."""
    if pwa_dir is not None:
        return Path(pwa_dir).expanduser().resolve()

    env_pwa = os.environ.get("SCREENQR_PWA_DIR", "").strip()
    if env_pwa:
        return Path(env_pwa).expanduser().resolve()

    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        base = Path(meipass)
        candidates.append(base / "mobile" / "pwa")
        candidates.append(base / "pwa")

    here = Path(__file__).resolve()
    # desktop/screenqr/companion/server.py -> parents[3] == repo root
    if len(here.parents) >= 4:
        candidates.append(here.parents[3] / "mobile" / "pwa")
    if len(here.parents) >= 3:
        candidates.append(here.parents[2] / "mobile" / "pwa")
    candidates.append(Path.cwd() / "mobile" / "pwa")

    for candidate in candidates:
        if candidate.is_dir():
            return candidate.resolve()

    return candidates[0] if candidates else (Path.cwd() / "mobile" / "pwa")


def get_lan_ip() -> str:
    """Return the primary LAN IPv4 address without sending external traffic."""
    # UDP connect inspects the OS routing table without transmitting packets.
    for probe_ip, probe_port in (("10.255.255.255", 1), ("192.0.2.1", 80), ("8.8.8.8", 80)):
        sock: socket.socket | None = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.settimeout(0.2)
            sock.connect((probe_ip, probe_port))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127.") and ip != "0.0.0.0":
                return ip
        except OSError:
            continue
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass

    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = str(info[4][0])
            if ip and not ip.startswith("127.") and not ip.startswith("169.254."):
                return ip
    except OSError:
        pass

    return "127.0.0.1"


def _guess_mime_type(path: Path) -> str:
    suffix = path.suffix.lower()
    if path.name.lower() == "manifest.json":
        return "application/manifest+json; charset=utf-8"
    if suffix in _EXPLICIT_MIME_TYPES:
        return _EXPLICIT_MIME_TYPES[suffix]
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


class _CompanionHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        owner: "CompanionServer",
    ) -> None:
        self.owner = owner
        super().__init__(server_address, handler_cls)


class _CompanionRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    @property
    def companion(self) -> "CompanionServer":
        return self.server.owner  # type: ignore[attr-defined]

    def log_message(self, format: str, *args: Any) -> None:
        logger.debug("CompanionServer %s - %s", self.address_string(), format % args)

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._send_cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str,
        *,
        service_worker_allowed: bool = True,
        cache_control: str = "no-cache",
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache_control)
        if service_worker_allowed:
            self.send_header("Service-Worker-Allowed", "/")
        self._send_cors_headers()
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self._send_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        parsed = urlsplit(self.path)
        req_path = unquote(parsed.path or "/")

        if req_path == "/api/health":
            self._handle_health()
            return

        self._serve_static(req_path)

    def do_POST(self) -> None:
        parsed = urlsplit(self.path)
        req_path = unquote(parsed.path or "/")

        if req_path in ("/api/push-to-desktop", "/api/push"):
            self._handle_push_to_desktop()
            return

        self._send_json(
            HTTPStatus.NOT_FOUND,
            {"ok": False, "error": "endpoint_not_found", "path": req_path},
        )

    def _handle_health(self) -> None:
        pwa_root = self.companion.pwa_dir
        index_exists = (pwa_root / "index.html").is_file()
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "status": "ok",
                "app": __app_name__,
                "version": __version__,
                "lan_ip": self.companion.get_lan_ip(),
                "port": self.companion.port,
                "pwa_ready": index_exists,
            },
        )

    def _handle_push_to_desktop(self) -> None:
        raw_len = self.headers.get("Content-Length", "0")
        try:
            content_length = int(raw_len)
        except ValueError:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_content_length"})
            return

        if content_length < 0 or content_length > MAX_PUSH_BODY_BYTES:
            self._send_json(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                {"ok": False, "error": "payload_too_large", "max_bytes": MAX_PUSH_BODY_BYTES},
            )
            return

        raw_body = self.rfile.read(content_length) if content_length > 0 else b""
        content_type = (self.headers.get("Content-Type") or "").lower()

        text = ""
        if "application/json" in content_type or raw_body.lstrip().startswith(b"{"):
            try:
                data = json.loads(raw_body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_json"})
                return
            if not isinstance(data, dict):
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "expected_json_object"})
                return
            for key in ("text", "raw_text", "payload", "content"):
                val = data.get(key)
                if isinstance(val, str) and val.strip():
                    text = val
                    break
        else:
            try:
                text = raw_body.decode("utf-8").strip()
            except UnicodeDecodeError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_utf8"})
                return

        if not text:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "empty_text"})
            return

        result = self.companion._dispatch_push(text)
        self._send_json(HTTPStatus.OK, result)

    def _serve_static(self, req_path: str) -> None:
        pwa_root = self.companion.pwa_dir.resolve()
        if not pwa_root.is_dir():
            self._send_json(
                HTTPStatus.NOT_FOUND,
                {"ok": False, "error": "pwa_directory_missing"},
            )
            return

        rel = req_path.lstrip("/")
        if not rel or rel.endswith("/"):
            rel = f"{rel}index.html"

        try:
            target = (pwa_root / rel).resolve()
        except OSError:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_path"})
            return

        # Strict path traversal prevention.
        try:
            target.relative_to(pwa_root)
        except ValueError:
            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "forbidden"})
            return

        if target.is_dir():
            target = (target / "index.html").resolve()
            try:
                target.relative_to(pwa_root)
            except ValueError:
                self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "forbidden"})
                return

        if not target.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "not_found", "path": req_path})
            return

        try:
            data = target.read_bytes()
        except OSError:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": "read_failed"})
            return

        mime = _guess_mime_type(target)
        cache_ctrl = "no-cache" if target.name in ("sw.js", "index.html", "manifest.json") else "public, max-age=300"
        self._send_bytes(
            HTTPStatus.OK,
            data,
            mime,
            service_worker_allowed=True,
            cache_control=cache_ctrl,
        )


class CompanionServer:
    """Threaded LAN HTTP server for pairing phones with the ScreenQR Mobile PWA."""

    def __init__(
        self,
        pwa_dir: str | Path | None = None,
        port: int = 18742,
        host: str = "0.0.0.0",
        on_push: Callable[[str], Any] | None = None,
    ) -> None:
        self.pwa_dir: Path = resolve_pwa_dir(pwa_dir)
        self.port: int = int(port)
        self.host: str = host
        self._on_push = on_push
        self._lock = threading.Lock()
        self._httpd: _CompanionHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._stop_event: threading.Event | None = None
        self._pushed_items: deque[str] = deque(maxlen=50)

    @property
    def last_pushed_text(self) -> str | None:
        with self._lock:
            return self._pushed_items[-1] if self._pushed_items else None

    @property
    def pushed_history(self) -> list[str]:
        with self._lock:
            return list(self._pushed_items)

    def get_lan_ip(self) -> str:
        """Return the machine's current LAN IPv4 address."""
        return get_lan_ip()

    def get_pairing_url(self) -> str:
        """Return the full LAN URL that phones scan to open the ScreenQR PWA."""
        ip = self.get_lan_ip()
        return f"http://{ip}:{self.port}/"

    def is_running(self) -> bool:
        with self._lock:
            return self._httpd is not None and self._thread is not None and self._thread.is_alive()

    def start(self) -> str:
        """Start the HTTP server on a background daemon thread and return its pairing URL."""
        ready_event: threading.Event | None = None
        with self._lock:
            if self._httpd is not None and self._thread is not None and self._thread.is_alive():
                return self.get_pairing_url()

            httpd = _CompanionHTTPServer(
                (self.host, self.port),
                _CompanionRequestHandler,
                owner=self,
            )
            httpd.timeout = 0.1
            self.port = int(httpd.server_address[1])
            stop_event = threading.Event()
            ready_event = threading.Event()

            def _serve_loop() -> None:
                ready_event.set()
                while not stop_event.is_set():
                    try:
                        httpd.handle_request()
                    except (OSError, ValueError):
                        break
                    except Exception:
                        logger.debug("CompanionServer handle_request error", exc_info=True)

            thread = threading.Thread(
                target=_serve_loop,
                name="ScreenQR-CompanionServer",
                daemon=True,
            )
            self._httpd = httpd
            self._thread = thread
            self._stop_event = stop_event
            thread.start()

        if ready_event is not None:
            ready_event.wait(timeout=1.0)
        logger.info("CompanionServer listening on %s:%d (pwa=%s)", self.host, self.port, self.pwa_dir)
        return self.get_pairing_url()

    def stop(self) -> None:
        """Stop the background HTTP server cleanly without leaking sockets or threads."""
        with self._lock:
            httpd = self._httpd
            thread = self._thread
            stop_event = self._stop_event
            self._httpd = None
            self._thread = None
            self._stop_event = None

        if stop_event is not None:
            stop_event.set()

        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.0)

        if httpd is not None:
            try:
                httpd.server_close()
            except Exception:
                logger.debug("CompanionServer close error", exc_info=True)

    def _dispatch_push(self, text: str) -> dict[str, Any]:
        with self._lock:
            self._pushed_items.append(text)

        copied = False
        message = "Received on desktop"
        if self._on_push is not None:
            try:
                cb_result = self._on_push(text)
                if isinstance(cb_result, bool):
                    copied = cb_result
                elif hasattr(cb_result, "copied"):
                    copied = bool(cb_result.copied)
                    message = str(getattr(cb_result, "message", message))
                else:
                    copied = True
            except Exception as exc:
                logger.warning("CompanionServer on_push callback failed: %s", exc)
                return {
                    "ok": False,
                    "copied": False,
                    "length": len(text),
                    "error": str(exc),
                }
        else:
            try:
                from screenqr.core.actions import copy_to_clipboard

                outcome = copy_to_clipboard(text)
                copied = bool(outcome.copied or outcome.ok)
                message = outcome.message
            except Exception as exc:
                logger.debug("Default clipboard push fallback skipped: %s", exc)
                message = "Stored on server (clipboard unavailable)"

        return {
            "ok": True,
            "copied": copied,
            "length": len(text),
            "message": message,
        }

    def __enter__(self) -> "CompanionServer":
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()
