"""Integration tests for ScreenQRApp, CLI entry point, CompanionServer, Tray, and Settings UI."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import tkinter as tk
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import numpy as np
from PIL import Image
import pytest
import qrcode

from screenqr import __app_name__, __default_pwa_url__, __version__
from screenqr.__main__ import main as cli_main
from screenqr.app import ScreenQRApp
from screenqr.companion.server import CompanionServer, get_lan_ip
from screenqr.contracts import ActionOutcome, AppConfig, UpdateInfo
from screenqr.core import i18n
from screenqr.core.decoder import QRDecoder
from screenqr.core.history import HistoryStore
from screenqr.core.payload import parse_payload
from screenqr.ui.settings_ui import (
    SettingsHistoryWindow,
    TEST_QR_URL,
    TEST_QR_WIFI,
    build_test_qr_window,
    render_pairing_qr_image,
    render_test_qr_images,
)
from screenqr.ui.tray import TrayController, create_tray_icon_image

DESKTOP_ROOT = Path(__file__).resolve().parents[1] / "desktop"


def _run_cli_subprocess(
    *args: str,
    env_extra: dict[str, str] | None = None,
    timeout: int = 90,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        f"{DESKTOP_ROOT}{os.pathsep}{existing_pp}" if existing_pp else str(DESKTOP_ROOT)
    )
    env["PYTHONIOENCODING"] = "utf-8"
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, "-m", "screenqr", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
        check=False,
    )


def _save_qr_png(path: Path, text: str, *, inverted: bool = False) -> Path:
    img = qrcode.make(text).convert("RGB")
    if inverted:
        arr = 255 - np.asarray(img, dtype=np.uint8)
        img = Image.fromarray(arr, mode="RGB")
    img.save(path, format="PNG")
    return path


# ---------------------------------------------------------------------------
# CLI Integration Tests (subprocess + in-process main())
# ---------------------------------------------------------------------------


def test_cli_version_subprocess_and_json(capsys: pytest.CaptureFixture[str]) -> None:
    # Real subprocess check verifies `python -m screenqr --version` fast startup
    proc = _run_cli_subprocess("--version", timeout=20)
    assert proc.returncode == 0, proc.stderr
    assert __app_name__ in proc.stdout
    assert __version__ in proc.stdout

    rc = cli_main(["--version", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["app"] == __app_name__
    assert data["version"] == __version__


def test_cli_self_test_and_combined_version_flag(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("SCREENQR_CONFIG_DIR", str(tmp_path / "cfg"))

    rc = cli_main(["--self-test", "--json"])
    assert rc == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is True
    assert report["version"] == __version__
    for check_name, check_data in report["checks"].items():
        assert check_data.get("ok") is True, f"Self-test check failed: {check_name} -> {check_data}"

    # Combined `--version --self-test` prints version AND runs self-test
    rc_combo = cli_main(["--version", "--self-test"])
    assert rc_combo == 0
    combo_out = capsys.readouterr().out
    assert __version__ in combo_out
    assert "PASS" in combo_out


def test_cli_headless_scan_subprocess_standard_and_inverted(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    url_png = _save_qr_png(tmp_path / "url_qr.png", "https://example.org/screenqr-integration")
    # Real subprocess E2E check for `--headless-scan`
    proc = _run_cli_subprocess("--headless-scan", str(url_png), "--json", timeout=90)
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["count"] == 1
    assert data["backend"] == "file"
    item = data["items"][0]
    assert item["text"] == "https://example.org/screenqr-integration"
    assert item["kind"] == "url"
    assert item["risk_level"] == "safe"
    assert item["bbox"]["width"] > 0 and item["bbox"]["height"] > 0

    # Inverted dark-mode Wi-Fi QR via CLI main()
    wifi_png = _save_qr_png(
        tmp_path / "dark_wifi.png",
        "WIFI:T:WPA;S:DarkGlassNet;P:Emerald123;;",
        inverted=True,
    )
    rc_inv = cli_main(["--headless-scan", str(wifi_png), "--json"])
    assert rc_inv == 0
    inv_data = json.loads(capsys.readouterr().out)
    assert inv_data["count"] == 1
    assert inv_data["items"][0]["kind"] == "wifi"
    assert "DarkGlassNet" in inv_data["items"][0]["text"]


def test_cli_headless_scan_missing_file_returns_error(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    missing = tmp_path / "does_not_exist.png"
    rc = cli_main(["--headless-scan", str(missing), "--json"])
    assert rc == 2
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is False


def test_cli_benchmark_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("SCREENQR_CONFIG_DIR", str(tmp_path / "cfg"))
    rc = cli_main(["--benchmark", "--iterations", "2", "--json"])
    assert rc == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is True
    assert report["iterations"] == 2
    assert report["synthetic_qr_decoded"] is True
    assert report["frame_size"][0] > 0 and report["frame_size"][1] > 0
    assert report["capture_ms_avg"] >= 0.0
    assert report["synthetic_1080p_qr_decode_ms_avg"] < 250.0


def test_cli_autostart_status_and_dry_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("SCREENQR_CONFIG_DIR", str(tmp_path / "cfg"))

    assert cli_main(["--autostart-status", "--json"]) == 0
    st_data = json.loads(capsys.readouterr().out)
    assert "supported" in st_data and "enabled" in st_data and "mechanism" in st_data

    assert cli_main(["--install-autostart", "--dry-run", "--json"]) == 0
    inst_data = json.loads(capsys.readouterr().out)
    assert inst_data["platform"]

    assert cli_main(["--uninstall-autostart", "--dry-run", "--json"]) == 0
    uninst_data = json.loads(capsys.readouterr().out)
    assert uninst_data["platform"]


# ---------------------------------------------------------------------------
# CompanionServer HTTP, MIME, Health & Push-to-Desktop Tests
# ---------------------------------------------------------------------------


def test_companion_server_static_mime_health_and_push(tmp_path: Path) -> None:
    pwa_dir = tmp_path / "pwa"
    (pwa_dir / "icons").mkdir(parents=True)
    (pwa_dir / "index.html").write_text("<!doctype html><title>ScreenQR PWA</title>", encoding="utf-8")
    (pwa_dir / "app.js").write_text("console.log('screenqr');", encoding="utf-8")
    (pwa_dir / "sw.js").write_text("self.addEventListener('fetch', () => {});", encoding="utf-8")
    (pwa_dir / "styles.css").write_text("body { background: #0B0F17; }", encoding="utf-8")
    (pwa_dir / "manifest.json").write_text('{"name":"ScreenQR"}', encoding="utf-8")
    (pwa_dir / "icons" / "icon.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"></svg>', encoding="utf-8")
    secret_outside = tmp_path / "secret.txt"
    secret_outside.write_text("do-not-leak", encoding="utf-8")

    pushed_payloads: list[str] = []

    def _on_push(text: str) -> bool:
        pushed_payloads.append(text)
        return True

    with CompanionServer(pwa_dir=pwa_dir, port=0, host="127.0.0.1", on_push=_on_push) as server:
        assert server.is_running()
        assert server.port > 0
        lan_ip = server.get_lan_ip()
        assert lan_ip and get_lan_ip()
        assert server.get_pairing_url().startswith("http://")
        assert f":{server.port}/" in server.get_pairing_url()

        base = f"http://127.0.0.1:{server.port}"

        expectations = [
            ("/", "text/html"),
            ("/app.js", "application/javascript"),
            ("/sw.js", "application/javascript"),
            ("/styles.css", "text/css"),
            ("/manifest.json", "json"),
            ("/icons/icon.svg", "image/svg+xml"),
        ]
        for route, expected_mime in expectations:
            with urlopen(f"{base}{route}", timeout=5) as resp:
                assert resp.status == 200
                ctype = resp.headers.get("Content-Type", "")
                assert expected_mime in ctype, f"{route}: expected {expected_mime}, got {ctype}"
                assert resp.headers.get("Service-Worker-Allowed") == "/"
                assert len(resp.read()) > 0

        # GET /api/health
        with urlopen(f"{base}/api/health", timeout=5) as resp:
            assert resp.status == 200
            health = json.loads(resp.read().decode("utf-8"))
            assert health["ok"] is True
            assert health["app"] == __app_name__
            assert health["version"] == __version__
            assert health["port"] == server.port
            assert health["pwa_ready"] is True

        # POST /api/push-to-desktop
        push_body = json.dumps({"text": "https://qr.nspk.ru/AD100004?sum=50000"}).encode("utf-8")
        req = Request(
            f"{base}/api/push-to-desktop",
            data=push_body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req, timeout=5) as resp:
            assert resp.status == 200
            push_resp = json.loads(resp.read().decode("utf-8"))
            assert push_resp["ok"] is True
            assert push_resp["copied"] is True
        assert pushed_payloads == ["https://qr.nspk.ru/AD100004?sum=50000"]
        assert server.last_pushed_text == "https://qr.nspk.ru/AD100004?sum=50000"

        # Empty push rejected with 400
        bad_req = Request(
            f"{base}/api/push-to-desktop",
            data=b'{"text": ""}',
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(HTTPError) as exc_info:
            urlopen(bad_req, timeout=5)
        assert exc_info.value.code == 400

        # Path traversal blocked
        with pytest.raises(HTTPError) as trav_exc:
            urlopen(f"{base}/../secret.txt", timeout=5)
        assert trav_exc.value.code in (400, 403, 404)

    assert not server.is_running()


# ---------------------------------------------------------------------------
# Tray Icon, Pairing QR, SettingsHistoryWindow & ScreenQRApp Tests
# ---------------------------------------------------------------------------


def test_tray_icon_generation_all_states_and_sizes() -> None:
    images = {}
    for state in ("idle", "scanning", "paused", "error"):
        img = create_tray_icon_image(size=64, state=state)
        assert isinstance(img, Image.Image)
        assert img.size == (64, 64)
        assert img.mode == "RGBA"
        alpha = np.asarray(img)[:, :, 3]
        assert int(alpha.max()) == 255
        images[state] = np.asarray(img)

    assert not np.array_equal(images["idle"], images["scanning"])
    assert not np.array_equal(images["idle"], images["paused"])
    assert not np.array_equal(images["idle"], images["error"])

    for sz in (32, 128):
        resized = create_tray_icon_image(size=sz, state="idle")
        assert resized.size == (sz, sz)

    ctrl = TrayController(lang="ru", hotkey_scan_label="Ctrl+Shift+Q", hotkey_snip_label="Ctrl+Shift+A")
    assert not ctrl.is_running()
    assert ctrl._build_menu() is not None


def test_pairing_qr_image_is_scannable_roundtrip() -> None:
    url = "http://192.168.1.42:18742/"
    qr_img = render_pairing_qr_image(url, target_size=240)
    assert qr_img.size == (240, 240)
    assert qr_img.mode == "RGB"

    decoder = QRDecoder()
    detections, _ = decoder.decode_image(np.asarray(qr_img, dtype=np.uint8), deep=True)
    assert len(detections) == 1
    assert detections[0].raw_text == url


def test_settings_history_window_tabs_and_history_lifecycle(tmp_path: Path) -> None:
    store = HistoryStore(db_path=tmp_path / "hist.db", max_items=50)
    store.add(parse_payload("https://example.org/one", lang="ru"))
    store.add(parse_payload("WIFI:T:WPA;S:StudioWiFi;P:pass;;", lang="ru"))

    saved_configs: list[AppConfig] = []
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    root.withdraw()
    try:
        cfg = AppConfig(companion_port=0, language="ru")
        win = SettingsHistoryWindow(
            root,
            cfg,
            history_store=store,
            on_config_saved=lambda c: saved_configs.append(c),
        )
        win.show("settings")
        root.update_idletasks()
        assert win.is_open()

        win.select_tab("history")
        root.update_idletasks()

        win.select_tab("mobile")
        root.update_idletasks()
        assert win._companion is not None and win._companion.is_running()
        assert win._current_pairing_url.startswith("http://")

        win._handle_save_settings()
        assert len(saved_configs) == 1

        win.shutdown()
        assert not win.is_open()
        assert not win._companion.is_running()
    finally:
        store.close()
        root.destroy()


def test_screenqr_app_programmatic_self_test(tmp_path: Path) -> None:
    app = ScreenQRApp(config_dir=tmp_path / "cfg")
    report = app.run_self_test()
    assert report["ok"] is True
    assert report["checks"]["decoder_multi_and_inverted"]["ok"] is True
    assert report["checks"]["payload_and_security_shield"]["ok"] is True


# ---------------------------------------------------------------------------
# v1.1.0 Auto-Update CLI, i18n Parity, Tray, Test QR & Settings UI Tests
# ---------------------------------------------------------------------------


def _start_mock_manifest_server(manifest_payload: dict[str, object]) -> tuple[ThreadingHTTPServer, str]:
    body_bytes = json.dumps(manifest_payload).encode("utf-8")

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path.startswith("/version.json"):
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body_bytes)))
                self.end_headers()
                self.wfile.write(body_bytes)
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, _format: str, *_args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{port}/version.json"


def test_cli_check_update_and_apply_update_dry_run_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("SCREENQR_CONFIG_DIR", str(tmp_path / "cfg"))

    dummy_sha = "a" * 64
    manifest = {
        "schema_version": 1,
        "app": "ScreenQR",
        "version": "9.9.0",
        "tag": "v9.9.0",
        "repo": "rozetkaaaa/ScreenQR",
        "published_at": "2026-12-09T02:00:00Z",
        "release_page_url": "https://github.com/rozetkaaaa/ScreenQR/releases/tag/v9.9.0",
        "pwa_url": "https://rozetkaaaa.github.io/ScreenQR/",
        "release_notes": "Mock v9.9.0 OTA release",
        "assets": {
            "windows_exe": {
                "name": "ScreenQR.exe",
                "url": "https://github.com/rozetkaaaa/ScreenQR/releases/download/v9.9.0/ScreenQR.exe",
                "sha256": dummy_sha,
                "size": 1024,
            },
            "macos_zip": {
                "name": "ScreenQR-macos-universal.zip",
                "url": "https://github.com/rozetkaaaa/ScreenQR/releases/download/v9.9.0/ScreenQR-macos-universal.zip",
                "sha256": dummy_sha,
                "size": 1024,
            },
            "linux_tar": {
                "name": "ScreenQR-linux-x64.tar.gz",
                "url": "https://github.com/rozetkaaaa/ScreenQR/releases/download/v9.9.0/ScreenQR-linux-x64.tar.gz",
                "sha256": dummy_sha,
                "size": 1024,
            },
        },
    }

    server, manifest_url = _start_mock_manifest_server(manifest)
    try:
        # 1. --check-update --manifest-url <url> --json
        rc = cli_main(["--check-update", "--manifest-url", manifest_url, "--json"])
        assert rc == 0
        check_data = json.loads(capsys.readouterr().out)
        assert check_data["update_available"] is True
        assert check_data["latest_version"] == "9.9.0"
        assert check_data["current_version"] == __version__
        assert check_data["source"] == "manifest"
        assert check_data["error"] == ""

        # 2. --check-update --json via SCREENQR_UPDATE_MANIFEST_URL env override
        monkeypatch.setenv("SCREENQR_UPDATE_MANIFEST_URL", manifest_url)
        rc_env = cli_main(["--check-update", "--json"])
        assert rc_env == 0
        env_data = json.loads(capsys.readouterr().out)
        assert env_data["update_available"] is True
        assert env_data["tag"] == "v9.9.0"

        # 3. --apply-update --dry-run --json
        rc_apply = cli_main(["--apply-update", "--dry-run", "--manifest-url", manifest_url, "--json"])
        assert rc_apply == 0
        apply_data = json.loads(capsys.readouterr().out)
        assert apply_data["ok"] is True
        assert apply_data["dry_run"] is True
        assert apply_data["action"] == "apply_update_dry_run"
        assert "dry-run" in apply_data["message"].lower()
    finally:
        server.shutdown()
        server.server_close()

    # 4. Already up-to-date manifest
    up_to_date_manifest = dict(manifest, version=__version__, tag=f"v{__version__}")
    srv2, url2 = _start_mock_manifest_server(up_to_date_manifest)
    try:
        monkeypatch.delenv("SCREENQR_UPDATE_MANIFEST_URL", raising=False)
        rc2 = cli_main(["--check-update", "--manifest-url", url2, "--json"])
        assert rc2 == 0
        data2 = json.loads(capsys.readouterr().out)
        assert data2["update_available"] is False
        assert data2["error"] == ""

        rc_apply2 = cli_main(["--apply-update", "--dry-run", "--manifest-url", url2, "--json"])
        assert rc_apply2 == 0
        apply2 = json.loads(capsys.readouterr().out)
        assert apply2["ok"] is True
        assert apply2["action"] == "up_to_date"
    finally:
        srv2.shutdown()
        srv2.server_close()


def test_i18n_v110_update_and_test_qr_parity() -> None:
    ru_keys = set(i18n.TRANSLATIONS["ru"].keys())
    en_keys = set(i18n.TRANSLATIONS["en"].keys())
    assert ru_keys == en_keys

    required_keys = (
        "update.check",
        "update.checking",
        "update.available",
        "update.up_to_date",
        "update.install_now",
        "update.downloading",
        "update.applying",
        "update.failed",
        "update.auto_toggle",
        "update.repo_label",
        "tray.check_updates",
        "tray.update_available",
        "tray.test_qr",
        "test_qr.title",
        "test_qr.hint",
    )
    placeholder_re = re.compile(r"\{([A-Za-z0-9_]+)\}")
    for key in required_keys:
        assert key in ru_keys, f"Missing RU i18n key: {key}"
        assert key in en_keys, f"Missing EN i18n key: {key}"
        ru_val = i18n.TRANSLATIONS["ru"][key]
        en_val = i18n.TRANSLATIONS["en"][key]
        assert ru_val.strip() and en_val.strip()
        assert set(placeholder_re.findall(ru_val)) == set(placeholder_re.findall(en_val))

    assert "1.2.3" in i18n.t("tray.update_available", lang="ru", version="1.2.3")
    assert "1.2.3" in i18n.t("tray.update_available", lang="en", version="1.2.3")
    assert "Ctrl+Shift+Q" in i18n.t(
        "test_qr.hint",
        lang="ru",
        scan_hotkey="Ctrl+Shift+Q",
        hold_hotkey="Ctrl+Alt+Q",
        snip_hotkey="Ctrl+Shift+A",
    )


def test_tray_update_and_test_qr_menu_items() -> None:
    checked: list[bool] = []
    installed: list[str] = []
    shown_test_qr: list[bool] = []

    ctrl = TrayController(
        lang="ru",
        on_check_updates=lambda: checked.append(True),
        on_install_update=lambda info: installed.append(info.latest_version),
        on_show_test_qr=lambda: shown_test_qr.append(True),
    )

    menu_default = ctrl._build_menu()
    texts_default = [str(m.text) for m in menu_default.items if getattr(m, "text", None)]
    assert any("тестовый QR" in txt for txt in texts_default)
    assert any("Проверить обновления" in txt for txt in texts_default)

    # Clicking update item when no update is cached triggers on_check_updates
    ctrl._handle_update_click(None, None)
    assert checked == [True]
    assert installed == []

    # Setting an available update flips menu label to "⬇ Обновить до vX.Y.Z"
    info = UpdateInfo(
        current_version=__version__,
        latest_version="2.4.0",
        update_available=True,
        tag="v2.4.0",
    )
    ctrl.set_update_available(info)
    assert ctrl.available_update == info

    menu_avail = ctrl._build_menu()
    texts_avail = [str(m.text) for m in menu_avail.items if getattr(m, "text", None)]
    assert any("⬇" in txt and "v2.4.0" in txt for txt in texts_avail)

    ctrl._handle_update_click(None, None)
    assert installed == ["2.4.0"]

    # Clearing available update reverts label
    ctrl.set_update_available(None)
    assert ctrl.available_update is None
    texts_cleared = [str(m.text) for m in ctrl._build_menu().items if getattr(m, "text", None)]
    assert any("Проверить обновления" in txt for txt in texts_cleared)


def test_test_qr_images_and_window_render_scannable() -> None:
    std_img, inv_img = render_test_qr_images(target_size=224)
    assert std_img.size == (224, 224)
    assert inv_img.size == (224, 224)

    decoder = QRDecoder()
    std_dets, _ = decoder.decode_image(np.asarray(std_img, dtype=np.uint8), deep=True)
    inv_dets, _ = decoder.decode_image(np.asarray(inv_img, dtype=np.uint8), deep=True)
    assert any(d.raw_text == TEST_QR_URL for d in std_dets)
    assert any(d.raw_text == TEST_QR_WIFI for d in inv_dets)

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    root.withdraw()
    try:
        win = build_test_qr_window(root, AppConfig(language="ru"))
        root.update_idletasks()
        assert win.winfo_exists()
        win.destroy()
    finally:
        root.destroy()


def test_settings_history_window_update_controls_and_global_pwa(tmp_path: Path) -> None:
    store = HistoryStore(db_path=tmp_path / "hist_upd.db", max_items=20)
    saved_configs: list[AppConfig] = []
    test_qr_clicks: list[bool] = []
    apply_calls: list[str] = []

    mock_update = UpdateInfo(
        current_version=__version__,
        latest_version="2.0.0",
        update_available=True,
        tag="v2.0.0",
        release_notes="New OTA release",
    )

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    root.withdraw()
    try:
        cfg = AppConfig(companion_port=0, language="ru", auto_update_enabled=True)
        win = SettingsHistoryWindow(
            root,
            cfg,
            history_store=store,
            on_config_saved=lambda c: saved_configs.append(c),
            on_check_updates=lambda: mock_update,
            on_apply_update=lambda info: (
                apply_calls.append(info.latest_version)
                or ActionOutcome(ok=True, action="apply_update_dry_run", message="Scheduled")
            ),
            on_show_test_qr=lambda: test_qr_clicks.append(True),
        )
        win.show("settings")
        root.update_idletasks()

        assert win._lbl_update_version is not None
        assert f"v{__version__}" in str(win._lbl_update_version.cget("text"))
        assert win._lbl_update_repo is not None
        assert cfg.update_repo in str(win._lbl_update_repo.cget("text"))
        assert win._var_auto_update is not None and win._var_auto_update.get() is True

        # Toggle auto_update_enabled off and save
        win._var_auto_update.set(False)
        win._handle_save_settings()
        assert len(saved_configs) == 1
        assert saved_configs[0].auto_update_enabled is False

        # Set update available -> Install button appears and status line updates
        win.set_update_info(mock_update)
        root.update_idletasks()
        assert win._btn_install_update is not None
        assert bool(win._btn_install_update.winfo_ismapped()) is True
        assert win._lbl_update_status is not None
        assert "2.0.0" in str(win._lbl_update_status.cget("text"))

        # Up-to-date clears/hides Install button
        win.set_update_info(
            UpdateInfo(
                current_version=__version__,
                latest_version=__version__,
                update_available=False,
                tag=f"v{__version__}",
            )
        )
        root.update_idletasks()
        assert bool(win._btn_install_update.winfo_ismapped()) is False

        # Test QR button delegates cleanly
        win._handle_show_test_qr()
        assert test_qr_clicks == [True]

        # Mobile tab exposes BOTH LAN URL and Global HTTPS PWA URL with toggle
        win.select_tab("mobile")
        root.update_idletasks()
        assert win._lbl_global_url is not None
        assert str(win._lbl_global_url.cget("text")) == __default_pwa_url__
        assert win._current_pairing_url.startswith("http://")

        win.set_mobile_qr_mode("global")
        root.update_idletasks()
        assert win._current_pairing_url == __default_pwa_url__

        win.shutdown()
    finally:
        store.close()
        root.destroy()
