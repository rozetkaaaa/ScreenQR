"""Main ScreenQR desktop application controller (`ScreenQRApp`).

Orchestrates:
- Per-monitor DPI awareness and multi-monitor screen capture
- Ultra-fast multi-stage QR decoding + semantic payload classification & security shield
- Zero-focus-steal `LaserOverlay`, dark-glass `ActionHUD`, and `RegionSnipOverlay`
- Global hotkeys + Hold-to-Scan live radar (`HotkeyManager`)
- System tray icon (`TrayController`), tabbed Settings/History/Mobile UI (`SettingsHistoryWindow`)
- Single-instance lock + authenticated localhost IPC wakeup (`SingleInstanceGuard`)
- Local LAN PWA `CompanionServer` (phone-to-desktop push & QR pairing)
- Headless file scanning, latency benchmarking, and offline self-testing
"""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import queue
import signal
import sys
import threading
import time
import tkinter as tk
from typing import Any, Callable

import numpy as np
from PIL import Image
import qrcode

from screenqr import __app_name__, __version__
from screenqr.companion.server import CompanionServer
from screenqr.contracts import (
    ActionOutcome,
    AppConfig,
    AutostartStatus,
    BoundingBox,
    HistoryEntry,
    ParsedPayload,
    Point,
    ScanResult,
    UpdateInfo,
)
from screenqr.core.actions import (
    copy_to_clipboard,
    execute_primary_action,
    open_url_safely,
    play_scan_chime,
)
from screenqr.core.config import get_config_dir, load_config, save_config
from screenqr.core.decoder import QRDecoder
from screenqr.core.history import HistoryStore
from screenqr.core.i18n import t
from screenqr.core.instance import SingleInstanceGuard
from screenqr.core.payload import parse_payload
from screenqr.platform.autostart import (
    disable_autostart,
    enable_autostart,
    get_autostart_status,
)
from screenqr.platform.capture import ScreenCapturer
from screenqr.platform.dpi import enable_dpi_awareness, get_cursor_position
from screenqr.platform.hotkeys import HotkeyManager
from screenqr.ui.hud import ActionHUD
from screenqr.ui.overlay import LaserOverlay
from screenqr.ui.settings_ui import SettingsHistoryWindow, build_test_qr_window
from screenqr.ui.snip import RegionSnipOverlay
from screenqr.ui.tray import TrayController, create_tray_icon_image

logger = logging.getLogger(__name__)


