"""Phase 0 locked domain contracts shared across all ScreenQR desktop modules.

READ-ONLY for feature workers unless updated via [CONTRACT-DELTA] broadcast.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any, Literal
import sys

if TYPE_CHECKING:
    import numpy as np

PayloadKind = Literal[
    "url",
    "wifi",
    "sbp",
    "russian_bank",
    "otp",
    "vcard",
    "email",
    "phone",
    "sms",
    "geo",
    "messenger",
    "crypto",
    "text",
]

RiskLevel = Literal["safe", "caution", "danger"]

PrimaryAction = Literal[
    "open_url",
    "connect_wifi",
    "copy_wifi",
    "open_sbp",
    "copy_text",
    "open_mailto",
    "call_phone",
    "open_map",
    "open_messenger",
]

DecoderStage = Literal[
    "zxing_fast",
    "zxing_inverted",
    "opencv_aruco",
    "opencv_std",
    "cursor_roi",
    "tiled_4k",
    "region_upscale",
]


@dataclass(frozen=True)
class Point:
    x: int
    y: int


@dataclass(frozen=True)
class BoundingBox:
    """Axis-aligned box in virtual screen coordinates."""

    x: int
    y: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.x + self.width

    @property
    def bottom(self) -> int:
        return self.y + self.height

    @property
    def center(self) -> Point:
        return Point(self.x + self.width // 2, self.y + self.height // 2)

    @property
    def area(self) -> int:
        return max(0, self.width) * max(0, self.height)


@dataclass(frozen=True)
class MonitorInfo:
    index: int
    left: int
    top: int
    width: int
    height: int
    scale_factor: float = 1.0
    is_primary: bool = False
    work_left: int = 0
    work_top: int = 0
    work_width: int = 0
    work_height: int = 0

    def effective_work_area(self) -> tuple[int, int, int, int]:
        if self.work_width > 0 and self.work_height > 0:
            return (self.work_left, self.work_top, self.work_width, self.work_height)
        return (self.left, self.top, self.width, self.height)


@dataclass
class CaptureFrame:
    """Captured screen buffer with exact virtual-screen coordinate mapping."""

    image: np.ndarray  # H x W x 3 uint8 RGB contiguous array
    origin_x: int
    origin_y: int
    width: int
    height: int
    scale_factor: float = 1.0
    backend: str = "mss"
    capture_ms: float = 0.0
    monitors: list[MonitorInfo] = field(default_factory=list)


@dataclass(frozen=True)
class QRDetection:
    """Single decoded QR code positioned in virtual screen coordinates."""

    raw_text: str
    raw_bytes: bytes
    symbology: str
    bbox: BoundingBox
    polygon: list[Point]
    decoder_stage: str
    confidence: float = 1.0
    distance_to_cursor: float = 0.0


@dataclass(frozen=True)
class ParsedPayload:
    """Semantic classification, human-friendly preview, and security verdict."""

    kind: PayloadKind
    raw: str
    title: str
    subtitle: str
    primary_action: PrimaryAction
    primary_label: str
    fields: dict[str, str] = field(default_factory=dict)
    risk_level: RiskLevel = "safe"
    risk_reasons: list[str] = field(default_factory=list)
    is_sensitive: bool = False


@dataclass
class ScanResult:
    """End-to-end result of one full-screen or region scan."""

    detections: list[QRDetection]
    payloads: list[ParsedPayload]
    capture_ms: float
    decode_ms: float
    total_ms: float
    frame_width: int
    frame_height: int
    backend: str
    timestamp_iso: str

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "count": len(self.detections),
            "capture_ms": round(self.capture_ms, 2),
            "decode_ms": round(self.decode_ms, 2),
            "total_ms": round(self.total_ms, 2),
            "frame_size": [self.frame_width, self.frame_height],
            "backend": self.backend,
            "timestamp_iso": self.timestamp_iso,
            "items": [
                {
                    "text": d.raw_text,
                    "symbology": d.symbology,
                    "stage": d.decoder_stage,
                    "bbox": asdict(d.bbox),
                    "kind": p.kind,
                    "title": p.title,
                    "subtitle": p.subtitle,
                    "risk_level": p.risk_level,
                    "risk_reasons": list(p.risk_reasons),
                    "primary_action": p.primary_action,
                }
                for d, p in zip(self.detections, self.payloads)
            ],
        }


@dataclass
class HistoryEntry:
    id: int
    timestamp_iso: str
    kind: PayloadKind
    raw_text: str
    title: str
    subtitle: str
    risk_level: RiskLevel
    pinned: bool = False


@dataclass(frozen=True)
class ActionOutcome:
    ok: bool
    action: str
    message: str
    copied: bool = False


@dataclass(frozen=True)
class AutostartStatus:
    supported: bool
    enabled: bool
    platform: str
    mechanism: str
    target_path: str
    details: str = ""


@dataclass(frozen=True)
class UpdateInfo:
    """Result of checking GitHub Pages manifest / GitHub Releases for a newer version."""

    current_version: str
    latest_version: str
    update_available: bool
    tag: str
    published_at: str = ""
    release_notes: str = ""
    download_url: str = ""
    asset_name: str = ""
    sha256: str = ""
    size_bytes: int = 0
    release_page_url: str = ""
    source: str = "manifest"
    error: str = ""


def _default_scan_hotkey() -> str:
    return "cmd+shift+q" if sys.platform == "darwin" else "ctrl+shift+q"


def _default_hold_hotkey() -> str:
    return "cmd+alt+q" if sys.platform == "darwin" else "ctrl+alt+q"


def _default_snip_hotkey() -> str:
    return "cmd+shift+a" if sys.platform == "darwin" else "ctrl+shift+a"


@dataclass
class AppConfig:
    language: Literal["ru", "en"] = "ru"
    hotkey_scan: str = field(default_factory=_default_scan_hotkey)
    hotkey_hold: str = field(default_factory=_default_hold_hotkey)
    hotkey_snip: str = field(default_factory=_default_snip_hotkey)
    hold_scan_enabled: bool = True
    hold_poll_hz: int = 10
    auto_copy: bool = True
    auto_open_safe_urls: bool = False
    play_sound: bool = True
    show_laser_overlay: bool = True
    hud_timeout_sec: float = 12.0
    autostart_enabled: bool = True
    save_history: bool = True
    save_sensitive_history: bool = False
    max_history_items: int = 200
    companion_port: int = 18742
    theme: Literal["dark", "light"] = "dark"
    auto_update_enabled: bool = True
    update_repo: str = "rozetkaaaa/ScreenQR"
    update_manifest_url: str = "https://rozetkaaaa.github.io/ScreenQR/version.json"
    update_check_interval_hours: int = 6
    update_channel: Literal["stable", "beta"] = "stable"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AppConfig":
        valid = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in valid}
        return cls(**filtered)
