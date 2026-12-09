"""Comprehensive tests for global hotkeys, Hold-to-Scan radar, and cross-OS autostart."""

from __future__ import annotations

from pathlib import Path
import plistlib
import sys
import threading
import time
from types import SimpleNamespace
from unittest import mock
from xml.etree import ElementTree as ET

import pytest

from screenqr.contracts import AutostartStatus
from screenqr.platform import autostart
from screenqr.platform.hotkeys import (
    HoldToScanStateMachine,
    HotkeyManager,
    MOD_ALT,
    MOD_CONTROL,
    MOD_NOREPEAT,
    MOD_SHIFT,
    MOD_WIN,
    format_hotkey,
    key_to_win32_vk,
    modifiers_to_win32_flags,
    parse_hotkey,
)


# ======================================================================
# 1. Hotkey parser & normalization tests
# ======================================================================


class TestHotkeyParser:
    @pytest.mark.parametrize(
        ("spec", "expected_mods", "expected_key"),
        [
            ("ctrl+shift+q", frozenset({"ctrl", "shift"}), "q"),
            ("Ctrl + Shift + Q", frozenset({"ctrl", "shift"}), "q"),
            ("cmd+alt+q", frozenset({"cmd", "alt"}), "q"),
            ("Command+Option+A", frozenset({"cmd", "alt"}), "a"),
            ("win+shift+s", frozenset({"cmd", "shift"}), "s"),
            ("super+ctrl+f9", frozenset({"cmd", "ctrl"}), "f9"),
            ("<ctrl>+<shift>+q", frozenset({"ctrl", "shift"}), "q"),
            ("F12", frozenset(), "f12"),
            ("printscreen", frozenset(), "printscreen"),
            ("ctrl+space", frozenset({"ctrl"}), "space"),
            ("alt+1", frozenset({"alt"}), "1"),
            ("ctrl+shift+minus", frozenset({"ctrl", "shift"}), "minus"),
        ],
    )
    def test_parse_valid_hotkeys(
        self, spec: str, expected_mods: frozenset[str], expected_key: str
    ) -> None:
        mods, key = parse_hotkey(spec)
        assert mods == expected_mods
        assert key == expected_key

    @pytest.mark.parametrize(
        "bad_spec",
        [
            "",
            "   ",
            "ctrl+shift",  # missing main key
            "ctrl+q+a",  # two main keys
            "ctrl++q",  # empty segment
            "+ctrl+q",
            "ctrl+shift+unknownkey99",
            "ctrl+f25",
            "ctrl+f0",
        ],
    )
    def test_parse_invalid_hotkeys_raise(self, bad_spec: str) -> None:
        with pytest.raises(ValueError):
            parse_hotkey(bad_spec)

    def test_format_hotkey_canonical_order(self) -> None:
        mods, key = parse_hotkey("shift+alt+ctrl+win+q")
        assert format_hotkey(mods, key) == "ctrl+cmd+alt+shift+q"

    def test_win32_vk_and_modifier_flags(self) -> None:
        assert key_to_win32_vk("q") == ord("Q")
        assert key_to_win32_vk("a") == ord("A")
        assert key_to_win32_vk("7") == ord("7")
        assert key_to_win32_vk("f1") == 0x70
        assert key_to_win32_vk("f12") == 0x7B
        assert key_to_win32_vk("space") == 0x20

        flags = modifiers_to_win32_flags(frozenset({"ctrl", "alt", "shift", "cmd"}))
        assert flags == (MOD_CONTROL | MOD_ALT | MOD_SHIFT | MOD_WIN | MOD_NOREPEAT)
        assert modifiers_to_win32_flags(frozenset({"ctrl"}), norepeat=False) == MOD_CONTROL


# ======================================================================
# 2. Hold-to-Scan live radar state machine tests
# ======================================================================


