"""Performance, low-RAM working-set, lazy-import, and --ensure-running tests for ScreenQR v1.2.0."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

import numpy as np
from PIL import Image
import pytest
import qrcode

from screenqr.__main__ import build_parser
from screenqr.app import ScreenQRApp
from screenqr.contracts import AppConfig, CaptureFrame, Point
from screenqr.core.instance import SingleInstanceGuard
from screenqr.core.memory import (
    get_process_rss_mb,
    set_process_priority,
    trim_working_set,
)

DESKTOP_ROOT = Path(__file__).resolve().parents[1] / "desktop"


def _subprocess_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        f"{DESKTOP_ROOT}{os.pathsep}{existing_pp}" if existing_pp else str(DESKTOP_ROOT)
    )
    env["PYTHONIOENCODING"] = "utf-8"
    if extra:
        env.update(extra)
    return env


def _build_1080p_qr_canvas(text: str, *, inverted: bool = False) -> np.ndarray:
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=4,
    )
    qr.add_data(text)
    qr.make(fit=True)
    if inverted:
        bg_val = 14
        qr_img = qr.make_image(fill_color=(243, 244, 246), back_color=(14, 16, 21)).convert("RGB")
    else:
        bg_val = 245
        qr_img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    qr_arr = np.asarray(qr_img.resize((250, 250), Image.Resampling.NEAREST), dtype=np.uint8)
    canvas = np.full((1080, 1920, 3), bg_val, dtype=np.uint8)
    canvas[415:665, 835:1085] = qr_arr
    return np.ascontiguousarray(canvas)


# ---------------------------------------------------------------------------
# 1. Lazy-cv2 & Sub-60ms 1080p Decode in Clean Subprocess
# ---------------------------------------------------------------------------


def test_clean_subprocess_decoder_standard_1080p_no_cv2_and_fast(tmp_path: Path) -> None:
    payload = "https://screenqr.example.org/v120-fast-path"
    canvas = _build_1080p_qr_canvas(payload, inverted=False)
    npy_path = tmp_path / "qr_1080p.npy"
    np.save(npy_path, canvas)

    script = r"""
import json, sys
import numpy as np
from screenqr.core.decoder import QRDecoder
from screenqr.contracts import Point

cv2_after_import = "cv2" in sys.modules
preprocess_after_import = "screenqr.core.preprocess" in sys.modules

canvas = np.load(sys.argv[1])
decoder = QRDecoder()

# Warm-up pass
warm_dets, warm_ms = decoder.decode_image(canvas, cursor_pos=Point(960, 540), deep=False)

timings = []
decoded_text = ""
decoded_stage = ""
for _ in range(5):
    dets, elapsed_ms = decoder.decode_image(canvas, cursor_pos=Point(960, 540), deep=False)
    timings.append(elapsed_ms)
    if dets:
        decoded_text = dets[0].raw_text
        decoded_stage = dets[0].decoder_stage

