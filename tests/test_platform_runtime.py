"""Comprehensive tests for global hotkeys, Hold-to-Scan radar, and cross-OS autostart."""

from __future__ import annotations

import configparser
from pathlib import Path
import plistlib
import re
import subprocess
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
        assert autostart.WINDOWS_TASK_NAME == "ScreenQR-Watchdog"
        xml_text = autostart.render_windows_task_xml(
            [r"C:\Program Files\ScreenQR & Tools\ScreenQR.exe", "--tray"]
        )
        root = ET.fromstring(xml_text)
        ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}

        assert root.attrib.get("version") == "1.2"
        assert root.findtext("t:Principals/t:Principal/t:RunLevel", namespaces=ns) == "LeastPrivilege"
        assert root.findtext("t:Principals/t:Principal/t:LogonType", namespaces=ns) == "InteractiveToken"
        assert root.find("t:Triggers/t:LogonTrigger", namespaces=ns) is not None
        assert root.findtext("t:Triggers/t:LogonTrigger/t:Enabled", namespaces=ns) == "true"
        assert root.findtext("t:Triggers/t:LogonTrigger/t:Delay", namespaces=ns) == "PT5S"
        assert root.findtext("t:Triggers/t:LogonTrigger/t:Repetition/t:Interval", namespaces=ns) == "PT5M"
        assert (
            root.findtext("t:Triggers/t:LogonTrigger/t:Repetition/t:StopAtDurationEnd", namespaces=ns)
            == "false"
        )
        assert root.findtext("t:Settings/t:MultipleInstancesPolicy", namespaces=ns) == "IgnoreNew"
        assert root.findtext("t:Settings/t:DisallowStartIfOnBatteries", namespaces=ns) == "false"
        assert root.findtext("t:Settings/t:StopIfGoingOnBatteries", namespaces=ns) == "false"
        assert root.findtext("t:Settings/t:StartWhenAvailable", namespaces=ns) == "true"
        assert root.findtext("t:Settings/t:AllowStartOnDemand", namespaces=ns) == "true"
        assert root.findtext("t:Settings/t:ExecutionTimeLimit", namespaces=ns) == "PT0S"
        assert root.findtext("t:Settings/t:Priority", namespaces=ns) == "7"
        assert root.findtext("t:Settings/t:RestartOnFailure/t:Interval", namespaces=ns) == "PT1M"
        assert root.findtext("t:Settings/t:RestartOnFailure/t:Count", namespaces=ns) == "999"
        assert (
            root.findtext("t:Actions/t:Exec/t:Command", namespaces=ns)
            == r"C:\Program Files\ScreenQR & Tools\ScreenQR.exe"
        )
        assert root.findtext("t:Actions/t:Exec/t:Arguments", namespaces=ns) == "--ensure-running"

    @pytest.mark.parametrize(
        ("cmd", "expected_args"),
        [
            ([r"C:\App\ScreenQR.exe", "--tray"], "--ensure-running"),
            ([r"C:\App\.venv\Scripts\pythonw.exe", "-m", "screenqr", "--tray"], "-m screenqr --ensure-running"),
            ([r"C:\App\ScreenQR.exe"], "--ensure-running"),
            ([r"C:\App\ScreenQR.exe", "--ensure-running"], "--ensure-running"),
            ([r"C:\App\ScreenQR.exe", "--tray", "--verbose"], "--ensure-running --verbose"),
        ],
    )
    def test_windows_watchdog_command_normalization(
        self, cmd: list[str], expected_args: str
    ) -> None:
        xml_text = autostart.render_windows_task_xml(cmd)
        root = ET.fromstring(xml_text)
        ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
        assert root.findtext("t:Actions/t:Exec/t:Command", namespaces=ns) == cmd[0]
        assert root.findtext("t:Actions/t:Exec/t:Arguments", namespaces=ns) == expected_args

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
        assert parsed["ProcessType"] == "Background"
        assert parsed["ThrottleInterval"] == 5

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
        written_plist = plistlib.loads(plist_file.read_bytes())
        assert written_plist["KeepAlive"] is True
        assert written_plist["ProcessType"] == "Background"
        assert written_plist["ThrottleInterval"] == 5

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
        assert "RestartSec=3" in unit
        assert "Nice=5" in unit
        assert "MemoryHigh=96M" in unit
        assert "StartLimitIntervalSec=0" in unit

        parser = configparser.ConfigParser(interpolation=None)
        parser.read_string(unit)
        assert parser["Unit"]["StartLimitIntervalSec"] == "0"
        assert parser["Service"]["Restart"] == "always"
        assert parser["Service"]["RestartSec"] == "3"
        assert parser["Service"]["Nice"] == "5"
        assert parser["Service"]["MemoryHigh"] == "96M"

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