class TestHoldToScanStateMachine:
    def test_press_ticks_release_lifecycle(self) -> None:
        events: list[str] = []
        end_evt = threading.Event()
        tick_ready = threading.Event()
        held = {"down": True}

        def on_start() -> None:
            events.append("start")

        def on_tick() -> None:
            events.append("tick")
            if events.count("tick") >= 3:
                tick_ready.set()

        def on_end() -> None:
            events.append("end")
            end_evt.set()

        baseline_threads = threading.active_count()
        sm = HoldToScanStateMachine(
            is_held_fn=lambda: held["down"],
            on_hold_start=on_start,
            on_hold_tick=on_tick,
            on_hold_end=on_end,
            poll_hz=40,
            enabled=True,
        )
        sm.start()
        try:
            assert sm.state == "idle"
            assert sm.trigger_press() is True
            assert sm.is_holding is True
            # Duplicate press while holding is ignored
            assert sm.trigger_press() is False

            assert tick_ready.wait(timeout=2.0), f"Expected >=3 ticks, got {events}"
            held["down"] = False
            sm.trigger_release()
            assert end_evt.wait(timeout=2.0), f"Expected on_hold_end, got {events}"

            assert sm.state == "idle"
            assert events[0] == "start"
            assert events[-1] == "end"
            assert events.count("start") == 1
            assert events.count("end") == 1
            assert events.count("tick") >= 3
        finally:
            sm.stop()

        assert threading.active_count() == baseline_threads

    def test_brief_tap_still_pairs_start_and_end(self) -> None:
        events: list[str] = []
        end_evt = threading.Event()

        sm = HoldToScanStateMachine(
            is_held_fn=lambda: False,
            on_hold_start=lambda: events.append("start"),
            on_hold_tick=lambda: events.append("tick"),
            on_hold_end=lambda: (events.append("end"), end_evt.set()),
            poll_hz=20,
        )
        sm.start()
        try:
            assert sm.trigger_press() is True
            assert end_evt.wait(timeout=2.0)
            assert events == ["start", "end"]
        finally:
            sm.stop()

    def test_disabled_blocks_and_mid_hold_disable_ends_cleanly(self) -> None:
        events: list[str] = []
        tick_seen = threading.Event()
        end_evt = threading.Event()

        sm = HoldToScanStateMachine(
            is_held_fn=lambda: True,
            on_hold_start=lambda: events.append("start"),
            on_hold_tick=lambda: (events.append("tick"), tick_seen.set()),
            on_hold_end=lambda: (events.append("end"), end_evt.set()),
            poll_hz=30,
            enabled=False,
        )
        sm.start()
        try:
            assert sm.trigger_press() is False
            assert events == []

            sm.configure(enabled=True)
            assert sm.trigger_press() is True
            assert tick_seen.wait(timeout=2.0)

            # Disabling mid-hold must end session cleanly
            sm.configure(enabled=False)
            assert end_evt.wait(timeout=2.0)
            assert events[0] == "start"
            assert events[-1] == "end"
            assert events.count("end") == 1
        finally:
            sm.stop()

    def test_stop_mid_hold_emits_end_and_joins_thread(self) -> None:
        tick_seen = threading.Event()
        events: list[str] = []
        baseline = threading.active_count()

        sm = HoldToScanStateMachine(
            is_held_fn=lambda: True,
            on_hold_start=lambda: events.append("start"),
            on_hold_tick=lambda: (events.append("tick"), tick_seen.set()),
            on_hold_end=lambda: events.append("end"),
            poll_hz=30,
        )
        sm.start()
        assert sm.trigger_press() is True
        assert tick_seen.wait(timeout=2.0)
        sm.stop()

        assert events[0] == "start"
        assert events[-1] == "end"
        assert events.count("end") == 1
        assert threading.active_count() == baseline

    def test_callback_exception_does_not_wedge_state_machine(self) -> None:
        end_evt = threading.Event()
        calls = {"ticks": 0}

        def bad_tick() -> None:
            calls["ticks"] += 1
            raise RuntimeError("boom in tick")

        sm = HoldToScanStateMachine(
            is_held_fn=lambda: calls["ticks"] < 2,
            on_hold_start=lambda: None,
            on_hold_tick=bad_tick,
            on_hold_end=lambda: end_evt.set(),
            poll_hz=40,
        )
        sm.start()
        try:
            assert sm.trigger_press() is True
            assert end_evt.wait(timeout=2.0)
            assert calls["ticks"] == 2
            assert sm.state == "idle"
        finally:
            sm.stop()


