"""Ultra-fast multi-stage QR code decoder for ScreenQR.

Pipeline overview:
  - Stage 1 (``zxing_fast``): Full-frame ``zxingcpp.read_barcodes`` restricted to
    QRCode / MicroQRCode / RMQRCode with rotation, downscale, and inversion enabled.
    Runs completely ``cv2``-free directly on contiguous RGB/RGBA/gray uint8 buffers.
    Typical 1080p latency: ~10-20 ms with zero OpenCV memory overhead.
  - Stage 2 (``zxing_inverted``, ``opencv_aruco``, ``opencv_std``): Runs when Stage 1
    finds nothing (or when ``deep=True``). First tries pure-NumPy inversion via
    zxing-cpp (still ``cv2``-free), then lazily imports ``cv2`` via ``_ensure_cv2()``
    for CLAHE contrast enhancement, unsharp sharpening, and ``cv2.QRCodeDetectorAruco``
    / ``cv2.QRCodeDetector`` rescue passes.
  - Stage 3 (``cursor_roi``, ``tiled_4k``, ``region_upscale``): Runs when still empty
    (or when ``deep=True``). Prioritizes a 2x-upscaled 640x640 ROI centered on the
    cursor, then scans 2x-upscaled 2x2 overlapping tiles (15% overlap) across large
    frames (or 2x/3x whole-image upscale for small snipped regions).

All returned ``QRDetection`` bounding boxes and polygons are strictly expressed in
virtual screen coordinates (``origin_x + local_x``, ``origin_y + local_y``).
"""

from __future__ import annotations

import math
import sys
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import zxingcpp

from screenqr.contracts import BoundingBox, CaptureFrame, Point, QRDetection

_cv2_module: Any = None
_cv2_checked: bool = False
_cv2_lock = threading.Lock()


def _ensure_cv2() -> Any | None:
    """Lazily import OpenCV (``cv2``) only when Stage 2/3 rescue requires it."""
    global _cv2_module, _cv2_checked
    existing = sys.modules.get("cv2")
    if existing is not None:
        _cv2_module = existing
        _cv2_checked = True
        return existing
    if _cv2_checked:
        return _cv2_module
    with _cv2_lock:
        existing = sys.modules.get("cv2")
        if existing is not None:
            _cv2_module = existing
            _cv2_checked = True
            return existing
        if _cv2_checked:
            return _cv2_module
        try:
            import cv2 as _imported_cv2  # type: ignore[import-not-found]

            _cv2_module = _imported_cv2
        except Exception:
            _cv2_module = None
        _cv2_checked = True
        return _cv2_module


def _prepare_stage1_buffer(image: np.ndarray) -> np.ndarray:
    """Normalize input array to a contiguous uint8 2D/3D buffer for zxing-cpp without cv2."""
    if image is None or image.size == 0:
        return np.empty((0, 0), dtype=np.uint8)

    arr = image if image.dtype == np.uint8 else np.clip(image, 0, 255).astype(np.uint8)

    if arr.ndim == 2:
        return np.ascontiguousarray(arr)

    if arr.ndim == 3:
        channels = arr.shape[2]
        if channels == 1:
            return np.ascontiguousarray(arr[:, :, 0])
        if channels in (3, 4):
            return np.ascontiguousarray(arr)
        return np.ascontiguousarray(arr[:, :, :3])

    raise ValueError(f"Unsupported image shape for QR decode: {image.shape}")


def _to_grayscale_fast(image: np.ndarray) -> np.ndarray:
    """Convert RGB/RGBA/gray uint8 array to contiguous 2D uint8 grayscale without importing cv2."""
    if image is None or image.size == 0:
        return np.empty((0, 0), dtype=np.uint8)

    img = image if image.dtype == np.uint8 else np.clip(image, 0, 255).astype(np.uint8)

    if img.ndim == 2:
        return np.ascontiguousarray(img)

    if img.ndim == 3:
        channels = img.shape[2]
        if channels == 1:
            return np.ascontiguousarray(img[:, :, 0])

        # Opportunistically use cv2 ONLY if it is already loaded in sys.modules
        cv2_mod = sys.modules.get("cv2")
        if cv2_mod is not None:
            if channels == 3:
                return np.ascontiguousarray(cv2_mod.cvtColor(img, cv2_mod.COLOR_RGB2GRAY))
            if channels == 4:
                return np.ascontiguousarray(cv2_mod.cvtColor(img, cv2_mod.COLOR_RGBA2GRAY))
            return np.ascontiguousarray(cv2_mod.cvtColor(img[:, :, :3], cv2_mod.COLOR_RGB2GRAY))

        # Pure Pillow C-accelerated ITU-R 601-2 luminance conversion (zero cv2)
        from PIL import Image

        if channels == 3:
            pil_gray = Image.fromarray(img, mode="RGB").convert("L")
        elif channels == 4:
            pil_gray = Image.fromarray(img, mode="RGBA").convert("L")
        else:
            pil_gray = Image.fromarray(np.ascontiguousarray(img[:, :, :3]), mode="RGB").convert("L")
        return np.ascontiguousarray(np.asarray(pil_gray, dtype=np.uint8))

    raise ValueError(f"Unsupported image shape for grayscale conversion: {image.shape}")


