"""Unit and integration tests for ScreenQR state modules:
- screenqr.core.config
- screenqr.core.i18n
- screenqr.core.history
- screenqr.core.instance
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import socket
import sys
import threading
import types
import uuid

import pytest

from screenqr.contracts import AppConfig, ParsedPayload
from screenqr.core import config as config_mod
from screenqr.core import i18n
from screenqr.core.history import HistoryStore
from screenqr.core.instance import SingleInstanceGuard


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_payload(
    *,
    kind: str = "url",
    raw: str = "https://example.com",
    title: str = "Example",
    subtitle: str = "example.com",
    primary_action: str = "open_url",
    primary_label: str = "Open",
    risk_level: str = "safe",
    is_sensitive: bool = False,
) -> ParsedPayload:
    return ParsedPayload(
        kind=kind,  # type: ignore[arg-type]
        raw=raw,
        title=title,
        subtitle=subtitle,
        primary_action=primary_action,  # type: ignore[arg-type]
        primary_label=primary_label,
        risk_level=risk_level,  # type: ignore[arg-type]
        is_sensitive=is_sensitive,
    )


# ---------------------------------------------------------------------------
# Config tests
# ---------------------------------------------------------------------------


def test_get_config_dir_env_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    custom_dir = tmp_path / "custom_screenqr_cfg"
    monkeypatch.setenv("SCREENQR_CONFIG_DIR", str(custom_dir))

    resolved = config_mod.get_config_dir()
    assert resolved == custom_dir
    assert custom_dir.is_dir()


def test_get_config_dir_os_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SCREENQR_CONFIG_DIR", raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

    # Windows APPDATA
    win_appdata = tmp_path / "WinAppData"
    monkeypatch.setattr(config_mod.sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(win_appdata))
    assert config_mod.get_config_dir(create=False) == win_appdata / "ScreenQR"

    # macOS
    monkeypatch.setattr(config_mod.sys, "platform", "darwin")
    assert (
        config_mod.get_config_dir(create=False)
        == tmp_path / "Library" / "Application Support" / "ScreenQR"
    )

    # Linux with XDG_CONFIG_HOME
    xdg_dir = tmp_path / "xdg_cfg"
    monkeypatch.setattr(config_mod.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg_dir))
    assert config_mod.get_config_dir(create=False) == xdg_dir / "screenqr"

    # Linux default fallback
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    assert config_mod.get_config_dir(create=False) == tmp_path / ".config" / "screenqr"


def test_config_atomic_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCREENQR_CONFIG_DIR", str(tmp_path))

    replace_calls: list[tuple[Path, Path]] = []
    real_replace = config_mod.os.replace

    def _spy_replace(src: Path | str, dst: Path | str) -> None:
        replace_calls.append((Path(src), Path(dst)))
        real_replace(src, dst)

    monkeypatch.setattr(config_mod.os, "replace", _spy_replace)

    cfg = AppConfig(
        language="en",
        hotkey_scan="ctrl+shift+s",
        hotkey_hold="ctrl+alt+s",
        hotkey_snip="ctrl+shift+x",
        hold_scan_enabled=False,
        hold_poll_hz=15,
        auto_copy=False,
        auto_open_safe_urls=True,
        play_sound=False,
        show_laser_overlay=False,
        hud_timeout_sec=7.5,
        autostart_enabled=False,
        save_history=True,
        save_sensitive_history=True,
        max_history_items=350,
        companion_port=19000,
        theme="light",
    )

    saved_path = config_mod.save_config(cfg)
    assert saved_path == tmp_path / "config.json"
    assert saved_path.is_file()
    assert len(replace_calls) == 1
    assert replace_calls[0][0].parent == tmp_path
    assert replace_calls[0][1] == saved_path

    # No leftover temporary files
    leftovers = [p for p in tmp_path.iterdir() if p.suffix == ".tmp"]
    assert leftovers == []

    loaded = config_mod.load_config()
    assert loaded == cfg


def test_config_corrupt_and_out_of_range_handling(tmp_path: Path) -> None:
    # Missing file -> defaults
    assert config_mod.load_config(tmp_path) == AppConfig()

    # Corrupt JSON -> defaults
    cfg_file = tmp_path / "config.json"
    cfg_file.write_text("{not valid json", encoding="utf-8")
    assert config_mod.load_config(tmp_path) == AppConfig()

    # Non-dict JSON -> defaults
    cfg_file.write_text("[1, 2, 3]", encoding="utf-8")
    assert config_mod.load_config(tmp_path) == AppConfig()

    # Out-of-range + unknown keys -> sanitized cleanly
    cfg_file.write_text(
        json.dumps(
            {
                "language": "de",
                "theme": "neon",
                "hold_poll_hz": 999,
                "hud_timeout_sec": 0.1,
                "max_history_items": -5,
                "companion_port": 80,
                "future_unknown_key": "ignored",
            }
        ),
        encoding="utf-8",
    )
    loaded = config_mod.load_config(tmp_path)
    assert loaded.language == "ru"
    assert loaded.theme == "dark"
    assert loaded.hold_poll_hz == 60
    assert loaded.hud_timeout_sec == 1.0
    assert loaded.max_history_items == 1
    assert loaded.companion_port == AppConfig().companion_port


# ---------------------------------------------------------------------------
# i18n tests
# ---------------------------------------------------------------------------


def test_i18n_ru_en_key_and_placeholder_parity() -> None:
    ru_keys = set(i18n.TRANSLATIONS["ru"].keys())
    en_keys = set(i18n.TRANSLATIONS["en"].keys())
    assert ru_keys == en_keys
    assert len(ru_keys) >= 120

    # Ensure key domain sections exist
    prefixes = {k.split(".", 1)[0] for k in ru_keys}
    for required_section in (
        "app",
        "tray",
        "hud",
        "snip",
        "radar",
        "security",
        "kind",
        "action",
        "settings",
        "history",
        "mobile",
        "autostart",
        "error",
        "cli",
    ):
        assert required_section in prefixes

    placeholder_re = re.compile(r"\{([A-Za-z0-9_]+)\}")
    for key in ru_keys:
        ru_val = i18n.TRANSLATIONS["ru"][key]
        en_val = i18n.TRANSLATIONS["en"][key]
        assert isinstance(ru_val, str) and ru_val.strip()
        assert isinstance(en_val, str) and en_val.strip()
        assert set(placeholder_re.findall(ru_val)) == set(
            placeholder_re.findall(en_val)
        ), f"Placeholder mismatch on key {key!r}"


def test_i18n_translation_formatting_and_fallbacks() -> None:
    assert "28" in i18n.t("hud.latency_ms", lang="ru", ms=28)
    assert "28 ms" in i18n.t("hud.latency_ms", lang="en", ms=28)
    assert i18n.t("tray.scan_now", lang="en-US") == i18n.t("tray.scan_now", lang="en")
    assert i18n.t("tray.scan_now", lang="ru_RU") == i18n.t("tray.scan_now", lang="ru")
    assert i18n.t("tray.scan_now", lang="fr") == i18n.t("tray.scan_now", lang="ru")
    assert i18n.t("nonexistent.translation.key", lang="en") == "nonexistent.translation.key"
    # Missing format variable should not raise
    assert "{w}" in i18n.t("snip.size_px", lang="en", h=120)


# ---------------------------------------------------------------------------
# SQLite HistoryStore tests
# ---------------------------------------------------------------------------


def test_history_wal_crud_and_persistence(tmp_path: Path) -> None:
    db_path = tmp_path / "history.db"
    with HistoryStore(db_path=db_path, max_items=50) as store:
        assert store.journal_mode() == "wal"

        entry = store.add(
            _make_payload(
                kind="url",
                raw="https://screenqr.dev/docs",
                title="ScreenQR Docs",
                subtitle="screenqr.dev",
            )
        )
        assert entry is not None
        assert entry.id > 0
        assert store.count() == 1
        assert store.get(entry.id) == entry

    # Reopen from disk and confirm persistence
    with HistoryStore(db_path=db_path, max_items=50) as reopened:
        recent = reopened.list_recent()
        assert len(recent) == 1
        assert recent[0].raw_text == "https://screenqr.dev/docs"
        assert reopened.delete(recent[0].id) is True
        assert reopened.delete(recent[0].id) is False
        assert reopened.count() == 0


def test_history_otp_privacy_guard(tmp_path: Path) -> None:
    db_path = tmp_path / "otp_history.db"
    otp_payload = _make_payload(
        kind="otp",
        raw="otpauth://totp/GitHub:dev?secret=JBSWY3DPEHPK3PXP&issuer=GitHub",
        title="GitHub 2FA",
        subtitle="TOTP",
        primary_action="copy_text",
        is_sensitive=True,
    )

    with HistoryStore(db_path=db_path, max_items=50) as store:
        # Default: sensitive payloads MUST NOT be persisted
        skipped = store.add(otp_payload)
        assert skipped is None
        assert store.count() == 0

        # Opt-in: save_sensitive=True persists it
        saved = store.add(otp_payload, save_sensitive=True)
        assert saved is not None
        assert saved.kind == "otp"
        assert store.count() == 1


def test_history_pinning_fifo_pruning_and_clear(tmp_path: Path) -> None:
    db_path = tmp_path / "pin_fifo.db"
    with HistoryStore(db_path=db_path, max_items=4) as store:
        first = store.add(_make_payload(raw="https://keep-me.example", title="Pinned Site"))
        assert first is not None
        assert store.toggle_pin(first.id) is True
        assert store.toggle_pin(999999) is None

        # Add 6 more unpinned entries -> total should stay capped at 4 (1 pinned + 3 newest)
        added_ids: list[int] = []
        for idx in range(6):
            e = store.add(
                _make_payload(raw=f"https://item.example/{idx}", title=f"Item {idx}")
            )
            assert e is not None
            added_ids.append(e.id)

        recent = store.list_recent(limit=20)
        assert len(recent) == 4
        # Pinned entry is always first and survived FIFO eviction
        assert recent[0].id == first.id
        assert recent[0].pinned is True
        # Remaining 3 are the newest unpinned entries in reverse-chronological order
        assert [e.id for e in recent[1:]] == [added_ids[5], added_ids[4], added_ids[3]]

        # clear(keep_pinned=True) preserves pinned entry
        removed = store.clear(keep_pinned=True)
        assert removed == 3
        assert store.count() == 1
        assert store.list_recent()[0].id == first.id

        # Unpin + clear removes everything
        assert store.toggle_pin(first.id) is False
        assert store.clear(keep_pinned=True) == 1
        assert store.count() == 0


def test_history_unicode_cyrillic_search_and_filters(tmp_path: Path) -> None:
    db_path = tmp_path / "search.db"
    with HistoryStore(db_path=db_path, max_items=50) as store:
        store.add(
            _make_payload(
                kind="sbp",
                raw="https://qr.nspk.ru/AD100001",
                title="Сбербанк Онлайн",
                subtitle="Оплата кофе 350 ₽",
                primary_action="open_sbp",
            )
        )
        store.add(
            _make_payload(
                kind="wifi",
                raw="WIFI:T:WPA;S:Office_5G%Net;P:secret;;",
                title="Office_5G%Net",
                subtitle="WPA",
                primary_action="connect_wifi",
            )
        )

        # Case-insensitive Cyrillic search
        sbp_matches = store.list_recent(query="сбер")
        assert len(sbp_matches) == 1
        assert sbp_matches[0].kind == "sbp"

        # Escaped LIKE wildcards (% and _) match literally
        wifi_matches = store.list_recent(query="5g%net")
        assert len(wifi_matches) == 1
        assert wifi_matches[0].kind == "wifi"

        # Kind filter
        assert len(store.list_recent(kind="wifi")) == 1
        assert len(store.list_recent(kind="crypto")) == 0


# ---------------------------------------------------------------------------
# SingleInstanceGuard + IPC tests
# ---------------------------------------------------------------------------


def test_single_instance_exclusivity_and_release(tmp_path: Path) -> None:
    app_id = f"ScreenQR_Test_{uuid.uuid4().hex[:10]}"
    guard1 = SingleInstanceGuard(app_id=app_id, ipc_port=0, state_dir=tmp_path)
    guard2 = SingleInstanceGuard(app_id=app_id, ipc_port=0, state_dir=tmp_path)

    try:
        assert guard1.acquire() is True
        # Idempotent re-acquire on same guard
        assert guard1.acquire() is True
        # Second instance must fail to acquire
        assert guard2.acquire() is False

        guard1.release()
        assert guard1.is_acquired is False

        # Now guard2 can acquire
        assert guard2.acquire() is True
    finally:
        guard1.release()
        guard2.release()


def test_single_instance_ipc_wakeup_and_auth(tmp_path: Path) -> None:
    app_id = f"ScreenQR_IPC_{uuid.uuid4().hex[:10]}"
    received: list[str] = []
    event = threading.Event()

    def _on_cmd(cmd: str) -> None:
        received.append(cmd)
        if len(received) >= 3:
            event.set()

    primary = SingleInstanceGuard(app_id=app_id, ipc_port=0, state_dir=tmp_path)
    secondary = SingleInstanceGuard(app_id=app_id, ipc_port=0, state_dir=tmp_path)

    try:
        assert primary.acquire() is True
        port = primary.start_ipc_listener(_on_cmd)
        assert port > 0
        assert primary.token_path.is_file()

        assert secondary.acquire() is False

        # Unauthorized client with wrong token must be rejected
        with socket.create_connection(("127.0.0.1", port), timeout=2.0) as sock:
            sock.sendall(
                (json.dumps({"token": "wrong-secret", "command": "SCAN"}) + "\n").encode("utf-8")
            )
            resp = json.loads(sock.recv(4096).decode("utf-8"))
            assert resp["ok"] is False
            assert resp["error"] == "unauthorized"
        assert received == []

        # Authorized wakeup commands from second launch
        assert secondary.signal_existing("SCAN") is True
        assert secondary.signal_existing("SNIP") is True
        assert secondary.signal_existing("SETTINGS") is True
        assert event.wait(timeout=2.0)
        assert received == ["SCAN", "SNIP", "SETTINGS"]
    finally:
        primary.release()
        secondary.release()

    # After release, token file is cleaned up and signaling fails cleanly
    assert not primary.token_path.exists()
    assert secondary.signal_existing("SCAN") is False


def test_single_instance_posix_flock_branch_mocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify POSIX flock lock acquisition, conflict detection, and unlock even on Windows."""
    locked_fds: set[int] = set()
    active_lock_held = {"held": False}

    fake_fcntl = types.ModuleType("fcntl")
    fake_fcntl.LOCK_EX = 2  # type: ignore[attr-defined]
    fake_fcntl.LOCK_NB = 4  # type: ignore[attr-defined]
    fake_fcntl.LOCK_UN = 8  # type: ignore[attr-defined]

    def _fake_flock(fd: int, op: int) -> None:
        if op & 8:  # LOCK_UN
            locked_fds.discard(fd)
            active_lock_held["held"] = False
            return
        if active_lock_held["held"]:
            raise BlockingIOError("Resource temporarily unavailable")
        active_lock_held["held"] = True
        locked_fds.add(fd)

    fake_fcntl.flock = _fake_flock  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "fcntl", fake_fcntl)
    monkeypatch.setattr("screenqr.core.instance.sys.platform", "linux")

    app_id = f"ScreenQR_POSIX_{uuid.uuid4().hex[:8]}"
    g1 = SingleInstanceGuard(app_id=app_id, ipc_port=0, state_dir=tmp_path)
    g2 = SingleInstanceGuard(app_id=app_id, ipc_port=0, state_dir=tmp_path)
    try:
        assert g1.acquire() is True
        assert g2.acquire() is False
        g1.release()
        assert g2.acquire() is True
    finally:
        g1.release()
        g2.release()