# ======================================================================
# 3. HotkeyManager Win32 RegisterHotKey & pynput lifecycle tests
# ======================================================================


class TestHotkeyManager:
    @pytest.mark.skipif(sys.platform != "win32", reason="Win32 RegisterHotKey test")
    def test_win32_register_update_stop_zero_leaked_threads(self) -> None:
        baseline = threading.active_count()
        mgr = HotkeyManager(
            hotkey_scan="ctrl+shift+f10",
            hotkey_hold="ctrl+alt+f10",
            hotkey_snip="ctrl+shift+f11",
            hold_poll_hz=15,
            backend="win32",
        )
        assert mgr.is_running() is False
        assert mgr.start() is True
        try:
            assert mgr.is_running() is True
            assert mgr.active_backend == "win32"
            assert mgr.registration_errors == {}
            assert threading.active_count() > baseline

            # Idempotent second start
            assert mgr.start() is True

            # Live hotkey reconfiguration while running
            assert mgr.update_hotkeys(
                hotkey_scan="ctrl+shift+f9",
                hotkey_hold="ctrl+alt+f9",
                hotkey_snip="ctrl+shift+f8",
                hold_enabled=True,
                hold_poll_hz=20,
            )
            assert mgr.registration_errors == {}
            assert mgr.hold_state_machine.poll_hz == 20

            # Invalid update raises ValueError without stopping manager
            with pytest.raises(ValueError):
                mgr.update_hotkeys(hotkey_scan="not_a_real_key_xyz")
            assert mgr.is_running() is True
        finally:
            mgr.stop()

        assert mgr.is_running() is False
        assert mgr.active_backend is None
        assert threading.active_count() == baseline

        # Restart cycle works cleanly
        with mgr:
            assert mgr.is_running() is True
            assert mgr.active_backend == "win32"
        assert mgr.is_running() is False
        assert threading.active_count() == baseline

    def test_pynput_chord_tracking_instant_and_hold_simulation(self) -> None:
        scan_evt = threading.Event()
        snip_evt = threading.Event()
        hold_events: list[str] = []
        hold_ticks_ready = threading.Event()
        hold_ended = threading.Event()
        scan_count = {"n": 0}

        def on_scan() -> None:
            scan_count["n"] += 1
            scan_evt.set()

        def on_hold_tick() -> None:
            hold_events.append("tick")
            if hold_events.count("tick") >= 2:
                hold_ticks_ready.set()

        baseline = threading.active_count()
        mgr = HotkeyManager(
            hotkey_scan="ctrl+shift+q",
            hotkey_hold="ctrl+alt+q",
            hotkey_snip="ctrl+shift+a",
            on_scan=on_scan,
            on_snip=snip_evt.set,
            on_hold_start=lambda: hold_events.append("start"),
            on_hold_tick=on_hold_tick,
            on_hold_end=lambda: (hold_events.append("end"), hold_ended.set()),
            hold_poll_hz=40,
            backend="pynput",
        )

        # Mock pynput.keyboard.Listener so we never hook real OS input in tests
        fake_listener = mock.MagicMock()
        fake_listener.start.return_value = None
        fake_listener.stop.return_value = None
        fake_listener.join.return_value = None

        with mock.patch("pynput.keyboard.Listener", return_value=fake_listener):
            assert mgr.start() is True
            try:
                assert mgr.active_backend == "pynput"
                k_ctrl = SimpleNamespace(name="ctrl_l")
                k_shift = SimpleNamespace(name="shift_l")
                k_alt = SimpleNamespace(name="alt_l")
                # Simulate Cyrillic keyboard layout where char is 'й' but VK is 0x51 ('Q')
                k_q_cyrillic = SimpleNamespace(vk=0x51, char="й")
                k_a = SimpleNamespace(vk=0x41, char="\x01")

                # 1) Instant scan: press Ctrl+Shift+Q (repeated keydown while held must NOT double-fire)
                mgr._pynput_on_press(k_ctrl)
                mgr._pynput_on_press(k_shift)
                mgr._pynput_on_press(k_q_cyrillic)
                mgr._pynput_on_press(k_q_cyrillic)
                assert scan_evt.wait(timeout=2.0)
                time.sleep(0.05)
                assert scan_count["n"] == 1
                mgr._pynput_on_release(k_q_cyrillic)

                # 2) Region snip: press A while Ctrl+Shift still down
                mgr._pynput_on_press(k_a)
                assert snip_evt.wait(timeout=2.0)
                mgr._pynput_on_release(k_a)
                mgr._pynput_on_release(k_shift)

                # 3) Hold-to-Scan: Ctrl+Alt+Q -> start, ticks, release -> end
                mgr._pynput_on_press(k_alt)
                mgr._pynput_on_press(k_q_cyrillic)
                assert hold_ticks_ready.wait(timeout=2.0), f"Hold events: {hold_events}"
                mgr._pynput_on_release(k_q_cyrillic)
                assert hold_ended.wait(timeout=2.0), f"Hold events: {hold_events}"
                mgr._pynput_on_release(k_alt)
                mgr._pynput_on_release(k_ctrl)

                assert hold_events[0] == "start"
                assert hold_events[-1] == "end"
                assert hold_events.count("start") == 1
                assert hold_events.count("end") == 1
                assert hold_events.count("tick") >= 2

                # 4) Pause blocks further scans
                mgr.pause()
                assert mgr.is_paused() is True
                mgr._pynput_on_press(k_ctrl)
                mgr._pynput_on_press(k_shift)
                mgr._pynput_on_press(k_q_cyrillic)
                time.sleep(0.05)
                assert scan_count["n"] == 1
                mgr.resume()
                assert mgr.is_paused() is False
            finally:
                mgr.stop()

        assert mgr.is_running() is False
        assert threading.active_count() == baseline

    def test_contract_callback_keyword_aliases(self) -> None:
        instant_evt = threading.Event()
        snip_evt = threading.Event()
        mgr = HotkeyManager(
            hotkey_scan="ctrl+shift+q",
            hotkey_snip="ctrl+shift+a",
            on_instant_scan=instant_evt.set,
            on_snip_scan=snip_evt.set,
            hold_scan_enabled=False,
            backend="pynput",
        )
        fake_listener = mock.MagicMock()
        with mock.patch("pynput.keyboard.Listener", return_value=fake_listener):
            assert mgr.start() is True
            try:
                mgr._handle_triggered_action("scan")
                mgr._handle_triggered_action("snip")
                assert instant_evt.wait(timeout=2.0)
                assert snip_evt.wait(timeout=2.0)
            finally:
                mgr.stop()


