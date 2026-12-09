"""Cross-platform OTA auto-updater for ScreenQR.

Provides:
- SemVer 2.0.0 parsing and comparison (`parse_semver`, `is_newer_version`).
- Streaming SHA-256 file hashing (`compute_file_sha256`) and strict download
  integrity verification (`UpdateVerificationError`).
- `AutoUpdater`:
  - Checks canonical GitHub Pages `version.json` manifest with automatic
    fallback to GitHub Releases API (+ `SHA256SUMS.txt` asset parsing).
  - Enforces HTTPS-only URLs (allowing `http://127.0.0.1` / `http://localhost`
    for local testing) including across HTTP redirects.
  - Streams downloads to `.part`, verifies SHA-256, and atomically renames.
  - Applies updates safely across Windows standalone `.exe` (detached
    PowerShell swap script with PID wait, `.bak` backup, `--version`
    verification, automatic rollback on failure, and optional `--tray`
    relaunch), macOS/Linux standalone `runtime/` bundles (safe archive
    extraction + atomic directory swap with `.bak` rollback for LaunchAgent /
    systemd respawn), and dev/source Git checkouts (`git pull --ff-only`).
  - Clean daemon background check loop with zero leaked threads.
"""

from __future__ import annotations

from collections.abc import Callable
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from typing import Any

from screenqr import __version__
from screenqr.contracts import ActionOutcome, AppConfig, UpdateInfo
from screenqr.core.config import get_config_dir

logger = logging.getLogger(__name__)

GITHUB_API_BASE = "https://api.github.com"
_CHUNK_SIZE = 65536
_HASH_CHUNK_SIZE = 262144
_LOCAL_HTTP_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

_SEMVER_RE = re.compile(
    r"^\s*[vV]?(?P<major>\d+)(?:\.(?P<minor>\d+))?(?:\.(?P<patch>\d+))?"
    r"(?:-(?P<prerelease>[0-9A-Za-z.-]+))?"
    r"(?:\+[0-9A-Za-z.-]+)?\s*$"
)
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
_SHA256SUM_LINE_RE = re.compile(r"^\s*([0-9a-fA-F]{64})\s+[* ]?(.+?)\s*$")

_PLATFORM_ASSET_SPEC: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "win32": (
        ("windows_exe", "windows_zip"),
        ("ScreenQR.exe", "ScreenQR-windows-x64.zip"),
    ),
    "darwin": (
        ("macos_zip",),
        ("ScreenQR-macos-universal.zip",),
    ),
    "linux": (
        ("linux_tar",),
        ("ScreenQR-linux-x64.tar.gz", "ScreenQR-linux-x86_64.tar.gz"),
    ),
}


class UpdateVerificationError(RuntimeError):
    """Raised when an update URL, archive, or SHA-256 checksum fails verification."""


def _normalize_platform(platform_override: str | None = None) -> str:
    raw = (platform_override or sys.platform).strip().lower()
    if raw.startswith("win"):
        return "win32"
    if raw in ("darwin", "macos", "osx"):
        return "darwin"
    if raw.startswith("linux"):
        return "linux"
    return raw


def parse_semver(version: str) -> tuple[int, int, int, str]:
    """Parse a SemVer string into `(major, minor, patch, prerelease)`.

    Handles optional leading `v`/`V`, pre-release identifiers (`1.2.0-beta.1`),
    and build metadata (`1.1.0+build`, stripped per SemVer 2.0.0).
    """
    if not isinstance(version, str):
        raise ValueError(f"Version must be a string, got {type(version).__name__}.")
    match = _SEMVER_RE.match(version)
    if not match:
        raise ValueError(f"Invalid semantic version: {version!r}")

    major = int(match.group("major"))
    minor = int(match.group("minor") or 0)
    patch = int(match.group("patch") or 0)
    prerelease = match.group("prerelease") or ""
    if prerelease and any(part == "" for part in prerelease.split(".")):
        raise ValueError(f"Invalid prerelease identifier in version: {version!r}")
    return (major, minor, patch, prerelease)


def _compare_prerelease(left: str, right: str) -> int:
    """Compare two SemVer 2.0.0 prerelease strings. Returns -1, 0, or 1."""
    if left == right:
        return 0
    if not left:
        return 1  # stable > prerelease
    if not right:
        return -1  # prerelease < stable

    left_parts = left.split(".")
    right_parts = right.split(".")
    for l_part, r_part in zip(left_parts, right_parts):
        if l_part == r_part:
            continue
        l_num = l_part.isdigit()
        r_num = r_part.isdigit()
        if l_num and r_num:
            li, ri = int(l_part), int(r_part)
            if li != ri:
                return 1 if li > ri else -1
        elif l_num != r_num:
            # SemVer 2.0.0 §11.4.3: numeric identifiers always have lower precedence
            return -1 if l_num else 1
        else:
            return 1 if l_part > r_part else -1

    if len(left_parts) != len(right_parts):
        return 1 if len(left_parts) > len(right_parts) else -1
    return 0


def is_newer_version(latest: str, current: str) -> bool:
    """Return True if `latest` has strictly higher SemVer precedence than `current`."""
    l_maj, l_min, l_pat, l_pre = parse_semver(latest)
    c_maj, c_min, c_pat, c_pre = parse_semver(current)
    if (l_maj, l_min, l_pat) != (c_maj, c_min, c_pat):
        return (l_maj, l_min, l_pat) > (c_maj, c_min, c_pat)
    return _compare_prerelease(l_pre, c_pre) > 0


def compute_file_sha256(path: Path | str) -> str:
    """Compute the lowercase hex SHA-256 digest of a file using streaming reads."""
    file_path = Path(path)
    hasher = hashlib.sha256()
    with file_path.open("rb") as handle:
        while True:
            chunk = handle.read(_HASH_CHUNK_SIZE)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest().lower()


def _validate_update_url(url: str) -> str:
    """Validate that `url` uses HTTPS (or localhost HTTP for local testing)."""
    if not isinstance(url, str):
        raise UpdateVerificationError("Update URL must be a string.")
    cleaned = url.strip()
    if not cleaned:
        raise UpdateVerificationError("Update URL is empty.")
    if any(ch in cleaned for ch in ("\r", "\n", "\x00")):
        raise UpdateVerificationError(f"Update URL contains control characters: {cleaned!r}")

    parsed = urllib.parse.urlsplit(cleaned)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()

    if scheme == "https":
        if not host:
            raise UpdateVerificationError(f"HTTPS URL is missing a hostname: {cleaned!r}")
        return cleaned

    if scheme == "http" and host in _LOCAL_HTTP_HOSTS:
        return cleaned

    raise UpdateVerificationError(
        f"Rejected insecure non-HTTPS update URL: {cleaned!r} "
        "(only https:// or http://127.0.0.1 / http://localhost are allowed)."
    )


