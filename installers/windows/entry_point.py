"""PyInstaller entry point for standalone ScreenQR binary.

Keeps GUI/tray launches 100% console-free while allowing CLI flags such as
`--version`, `--self-test`, `--benchmark`, and `--headless-scan` to emit
output cleanly even in Windows GUI (`--windowed`) subsystem builds.
"""

from __future__ import annotations

import os
import sys

_CLI_OUTPUT_FLAGS = frozenset(
    {
        "--version",
        "-V",
        "--help",
        "-h",
        "--self-test",
        "--benchmark",
        "--headless-scan",
        "--autostart-status",
        "--install-autostart",
        "--uninstall-autostart",
        "--serve-mobile",
        "--json",
    }
)


def _ensure_cli_stdio() -> None:
    """Attach parent console on Windows only when CLI output flags are passed
    and stdout/stderr are not already redirected to a pipe or file."""
    if sys.platform != "win32":
        return
    args = set(sys.argv[1:])
    if not (args & _CLI_OUTPUT_FLAGS):
        return
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        attach_parent_process = -1
        if kernel32.AttachConsole(attach_parent_process):
            if sys.stdout is None:
                sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace")
            if sys.stderr is None:
                sys.stderr = open("CONOUT$", "w", encoding="utf-8", errors="replace")
    except Exception:
        pass


def _configure_frozen_env() -> None:
    """Expose PyInstaller bundle root so CompanionServer can locate mobile/pwa."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        pwa_candidate = os.path.join(meipass, "mobile", "pwa")
        if os.path.isdir(pwa_candidate) and not os.environ.get("SCREENQR_PWA_DIR"):
            os.environ["SCREENQR_PWA_DIR"] = pwa_candidate


def run() -> int:
    _ensure_cli_stdio()
    _configure_frozen_env()
    from screenqr.__main__ import main

    result = main()
    return int(result) if isinstance(result, int) else 0


if __name__ == "__main__":
    raise SystemExit(run())
