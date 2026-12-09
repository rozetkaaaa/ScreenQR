"""Comprehensive unit, edge-case, and latency tests for ScreenQR decoder & preprocessing."""

from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
import pytest
import qrcode

from screenqr.contracts import CaptureFrame, Point
from screenqr.core.decoder import QRDecoder, _bbox_iou
from screenqr.core.preprocess import (
    enhance_contrast_clahe,
    extract_cursor_roi,
    generate_overlapping_tiles,
    invert_image,
    to_grayscale,
    upscale_image,
)


def _make_qr_rgb(
    text: str,
    size: int = 240,
    border: int = 4,
    fill_color: str | tuple[int, int, int] = "black",
    back_color: str | tuple[int, int, int] = "white",
    resample: Image.Resampling = Image.Resampling.NEAREST,
) -> np.ndarray:
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=border,
    )
    qr.add_data(text)
    qr.make(fit=True)
    pil_img = qr.make_image(fill_color=fill_color, back_color=back_color).convert("RGB")
    if size is not None:
        pil_img = pil_img.resize((size, size), resample)
    return np.ascontiguousarray(np.asarray(pil_img, dtype=np.uint8))


def _paste_on_canvas(
    canvas: np.ndarray,
    patch: np.ndarray,
    x: int,
    y: int,
) -> tuple[int, int, int, int]:
    ph, pw = patch.shape[:2]
    canvas[y : y + ph, x : x + pw] = patch
    return x, y, pw, ph


def _rotate_patch(
    patch: np.ndarray,
    angle_deg: float,
    bg_color: tuple[int, int, int] = (255, 255, 255),
) -> np.ndarray:
    pil = Image.fromarray(patch, mode="RGB")
    rotated = pil.rotate(
        angle_deg,
        resample=Image.Resampling.BICUBIC,
        expand=True,
        fillcolor=bg_color,
    )
    return np.ascontiguousarray(np.asarray(rotated, dtype=np.uint8))


@pytest.fixture(scope="module")
def decoder() -> QRDecoder:
    return QRDecoder()


# ---------------------------------------------------------------------------
# Preprocessing unit tests
# ---------------------------------------------------------------------------


def test_preprocess_helpers_behavior() -> None:
    rgb = np.zeros((100, 120, 3), dtype=np.uint8)
    rgb[:, :, 0] = 200
    gray = to_grayscale(rgb)
    assert gray.shape == (100, 120)
    assert gray.dtype == np.uint8
    assert gray.flags["C_CONTIGUOUS"]
    assert 50 <= int(gray[0, 0]) <= 70  # ~0.299 * 200

    rgba = np.full((60, 80, 4), 128, dtype=np.uint8)
    assert to_grayscale(rgba).shape == (60, 80)
    assert to_grayscale(gray).shape == (100, 120)

    inv = invert_image(gray)
    assert int(inv[0, 0]) == 255 - int(gray[0, 0])

    clahe = enhance_contrast_clahe(gray)
    assert clahe.shape == gray.shape
    assert clahe.dtype == np.uint8

    up = upscale_image(gray, scale=2.0)
    assert up.shape == (200, 240)
    with pytest.raises(ValueError):
        upscale_image(gray, scale=0.0)

    # Cursor ROI centered and edge-clamped
    large = np.zeros((1080, 1920), dtype=np.uint8)
    roi_center, ox, oy = extract_cursor_roi(large, (960, 540), box_size=640)
    assert roi_center.shape == (640, 640)
    assert (ox, oy) == (640, 220)

    roi_tl, ox_tl, oy_tl = extract_cursor_roi(large, (15, 20), box_size=640)
    assert roi_tl.shape == (640, 640)
    assert (ox_tl, oy_tl) == (0, 0)

    roi_br, ox_br, oy_br = extract_cursor_roi(large, (1915, 1075), box_size=640)
    assert roi_br.shape == (640, 640)
    assert (ox_br, oy_br) == (1280, 440)

    # Overlapping 2x2 tiles on 4K canvas
    canvas_4k = np.zeros((2160, 3840), dtype=np.uint8)
    tiles = generate_overlapping_tiles(canvas_4k, rows=2, cols=2, overlap=0.15)
    assert len(tiles) == 4
    # Verify tiles overlap across center seam (x=1920, y=1080)
    t00, x00, y00 = tiles[0]
    t01, x01, y01 = tiles[1]
    t10, x10, y10 = tiles[2]
    assert x00 == 0 and (x00 + t00.shape[1]) > 1920
    assert x01 < 1920 and (x01 + t01.shape[1]) == 3840
    assert y00 == 0 and (y00 + t00.shape[0]) > 1080
    assert y10 < 1080 and (y10 + t10.shape[0]) == 2160