# ======================================================================
# 4. Cross-OS Autostart & Reboot Persistence tests
# ======================================================================


class TestAutostart:
    def test_windows_dry_run_never_mutates_registry_or_schtasks(self) -> None:
        cmd = [r"C:\Program Files\ScreenQR\ScreenQR.exe", "--tray"]
        with (
            mock.patch.object(autostart, "_win32_write_run_value") as mock_write,
            mock.patch.object(autostart, "_win32_delete_run_value") as mock_del,
            mock.patch.object(autostart, "_win32_create_scheduled_task") as mock_task_add,
            mock.patch.object(autostart, "_win32_delete_scheduled_task") as mock_task_del,
        ):
            st_enable = autostart.enable_autostart(
                executable_cmd=cmd,
                use_watchdog=True,
                dry_run=True,
                platform_override="win32",
            )
            assert isinstance(st_enable, AutostartStatus)
            assert st_enable.supported is True
            assert st_enable.enabled is True
            assert st_enable.platform == "win32"
            assert st_enable.mechanism == "hkcu_run+task_scheduler"
            assert autostart.WINDOWS_RUN_TARGET in st_enable.target_path
            assert "[dry-run]" in st_enable.details
            assert "<RestartOnFailure>" in st_enable.details

            st_enable_no_wd = autostart.enable_autostart(
                executable_cmd=cmd,
                use_watchdog=False,
                dry_run=True,
                platform_override="win32",
            )
            assert st_enable_no_wd.mechanism == "hkcu_run"
            assert st_enable_no_wd.enabled is True

            st_disable = autostart.disable_autostart(
                dry_run=True,
                platform_override="win32",
            )
            assert st_disable.supported is True
            assert st_disable.enabled is False
            assert st_disable.platform == "win32"
            assert "[dry-run]" in st_disable.details

            mock_write.assert_not_called()
            mock_del.assert_not_called()
            mock_task_add.assert_not_called()
            mock_task_del.assert_not_called()

    def test_windows_task_scheduler_xml_validity(self) -> None:
        xml_text = autostart.render_windows_task_xml(
            [r"C:\Program Files\ScreenQR & Tools\ScreenQR.exe", "--tray"]
        )
        root = ET.fromstring(xml_text)
        ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}

        assert root.attrib.get("version") == "1.2"
        assert root.findtext("t:Principals/t:Principal/t:RunLevel", namespaces=ns) == "LeastPrivilege"
        assert root.findtext("t:Principals/t:Principal/t:LogonType", namespaces=ns) == "InteractiveToken"
        assert root.find("t:Triggers/t:LogonTrigger", namespaces=ns) is not None
        assert root.findtext("t:Settings/t:RestartOnFailure/t:Interval", namespaces=ns) == "PT1M"
        assert root.findtext("t:Settings/t:RestartOnFailure/t:Count", namespaces=ns) == "999"
        assert (
            root.findtext("t:Actions/t:Exec/t:Command", namespaces=ns)
            == r"C:\Program Files\ScreenQR & Tools\ScreenQR.exe"
        )
        assert root.findtext("t:Actions/t:Exec/t:Arguments", namespaces=ns) == "--tray"

    def test_get_autostart_status_host_and_overrides(self) -> None:
        host_status = autostart.get_autostart_status()
        assert isinstance(host_status, AutostartStatus)
        assert host_status.supported is True

        unsupported = autostart.get_autostart_status(platform_override="freebsd14")
        assert unsupported.supported is False
        assert unsupported.enabled is False
        assert unsupported.mechanism == "unsupported"

    def test_macos_plist_xml_validity_and_temp_home_lifecycle(self, tmp_path: Path) -> None:
        cmd = ["/Applications/ScreenQR.app/Contents/MacOS/ScreenQR", "--tray"]
        plist_xml = autostart.render_macos_plist(cmd)
        parsed = plistlib.loads(plist_xml.encode("utf-8"))

        assert parsed["Label"] == "com.screenqr.agent"
        assert parsed["ProgramArguments"] == cmd
        assert parsed["RunAtLoad"] is True
        assert parsed["KeepAlive"] is True

        # Dry run writes nothing
        dry = autostart.enable_autostart(
            executable_cmd=cmd,
            dry_run=True,
            platform_override="darwin",
            home_dir=tmp_path,
        )
        assert dry.enabled is True
        assert not autostart.get_macos_plist_path(tmp_path).exists()

        # Real write into isolated tmp_path home
        st_on = autostart.enable_autostart(
            executable_cmd=cmd,
            dry_run=False,
            platform_override="darwin",
            home_dir=tmp_path,
        )
        plist_file = autostart.get_macos_plist_path(tmp_path)
        assert st_on.enabled is True
        assert plist_file.is_file()
        assert plistlib.loads(plist_file.read_bytes())["KeepAlive"] is True

        st_check = autostart.get_autostart_status(
            platform_override="darwin", home_dir=tmp_path
        )
        assert st_check.enabled is True
        assert st_check.mechanism == "launchd_agent"

        st_off = autostart.disable_autostart(
            dry_run=False, platform_override="darwin", home_dir=tmp_path
        )
        assert st_off.enabled is False
        assert not plist_file.exists()

    def test_linux_systemd_and_desktop_rendering_and_lifecycle(self, tmp_path: Path) -> None:
        cmd = ["/opt/Screen QR/bin/python3", "-m", "screenqr", "--tray"]
        unit = autostart.render_linux_systemd_unit(cmd)
        assert "[Unit]" in unit
        assert "[Service]" in unit
        assert "[Install]" in unit
        assert 'ExecStart="/opt/Screen QR/bin/python3" -m screenqr --tray' in unit
        assert "Restart=always" in unit
        assert "RestartSec=2" in unit

        desktop = autostart.render_linux_desktop_entry(cmd)
        assert "[Desktop Entry]" in desktop
        assert "Type=Application" in desktop
        assert "Name=ScreenQR" in desktop
        assert 'Exec="/opt/Screen QR/bin/python3" -m screenqr --tray' in desktop
        assert "Terminal=false" in desktop
        assert "X-GNOME-Autostart-enabled=true" in desktop

        # Dry run writes nothing
        dry = autostart.enable_autostart(
            executable_cmd=cmd,
            use_watchdog=True,
            dry_run=True,
            platform_override="linux",
            home_dir=tmp_path,
        )
        assert dry.enabled is True
        assert not autostart.get_linux_systemd_unit_path(tmp_path).exists()
        assert not autostart.get_linux_desktop_entry_path(tmp_path).exists()

        # Real write into isolated tmp_path home
        st_on = autostart.enable_autostart(
            executable_cmd=cmd,
            use_watchdog=True,
            dry_run=False,
            platform_override="linux",
            home_dir=tmp_path,
        )
        svc_path = autostart.get_linux_systemd_unit_path(tmp_path)
        desk_path = autostart.get_linux_desktop_entry_path(tmp_path)
        assert st_on.enabled is True
        assert svc_path.is_file()
        assert desk_path.is_file()
        assert "Restart=always" in svc_path.read_text(encoding="utf-8")
        assert "[Desktop Entry]" in desk_path.read_text(encoding="utf-8")

        st_check = autostart.get_autostart_status(
            platform_override="linux", home_dir=tmp_path
        )
        assert st_check.enabled is True
        assert st_check.mechanism == "systemd_user+xdg_autostart"

        st_off = autostart.disable_autostart(
            dry_run=False, platform_override="linux", home_dir=tmp_path
        )
        assert st_off.enabled is False
        assert not svc_path.exists()
        assert not desk_path.exists()

    def test_invalid_executable_cmd_rejected(self) -> None:
        with pytest.raises(ValueError):
            autostart.render_macos_plist([])
        with pytest.raises(ValueError):
            autostart.render_linux_systemd_unit(["/usr/bin/python3\nExecStart=/bin/evil"])
        with pytest.raises(ValueError):
            autostart.render_linux_desktop_entry(["/usr/bin/screenqr\r\nHidden=true"])
        with pytest.raises(ValueError):
            autostart.render_windows_task_xml([""])

    def test_zero_hardcoded_user_paths_in_platform_runtime_modules(self) -> None:
        hotkeys_src = Path(autostart.__file__).with_name("hotkeys.py").read_text(encoding="utf-8")
        autostart_src = Path(autostart.__file__).read_text(encoding="utf-8")
        for label, src in (("hotkeys.py", hotkeys_src), ("autostart.py", autostart_src)):
            assert "C:\\Users\\" not in src, f"Hardcoded user path found in {label}"
            assert "/Users/" not in src, f"Hardcoded macOS user path found in {label}"
