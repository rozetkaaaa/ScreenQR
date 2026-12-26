"""Comprehensive unit & E2E tests for ScreenQR OTA auto-updater and manifest generator.

Covers:
- SemVer parsing and precedence edge cases (v-prefix, prereleases, build metadata).
- Streaming SHA-256 hashing, valid verification, and tamper rejection (`UpdateVerificationError`).
- URL security gates (HTTPS-only, localhost HTTP test allowance, redirect downgrade blocking).
- Live local `ThreadingHTTPServer` serving `version.json`, binary download, and GitHub API
  fallback with `SHA256SUMS.txt` parsing and `User-Agent: ScreenQR/<ver>` verification.
- `apply_update(..., dry_run=True)` across Windows, macOS, Linux, and dev/source checkouts.
- macOS `.zip` & Linux `.tar.gz` atomic `runtime/` swap and Zip/Tar Slip rejection.
- Real Windows PowerShell swap-script E2E tests:
  1. Waiting for a live child PID, atomic `.bak` backup, `--version` verification, and `--tray` relaunch.
  2. Automatic `.bak` rollback when a newly swapped `.exe` fails `--version` verification.
- `scripts/generate_version_manifest.py` CLI test matching `contract_v110.md` schema.
- Background update loop lifecycle with zero leaked threads.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import threading
import time
from typing import Any
import zipfile

import pytest

from screenqr.contracts import AppConfig, UpdateInfo
from screenqr.core import updater as updater_mod
from screenqr.core.updater import (
    AutoUpdater,
    UpdateVerificationError,
    compute_file_sha256,
    is_newer_version,
    parse_semver,
    render_windows_swap_script,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
MANIFEST_SCRIPT = REPO_ROOT / "scripts" / "generate_version_manifest.py"


# ---------------------------------------------------------------------------
# Local ThreadingHTTPServer fixture helper
# ---------------------------------------------------------------------------


@contextmanager
def _local_http_server(
    routes: dict[str, tuple[int, str, bytes] | tuple[int, dict[str, str], bytes]],
) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    """Spin up an ephemeral local ThreadingHTTPServer recording all requests."""
    requests_log: list[dict[str, Any]] = []
    lock = threading.Lock()

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            with lock:
                requests_log.append(
                    {
                        "path": self.path,
                        "user_agent": self.headers.get("User-Agent", ""),
                        "accept": self.headers.get("Accept", ""),
                    }
                )
            entry = routes.get(self.path)
            if entry is None:
                body = b'{"error": "not found"}'
                self.send_response(404)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            status, hdrs_or_ctype, body = entry
            self.send_response(status)
            if isinstance(hdrs_or_ctype, dict):
                for k, v in hdrs_or_ctype.items():
                    self.send_header(k, v)
            else:
                self.send_header("Content-Type", hdrs_or_ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if body:
                self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, name="test-updater-http", daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}", requests_log
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5.0)


def _wait_until(predicate: Any, timeout_sec: float = 15.0, interval_sec: float = 0.1) -> bool:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval_sec)
    return bool(predicate())


# ---------------------------------------------------------------------------
# 1. SemVer parsing & comparison edge cases
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1.1.0", (1, 1, 0, "")),
        ("v1.1.0", (1, 1, 0, "")),
        ("V2.3.4", (2, 3, 4, "")),
        ("  v1.0.5  ", (1, 0, 5, "")),
        ("1.2.0-beta.1", (1, 2, 0, "beta.1")),
        ("v1.2.0-rc.10", (1, 2, 0, "rc.10")),
        ("1.1.0+build.42", (1, 1, 0, "")),
        ("v1.2.0-alpha.2+20261209.sha1", (1, 2, 0, "alpha.2")),
        ("1.2", (1, 2, 0, "")),
        ("3", (3, 0, 0, "")),
    ],
)
def test_parse_semver_valid(raw: str, expected: tuple[int, int, int, str]) -> None:
    assert parse_semver(raw) == expected


@pytest.mark.parametrize("bad", ["", "   ", "v", "abc", "1.2.x", "1.2.3.4", "1.2.0-", "1.2.0-alpha..1"])
def test_parse_semver_invalid(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_semver(bad)


@pytest.mark.parametrize(
    ("latest", "current", "expected"),
    [
        ("1.1.1", "1.1.0", True),
        ("1.2.0", "1.1.9", True),
        ("2.0.0", "1.9.9", True),
        ("v1.2.0", "1.1.0", True),
        ("1.1.0", "v1.1.0", False),
        ("1.1.0+build.99", "1.1.0+build.1", False),
        ("1.1.0+build", "1.1.0", False),
        ("1.2.0-beta.1", "1.1.0", True),
        ("1.2.0", "1.2.0-beta.1", True),
        ("1.2.0-beta.1", "1.2.0", False),
        ("1.2.0-beta.10", "1.2.0-beta.2", True),
        ("1.2.0-beta.2", "1.2.0-beta.10", False),
        ("1.2.0-rc.1", "1.2.0-beta.9", True),
        ("1.2.0-alpha.1", "1.2.0-alpha", True),
        ("1.2.0-alpha", "1.2.0-1", True),
        ("1.0.9", "1.1.0", False),
        ("1.1.0-beta.1", "1.1.0-beta.1", False),
    ],
)
def test_is_newer_version_matrix(latest: str, current: str, expected: bool) -> None:
    assert is_newer_version(latest, current) is expected


# ---------------------------------------------------------------------------
# 2. SHA-256 helper & strict download verification
# ---------------------------------------------------------------------------


def test_compute_file_sha256_streaming(tmp_path: Path) -> None:
    payload = (b"ScreenQR-binary-chunk-" * 20000)  # > 400 KiB to exercise multi-chunk loop
    target = tmp_path / "payload.bin"
    target.write_bytes(payload)
    expected = hashlib.sha256(payload).hexdigest().lower()
    assert compute_file_sha256(target) == expected


def test_download_and_verify_pass_and_tamper_rejection(tmp_path: Path) -> None:
    good_bytes = b"ScreenQR-release-binary-v1.2.0-" * 4096
    good_sha = hashlib.sha256(good_bytes).hexdigest().lower()
    tampered_bytes = good_bytes[:-1] + b"X"

    routes = {
        "/good/ScreenQR.exe": (200, "application/octet-stream", good_bytes),
        "/bad/ScreenQR.exe": (200, "application/octet-stream", tampered_bytes),
    }

    with _local_http_server(routes) as (base_url, reqs):
        cfg = AppConfig(update_manifest_url=f"{base_url}/version.json")
        updater = AutoUpdater(cfg, current_version="1.1.0", platform_override="win32")

        # Pass case + progress callback
        progress_events: list[tuple[int, int]] = []
        good_info = UpdateInfo(
            current_version="1.1.0",
            latest_version="1.2.0",
            update_available=True,
            tag="v1.2.0",
            download_url=f"{base_url}/good/ScreenQR.exe",
            asset_name="ScreenQR.exe",
            sha256=good_sha,
            size_bytes=len(good_bytes),
        )
        dest_dir = tmp_path / "downloads_ok"
        final_path = updater.download_and_verify(
            good_info,
            dest_dir=dest_dir,
            on_progress=lambda done, total: progress_events.append((done, total)),
        )
        assert final_path == dest_dir / "ScreenQR.exe"
        assert final_path.read_bytes() == good_bytes
        assert not (dest_dir / "ScreenQR.exe.part").exists()
        assert progress_events and progress_events[-1] == (len(good_bytes), len(good_bytes))
        assert reqs[0]["user_agent"] == "ScreenQR/1.1.0"

        # Tamper rejection case -> deletes .part and raises UpdateVerificationError
        bad_info = UpdateInfo(
            current_version="1.1.0",
            latest_version="1.2.0",
            update_available=True,
            tag="v1.2.0",
            download_url=f"{base_url}/bad/ScreenQR.exe",
            asset_name="ScreenQR.exe",
            sha256=good_sha,
            size_bytes=len(tampered_bytes),
        )
        bad_dir = tmp_path / "downloads_tampered"
        with pytest.raises(UpdateVerificationError, match="SHA-256 checksum mismatch"):
            updater.download_and_verify(bad_info, dest_dir=bad_dir)

        assert not (bad_dir / "ScreenQR.exe").exists()
        assert not (bad_dir / "ScreenQR.exe.part").exists()


def test_url_security_rejects_non_https_and_insecure_redirect(tmp_path: Path) -> None:
    # 1. Non-HTTPS remote manifest URL rejected without network call
    cfg_bad = AppConfig(update_manifest_url="http://example.com/version.json")
    updater = AutoUpdater(cfg_bad, current_version="1.1.0", platform_override="win32")
    info = updater.check_for_update(timeout_sec=2.0)
    assert info.update_available is False
    assert "non-HTTPS" in info.error or "Rejected insecure" in info.error

    # 2. Non-HTTPS remote download URL rejected in download_and_verify
    for bad_url in (
        "http://evil.example/ScreenQR.exe",
        "http://127.0.0.1.evil.example/ScreenQR.exe",
        "file:///etc/passwd",
        "ftp://example.com/ScreenQR.exe",
    ):
        bad_info = UpdateInfo(
            current_version="1.1.0",
            latest_version="1.2.0",
            update_available=True,
            tag="v1.2.0",
            download_url=bad_url,
            asset_name="ScreenQR.exe",
        )
        with pytest.raises(UpdateVerificationError):
            updater.download_and_verify(bad_info, dest_dir=tmp_path)

    # 3. Redirect to non-HTTPS external host is blocked
    routes = {
        "/redirect-evil": (
            302,
            {"Location": "http://evil.example/ScreenQR.exe"},
            b"",
        ),
    }
    with _local_http_server(routes) as (base_url, _reqs):
        redir_info = UpdateInfo(
            current_version="1.1.0",
            latest_version="1.2.0",
            update_available=True,
            tag="v1.2.0",
            download_url=f"{base_url}/redirect-evil",
            asset_name="ScreenQR.exe",
        )
        with pytest.raises(UpdateVerificationError, match="Rejected insecure"):
            updater.download_and_verify(redir_info, dest_dir=tmp_path)


# ---------------------------------------------------------------------------
# 3. Live local HTTP server: version.json manifest & GitHub API fallback
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("plat", "expected_asset", "expected_key"),
    [
        ("win32", "ScreenQR.exe", "windows_exe"),
        ("darwin", "ScreenQR-macos-universal.zip", "macos_zip"),
        ("linux", "ScreenQR-linux-x64.tar.gz", "linux_tar"),
    ],
)
def test_check_for_update_manifest_platform_selection(
    plat: str,
    expected_asset: str,
    expected_key: str,
) -> None:
    asset_bytes = f"mock-{plat}-binary".encode("utf-8")
    asset_sha = hashlib.sha256(asset_bytes).hexdigest().lower()

    routes: dict[str, tuple[int, str, bytes]] = {}
    with _local_http_server(routes) as (base_url, reqs):
        manifest = {
            "schema_version": 1,
            "app": "ScreenQR",
            "version": "1.2.0",
            "tag": "v1.2.0",
            "repo": "rozetkaaaa/ScreenQR",
            "published_at": "2026-12-09T02:00:00Z",
            "release_page_url": "https://github.com/rozetkaaaa/ScreenQR/releases/tag/v1.2.0",
            "pwa_url": "https://rozetkaaaa.github.io/ScreenQR/",
            "release_notes": "OTA test release",
            "assets": {
                "windows_exe": {
                    "name": "ScreenQR.exe",
                    "url": f"{base_url}/dl/ScreenQR.exe",
                    "sha256": asset_sha,
                    "size": len(asset_bytes),
                },
                "macos_zip": {
                    "name": "ScreenQR-macos-universal.zip",
                    "url": f"{base_url}/dl/ScreenQR-macos-universal.zip",
                    "sha256": asset_sha,
                    "size": len(asset_bytes),
                },
                "linux_tar": {
                    "name": "ScreenQR-linux-x64.tar.gz",
                    "url": f"{base_url}/dl/ScreenQR-linux-x64.tar.gz",
                    "sha256": asset_sha,
                    "size": len(asset_bytes),
                },
            },
        }
        routes["/version.json"] = (200, "application/json", json.dumps(manifest).encode("utf-8"))

        cfg = AppConfig(update_manifest_url=f"{base_url}/version.json")
        updater = AutoUpdater(cfg, current_version="1.1.0", platform_override=plat)
        info = updater.check_for_update(timeout_sec=5.0)

        assert info.error == ""
        assert info.source == "manifest"
        assert info.update_available is True
        assert info.latest_version == "1.2.0"
        assert info.tag == "v1.2.0"
        assert info.asset_name == expected_asset
        assert info.download_url == f"{base_url}/dl/{expected_asset}"
        assert info.sha256 == asset_sha
        assert info.size_bytes == len(asset_bytes)
        assert info.release_notes == "OTA test release"
        assert reqs[0]["user_agent"] == "ScreenQR/1.1.0"
        assert expected_key in manifest["assets"]


def test_update_channel_stable_vs_beta() -> None:
    manifest = {
        "schema_version": 1,
        "app": "ScreenQR",
        "version": "1.2.0-beta.1",
        "tag": "v1.2.0-beta.1",
        "assets": {},
    }
    routes = {"/version.json": (200, "application/json", json.dumps(manifest).encode("utf-8"))}
    with _local_http_server(routes) as (base_url, _reqs):
        stable_cfg = AppConfig(update_manifest_url=f"{base_url}/version.json", update_channel="stable")
        stable_info = AutoUpdater(stable_cfg, current_version="1.1.0").check_for_update()
        assert stable_info.update_available is False
        assert stable_info.latest_version == "1.2.0-beta.1"

        beta_cfg = AppConfig(update_manifest_url=f"{base_url}/version.json", update_channel="beta")
        beta_info = AutoUpdater(beta_cfg, current_version="1.1.0").check_for_update()
        assert beta_info.update_available is True


def test_github_api_fallback_with_sha256sums_and_download(tmp_path: Path) -> None:
    binary_bytes = b"MZ-mock-screenqr-v1.3.0-executable" * 256
    binary_sha = hashlib.sha256(binary_bytes).hexdigest().lower()
    sha256sums_body = (
        f"{'0' * 64}  ScreenQR-macos-universal.zip\n"
        f"{binary_sha}  ScreenQR.exe\n"
    ).encode("utf-8")

    routes: dict[str, tuple[int, str, bytes]] = {}
    with _local_http_server(routes) as (base_url, reqs):
        gh_payload = {
            "tag_name": "v1.3.0",
            "published_at": "2026-12-10T10:00:00Z",
            "body": "Fallback GitHub release notes",
            "html_url": "https://github.com/rozetkaaaa/ScreenQR/releases/tag/v1.3.0",
            "assets": [
                {
                    "name": "ScreenQR.exe",
                    "browser_download_url": f"{base_url}/assets/ScreenQR.exe",
                    "size": len(binary_bytes),
                },
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": f"{base_url}/assets/SHA256SUMS.txt",
                    "size": len(sha256sums_body),
                },
            ],
        }
        routes["/version.json"] = (503, "text/plain", b"pages unavailable")
        routes["/repos/rozetkaaaa/ScreenQR/releases/latest"] = (
            200,
            "application/json",
            json.dumps(gh_payload).encode("utf-8"),
        )
        routes["/assets/SHA256SUMS.txt"] = (200, "text/plain", sha256sums_body)
        routes["/assets/ScreenQR.exe"] = (200, "application/octet-stream", binary_bytes)

        cfg = AppConfig(
            update_manifest_url=f"{base_url}/version.json",
            update_repo="rozetkaaaa/ScreenQR",
        )
        updater = AutoUpdater(cfg, current_version="1.1.0", platform_override="win32")
        updater._github_api_base = base_url

        info = updater.check_for_update(timeout_sec=5.0)
        assert info.error == ""
        assert info.source == "github_api"
        assert info.update_available is True
        assert info.latest_version == "1.3.0"
        assert info.asset_name == "ScreenQR.exe"
        assert info.sha256 == binary_sha
        assert info.release_notes == "Fallback GitHub release notes"

        downloaded = updater.download_and_verify(info, dest_dir=tmp_path)
        assert downloaded.read_bytes() == binary_bytes
        paths = [r["path"] for r in reqs]
        assert "/version.json" in paths
        assert "/repos/rozetkaaaa/ScreenQR/releases/latest" in paths
        assert "/assets/SHA256SUMS.txt" in paths


# ---------------------------------------------------------------------------
# 4. apply_update dry_run across Windows, macOS, Linux, and dev/source
# ---------------------------------------------------------------------------


def test_apply_update_dry_run_all_platforms_and_dev(tmp_path: Path) -> None:
    cfg = AppConfig()

    # Windows standalone .exe dry-run
    win_exe = tmp_path / "win" / "ScreenQR.exe"
    win_exe.parent.mkdir(parents=True)
    win_exe.write_bytes(b"v1.0.0-win")
    win_info = UpdateInfo(
        current_version="1.0.0",
        latest_version="1.2.0",
        update_available=True,
        tag="v1.2.0",
        asset_name="ScreenQR.exe",
        download_url="https://github.com/rozetkaaaa/ScreenQR/releases/download/v1.2.0/ScreenQR.exe",
    )
    win_updater = AutoUpdater(
        cfg, current_version="1.0.0", current_executable=win_exe, platform_override="win32"
    )
    win_out = win_updater.apply_update(win_info, dry_run=True, relaunch=True, current_pid=4242)
    assert win_out.ok is True
    assert win_out.action == "apply_update_dry_run"
    assert "ScreenQR.exe.bak" in win_out.message
    assert "--version" in win_out.message
    assert "--tray" in win_out.message
    assert "4242" in win_out.message
    assert win_exe.read_bytes() == b"v1.0.0-win"

    # macOS standalone runtime dry-run
    mac_bin = tmp_path / "ScreenQR.app" / "Contents" / "Resources" / "runtime" / "ScreenQR"
    mac_bin.parent.mkdir(parents=True)
    mac_bin.write_bytes(b"v1.0.0-mac")
    mac_info = UpdateInfo(
        current_version="1.0.0",
        latest_version="1.2.0",
        update_available=True,
        tag="v1.2.0",
        asset_name="ScreenQR-macos-universal.zip",
        download_url="https://github.com/rozetkaaaa/ScreenQR/releases/download/v1.2.0/ScreenQR-macos-universal.zip",
    )
    mac_updater = AutoUpdater(
        cfg, current_version="1.0.0", current_executable=mac_bin, platform_override="darwin"
    )
    mac_out = mac_updater.apply_update(mac_info, dry_run=True)
    assert mac_out.ok is True
    assert mac_out.action == "apply_update_dry_run"
    assert "runtime.bak" in mac_out.message
    assert "LaunchAgent" in mac_out.message
    assert mac_bin.read_bytes() == b"v1.0.0-mac"

    # Linux standalone runtime dry-run
    lin_bin = tmp_path / "linux_install" / "runtime" / "ScreenQR"
    lin_bin.parent.mkdir(parents=True)
    lin_bin.write_bytes(b"v1.0.0-linux")
    lin_info = UpdateInfo(
        current_version="1.0.0",
        latest_version="1.2.0",
        update_available=True,
        tag="v1.2.0",
        asset_name="ScreenQR-linux-x64.tar.gz",
        download_url="https://github.com/rozetkaaaa/ScreenQR/releases/download/v1.2.0/ScreenQR-linux-x64.tar.gz",
    )
    lin_updater = AutoUpdater(
        cfg, current_version="1.0.0", current_executable=lin_bin, platform_override="linux"
    )
    lin_out = lin_updater.apply_update(lin_info, dry_run=True)
    assert lin_out.ok is True
    assert lin_out.action == "apply_update_dry_run"
    assert "runtime.bak" in lin_out.message
    assert "systemd --user" in lin_out.message
    assert lin_bin.read_bytes() == b"v1.0.0-linux"

    # Dev/source checkout dry-run (current_executable=None)
    dev_updater = AutoUpdater(cfg, current_version="1.0.0", current_executable=None)
    dev_out = dev_updater.apply_update(win_info, dry_run=True)
    assert dev_out.ok is True
    assert dev_out.action == "apply_update_dry_run"
    assert "dry-run" in dev_out.message.lower()


# ---------------------------------------------------------------------------
# 5. macOS (.zip) & Linux (.tar.gz) runtime swap + Zip/Tar Slip security
# ---------------------------------------------------------------------------


def test_unix_runtime_atomic_swap_macos_zip_and_linux_tar(tmp_path: Path) -> None:
    cfg = AppConfig()

    # macOS .zip runtime swap (valid POSIX shell script so --version check succeeds on darwin CI)
    mac_runtime = tmp_path / "mac" / "Resources" / "runtime"
    mac_runtime.mkdir(parents=True)
    (mac_runtime / "ScreenQR").write_text("old-mac-v1.0.0", encoding="utf-8")

    mac_payload = "#!/bin/sh\necho 'ScreenQR 1.2.0'\n"
    mac_zip = tmp_path / "ScreenQR-macos-universal.zip"
    with zipfile.ZipFile(mac_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zinfo = zipfile.ZipInfo("ScreenQR/runtime/ScreenQR")
        zinfo.external_attr = 0o755 << 16
        zf.writestr(zinfo, mac_payload)
        zf.writestr("ScreenQR/runtime/_internal/data.txt", "bundle-ok")

    mac_info = UpdateInfo(
        current_version="1.0.0",
        latest_version="1.2.0",
        update_available=True,
        tag="v1.2.0",
        asset_name=mac_zip.name,
        sha256=compute_file_sha256(mac_zip),
    )
    mac_updater = AutoUpdater(
        cfg,
        current_version="1.0.0",
        current_executable=mac_runtime / "ScreenQR",
        platform_override="darwin",
    )
    res_mac = mac_updater.apply_update(mac_info, downloaded_path=mac_zip, dry_run=False)
    assert res_mac.ok is True
    assert res_mac.action == "apply_update_ready_restart"
    assert (mac_runtime / "ScreenQR").read_text(encoding="utf-8") == mac_payload
    assert (mac_runtime.parent / "runtime.bak" / "ScreenQR").read_text(encoding="utf-8") == "old-mac-v1.0.0"

    # Linux .tar.gz runtime swap (valid POSIX shell script so --version check succeeds on linux CI)
    lin_runtime = tmp_path / "linux" / "screenqr" / "runtime"
    lin_runtime.mkdir(parents=True)
    (lin_runtime / "ScreenQR").write_text("old-linux-v1.0.0", encoding="utf-8")

    lin_tar = tmp_path / "ScreenQR-linux-x64.tar.gz"
    lin_payload_text = "#!/bin/sh\necho 'ScreenQR 1.2.0'\n"
    with tarfile.open(lin_tar, "w:gz") as tf:
        payload = lin_payload_text.encode("utf-8")
        ti = tarfile.TarInfo("screenqr/runtime/ScreenQR")
        ti.size = len(payload)
        ti.mode = 0o755
        tf.addfile(ti, io.BytesIO(payload))

    lin_info = UpdateInfo(
        current_version="1.0.0",
        latest_version="1.2.0",
        update_available=True,
        tag="v1.2.0",
        asset_name=lin_tar.name,
        sha256=compute_file_sha256(lin_tar),
    )
    lin_updater = AutoUpdater(
        cfg,
        current_version="1.0.0",
        current_executable=lin_runtime / "ScreenQR",
        platform_override="linux",
    )
    res_lin = lin_updater.apply_update(lin_info, downloaded_path=lin_tar, dry_run=False)
    assert res_lin.ok is True
    assert res_lin.action == "apply_update_ready_restart"
    assert (lin_runtime / "ScreenQR").read_text(encoding="utf-8") == lin_payload_text
    assert (lin_runtime.parent / "runtime.bak" / "ScreenQR").read_text(encoding="utf-8") == "old-linux-v1.0.0"


def test_archive_zip_slip_rejected(tmp_path: Path) -> None:
    malicious_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(malicious_zip, "w") as zf:
        zf.writestr("../../escaped.txt", "pwned")

    lin_runtime = tmp_path / "app" / "runtime"
    lin_runtime.mkdir(parents=True)
    (lin_runtime / "ScreenQR").write_text("safe-v1.0.0", encoding="utf-8")

    info = UpdateInfo(
        current_version="1.0.0",
        latest_version="1.2.0",
        update_available=True,
        tag="v1.2.0",
        asset_name=malicious_zip.name,
        sha256=compute_file_sha256(malicious_zip),
    )
    updater = AutoUpdater(
        AppConfig(),
        current_version="1.0.0",
        current_executable=lin_runtime / "ScreenQR",
        platform_override="darwin",
    )
    with pytest.raises(UpdateVerificationError, match="escapes staging"):
        updater.apply_update(info, downloaded_path=malicious_zip, dry_run=False)


# ---------------------------------------------------------------------------
# 6. Real Windows swap-script E2E tests (swap + wait PID + relaunch + rollback)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform != "win32", reason="Real Windows PowerShell swap E2E runs on Windows")
def test_windows_swap_script_real_e2e_success_and_relaunch(tmp_path: Path) -> None:
    install_dir = tmp_path / "ScreenQR Install"  # Intentional space to test quoting!
    install_dir.mkdir(parents=True)
    target_cmd = install_dir / "ScreenQR.cmd"
    marker_file = install_dir / "relaunch_marker.txt"

    old_body = "@echo off\r\nif \"%~1\"==\"--version\" (\r\n  echo ScreenQR 1.0.0\r\n  exit /b 0\r\n)\r\nexit /b 0\r\n"
    new_body = (
        "@echo off\r\n"
        "if \"%~1\"==\"--version\" (\r\n"
        "  echo ScreenQR 1.2.0\r\n"
        "  exit /b 0\r\n"
        ")\r\n"
        "if \"%~1\"==\"--tray\" (\r\n"
        f"  echo relaunched-1.2.0> \"{marker_file}\"\r\n"
        "  exit /b 0\r\n"
        ")\r\n"
        "exit /b 0\r\n"
    )
    target_cmd.write_text(old_body, encoding="utf-8")

    downloaded = tmp_path / "staged_new.cmd"
    downloaded.write_text(new_body, encoding="utf-8")

    # Real child process whose PID the PowerShell swap script must wait for before swapping
    sleeper = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(0.6)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        info = UpdateInfo(
            current_version="1.0.0",
            latest_version="1.2.0",
            update_available=True,
            tag="v1.2.0",
            asset_name="ScreenQR.cmd",
            sha256=compute_file_sha256(downloaded),
        )
        updater = AutoUpdater(
            AppConfig(),
            current_version="1.0.0",
            current_executable=target_cmd,
            platform_override="win32",
        )
        outcome = updater.apply_update(
            info,
            downloaded_path=downloaded,
            dry_run=False,
            relaunch=True,
            current_pid=sleeper.pid,
        )
        assert outcome.ok is True
        assert outcome.action == "apply_update_scheduled"
        assert updater.last_swap_log is not None
        assert updater.last_swap_script is not None

        sleeper.wait(timeout=10.0)
        log_path = updater.last_swap_log

        completed = _wait_until(
            lambda: log_path.is_file() and "SWAP COMPLETED" in log_path.read_text(encoding="utf-8", errors="replace"),
            timeout_sec=20.0,
        )
        log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else "<no log>"
        assert completed, f"Swap script did not complete in time. Log:\n{log_text}"

        # Verify new binary is active and responds with 1.2.0
        ver_proc = subprocess.run(
            ["cmd.exe", "/c", str(target_cmd), "--version"],
            capture_output=True,
            text=True,
            timeout=10.0,
            check=False,
        )
        assert ver_proc.returncode == 0
        assert "ScreenQR 1.2.0" in ver_proc.stdout

        # Verify .bak backup holds the old 1.0.0 binary
        bak_path = install_dir / "ScreenQR.cmd.bak"
        assert bak_path.is_file()
        assert "ScreenQR 1.0.0" in bak_path.read_text(encoding="utf-8")

        # Verify --tray relaunch executed
        relaunched = _wait_until(lambda: marker_file.is_file(), timeout_sec=10.0)
        assert relaunched, f"Expected relaunch marker at {marker_file}. Log:\n{log_text}"
        assert "relaunched-1.2.0" in marker_file.read_text(encoding="utf-8")
    finally:
        if sleeper.poll() is None:
            sleeper.kill()
        if updater.last_swap_script and updater.last_swap_script.exists():
            updater.last_swap_script.unlink(missing_ok=True)
        if updater.last_swap_log and updater.last_swap_log.exists():
            updater.last_swap_log.unlink(missing_ok=True)


@pytest.mark.skipif(sys.platform != "win32", reason="Real Windows PowerShell rollback E2E runs on Windows")
def test_windows_swap_script_real_e2e_rollback_on_broken_exe(tmp_path: Path) -> None:
    """Attempt swap with a corrupt .exe (invalid PE), verify automatic .bak rollback."""
    install_dir = tmp_path / "RollbackApp"
    install_dir.mkdir(parents=True)
    target_exe = install_dir / "ScreenQR.exe"

    # If running in a Python venv, copy pyvenv.cfg to parent so copied launcher .exe runs --version too
    pyvenv_cfg = Path(sys.prefix) / "pyvenv.cfg"
    can_run_copied_exe = False
    if pyvenv_cfg.is_file():
        shutil.copy2(pyvenv_cfg, tmp_path / "pyvenv.cfg")
        shutil.copy2(sys.executable, target_exe)
        pre_check = subprocess.run([str(target_exe), "--version"], capture_output=True, text=True, timeout=10.0)
        can_run_copied_exe = pre_check.returncode == 0
    else:
        target_exe.write_bytes(b"MZ-original-working-screenqr-v1.0.0" * 64)

    original_sha = compute_file_sha256(target_exe)

    # Corrupt new executable (valid SHA-256 matching manifest, but invalid PE that cannot execute --version)
    broken_new = tmp_path / "broken_ScreenQR.exe"
    broken_new.write_bytes(b"NOT_A_VALID_PE_BINARY_CORRUPT_BUILD" * 64)
    broken_sha = compute_file_sha256(broken_new)

    info = UpdateInfo(
        current_version="1.0.0",
        latest_version="1.2.0",
        update_available=True,
        tag="v1.2.0",
        asset_name="ScreenQR.exe",
        sha256=broken_sha,
    )
    updater = AutoUpdater(
        AppConfig(),
        current_version="1.0.0",
        current_executable=target_exe,
        platform_override="win32",
    )
    try:
        outcome = updater.apply_update(
            info,
            downloaded_path=broken_new,
            dry_run=False,
            relaunch=False,
            current_pid=0,
        )
        assert outcome.ok is True
        assert updater.last_swap_log is not None
        log_path = updater.last_swap_log

        rolled_back = _wait_until(
            lambda: log_path.is_file()
            and "ROLLBACK SUCCEEDED" in log_path.read_text(encoding="utf-8", errors="replace"),
            timeout_sec=20.0,
        )
        log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else "<no log>"
        assert rolled_back, f"Rollback did not succeed in time. Log:\n{log_text}"

        # Original working .exe must be fully restored byte-for-byte!
        assert target_exe.is_file()
        assert compute_file_sha256(target_exe) == original_sha
        if can_run_copied_exe:
            post_check = subprocess.run([str(target_exe), "--version"], capture_output=True, text=True, timeout=10.0)
            assert post_check.returncode == 0
    finally:
        if updater.last_swap_script and updater.last_swap_script.exists():
            updater.last_swap_script.unlink(missing_ok=True)
        if updater.last_swap_log and updater.last_swap_log.exists():
            updater.last_swap_log.unlink(missing_ok=True)


@pytest.mark.skipif(sys.platform != "win32", reason="Real Windows PowerShell rollback E2E runs on Windows")
def test_windows_swap_script_real_e2e_rollback_on_nonzero_exit(tmp_path: Path) -> None:
    """New binary launches cleanly but fails --version with exit code 1 -> must restore v1.0.0."""
    install_dir = tmp_path / "RollbackCmd"
    install_dir.mkdir(parents=True)
    target_cmd = install_dir / "ScreenQR.cmd"

    good_old = "@echo off\r\nif \"%~1\"==\"--version\" (\r\n  echo ScreenQR 1.0.0\r\n  exit /b 0\r\n)\r\nexit /b 0\r\n"
    failing_new = "@echo off\r\necho fatal boot crash 1>&2\r\nexit /b 42\r\n"
    target_cmd.write_text(good_old, encoding="utf-8")
    original_sha = compute_file_sha256(target_cmd)

    bad_downloaded = tmp_path / "crashing_new.cmd"
    bad_downloaded.write_text(failing_new, encoding="utf-8")

    info = UpdateInfo(
        current_version="1.0.0",
        latest_version="1.2.0",
        update_available=True,
        tag="v1.2.0",
        asset_name="ScreenQR.cmd",
        sha256=compute_file_sha256(bad_downloaded),
    )
    updater = AutoUpdater(
        AppConfig(),
        current_version="1.0.0",
        current_executable=target_cmd,
        platform_override="win32",
    )
    try:
        outcome = updater.apply_update(
            info,
            downloaded_path=bad_downloaded,
            dry_run=False,
            relaunch=False,
            current_pid=0,
        )
        assert outcome.ok is True
        assert updater.last_swap_log is not None
        log_path = updater.last_swap_log

        rolled_back = _wait_until(
            lambda: log_path.is_file()
            and "ROLLBACK SUCCEEDED" in log_path.read_text(encoding="utf-8", errors="replace"),
            timeout_sec=20.0,
        )
        log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else "<no log>"
        assert rolled_back, f"Rollback did not succeed in time. Log:\n{log_text}"
        assert "exit_code=42" in log_text

        assert compute_file_sha256(target_cmd) == original_sha
        ver = subprocess.run(
            ["cmd.exe", "/c", str(target_cmd), "--version"],
            capture_output=True,
            text=True,
            timeout=10.0,
        )
        assert ver.returncode == 0
        assert "ScreenQR 1.0.0" in ver.stdout
    finally:
        if updater.last_swap_script and updater.last_swap_script.exists():
            updater.last_swap_script.unlink(missing_ok=True)
        if updater.last_swap_log and updater.last_swap_log.exists():
            updater.last_swap_log.unlink(missing_ok=True)


def test_apply_update_rejects_tampered_downloaded_file(tmp_path: Path) -> None:
    target_exe = tmp_path / "ScreenQR.exe"
    target_exe.write_bytes(b"v1.0.0")
    tampered = tmp_path / "tampered.exe"
    tampered.write_bytes(b"evil-payload")

    info = UpdateInfo(
        current_version="1.0.0",
        latest_version="1.2.0",
        update_available=True,
        tag="v1.2.0",
        asset_name="ScreenQR.exe",
        sha256="a" * 64,
    )
    updater = AutoUpdater(
        AppConfig(),
        current_version="1.0.0",
        current_executable=target_exe,
        platform_override="win32",
    )
    with pytest.raises(UpdateVerificationError, match="SHA-256 mismatch"):
        updater.apply_update(info, downloaded_path=tampered, dry_run=False)


def test_render_windows_swap_script_escapes_single_quotes(tmp_path: Path) -> None:
    script = render_windows_swap_script(
        target_exe=tmp_path / "O'Connor" / "ScreenQR.exe",
        staged_exe=tmp_path / "O'Connor" / ".ScreenQR.exe.staged",
        backup_exe=tmp_path / "O'Connor" / "ScreenQR.exe.bak",
        log_path=tmp_path / "swap.log",
        wait_pid=999,
        relaunch=True,
    )
    assert "O''Connor" in script
    assert "$WaitPid    = 999" in script
    assert "$Relaunch   = $true" in script


# ---------------------------------------------------------------------------
# 7. scripts/generate_version_manifest.py CLI test
# ---------------------------------------------------------------------------


def test_generate_version_manifest_cli_full_schema(tmp_path: Path) -> None:
    assets_dir = tmp_path / "release-assets"
    assets_dir.mkdir()

    expected_files = {
        "windows_exe": ("ScreenQR.exe", b"win-exe-bytes-1.1.0"),
        "windows_zip": ("ScreenQR-windows-x64.zip", b"win-zip-bytes-1.1.0"),
        "macos_zip": ("ScreenQR-macos-universal.zip", b"mac-zip-bytes-1.1.0"),
        "linux_tar": ("ScreenQR-linux-x64.tar.gz", b"linux-tar-bytes-1.1.0"),
        "android_apk": ("ScreenQR-android.apk", b"android-apk-bytes-1.1.0"),
        "ios_shortcut": ("ScreenQR-BackTap.shortcut", b"ios-shortcut-bytes-1.1.0"),
    }
    for _key, (fname, content) in expected_files.items():
        (assets_dir / fname).write_bytes(content)

    out_json = tmp_path / "out" / "version.json"
    out_sums = tmp_path / "out" / "SHA256SUMS.txt"

    proc = subprocess.run(
        [
            sys.executable,
            str(MANIFEST_SCRIPT),
            "--version",
            "1.1.0",
            "--tag",
            "v1.1.0",
            "--repo",
            "rozetkaaaa/ScreenQR",
            "--release-notes",
            "Cross-device OTA auto-update system.",
            "--assets-dir",
            str(assets_dir),
            "--output",
            str(out_json),
            "--sha256sums-output",
            str(out_sums),
        ],
        capture_output=True,
        text=True,
        timeout=15.0,
        check=False,
    )
    assert proc.returncode == 0, f"stderr: {proc.stderr}\nstdout: {proc.stdout}"
    assert out_json.is_file()
    assert out_sums.is_file()

    # Pure LF endings check
    assert b"\r\n" not in out_json.read_bytes()
    assert b"\r\n" not in out_sums.read_bytes()

    manifest = json.loads(out_json.read_text(encoding="utf-8"))
    assert manifest["schema_version"] == 1
    assert manifest["app"] == "ScreenQR"
    assert manifest["version"] == "1.1.0"
    assert manifest["tag"] == "v1.1.0"
    assert manifest["repo"] == "rozetkaaaa/ScreenQR"
    assert manifest["published_at"].endswith("Z")
    assert manifest["release_page_url"] == "https://github.com/rozetkaaaa/ScreenQR/releases/tag/v1.1.0"
    assert manifest["pwa_url"] == "https://rozetkaaaa.github.io/ScreenQR/"
    assert manifest["release_notes"] == "Cross-device OTA auto-update system."

    for key, (fname, content) in expected_files.items():
        assert key in manifest["assets"]
        entry = manifest["assets"][key]
        assert entry["name"] == fname
        assert entry["url"] == f"https://github.com/rozetkaaaa/ScreenQR/releases/download/v1.1.0/{fname}"
        assert entry["sha256"] == hashlib.sha256(content).hexdigest().lower()
        assert entry["size"] == len(content)

    # Verify SHA256SUMS.txt parses with updater's parser and matches every file
    sums_map = updater_mod._parse_sha256sums(out_sums.read_text(encoding="utf-8"))
    for _key, (fname, content) in expected_files.items():
        assert sums_map[fname] == hashlib.sha256(content).hexdigest().lower()


def test_generate_version_manifest_cli_partial_assets_and_default_version(tmp_path: Path) -> None:
    assets_dir = tmp_path / "partial"
    assets_dir.mkdir()
    (assets_dir / "ScreenQR.exe").write_bytes(b"only-exe")

    out_json = tmp_path / "version.json"
    proc = subprocess.run(
        [
            sys.executable,
            str(MANIFEST_SCRIPT),
            "--assets-dir",
            str(assets_dir),
            "--output",
            str(out_json),
        ],
        capture_output=True,
        text=True,
        timeout=15.0,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    manifest = json.loads(out_json.read_text(encoding="utf-8"))
    from screenqr import __version__ as _pkg_version

    assert manifest["version"] == _pkg_version
    assert manifest["tag"] == f"v{_pkg_version}"
    assert list(manifest["assets"].keys()) == ["windows_exe"]
    assert manifest["assets"]["windows_exe"]["size"] == len(b"only-exe")


# ---------------------------------------------------------------------------
# 8. Background update loop lifecycle & zero leaked threads
# ---------------------------------------------------------------------------


def test_background_loop_notifies_and_zero_leaked_threads() -> None:
    manifest = {
        "schema_version": 1,
        "app": "ScreenQR",
        "version": "1.9.0",
        "tag": "v1.9.0",
        "assets": {
            "windows_exe": {
                "name": "ScreenQR.exe",
                "url": "https://github.com/rozetkaaaa/ScreenQR/releases/download/v1.9.0/ScreenQR.exe",
                "sha256": "a" * 64,
                "size": 100,
            }
        },
    }
    routes = {"/version.json": (200, "application/json", json.dumps(manifest).encode("utf-8"))}

    with _local_http_server(routes) as (base_url, _reqs):
        cfg = AppConfig(update_manifest_url=f"{base_url}/version.json", update_check_interval_hours=6)
        updater = AutoUpdater(cfg, current_version="1.1.0", platform_override="win32")

        received: list[UpdateInfo] = []
        notified = threading.Event()

        def _on_found(info: UpdateInfo) -> None:
            received.append(info)
            notified.set()

        updater.start_background_loop(_on_found, initial_delay_sec=0.05)
        # Idempotent second call must not spawn another updater thread
        updater.start_background_loop(_on_found, initial_delay_sec=0.05)

        updater_threads = [t for t in threading.enumerate() if t.name == "screenqr-updater" and t.is_alive()]
        assert len(updater_threads) == 1

        assert notified.wait(timeout=5.0), "Background loop did not invoke on_update_found callback."
        assert len(received) == 1
        assert received[0].latest_version == "1.9.0"

        updater.stop_background_loop()
        # Idempotent second stop
        updater.stop_background_loop()

        remaining = [t for t in threading.enumerate() if t.name == "screenqr-updater" and t.is_alive()]
        assert remaining == []


def test_background_loop_stops_promptly_during_long_initial_delay() -> None:
    cfg = AppConfig(update_manifest_url="http://127.0.0.1:9/version.json")
    updater = AutoUpdater(cfg, current_version="1.1.0", platform_override="win32")

    t0 = time.monotonic()
    updater.start_background_loop(lambda _info: None, initial_delay_sec=60.0)
    time.sleep(0.05)
    updater.stop_background_loop()
    elapsed = time.monotonic() - t0

    assert elapsed < 2.0
    remaining = [t for t in threading.enumerate() if t.name == "screenqr-updater" and t.is_alive()]
    assert remaining == []


def test_clean_pyinstaller_env_scrubs_meipass2_and_mei_path() -> None:
    from screenqr.core.updater import _clean_pyinstaller_env

    poisoned = {
        "_MEIPASS2": r"C:\Temp\_MEI00000f382",
        "_PYI_ARCHIVE_FILE": r"C:\App\ScreenQR.exe",
        "_PYI_APPLICATION_HOME_DIR": r"C:\Temp\_MEI00000f382",
        "TCL_LIBRARY": r"C:\Temp\_MEI00000f382\_tcl_data",
        "TK_LIBRARY": r"C:\Temp\_MEI00000f382\_tk_data",
        "PATH": r"C:\Temp\_MEI00000f382;C:\Windows\System32;C:\Temp\_MEI9999\bin",
        "SYSTEMROOT": r"C:\Windows",
    }
    cleaned = _clean_pyinstaller_env(poisoned)
    assert "_MEIPASS2" not in cleaned
    assert "_PYI_ARCHIVE_FILE" not in cleaned
    assert "_PYI_APPLICATION_HOME_DIR" not in cleaned
    assert "TCL_LIBRARY" not in cleaned
    assert "TK_LIBRARY" not in cleaned
    assert cleaned["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    assert "_MEI" not in cleaned["PATH"]
    assert r"C:\Windows\System32" in cleaned["PATH"]
    assert cleaned["SYSTEMROOT"] == r"C:\Windows"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows swap script execution test")
def test_windows_swap_script_scrubs_poisoned_meipass2_e2e(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression test: frozen PyInstaller --onefile self-update must scrub _MEIPASS2."""
    install_dir = tmp_path / "install"
    install_dir.mkdir()
    target_cmd = install_dir / "ScreenQR.cmd"
    target_cmd.write_text("@echo off\r\necho ScreenQR 1.2.0\r\nexit /b 0\r\n", encoding="ascii")

    # New binary fails with exit 99 if _MEIPASS2 leaks or PYINSTALLER_RESET_ENVIRONMENT != 1
    new_cmd = tmp_path / "ScreenQR_new.cmd"
    new_cmd.write_text(
        "@echo off\r\n"
        "if defined _MEIPASS2 exit /b 99\r\n"
        "if not \"%PYINSTALLER_RESET_ENVIRONMENT%\"==\"1\" exit /b 98\r\n"
        "echo ScreenQR 1.2.1\r\n"
        "exit /b 0\r\n",
        encoding="ascii",
    )

    monkeypatch.setenv("_MEIPASS2", r"C:\NonExistent\_MEI00000dead")
    monkeypatch.setenv("TCL_LIBRARY", r"C:\NonExistent\_MEI00000dead\_tcl_data")

    cfg = AppConfig()
    updater = AutoUpdater(cfg, current_version="1.2.0", current_executable=target_cmd, platform_override="win32")
    info = UpdateInfo(
        current_version="1.2.0",
        latest_version="1.2.1",
        update_available=True,
        tag="v1.2.1",
        download_url="https://example.invalid/ScreenQR.exe",
        asset_name="ScreenQR.cmd",
        sha256=compute_file_sha256(new_cmd),
    )

    outcome = updater.apply_update(info, downloaded_path=new_cmd, dry_run=False, relaunch=False, current_pid=99999999)
    assert outcome.ok, outcome
    assert updater.last_swap_log is not None

    deadline = time.monotonic() + 20.0
    log_text = ""
    while time.monotonic() < deadline:
        if updater.last_swap_log.exists():
            log_text = updater.last_swap_log.read_text(encoding="utf-8", errors="replace")
            if "SWAP COMPLETED" in log_text or "ROLLBACK" in log_text:
                break
        time.sleep(0.2)

    assert "Verification PASSED" in log_text, log_text
    assert "SWAP COMPLETED" in log_text, log_text
    assert "ScreenQR 1.2.1" in target_cmd.read_text(encoding="ascii")
