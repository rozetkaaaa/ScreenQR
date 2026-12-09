#!/usr/bin/env python3
"""Cross-OS PyInstaller builder for standalone ScreenQR binaries.

Primary target: Windows standalone `dist/ScreenQR.exe` (windowed/noconsole
with custom multi-resolution emerald QR `.ico` icon, bundling `screenqr`,
`zxingcpp`, `cv2`, `mss`, `pystray`, `pynput`, `qrcode`, and `mobile/pwa`).

Also supports macOS (`.app` / binary) and Linux (`dist/ScreenQR`) builds for CI.

Usage:
    .venv/Scripts/python.exe installers/windows/build_exe.py
    .venv/Scripts/python.exe installers/windows/build_exe.py --mode onedir
    .venv/Scripts/python.exe installers/windows/build_exe.py --icon-only
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parents[2]
DESKTOP_DIR = REPO_ROOT / "desktop"
PWA_DIR = REPO_ROOT / "mobile" / "pwa"
WINDOWS_INSTALLER_DIR = Path(__file__).resolve().parent
ENTRY_POINT = WINDOWS_INSTALLER_DIR / "entry_point.py"
DEFAULT_ICON_ICO = WINDOWS_INSTALLER_DIR / "screenqr.ico"
DEFAULT_ICON_PNG = WINDOWS_INSTALLER_DIR / "screenqr.png"


def _draw_screenqr_icon(size: int = 256) -> Image.Image:
    """Render a crisp dark-glass emerald ScreenQR app icon at the given resolution."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = max(2, int(size * 0.04))
    radius = int(size * 0.22)

    # Outer dark-glass rounded tile (#0B0F17) with subtle emerald rim
    draw.rounded_rectangle(
        [pad, pad, size - pad - 1, size - pad - 1],
        radius=radius,
        fill=(11, 15, 23, 255),
        outline=(16, 185, 129, 220),
        width=max(2, int(size * 0.025)),
    )

    # Inner elevated slate card (#131A26)
    inner_pad = int(size * 0.12)
    draw.rounded_rectangle(
        [inner_pad, inner_pad, size - inner_pad - 1, size - inner_pad - 1],
        radius=int(size * 0.14),
        fill=(19, 26, 38, 255),
    )

    # QR finder patterns (3 corners: top-left, top-right, bottom-left)
    emerald = (16, 185, 129, 255)
    light = (248, 250, 252, 255)
    cyan = (34, 211, 238, 255)

    m = int(size * 0.21)
    box = int(size * 0.22)
    stroke = max(2, int(size * 0.036))

    def draw_finder(x0: int, y0: int) -> None:
        draw.rounded_rectangle(
            [x0, y0, x0 + box, y0 + box],
            radius=max(2, int(box * 0.18)),
            outline=light,
            width=stroke,
        )
        dot_pad = int(box * 0.30)
        draw.rounded_rectangle(
            [x0 + dot_pad, y0 + dot_pad, x0 + box - dot_pad, y0 + box - dot_pad],
            radius=max(1, int(box * 0.10)),
            fill=emerald,
        )

    draw_finder(m, m)
    draw_finder(size - m - box, m)
    draw_finder(m, size - m - box)

    # Bottom-right QR data modules
    br_x = size - m - box
    br_y = size - m - box
    cell = max(2, box // 3)
    gap = max(1, cell // 5)
    modules = [(0, 0), (2, 0), (1, 1), (0, 2), (2, 2)]
    for cx, cy in modules:
        x0 = br_x + cx * cell + gap
        y0 = br_y + cy * cell + gap
        x1 = br_x + (cx + 1) * cell - gap
        y1 = br_y + (cy + 1) * cell - gap
        color = emerald if (cx + cy) % 2 == 0 else light
        draw.rectangle([x0, y0, x1, y1], fill=color)

    # Subtle glowing horizontal cyan laser scanline across center
    beam_y = size // 2
    beam_h = max(2, int(size * 0.028))
    glow_h = max(4, int(size * 0.07))
    draw.rectangle(
        [int(size * 0.14), beam_y - glow_h // 2, int(size * 0.86), beam_y + glow_h // 2],
        fill=(34, 211, 238, 55),
    )
    draw.rounded_rectangle(
        [int(size * 0.15), beam_y - beam_h // 2, int(size * 0.85), beam_y + beam_h // 2],
        radius=max(1, beam_h // 2),
        fill=cyan,
    )

    return img


def generate_app_icons(
    ico_path: Path = DEFAULT_ICON_ICO,
    png_path: Path = DEFAULT_ICON_PNG,
) -> tuple[Path, Path]:
    """Generate multi-resolution `.ico` and 512x512 `.png` icons for ScreenQR."""
    ico_path.parent.mkdir(parents=True, exist_ok=True)
    png_path.parent.mkdir(parents=True, exist_ok=True)

    master = _draw_screenqr_icon(512)
    master.save(png_path, format="PNG")

    ico_sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    master.save(ico_path, format="ICO", sizes=ico_sizes)
    return ico_path, png_path


def _add_data_arg(src: Path, dest: str) -> str:
    sep = ";" if os.name == "nt" else ":"
    return f"{src}{sep}{dest}"


def build_pyinstaller_command(
    mode: str,
    console: bool,
    output_dir: Path,
    work_dir: Path,
    spec_dir: Path,
    icon_ico: Path,
    icon_png: Path,
    clean: bool = True,
) -> list[str]:
    """Construct the complete PyInstaller CLI command."""
    cmd: list[str] = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--name",
        "ScreenQR",
        "--distpath",
        str(output_dir),
        "--workpath",
        str(work_dir),
        "--specpath",
        str(spec_dir),
        "--paths",
        str(DESKTOP_DIR),
    ]

    if clean:
        cmd.append("--clean")

    if mode == "onefile":
        cmd.append("--onefile")
    else:
        cmd.append("--onedir")

    if console:
        cmd.append("--console")
    else:
        cmd.append("--windowed")

    # Platform icon
    if sys.platform == "win32" and icon_ico.exists():
        cmd.extend(["--icon", str(icon_ico)])
    elif sys.platform == "darwin" and icon_png.exists():
        cmd.extend(["--icon", str(icon_png)])
    elif icon_png.exists():
        cmd.extend(["--icon", str(icon_png)])

    # Bundle mobile/pwa assets when present
    if PWA_DIR.is_dir() and any(PWA_DIR.iterdir()):
        cmd.extend(["--add-data", _add_data_arg(PWA_DIR, "mobile/pwa")])

    # Bundle icon assets so runtime UI can reference them if needed
    if icon_ico.exists():
        cmd.extend(["--add-data", _add_data_arg(icon_ico, "assets")])
    if icon_png.exists():
        cmd.extend(["--add-data", _add_data_arg(icon_png, "assets")])

    # Collect ScreenQR package & native decoder binaries
    cmd.extend(
        [
            "--collect-submodules",
            "screenqr",
            "--collect-all",
            "zxingcpp",
            "--collect-binaries",
            "cv2",
        ]
    )

    hidden_imports = [
        "screenqr",
        "screenqr.__main__",
        "screenqr.app",
        "screenqr.contracts",
        "zxingcpp",
        "cv2",
        "numpy",
        "mss",
        "PIL",
        "PIL.Image",
        "PIL.ImageDraw",
        "PIL.ImageTk",
        "PIL._tkinter_finder",
        "pystray",
        "pynput",
        "pynput.keyboard",
        "pynput.mouse",
        "pyperclip",
        "qrcode",
        "tkinter",
        "tkinter.ttk",
        "tkinter.messagebox",
        "tkinter.filedialog",
    ]

    if sys.platform == "win32":
        hidden_imports.extend(
            [
                "pystray._win32",
                "pynput.keyboard._win32",
                "pynput.mouse._win32",
                "winsound",
                "winreg",
            ]
        )
    elif sys.platform == "darwin":
        hidden_imports.extend(
            [
                "pystray._darwin",
                "pynput.keyboard._darwin",
                "pynput.mouse._darwin",
            ]
        )
    else:
        hidden_imports.extend(
            [
                "pystray._xorg",
                "pystray._appindicator",
                "pynput.keyboard._xorg",
                "pynput.mouse._xorg",
            ]
        )

    for mod in hidden_imports:
        cmd.extend(["--hidden-import", mod])

    # Trim heavy unused scientific/test modules
    excludes = [
        "pytest",
        "matplotlib",
        "scipy",
        "pandas",
        "IPython",
        "jupyter",
        "notebook",
        "PyQt5",
        "PyQt6",
        "PySide2",
        "PySide6",
        "wx",
    ]
    for mod in excludes:
        cmd.extend(["--exclude-module", mod])

    cmd.append(str(ENTRY_POINT))
    return cmd


def _resolve_artifact_path(output_dir: Path, mode: str) -> Path:
    exe_name = "ScreenQR.exe" if sys.platform == "win32" else "ScreenQR"
    if mode == "onefile":
        return output_dir / exe_name
    return output_dir / "ScreenQR" / exe_name


def smoke_test_binary(binary_path: Path) -> bool:
    """Run `--version` against the compiled executable to verify it launches cleanly."""
    if not binary_path.exists():
        print(f"[ERROR] Built binary not found at: {binary_path}", file=sys.stderr)
        return False

    print(f"[SMOKE] Running: {binary_path} --version")
    proc = subprocess.run(
        [str(binary_path), "--version"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    stdout = (proc.stdout or "").strip()
    stderr = (proc.stderr or "").strip()
    print(f"[SMOKE] Exit code: {proc.returncode}")
    if stdout:
        print(f"[SMOKE] stdout: {stdout}")
    if stderr:
        print(f"[SMOKE] stderr: {stderr}")
    return proc.returncode == 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build standalone ScreenQR executable with PyInstaller.")
    parser.add_argument(
        "--mode",
        choices=("onefile", "onedir"),
        default="onefile",
        help="PyInstaller bundle layout (default: onefile -> dist/ScreenQR.exe).",
    )
    parser.add_argument(
        "--console",
        action="store_true",
        help="Attach a Windows console window (debug builds only; default is windowed/noconsole).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=REPO_ROOT / "dist",
        help="Output directory for built executable (default: <repo>/dist).",
    )
    parser.add_argument(
        "--no-clean",
        action="store_true",
        help="Skip cleaning PyInstaller temporary cache before build.",
    )
    parser.add_argument(
        "--no-smoke-test",
        action="store_true",
        help="Skip running `--version` smoke test after build.",
    )
    parser.add_argument(
        "--icon-only",
        action="store_true",
        help="Generate screenqr.ico and screenqr.png and exit without running PyInstaller.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    t0 = time.perf_counter()

    ico_path, png_path = generate_app_icons()
    print(f"[ICON] Generated {ico_path} and {png_path}")
    if args.icon_only:
        return 0

    if not (DESKTOP_DIR / "screenqr" / "__main__.py").exists():
        print(
            f"[ERROR] Missing desktop/screenqr/__main__.py under {DESKTOP_DIR}. "
            "Ensure desktop application modules are ready before building.",
            file=sys.stderr,
        )
        return 2

    work_dir = REPO_ROOT / "build" / "pyinstaller"
    spec_dir = REPO_ROOT / "build" / "spec"
    work_dir.mkdir(parents=True, exist_ok=True)
    spec_dir.mkdir(parents=True, exist_ok=True)
    args.output_dir.mkdir(parents=True, exist_ok=True)

    cmd = build_pyinstaller_command(
        mode=args.mode,
        console=args.console,
        output_dir=args.output_dir,
        work_dir=work_dir,
        spec_dir=spec_dir,
        icon_ico=ico_path,
        icon_png=png_path,
        clean=not args.no_clean,
    )

    print(f"[BUILD] Mode={args.mode} Windowed={not args.console} Output={args.output_dir}")
    print(f"[BUILD] PWA bundled: {PWA_DIR.is_dir() and any(PWA_DIR.iterdir())}")
    proc = subprocess.run(cmd, cwd=str(REPO_ROOT))
    if proc.returncode != 0:
        print(f"[ERROR] PyInstaller failed with exit code {proc.returncode}", file=sys.stderr)
        return proc.returncode

    artifact = _resolve_artifact_path(args.output_dir, args.mode)
    if not artifact.exists():
        print(f"[ERROR] Expected artifact not found: {artifact}", file=sys.stderr)
        return 1

    size_mb = artifact.stat().st_size / (1024 * 1024)
    elapsed = time.perf_counter() - t0
    print(f"[BUILD] Success: {artifact} ({size_mb:.2f} MB) in {elapsed:.1f}s")

    # Copy icon alongside dist for convenience if onedir
    if args.mode == "onedir" and ico_path.exists():
        shutil.copy2(ico_path, artifact.parent / "screenqr.ico")

    if not args.no_smoke_test:
        if not smoke_test_binary(artifact):
            return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