def _format_hotkey_label(spec: str) -> str:
    parts = [p.strip() for p in (spec or "").split("+") if p.strip()]
    if not parts:
        return ""
    pretty: list[str] = []
    for part in parts:
        low = part.lower()
        if low in ("ctrl", "control"):
            pretty.append("Ctrl")
        elif low in ("cmd", "command", "super", "win"):
            pretty.append("Cmd")
        elif low in ("alt", "option"):
            pretty.append("Alt")
        elif low == "shift":
            pretty.append("Shift")
        else:
            pretty.append(part.upper() if len(part) <= 3 else part.capitalize())
    return "+".join(pretty)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ScreenQRApp:
    """High-level coordinator for headless CLI commands and interactive tray daemon."""

    def __init__(
        self,
        config: AppConfig | None = None,
        config_dir: Path | None = None,
        *,
        pwa_dir: Path | str | None = None,
    ) -> None:
        self._config_dir = Path(config_dir).expanduser() if config_dir is not None else None
        self.config: AppConfig = config if config is not None else load_config(self._config_dir)
        if config is None:
            env_manifest = os.environ.get("SCREENQR_UPDATE_MANIFEST_URL", "").strip()
            if env_manifest:
                self.config.update_manifest_url = env_manifest
        self._pwa_dir = pwa_dir

        self._capturer = ScreenCapturer()
        self._decoder = QRDecoder()
        self._history: HistoryStore | None = None
        self._updater: Any = None
        self._latest_update_info: UpdateInfo | None = None
        self._notified_update_tag: str = ""

        # Interactive daemon state (created lazily in run_tray)
        self._root: tk.Tk | None = None
        self._ui_queue: queue.Queue[Callable[[], None]] = queue.Queue()
        self._running = False
        self._paused = False
        self._scan_busy = threading.Lock()
        self._hold_active = False
        self._hold_locked = False
        self._last_result: ScanResult | None = None

        self._guard: SingleInstanceGuard | None = None
        self._overlay: LaserOverlay | None = None
        self._hud: ActionHUD | None = None
        self._snip: RegionSnipOverlay | None = None
        self._settings_win: SettingsHistoryWindow | None = None
        self._test_qr_win: tk.Toplevel | None = None
        self._tray: TrayController | None = None
        self._hotkeys: HotkeyManager | None = None
        self._companion: CompanionServer | None = None

    def _get_history(self) -> HistoryStore:
        if self._history is None:
            db_path = (
                (self._config_dir / "history.db")
                if self._config_dir is not None
                else None
            )
            self._history = HistoryStore(
                db_path=db_path,
                max_items=self.config.max_history_items,
            )
        return self._history

    def _get_updater(self) -> Any:
        if self._updater is None:
            from screenqr.core.updater import AutoUpdater

            self._updater = AutoUpdater(self.config, current_version=__version__)
        return self._updater

    # ------------------------------------------------------------------
    # Auto-Update & Interactive Test QR
    # ------------------------------------------------------------------

    def check_for_update(self, *, timeout_sec: float = 10.0) -> UpdateInfo:
        """Check the configured update manifest / GitHub Releases for a newer version."""
        updater = self._get_updater()
        info: UpdateInfo = updater.check_for_update(timeout_sec=timeout_sec)
        self._latest_update_info = info
        if self._tray is not None:
            self._tray.set_update_available(info if info.update_available else None)
        if self._settings_win is not None:
            self.post_ui(
                lambda res=info: self._settings_win.set_update_info(res)
                if self._settings_win is not None
                else None
            )
        return info

    def apply_update(
        self,
        info: UpdateInfo | None = None,
        *,
        dry_run: bool = False,
        relaunch: bool = True,
        on_progress: Callable[[int, int], None] | None = None,
    ) -> ActionOutcome:
        """Download, verify SHA-256, and apply an available update (or preview if dry_run=True)."""
        updater = self._get_updater()
        target_info = info if info is not None else self.check_for_update()
        if target_info.error:
            return ActionOutcome(ok=False, action="apply_update", message=target_info.error)
        if not target_info.update_available:
            clean_ver = (target_info.current_version or __version__).lstrip("vV")
            return ActionOutcome(
                ok=True,
                action="up_to_date",
                message=f"{t('update.up_to_date', lang=self.config.language)} (v{clean_ver})",
            )

        downloaded_path: Path | None = None
        if (
            not dry_run
            and target_info.download_url
            and on_progress is not None
            and getattr(updater, "current_executable", None) is not None
        ):
            downloaded_path = updater.download_and_verify(
                target_info,
                on_progress=on_progress,
            )

        outcome: ActionOutcome = updater.apply_update(
            target_info,
            downloaded_path=downloaded_path,
            dry_run=dry_run,
            relaunch=relaunch,
        )

        if (
            outcome.ok
            and not dry_run
            and self._running
            and outcome.action in ("apply_update_scheduled", "apply_update_ready_restart")
        ):
            self.post_ui(self.shutdown)

        return outcome

    def show_test_qr_window(self, *, standalone: bool = False) -> tk.Toplevel | None:
        """Open a dark-glass window with 2 scannable test QRs (normal URL + inverted Wi-Fi)."""
        if standalone or self._root is None:
            enable_dpi_awareness()
            win = build_test_qr_window(None, self.config)
            try:
                win.lift()
                win.focus_force()
            except tk.TclError:
                pass
            win.mainloop()
            return None

        if self._test_qr_win is not None:
            try:
                if self._test_qr_win.winfo_exists():
                    self._test_qr_win.deiconify()
                    self._test_qr_win.lift()
                    self._test_qr_win.focus_force()
                    return self._test_qr_win
            except tk.TclError:
                pass
            self._test_qr_win = None

        win = build_test_qr_window(self._root, self.config)
        self._test_qr_win = win  # type: ignore[assignment]
        try:
            win.lift()
            win.focus_force()
        except tk.TclError:
            pass
        return self._test_qr_win

    def _start_update_loop(self) -> None:
        if not self.config.auto_update_enabled:
            return
        try:
            updater = self._get_updater()
            updater.start_background_loop(
                self._on_background_update_found,
                initial_delay_sec=15.0,
            )
        except Exception:
            logger.debug("Background auto-update loop unavailable", exc_info=True)

    def _stop_update_loop(self) -> None:
        if self._updater is not None:
            try:
                self._updater.stop_background_loop()
            except Exception:
                logger.debug("Failed to stop background auto-update loop", exc_info=True)

    def _on_background_update_found(self, info: UpdateInfo) -> None:
        if not info.update_available:
            return
        self._latest_update_info = info

        def _apply_ui() -> None:
            if self._tray is not None:
                self._tray.set_update_available(info)
            if self._settings_win is not None:
                self._settings_win.set_update_info(info)
            tag = info.tag or info.latest_version
            if self._tray is not None and tag and tag != self._notified_update_tag:
                self._notified_update_tag = tag
                clean_ver = (info.latest_version or "").lstrip("vV")
                self._tray.notify(
                    __app_name__,
                    t("update.available", lang=self.config.language, version=clean_ver),
                )

        self.post_ui(_apply_ui)

    def _trigger_check_updates_from_tray(self) -> None:
        def _worker() -> None:
            try:
                info = self.check_for_update()
            except Exception as exc:
                if self._tray is not None:
                    self._tray.notify(
                        __app_name__,
                        t("update.failed", lang=self.config.language, error=str(exc)),
                    )
                return

            if self._tray is None:
                return
            if info.error:
                self._tray.notify(
                    __app_name__,
                    t("update.failed", lang=self.config.language, error=info.error),
                )
            elif info.update_available:
                clean_ver = (info.latest_version or "").lstrip("vV")
                self._tray.notify(
                    __app_name__,
                    t("update.available", lang=self.config.language, version=clean_ver),
                )
            else:
                clean_ver = (info.current_version or __version__).lstrip("vV")
                self._tray.notify(
                    __app_name__,
                    f"{t('update.up_to_date', lang=self.config.language)} (v{clean_ver})",
                )

        threading.Thread(target=_worker, name="ScreenQR-TrayUpdateCheck", daemon=True).start()

    def _trigger_install_update_from_tray(self, info: UpdateInfo) -> None:
        if self._tray is not None:
            self._tray.notify(
                __app_name__,
                t("update.downloading", lang=self.config.language),
            )

        def _worker() -> None:
            try:
                outcome = self.apply_update(info, dry_run=False)
            except Exception as exc:
                outcome = ActionOutcome(ok=False, action="apply_update", message=str(exc))

            if self._tray is not None:
                if outcome.ok:
                    self._tray.notify(
                        __app_name__,
                        outcome.message or t("update.applying", lang=self.config.language),
                    )
                else:
                    self._tray.notify(
                        __app_name__,
                        t("update.failed", lang=self.config.language, error=outcome.message),
                    )

        threading.Thread(target=_worker, name="ScreenQR-TrayUpdateApply", daemon=True).start()

    # ------------------------------------------------------------------
    # Headless & programmatic operations (no Tk loop required)
    # ------------------------------------------------------------------

    def scan_once(
        self,
        *,
        region: BoundingBox | None = None,
        deep: bool = False,
        cursor_pos: Point | None = None,
    ) -> ScanResult:
        """Capture the full virtual desktop (or a region) and decode all QR codes."""
        enable_dpi_awareness()
        t0 = time.perf_counter()
        cursor = cursor_pos if cursor_pos is not None else get_cursor_position()

        if region is not None:
            frame = self._capturer.capture_region(region)
        else:
            frame = self._capturer.capture_full_screen()

        detections, decode_ms = self._decoder.decode_frame(
            frame,
            cursor_pos=cursor,
            deep=deep,
        )
        payloads = [
            parse_payload(det.raw_text, lang=self.config.language)
            for det in detections
        ]
        total_ms = (time.perf_counter() - t0) * 1000.0

        return ScanResult(
            detections=detections,
            payloads=payloads,
            capture_ms=frame.capture_ms,
            decode_ms=decode_ms,
            total_ms=total_ms,
            frame_width=frame.width,
            frame_height=frame.height,
            backend=frame.backend,
            timestamp_iso=_now_iso(),
        )

    def scan_image_file(self, image_path: str | Path, *, deep: bool = True) -> ScanResult:
        """Decode all QR codes from an image file on disk without opening any UI."""
        path = Path(image_path).expanduser()
        if not path.is_file():
            raise FileNotFoundError(
                t("error.file_not_found", lang=self.config.language, path=str(path))
            )

        t0 = time.perf_counter()
        with Image.open(path) as img:
            width, height = img.size

        detections, decode_ms = self._decoder.decode_file(path, deep=deep)
        payloads = [
            parse_payload(det.raw_text, lang=self.config.language)
            for det in detections
        ]
        total_ms = (time.perf_counter() - t0) * 1000.0

        return ScanResult(
            detections=detections,
            payloads=payloads,
            capture_ms=0.0,
            decode_ms=decode_ms,
            total_ms=total_ms,
            frame_width=width,
            frame_height=height,
            backend="file",
            timestamp_iso=_now_iso(),
        )

    def run_benchmark(self, iterations: int = 5) -> dict[str, Any]:
        """Measure real screen capture + decode latency and synthetic 1080p QR decode speed."""
        enable_dpi_awareness()
        count = max(1, int(iterations))

        capture_times: list[float] = []
        decode_times: list[float] = []
        total_times: list[float] = []
        frame_size = [0, 0]
        backend = self._capturer.active_backend_name()
        last_found = 0

        for _ in range(count):
            res = self.scan_once(deep=False)
            capture_times.append(res.capture_ms)
            decode_times.append(res.decode_ms)
            total_times.append(res.total_ms)
            frame_size = [res.frame_width, res.frame_height]
            backend = res.backend
            last_found = len(res.detections)

        # Synthetic 1080p QR decode benchmark so decode throughput is always verified
        canvas = np.full((1080, 1920, 3), 245, dtype=np.uint8)
        qr_img = qrcode.make("https://example.org/screenqr-benchmark").convert("RGB")
        qr_arr = np.asarray(qr_img.resize((220, 220), Image.Resampling.NEAREST), dtype=np.uint8)
        canvas[430:650, 850:1070] = qr_arr

        synth_times: list[float] = []
        synth_decoded = False
        for _ in range(max(3, count)):
            dets, d_ms = self._decoder.decode_image(canvas, deep=False)
            synth_times.append(d_ms)
            if dets and dets[0].raw_text == "https://example.org/screenqr-benchmark":
                synth_decoded = True

        return {
            "ok": synth_decoded,
            "version": __version__,
            "iterations": count,
            "backend": backend,
            "frame_size": frame_size,
            "live_detections": last_found,
            "capture_ms_avg": round(sum(capture_times) / len(capture_times), 2),
            "capture_ms_min": round(min(capture_times), 2),
            "decode_ms_avg": round(sum(decode_times) / len(decode_times), 2),
            "total_ms_avg": round(sum(total_times) / len(total_times), 2),
            "synthetic_1080p_qr_decode_ms_avg": round(sum(synth_times) / len(synth_times), 2),
            "synthetic_1080p_qr_decode_ms_min": round(min(synth_times), 2),
            "synthetic_qr_decoded": synth_decoded,
        }

    def run_self_test(self) -> dict[str, Any]:
        """Run an end-to-end offline diagnostic across decoder, payload shield, capture, tray, and autostart."""
        t0 = time.perf_counter()
        checks: dict[str, dict[str, Any]] = {}

        # 1. Synthetic standard + dark-mode inverted QR decode
        try:
            url_text = "https://example.org/screenqr-self-test"
            wifi_text = "WIFI:T:WPA;S:ScreenQR_Lab;P:UltraFast2026;;"

            canvas = np.full((720, 1280, 3), 240, dtype=np.uint8)
            qr1 = np.asarray(
                qrcode.make(url_text).convert("RGB").resize((200, 200), Image.Resampling.NEAREST),
                dtype=np.uint8,
            )
            qr2 = 255 - np.asarray(
                qrcode.make(wifi_text).convert("RGB").resize((200, 200), Image.Resampling.NEAREST),
                dtype=np.uint8,
            )
            canvas[120:320, 160:360] = qr1
            canvas[360:560, 760:960] = qr2

            dets, decode_ms = self._decoder.decode_image(canvas, deep=True)
            decoded_texts = {d.raw_text for d in dets}
            ok = url_text in decoded_texts and wifi_text in decoded_texts
            checks["decoder_multi_and_inverted"] = {
                "ok": ok,
                "found": len(dets),
                "decode_ms": round(decode_ms, 2),
            }
        except Exception as exc:
            checks["decoder_multi_and_inverted"] = {"ok": False, "error": str(exc)}

        # 2. Payload intelligence & security shield
        try:
            p_url = parse_payload("https://example.org/test", lang="ru")
            p_sbp = parse_payload("https://qr.nspk.ru/AD100004?sum=150000", lang="ru")
            p_wifi = parse_payload("WIFI:T:WPA;S:Office;P:Pass123;;", lang="ru")
            p_otp = parse_payload("otpauth://totp/GitHub:dev?secret=JBSWY3DPEHPK3PXP", lang="ru")
            p_danger = parse_payload("javascript:alert(1)", lang="ru")

            ok = (
                p_url.kind == "url"
                and p_url.risk_level == "safe"
                and p_sbp.kind == "sbp"
                and p_wifi.kind == "wifi"
                and p_otp.kind == "otp"
                and p_otp.is_sensitive
                and p_danger.risk_level == "danger"
            )
            checks["payload_and_security_shield"] = {
                "ok": ok,
                "kinds": [p_url.kind, p_sbp.kind, p_wifi.kind, p_otp.kind],
                "danger_risk": p_danger.risk_level,
            }
        except Exception as exc:
            checks["payload_and_security_shield"] = {"ok": False, "error": str(exc)}

        # 3. Screen capture permissions & backend availability
        try:
            perm_ok, perm_msg = self._capturer.check_permissions()
            backend = self._capturer.active_backend_name()
            checks["capture_backend"] = {
                "ok": bool(backend),
                "backend": backend,
                "permission_ok": perm_ok,
                "permission_message": perm_msg,
            }
        except Exception as exc:
            checks["capture_backend"] = {"ok": False, "error": str(exc)}

        # 4. Autostart probe (read-only)
        try:
            status = get_autostart_status()
            checks["autostart_probe"] = {
                "ok": isinstance(status, AutostartStatus),
                "platform": status.platform,
                "supported": status.supported,
                "enabled": status.enabled,
                "mechanism": status.mechanism,
            }
        except Exception as exc:
            checks["autostart_probe"] = {"ok": False, "error": str(exc)}

        # 5. Tray icon rendering & companion LAN IP
        try:
            icon = create_tray_icon_image(size=64, state="idle")
            srv = CompanionServer(pwa_dir=self._pwa_dir, port=self.config.companion_port)
            lan_ip = srv.get_lan_ip()
            checks["tray_and_companion"] = {
                "ok": icon.size == (64, 64) and icon.mode == "RGBA" and bool(lan_ip),
                "icon_size": list(icon.size),
                "lan_ip": lan_ip,
                "pwa_dir_exists": srv.pwa_dir.is_dir(),
            }
        except Exception as exc:
            checks["tray_and_companion"] = {"ok": False, "error": str(exc)}

        # 6. Config dir & i18n sanity
        try:
            cfg_dir = get_config_dir(create=False)
            ru_name = t("app.name", lang="ru")
            en_name = t("app.name", lang="en")
            checks["config_and_i18n"] = {
                "ok": bool(cfg_dir) and ru_name == __app_name__ and en_name == __app_name__,
                "config_dir": str(cfg_dir),
            }
        except Exception as exc:
            checks["config_and_i18n"] = {"ok": False, "error": str(exc)}

        all_ok = all(bool(item.get("ok")) for item in checks.values())
        return {
            "ok": all_ok,
            "app": __app_name__,
            "version": __version__,
            "total_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "checks": checks,
        }

    # ------------------------------------------------------------------
    # Interactive Tray Daemon Mode
    # ------------------------------------------------------------------

    def post_ui(self, fn: Callable[[], None]) -> None:
        """Schedule a callable to run safely on the Tkinter main thread."""
        self._ui_queue.put(fn)

    def run_tray(self, *, initial_action: str | None = None) -> int:
        """Run ScreenQR in background tray mode with global hotkeys and overlays."""
        enable_dpi_awareness()

        guard = SingleInstanceGuard(app_id="ScreenQR", state_dir=self._config_dir)
        if not guard.acquire():
            wakeup_cmd = (initial_action or "SCAN").strip().upper()
            woke = guard.signal_existing(wakeup_cmd)
            if woke:
                logger.info("Signaled running ScreenQR instance with %s", wakeup_cmd)
            else:
                logger.warning("Another ScreenQR instance is running but IPC signal failed")
            return 0

        self._guard = guard
        guard.start_ipc_listener(self._handle_ipc_command)

        root = tk.Tk()
        root.withdraw()
        self._root = root
        self._running = True

        # Initialize UI overlays & windows on the Tk main thread
        self._overlay = LaserOverlay(root, lang=self.config.language)
        self._hud = ActionHUD(
            root,
            self.config,
            on_primary=self._on_hud_primary,
            on_copy=self._on_hud_copy,
            on_rescan_snip=self.trigger_snip,
            on_open_history=lambda: self.open_settings("history"),
            on_select_index=self._on_hud_select_index,
        )
        self._snip = RegionSnipOverlay(root, lang=self.config.language)
        self._companion = CompanionServer(
            pwa_dir=self._pwa_dir,
            port=self.config.companion_port,
            on_push=self._handle_phone_push,
        )
        self._settings_win = SettingsHistoryWindow(
            root,
            self.config,
            history_store=self._get_history(),
            companion_server=self._companion,
            on_config_saved=self._apply_new_config,
            on_autostart_changed=self._toggle_autostart,
            on_copy_text=self._copy_text_action,
            on_open_entry=self._open_history_entry,
            on_check_updates=self.check_for_update,
            on_apply_update=lambda info: self.apply_update(info, dry_run=False),
            on_show_test_qr=self.show_test_qr_window,
        )

        # Start system tray icon in background daemon thread
        self._tray = TrayController(
            lang=self.config.language,
            on_scan_now=lambda: self.post_ui(self.trigger_scan),
            on_snip=lambda: self.post_ui(self.trigger_snip),
            on_open_settings=lambda: self.post_ui(lambda: self.open_settings("settings")),
            on_pair_phone=lambda: self.post_ui(lambda: self.open_settings("mobile")),
            on_toggle_autostart=lambda enabled: self.post_ui(lambda: self._toggle_autostart(enabled)),
            on_toggle_pause=lambda paused: self.post_ui(lambda: self._set_paused(paused)),
            on_exit=lambda: self.post_ui(self.shutdown),
            on_check_updates=lambda: self.post_ui(self._trigger_check_updates_from_tray),
            on_show_test_qr=lambda: self.post_ui(self.show_test_qr_window),
            on_install_update=lambda info: self.post_ui(lambda i=info: self._trigger_install_update_from_tray(i)),
            get_autostart_enabled=self._is_autostart_enabled,
            get_paused=lambda: self._paused,
            hotkey_scan_label=_format_hotkey_label(self.config.hotkey_scan),
            hotkey_snip_label=_format_hotkey_label(self.config.hotkey_snip),
        )
        self._tray.start()

        # Start global hotkeys + Hold-to-Scan live radar
        self._hotkeys = HotkeyManager(
            hotkey_scan=self.config.hotkey_scan,
            hotkey_hold=self.config.hotkey_hold,
            hotkey_snip=self.config.hotkey_snip,
            on_scan=lambda: self.post_ui(self.trigger_scan),
            on_hold_start=lambda: self.post_ui(self._on_hold_start),
            on_hold_tick=self._on_hold_tick_worker,
            on_hold_end=lambda: self.post_ui(self._on_hold_end),
            on_snip=lambda: self.post_ui(self.trigger_snip),
            hold_enabled=self.config.hold_scan_enabled,
            hold_poll_hz=self.config.hold_poll_hz,
        )
        self._hotkeys.start()

        # Start background auto-update check loop (15s initial delay, periodic check)
        self._start_update_loop()

        # Graceful Ctrl+C termination
        def _sigint_handler(_signum: int, _frame: Any) -> None:
            self.post_ui(self.shutdown)

        for sig_name in ("SIGINT", "SIGTERM"):
            sig_val = getattr(signal, sig_name, None)
            if sig_val is not None:
                try:
                    signal.signal(sig_val, _sigint_handler)
                except (ValueError, OSError):
                    pass

        if initial_action:
            cmd = initial_action.strip().upper()
            if cmd == "SCAN":
                root.after(120, self.trigger_scan)
            elif cmd == "SNIP":
                root.after(120, self.trigger_snip)
            elif cmd == "SETTINGS":
                root.after(120, lambda: self.open_settings("settings"))
            elif cmd == "HISTORY":
                root.after(120, lambda: self.open_settings("history"))
            elif cmd in ("MOBILE", "PAIR"):
                root.after(120, lambda: self.open_settings("mobile"))
            elif cmd == "TEST_QR":
                root.after(120, self.show_test_qr_window)

        root.after(20, self._drain_ui_queue)
        try:
            root.mainloop()
        except KeyboardInterrupt:
            pass
        finally:
            self.shutdown()
        return 0

    def _drain_ui_queue(self) -> None:
        if not self._running or self._root is None:
            return
        for _ in range(32):
            try:
                fn = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:
                logger.exception("Unhandled UI callback error")
        if self._running and self._root is not None:
            try:
                self._root.after(20, self._drain_ui_queue)
            except tk.TclError:
                pass

    def _handle_ipc_command(self, command: str) -> None:
        cmd = (command or "").strip().upper()
        if cmd == "SCAN":
            self.post_ui(self.trigger_scan)
        elif cmd == "SNIP":
            self.post_ui(self.trigger_snip)
        elif cmd == "SETTINGS":
            self.post_ui(lambda: self.open_settings("settings"))
        elif cmd == "HISTORY":
            self.post_ui(lambda: self.open_settings("history"))
        elif cmd in ("MOBILE", "PAIR"):
            self.post_ui(lambda: self.open_settings("mobile"))
        elif cmd == "TEST_QR":
            self.post_ui(self.show_test_qr_window)
        elif cmd in ("EXIT", "QUIT"):
            self.post_ui(self.shutdown)

    def trigger_scan(self, *, region: BoundingBox | None = None, deep: bool = False) -> None:
        """Initiate an asynchronous full-screen or region QR scan from the UI thread."""
        if not self._scan_busy.acquire(blocking=False):
            return

        if self._tray is not None:
            self._tray.set_state("scanning")

        # Hide previous overlays before capture so they never obstruct QRs
        if self._overlay is not None:
            self._overlay.hide()
        if self._hud is not None:
            self._hud.hide()

        cursor_pos = get_cursor_position()

        def _worker() -> None:
            try:
                result = self.scan_once(region=region, deep=deep, cursor_pos=cursor_pos)
                self.post_ui(lambda: self._present_scan_result(result, cursor_pos))
            except Exception as exc:
                logger.exception("Screen scan failed")
                self.post_ui(lambda e=exc: self._present_scan_error(str(e)))
            finally:
                self._scan_busy.release()
                if self._tray is not None:
                    self._tray.set_state("paused" if self._paused else "idle")

        threading.Thread(target=_worker, name="ScreenQR-ScanWorker", daemon=True).start()

    def trigger_snip(self) -> None:
        """Freeze the desktop and launch the RegionSnipOverlay for precision QR selection."""
        if self._snip is None:
            return
        if self._overlay is not None:
            self._overlay.hide()
        if self._hud is not None:
            self._hud.hide()

        try:
            frame = self._capturer.capture_full_screen()
        except Exception as exc:
            logger.exception("Snip pre-capture failed")
            self._present_scan_error(str(exc))
            return

        def _on_selected(bbox: BoundingBox) -> None:
            self.trigger_scan(region=bbox, deep=True)

        self._snip.start_snip(frame, on_selected=_on_selected, on_cancel=None)

    def _on_hold_start(self) -> None:
        if self._paused:
            return
        self._hold_active = True
        self._hold_locked = False
        if self._tray is not None:
            self._tray.set_state("scanning")
        if self._overlay is not None:
            self._overlay.show_radar_pulse(get_cursor_position(), active=True)

    def _on_hold_tick_worker(self) -> None:
        """Runs on Hold-to-Scan radar thread at `hold_poll_hz`; locks on first QR found."""
        if self._paused or not self._hold_active or self._hold_locked:
            return
        cursor = get_cursor_position()
        self.post_ui(
            lambda pt=cursor: self._overlay.show_radar_pulse(pt, active=True)
            if (self._overlay is not None and self._hold_active and not self._hold_locked)
            else None
        )
        if not self._scan_busy.acquire(blocking=False):
            return
        try:
            result = self.scan_once(deep=False, cursor_pos=cursor)
            if result.detections:
                self._hold_locked = True
                self._hold_active = False
                self.post_ui(lambda r=result, pt=cursor: self._finish_hold_lock(r, pt))
        except Exception:
            logger.debug("Hold-to-Scan tick error", exc_info=True)
        finally:
            self._scan_busy.release()

    def _finish_hold_lock(self, result: ScanResult, cursor_pos: Point) -> None:
        if self._overlay is not None:
            self._overlay.show_radar_pulse(cursor_pos, active=False)
        if self._tray is not None:
            self._tray.set_state("paused" if self._paused else "idle")
        self._present_scan_result(result, cursor_pos)

    def _on_hold_end(self) -> None:
        self._hold_active = False
        if self._overlay is not None:
            self._overlay.show_radar_pulse(get_cursor_position(), active=False)
        if self._tray is not None:
            self._tray.set_state("paused" if self._paused else "idle")

    def _present_scan_result(self, result: ScanResult, cursor_pos: Point) -> None:
        self._last_result = result
        if not result.detections or not result.payloads:
            if self.config.play_sound:
                play_scan_chime("empty")
            if self._hud is not None:
                self._hud.show_empty_toast(cursor_pos, result.total_ms)
            return

        primary = result.payloads[0]

        if self.config.show_laser_overlay and self._overlay is not None:
            self._overlay.flash_detections(result.detections, duration_ms=1100, selected_index=0)

        if self.config.play_sound:
            play_scan_chime("found")

        auto_copied = False
        if self.config.auto_copy:
            outcome = copy_to_clipboard(primary.raw)
            auto_copied = bool(outcome.copied or outcome.ok)

        if self.config.save_history:
            try:
                store = self._get_history()
                for payload in result.payloads:
                    store.add(
                        payload,
                        save_sensitive=self.config.save_sensitive_history,
                        timestamp_iso=result.timestamp_iso,
                    )
                if self._settings_win is not None and self._settings_win.is_open():
                    self._settings_win.refresh_history()
            except Exception:
                logger.warning("Failed to record scan in history", exc_info=True)

        if self._hud is not None:
            self._hud.show_result(result, cursor_pos, auto_copied=auto_copied)

        if (
            self.config.auto_open_safe_urls
            and primary.kind == "url"
            and primary.risk_level == "safe"
        ):
            open_url_safely(primary.raw, allow_unsafe=False)

    def _present_scan_error(self, error_msg: str) -> None:
        if self.config.play_sound:
            play_scan_chime("error")
        if self._tray is not None:
            self._tray.notify(
                __app_name__,
                t("error.capture_failed", lang=self.config.language, error=error_msg),
            )

    def _on_hud_primary(self, payload: ParsedPayload) -> ActionOutcome:
        return execute_primary_action(payload, lang=self.config.language)

    def _on_hud_copy(self, text: str) -> ActionOutcome:
        return copy_to_clipboard(text)

    def _on_hud_select_index(self, index: int) -> None:
        if (
            self.config.show_laser_overlay
            and self._overlay is not None
            and self._last_result is not None
            and self._last_result.detections
        ):
            self._overlay.flash_detections(
                self._last_result.detections,
                duration_ms=900,
                selected_index=index,
            )

    def _copy_text_action(self, text: str) -> ActionOutcome:
        return copy_to_clipboard(text)

    def _open_history_entry(self, entry: HistoryEntry) -> ActionOutcome:
        payload = parse_payload(entry.raw_text, lang=self.config.language)
        return execute_primary_action(payload, lang=self.config.language)

    def _handle_phone_push(self, text: str) -> ActionOutcome:
        outcome = copy_to_clipboard(text)
        payload = parse_payload(text, lang=self.config.language)
        if self.config.save_history:
            try:
                self._get_history().add(
                    payload,
                    save_sensitive=self.config.save_sensitive_history,
                )
            except Exception:
                pass
        if self.config.play_sound:
            play_scan_chime("found")
        if self._tray is not None:
            self._tray.notify(
                __app_name__,
                t("mobile.push_received", lang=self.config.language),
            )
        self.post_ui(
            lambda: self._settings_win.refresh_history()
            if (self._settings_win is not None and self._settings_win.is_open())
            else None
        )
        return outcome

    def open_settings(self, tab: str = "settings") -> None:
        if self._settings_win is not None:
            self._settings_win.show(tab=tab)

    def _apply_new_config(self, new_cfg: AppConfig) -> None:
        old_cfg = self.config
        self.config = new_cfg
        save_config(new_cfg, config_dir=self._config_dir)

        update_cfg_changed = (
            old_cfg.auto_update_enabled != new_cfg.auto_update_enabled
            or old_cfg.update_repo != new_cfg.update_repo
            or old_cfg.update_manifest_url != new_cfg.update_manifest_url
            or old_cfg.update_check_interval_hours != new_cfg.update_check_interval_hours
            or old_cfg.update_channel != new_cfg.update_channel
        )
        if update_cfg_changed:
            self._stop_update_loop()
            self._updater = None
            if self._running and new_cfg.auto_update_enabled:
                self._start_update_loop()

        if self._overlay is not None:
            self._overlay.set_language(new_cfg.language)
        if self._snip is not None:
            self._snip.set_language(new_cfg.language)
        if self._hud is not None:
            self._hud.update_config(new_cfg)
        if self._hotkeys is not None:
            try:
                self._hotkeys.update_hotkeys(
                    hotkey_scan=new_cfg.hotkey_scan,
                    hotkey_hold=new_cfg.hotkey_hold,
                    hotkey_snip=new_cfg.hotkey_snip,
                    hold_enabled=new_cfg.hold_scan_enabled,
                    hold_poll_hz=new_cfg.hold_poll_hz,
                )
            except Exception:
                logger.warning("Failed to apply updated hotkeys", exc_info=True)
        if self._tray is not None:
            self._tray.update_menu(
                lang=new_cfg.language,
                hotkey_scan_label=_format_hotkey_label(new_cfg.hotkey_scan),
                hotkey_snip_label=_format_hotkey_label(new_cfg.hotkey_snip),
            )

    def _is_autostart_enabled(self) -> bool:
        try:
            return bool(get_autostart_status().enabled)
        except Exception:
            return bool(self.config.autostart_enabled)

    def _toggle_autostart(self, enabled: bool) -> AutostartStatus:
        status = enable_autostart() if enabled else disable_autostart()
        self.config.autostart_enabled = bool(status.enabled)
        try:
            save_config(self.config, config_dir=self._config_dir)
        except Exception:
            pass
        if self._tray is not None:
            self._tray.update_menu()
        return status

    def _set_paused(self, paused: bool) -> None:
        self._paused = bool(paused)
        if self._hotkeys is not None:
            self._hotkeys.set_paused(self._paused)
        if self._paused and self._overlay is not None:
            self._overlay.hide()
        if self._tray is not None:
            self._tray.set_state("paused" if self._paused else "idle")
            self._tray.update_menu()

    def shutdown(self) -> None:
        """Cleanly release hotkeys, tray, companion server, overlays, IPC, and DB."""
        if not self._running and self._root is None:
            return
        self._running = False
        self._hold_active = False

        self._stop_update_loop()
        self._updater = None

        if self._hotkeys is not None:
            try:
                self._hotkeys.stop()
            except Exception:
                pass
            self._hotkeys = None

        if self._tray is not None:
            try:
                self._tray.stop()
            except Exception:
                pass
            self._tray = None

        if self._companion is not None:
            try:
                self._companion.stop()
            except Exception:
                pass
            self._companion = None

        if self._settings_win is not None:
            try:
                self._settings_win.close()
            except Exception:
                pass
            self._settings_win = None

        if self._test_qr_win is not None:
            try:
                self._test_qr_win.destroy()
            except Exception:
                pass
            self._test_qr_win = None

        for ui_obj in (self._overlay, self._hud, self._snip):
            if ui_obj is not None:
                try:
                    ui_obj.hide()
                except Exception:
                    pass
        self._overlay = None
        self._hud = None
        self._snip = None

        if self._guard is not None:
            try:
                self._guard.release()
            except Exception:
                pass
            self._guard = None

        if self._history is not None:
            try:
                self._history.close()
            except Exception:
                pass
            self._history = None

        if self._root is not None:
            root = self._root
            self._root = None
            try:
                root.quit()
            except tk.TclError:
                pass
            try:
                root.destroy()
            except tk.TclError:
                pass