def _invert_fast(img: np.ndarray) -> np.ndarray:
    """Invert uint8 pixel intensities (255 - pixel) using pure NumPy SIMD (zero cv2)."""
    if img is None or img.size == 0:
        return np.empty((0, 0), dtype=np.uint8)
    arr = img if img.dtype == np.uint8 else np.clip(img, 0, 255).astype(np.uint8)
    return np.ascontiguousarray(np.bitwise_not(arr))


def _enhance_contrast_clahe_lazy(
    gray: np.ndarray,
    cv2_mod: Any | None,
    clip_limit: float = 3.0,
    tile_grid_size: tuple[int, int] = (8, 8),
) -> np.ndarray:
    """Apply CLAHE using lazily loaded OpenCV (or return gray unchanged if cv2 unavailable)."""
    if gray is None or gray.size == 0:
        return np.empty((0, 0), dtype=np.uint8)
    if cv2_mod is None:
        return np.ascontiguousarray(gray)
    clahe = cv2_mod.createCLAHE(clipLimit=float(clip_limit), tileGridSize=tile_grid_size)
    return np.ascontiguousarray(clahe.apply(gray))


def _upscale_fast(
    img: np.ndarray,
    scale: float = 2.0,
    *,
    cv2_mod: Any | None = None,
    linear: bool = False,
) -> np.ndarray:
    """Resize grayscale image by ``scale`` using cv2 when available, else Pillow."""
    if scale <= 0:
        raise ValueError(f"scale must be positive, got {scale}")
    if img is None or img.size == 0:
        return np.empty((0, 0), dtype=np.uint8)
    if abs(scale - 1.0) < 1e-6:
        return np.ascontiguousarray(img)

    h, w = img.shape[:2]
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))

    if cv2_mod is None:
        cv2_mod = sys.modules.get("cv2")

    if cv2_mod is not None:
        if linear:
            interp = cv2_mod.INTER_LINEAR
        else:
            interp = cv2_mod.INTER_CUBIC if scale > 1.0 else cv2_mod.INTER_AREA
        return np.ascontiguousarray(cv2_mod.resize(img, (new_w, new_h), interpolation=interp))

    from PIL import Image

    resample = Image.Resampling.BILINEAR if linear else Image.Resampling.BICUBIC
    resized = Image.fromarray(img).resize((new_w, new_h), resample=resample)
    return np.ascontiguousarray(np.asarray(resized, dtype=np.uint8))