timings_sorted = sorted(timings)
median_ms = timings_sorted[len(timings_sorted) // 2]

print(json.dumps({
    "cv2_after_import": cv2_after_import,
    "preprocess_after_import": preprocess_after_import,
    "cv2_after_decode": "cv2" in sys.modules,
    "preprocess_after_decode": "screenqr.core.preprocess" in sys.modules,
    "warm_count": len(warm_dets),
    "warm_ms": round(warm_ms, 2),
    "median_ms": round(median_ms, 2),
    "min_ms": round(min(timings), 2),
    "timings": [round(t, 2) for t in timings],
    "text": decoded_text,
    "stage": decoded_stage,
}))
"""
    proc = subprocess.run(
        [sys.executable, "-c", script, str(npy_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=_subprocess_env(),
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["cv2_after_import"] is False
    assert data["preprocess_after_import"] is False
    assert data["cv2_after_decode"] is False
    assert data["preprocess_after_decode"] is False
    assert data["warm_count"] == 1
    assert data["text"] == payload
    assert data["stage"] == "zxing_fast"
    assert data["median_ms"] < 60.0, f"Expected 1080p median decode < 60ms, got {data}"


def test_clean_subprocess_decoder_inverted_dark_mode_no_cv2(tmp_path: Path) -> None:
    payload = "WIFI:T:WPA;S:QuietGlass_5G;P:Obsidian2026;;"
    canvas = _build_1080p_qr_canvas(payload, inverted=True)
    npy_path = tmp_path / "qr_dark_1080p.npy"
    np.save(npy_path, canvas)

    script = r"""
import json, sys
import numpy as np
from screenqr.core.decoder import QRDecoder

canvas = np.load(sys.argv[1])
decoder = QRDecoder()
dets, elapsed_ms = decoder.decode_image(canvas, deep=False)
print(json.dumps({
    "cv2_loaded": "cv2" in sys.modules,
    "count": len(dets),
    "text": dets[0].raw_text if dets else "",
    "elapsed_ms": round(elapsed_ms, 2),
}))
"""
    proc = subprocess.run(
        [sys.executable, "-c", script, str(npy_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=_subprocess_env(),
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["cv2_loaded"] is False
    assert data["count"] == 1
    assert data["text"] == payload


def test_clean_subprocess_app_lazy_imports_and_rss_trim(tmp_path: Path) -> None:
    script = r"""
import json, sys
from pathlib import Path
from screenqr.app import ScreenQRApp
from screenqr.core.memory import get_process_rss_mb, trim_working_set

app = ScreenQRApp(config_dir=Path(sys.argv[1]))
eager_forbidden = [
    "numpy",
    "zxingcpp",
    "mss",
    "cv2",
    "qrcode",
    "screenqr.companion.server",
    "screenqr.ui.settings_ui",
    "screenqr.ui.snip",
    "screenqr.ui.hud",
    "screenqr.ui.overlay",
    "screenqr.ui.tray",
]
loaded = [name for name in eager_forbidden if name in sys.modules]
rss_before = get_process_rss_mb()
trim_stats = trim_working_set(run_gc=True)
print(json.dumps({
    "loaded": loaded,
    "rss_before": rss_before,
    "trim": trim_stats,
    "theme": app.config.theme,
}))
"""
    proc = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path / "cfg")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=_subprocess_env(),
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["loaded"] == [], f"Unexpected eager imports: {data['loaded']}"
    assert data["rss_before"] > 0.0
    assert data["trim"]["before_mb"] > 0.0
    assert data["trim"]["after_mb"] > 0.0
    assert data["trim"]["reclaimed_mb"] >= 0.0


# ---------------------------------------------------------------------------
# 2. Memory & Process Priority Helpers
# ---------------------------------------------------------------------------


def test_memory_rss_trim_and_process_priority() -> None:
    rss = get_process_rss_mb()
    assert isinstance(rss, float)
    assert rss > 0.0

    # Allocate temporary buffer then release so trim_working_set has real work to do
    temp_buf = bytearray(8 * 1024 * 1024)
    temp_buf[0] = 1
    temp_buf[-1] = 2
    del temp_buf

    stats = trim_working_set(run_gc=True)
    assert set(stats.keys()) == {"before_mb", "after_mb", "reclaimed_mb"}
    assert stats["before_mb"] > 0.0
    assert stats["after_mb"] > 0.0
    assert stats["reclaimed_mb"] >= 0.0

    # Also test run_gc=False path
    stats_no_gc = trim_working_set(run_gc=False)
    assert stats_no_gc["after_mb"] > 0.0

    if sys.platform == "win32":
        try:
            assert set_process_priority("idle") is True
            assert set_process_priority("normal") is True
            assert set_process_priority("high") is True
        finally:
            set_process_priority("normal")
    else:
        # On POSIX (Linux/macOS), raising nice (+5 for "idle") works unprivileged,
        # while lowering nice back to 0 ("normal") requires root / CAP_SYS_NICE.
        # Run inside an isolated subprocess so we never leave the pytest runner niced.
        prio_script = (
            "import json, os; "
            "from screenqr.core.memory import set_process_priority; "
            "idle_ok = set_process_priority('idle'); "
            "normal_ok = set_process_priority('normal'); "
            "is_root = hasattr(os, 'geteuid') and os.geteuid() == 0; "
            "print(json.dumps({'idle_ok': idle_ok, 'normal_ok': normal_ok, 'is_root': is_root}))"
        )
        proc = subprocess.run(
            [sys.executable, "-c", prio_script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=_subprocess_env(),
            timeout=15,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        pdata = json.loads(proc.stdout)
        assert pdata["idle_ok"] is True
        if pdata["is_root"]:
            assert pdata["normal_ok"] is True
        else:
            assert isinstance(pdata["normal_ok"], bool)

    with pytest.raises(ValueError):
        set_process_priority("turbo")  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# 3. Silent --ensure-running Watchdog Mode
# ---------------------------------------------------------------------------


def test_ensure_running_exits_silently_when_lock_held(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    unique_id = f"ScreenQR_TestEnsure_{os.getpid()}_{uuid.uuid4().hex[:8]}"
    state_dir = tmp_path / "state"
    received_ipc: list[str] = []

    guard = SingleInstanceGuard(app_id=unique_id, ipc_port=0, state_dir=state_dir)
    assert guard.acquire() is True
    try:
        guard.start_ipc_listener(received_ipc.append)

        # A) Clean subprocess `--ensure-running` must exit 0 silently with ZERO IPC wakeup
        t0 = time.perf_counter()
        proc = subprocess.run(
            [sys.executable, "-m", "screenqr", "--ensure-running"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=_subprocess_env(
                {
                    "SCREENQR_INSTANCE_ID": unique_id,
                    "SCREENQR_CONFIG_DIR": str(state_dir),
                }
            ),
            timeout=30,
            check=False,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.strip() == ""
        assert proc.stderr.strip() == ""
        assert received_ipc == [], f"--ensure-running unexpectedly triggered IPC: {received_ipc}"
        assert elapsed_ms < 15000.0

        # B) Programmatic `ScreenQRApp.run_tray(ensure_running=True)` also exits 0 silently
        monkeypatch.setenv("SCREENQR_INSTANCE_ID", unique_id)
        app = ScreenQRApp(config_dir=state_dir)
        rc = app.run_tray(ensure_running=True)
        assert rc == 0
        assert received_ipc == []

        # C) Sanity proof that the IPC listener really IS active and receives SCAN when signaled
        probe = SingleInstanceGuard(app_id=unique_id, state_dir=state_dir)
        assert probe.acquire() is False
        assert probe.signal_existing("SCAN") is True
        assert received_ipc == ["SCAN"]
    finally:
        guard.release()


# ---------------------------------------------------------------------------
# 4. Frame Buffer Release & Live Theme Reload
# ---------------------------------------------------------------------------


def test_scan_once_releases_frame_buffer_immediately(tmp_path: Path) -> None:
    payload = "https://example.org/drop-buffer"
    canvas = _build_1080p_qr_canvas(payload)
    captured_frames: list[CaptureFrame] = []

    class _StubCapturer:
        def capture_full_screen(self) -> CaptureFrame:
            frame = CaptureFrame(
                image=canvas.copy(),
                origin_x=0,
                origin_y=0,
                width=1920,
                height=1080,
                backend="stub",
                capture_ms=1.5,
            )
            captured_frames.append(frame)
            return frame

        def capture_region(self, _region: object) -> CaptureFrame:
            return self.capture_full_screen()

    app = ScreenQRApp(config_dir=tmp_path / "cfg")
    app._capturer = _StubCapturer()  # type: ignore[assignment]

    res = app.scan_once(cursor_pos=Point(960, 540), deep=False)
    assert len(res.detections) == 1
    assert res.detections[0].raw_text == payload
    assert len(captured_frames) == 1
    assert captured_frames[0].image.size == 0


def test_cli_theme_flag_and_live_theme_reload(tmp_path: Path) -> None:
    parser = build_parser()
    parsed = parser.parse_args(["--ensure-running", "--theme", "light"])
    assert parsed.ensure_running is True
    assert parsed.theme == "light"

    app = ScreenQRApp(config=AppConfig(theme="dark", language="ru"), config_dir=tmp_path / "cfg")

    events: list[tuple[str, str]] = []

    class _StubOverlay:
        def set_language(self, lang: str) -> None:
            events.append(("overlay_lang", lang))

        def set_theme(self, theme: str) -> None:
            events.append(("overlay_theme", theme))

    class _StubSnip:
        def set_language(self, lang: str) -> None:
            events.append(("snip_lang", lang))

        def set_theme(self, theme: str) -> None:
            events.append(("snip_theme", theme))

    class _StubHud:
        def update_config(self, cfg: AppConfig) -> None:
            events.append(("hud_theme", cfg.theme))

    app._overlay = _StubOverlay()  # type: ignore[assignment]
    app._snip = _StubSnip()  # type: ignore[assignment]
    app._hud = _StubHud()  # type: ignore[assignment]

    app._apply_new_config(AppConfig(theme="light", language="en"))
    assert app.config.theme == "light"
    assert ("overlay_theme", "light") in events
    assert ("snip_theme", "light") in events
    assert ("hud_theme", "light") in events


def test_clean_subprocess_openblas_cap_keeps_numpy_private_memory_low() -> None:
    """Importing screenqr caps BLAS threads to 1 so lazy numpy stays lightweight."""
    script = r"""
import ctypes, json, os, sys
import screenqr  # noqa: F401 - must configure single-thread BLAS env defaults

env_blas = os.environ.get("OPENBLAS_NUM_THREADS", "")
numpy_before = "numpy" in sys.modules
import numpy as np  # noqa: F401

priv_mb = None
if sys.platform == "win32":
    from ctypes import wintypes

    class _PMC_EX(ctypes.Structure):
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
            ("PrivateUsage", ctypes.c_size_t),
        ]

    psapi = ctypes.WinDLL("psapi")
    k32 = ctypes.WinDLL("kernel32")
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_PMC_EX),
        wintypes.DWORD,
    ]
    c = _PMC_EX()
    c.cb = ctypes.sizeof(_PMC_EX)
    psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb)
    priv_mb = round(c.PrivateUsage / (1024.0 * 1024.0), 2)