class _SecureRedirectHandler(urllib.request.HTTPRedirectHandler):
    """HTTP redirect handler that enforces `_validate_update_url` on every hop."""

    def redirect_request(  # type: ignore[override]
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        _validate_update_url(resolved)
        return super().redirect_request(req, fp, code, msg, headers, resolved)


def _build_secure_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_SecureRedirectHandler())


def _parse_sha256sums(text: str) -> dict[str, str]:
    """Parse standard `SHA256SUMS.txt` content into `{filename: lowercase_sha256}`."""
    mapping: dict[str, str] = {}
    for line in text.splitlines():
        match = _SHA256SUM_LINE_RE.match(line)
        if not match:
            continue
        digest = match.group(1).lower()
        raw_name = match.group(2).strip()
        if raw_name.startswith("./"):
            raw_name = raw_name[2:]
        basename = Path(raw_name).name
        if basename:
            mapping[basename] = digest
            mapping[basename.lower()] = digest
    return mapping


def _sanitize_asset_filename(asset_name: str, fallback_url: str) -> str:
    candidate = (asset_name or "").strip()
    if not candidate and fallback_url:
        parsed = urllib.parse.urlsplit(fallback_url)
        candidate = urllib.parse.unquote(Path(parsed.path).name)
    if not candidate:
        raise UpdateVerificationError("Cannot determine destination filename for update asset.")
    if "/" in candidate or "\\" in candidate or "\x00" in candidate:
        raise UpdateVerificationError(f"Unsafe update asset filename: {candidate!r}")
    name = Path(candidate).name
    if name in ("", ".", ".."):
        raise UpdateVerificationError(f"Unsafe update asset filename: {candidate!r}")
    return name


def _ps_quote(value: str) -> str:
    """Safely wrap a string as a PowerShell single-quoted literal."""
    return "'" + value.replace("'", "''") + "'"


def _find_windows_powershell() -> str:
    sysroot = os.environ.get("SystemRoot") or r"C:\Windows"
    candidate = Path(sysroot) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if candidate.is_file():
        return str(candidate)
    return shutil.which("powershell.exe") or shutil.which("powershell") or "powershell.exe"


def _run_quiet_cmd(
    args: list[str],
    *,
    cwd: Path | None = None,
    timeout: float = 15.0,
) -> subprocess.CompletedProcess[str]:
    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout,
        "check": False,
    }
    if cwd is not None:
        kwargs["cwd"] = str(cwd)
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    return subprocess.run(args, **kwargs)


def _find_git_checkout_root() -> Path | None:
    """Locate the enclosing ScreenQR git checkout root if running from source."""
    here = Path(__file__).resolve()
    for parent in (here.parent, *here.parents):
        if (parent / ".git").exists() and (parent / "desktop" / "pyproject.toml").is_file():
            return parent
    return None


