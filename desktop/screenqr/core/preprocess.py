"""Image preprocessing utilities for ScreenQR multi-stage QR decoding.

All helpers accept RGB or grayscale uint8 NumPy arrays and return contiguous
uint8 arrays along with exact local (x, y) crop offsets where applicable.
"""

from __future__ import annotations

import cv2
import numpy as np


def to_grayscale(rgb: np.ndarray) -> np.ndarray:
    """Convert an RGB, RGBA, or grayscale image to a contiguous 2D uint8 array."""
    if rgb is None or rgb.size == 0:
        return np.empty((0, 0), dtype=np.uint8)

    img = rgb if rgb.dtype == np.uint8 else np.clip(rgb, 0, 255).astype(np.uint8)

    if img.ndim == 2:
        return np.ascontiguousarray(img)

    if img.ndim == 3:
        channels = img.shape[2]
        if channels == 1:
            return np.ascontiguousarray(img[:, :, 0])
        if channels == 3:
            return np.ascontiguousarray(cv2.cvtColor(img, cv2.COLOR_RGB2GRAY))
        if channels == 4:
            return np.ascontiguousarray(cv2.cvtColor(img, cv2.COLOR_RGBA2GRAY))
        return np.ascontiguousarray(cv2.cvtColor(img[:, :, :3], cv2.COLOR_RGB2GRAY))

    raise ValueError(f"Unsupported image shape for grayscale conversion: {rgb.shape}")


def invert_image(img: np.ndarray) -> np.ndarray:
    """Invert pixel intensities (255 - pixel) for dark-mode / white-on-black QRs."""
    if img is None or img.size == 0:
        return np.empty_like(img, dtype=np.uint8) if img is not None else np.empty((0, 0), dtype=np.uint8)

    arr = img if img.dtype == np.uint8 else np.clip(img, 0, 255).astype(np.uint8)
    return np.ascontiguousarray(cv2.bitwise_not(arr))


def enhance_contrast_clahe(
    gray: np.ndarray,
    clip_limit: float = 3.0,
    tile_grid_size: tuple[int, int] = (8, 8),
) -> np.ndarray:
    """Apply CLAHE local contrast enhancement on a grayscale image.

    If a color image is passed, it is converted to grayscale automatically.
    """
    if gray is None or gray.size == 0:
        return np.empty((0, 0), dtype=np.uint8)

    g = to_grayscale(gray)
    clahe = cv2.createCLAHE(clipLimit=float(clip_limit), tileGridSize=tile_grid_size)
    return np.ascontiguousarray(clahe.apply(g))


def upscale_image(
    img: np.ndarray,
    scale: float = 2.0,
    interpolation: int | None = None,
) -> np.ndarray:
    """Resize an image by ``scale`` factor, preserving sharpness for tiny QR codes."""
    if scale <= 0:
        raise ValueError(f"scale must be positive, got {scale}")
    if img is None or img.size == 0:
        return np.empty_like(img, dtype=np.uint8) if img is not None else np.empty((0, 0), dtype=np.uint8)

    if abs(scale - 1.0) < 1e-6:
        return np.ascontiguousarray(img)

    h, w = img.shape[:2]
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))

    if interpolation is None:
        interpolation = cv2.INTER_CUBIC if scale > 1.0 else cv2.INTER_AREA

    resized = cv2.resize(img, (new_w, new_h), interpolation=interpolation)
    return np.ascontiguousarray(resized)


def extract_cursor_roi(
    img: np.ndarray,
    local_cursor: tuple[int, int],
    box_size: int = 640,
) -> tuple[np.ndarray, int, int]:
    """Extract a clamped square ROI around ``local_cursor`` (x, y) in image coordinates.

    Returns ``(roi, offset_x, offset_y)`` where ``offset_x`` and ``offset_y`` are the
    top-left coordinates of the ROI inside ``img``.
    """
    if img is None or img.size == 0:
        return np.empty((0, 0), dtype=np.uint8), 0, 0

    h, w = img.shape[:2]
    eff_w = min(max(1, int(box_size)), w)
    eff_h = min(max(1, int(box_size)), h)

    cx = max(0, min(w - 1, int(round(local_cursor[0]))))
    cy = max(0, min(h - 1, int(round(local_cursor[1]))))

    x0 = cx - eff_w // 2
    y0 = cy - eff_h // 2
    x0 = max(0, min(w - eff_w, x0))
    y0 = max(0, min(h - eff_h, y0))

    roi = np.ascontiguousarray(img[y0 : y0 + eff_h, x0 : x0 + eff_w])
    return roi, x0, y0


def generate_overlapping_tiles(
    img: np.ndarray,
    rows: int = 2,
    cols: int = 2,
    overlap: float = 0.15,
) -> list[tuple[np.ndarray, int, int]]:
    """Split ``img`` into a ``rows x cols`` grid of overlapping tiles.

    Each tile overlaps neighboring tiles along shared edges so QR codes positioned
    across grid seams remain intact in at least one tile.

    Returns a list of ``(tile_array, offset_x, offset_y)`` tuples.
    """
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