print(json.dumps({
    "openblas_threads": env_blas,
    "numpy_before": numpy_before,
    "priv_mb": priv_mb,
}))
"""
    env = _subprocess_env()
    for var in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
        env.pop(var, None)

    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["openblas_threads"] == "1"
    assert data["numpy_before"] is False
    if sys.platform == "win32":
        assert data["priv_mb"] is not None and data["priv_mb"] < 80.0, (
            f"Expected numpy Private Commit < 80 MB with OPENBLAS=1, got {data}"
        )


def test_ipc_server_zero_poll_fast_shutdown(tmp_path: Path) -> None:
    """Zero-poll selector IPC listener delivers commands and shuts down in <0.5s."""
    unique_id = f"ScreenQR_ZeroPollIPC_{os.getpid()}_{uuid.uuid4().hex[:8]}"
    received: list[str] = []
    guard = SingleInstanceGuard(app_id=unique_id, ipc_port=0, state_dir=tmp_path)
    assert guard.acquire() is True
    try:
        guard.start_ipc_listener(received.append)
        assert guard.signal_existing("SETTINGS") is True
        assert received == ["SETTINGS"]
        t0 = time.perf_counter()
        guard.release()
        elapsed = time.perf_counter() - t0
        assert elapsed < 0.5, f"IPC shutdown took too long: {elapsed:.3f}s"
    finally:
        guard.release()
