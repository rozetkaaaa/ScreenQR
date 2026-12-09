"""Unit and live tests for cross-OS DPI, monitor enumeration, and screen capture:
- screenqr.platform.dpi
- screenqr.platform.capture
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace
from typing import Any

import numpy as np
from PIL import Image
import pytest

from screenqr.contracts import BoundingBox, CaptureFrame, MonitorInfo, Point
from screenqr.platform import capture as capture_mod
from screenqr.platform import dpi as dpi_mod
from screenqr.platform.capture import CaptureError, ScreenCapturer, is_wayland_session


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _save_solid_png(path: str | Path, width: int, height: int, color: tuple[int, int, int]) -> None:
    img = Image.new("RGB", (width, height), color)
    img.save(path, format="PNG")


def _save_gradient_png(path: str | Path, width: int, height: int) -> np.ndarray:
    """Create a deterministic RGB image where every pixel encodes (x, y) coordinates."""
    arr = np.zeros((height, width, 3), dtype=np.uint8)
    xs = np.arange(width, dtype=np.uint16) % 256
    ys = np.arange(height, dtype=np.uint16) % 256
    arr[:, :, 0] = xs[None, :]
    arr[:, :, 1] = ys[:, None]
    arr[:, :, 2] = ((xs[None, :] + ys[:, None]) % 256).astype(np.uint8)
    Image.fromarray(arr, mode="RGB").save(path, format="PNG")
    return arr


# ---------------------------------------------------------------------------
# DPI, Monitor Work Area & Cursor tests
# ---------------------------------------------------------------------------


def test_enable_dpi_awareness_and_cursor_position() -> None:
    assert dpi_mod.enable_dpi_awareness() is True

    pt = dpi_mod.get_cursor_position()
    assert isinstance(pt, Point)
    assert isinstance(pt.x, int)
    assert isinstance(pt.y, int)


def test_live_monitors_and_work_area() -> None:
    monitors = dpi_mod.get_monitors()
    assert len(monitors) >= 1
    assert any(m.is_primary for m in monitors)

    for mon in monitors:
        assert isinstance(mon, MonitorInfo)
        assert mon.width > 0
        assert mon.height > 0
        assert mon.scale_factor > 0.0

        wl, wt, ww, wh = mon.effective_work_area()
        assert ww > 0 and wh > 0
        assert wl >= mon.left
        assert wt >= mon.top
        assert wl + ww <= mon.left + mon.width
        assert wt + wh <= mon.top + mon.height

    v_left, v_top, v_w, v_h = dpi_mod.get_virtual_desktop_bounds(monitors)
    assert v_w >= max(m.width for m in monitors)
    assert v_h >= max(m.height for m in monitors)
    assert v_left <= min(m.left for m in monitors)
    assert v_top <= min(m.top for m in monitors)


def test_get_monitor_for_point_multi_monitor_and_negative_origin() -> None:
    left_mon = MonitorInfo(
        index=1,
        left=-1920,
        top=0,
        width=1920,
        height=1080,
        scale_factor=1.0,
        is_primary=False,
        work_left=-1920,
        work_top=0,
        work_width=1920,
        work_height=1040,
    )
    primary_mon = MonitorInfo(
        index=0,
        left=0,
        top=0,
        width=2560,
        height=1440,
        scale_factor=1.5,
        is_primary=True,
        work_left=0,
        work_top=0,
        work_width=2560,
        work_height=1392,
    )
    mons = [primary_mon, left_mon]

    assert dpi_mod.get_monitor_for_point(Point(-500, 400), mons) == left_mon
    assert dpi_mod.get_monitor_for_point(Point(1280, 720), mons) == primary_mon
    assert primary_mon.effective_work_area() == (0, 0, 2560, 1392)

    # Out-of-bounds point resolves cleanly to the nearest monitor
    assert dpi_mod.get_monitor_for_point(Point(-2500, 500), mons) == left_mon
    assert dpi_mod.get_monitor_for_point(Point(4000, 500), mons) == primary_mon


def test_linux_xrandr_monitor_parser_mocked(monkeypatch: pytest.MonkeyPatch) -> None:
    sample_output = (
        "Screen 0: minimum 320 x 200, current 3840 x 1080, maximum 16384 x 16384\n"
        "DP-1 connected primary 1920x1080+0+0 (normal left inverted right) 527mm x 296mm\n"
        "HDMI-1 connected 1920x1080+-1920+0 (normal left inverted right) 527mm x 296mm\n"
        "DP-2 disconnected (normal left inverted right)\n"
    )
    monkeypatch.setattr(dpi_mod.shutil, "which", lambda name: "/usr/bin/xrandr" if name == "xrandr" else None)
    monkeypatch.setattr(
        dpi_mod.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=sample_output, stderr=""),
    )

    mons = dpi_mod._get_monitors_linux_xrandr()
    assert len(mons) == 2
    assert mons[0].is_primary is True
    assert (mons[0].left, mons[0].top, mons[0].width, mons[0].height) == (0, 0, 1920, 1080)
    assert mons[1].is_primary is False
    assert (mons[1].left, mons[1].top, mons[1].width, mons[1].height) == (-1920, 0, 1920, 1080)


# ---------------------------------------------------------------------------
# Live Windows Screen Capture & Region Capture tests
# ---------------------------------------------------------------------------


def test_live_full_screen_capture() -> None:
    with ScreenCapturer() as capturer:
        allowed, detail = capturer.check_permissions()
        assert allowed is True
        assert detail

        # First call captures live screen (or triggers fallback cooldown if headless desktop)
        frame = capturer.capture_full_screen()
        if frame.capture_ms >= 250.0:
            # Measure steady-state warm capture latency after one-time desktop/GDI initialization
            frame = capturer.capture_full_screen()

        assert isinstance(frame, CaptureFrame)
        assert isinstance(frame.image, np.ndarray)
        assert frame.image.dtype == np.uint8
        assert frame.image.ndim == 3
        assert frame.image.shape[2] == 3
        assert frame.image.flags["C_CONTIGUOUS"] is True
        assert frame.width > 0
        assert frame.height > 0
        assert frame.image.shape == (frame.height, frame.width, 3)
        assert frame.capture_ms < 250.0, f"Expected capture_ms < 250ms, got {frame.capture_ms}ms ({frame.backend})"
        assert frame.backend == capturer.active_backend_name()
        assert len(frame.monitors) >= 1


def test_live_region_capture_exact_subrect() -> None:
    with ScreenCapturer() as capturer:
        full = capturer.capture_full_screen()
        sub_w = min(320, max(16, full.width // 4))
        sub_h = min(200, max(16, full.height // 4))
        offset_x = min(40, max(0, full.width - sub_w))
        offset_y = min(50, max(0, full.height - sub_h))
        bbox = BoundingBox(
            x=full.origin_x + offset_x,
            y=full.origin_y + offset_y,
            width=sub_w,
            height=sub_h,
        )

        region = capturer.capture_region(bbox)
        assert region.origin_x == bbox.x
        assert region.origin_y == bbox.y
        assert region.width == bbox.width
        assert region.height == bbox.height
        assert region.image.shape == (bbox.height, bbox.width, 3)
        assert region.image.dtype == np.uint8
        assert region.image.flags["C_CONTIGUOUS"] is True

        # Zero-sized or out-of-bounds bbox raises deterministic ValueError
        with pytest.raises(ValueError):
            capturer.capture_region(BoundingBox(x=full.origin_x, y=full.origin_y, width=0, height=50))
        with pytest.raises(ValueError):
            capturer.capture_region(
                BoundingBox(
                    x=full.origin_x + full.width + 5000,
                    y=full.origin_y + full.height + 5000,
                    width=100,
                    height=100,
                )
            )


def test_thread_local_mss_reuse_per_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    created: list[object] = []

    class _FakeMSS:
        def __init__(self) -> None:
            self.closed = False
            created.append(self)

        def close(self) -> None:
            self.closed = True

    fake_mss_mod = SimpleNamespace(MSS=_FakeMSS, mss=_FakeMSS)
    monkeypatch.setitem(sys.modules, "mss", fake_mss_mod)

    capturer = ScreenCapturer(enable_dpi=False, preferred_backend="mss")
    try:
        main_a = capturer._get_thread_mss()
        main_b = capturer._get_thread_mss()
        assert main_a is main_b

        worker_instances: list[object] = []

        def _worker() -> None:
            w1 = capturer._get_thread_mss()
            w2 = capturer._get_thread_mss()
            assert w1 is w2
            worker_instances.append(w1)
            capturer.close()

        t = threading.Thread(target=_worker)
        t.start()
        t.join(timeout=3.0)

        assert len(worker_instances) == 1
        assert worker_instances[0] is not main_a
        assert len(created) == 2
    finally:
        capturer.close()


# ---------------------------------------------------------------------------
# Mocked macOS Permission Check & screencapture Fallback tests
# ---------------------------------------------------------------------------


def test_macos_permission_check_granted_and_denied(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(capture_mod.sys, "platform", "darwin")
    capturer = ScreenCapturer(enable_dpi=False, preferred_backend="macos_screencapture")

    monkeypatch.setattr(capture_mod, "_cg_preflight_screen_capture_access", lambda: False)
    allowed, msg = capturer.check_permissions()
    assert allowed is False
    assert "Screen Recording" in msg

    monkeypatch.setattr(capture_mod, "_cg_preflight_screen_capture_access", lambda: True)
    allowed2, msg2 = capturer.check_permissions()
    assert allowed2 is True
    assert "granted" in msg2.lower()


def test_macos_screencapture_fallback_full_and_region(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_mon = [
        MonitorInfo(
            index=0,
            left=0,
            top=0,
            width=1440,
            height=900,
            scale_factor=2.0,
            is_primary=True,
            work_left=0,
            work_top=25,
            work_width=1440,
            work_height=875,
        )
    ]
    monkeypatch.setattr(capture_mod.sys, "platform", "darwin")
    monkeypatch.setattr(capture_mod, "get_monitors", lambda: fake_mon)
    monkeypatch.setattr(capture_mod.shutil, "which", lambda name: "/usr/sbin/screencapture" if name == "screencapture" else None)

    invoked_cmds: list[list[str]] = []

    def _fake_run(cmd: list[str], **_kwargs: Any) -> SimpleNamespace:
        invoked_cmds.append(list(cmd))
        out_path = cmd[-1]
        if "-R" in cmd:
            _save_solid_png(out_path, 300, 200, (16, 185, 129))
        else:
            _save_solid_png(out_path, 1440, 900, (11, 15, 23))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(capture_mod.subprocess, "run", _fake_run)

    capturer = ScreenCapturer(enable_dpi=False)
    # Force mss failure so cascade falls back to macos_screencapture
    monkeypatch.setattr(
        capturer,
        "_capture_mss",
        lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("mss unavailable on macOS")),
    )

    full = capturer.capture_full_screen()
    assert full.backend == "macos_screencapture"
    assert capturer.active_backend_name() == "macos_screencapture"
    assert full.image.shape == (900, 1440, 3)
    assert invoked_cmds[-1][:2] == ["/usr/sbin/screencapture", "-x"]

    bbox = BoundingBox(x=100, y=50, width=300, height=200)
    region = capturer.capture_region(bbox)
    assert region.backend == "macos_screencapture"
    assert (region.origin_x, region.origin_y, region.width, region.height) == (100, 50, 300, 200)
    assert invoked_cmds[-1][:4] == ["/usr/sbin/screencapture", "-x", "-R", "100,50,300,200"]
    assert tuple(region.image[0, 0]) == (16, 185, 129)


# ---------------------------------------------------------------------------
# Mocked Linux Wayland Cascade (grim -> spectacle -> gnome-screenshot -> portal)
# ---------------------------------------------------------------------------


def test_wayland_detection_and_permission_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(capture_mod.sys, "platform", "linux")
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("DISPLAY", raising=False)

    assert is_wayland_session() is True

    # With grim installed
    monkeypatch.setattr(capture_mod.shutil, "which", lambda name: "/usr/bin/grim" if name == "grim" else None)
    cap = ScreenCapturer(enable_dpi=False)
    assert cap.active_backend_name() == "wayland_grim"
    ok, msg = cap.check_permissions()
    assert ok is True and "wayland_grim" in msg

    # With no Wayland capture utility and no DISPLAY
    monkeypatch.setattr(capture_mod.shutil, "which", lambda _name: None)
    ok_none, msg_none = cap.check_permissions()
    assert ok_none is False
    assert "grim" in msg_none


def test_wayland_cascade_grim_and_fallback_to_spectacle_crop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_mon = [
        MonitorInfo(
            index=0,
            left=0,
            top=0,
            width=400,
            height=300,
            scale_factor=1.0,
            is_primary=True,
            work_left=0,
            work_top=0,
            work_width=400,
            work_height=300,
        )
    ]
    monkeypatch.setattr(capture_mod.sys, "platform", "linux")
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setattr(capture_mod, "get_monitors", lambda: fake_mon)

    # 1. grim primary succeeds for both full screen and region
    monkeypatch.setattr(
        capture_mod.shutil,
        "which",
        lambda name: f"/usr/bin/{name}" if name in ("grim", "spectacle") else None,
    )
    seen_cmds: list[list[str]] = []

    def _run_grim_ok(cmd: list[str], **_kwargs: Any) -> SimpleNamespace:
        seen_cmds.append(list(cmd))
        out_path = cmd[-1]
        if "-g" in cmd:
            _save_solid_png(out_path, 120, 80, (34, 211, 238))
        else:
            _save_solid_png(out_path, 400, 300, (10, 20, 30))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(capture_mod.subprocess, "run", _run_grim_ok)
    cap = ScreenCapturer(enable_dpi=False)

    full = cap.capture_full_screen()
    assert full.backend == "wayland_grim"
    assert full.image.shape == (300, 400, 3)

    reg = cap.capture_region(BoundingBox(x=10, y=20, width=120, height=80))
    assert reg.backend == "wayland_grim"
    assert seen_cmds[-1][:3] == ["/usr/bin/grim", "-g", "10,20 120x80"]
    assert reg.image.shape == (80, 120, 3)

    # 2. grim fails -> cascades automatically to spectacle -b -n -o <file> and crops exact region
    gradient_ref: dict[str, np.ndarray] = {}

    def _run_grim_fail_spectacle_ok(cmd: list[str], **_kwargs: Any) -> SimpleNamespace:
        seen_cmds.append(list(cmd))
        if cmd[0].endswith("grim"):
            return SimpleNamespace(returncode=1, stdout="", stderr="compositor lacks wlr-screencopy")
        if cmd[0].endswith("spectacle"):
            assert cmd[1:4] == ["-b", "-n", "-o"]
            gradient_ref["full"] = _save_gradient_png(cmd[4], 400, 300)
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        return SimpleNamespace(returncode=1, stdout="", stderr="unexpected")

    monkeypatch.setattr(capture_mod.subprocess, "run", _run_grim_fail_spectacle_ok)
    bbox = BoundingBox(x=100, y=50, width=80, height=60)
    cropped = cap.capture_region(bbox)
    assert cropped.backend == "wayland_spectacle"
    assert cap.active_backend_name() == "wayland_spectacle"
    assert (cropped.origin_x, cropped.origin_y, cropped.width, cropped.height) == (100, 50, 80, 60)
    expected_slice = gradient_ref["full"][50:110, 100:180]
    assert np.array_equal(cropped.image, expected_slice)


def test_wayland_cascade_gnome_screenshot_and_portal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_mon = [
        MonitorInfo(
            index=0,
            left=0,
            top=0,
            width=320,
            height=240,
            scale_factor=1.0,
            is_primary=True,
            work_left=0,
            work_top=0,
            work_width=320,
            work_height=240,
        )
    ]
    monkeypatch.setattr(capture_mod.sys, "platform", "linux")
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setattr(capture_mod, "get_monitors", lambda: fake_mon)

    # A. Only gnome-screenshot available
    monkeypatch.setattr(
        capture_mod.shutil,
        "which",
        lambda name: "/usr/bin/gnome-screenshot" if name == "gnome-screenshot" else None,
    )

    def _run_gnome(cmd: list[str], **_kwargs: Any) -> SimpleNamespace:
        assert cmd[:2] == ["/usr/bin/gnome-screenshot", "-f"]
        _save_solid_png(cmd[2], 320, 240, (245, 158, 11))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(capture_mod.subprocess, "run", _run_gnome)
    cap = ScreenCapturer(enable_dpi=False)
    frame_gnome = cap.capture_full_screen()
    assert frame_gnome.backend == "wayland_gnome_screenshot"
    assert frame_gnome.image.shape == (240, 320, 3)

    # B. gnome-screenshot fails -> falls back to xdg-desktop-portal URI
    monkeypatch.setattr(
        capture_mod.subprocess,
        "run",
        lambda *_a, **_kw: SimpleNamespace(returncode=1, stdout="", stderr="denied"),
    )
    portal_img = tmp_path / "portal_shot.png"
    _save_solid_png(portal_img, 320, 240, (99, 102, 241))
    monkeypatch.setattr(cap, "_request_xdg_portal_screenshot_uri", lambda: portal_img.as_uri())

    frame_portal = cap.capture_full_screen()
    assert frame_portal.backend == "wayland_portal"
    assert frame_portal.image.shape == (240, 320, 3)
    assert tuple(frame_portal.image[0, 0]) == (99, 102, 241)
    assert not portal_img.exists()  # cleaned up after read

    # C. Every backend fails -> raises CaptureError
    monkeypatch.setattr(cap, "_request_xdg_portal_screenshot_uri", lambda: None)
    with pytest.raises(CaptureError):
        cap.capture_full_screen()
