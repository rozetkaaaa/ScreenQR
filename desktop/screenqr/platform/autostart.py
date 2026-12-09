"""Cross-OS reboot persistence and crash-recovery watchdog management.

Supports:
  - Windows: HKCU\\Software\\Microsoft\\CurrentVersion\\Run ("ScreenQR", `--tray`)
    plus per-user Task Scheduler watchdog ("ScreenQR-Watchdog") with
    <LogonTrigger> (5s delay), 5-minute repeating `--ensure-running` health
    check, <RestartOnFailure>, and BelowNormal priority (requires zero UAC).
  - macOS: ~/Library/LaunchAgents/com.screenqr.agent.plist (RunAtLoad=true,
    KeepAlive=true, ProcessType=Background, ThrottleInterval=5).
  - Linux: ~/.config/systemd/user/screenqr.service (StartLimitIntervalSec=0,
    Restart=always, RestartSec=3, Nice=5, MemoryHigh=96M) and
    ~/.config/autostart/screenqr.desktop (XDG Autostart).

All write/delete APIs support `dry_run=True` so automated tests and previews
never mutate the host OS registry, LaunchAgents, or systemd configuration.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
import plistlib
import shlex
import subprocess
import sys
import tempfile
from xml.etree import ElementTree as ET

from screenqr.contracts import AutostartStatus

if sys.platform == "win32":
    import winreg

logger = logging.getLogger(__name__)

APP_NAME = "ScreenQR"
WINDOWS_RUN_SUBKEY = r"Software\Microsoft\CurrentVersion\Run"
WINDOWS_RUN_TARGET = rf"HKCU\{WINDOWS_RUN_SUBKEY}\{APP_NAME}"
WINDOWS_TASK_NAME = "ScreenQR-Watchdog"
WINDOWS_LEGACY_TASK_NAMES = ("ScreenQR", "ScreenQR_Autostart")
MACOS_LAUNCH_AGENT_LABEL = "com.screenqr.agent"
MACOS_PLIST_FILENAME = f"{MACOS_LAUNCH_AGENT_LABEL}.plist"
LINUX_SERVICE_FILENAME = "screenqr.service"
LINUX_DESKTOP_FILENAME = "screenqr.desktop"


def _normalize_platform(platform_override: str | None = None) -> str:
    raw = (platform_override or sys.platform).strip().lower()
    if raw.startswith("win"):
        return "win32"
    if raw in ("darwin", "macos", "osx"):
        return "darwin"
    if raw.startswith("linux"):
        return "linux"
    return raw


def _validate_executable_cmd(executable_cmd: list[str]) -> list[str]:
    if not executable_cmd or not all(isinstance(part, str) and part for part in executable_cmd):
        raise ValueError("executable_cmd must be a non-empty list of non-empty strings.")
    cleaned: list[str] = []
    for part in executable_cmd:
        if any(ch in part for ch in ("\r", "\n", "\x00")):
            raise ValueError(f"Control characters are not allowed in command argument: {part!r}")
        cleaned.append(part)
    return cleaned


def resolve_default_executable_cmd(platform_override: str | None = None) -> list[str]:
    """Build the default OS-appropriate command to launch ScreenQR in tray mode."""
    plat = _normalize_platform(platform_override)
    if getattr(sys, "frozen", False):
        return [str(Path(sys.executable).resolve()), "--tray"]

    py_exe = Path(sys.executable)
    if plat == "win32":
        pythonw = py_exe.with_name("pythonw.exe")
        if pythonw.exists():
            py_exe = pythonw
    return [str(py_exe), "-m", "screenqr", "--tray"]


def _get_home_dir(home_dir: Path | None = None) -> Path:
    return home_dir if home_dir is not None else Path.home()


def _get_xdg_config_home(home_dir: Path | None = None) -> Path:
    if home_dir is None:
        env_xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
        if env_xdg:
            return Path(env_xdg)
    return _get_home_dir(home_dir) / ".config"


def get_macos_plist_path(home_dir: Path | None = None) -> Path:
    return _get_home_dir(home_dir) / "Library" / "LaunchAgents" / MACOS_PLIST_FILENAME


def get_linux_systemd_unit_path(home_dir: Path | None = None) -> Path:
    return _get_xdg_config_home(home_dir) / "systemd" / "user" / LINUX_SERVICE_FILENAME


def get_linux_desktop_entry_path(home_dir: Path | None = None) -> Path:
    return _get_xdg_config_home(home_dir) / "autostart" / LINUX_DESKTOP_FILENAME


# ----------------------------------------------------------------------
# Template renderers (pure functions, safe to call on any OS)
# ----------------------------------------------------------------------


def render_macos_plist(executable_cmd: list[str]) -> str:
    """Render a valid macOS LaunchAgent XML plist (`RunAtLoad`, `KeepAlive`, `Background`)."""
    cmd = _validate_executable_cmd(executable_cmd)
    payload = {
        "Label": MACOS_LAUNCH_AGENT_LABEL,
        "ProgramArguments": cmd,
        "RunAtLoad": True,
        "KeepAlive": True,
        "ProcessType": "Background",
        "ThrottleInterval": 5,
    }
    raw_bytes = plistlib.dumps(payload, fmt=plistlib.FMT_XML, sort_keys=True)
    return raw_bytes.decode("utf-8")


def _format_systemd_arg(arg: str) -> str:
    if not arg or any(ch.isspace() or ch in ('"', "'", "\\", "$", "%") for ch in arg):
        escaped = arg.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
        return f'"{escaped}"'
    return arg


def render_linux_systemd_unit(executable_cmd: list[str]) -> str:
    """Render a low-overhead systemd user service unit with unlimited crash recovery."""
    cmd = _validate_executable_cmd(executable_cmd)
    exec_start = " ".join(_format_systemd_arg(part) for part in cmd)
    lines = [
        "[Unit]",
        "Description=ScreenQR - Instant On-Screen QR Code Scanner",
        "After=graphical-session.target",
        "PartOf=graphical-session.target",
        "StartLimitIntervalSec=0",
        "",
        "[Service]",
        "Type=simple",
        f"ExecStart={exec_start}",
        "Restart=always",
        "RestartSec=3",
        "Nice=5",
        "MemoryHigh=96M",
        "Environment=PYTHONUNBUFFERED=1",
        "",
        "[Install]",
        "WantedBy=graphical-session.target",
        "",
    ]
    return "\n".join(lines)


def _format_desktop_exec_arg(arg: str) -> str:
    # FreeDesktop Exec quoting rules
    needs_quote = any(
        ch.isspace() or ch in ('"', "'", "\\", "`", "$", "<", ">", "~", "|", "&", ";", "*", "?", "#", "(", ")")
        for ch in arg
    )
    escaped = arg.replace("%", "%%")
    if needs_quote:
        escaped = (
            escaped.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("$", "\\$")
            .replace("`", "\\`")
        )
        return f'"{escaped}"'
    return escaped


def render_linux_desktop_entry(executable_cmd: list[str]) -> str:
    """Render a FreeDesktop XDG autostart `.desktop` entry."""
    cmd = _validate_executable_cmd(executable_cmd)
    exec_line = " ".join(_format_desktop_exec_arg(part) for part in cmd)
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        "Version=1.0",
        f"Name={APP_NAME}",
        "GenericName=On-Screen QR Code Scanner",
        "Comment=Instant cross-OS on-screen QR code scanner with global hotkeys",
        f"Exec={exec_line}",
        "Icon=screenqr",
        "Terminal=false",
        "Categories=Utility;Graphics;",
        "StartupNotify=false",
        "X-GNOME-Autostart-enabled=true",
        "",
    ]
    return "\n".join(lines)


def _build_windows_watchdog_cmd(executable_cmd: list[str]) -> list[str]:
    """Ensure the Windows watchdog invokes ScreenQR with `--ensure-running`.

    If ScreenQR is already alive (e.g., launched via HKCU Run `--tray`),
    `--ensure-running` exits silently in <30ms with code 0 and zero UI popup.
    """
    cmd = _validate_executable_cmd(executable_cmd)
    if "--ensure-running" in cmd[1:]:
        return list(cmd)
    if "--tray" in cmd[1:]:
        return [
            cmd[0],
            *("--ensure-running" if part == "--tray" else part for part in cmd[1:]),
        ]
    return [*cmd, "--ensure-running"]


def render_windows_task_xml(executable_cmd: list[str]) -> str:
    """Render a per-user Windows Task Scheduler 1.2 XML for `ScreenQR-Watchdog`.

    Configured with `InteractiveToken` and `LeastPrivilege` (zero UAC), a
    5-second delayed `<LogonTrigger>` with an indefinite `PT5M` health-check
    `<Repetition>` invoking `--ensure-running`, `BelowNormal` priority (`7`),
    battery-safe execution, and `<RestartOnFailure>` crash recovery.
    """
    cmd = _build_windows_watchdog_cmd(executable_cmd)
    program = cmd[0]
    arguments = subprocess.list2cmdline(cmd[1:]) if len(cmd) > 1 else ""

    ns = "http://schemas.microsoft.com/windows/2004/02/mit/task"
    ET.register_namespace("", ns)

    def _el(parent: ET.Element | None, tag: str, text: str | None = None, **attrib: str) -> ET.Element:
        qtag = f"{{{ns}}}{tag}"
        elem = ET.Element(qtag, attrib) if parent is None else ET.SubElement(parent, qtag, attrib)
        if text is not None:
            elem.text = text
        return elem

    task = _el(None, "Task", version="1.2")

    reg_info = _el(task, "RegistrationInfo")
    _el(reg_info, "Author", APP_NAME)
    _el(
        reg_info,
        "Description",
        "Starts ScreenQR silently on logon, verifies it stays alive every 5 minutes (--ensure-running), and restarts automatically after unexpected exits.",
    )

    triggers = _el(task, "Triggers")
    logon = _el(triggers, "LogonTrigger")
    repetition = _el(logon, "Repetition")
    _el(repetition, "Interval", "PT5M")
    _el(repetition, "StopAtDurationEnd", "false")
    _el(logon, "Enabled", "true")
    _el(logon, "Delay", "PT5S")

    principals = _el(task, "Principals")
    principal = _el(principals, "Principal", id="Author")
    _el(principal, "LogonType", "InteractiveToken")
    _el(principal, "RunLevel", "LeastPrivilege")

    settings = _el(task, "Settings")
    _el(settings, "MultipleInstancesPolicy", "IgnoreNew")
    _el(settings, "DisallowStartIfOnBatteries", "false")
    _el(settings, "StopIfGoingOnBatteries", "false")
    _el(settings, "AllowHardTerminate", "true")
    _el(settings, "StartWhenAvailable", "true")
    _el(settings, "RunOnlyIfNetworkAvailable", "false")
    idle = _el(settings, "IdleSettings")
    _el(idle, "StopOnIdleEnd", "false")
    _el(idle, "RestartOnIdle", "false")
    _el(settings, "AllowStartOnDemand", "true")
    _el(settings, "Enabled", "true")
    _el(settings, "Hidden", "false")
    _el(settings, "RunOnlyIfIdle", "false")
    _el(settings, "WakeToRun", "false")
    _el(settings, "ExecutionTimeLimit", "PT0S")
    _el(settings, "Priority", "7")
    restart = _el(settings, "RestartOnFailure")
    _el(restart, "Interval", "PT1M")
    _el(restart, "Count", "999")

    actions = _el(task, "Actions", Context="Author")
    exec_el = _el(actions, "Exec")
    _el(exec_el, "Command", program)
    if arguments:
        _el(exec_el, "Arguments", arguments)

    ET.indent(task, space="  ")
    body = ET.tostring(task, encoding="unicode")
    return f'<?xml version="1.0" encoding="UTF-8"?>\n{body}\n'


# ----------------------------------------------------------------------
# Platform helpers
# ----------------------------------------------------------------------


def _decode_subprocess_bytes(data: bytes | None) -> str:
    if not data:
        return ""
    for enc in ("utf-8", "oem" if sys.platform == "win32" else "utf-8", "mbcs" if sys.platform == "win32" else "latin-1"):
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


def _run_quiet(args: list[str], timeout: float = 5.0) -> subprocess.CompletedProcess[str]:
    kwargs: dict[str, object] = {
        "capture_output": True,
        "text": False,
        "timeout": timeout,
        "check": False,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    raw = subprocess.run(args, **kwargs)  # type: ignore[arg-type]
    return subprocess.CompletedProcess(
        args=raw.args,
        returncode=raw.returncode,
        stdout=_decode_subprocess_bytes(raw.stdout),
        stderr=_decode_subprocess_bytes(raw.stderr),
    )


def _win32_read_run_value() -> str | None:
    if sys.platform != "win32":
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WINDOWS_RUN_SUBKEY, 0, winreg.KEY_READ) as key:
            value, _reg_type = winreg.QueryValueEx(key, APP_NAME)
            return str(value) if value else None
    except FileNotFoundError:
        return None
    except OSError as exc:
        logger.debug("Unable to read HKCU Run key: %s", exc)
        return None


def _win32_write_run_value(cmd_str: str) -> None:
    with winreg.CreateKeyEx(
        winreg.HKEY_CURRENT_USER, WINDOWS_RUN_SUBKEY, 0, winreg.KEY_SET_VALUE
    ) as key:
        winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, cmd_str)


def _win32_delete_run_value() -> bool:
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, WINDOWS_RUN_SUBKEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.DeleteValue(key, APP_NAME)
            return True
    except FileNotFoundError:
        return False


def _win32_query_scheduled_task() -> bool:
    if sys.platform != "win32":
        return False
    for task_name in (WINDOWS_TASK_NAME, *WINDOWS_LEGACY_TASK_NAMES):
        try:
            proc = _run_quiet(["schtasks", "/Query", "/TN", task_name], timeout=3.0)
            if proc.returncode == 0:
                return True
        except Exception:
            continue
    return False


def _win32_create_scheduled_task(cmd: list[str]) -> tuple[bool, str]:
    xml_utf8 = render_windows_task_xml(cmd)
    xml_utf16_text = xml_utf8.replace('encoding="UTF-8"', 'encoding="UTF-16"', 1)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", prefix="screenqr_task_", suffix=".xml", delete=False
        ) as tmp:
            tmp.write(xml_utf16_text.encode("utf-16"))
            tmp_path = Path(tmp.name)

        proc = _run_quiet(
            ["schtasks", "/Create", "/TN", WINDOWS_TASK_NAME, "/XML", str(tmp_path), "/F"],
            timeout=10.0,
        )
        if proc.returncode == 0:
            for legacy_name in WINDOWS_LEGACY_TASK_NAMES:
                try:
                    q_proc = _run_quiet(["schtasks", "/Query", "/TN", legacy_name], timeout=3.0)
                    if q_proc.returncode == 0:
                        _run_quiet(["schtasks", "/Delete", "/TN", legacy_name, "/F"], timeout=5.0)
                except Exception:
                    pass
            return True, f"Task Scheduler watchdog '{WINDOWS_TASK_NAME}' registered"
        err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        return False, f"Task Scheduler skipped: {err}"
    except Exception as exc:
        return False, f"Task Scheduler error: {exc}"
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def _win32_delete_scheduled_task() -> tuple[bool, str]:
    removed_any = False
    for task_name in (WINDOWS_TASK_NAME, *WINDOWS_LEGACY_TASK_NAMES):
        try:
            proc = _run_quiet(["schtasks", "/Delete", "/TN", task_name, "/F"], timeout=5.0)
            if proc.returncode == 0:
                removed_any = True
        except Exception as exc:
            if task_name == WINDOWS_TASK_NAME:
                return False, f"Task Scheduler cleanup skipped: {exc}"
    if removed_any:
        return True, "Task Scheduler entry removed"
    return False, "No Task Scheduler entry present"


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(content, encoding="utf-8", newline="\n")
    tmp_path.replace(path)


# ----------------------------------------------------------------------
# Public Contract API
# ----------------------------------------------------------------------


def get_autostart_status(
    platform_override: str | None = None,
    *,
    home_dir: Path | None = None,
) -> AutostartStatus:
    """Inspect whether ScreenQR reboot persistence is currently enabled."""
    plat = _normalize_platform(platform_override)

    if plat == "win32":
        if sys.platform != "win32":
            return AutostartStatus(
                supported=True,
                enabled=False,
                platform="win32",
                mechanism="hkcu_run",
                target_path=WINDOWS_RUN_TARGET,
                details="Simulated Windows status on non-Windows host.",
            )
        reg_cmd = _win32_read_run_value()
        has_reg = bool(reg_cmd)
        has_task = _win32_query_scheduled_task()
        if has_reg and has_task:
            mechanism = "hkcu_run+task_scheduler"
            details = f"HKCU Run={reg_cmd}; Task Scheduler '{WINDOWS_TASK_NAME}' active."
        elif has_reg:
            mechanism = "hkcu_run"
            details = f"HKCU Run={reg_cmd}"
        elif has_task:
            mechanism = "task_scheduler"
            details = f"Task Scheduler '{WINDOWS_TASK_NAME}' active."
        else:
            mechanism = "hkcu_run"
            details = "Autostart not configured."
        return AutostartStatus(
            supported=True,
            enabled=has_reg or has_task,
            platform="win32",
            mechanism=mechanism,
            target_path=WINDOWS_RUN_TARGET,
            details=details,
        )

    if plat == "darwin":
        plist_path = get_macos_plist_path(home_dir)
        exists = plist_path.is_file()
        return AutostartStatus(
            supported=True,
            enabled=exists,
            platform="darwin",
            mechanism="launchd_agent",
            target_path=str(plist_path),
            details="LaunchAgent plist present." if exists else "LaunchAgent plist not installed.",
        )

    if plat == "linux":
        service_path = get_linux_systemd_unit_path(home_dir)
        desktop_path = get_linux_desktop_entry_path(home_dir)
        has_service = service_path.is_file()
        has_desktop = desktop_path.is_file()
        if has_service and has_desktop:
            mechanism = "systemd_user+xdg_autostart"
            target = str(service_path)
            details = f"systemd user unit ({service_path}) and XDG desktop entry ({desktop_path}) present."
        elif has_service:
            mechanism = "systemd_user"
            target = str(service_path)
            details = f"systemd user unit present ({service_path})."
        elif has_desktop:
            mechanism = "xdg_autostart"
            target = str(desktop_path)
            details = f"XDG autostart entry present ({desktop_path})."
        else:
            mechanism = "systemd_user+xdg_autostart"
            target = str(service_path)
            details = "Autostart not configured."
        return AutostartStatus(
            supported=True,
            enabled=has_service or has_desktop,
            platform="linux",
            mechanism=mechanism,
            target_path=target,
            details=details,
        )

    return AutostartStatus(
        supported=False,
        enabled=False,
        platform=plat,
        mechanism="unsupported",
        target_path="",
        details=f"Autostart is not supported on platform {plat!r}.",
    )


def enable_autostart(
    executable_cmd: list[str] | None = None,
    use_watchdog: bool = True,
    dry_run: bool = False,
    *,
    platform_override: str | None = None,
    home_dir: Path | None = None,
) -> AutostartStatus:
    """Enable OS-native reboot persistence (and crash watchdog when requested)."""
    plat = _normalize_platform(platform_override)
    cmd = _validate_executable_cmd(
        executable_cmd if executable_cmd is not None else resolve_default_executable_cmd(plat)
    )

    if plat == "win32":
        cmd_str = subprocess.list2cmdline(cmd)
        task_xml = render_windows_task_xml(cmd) if use_watchdog else ""
        mechanism = "hkcu_run+task_scheduler" if use_watchdog else "hkcu_run"
        if dry_run:
            extra = (
                f" + Task Scheduler '{WINDOWS_TASK_NAME}' XML (<RestartOnFailure>, PT5M --ensure-running)"
                if use_watchdog
                else ""
            )
            return AutostartStatus(
                supported=True,
                enabled=True,
                platform="win32",
                mechanism=mechanism,
                target_path=WINDOWS_RUN_TARGET,
                details=f"[dry-run] Would set {WINDOWS_RUN_TARGET} = {cmd_str}{extra} (xml_bytes={len(task_xml)}).",
            )
        if sys.platform != "win32":
            return AutostartStatus(
                supported=False,
                enabled=False,
                platform="win32",
                mechanism=mechanism,
                target_path=WINDOWS_RUN_TARGET,
                details="Cannot modify Windows Registry on a non-Windows host without dry_run=True.",
            )

        _win32_write_run_value(cmd_str)
        notes = [f"HKCU Run registered: {cmd_str}"]
        actual_mech = "hkcu_run"
        if use_watchdog:
            task_ok, task_msg = _win32_create_scheduled_task(cmd)
            notes.append(task_msg)
            if task_ok:
                actual_mech = "hkcu_run+task_scheduler"
        return AutostartStatus(
            supported=True,
            enabled=True,
            platform="win32",
            mechanism=actual_mech,
            target_path=WINDOWS_RUN_TARGET,
            details="; ".join(notes),
        )

    if plat == "darwin":
        plist_path = get_macos_plist_path(home_dir)
        plist_xml = render_macos_plist(cmd)
        if dry_run:
            return AutostartStatus(
                supported=True,
                enabled=True,
                platform="darwin",
                mechanism="launchd_agent",
                target_path=str(plist_path),
                details=f"[dry-run] Would write LaunchAgent plist ({len(plist_xml)} bytes) for {shlex.join(cmd)}.",
            )
        _atomic_write_text(plist_path, plist_xml)
        launchctl_note = ""
        if sys.platform == "darwin" and home_dir is None:
            uid = os.getuid() if hasattr(os, "getuid") else 0
            proc = _run_quiet(["launchctl", "bootstrap", f"gui/{uid}", str(plist_path)], timeout=5.0)
            if proc.returncode != 0:
                _run_quiet(["launchctl", "load", "-w", str(plist_path)], timeout=5.0)
            launchctl_note = " and loaded via launchctl"
        return AutostartStatus(
            supported=True,
            enabled=True,
            platform="darwin",
            mechanism="launchd_agent",
            target_path=str(plist_path),
            details=f"LaunchAgent written to {plist_path}{launchctl_note}.",
        )

    if plat == "linux":
        service_path = get_linux_systemd_unit_path(home_dir)
        desktop_path = get_linux_desktop_entry_path(home_dir)
        service_text = render_linux_systemd_unit(cmd) if use_watchdog else ""
        desktop_text = render_linux_desktop_entry(cmd)
        mechanism = "systemd_user+xdg_autostart" if use_watchdog else "xdg_autostart"
        target = str(service_path if use_watchdog else desktop_path)

        if dry_run:
            return AutostartStatus(
                supported=True,
                enabled=True,
                platform="linux",
                mechanism=mechanism,
                target_path=target,
                details=(
                    f"[dry-run] Would write desktop entry ({len(desktop_text)} bytes)"
                    + (f" and systemd user unit ({len(service_text)} bytes)." if use_watchdog else ".")
                ),
            )

        _atomic_write_text(desktop_path, desktop_text)
        notes = [f"XDG entry written to {desktop_path}"]
        if use_watchdog:
            _atomic_write_text(service_path, service_text)
            notes.append(f"systemd user unit written to {service_path}")
            if sys.platform.startswith("linux") and home_dir is None:
                try:
                    _run_quiet(["systemctl", "--user", "daemon-reload"], timeout=5.0)
                    proc = _run_quiet(
                        ["systemctl", "--user", "enable", "--now", LINUX_SERVICE_FILENAME],
                        timeout=5.0,
                    )
                    if proc.returncode == 0:
                        notes.append("systemd user service enabled")
                except Exception as exc:
                    notes.append(f"systemctl skipped ({exc})")

        return AutostartStatus(
            supported=True,
            enabled=True,
            platform="linux",
            mechanism=mechanism,
            target_path=target,
            details="; ".join(notes),
        )

    return AutostartStatus(
        supported=False,
        enabled=False,
        platform=plat,
        mechanism="unsupported",
        target_path="",
        details=f"Autostart is not supported on platform {plat!r}.",
    )


def disable_autostart(
    dry_run: bool = False,
    *,
    platform_override: str | None = None,
    home_dir: Path | None = None,
) -> AutostartStatus:
    """Disable ScreenQR reboot persistence and crash watchdog."""
    plat = _normalize_platform(platform_override)

    if plat == "win32":
        if dry_run:
            return AutostartStatus(
                supported=True,
                enabled=False,
                platform="win32",
                mechanism="hkcu_run+task_scheduler",
                target_path=WINDOWS_RUN_TARGET,
                details=f"[dry-run] Would remove {WINDOWS_RUN_TARGET} and Task Scheduler '{WINDOWS_TASK_NAME}'.",
            )
        if sys.platform != "win32":
            return AutostartStatus(
                supported=False,
                enabled=False,
                platform="win32",
                mechanism="hkcu_run",
                target_path=WINDOWS_RUN_TARGET,
                details="Cannot modify Windows Registry on a non-Windows host without dry_run=True.",
            )

        removed_reg = _win32_delete_run_value()
        removed_task, task_msg = _win32_delete_scheduled_task()
        notes = [
            "HKCU Run value removed" if removed_reg else "HKCU Run value was not set",
            task_msg,
        ]
        return AutostartStatus(
            supported=True,
            enabled=False,
            platform="win32",
            mechanism="hkcu_run+task_scheduler" if removed_task else "hkcu_run",
            target_path=WINDOWS_RUN_TARGET,
            details="; ".join(notes),
        )

    if plat == "darwin":
        plist_path = get_macos_plist_path(home_dir)
        if dry_run:
            return AutostartStatus(
                supported=True,
                enabled=False,
                platform="darwin",
                mechanism="launchd_agent",
                target_path=str(plist_path),
                details=f"[dry-run] Would unload and remove {plist_path}.",
            )
        if sys.platform == "darwin" and home_dir is None and plist_path.is_file():
            uid = os.getuid() if hasattr(os, "getuid") else 0
            proc = _run_quiet(["launchctl", "bootout", f"gui/{uid}", str(plist_path)], timeout=5.0)
            if proc.returncode != 0:
                _run_quiet(["launchctl", "unload", "-w", str(plist_path)], timeout=5.0)
        plist_path.unlink(missing_ok=True)
        return AutostartStatus(
            supported=True,
            enabled=False,
            platform="darwin",
            mechanism="launchd_agent",
            target_path=str(plist_path),
            details=f"Removed {plist_path}.",
        )

    if plat == "linux":
        service_path = get_linux_systemd_unit_path(home_dir)
        desktop_path = get_linux_desktop_entry_path(home_dir)
        if dry_run:
            return AutostartStatus(
                supported=True,
                enabled=False,
                platform="linux",
                mechanism="systemd_user+xdg_autostart",
                target_path=str(service_path),
                details=f"[dry-run] Would remove {service_path} and {desktop_path}.",
            )
        if sys.platform.startswith("linux") and home_dir is None:
            try:
                _run_quiet(["systemctl", "--user", "disable", "--now", LINUX_SERVICE_FILENAME], timeout=5.0)
            except Exception:
                pass
        service_path.unlink(missing_ok=True)
        desktop_path.unlink(missing_ok=True)
        return AutostartStatus(
            supported=True,
            enabled=False,
            platform="linux",
            mechanism="systemd_user+xdg_autostart",
            target_path=str(service_path),
            details=f"Removed {service_path} and {desktop_path}.",
        )

    return AutostartStatus(
        supported=False,
        enabled=False,
        platform=plat,
        mechanism="unsupported",
        target_path="",
        details=f"Autostart is not supported on platform {plat!r}.",
    )
