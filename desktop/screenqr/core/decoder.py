"""Ultra-fast multi-stage QR code decoder for ScreenQR.

Pipeline overview:
  - Stage 1 (``zxing_fast``): Full-frame ``zxingcpp.read_barcodes`` restricted to
    QRCode / MicroQRCode / RMQRCode with rotation, downscale, and inversion enabled.
    Typical 1080p latency: ~10-25 ms.
  - Stage 2 (``zxing_inverted``, ``opencv_aruco``, ``opencv_std``): Runs when Stage 1
    finds nothing (or when ``deep=True``). Enhances contrast with CLAHE, tries
    sharpening / explicit inversion / GlobalHistogram binarizer via zxing-cpp, then
    falls back to ``cv2.QRCodeDetectorAruco`` and ``cv2.QRCodeDetector`` on CLAHE
    and inverted CLAHE images.
  - Stage 3 (``cursor_roi``, ``tiled_4k``, ``region_upscale``): Runs when still empty
    (or when ``deep=True``). Prioritizes a 2x-upscaled 640x640 ROI centered on the
    cursor, then scans 2x-upscaled 2x2 overlapping tiles (15% overlap) across large
    frames (or 2x/3x whole-image upscale for small snipped regions).

All returned ``QRDetection`` bounding boxes and polygons are strictly expressed in
virtual screen coordinates (``origin_x + local_x``, ``origin_y + local_y``).
"""

from __future__ import annotations

import math
import threading
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps
import zxingcpp

from screenqr.contracts import BoundingBox, CaptureFrame, Point, QRDetection
from screenqr.core.preprocess import (
    enhance_contrast_clahe,
    extract_cursor_roi,
    generate_overlapping_tiles,
    invert_image,
    to_grayscale,
    upscale_image,
)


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


def _sharpen_unsharp(gray: np.ndarray) -> np.ndarray:
    """Apply lightweight unsharp masking to rescue Gaussian-blurred QR codes."""
    if gray.size == 0:
        return gray
    blurred = cv2.GaussianBlur(gray, (0, 0), sigmaX=2.0)
    sharpened = cv2.addWeighted(gray, 1.85, blurred, -0.85, 0)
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
    """Thread-safe multi-stage QR code decoder."""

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

    def _get_cv_detectors(self) -> tuple[Any | None, Any]:
        """Return thread-local (QRCodeDetectorAruco | None, QRCodeDetector)."""
        detectors = getattr(self._tls, "cv_detectors", None)
        if detectors is None:
            aruco = cv2.QRCodeDetectorAruco() if hasattr(cv2, "QRCodeDetectorAruco") else None
            std = cv2.QRCodeDetector()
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

        detections: list[QRDetection] = []
        try:
            ok, decoded_infos, points, _ = detector.detectAndDecodeMulti(img)
        except cv2.error:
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
            except cv2.error:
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
    ) -> tuple[list[QRDetection], float]:
        """Run the multi-stage QR decode pipeline on a NumPy image array."""
        t0 = time.perf_counter()

        if image is None or image.size == 0:
            return [], (time.perf_counter() - t0) * 1000.0

        gray = to_grayscale(image)
        if gray.size == 0:
            return [], (time.perf_counter() - t0) * 1000.0

        img_h, img_w = gray.shape[:2]
        raw_detections: list[QRDetection] = []

        # ------------------------------------------------------------------
        # Stage 1: Ultra-fast full-frame zxing-cpp pass
        # ------------------------------------------------------------------
        s1 = self._decode_zxing(
            gray,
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
        # Stage 2: CLAHE + Inverted + Sharpened + OpenCV Aruco & Std
        # ------------------------------------------------------------------
        clahe = enhance_contrast_clahe(gray)
        inv_clahe = invert_image(clahe)

        # Fast zxing-cpp rescue on CLAHE & explicitly inverted images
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
            inv_gray = invert_image(gray)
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

        if (not raw_detections) or deep:
            # GlobalHistogram + unsharp masking rescues heavy blur / smooth gradients
            sharp = _sharpen_unsharp(gray)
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
        aruco_det, std_det = self._get_cv_detectors()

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
            roi, ox, oy = extract_cursor_roi(
                gray,
                local_cursor=(local_cx, local_cy),
                box_size=self.cursor_roi_size,
            )
            if roi.size > 0:
                roi_2x = upscale_image(roi, scale=2.0)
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
                    roi_2x_clahe = enhance_contrast_clahe(roi_2x)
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
                up_img = upscale_image(gray, scale=up_scale)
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
                    up_clahe = enhance_contrast_clahe(up_img)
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
            tiles = generate_overlapping_tiles(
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
                tile_2x = upscale_image(tile, scale=2.0, interpolation=cv2.INTER_LINEAR)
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
                    tile_2x_clahe = enhance_contrast_clahe(tile_2x)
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
                    tile_2x_clahe = enhance_contrast_clahe(
                        upscale_image(tile, scale=2.0, interpolation=cv2.INTER_LINEAR)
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
    ) -> tuple[list[QRDetection], float]:
        """Decode all QR codes from a ``CaptureFrame`` in virtual screen coordinates."""
        return self.decode_image(
            frame.image,
            origin_x=frame.origin_x,
            origin_y=frame.origin_y,
            cursor_pos=cursor_pos,
            deep=deep,
        )

    def decode_file(
        self,
        path: str | Path,
        deep: bool = True,
    ) -> tuple[list[QRDetection], float]:
        """Load an image file (PNG/JPEG/WebP/BMP) and decode all QR codes within it."""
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