# ---------------------------------------------------------------------------
# 12+ Synthetic QR Decoder Cases
# ---------------------------------------------------------------------------


def test_case01_normal_qr_1080p(decoder: QRDecoder) -> None:
    payload = "https://screenqr.example.com/docs?ref=fast"
    canvas = np.full((1080, 1920, 3), 245, dtype=np.uint8)
    px, py, pw, ph = _paste_on_canvas(canvas, _make_qr_rgb(payload, size=260), 620, 340)

    detections, elapsed_ms = decoder.decode_image(canvas)
    assert elapsed_ms >= 0.0
    assert len(detections) == 1
    det = detections[0]
    assert det.raw_text == payload
    assert det.raw_bytes == payload.encode("utf-8")
    assert det.decoder_stage == "zxing_fast"
    assert len(det.polygon) == 4
    assert px <= det.bbox.x <= px + 60
    assert py <= det.bbox.y <= py + 60
    assert det.bbox.right <= px + pw
    assert det.bbox.bottom <= py + ph


def test_case02_inverted_dark_mode_qr(decoder: QRDecoder) -> None:
    payload = "WIFI:T:WPA;S:DarkGlassStudio;P:Emerald#2026;;"
    canvas = np.full((1080, 1920, 3), 15, dtype=np.uint8)
    dark_qr = _make_qr_rgb(
        payload,
        size=250,
        fill_color=(248, 250, 252),
        back_color=(11, 15, 23),
    )
    _paste_on_canvas(canvas, dark_qr, 820, 400)

    detections, _ = decoder.decode_image(canvas)
    assert len(detections) == 1
    assert detections[0].raw_text == payload


def test_case03_mixed_normal_and_dark_mode_same_frame(decoder: QRDecoder) -> None:
    url_payload = "https://example.org/mixed-normal"
    wifi_payload = "WIFI:T:WPA;S:NightOwl;P:pass12345;;"
    canvas = np.full((1080, 1920, 3), 120, dtype=np.uint8)
    _paste_on_canvas(canvas, _make_qr_rgb(url_payload, size=240), 220, 300)
    _paste_on_canvas(
        canvas,
        _make_qr_rgb(wifi_payload, size=240, fill_color="white", back_color="black"),
        1120,
        300,
    )

    detections, _ = decoder.decode_image(canvas)
    texts = {d.raw_text for d in detections}
    assert texts == {url_payload, wifi_payload}


def test_case04_tiny_48px_qr_on_4k_canvas(decoder: QRDecoder) -> None:
    payload = "https://tiny.4k/ok"
    canvas_4k = np.full((2160, 3840, 3), 240, dtype=np.uint8)
    tiny_qr = _make_qr_rgb(payload, size=48, border=2)
    # Place directly across the 4K center seam to test overlap & high-res handling
    px, py, pw, ph = _paste_on_canvas(canvas_4k, tiny_qr, 1896, 1056)

    detections, _ = decoder.decode_image(canvas_4k)
    assert len(detections) == 1
    det = detections[0]
    assert det.raw_text == payload
    assert px - 5 <= det.bbox.x <= px + pw
    assert py - 5 <= det.bbox.y <= py + ph