def _extract_cursor_roi(
    img: np.ndarray,
    local_cursor: tuple[int, int],
    box_size: int = 640,
) -> tuple[np.ndarray, int, int]:
    """Extract a clamped square ROI around ``local_cursor`` (x, y) in image coordinates."""
    if img is None or img.size == 0:
        return np.empty((0, 0), dtype=np.uint8), 0, 0

    h, w = img.shape[:2]
    eff_w = min(max(1, int(box_size)), w)
    eff_h = min(max(1, int(box_size)), h)

    cx = max(0, min(w - 1, int(round(local_cursor[0]))))
    cy = max(0, min(h - 1, int(round(local_cursor[1]))))

    x0 = max(0, min(w - eff_w, cx - eff_w // 2))
    y0 = max(0, min(h - eff_h, cy - eff_h // 2))

    roi = np.ascontiguousarray(img[y0 : y0 + eff_h, x0 : x0 + eff_w])
    return roi, x0, y0


def _generate_overlapping_tiles(
    img: np.ndarray,
    rows: int = 2,
    cols: int = 2,
    overlap: float = 0.15,
) -> list[tuple[np.ndarray, int, int]]:
    """Split ``img`` into a ``rows x cols`` grid of overlapping tiles (pure NumPy)."""
    if img is None or img.size == 0:
        return []

    h, w = img.shape[:2]
    rows = max(1, int(rows))
    cols = max(1, int(cols))
    clamped_overlap = max(0.0, min(0.49, float(overlap)))

    base_h = h / rows
    base_w = w / cols
    pad_y = int(round(base_h * clamped_overlap))
    pad_x = int(round(base_w * clamped_overlap))

    tiles: list[tuple[np.ndarray, int, int]] = []
    for r in range(rows):
        y0 = max(0, int(round(r * base_h)) - (pad_y if r > 0 else 0))
        y1 = min(h, int(round((r + 1) * base_h)) + (pad_y if r < rows - 1 else 0))
        if y1 <= y0:
            y0, y1 = 0, h

        for c in range(cols):
            x0 = max(0, int(round(c * base_w)) - (pad_x if c > 0 else 0))
            x1 = min(w, int(round((c + 1) * base_w)) + (pad_x if c < cols - 1 else 0))
            if x1 <= x0:
                x0, x1 = 0, w

            tile = np.ascontiguousarray(img[y0:y1, x0:x1])
            tiles.append((tile, x0, y0))

    return tiles


def _build_qr_formats() -> Any:
    """Build zxingcpp QR-only format set compatible across zxing-cpp 2.2+ and 3.x."""
    qr_formats = [
        zxingcpp.BarcodeFormat.QRCode,
        zxingcpp.BarcodeFormat.MicroQRCode,
        zxingcpp.BarcodeFormat.RMQRCode,
    ]
    try:
        return zxingcpp.BarcodeFormats(qr_formats)
    except Exception:
        try:
            return zxingcpp.BarcodeFormats(*qr_formats)
        except Exception:
            return (
                zxingcpp.BarcodeFormat.QRCode
                | zxingcpp.BarcodeFormat.MicroQRCode
                | zxingcpp.BarcodeFormat.RMQRCode
            )


def _bbox_iou(a: BoundingBox, b: BoundingBox) -> float:
    """Compute Intersection-over-Union between two virtual-screen bounding boxes."""
    ix1 = max(a.x, b.x)
    iy1 = max(a.y, b.y)
    ix2 = min(a.right, b.right)
    iy2 = min(a.bottom, b.bottom)
    iw = max(0, ix2 - ix1)
    ih = max(0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    union = a.area + b.area - inter
    if union <= 0:
        return 0.0
    return inter / union


def _sharpen_unsharp(gray: np.ndarray, cv2_mod: Any | None = None) -> np.ndarray:
    """Apply lightweight unsharp masking to rescue Gaussian-blurred QR codes."""
    if gray.size == 0:
        return gray
    mod = cv2_mod if cv2_mod is not None else _ensure_cv2()
    if mod is None:
        return np.ascontiguousarray(gray)
    blurred = mod.GaussianBlur(gray, (0, 0), sigmaX=2.0)
    sharpened = mod.addWeighted(gray, 1.85, blurred, -0.85, 0)
    return np.ascontiguousarray(sharpened)


def _map_polygon_to_virtual(
    raw_points: list[tuple[float, float]],
    origin_x: int,
    origin_y: int,
    offset_x: int,
    offset_y: int,
    scale: float,
    img_w: int,
    img_h: int,
) -> tuple[list[Point], BoundingBox]:
    """Map sub-image coordinates back into virtual screen coordinates."""
    inv_scale = 1.0 / scale if scale > 0 else 1.0
    polygon: list[Point] = []
    for px, py in raw_points:
        local_x = offset_x + px * inv_scale
        local_y = offset_y + py * inv_scale
        local_x = max(0.0, min(float(img_w), local_x))
        local_y = max(0.0, min(float(img_h), local_y))
        polygon.append(Point(x=origin_x + int(round(local_x)), y=origin_y + int(round(local_y))))

    xs = [p.x for p in polygon]
    ys = [p.y for p in polygon]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    bbox = BoundingBox(
        x=min_x,
        y=min_y,
        width=max(1, max_x - min_x),
        height=max(1, max_y - min_y),
    )
    return polygon, bbox


class QRDecoder:
    """Thread-safe multi-stage QR code decoder with lazy OpenCV loading."""

    def __init__(
        self,
        iou_threshold: float = 0.45,
        cursor_roi_size: int = 640,
        tile_rows: int = 2,
        tile_cols: int = 2,
        tile_overlap: float = 0.15,
    ) -> None:
        self.iou_threshold = float(iou_threshold)
        self.cursor_roi_size = int(cursor_roi_size)
        self.tile_rows = int(tile_rows)
        self.tile_cols = int(tile_cols)
        self.tile_overlap = float(tile_overlap)
        self._formats = _build_qr_formats()
        self._tls = threading.local()

    def _get_cv_detectors(self, cv2_mod: Any | None = None) -> tuple[Any | None, Any | None]:
        """Return thread-local (QRCodeDetectorAruco | None, QRCodeDetector | None)."""
        detectors = getattr(self._tls, "cv_detectors", None)
        if detectors is None:
            mod = cv2_mod if cv2_mod is not None else _ensure_cv2()
            if mod is None:
                detectors = (None, None)
            else:
                aruco = (
                    mod.QRCodeDetectorAruco()
                    if hasattr(mod, "QRCodeDetectorAruco")
                    else None
                )
                std = mod.QRCodeDetector()
                detectors = (aruco, std)
            self._tls.cv_detectors = detectors
        return detectors

    def _decode_zxing(
        self,
        img: np.ndarray,
        stage: str,
        origin_x: int,
        origin_y: int,
        offset_x: int,
        offset_y: int,
        scale: float,
        img_w: int,
        img_h: int,
        *,
        try_rotate: bool = True,
        try_downscale: bool = True,
        try_invert: bool = True,
        binarizer: Any | None = None,
        confidence: float = 1.0,
    ) -> list[QRDetection]:
        if img.size == 0:
            return []

        kwargs: dict[str, Any] = {
            "formats": self._formats,
            "try_rotate": try_rotate,
            "try_downscale": try_downscale,
            "try_invert": try_invert,
        }
        if binarizer is not None:
            kwargs["binarizer"] = binarizer

        try:
            barcodes = zxingcpp.read_barcodes(img, **kwargs)
        except Exception:
            return []

        detections: list[QRDetection] = []
        for bc in barcodes:
            if hasattr(bc, "valid") and not bc.valid:
                continue
            raw_bytes = bytes(bc.bytes) if getattr(bc, "bytes", None) else b""
            raw_text = bc.text if getattr(bc, "text", None) else ""
            if not raw_text and raw_bytes:
                raw_text = raw_bytes.decode("utf-8", errors="replace")
            if not raw_text and not raw_bytes:
                continue
            if not raw_bytes:
                raw_bytes = raw_text.encode("utf-8", errors="replace")

            pos = bc.position
            raw_pts = [
                (float(pos.top_left.x), float(pos.top_left.y)),
                (float(pos.top_right.x), float(pos.top_right.y)),
                (float(pos.bottom_right.x), float(pos.bottom_right.y)),
                (float(pos.bottom_left.x), float(pos.bottom_left.y)),
            ]
            polygon, bbox = _map_polygon_to_virtual(
                raw_pts,
                origin_x=origin_x,
                origin_y=origin_y,
                offset_x=offset_x,
                offset_y=offset_y,
                scale=scale,
                img_w=img_w,
                img_h=img_h,
            )

            fmt = getattr(bc, "format", None)
            symbology = getattr(fmt, "name", None) or str(fmt or "QRCode")

            detections.append(
                QRDetection(
                    raw_text=raw_text,
                    raw_bytes=raw_bytes,
                    symbology=symbology,
                    bbox=bbox,
                    polygon=polygon,
                    decoder_stage=stage,
                    confidence=confidence,
                    distance_to_cursor=0.0,
                )
            )
        return detections

    def _decode_opencv(
        self,
        detector: Any,
        img: np.ndarray,
        stage: str,
        origin_x: int,
        origin_y: int,
        offset_x: int,
        offset_y: int,
        scale: float,
        img_w: int,
        img_h: int,
        confidence: float = 0.88,
    ) -> list[QRDetection]:
        if detector is None or img.size == 0:
            return []

        h, w = img.shape[:2]
        if h < 16 or w < 16:
            return []

        cv2_mod = _ensure_cv2()
        cv2_err: type[BaseException] = getattr(cv2_mod, "error", Exception) if cv2_mod is not None else Exception

        detections: list[QRDetection] = []
        try:
            ok, decoded_infos, points, _ = detector.detectAndDecodeMulti(img)
        except cv2_err:
            ok, decoded_infos, points = False, None, None

        if ok and decoded_infos and points is not None:
            pts_arr = np.asarray(points, dtype=np.float64)
            if pts_arr.ndim == 2 and pts_arr.shape == (4, 2):
                pts_arr = pts_arr[np.newaxis, :, :]
            elif pts_arr.ndim == 4 and pts_arr.shape[1] == 1:
                pts_arr = pts_arr[:, 0, :, :]

            if pts_arr.ndim == 3 and pts_arr.shape[1:] == (4, 2):
                for idx, text in enumerate(decoded_infos):
                    if not text or idx >= pts_arr.shape[0]:
                        continue
                    quad = pts_arr[idx]
                    raw_pts = [(float(quad[i, 0]), float(quad[i, 1])) for i in range(4)]
                    polygon, bbox = _map_polygon_to_virtual(
                        raw_pts,
                        origin_x=origin_x,
                        origin_y=origin_y,
                        offset_x=offset_x,
                        offset_y=offset_y,
                        scale=scale,
                        img_w=img_w,
                        img_h=img_h,
                    )
                    detections.append(
                        QRDetection(
                            raw_text=text,
                            raw_bytes=text.encode("utf-8", errors="replace"),
                            symbology="QRCode",
                            bbox=bbox,
                            polygon=polygon,
                            decoder_stage=stage,
                            confidence=confidence,
                            distance_to_cursor=0.0,
                        )
                    )

        # Fallback to single-QR API if multi returned empty
        if not detections:
            try:
                text, single_pts, _ = detector.detectAndDecode(img)
            except cv2_err:
                text, single_pts = "", None

            if text and single_pts is not None:
                pts_arr = np.asarray(single_pts, dtype=np.float64).reshape(-1, 2)
                if pts_arr.shape[0] >= 4:
                    raw_pts = [(float(pts_arr[i, 0]), float(pts_arr[i, 1])) for i in range(4)]
                    polygon, bbox = _map_polygon_to_virtual(
                        raw_pts,
                        origin_x=origin_x,
                        origin_y=origin_y,
                        offset_x=offset_x,
                        offset_y=offset_y,
                        scale=scale,
                        img_w=img_w,
                        img_h=img_h,
                    )
                    detections.append(
                        QRDetection(
                            raw_text=text,
                            raw_bytes=text.encode("utf-8", errors="replace"),
                            symbology="QRCode",
                            bbox=bbox,
                            polygon=polygon,
                            decoder_stage=stage,
                            confidence=confidence,
                            distance_to_cursor=0.0,
                        )
                    )

        return detections

    def _deduplicate_and_sort(
        self,
        detections: list[QRDetection],
        cursor_pos: Point | None,
    ) -> list[QRDetection]:
        """Deduplicate by (raw_text, IoU > threshold) and sort by cursor distance."""
        kept: list[QRDetection] = []
        for det in detections:
            merged = False
            for idx, existing in enumerate(kept):
                if (
                    det.raw_text == existing.raw_text
                    and _bbox_iou(det.bbox, existing.bbox) > self.iou_threshold
                ):
                    if det.confidence > existing.confidence:
                        kept[idx] = det
                    merged = True
                    break
            if not merged:
                kept.append(det)

        final: list[QRDetection] = []
        for det in kept:
            if cursor_pos is not None:
                dist = float(
                    math.hypot(
                        det.bbox.center.x - cursor_pos.x,
                        det.bbox.center.y - cursor_pos.y,
                    )
                )
            else:
                dist = 0.0

            final.append(
                QRDetection(
                    raw_text=det.raw_text,
                    raw_bytes=det.raw_bytes,
                    symbology=det.symbology,
                    bbox=det.bbox,
                    polygon=det.polygon,
                    decoder_stage=det.decoder_stage,
                    confidence=det.confidence,
                    distance_to_cursor=dist,
                )
            )

        if cursor_pos is not None:
            final.sort(key=lambda d: (d.distance_to_cursor, d.bbox.y, d.bbox.x))
        else:
            final.sort(key=lambda d: (d.bbox.y, d.bbox.x, d.raw_text))

        return final

    def decode_image(
        self,
        image: np.ndarray,
        origin_x: int = 0,
        origin_y: int = 0,
        cursor_pos: Point | None = None,
        deep: bool = False,
        fast_only: bool = False,
    ) -> tuple[list[QRDetection], float]:
        """Run the multi-stage QR decode pipeline on a NumPy image array."""
        t0 = time.perf_counter()

        if image is None or image.size == 0:
            return [], (time.perf_counter() - t0) * 1000.0

        fast_buf = _prepare_stage1_buffer(image)
        if fast_buf.size == 0:
            return [], (time.perf_counter() - t0) * 1000.0

        img_h, img_w = fast_buf.shape[:2]
        raw_detections: list[QRDetection] = []

        # ------------------------------------------------------------------
        # Stage 1: Ultra-fast full-frame zxing-cpp pass (100% cv2-free!)
        # ------------------------------------------------------------------
        s1 = self._decode_zxing(
            fast_buf,
            stage="zxing_fast",
            origin_x=origin_x,
            origin_y=origin_y,
            offset_x=0,
            offset_y=0,
            scale=1.0,
            img_w=img_w,
            img_h=img_h,
            try_rotate=True,
            try_downscale=True,
            try_invert=True,
            confidence=1.0,
        )
        raw_detections.extend(s1)

        if raw_detections and not deep:
            result = self._deduplicate_and_sort(raw_detections, cursor_pos)
            return result, (time.perf_counter() - t0) * 1000.0

        # ------------------------------------------------------------------
        # Stage 2a: Pure-NumPy grayscale + explicit inversion via zxing-cpp
        # (still 100% cv2-free — avoids loading OpenCV on dark-mode QRs!)
        # ------------------------------------------------------------------
        gray = _to_grayscale_fast(fast_buf)
        if gray.size == 0:
            return [], (time.perf_counter() - t0) * 1000.0

        if (not raw_detections) or deep:
            inv_gray = _invert_fast(gray)
            s2_inv = self._decode_zxing(
                inv_gray,
                stage="zxing_inverted",
                origin_x=origin_x,
                origin_y=origin_y,
                offset_x=0,
                offset_y=0,
                scale=1.0,
                img_w=img_w,
                img_h=img_h,
                try_rotate=True,
                try_downscale=True,
                try_invert=False,
                confidence=0.96,
            )
            raw_detections.extend(s2_inv)

        if raw_detections and not deep:
            result = self._deduplicate_and_sort(raw_detections, cursor_pos)
            return result, (time.perf_counter() - t0) * 1000.0

        # ------------------------------------------------------------------
        # Fast-only interactive branch (skips 200ms cv2 import + 500ms OpenCV
        # Aruco/Std passes; still runs cv2-free Cursor-ROI 2x + 2x2 tiles 2x!)
        # ------------------------------------------------------------------
        if fast_only and not deep:
            if cursor_pos is not None:
                local_cx = cursor_pos.x - origin_x
                local_cy = cursor_pos.y - origin_y
                roi, ox, oy = _extract_cursor_roi(
                    gray,
                    local_cursor=(local_cx, local_cy),
                    box_size=self.cursor_roi_size,
                )
                if roi.size > 0:
                    roi_2x = _upscale_fast(roi, scale=2.0, cv2_mod=None, linear=True)
                    roi_hits = self._decode_zxing(
                        roi_2x,
                        stage="cursor_roi",
                        origin_x=origin_x,
                        origin_y=origin_y,
                        offset_x=ox,
                        offset_y=oy,
                        scale=2.0,
                        img_w=img_w,
                        img_h=img_h,
                        try_rotate=True,
                        try_downscale=True,
                        try_invert=True,
                        confidence=0.95,
                    )
                    if roi_hits:
                        result = self._deduplicate_and_sort(roi_hits, cursor_pos)
                        return result, (time.perf_counter() - t0) * 1000.0

            if max(img_w, img_h) > 900:
                tiles = _generate_overlapping_tiles(
                    gray,
                    rows=self.tile_rows,
                    cols=self.tile_cols,
                    overlap=self.tile_overlap,
                )
                if cursor_pos is not None and tiles:
                    local_cx = cursor_pos.x - origin_x
                    local_cy = cursor_pos.y - origin_y
                    tiles.sort(
                        key=lambda item: math.hypot(
                            (item[1] + item[0].shape[1] * 0.5) - local_cx,
                            (item[2] + item[0].shape[0] * 0.5) - local_cy,
                        )
                    )
                for tile, ox, oy in tiles:
                    tile_2x = _upscale_fast(tile, scale=2.0, cv2_mod=None, linear=True)
                    tile_hits = self._decode_zxing(
                        tile_2x,
                        stage="tiled_4k",
                        origin_x=origin_x,
                        origin_y=origin_y,
                        offset_x=ox,
                        offset_y=oy,
                        scale=2.0,
                        img_w=img_w,
                        img_h=img_h,
                        try_rotate=True,
                        try_downscale=False,
                        try_invert=True,
                        confidence=0.92,
                    )
                    if tile_hits:
                        raw_detections.extend(tile_hits)
                        break

            result = self._deduplicate_and_sort(raw_detections, cursor_pos)
            return result, (time.perf_counter() - t0) * 1000.0

        # ------------------------------------------------------------------
        # Stage 2b: Lazy OpenCV CLAHE + Sharpening + Aruco & Std rescue
        # ------------------------------------------------------------------
        cv2_mod = _ensure_cv2()
        clahe = _enhance_contrast_clahe_lazy(gray, cv2_mod)
        inv_clahe = _invert_fast(clahe)

        # Fast zxing-cpp rescue on CLAHE image
        s2_clahe = self._decode_zxing(
            clahe,
            stage="zxing_inverted",
            origin_x=origin_x,
            origin_y=origin_y,
            offset_x=0,
            offset_y=0,
            scale=1.0,
            img_w=img_w,
            img_h=img_h,
            try_rotate=True,
            try_downscale=True,
            try_invert=True,
            confidence=0.97,
        )
        raw_detections.extend(s2_clahe)

        if (not raw_detections) or deep:
            # GlobalHistogram + unsharp masking rescues heavy blur / smooth gradients
            sharp = _sharpen_unsharp(gray, cv2_mod)
            s2_sharp = self._decode_zxing(
                sharp,
                stage="zxing_fast",
                origin_x=origin_x,
                origin_y=origin_y,
                offset_x=0,
                offset_y=0,
                scale=1.0,
                img_w=img_w,
                img_h=img_h,
                try_rotate=True,
                try_downscale=True,
                try_invert=True,
                binarizer=getattr(zxingcpp.Binarizer, "GlobalHistogram", None),
                confidence=0.94,
            )
            raw_detections.extend(s2_sharp)

        if raw_detections and not deep:
            result = self._deduplicate_and_sort(raw_detections, cursor_pos)
            return result, (time.perf_counter() - t0) * 1000.0

        # OpenCV Aruco + Standard QR detectors on CLAHE & inverted CLAHE
        aruco_det, std_det = self._get_cv_detectors(cv2_mod)

        if (not raw_detections) or deep:
            raw_detections.extend(
                self._decode_opencv(
                    aruco_det,
                    clahe,
                    stage="opencv_aruco",
                    origin_x=origin_x,
                    origin_y=origin_y,
                    offset_x=0,
                    offset_y=0,
                    scale=1.0,
                    img_w=img_w,
                    img_h=img_h,
                    confidence=0.90,
                )
            )

        if (not raw_detections) or deep:
            raw_detections.extend(
                self._decode_opencv(
                    aruco_det,
                    inv_clahe,
                    stage="opencv_aruco",
                    origin_x=origin_x,
                    origin_y=origin_y,
                    offset_x=0,
                    offset_y=0,
                    scale=1.0,
                    img_w=img_w,
                    img_h=img_h,
                    confidence=0.89,
                )
            )

        if (not raw_detections) or deep:
            raw_detections.extend(
                self._decode_opencv(
                    std_det,
                    clahe,
                    stage="opencv_std",
                    origin_x=origin_x,
                    origin_y=origin_y,
                    offset_x=0,
                    offset_y=0,
                    scale=1.0,
                    img_w=img_w,
                    img_h=img_h,
                    confidence=0.86,
                )
            )

        if (not raw_detections) or deep:
            raw_detections.extend(
                self._decode_opencv(
                    std_det,
                    inv_clahe,
                    stage="opencv_std",
                    origin_x=origin_x,
                    origin_y=origin_y,
                    offset_x=0,
                    offset_y=0,
                    scale=1.0,
                    img_w=img_w,
                    img_h=img_h,
                    confidence=0.85,
                )
            )

        if raw_detections and not deep:
            result = self._deduplicate_and_sort(raw_detections, cursor_pos)
            return result, (time.perf_counter() - t0) * 1000.0

        # ------------------------------------------------------------------
        # Stage 3a: Cursor-priority 640x640 ROI upscaled 2x
        # ------------------------------------------------------------------
        if cursor_pos is not None:
            local_cx = cursor_pos.x - origin_x
            local_cy = cursor_pos.y - origin_y
            roi, ox, oy = _extract_cursor_roi(
                gray,
                local_cursor=(local_cx, local_cy),
                box_size=self.cursor_roi_size,
            )
            if roi.size > 0:
                roi_2x = _upscale_fast(roi, scale=2.0, cv2_mod=cv2_mod)
                roi_hits = self._decode_zxing(
                    roi_2x,
                    stage="cursor_roi",
                    origin_x=origin_x,
                    origin_y=origin_y,
                    offset_x=ox,
                    offset_y=oy,
                    scale=2.0,
                    img_w=img_w,
                    img_h=img_h,
                    try_rotate=True,
                    try_downscale=True,
                    try_invert=True,
                    confidence=0.95,
                )
                if not roi_hits:
                    roi_2x_clahe = _enhance_contrast_clahe_lazy(roi_2x, cv2_mod)
                    roi_hits = self._decode_zxing(
                        roi_2x_clahe,
                        stage="cursor_roi",
                        origin_x=origin_x,
                        origin_y=origin_y,
                        offset_x=ox,
                        offset_y=oy,
                        scale=2.0,
                        img_w=img_w,
                        img_h=img_h,
                        try_rotate=True,
                        try_downscale=True,
                        try_invert=True,
                        confidence=0.93,
                    )
                if not roi_hits:
                    roi_hits = self._decode_opencv(
                        aruco_det,
                        roi_2x,
                        stage="cursor_roi",
                        origin_x=origin_x,
                        origin_y=origin_y,
                        offset_x=ox,
                        offset_y=oy,
                        scale=2.0,
                        img_w=img_w,
                        img_h=img_h,
                        confidence=0.88,
                    )
                raw_detections.extend(roi_hits)

            if raw_detections and not deep:
                result = self._deduplicate_and_sort(raw_detections, cursor_pos)
                return result, (time.perf_counter() - t0) * 1000.0

        # ------------------------------------------------------------------
        # Stage 3b: Whole-region upscale (small images) OR 2x2 overlapping tiles 2x
        # ------------------------------------------------------------------
        if max(img_w, img_h) <= 900:
            for up_scale in (2.0, 3.0):
                up_img = _upscale_fast(gray, scale=up_scale, cv2_mod=cv2_mod)
                hits = self._decode_zxing(
                    up_img,
                    stage="region_upscale",
                    origin_x=origin_x,
                    origin_y=origin_y,
                    offset_x=0,
                    offset_y=0,
                    scale=up_scale,
                    img_w=img_w,
                    img_h=img_h,
                    try_rotate=True,
                    try_downscale=False,
                    try_invert=True,
                    confidence=0.92,
                )
                if not hits:
                    up_clahe = _enhance_contrast_clahe_lazy(up_img, cv2_mod)
                    hits = self._decode_zxing(
                        up_clahe,
                        stage="region_upscale",
                        origin_x=origin_x,
                        origin_y=origin_y,
                        offset_x=0,
                        offset_y=0,
                        scale=up_scale,
                        img_w=img_w,
                        img_h=img_h,
                        try_rotate=True,
                        try_downscale=False,
                        try_invert=True,
                        confidence=0.90,
                    )
                raw_detections.extend(hits)
                if raw_detections and not deep:
                    break
        else:
            tiles = _generate_overlapping_tiles(
                gray,
                rows=self.tile_rows,
                cols=self.tile_cols,
                overlap=self.tile_overlap,
            )
            if cursor_pos is not None and tiles:
                local_cx = cursor_pos.x - origin_x
                local_cy = cursor_pos.y - origin_y
                tiles.sort(
                    key=lambda item: math.hypot(
                        (item[1] + item[0].shape[1] * 0.5) - local_cx,
                        (item[2] + item[0].shape[0] * 0.5) - local_cy,
                    )
                )

            for tile, ox, oy in tiles:
                tile_2x = _upscale_fast(tile, scale=2.0, cv2_mod=cv2_mod, linear=True)
                tile_hits = self._decode_zxing(
                    tile_2x,
                    stage="tiled_4k",
                    origin_x=origin_x,
                    origin_y=origin_y,
                    offset_x=ox,
                    offset_y=oy,
                    scale=2.0,
                    img_w=img_w,
                    img_h=img_h,
                    try_rotate=True,
                    try_downscale=False,
                    try_invert=True,
                    confidence=0.92,
                )
                if not tile_hits and deep:
                    tile_2x_clahe = _enhance_contrast_clahe_lazy(tile_2x, cv2_mod)
                    tile_hits = self._decode_zxing(
                        tile_2x_clahe,
                        stage="tiled_4k",
                        origin_x=origin_x,
                        origin_y=origin_y,
                        offset_x=ox,
                        offset_y=oy,
                        scale=2.0,
                        img_w=img_w,
                        img_h=img_h,
                        try_rotate=True,
                        try_downscale=False,
                        try_invert=True,
                        confidence=0.90,
                    )
                raw_detections.extend(tile_hits)

            # Last-resort CLAHE on 2x tiles when not deep and all raw tiles missed
            if not raw_detections and not deep:
                for tile, ox, oy in tiles:
                    tile_2x_clahe = _enhance_contrast_clahe_lazy(
                        _upscale_fast(tile, scale=2.0, cv2_mod=cv2_mod, linear=True),
                        cv2_mod,
                    )
                    tile_hits = self._decode_zxing(
                        tile_2x_clahe,
                        stage="tiled_4k",
                        origin_x=origin_x,
                        origin_y=origin_y,
                        offset_x=ox,
                        offset_y=oy,
                        scale=2.0,
                        img_w=img_w,
                        img_h=img_h,
                        try_rotate=True,
                        try_downscale=False,
                        try_invert=True,
                        confidence=0.90,
                    )
                    raw_detections.extend(tile_hits)

        result = self._deduplicate_and_sort(raw_detections, cursor_pos)
        return result, (time.perf_counter() - t0) * 1000.0

    def decode_frame(
        self,
        frame: CaptureFrame,
        cursor_pos: Point | None = None,
        deep: bool = False,
        fast_only: bool = False,
    ) -> tuple[list[QRDetection], float]:
        """Decode all QR codes from a ``CaptureFrame`` in virtual screen coordinates."""
        return self.decode_image(
            frame.image,
            origin_x=frame.origin_x,
            origin_y=frame.origin_y,
            cursor_pos=cursor_pos,
            deep=deep,
            fast_only=fast_only,
        )

    def decode_file(
        self,
        path: str | Path,
        deep: bool = True,
    ) -> tuple[list[QRDetection], float]:
        """Load an image file (PNG/JPEG/WebP/BMP) and decode all QR codes within it."""
        from PIL import Image, ImageOps

        file_path = Path(path)
        if not file_path.is_file():
            raise FileNotFoundError(f"Image file not found: {file_path}")

        with Image.open(file_path) as pil_img:
            pil_img = ImageOps.exif_transpose(pil_img)
            if pil_img.mode in ("RGBA", "LA") or (
                pil_img.mode == "P" and "transparency" in pil_img.info
            ):
                rgba = pil_img.convert("RGBA")
                background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                background.paste(rgba, mask=rgba.split()[3])
                rgb_img = background.convert("RGB")
            else:
                rgb_img = pil_img.convert("RGB")
            arr = np.ascontiguousarray(np.asarray(rgb_img, dtype=np.uint8))

        return self.decode_image(arr, origin_x=0, origin_y=0, cursor_pos=None, deep=deep)