def _safe_extract_archive(archive_path: Path, dest_dir: Path) -> None:
    """Safely extract a `.zip` or `.tar.gz`/`.tar` archive with path-traversal checks."""
    dest_resolved = dest_dir.resolve()
    dest_resolved.mkdir(parents=True, exist_ok=True)
    lower_name = archive_path.name.lower()

    if lower_name.endswith(".zip"):
        with zipfile.ZipFile(archive_path, "r") as zf:
            for member in zf.infolist():
                member_name = member.filename
                if not member_name or member_name.startswith(("/", "\\")):
                    raise UpdateVerificationError(f"Archive contains unsafe absolute path: {member_name!r}")
                # Reject zip symlinks (Unix mode 0o120000)
                unix_mode = (member.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(unix_mode):
                    raise UpdateVerificationError(f"Archive contains disallowed symlink: {member_name!r}")
                target = (dest_resolved / member_name).resolve()
                try:
                    target.relative_to(dest_resolved)
                except ValueError as exc:
                    raise UpdateVerificationError(
                        f"Archive member escapes staging directory: {member_name!r}"
                    ) from exc

                if member.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(member, "r") as src, target.open("wb") as dst:
                        shutil.copyfileobj(src, dst, length=_CHUNK_SIZE)
                    if unix_mode and os.name != "nt":
                        perm = stat.S_IMODE(unix_mode)
                        if perm:
                            os.chmod(target, perm)
        return

    if lower_name.endswith((".tar.gz", ".tgz", ".tar")):
        with tarfile.open(archive_path, "r:*") as tf:
            for member in tf.getmembers():
                if member.islnk() or member.issym():
                    raise UpdateVerificationError(f"Archive contains disallowed link: {member.name!r}")
                if not (member.isfile() or member.isdir()):
                    raise UpdateVerificationError(
                        f"Archive contains disallowed special file: {member.name!r}"
                    )
                if member.name.startswith(("/", "\\")):
                    raise UpdateVerificationError(f"Archive contains unsafe absolute path: {member.name!r}")
                target = (dest_resolved / member.name).resolve()
                try:
                    target.relative_to(dest_resolved)
                except ValueError as exc:
                    raise UpdateVerificationError(
                        f"Archive member escapes staging directory: {member.name!r}"
                    ) from exc

                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    extracted = tf.extractfile(member)
                    if extracted is None:
                        raise UpdateVerificationError(f"Cannot extract file member: {member.name!r}")
                    with extracted, target.open("wb") as dst:
                        shutil.copyfileobj(extracted, dst, length=_CHUNK_SIZE)
                    if member.mode and os.name != "nt":
                        os.chmod(target, stat.S_IMODE(member.mode))
        return

    raise UpdateVerificationError(f"Unsupported archive format for update: {archive_path.name!r}")


def _locate_extracted_runtime(staging_dir: Path, binary_name: str = "ScreenQR") -> Path | None:
    """Locate the `runtime/` bundle directory inside an extracted macOS/Linux archive."""
    candidates = [
        staging_dir / "runtime",
        staging_dir / "ScreenQR" / "runtime",
        staging_dir / "screenqr" / "runtime",
    ]
    for cand in candidates:
        if cand.is_dir() and (cand / binary_name).is_file():
            return cand

    for found in staging_dir.rglob(binary_name):
        if found.is_file() and found.parent.name == "runtime":
            return found.parent

    for found in staging_dir.rglob(binary_name):
        if found.is_file():
            return found.parent

    return None


_PYI_ENV_KEYS: tuple[str, ...] = (
    "_MEIPASS2",
    "_PYI_APPLICATION_HOME_DIR",
    "_PYI_ARCHIVE_FILE",
    "_PYI_PARENT_PROCESS_LEVEL",
    "_PYI_SPLASH_IPC",
    "TCL_LIBRARY",
    "TK_LIBRARY",
    "PYTHONHOME",
    "PYTHONPATH",
)


def _clean_pyinstaller_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Return a clean environment stripped of PyInstaller onefile `_MEIPASS2` / `_MEI*` leaks.

    Without scrubbing `_MEIPASS2` and setting `PYINSTALLER_RESET_ENVIRONMENT=1`, a detached
    updater spawned from a frozen PyInstaller `--onefile` binary passes the dying `_MEI*`
    temp directory to the newly launched `.exe`, causing `Failed to load Python DLL`.
    """
    src = os.environ if base_env is None else base_env
    banned_upper = {k.upper() for k in _PYI_ENV_KEYS}
    cleaned: dict[str, str] = {}
    path_key = "PATH"

    for key, val in src.items():
        up = key.upper()
        if up in banned_upper:
            continue
        if up == "PATH":
            path_key = key
            parts = [
                seg for seg in val.split(os.pathsep)
                if seg and not re.search(r"[\\/]_MEI[^\\/]+", seg, re.IGNORECASE)
            ]
            cleaned[key] = os.pathsep.join(parts)
            continue
        cleaned[key] = val

    cleaned["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    if path_key not in cleaned and "PATH" in src:
        cleaned["PATH"] = src["PATH"]
    return cleaned


def render_windows_swap_script(
    *,
    target_exe: Path,
    staged_exe: Path,
    backup_exe: Path,
    log_path: Path,
    wait_pid: int,
    relaunch: bool,
) -> str:
    """Render a self-contained Windows PowerShell 5.1 atomic swap + rollback script."""
    relaunch_lit = "$true" if relaunch else "$false"
    return "\n".join(
        [
            '$ErrorActionPreference = "Stop"',
            f"$TargetPath = {_ps_quote(str(target_exe))}",
            f"$StagedPath = {_ps_quote(str(staged_exe))}",
            f"$BackupPath = {_ps_quote(str(backup_exe))}",
            f"$LogPath    = {_ps_quote(str(log_path))}",
            f"$WaitPid    = {int(wait_pid)}",
            f"$Relaunch   = {relaunch_lit}",
            "",
            "# Scrub inherited PyInstaller --onefile environment so new binary unpacks fresh",
            "foreach ($pyiKey in @('_MEIPASS2','_PYI_APPLICATION_HOME_DIR','_PYI_ARCHIVE_FILE','_PYI_PARENT_PROCESS_LEVEL','_PYI_SPLASH_IPC','TCL_LIBRARY','TK_LIBRARY','PYTHONHOME','PYTHONPATH')) {",
            '    Remove-Item -Path ("Env:" + $pyiKey) -ErrorAction SilentlyContinue',
            "}",
            "$env:PYINSTALLER_RESET_ENVIRONMENT = '1'",
            "if ($env:PATH) {",
            "    $env:PATH = (($env:PATH -split ';') | Where-Object { $_ -and ($_ -notmatch '[\\\\/]_MEI[^\\\\/]+') }) -join ';'",
            "}",
            "",
            "function Write-UpdateLog([string]$Msg) {",
            '    $ts = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ss.fffZ")',
            '    $line = "[$ts] $Msg`r`n"',
            "    $bytes = [System.Text.Encoding]::UTF8.GetBytes($line)",
            "    for ($attempt = 1; $attempt -le 20; $attempt++) {",
            "        try {",
            "            $fs = New-Object System.IO.FileStream(",
            "                $LogPath,",
            "                [System.IO.FileMode]::Append,",
            "                [System.IO.FileAccess]::Write,",
            "                [System.IO.FileShare]::ReadWrite",
            "            )",
            "            try {",
            "                $fs.Write($bytes, 0, $bytes.Length)",
            "                $fs.Flush()",
            "            } finally {",
            "                $fs.Dispose()",
            "            }",
            "            return",
            "        } catch {",
            "            Start-Sleep -Milliseconds 30",
            "        }",
            "    }",
            "}",
            "",
            "function Invoke-WithRetry([scriptblock]$Action, [int]$Attempts = 25, [int]$DelayMs = 200) {",
            "    for ($i = 1; $i -le $Attempts; $i++) {",
            "        try {",
            "            & $Action",
            "            return",
            "        } catch {",
            "            if ($i -eq $Attempts) { throw }",
            "            Start-Sleep -Milliseconds $DelayMs",
            "        }",
            "    }",
            "}",
            "",
            'Write-UpdateLog "Swap started: target=$TargetPath staged=$StagedPath wait_pid=$WaitPid relaunch=$Relaunch"',
            "",
            "if ($WaitPid -gt 0) {",
            "    $deadline = (Get-Date).AddSeconds(60)",
            "    while ((Get-Date) -lt $deadline) {",
            "        $proc = Get-Process -Id $WaitPid -ErrorAction SilentlyContinue",
            "        if (-not $proc) { break }",
            "        Start-Sleep -Milliseconds 150",
            "    }",
            '    Write-UpdateLog "Process $WaitPid wait complete."',
            "}",
            "",
            "# Also wait for PyInstaller onefile parent bootloader holding $TargetPath",
            "$normTarget = $TargetPath.ToLowerInvariant()",
            "$bootDeadline = (Get-Date).AddSeconds(20)",
            "while ((Get-Date) -lt $bootDeadline) {",
            "    $holders = @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Path -and ($_.Path.ToLowerInvariant() -eq $normTarget) })",
            "    if ($holders.Count -eq 0) { break }",
            "    Start-Sleep -Milliseconds 150",
            "}",
            "",
            "Start-Sleep -Milliseconds 250",
            "",
            "$lowerTarget = $TargetPath.ToLowerInvariant()",
            '$isBatch = $lowerTarget.EndsWith(".cmd") -or $lowerTarget.EndsWith(".bat")',
            "$workDir = Split-Path -Parent $TargetPath",
            "",
            "try {",
            "    if (-not (Test-Path -LiteralPath $StagedPath)) {",
            '        throw "Staged binary missing: $StagedPath"',
            "    }",
            "",
            "    if (Test-Path -LiteralPath $TargetPath) {",
            "        Invoke-WithRetry {",
            "            if (Test-Path -LiteralPath $BackupPath) {",
            "                Remove-Item -LiteralPath $BackupPath -Force",
            "            }",
            "            Move-Item -LiteralPath $TargetPath -Destination $BackupPath -Force",
            "        }",
            '        Write-UpdateLog "Backed up $TargetPath -> $BackupPath"',
            "    }",
            "",
            "    Invoke-WithRetry {",
            "        Move-Item -LiteralPath $StagedPath -Destination $TargetPath -Force",
            "    }",
            '    Write-UpdateLog "Swapped $StagedPath -> $TargetPath"',
            "",
            '    Write-UpdateLog "Running --version verification..."',
            "    $verifyOk = $false",
            "    $verifyCode = -1",
            "    $verifyOut = ''",
            "    try {",
            "        $psi = New-Object System.Diagnostics.ProcessStartInfo",
            "        if ($isBatch) {",
            "            $psi.FileName = $env:ComSpec",
            '            $psi.Arguments = "/c `"`"$TargetPath`" --version`""',
            "        } else {",
            "            $psi.FileName = $TargetPath",
            '            $psi.Arguments = "--version"',
            "        }",
            "        $psi.UseShellExecute = $false",
            "        $psi.CreateNoWindow = $true",
            "        $psi.RedirectStandardOutput = $true",
            "        $psi.RedirectStandardError = $true",
            "        $psi.EnvironmentVariables['PYINSTALLER_RESET_ENVIRONMENT'] = '1'",
            "        if ($workDir -and (Test-Path -LiteralPath $workDir)) {",
            "            $psi.WorkingDirectory = $workDir",
            "        }",
            "        $p = [System.Diagnostics.Process]::Start($psi)",
            "        $stdoutTask = $p.StandardOutput.ReadToEndAsync()",
            "        $stderrTask = $p.StandardError.ReadToEndAsync()",
            "        if ($p.WaitForExit(30000)) {",
            "            $verifyCode = $p.ExitCode",
            "            $verifyOut = ($stdoutTask.GetAwaiter().GetResult() + ' ' + $stderrTask.GetAwaiter().GetResult()).Trim()",
            "            if ($verifyCode -eq 0) {",
            "                $verifyOk = $true",
            "            }",
            "        } else {",
            "            try { $p.Kill() } catch {}",
            '            Write-UpdateLog "Verification timed out after 30s."',
            "        }",
            "    } catch {",
            '        Write-UpdateLog "Verification launch error: $($_.Exception.Message)"',
            "    }",
            "",
            "    if (-not $verifyOk) {",
            '        throw "New binary failed --version verification (exit_code=$verifyCode, output=$verifyOut)."',
            "    }",
            '    Write-UpdateLog "Verification PASSED (exit_code=0, output=$verifyOut)."',
            "} catch {",
            '    Write-UpdateLog "ERROR during swap/verify: $($_.Exception.Message). Initiating rollback..."',
            "    if (Test-Path -LiteralPath $BackupPath) {",
            "        try {",
            "            Invoke-WithRetry {",
            "                if (Test-Path -LiteralPath $TargetPath) {",
            "                    Remove-Item -LiteralPath $TargetPath -Force -ErrorAction SilentlyContinue",
            "                }",
            "                Move-Item -LiteralPath $BackupPath -Destination $TargetPath -Force",
            "            }",
            '            Write-UpdateLog "ROLLBACK SUCCEEDED: restored $BackupPath -> $TargetPath"',
            "        } catch {",
            '            Write-UpdateLog "ROLLBACK FAILED: $($_.Exception.Message)"',
            "        }",
            "    }",
            "    exit 1",
            "}",
            "",
            "if ($Relaunch) {",
            '    Write-UpdateLog "Relaunching $TargetPath --tray"',
            "    try {",
            "        if ($isBatch) {",
            '            Start-Process -FilePath $env:ComSpec -ArgumentList "/c `"`"$TargetPath`" --tray`"" -WorkingDirectory $workDir -WindowStyle Hidden',
            "        } else {",
            '            Start-Process -FilePath $TargetPath -ArgumentList "--tray" -WorkingDirectory $workDir',
            "        }",
            '        Write-UpdateLog "Relaunch issued."',
            "    } catch {",
            '        Write-UpdateLog "Relaunch error: $($_.Exception.Message)"',
            "    }",
            "}",
            'Write-UpdateLog "SWAP COMPLETED"',
            "exit 0",
            "",
        ]
    )


class AutoUpdater:
    """Cross-platform OTA updater checking GitHub Pages manifest + GitHub Releases."""

    def __init__(
        self,
        config: AppConfig,
        *,
        current_version: str = __version__,
        current_executable: Path | None = None,
        platform_override: str | None = None,
    ) -> None:
        self.config = config
        self.current_version = current_version.strip().lstrip("vV") or __version__
        self.platform = _normalize_platform(platform_override)
        self._explicit_executable = current_executable is not None
        self.current_executable: Path | None = (
            Path(current_executable) if current_executable is not None else self._detect_current_executable()
        )
        self._github_api_base: str | None = None

        self._stop_event = threading.Event()
        self._bg_lock = threading.Lock()
        self._bg_thread: threading.Thread | None = None
        self._last_notified_version: str | None = None

        self.last_swap_script: Path | None = None
        self.last_swap_log: Path | None = None

    def _detect_current_executable(self) -> Path | None:
        if getattr(sys, "frozen", False):
            return Path(sys.executable).resolve()
        return None

    def _user_agent(self) -> str:
        return f"ScreenQR/{self.current_version}"

    def _http_get_bytes(
        self,
        url: str,
        *,
        timeout_sec: float = 10.0,
        accept: str = "application/json",
    ) -> bytes:
        valid_url = _validate_update_url(url)
        req = urllib.request.Request(
            valid_url,
            headers={
                "User-Agent": self._user_agent(),
                "Accept": accept,
            },
            method="GET",
        )
        opener = _build_secure_opener()
        with opener.open(req, timeout=timeout_sec) as resp:
            final_url = resp.geturl()
            if final_url:
                _validate_update_url(final_url)
            return resp.read()

    def _should_offer_version(self, latest_version: str) -> bool:
        if not is_newer_version(latest_version, self.current_version):
            return False
        _, _, _, latest_pre = parse_semver(latest_version)
        _, _, _, current_pre = parse_semver(self.current_version)
        if latest_pre and self.config.update_channel == "stable" and not current_pre:
            return False
        return True

    def _select_manifest_asset(self, assets: dict[str, Any]) -> tuple[str, str, str, int]:
        """Select platform asset `(name, url, sha256, size)` from manifest `assets` dict."""
        keys, _names = _PLATFORM_ASSET_SPEC.get(self.platform, ((), ()))
        for key in keys:
            entry = assets.get(key)
            if isinstance(entry, dict) and entry.get("url"):
                name = str(entry.get("name") or "")
                url = str(entry.get("url") or "").strip()
                sha = str(entry.get("sha256") or "").strip().lower()
                try:
                    size = int(entry.get("size") or 0)
                except (TypeError, ValueError):
                    size = 0
                return name, url, sha, max(0, size)
        return "", "", "", 0

    def _select_github_asset(self, assets: list[Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """Find `(platform_asset, sha256sums_asset)` from GitHub Releases API assets list."""
        _, preferred_names = _PLATFORM_ASSET_SPEC.get(self.platform, ((), ()))
        preferred_lower = [n.lower() for n in preferred_names]

        sha_asset: dict[str, Any] | None = None
        dict_assets = [a for a in assets if isinstance(a, dict)]
        for asset in dict_assets:
            name = str(asset.get("name") or "")
            if name.lower() == "sha256sums.txt":
                sha_asset = asset
                break

        # 1. Exact preferred filename match in priority order
        for wanted in preferred_lower:
            for asset in dict_assets:
                if str(asset.get("name") or "").lower() == wanted:
                    return asset, sha_asset

        # 2. Platform heuristic fallback
        for asset in dict_assets:
            lname = str(asset.get("name") or "").lower()
            if self.platform == "win32" and lname.endswith(".exe"):
                return asset, sha_asset
            if self.platform == "darwin" and "macos" in lname and lname.endswith(".zip"):
                return asset, sha_asset
            if self.platform == "linux" and "linux" in lname and lname.endswith((".tar.gz", ".tgz")):
                return asset, sha_asset

        return None, sha_asset

    def _check_via_manifest(self, manifest_url: str, timeout_sec: float) -> UpdateInfo:
        raw = self._http_get_bytes(manifest_url, timeout_sec=timeout_sec, accept="application/json")
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Manifest JSON root must be an object.")

        latest_raw = str(data.get("version") or data.get("tag") or "").strip()
        if not latest_raw:
            raise ValueError("Manifest JSON missing 'version' field.")
        # Validate semver syntax eagerly
        parse_semver(latest_raw)
        latest_version = latest_raw.lstrip("vV")
        tag = str(data.get("tag") or f"v{latest_version}").strip()
        published_at = str(data.get("published_at") or "").strip()
        release_notes = str(data.get("release_notes") or "").strip()
        release_page_url = str(data.get("release_page_url") or "").strip()
        if not release_page_url and self.config.update_repo:
            release_page_url = f"https://github.com/{self.config.update_repo}/releases/tag/{tag}"

        assets = data.get("assets")
        asset_name, download_url, sha256, size_bytes = (
            self._select_manifest_asset(assets) if isinstance(assets, dict) else ("", "", "", 0)
        )

        if download_url:
            _validate_update_url(download_url)

        update_available = self._should_offer_version(latest_version)
        return UpdateInfo(
            current_version=self.current_version,
            latest_version=latest_version,
            update_available=update_available,
            tag=tag,
            published_at=published_at,
            release_notes=release_notes,
            download_url=download_url,
            asset_name=asset_name,
            sha256=sha256,
            size_bytes=size_bytes,
            release_page_url=release_page_url,
            source="manifest",
            error="",
        )

    def _check_via_github_api(self, timeout_sec: float) -> UpdateInfo:
        repo = (self.config.update_repo or "").strip()
        if not _REPO_SLUG_RE.match(repo):
            raise UpdateVerificationError(f"Invalid GitHub repository slug: {repo!r}")

        api_base = (self._github_api_base or GITHUB_API_BASE).rstrip("/")
        api_url = f"{api_base}/repos/{repo}/releases/latest"
        raw = self._http_get_bytes(
            api_url,
            timeout_sec=timeout_sec,
            accept="application/vnd.github+json",
        )
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("GitHub Releases API response must be a JSON object.")

        tag = str(data.get("tag_name") or "").strip()
        if not tag:
            raise ValueError("GitHub Releases API response missing 'tag_name'.")
        parse_semver(tag)
        latest_version = tag.lstrip("vV")
        published_at = str(data.get("published_at") or "").strip()
        release_notes = str(data.get("body") or "").strip()
        release_page_url = str(data.get("html_url") or f"https://github.com/{repo}/releases/tag/{tag}").strip()

        assets = data.get("assets") if isinstance(data.get("assets"), list) else []
        plat_asset, sha_asset = self._select_github_asset(assets)

        asset_name = ""
        download_url = ""
        size_bytes = 0
        sha256 = ""

        if plat_asset is not None:
            asset_name = str(plat_asset.get("name") or "").strip()
            download_url = str(plat_asset.get("browser_download_url") or "").strip()
            try:
                size_bytes = max(0, int(plat_asset.get("size") or 0))
            except (TypeError, ValueError):
                size_bytes = 0
            if download_url:
                _validate_update_url(download_url)

            # Check GitHub native asset digest if present ("sha256:<hex>")
            native_digest = str(plat_asset.get("digest") or "").strip()
            if native_digest.lower().startswith("sha256:"):
                cand = native_digest.split(":", 1)[1].strip().lower()
                if _SHA256_HEX_RE.match(cand):
                    sha256 = cand

        # Fetch SHA256SUMS.txt asset if present
        if sha_asset is not None and asset_name:
            sha_url = str(sha_asset.get("browser_download_url") or "").strip()
            if sha_url:
                try:
                    sha_bytes = self._http_get_bytes(
                        sha_url,
                        timeout_sec=timeout_sec,
                        accept="text/plain",
                    )
                    checksums = _parse_sha256sums(sha_bytes.decode("utf-8", errors="replace"))
                    found = checksums.get(asset_name) or checksums.get(asset_name.lower())
                    if found and _SHA256_HEX_RE.match(found):
                        sha256 = found
                except Exception as exc:
                    logger.warning("Failed to fetch/parse SHA256SUMS.txt from %s: %s", sha_url, exc)

        update_available = self._should_offer_version(latest_version)
        return UpdateInfo(
            current_version=self.current_version,
            latest_version=latest_version,
            update_available=update_available,
            tag=tag,
            published_at=published_at,
            release_notes=release_notes,
            download_url=download_url,
            asset_name=asset_name,
            sha256=sha256,
            size_bytes=size_bytes,
            release_page_url=release_page_url,
            source="github_api",
            error="",
        )

    def check_for_update(self, timeout_sec: float = 10.0) -> UpdateInfo:
        """Check canonical `version.json` manifest, falling back to GitHub Releases API."""
        manifest_url = (self.config.update_manifest_url or "").strip()
        manifest_err: str = ""

        if manifest_url:
            # Security gate: reject insecure manifest URLs immediately without fallback
            try:
                _validate_update_url(manifest_url)
            except UpdateVerificationError as exc:
                logger.warning("Update manifest URL security rejection: %s", exc)
                return UpdateInfo(
                    current_version=self.current_version,
                    latest_version=self.current_version,
                    update_available=False,
                    tag=f"v{self.current_version}",
                    source="manifest",
                    error=str(exc),
                )

            try:
                return self._check_via_manifest(manifest_url, timeout_sec=timeout_sec)
            except UpdateVerificationError as exc:
                # Manifest itself pointed to an insecure download URL; do not silently bypass
                logger.warning("Manifest payload failed URL verification: %s", exc)
                return UpdateInfo(
                    current_version=self.current_version,
                    latest_version=self.current_version,
                    update_available=False,
                    tag=f"v{self.current_version}",
                    source="manifest",
                    error=str(exc),
                )
            except Exception as exc:
                manifest_err = f"manifest error: {exc}"
                logger.info("Manifest check failed (%s); falling back to GitHub Releases API.", exc)

        try:
            return self._check_via_github_api(timeout_sec=timeout_sec)
        except Exception as exc:
            combined_error = f"{manifest_err}; github_api error: {exc}" if manifest_err else f"github_api error: {exc}"
            logger.warning("Update check failed: %s", combined_error)
            return UpdateInfo(
                current_version=self.current_version,
                latest_version=self.current_version,
                update_available=False,
                tag=f"v{self.current_version}",
                source="github_api" if not manifest_url else "manifest",
                error=combined_error,
            )

    def download_and_verify(
        self,
        info: UpdateInfo,
        dest_dir: Path | None = None,
        on_progress: Callable[[int, int], None] | None = None,
        timeout_sec: float = 120.0,
    ) -> Path:
        """Stream-download update asset to `.part`, verify SHA-256, and atomically rename."""
        download_url = _validate_update_url(info.download_url)
        expected_sha = (info.sha256 or "").strip().lower()
        if expected_sha and not _SHA256_HEX_RE.match(expected_sha):
            raise UpdateVerificationError(f"Invalid expected SHA-256 format: {info.sha256!r}")

        safe_name = _sanitize_asset_filename(info.asset_name, download_url)
        target_dir = Path(dest_dir) if dest_dir is not None else (get_config_dir(create=True) / "updates")
        target_dir.mkdir(parents=True, exist_ok=True)

        final_path = target_dir / safe_name
        part_path = target_dir / f"{safe_name}.part"

        req = urllib.request.Request(
            download_url,
            headers={"User-Agent": self._user_agent()},
            method="GET",
        )
        opener = _build_secure_opener()

        hasher = hashlib.sha256()
        downloaded = 0

        try:
            with opener.open(req, timeout=timeout_sec) as resp:
                final_url = resp.geturl()
                if final_url:
                    _validate_update_url(final_url)

                content_len_hdr = resp.headers.get("Content-Length")
                try:
                    total_bytes = int(content_len_hdr) if content_len_hdr is not None else int(info.size_bytes or 0)
                except (TypeError, ValueError):
                    total_bytes = max(0, int(info.size_bytes or 0))

                with part_path.open("wb") as out_file:
                    while True:
                        chunk = resp.read(_CHUNK_SIZE)
                        if not chunk:
                            break
                        out_file.write(chunk)
                        hasher.update(chunk)
                        downloaded += len(chunk)
                        if on_progress is not None:
                            on_progress(downloaded, total_bytes)
                    out_file.flush()
                    os.fsync(out_file.fileno())

            actual_sha = hasher.hexdigest().lower()
            if expected_sha and not hmac.compare_digest(actual_sha, expected_sha):
                part_path.unlink(missing_ok=True)
                raise UpdateVerificationError(
                    f"SHA-256 checksum mismatch for {safe_name}: "
                    f"expected {expected_sha}, got {actual_sha}."
                )

            os.replace(part_path, final_path)
            return final_path
        except Exception:
            part_path.unlink(missing_ok=True)
            raise

    def _is_standalone_executable(self) -> bool:
        if self.current_executable is None:
            return False
        lower_name = self.current_executable.name.lower()
        if lower_name in ("python", "python3", "python.exe", "pythonw.exe"):
            return False
        if re.match(r"^python3\.\d+(\.exe)?$", lower_name):
            return False
        return True

    def _resolve_unix_runtime_target(self, executable: Path) -> tuple[Path | None, Path]:
        """Resolve `(runtime_dir_or_none, target_binary)` for macOS/Linux standalone installs."""
        if executable.parent.name == "runtime":
            return executable.parent, executable
        if (executable.parent / "runtime").is_dir():
            return executable.parent / "runtime", executable.parent / "runtime" / executable.name
        if executable.parent.name == "MacOS":
            res_runtime = executable.parent.parent / "Resources" / "runtime"
            if res_runtime.is_dir():
                return res_runtime, res_runtime / executable.name
        return None, executable

    def _apply_windows_update(
        self,
        info: UpdateInfo,
        *,
        downloaded_path: Path | None,
        dry_run: bool,
        relaunch: bool,
        current_pid: int | None,
    ) -> ActionOutcome:
        assert self.current_executable is not None
        target_exe = self.current_executable.resolve()
        backup_exe = target_exe.with_name(f"{target_exe.name}.bak")
        wait_pid = int(current_pid) if current_pid is not None else os.getpid()

        updates_dir = Path(tempfile.gettempdir()) / "screenqr_updates"
        staged_exe = target_exe.parent / f".{target_exe.name}.staged"
        script_path = updates_dir / f"swap_screenqr_{os.getpid()}_{int(time.time() * 1000)}.ps1"
        log_path = script_path.with_suffix(".log")

        if dry_run:
            source_desc = str(downloaded_path) if downloaded_path is not None else (info.download_url or info.asset_name)
            relaunch_desc = f"relaunch '{target_exe} --tray'" if relaunch else "no relaunch"
            return ActionOutcome(
                ok=True,
                action="apply_update_dry_run",
                message=(
                    f"[dry-run] Windows standalone swap plan: stage {source_desc} -> {staged_exe}; "
                    f"generate detached PowerShell swap script ({script_path}) waiting for PID {wait_pid}; "
                    f"backup {target_exe} -> {backup_exe}; swap new binary -> {target_exe}; "
                    f"verify via --version (auto-restore {backup_exe} on failure); {relaunch_desc}."
                ),
            )

        artifact = downloaded_path if downloaded_path is not None else self.download_and_verify(info)
        artifact = Path(artifact)
        if not artifact.is_file():
            return ActionOutcome(
                ok=False,
                action="apply_update_failed",
                message=f"Downloaded update file does not exist: {artifact}",
            )

        expected_sha = (info.sha256 or "").strip().lower()
        if expected_sha:
            if not _SHA256_HEX_RE.match(expected_sha):
                raise UpdateVerificationError(f"Invalid expected SHA-256 format: {info.sha256!r}")
            actual_sha = compute_file_sha256(artifact)
            if not hmac.compare_digest(actual_sha, expected_sha):
                raise UpdateVerificationError(
                    f"SHA-256 mismatch for {artifact.name}: expected {expected_sha}, got {actual_sha}."
                )

        updates_dir.mkdir(parents=True, exist_ok=True)
        target_exe.parent.mkdir(parents=True, exist_ok=True)

        if artifact.suffix.lower() == ".zip":
            extract_tmp = Path(tempfile.mkdtemp(prefix="screenqr_win_stage_", dir=str(updates_dir)))
            try:
                _safe_extract_archive(artifact, extract_tmp)
                exe_matches = [p for p in extract_tmp.rglob("*.exe") if p.is_file()]
                if not exe_matches:
                    raise UpdateVerificationError(f"No .exe found inside update archive: {artifact.name}")
                chosen = next((p for p in exe_matches if p.name.lower() == "screenqr.exe"), exe_matches[0])
                shutil.copy2(chosen, staged_exe)
            finally:
                shutil.rmtree(extract_tmp, ignore_errors=True)
        else:
            shutil.copy2(artifact, staged_exe)

        script_content = render_windows_swap_script(
            target_exe=target_exe,
            staged_exe=staged_exe,
            backup_exe=backup_exe,
            log_path=log_path,
            wait_pid=wait_pid,
            relaunch=relaunch,
        )
        # UTF-8 with BOM is required by Windows PowerShell 5.1 for non-ASCII paths.
        script_path.write_text(script_content, encoding="utf-8-sig", newline="\r\n")
        self.last_swap_script = script_path
        self.last_swap_log = log_path

        if sys.platform != "win32":
            return ActionOutcome(
                ok=True,
                action="apply_update_staged",
                message=(
                    f"Windows swap script generated at {script_path} (non-Windows host; not executed). "
                    f"Target={target_exe}, backup={backup_exe}, log={log_path}."
                ),
            )

        ps_exe = _find_windows_powershell()
        creationflags = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        )
        subprocess.Popen(
            [
                ps_exe,
                "-NoProfile",
                "-NonInteractive",
                "-WindowStyle",
                "Hidden",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script_path),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=_clean_pyinstaller_env(),
            close_fds=True,
            creationflags=creationflags,
        )
        return ActionOutcome(
            ok=True,
            action="apply_update_scheduled",
            message=(
                f"Detached Windows swap script launched ({script_path}) waiting on PID {wait_pid}; "
                f"will backup {target_exe} -> {backup_exe}, verify --version, and "
                f"{'relaunch --tray' if relaunch else 'exit without relaunch'} (log: {log_path})."
            ),
        )

    def _apply_unix_update(
        self,
        info: UpdateInfo,
        *,
        downloaded_path: Path | None,
        dry_run: bool,
    ) -> ActionOutcome:
        assert self.current_executable is not None
        executable = self.current_executable.resolve()
        runtime_dir, target_bin = self._resolve_unix_runtime_target(executable)
        supervisor = (
            "LaunchAgent (KeepAlive=true)" if self.platform == "darwin" else "systemd --user (Restart=always)"
        )

        if runtime_dir is not None:
            backup_target = runtime_dir.parent / f"{runtime_dir.name}.bak"
            swap_kind = f"runtime/ directory ({runtime_dir})"
        else:
            backup_target = target_bin.with_name(f"{target_bin.name}.bak")
            swap_kind = f"standalone binary ({target_bin})"

        if dry_run:
            source_desc = str(downloaded_path) if downloaded_path is not None else (info.download_url or info.asset_name)
            return ActionOutcome(
                ok=True,
                action="apply_update_dry_run",
                message=(
                    f"[dry-run] {self.platform} standalone swap plan: extract {source_desc} into staging; "
                    f"atomically swap {swap_kind} with rollback backup at {backup_target}; "
                    f"exit cleanly so {supervisor} respawns the updated binary."
                ),
            )

        artifact = downloaded_path if downloaded_path is not None else self.download_and_verify(info)
        artifact = Path(artifact)
        if not artifact.is_file():
            return ActionOutcome(
                ok=False,
                action="apply_update_failed",
                message=f"Downloaded update archive does not exist: {artifact}",
            )

        expected_sha = (info.sha256 or "").strip().lower()
        if expected_sha:
            if not _SHA256_HEX_RE.match(expected_sha):
                raise UpdateVerificationError(f"Invalid expected SHA-256 format: {info.sha256!r}")
            actual_sha = compute_file_sha256(artifact)
            if not hmac.compare_digest(actual_sha, expected_sha):
                raise UpdateVerificationError(
                    f"SHA-256 mismatch for {artifact.name}: expected {expected_sha}, got {actual_sha}."
                )

        parent_dir = runtime_dir.parent if runtime_dir is not None else target_bin.parent
        parent_dir.mkdir(parents=True, exist_ok=True)
        staging_root = Path(tempfile.mkdtemp(prefix=".screenqr_stage_", dir=str(parent_dir)))

        try:
            _safe_extract_archive(artifact, staging_root)
            extracted_runtime = _locate_extracted_runtime(staging_root, binary_name=target_bin.name)
            if extracted_runtime is None:
                extracted_runtime = _locate_extracted_runtime(staging_root, binary_name="ScreenQR")
            if extracted_runtime is None:
                raise UpdateVerificationError(
                    f"Could not locate ScreenQR runtime binary inside archive {artifact.name}."
                )

            if runtime_dir is not None:
                staged_sibling = parent_dir / f".{runtime_dir.name}.new_{os.getpid()}"
                if staged_sibling.exists():
                    shutil.rmtree(staged_sibling, ignore_errors=True)
                shutil.move(str(extracted_runtime), str(staged_sibling))

                new_bin = staged_sibling / target_bin.name
                if not new_bin.is_file():
                    new_bin = staged_sibling / "ScreenQR"
                if os.name != "nt" and new_bin.is_file():
                    os.chmod(new_bin, os.stat(new_bin).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

                if backup_target.exists():
                    shutil.rmtree(backup_target)
                if runtime_dir.exists():
                    os.replace(runtime_dir, backup_target)
                try:
                    os.replace(staged_sibling, runtime_dir)
                    live_bin = runtime_dir / new_bin.name
                    if sys.platform == self.platform and live_bin.is_file():
                        proc = _run_quiet_cmd([str(live_bin), "--version"], cwd=runtime_dir, timeout=15.0)
                        if proc.returncode != 0:
                            raise RuntimeError(
                                f"New runtime failed --version (rc={proc.returncode}): {proc.stderr.strip()}"
                            )
                except Exception as exc:
                    # Atomic rollback to .bak
                    if runtime_dir.exists():
                        shutil.rmtree(runtime_dir, ignore_errors=True)
                    if backup_target.exists():
                        os.replace(backup_target, runtime_dir)
                    return ActionOutcome(
                        ok=False,
                        action="apply_update_rolled_back",
                        message=f"Update verification failed ({exc}); rolled back {runtime_dir} from {backup_target}.",
                    )
            else:
                new_bin_src = extracted_runtime / target_bin.name
                if not new_bin_src.is_file():
                    new_bin_src = extracted_runtime / "ScreenQR"
                staged_bin = parent_dir / f".{target_bin.name}.new_{os.getpid()}"
                shutil.copy2(new_bin_src, staged_bin)
                if os.name != "nt":
                    os.chmod(staged_bin, os.stat(staged_bin).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
                if backup_target.exists():
                    backup_target.unlink()
                if target_bin.exists():
                    os.replace(target_bin, backup_target)
                try:
                    os.replace(staged_bin, target_bin)
                    if sys.platform == self.platform:
                        proc = _run_quiet_cmd([str(target_bin), "--version"], cwd=parent_dir, timeout=15.0)
                        if proc.returncode != 0:
                            raise RuntimeError(
                                f"New binary failed --version (rc={proc.returncode}): {proc.stderr.strip()}"
                            )
                except Exception as exc:
                    if target_bin.exists():
                        target_bin.unlink(missing_ok=True)
                    if backup_target.exists():
                        os.replace(backup_target, target_bin)
                    return ActionOutcome(
                        ok=False,
                        action="apply_update_rolled_back",
                        message=f"Update verification failed ({exc}); rolled back {target_bin} from {backup_target}.",
                    )

            return ActionOutcome(
                ok=True,
                action="apply_update_ready_restart",
                message=(
                    f"Atomically swapped {swap_kind} (rollback backup at {backup_target}). "
                    f"Exit cleanly so {supervisor} respawns ScreenQR v{info.latest_version}."
                ),
            )
        finally:
            shutil.rmtree(staging_root, ignore_errors=True)

    def _apply_dev_source_update(self, info: UpdateInfo, *, dry_run: bool) -> ActionOutcome:
        release_url = (
            info.release_page_url
            or f"https://github.com/{self.config.update_repo}/releases/latest"
        )
        repo_root = _find_git_checkout_root()
        git_bin = shutil.which("git")

        if dry_run:
            if repo_root is not None and git_bin:
                return ActionOutcome(
                    ok=True,
                    action="apply_update_dry_run",
                    message=(
                        f"[dry-run] Dev/source checkout detected at {repo_root}: "
                        f"would verify clean working tree and run 'git pull --ff-only' "
                        f"(manual release page: {release_url})."
                    ),
                )
            return ActionOutcome(
                ok=True,
                action="apply_update_dry_run",
                message=f"[dry-run] Dev/source environment (no git checkout): download manually from {release_url}.",
            )

        if repo_root is None or not git_bin:
            return ActionOutcome(
                ok=True,
                action="manual_update",
                message=f"Manual update required for source installation: {release_url}",
            )

        status_proc = _run_quiet_cmd([git_bin, "status", "--porcelain"], cwd=repo_root, timeout=10.0)
        if status_proc.returncode != 0:
            return ActionOutcome(
                ok=False,
                action="manual_update",
                message=f"Unable to inspect git working tree; update manually from {release_url}",
            )
        if status_proc.stdout.strip():
            return ActionOutcome(
                ok=False,
                action="manual_update",
                message=(
                    f"Source checkout at {repo_root} has uncommitted changes; "
                    f"skipped git pull --ff-only. Release page: {release_url}"
                ),
            )

        pull_proc = _run_quiet_cmd([git_bin, "pull", "--ff-only"], cwd=repo_root, timeout=30.0)
        if pull_proc.returncode == 0:
            summary = pull_proc.stdout.strip() or "Already up to date."
            return ActionOutcome(
                ok=True,
                action="git_pull",
                message=f"Source checkout updated via git pull --ff-only: {summary}",
            )
        err = (pull_proc.stderr or pull_proc.stdout or f"exit {pull_proc.returncode}").strip()
        return ActionOutcome(
            ok=False,
            action="manual_update",
            message=f"git pull --ff-only failed ({err}); download manually from {release_url}",
        )

    def apply_update(
        self,
        info: UpdateInfo,
        downloaded_path: Path | None = None,
        dry_run: bool = False,
        relaunch: bool = True,
        current_pid: int | None = None,
    ) -> ActionOutcome:
        """Apply a downloaded (or downloadable) update safely for the active runtime mode."""
        if not info.update_available and downloaded_path is None:
            return ActionOutcome(
                ok=True,
                action="up_to_date",
                message=f"ScreenQR v{self.current_version} is already up to date.",
            )

        if self._is_standalone_executable():
            if self.platform == "win32":
                return self._apply_windows_update(
                    info,
                    downloaded_path=downloaded_path,
                    dry_run=dry_run,
                    relaunch=relaunch,
                    current_pid=current_pid,
                )
            if self.platform in ("darwin", "linux"):
                return self._apply_unix_update(
                    info,
                    downloaded_path=downloaded_path,
                    dry_run=dry_run,
                )

        return self._apply_dev_source_update(info, dry_run=dry_run)

    def start_background_loop(
        self,
        on_update_found: Callable[[UpdateInfo], None],
        initial_delay_sec: float = 15.0,
    ) -> None:
        """Start a clean daemon background thread that periodically checks for updates."""
        with self._bg_lock:
            if self._bg_thread is not None and self._bg_thread.is_alive():
                return
            self._stop_event.clear()

            hours = float(self.config.update_check_interval_hours)
            interval_sec = max(1.0, hours * 3600.0) if hours > 0 else 3600.0
            delay_sec = max(0.0, float(initial_delay_sec))

            def _worker() -> None:
                if delay_sec > 0 and self._stop_event.wait(delay_sec):
                    return
                while not self._stop_event.is_set():
                    try:
                        info = self.check_for_update()
                        if (
                            not self._stop_event.is_set()
                            and info.update_available
                            and info.latest_version
                            and info.latest_version != self._last_notified_version
                        ):
                            self._last_notified_version = info.latest_version
                            try:
                                on_update_found(info)
                            except Exception:
                                logger.exception("on_update_found callback raised an error.")
                    except Exception:
                        logger.exception("Unhandled error in background update check loop.")

                    if self._stop_event.wait(interval_sec):
                        return

            thread = threading.Thread(target=_worker, name="screenqr-updater", daemon=True)
            self._bg_thread = thread
            thread.start()

    def stop_background_loop(self) -> None:
        """Signal the background update thread to stop and wait cleanly for exit."""
        with self._bg_lock:
            self._stop_event.set()
            thread = self._bg_thread
            self._bg_thread = None

        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=5.0)
