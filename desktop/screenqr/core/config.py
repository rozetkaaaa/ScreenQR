"""Configuration persistence for ScreenQR.

Provides cross-OS config directory resolution (with ``SCREENQR_CONFIG_DIR``
override and zero hardcoded user paths) and crash-safe atomic JSON loading
and saving via temporary file + ``os.replace``.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

from screenqr.contracts import AppConfig

logger = logging.getLogger(__name__)

CONFIG_ENV_VAR = "SCREENQR_CONFIG_DIR"
CONFIG_FILENAME = "config.json"


def get_config_dir(create: bool = True) -> Path:
    """Resolve the ScreenQR configuration directory for the current OS.

    Priority:
    1. ``SCREENQR_CONFIG_DIR`` environment variable (if set and non-empty).
    2. Windows: ``%APPDATA%/ScreenQR`` (fallback ``~/AppData/Roaming/ScreenQR``).
    3. macOS: ``~/Library/Application Support/ScreenQR``.
    4. Linux/POSIX: ``$XDG_CONFIG_HOME/screenqr`` (fallback ``~/.config/screenqr``).
    """
    env_override = os.environ.get(CONFIG_ENV_VAR, "").strip()
    if env_override:
        config_dir = Path(env_override).expanduser()
    elif sys.platform == "win32":
        appdata = os.environ.get("APPDATA", "").strip()
        if appdata:
            config_dir = Path(appdata) / "ScreenQR"
        else:
            config_dir = Path.home() / "AppData" / "Roaming" / "ScreenQR"
    elif sys.platform == "darwin":
        config_dir = Path.home() / "Library" / "Application Support" / "ScreenQR"
    else:
        xdg_config = os.environ.get("XDG_CONFIG_HOME", "").strip()
        if xdg_config:
            config_dir = Path(xdg_config).expanduser() / "screenqr"
        else:
            config_dir = Path.home() / ".config" / "screenqr"

    if create:
        config_dir.mkdir(parents=True, exist_ok=True)
    return config_dir


def get_config_path(config_dir: Path | str | None = None, create_dir: bool = False) -> Path:
    """Return the full path to ``config.json``."""
    base = Path(config_dir).expanduser() if config_dir is not None else get_config_dir(create=create_dir)
    if create_dir:
        base.mkdir(parents=True, exist_ok=True)
    return base / CONFIG_FILENAME


def _sanitize_config_dict(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate and clamp loaded config fields so malformed edits never crash startup."""
    defaults = AppConfig().to_dict()
    cleaned: dict[str, Any] = {}

    lang = raw.get("language")
    if isinstance(lang, str) and lang.lower().strip() in ("ru", "en"):
        cleaned["language"] = lang.lower().strip()

    theme = raw.get("theme")
    if isinstance(theme, str) and theme.lower().strip() in ("dark", "light"):
        cleaned["theme"] = theme.lower().strip()

    for hk_key in ("hotkey_scan", "hotkey_hold", "hotkey_snip"):
        val = raw.get(hk_key)
        if isinstance(val, str) and val.strip():
            cleaned[hk_key] = val.strip()

    for bool_key in (
        "hold_scan_enabled",
        "auto_copy",
        "auto_open_safe_urls",
        "play_sound",
        "show_laser_overlay",
        "autostart_enabled",
        "save_history",
        "save_sensitive_history",
    ):
        val = raw.get(bool_key)
        if isinstance(val, bool):
            cleaned[bool_key] = val

    hz = raw.get("hold_poll_hz")
    if isinstance(hz, (int, float)) and not isinstance(hz, bool):
        cleaned["hold_poll_hz"] = max(1, min(60, int(hz)))

    timeout = raw.get("hud_timeout_sec")
    if isinstance(timeout, (int, float)) and not isinstance(timeout, bool):
        cleaned["hud_timeout_sec"] = max(1.0, min(120.0, float(timeout)))

    max_items = raw.get("max_history_items")
    if isinstance(max_items, (int, float)) and not isinstance(max_items, bool):
        cleaned["max_history_items"] = max(1, min(10000, int(max_items)))

    port = raw.get("companion_port")
    if isinstance(port, (int, float)) and not isinstance(port, bool):
        port_int = int(port)
        if 1024 <= port_int <= 65535:
            cleaned["companion_port"] = port_int
        else:
            cleaned["companion_port"] = defaults["companion_port"]

    return cleaned


def load_config(config_dir: Path | None = None) -> AppConfig:
    """Load ``AppConfig`` from ``config.json`` or return safe defaults.

    If the config file does not exist or contains corrupt JSON, defaults are
    returned without raising an exception.
    """
    cfg_path = get_config_path(config_dir=config_dir, create_dir=False)
    if not cfg_path.is_file():
        return AppConfig()

    try:
        raw_text = cfg_path.read_text(encoding="utf-8")
        data = json.loads(raw_text)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        logger.warning("Failed to load ScreenQR config from %s: %s; using defaults.", cfg_path, exc)
        return AppConfig()

    if not isinstance(data, dict):
        logger.warning("ScreenQR config at %s is not a JSON object; using defaults.", cfg_path)
        return AppConfig()

    sanitized = _sanitize_config_dict(data)
    return AppConfig.from_dict(sanitized)


def save_config(cfg: AppConfig, config_dir: Path | None = None) -> Path:
    """Atomically write ``cfg`` to ``config.json`` via temp file + ``os.replace``.

    Returns the written ``Path``.
    """
    base_dir = Path(config_dir).expanduser() if config_dir is not None else get_config_dir(create=True)
    base_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = base_dir / CONFIG_FILENAME

    payload = json.dumps(cfg.to_dict(), ensure_ascii=False, indent=2) + "\n"

    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=str(base_dir),
            prefix=".config_",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())

        os.replace(tmp_path, cfg_path)
        tmp_path = None
        return cfg_path
    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
