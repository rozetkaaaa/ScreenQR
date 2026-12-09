"""CLI entry point for `python -m screenqr` and standalone ScreenQR executable."""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import logging
import os
import sys
import time
from typing import Any, Sequence

from screenqr import __app_name__, __version__


def _configure_stdio_utf8() -> None:
    """Ensure UTF-8 console output on Windows so Cyrillic/emoji never crash CLI flags."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="screenqr",
        description=f"{__app_name__} v{__version__} — Ultra-fast cross-OS on-screen QR code scanner",
    )
    parser.add_argument(
        "--version",
        "-V",
        action="store_true",
        help="Print ScreenQR version information.",
    )
    parser.add_argument(
        "--tray",
        action="store_true",
        help="Run ScreenQR in the system tray with global hotkeys (default).",
    )
    parser.add_argument(
        "--ensure-running",
        action="store_true",
        help="Ensure the tray daemon is running; exit 0 silently without scanning if already active.",
    )
    parser.add_argument(
        "--theme",
        choices=("dark", "light"),
        default=None,
        help="Override UI theme (dark or light) for this session.",
    )
    parser.add_argument(
        "--scan-now",
        action="store_true",
        help="Trigger an immediate screen scan (wakes running daemon, or scans live when --json is set).",
    )
    parser.add_argument(
        "--snip",
        action="store_true",
        help="Launch frozen-screen region selection scan (wakes running daemon if active).",
    )
    parser.add_argument(
        "--headless-scan",
        metavar="IMAGE_PATH",
        help="Decode QR codes from an image file without opening any UI.",
    )
    parser.add_argument(
        "--benchmark",
        action="store_true",
        help="Run live screen capture + decode and synthetic 1080p QR latency benchmark.",
    )
    parser.add_argument(
        "--iterations",
        type=int,
        default=5,
        help="Number of benchmark iterations (default: 5).",
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Run built-in offline diagnostic self-test across core modules.",
    )
    parser.add_argument(
        "--install-autostart",
        action="store_true",
        help="Enable reboot-persistent autostart for the current OS.",
    )
    parser.add_argument(
        "--uninstall-autostart",
        action="store_true",
        help="Disable reboot-persistent autostart for the current OS.",
    )
    parser.add_argument(
        "--autostart-status",
        action="store_true",
        help="Show current OS autostart status.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview autostart or --apply-update changes without modifying OS/binary state.",
    )
    parser.add_argument(
        "--check-update",
        action="store_true",
        help="Check GitHub Pages manifest / GitHub Releases for a newer ScreenQR version.",
    )
    parser.add_argument(
        "--apply-update",
        action="store_true",
        help="Download, SHA-256 verify, and install available update (supports --dry-run).",
    )
    parser.add_argument(
        "--manifest-url",
        default=None,
        help="Override update manifest URL for --check-update / --apply-update.",
    )
    parser.add_argument(
        "--test-qr",
        action="store_true",
        help="Open an interactive window with 2 scannable test QR codes (normal URL + inverted Wi-Fi).",
    )
    parser.add_argument(
        "--no-watchdog",
        action="store_true",
        help="Skip crash-restart watchdog task when installing Windows autostart.",
    )
    parser.add_argument(
        "--serve-mobile",
        action="store_true",
        help="Start the local LAN CompanionServer for iOS/Android PWA pairing.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Port override for --serve-mobile (default: from config, 18742).",
    )
    parser.add_argument(
        "--pwa-dir",
        default=None,
        help="Override path to mobile/pwa directory for --serve-mobile.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output machine-readable JSON where supported.",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable debug logging.",
    )
    return parser


def _print_json(data: dict[str, Any]) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _run_serve_mobile(port: int, pwa_dir: str | None) -> int:
    import qrcode
    from screenqr.companion.server import CompanionServer

    server = CompanionServer(pwa_dir=pwa_dir, port=port)
    url = server.start()
    print(f"{__app_name__} Mobile Companion Server listening at: {url}")
    print(f"PWA root: {server.pwa_dir}")
    try:
        qr = qrcode.QRCode(border=2)
        qr.add_data(url)
        qr.make(fit=True)
        qr.print_ascii(invert=True)
    except Exception:
        pass
    print("Press Ctrl+C to stop.")
    try:
        while server.is_running():
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return 0


def _is_daemon_already_running() -> bool:
    """Fast, stdlib-only check whether another ScreenQR instance holds the lock."""
    from screenqr.core.instance import SingleInstanceGuard

    app_id = os.environ.get("SCREENQR_INSTANCE_ID", "").strip() or "ScreenQR"
    probe = SingleInstanceGuard(app_id=app_id)
    if probe.acquire():
        probe.release()
        return False
    return True


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point returning an integer process exit code."""
    _configure_stdio_utf8()
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    has_action = any(
        [
            args.headless_scan is not None,
            args.benchmark,
            args.self_test,
            args.install_autostart,
            args.uninstall_autostart,
            args.autostart_status,
            args.serve_mobile,
            args.check_update,
            args.apply_update,
            args.test_qr,
            args.scan_now,
            args.snip,
            args.tray,
            args.ensure_running,
        ]
    )

    if args.version:
        if args.json and not has_action:
            _print_json({"app": __app_name__, "version": __version__})
        else:
            print(f"{__app_name__} {__version__}")
        if not has_action:
            return 0

    if args.autostart_status:
        from screenqr.platform.autostart import get_autostart_status

        status = get_autostart_status()
        if args.json:
            _print_json(asdict(status))
        else:
            state_str = "enabled" if status.enabled else "disabled"
            print(
                f"{__app_name__} autostart: {state_str} "
                f"(platform={status.platform}, mechanism={status.mechanism}, target={status.target_path})"
            )
            if status.details:
                print(f"Details: {status.details}")
        return 0

    if args.install_autostart:
        from screenqr.platform.autostart import enable_autostart

        status = enable_autostart(use_watchdog=not args.no_watchdog, dry_run=args.dry_run)
        if args.json:
            _print_json(asdict(status))
        else:
            print(
                f"Autostart install ({status.platform}/{status.mechanism}): "
                f"enabled={status.enabled} target={status.target_path}"
            )
            if status.details:
                print(status.details)
        return 0 if (status.enabled or args.dry_run) else 1

    if args.uninstall_autostart:
        from screenqr.platform.autostart import disable_autostart

        status = disable_autostart(dry_run=args.dry_run)
        if args.json:
            _print_json(asdict(status))
        else:
            print(
                f"Autostart uninstall ({status.platform}/{status.mechanism}): "
                f"enabled={status.enabled} target={status.target_path}"
            )
            if status.details:
                print(status.details)
        return 0

    if args.serve_mobile:
        from screenqr.core.config import load_config

        cfg = load_config()
        port = args.port if args.port is not None else cfg.companion_port
        return _run_serve_mobile(port=port, pwa_dir=args.pwa_dir)

    # Zero-overhead watchdog fast-path: exit 0 silently before loading numpy/zxing/Tk
    if args.ensure_running and not any(
        [
            args.headless_scan is not None,
            args.benchmark,
            args.self_test,
            args.check_update,
            args.apply_update,
            args.test_qr,
            args.scan_now,
            args.snip,
        ]
    ):
        if _is_daemon_already_running():
            return 0

    from screenqr.app import ScreenQRApp

    app = ScreenQRApp(pwa_dir=args.pwa_dir)
    if args.manifest_url:
        app.config.update_manifest_url = args.manifest_url
    if args.theme:
        app.config.theme = args.theme

    if args.check_update:
        info = app.check_for_update()
        if args.json:
            _print_json(asdict(info))
        else:
            if info.error:
                print(f"Update check failed: {info.error}", file=sys.stderr)
            elif info.update_available:
                cur_v = (info.current_version or __version__).lstrip("vV")
                lat_v = (info.latest_version or "").lstrip("vV")
                print(
                    f"{__app_name__} update available: v{cur_v} -> v{lat_v} "
                    f"(source={info.source})"
                )
                if info.download_url:
                    print(f"  Asset: {info.asset_name} -> {info.download_url}")
                if info.release_notes:
                    print(f"  Notes: {info.release_notes}")
            else:
                cur_v = (info.current_version or __version__).lstrip("vV")
                lat_v = (info.latest_version or cur_v).lstrip("vV")
                print(
                    f"{__app_name__} v{cur_v} is up to date "
                    f"(latest: v{lat_v}, source={info.source})"
                )
        return 1 if info.error else 0

    if args.apply_update:
        outcome = app.apply_update(dry_run=args.dry_run)
        if args.json:
            payload = asdict(outcome)
            payload["dry_run"] = bool(args.dry_run)
            _print_json(payload)
        else:
            prefix = "[DRY-RUN] " if args.dry_run else ""
            stream = sys.stdout if outcome.ok else sys.stderr
            print(f"{prefix}{outcome.action}: {outcome.message}", file=stream)
        return 0 if outcome.ok else 1

    if args.test_qr:
        app.show_test_qr_window(standalone=True)
        return 0

    if args.self_test:
        report = app.run_self_test()
        if args.json:
            _print_json(report)
        else:
            verdict = "PASS" if report["ok"] else "FAIL"
            print(f"{__app_name__} v{__version__} self-test: {verdict} ({report['total_ms']} ms)")
            for name, detail in report["checks"].items():
                mark = "OK" if detail.get("ok") else "FAIL"
                print(f"  [{mark}] {name}: {detail}")
        return 0 if report["ok"] else 1

    if args.headless_scan is not None:
        try:
            result = app.scan_image_file(args.headless_scan, deep=True)
        except FileNotFoundError as exc:
            if args.json:
                _print_json({"ok": False, "error": str(exc)})
            else:
                print(f"Error: {exc}", file=sys.stderr)
            return 2
        except Exception as exc:
            if args.json:
                _print_json({"ok": False, "error": str(exc)})
            else:
                print(f"Decode error: {exc}", file=sys.stderr)
            return 1

        summary = result.to_summary_dict()
        if args.json:
            _print_json(summary)
        else:
            print(
                f"Detected {summary['count']} QR code(s) in {summary['total_ms']} ms "
                f"(decode={summary['decode_ms']} ms)"
            )
            for idx, item in enumerate(summary["items"], start=1):
                print(
                    f"  #{idx} [{item['kind']}|{item['risk_level']}] "
                    f"{item['title']} -> {item['text']}"
                )
        return 0

    if args.benchmark:
        report = app.run_benchmark(iterations=args.iterations)
        if args.json:
            _print_json(report)
        else:
            print(
                f"{__app_name__} benchmark ({report['iterations']} runs, "
                f"backend={report['backend']}, frame={report['frame_size'][0]}x{report['frame_size'][1]}):"
            )
            print(
                f"  Live capture avg: {report['capture_ms_avg']} ms "
                f"(min {report['capture_ms_min']} ms)"
            )
            print(
                f"  Live decode avg:  {report['decode_ms_avg']} ms | "
                f"total avg: {report['total_ms_avg']} ms"
            )
            print(
                f"  Synthetic 1080p QR decode avg: {report['synthetic_1080p_qr_decode_ms_avg']} ms "
                f"(min {report['synthetic_1080p_qr_decode_ms_min']} ms, ok={report['synthetic_qr_decoded']})"
            )
        return 0 if report["ok"] else 1

    if args.ensure_running:
        return app.run_tray(ensure_running=True)

    if args.scan_now:
        if args.json:
            result = app.scan_once(deep=False)
            _print_json(result.to_summary_dict())
            return 0
        return app.run_tray(initial_action="SCAN")

    if args.snip:
        return app.run_tray(initial_action="SNIP")

    return app.run_tray()


if __name__ == "__main__":
    raise SystemExit(main())