def test_case05_tiny_antialiased_qr_cursor_roi_rescue(decoder: QRDecoder) -> None:
    payload = "https://roi.test/48px"
    canvas_4k = np.full((2160, 3840, 3), 235, dtype=np.uint8)
    # Smoothly downsampled 48px QR with slight blur to simulate tiny HiDPI UI icon
    tiny_qr = _make_qr_rgb(
        payload,
        size=48,
        border=2,
        resample=Image.Resampling.BILINEAR,
    )
    px, py, pw, ph = _paste_on_canvas(canvas_4k, tiny_qr, 3100, 1700)
    cursor = Point(px + pw // 2, py + ph // 2)

    detections, _ = decoder.decode_image(canvas_4k, cursor_pos=cursor)
    assert len(detections) >= 1
    assert detections[0].raw_text == payload
    assert detections[0].distance_to_cursor < 40.0


@pytest.mark.parametrize("angle", [15, 45, 90])
def test_case06_07_08_rotated_15_45_90_deg(decoder: QRDecoder, angle: int) -> None:
    payload = f"https://rotated.example.com/angle-{angle}"
    canvas = np.full((1080, 1920, 3), 255, dtype=np.uint8)
    qr = _make_qr_rgb(payload, size=240, border=4)
    rot = _rotate_patch(qr, angle_deg=angle, bg_color=(255, 255, 255))
    rh, rw = rot.shape[:2]
    _paste_on_canvas(canvas, rot, (1920 - rw) // 2, (1080 - rh) // 2)

    detections, _ = decoder.decode_image(canvas)
    assert len(detections) == 1
    assert detections[0].raw_text == payload


def test_case09_gaussian_blur(decoder: QRDecoder) -> None:
    payload = "https://blurred.example.com/gaussian"
    canvas = np.full((1080, 1920, 3), 255, dtype=np.uint8)
    qr = _make_qr_rgb(payload, size=260, border=4)
    blurred = cv2.GaussianBlur(qr, (9, 9), sigmaX=2.2)
    _paste_on_canvas(canvas, blurred, 700, 380)

    detections, _ = decoder.decode_image(canvas)
    assert len(detections) == 1
    assert detections[0].raw_text == payload


def test_case10_low_contrast(decoder: QRDecoder) -> None:
    payload = "https://lowcontrast.example.com/clahe"
    canvas = np.full((1080, 1920, 3), 138, dtype=np.uint8)
    qr = _make_qr_rgb(payload, size=260, border=4)
    # Narrow 22-level gray range (116 vs 138)
    low_c = np.where(qr < 128, 116, 138).astype(np.uint8)
    _paste_on_canvas(canvas, low_c, 740, 360)

    detections, _ = decoder.decode_image(canvas)
    assert len(detections) == 1
    assert detections[0].raw_text == payload


def test_case11_four_multi_qr_simultaneous_and_cursor_sorting(decoder: QRDecoder) -> None:
    items = [
        ("https://q1.example.com/tl", 140, 100),
        ("https://q2.example.com/tr", 1460, 100),
        ("https://q3.example.com/bl", 140, 720),
        ("https://q4.example.com/br", 1460, 720),
    ]
    canvas = np.full((1080, 1920, 3), 250, dtype=np.uint8)
    for text, x, y in items:
        _paste_on_canvas(canvas, _make_qr_rgb(text, size=220), x, y)

    # Place cursor right over bottom-left QR (#3)
    cursor = Point(250, 830)
    detections, _ = decoder.decode_image(canvas, cursor_pos=cursor)

    assert len(detections) == 4
    assert {d.raw_text for d in detections} == {t for t, _, _ in items}
    # Closest QR must be sorted first, and distances strictly non-decreasing
    assert detections[0].raw_text == "https://q3.example.com/bl"
    distances = [d.distance_to_cursor for d in detections]
    assert distances == sorted(distances)
    assert distances[0] < 30.0
    assert distances[-1] > 1000.0


def test_case12_cyrillic_utf8_payload(decoder: QRDecoder) -> None:
    payload = "ST00012|Name=ООО Ромашка|Sum=150000|Purpose=Оплата заказа №42 — Привет, мир!"
    canvas = np.full((1080, 1920, 3), 255, dtype=np.uint8)
    _paste_on_canvas(canvas, _make_qr_rgb(payload, size=320, border=4), 600, 300)

    detections, _ = decoder.decode_image(canvas)
    assert len(detections) == 1
    assert detections[0].raw_text == payload
    assert detections[0].raw_bytes == payload.encode("utf-8")


def test_case13_virtual_screen_negative_origin_offset(decoder: QRDecoder) -> None:
    payload = "https://multimonitor.example.com/left-display"
    canvas = np.full((1080, 1920, 3), 245, dtype=np.uint8)
    local_x, local_y, qr_size = 400, 300, 240
    _paste_on_canvas(canvas, _make_qr_rgb(payload, size=qr_size), local_x, local_y)

    frame = CaptureFrame(
        image=canvas,
        origin_x=-1920,
        origin_y=0,
        width=1920,
        height=1080,
        backend="synthetic",
    )
    expected_center_x = -1920 + local_x + qr_size // 2  # -1400
    expected_center_y = local_y + qr_size // 2  # 420
    cursor = Point(expected_center_x + 30, expected_center_y - 40)

    detections, _ = decoder.decode_frame(frame, cursor_pos=cursor)
    assert len(detections) == 1
    det = detections[0]
    assert det.raw_text == payload
    assert det.bbox.x < 0
    assert all(p.x < 0 for p in det.polygon)
    assert -1920 + local_x <= det.bbox.x <= -1920 + local_x + 60
    assert local_y <= det.bbox.y <= local_y + 60
    # Euclidean distance from cursor (+30, -40) -> ~50px
    expected_dist = math.hypot(det.bbox.center.x - cursor.x, det.bbox.center.y - cursor.y)
    assert math.isclose(det.distance_to_cursor, expected_dist, abs_tol=1e-6)
    assert 35.0 <= det.distance_to_cursor <= 65.0


def test_case14_deduplication_deep_and_distinct_duplicates(decoder: QRDecoder) -> None:
    payload = "https://duplicate.example.com/same"
    canvas = np.full((1080, 1920, 3), 255, dtype=np.uint8)
    _paste_on_canvas(canvas, _make_qr_rgb(payload, size=240), 200, 350)
    _paste_on_canvas(canvas, _make_qr_rgb(payload, size=240), 1300, 350)

    # deep=True executes all stages; overlapping hits on the same QR must collapse to 1 each,
    # while two spatially distinct copies of the same text (IoU == 0) must both remain.
    detections, _ = decoder.decode_image(canvas, deep=True)
    assert len(detections) == 2
    assert all(d.raw_text == payload for d in detections)
    assert _bbox_iou(detections[0].bbox, detections[1].bbox) == 0.0


def test_case15_decode_file_png_rgba_and_missing(decoder: QRDecoder, tmp_path: Path) -> None:
    payload = "https://filetest.example.com/png"
    qr_rgb = _make_qr_rgb(payload, size=260, border=4)
    png_path = tmp_path / "sample_qr.png"
    Image.fromarray(qr_rgb, mode="RGB").save(png_path)

    detections, _ = decoder.decode_file(png_path)
    assert len(detections) == 1
    assert detections[0].raw_text == payload

    # Transparent RGBA PNG (black modules on transparent background)
    rgba = np.zeros((260, 260, 4), dtype=np.uint8)
    is_dark = qr_rgb[:, :, 0] < 128
    rgba[is_dark] = [0, 0, 0, 255]
    rgba[~is_dark] = [0, 0, 0, 0]
    rgba_path = tmp_path / "transparent_qr.png"
    Image.fromarray(rgba, mode="RGBA").save(rgba_path)

    rgba_dets, _ = decoder.decode_file(rgba_path)
    assert len(rgba_dets) == 1
    assert rgba_dets[0].raw_text == payload

    with pytest.raises(FileNotFoundError):
        decoder.decode_file(tmp_path / "does_not_exist.png")


def test_case16_empty_and_blank_frames(decoder: QRDecoder) -> None:
    dets_empty, _ = decoder.decode_image(np.empty((0, 0, 3), dtype=np.uint8))
    assert dets_empty == []

    blank = np.full((720, 1280, 3), 240, dtype=np.uint8)
    dets_blank, _ = decoder.decode_image(blank)
    assert dets_blank == []


def test_case17_speed_1080p_under_80ms(decoder: QRDecoder) -> None:
    payload = "https://benchmark.screenqr.dev/fast-path"
    canvas = np.full((1080, 1920, 3), 245, dtype=np.uint8)
    _paste_on_canvas(canvas, _make_qr_rgb(payload, size=250), 820, 410)
    frame = CaptureFrame(
        image=canvas,
        origin_x=0,
        origin_y=0,
        width=1920,
        height=1080,
        backend="synthetic",
    )

    # Warm-up run
    warm_dets, _ = decoder.decode_frame(frame, cursor_pos=Point(945, 535))
    assert len(warm_dets) == 1

    timings: list[float] = []
    for _ in range(5):
        dets, ms = decoder.decode_frame(frame, cursor_pos=Point(945, 535))
        assert len(dets) == 1
        assert dets[0].raw_text == payload
        timings.append(ms)

    median_ms = sorted(timings)[len(timings) // 2]
    assert median_ms < 80.0, f"Expected 1080p decode < 80ms, got median {median_ms:.2f}ms (runs={timings})"