# ======================================================================
# 5. Cross-OS Installer Templates & Windows install.ps1 Verification
# ======================================================================


class TestInstallerTemplatesAndScripts:
    @staticmethod
    def _repo_root() -> Path:
        return Path(__file__).resolve().parents[1]

    @staticmethod
    def _extract_install_ps1_task_xml(ps1_text: str) -> str:
        match = re.search(
            r'\$xmlContent\s*=\s*@"\r?\n(<\?xml.*?</Task>)\r?\n"@',
            ps1_text,
            flags=re.DOTALL,
        )
        assert match is not None, "Could not locate embedded Task Scheduler XML in install.ps1"
        sample_xml = match.group(1)
        sample_xml = sample_xml.replace("$escapedUser", r"TESTHOST\TestUser")
        sample_xml = sample_xml.replace("$escapedCmd", r"C:\Local\ScreenQR\ScreenQR.exe")
        sample_xml = sample_xml.replace("$escapedArgs", "--ensure-running")
        sample_xml = sample_xml.replace("$escapedDir", r"C:\Local\ScreenQR")
        return sample_xml

    def test_macos_plist_template_lf_and_background_qos(self) -> None:
        plist_tpl = self._repo_root() / "installers" / "macos" / "com.screenqr.agent.plist.tpl"
        raw = plist_tpl.read_bytes()
        assert b"\r\n" not in raw, "com.screenqr.agent.plist.tpl must use pure LF endings"

        parsed = plistlib.loads(raw)
        assert parsed["Label"] == "com.screenqr.agent"
        assert parsed["RunAtLoad"] is True
        assert parsed["KeepAlive"] is True
        assert parsed["ThrottleInterval"] == 5
        assert parsed["ProcessType"] == "Background"
        assert "--tray" in parsed["ProgramArguments"]

    def test_linux_systemd_template_lf_and_resource_limits(self) -> None:
        svc_tpl = self._repo_root() / "installers" / "linux" / "screenqr.service.tpl"
        raw = svc_tpl.read_bytes()
        assert b"\r\n" not in raw, "screenqr.service.tpl must use pure LF endings"

        parser = configparser.ConfigParser(interpolation=None)
        parser.read_string(raw.decode("utf-8"))
        assert parser["Unit"]["StartLimitIntervalSec"] == "0"
        assert parser["Service"]["Restart"] == "always"
        assert parser["Service"]["RestartSec"] == "3"
        assert parser["Service"]["Nice"] == "5"
        assert parser["Service"]["MemoryHigh"] == "96M"

    def test_windows_install_ps1_watchdog_xml_and_portability(self) -> None:
        install_ps1 = self._repo_root() / "installers" / "windows" / "install.ps1"
        text = install_ps1.read_text(encoding="utf-8")

        assert "C:\\Users\\" not in text
        assert "/Users/" not in text
        assert '$LaunchTrayArgs = "--tray"' in text
        assert '$LaunchWatchdogArgs = "--ensure-running"' in text
        assert '$LaunchTrayArgs = "-m screenqr --tray"' in text
        assert '$LaunchWatchdogArgs = "-m screenqr --ensure-running"' in text
        assert '-Arguments $LaunchWatchdogArgs' in text

        xml_text = self._extract_install_ps1_task_xml(text)
        root = ET.fromstring(xml_text)
        ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
        assert root.attrib.get("version") == "1.2"
        assert root.findtext("t:Triggers/t:LogonTrigger/t:Enabled", namespaces=ns) == "true"
        assert root.findtext("t:Triggers/t:LogonTrigger/t:Delay", namespaces=ns) == "PT5S"
        assert root.findtext("t:Triggers/t:LogonTrigger/t:Repetition/t:Interval", namespaces=ns) == "PT5M"
        assert (
            root.findtext("t:Triggers/t:LogonTrigger/t:Repetition/t:StopAtDurationEnd", namespaces=ns)
            == "false"
        )
        assert root.findtext("t:Settings/t:MultipleInstancesPolicy", namespaces=ns) == "IgnoreNew"
        assert root.findtext("t:Settings/t:DisallowStartIfOnBatteries", namespaces=ns) == "false"
        assert root.findtext("t:Settings/t:StopIfGoingOnBatteries", namespaces=ns) == "false"
        assert root.findtext("t:Settings/t:StartWhenAvailable", namespaces=ns) == "true"
        assert root.findtext("t:Settings/t:AllowStartOnDemand", namespaces=ns) == "true"
        assert root.findtext("t:Settings/t:ExecutionTimeLimit", namespaces=ns) == "PT0S"
        assert root.findtext("t:Settings/t:Priority", namespaces=ns) == "7"
        assert root.findtext("t:Settings/t:RestartOnFailure/t:Interval", namespaces=ns) == "PT1M"
        assert root.findtext("t:Settings/t:RestartOnFailure/t:Count", namespaces=ns) == "999"
        assert root.findtext("t:Actions/t:Exec/t:Arguments", namespaces=ns) == "--ensure-running"

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell AST & DryRun test")
    def test_windows_install_ps1_powershell_ast_schema_and_dry_run(self, tmp_path: Path) -> None:
        install_ps1 = self._repo_root() / "installers" / "windows" / "install.ps1"
        ps_exe = "powershell.exe"
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        # 1) Validate PowerShell AST (zero syntax/parse errors) and native Task Scheduler schema
        autostart_xml = autostart.render_windows_task_xml(
            [r"C:\Local\ScreenQR\ScreenQR.exe", "--tray"]
        ).replace('encoding="UTF-8"', 'encoding="UTF-16"', 1)
        install_xml = self._extract_install_ps1_task_xml(install_ps1.read_text(encoding="utf-8"))
        auto_xml_file = tmp_path / "autostart_task.xml"
        inst_xml_file = tmp_path / "install_task.xml"
        auto_xml_file.write_bytes(autostart_xml.encode("utf-16"))
        inst_xml_file.write_bytes(install_xml.encode("utf-16"))

        ps_check = (
            "$ErrorActionPreference='Stop';"
            "$tokens=$null;$errors=$null;"
            f"[void][System.Management.Automation.Language.Parser]::ParseFile('{install_ps1}', [ref]$tokens, [ref]$errors);"
            "if ($errors.Count -gt 0) { $errors | ForEach-Object { Write-Error $_.Message }; exit 2 };"
            "$svc = New-Object -ComObject Schedule.Service; $svc.Connect();"
            f"foreach ($f in @('{auto_xml_file}','{inst_xml_file}')) {{"
            "  $xml = [System.IO.File]::ReadAllText($f, [System.Text.Encoding]::Unicode);"
            "  $td = $svc.NewTask(0); $td.XmlText = $xml;"
            "  $tr = $td.Triggers.Item(1);"
            "  if ($tr.Delay -ne 'PT5S' -or $tr.Repetition.Interval -ne 'PT5M' -or $td.Settings.Priority -ne 7 -or $td.Settings.MultipleInstances -ne 2) {"
            "    throw ('Unexpected Task Scheduler settings in ' + $f)"
            "  }"
            "};"
            "Write-Output 'AST_AND_SCHEMA_OK'"
        )
        ast_proc = subprocess.run(
            [ps_exe, "-NoProfile", "-Command", ps_check],
            capture_output=True,
            text=True,
            timeout=20,
            creationflags=creationflags,
        )
        assert ast_proc.returncode == 0, f"AST/Schema check failed:\n{ast_proc.stdout}\n{ast_proc.stderr}"
        assert "AST_AND_SCHEMA_OK" in ast_proc.stdout

        # 2) Run install.ps1 -DryRun -NoStart and verify zero filesystem mutations
        dry_target = tmp_path / "dry_install_dir"
        dry_proc = subprocess.run(
            [
                ps_exe,
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(install_ps1),
                "-DryRun",
                "-NoStart",
                "-InstallDir",
                str(dry_target),
            ],
            capture_output=True,
            text=True,
            timeout=25,
            creationflags=creationflags,
        )
        assert dry_proc.returncode == 0, f"install.ps1 -DryRun failed:\n{dry_proc.stdout}\n{dry_proc.stderr}"
        assert "[DRY-RUN COMPLETE]" in dry_proc.stdout
        assert "--tray" in dry_proc.stdout
        assert "--ensure-running" in dry_proc.stdout
        assert "PT5M" in dry_proc.stdout
        assert "ScreenQR-Watchdog" in dry_proc.stdout
        assert not dry_target.exists()

        # 3) Run install.ps1 -DryRun -NoStart -NoWatchdog
        dry_nowd_target = tmp_path / "dry_nowd_dir"
        nowd_proc = subprocess.run(
            [
                ps_exe,
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(install_ps1),
                "-DryRun",
                "-NoStart",
                "-NoWatchdog",
                "-InstallDir",
                str(dry_nowd_target),
            ],
            capture_output=True,
            text=True,
            timeout=25,
            creationflags=creationflags,
        )
        assert nowd_proc.returncode == 0, f"install.ps1 -NoWatchdog failed:\n{nowd_proc.stdout}\n{nowd_proc.stderr}"
        assert "Skipping Scheduled Task watchdog" in nowd_proc.stdout
        assert not dry_nowd_target.exists()
