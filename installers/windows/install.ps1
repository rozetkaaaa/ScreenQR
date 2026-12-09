<#
.SYNOPSIS
    ScreenQR smart Windows installer (zero-UAC, reboot-persistent).

.DESCRIPTION
    Detects whether a standalone `dist\ScreenQR.exe` binary is present and installs it
    to `%LOCALAPPDATA%\ScreenQR\ScreenQR.exe`. Otherwise creates an isolated Python
    virtual environment under `%LOCALAPPDATA%\ScreenQR\.venv` and configures a
    zero-console `pythonw.exe -m screenqr --tray` launcher.

    Registers reboot-persistent autostart via:
      1. HKCU\Software\Microsoft\CurrentVersion\Run ("ScreenQR" running `--tray`)
      2. Per-user Scheduled Task ("ScreenQR-Watchdog") with 5s logon delay,
         5-minute repeating `--ensure-running` health check, BelowNormal priority,
         and automatic crash restart (<RestartOnFailure>)
    Creates Start Menu and Desktop shortcuts. Supports -DryRun, -NoStart, and -NoWatchdog for safe testing.

.PARAMETER DryRun
    Preview all actions without modifying files, Registry, Scheduled Tasks, or processes.

.PARAMETER NoStart
    Complete installation without launching ScreenQR immediately afterward.

.PARAMETER NoWatchdog
    Skip creating the Scheduled Task crash-restart watchdog (keeps HKCU Run).

.PARAMETER NoDesktopShortcut
    Skip creating a shortcut on the user's Desktop.

.PARAMETER InstallDir
    Target installation folder (defaults to %LOCALAPPDATA%\ScreenQR).

.PARAMETER SourceRoot
    Optional path to the ScreenQR repository root (auto-detected from script location).
#>
[CmdletBinding()]
param(
    [switch]$DryRun,
    [switch]$NoStart,
    [switch]$NoWatchdog,
    [switch]$NoDesktopShortcut,
    [string]$InstallDir = "",
    [string]$SourceRoot = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($InstallDir)) {
    $InstallDir = Join-Path $env:LOCALAPPDATA "ScreenQR"
}

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
if ([string]::IsNullOrWhiteSpace($SourceRoot)) {
    $SourceRoot = (Resolve-Path (Join-Path $ScriptDir "..\..")).Path
} else {
    $SourceRoot = (Resolve-Path $SourceRoot).Path
}

$RunRegPath = "HKCU:\Software\Microsoft\CurrentVersion\Run"
$RunRegName = "ScreenQR"
$WatchdogTaskName = "ScreenQR-Watchdog"
$StartMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\ScreenQR"
$DesktopDir = [Environment]::GetFolderPath("Desktop")

function Write-Step {
    param([string]$Message)
    if ($DryRun) {
        Write-Host "[DRY-RUN] $Message" -ForegroundColor Cyan
    } else {
        Write-Host "[ScreenQR] $Message" -ForegroundColor Green
    }
}

function Write-Info {
    param([string]$Message)
    Write-Host "           $Message" -ForegroundColor Gray
}

function Escape-Xml {
    param([string]$Text)
    return [System.Security.SecurityElement]::Escape($Text)
}

function Stop-RunningScreenQR {
    Write-Step "Checking for running ScreenQR instances..."
    if ($DryRun) {
        Write-Info "Would stop any running ScreenQR.exe or screenqr pythonw processes."
        return
    }

    Get-Process -Name "ScreenQR" -ErrorAction SilentlyContinue | ForEach-Object {
        try {
            Write-Info "Stopping ScreenQR.exe (PID $($_.Id))..."
            Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue
        } catch {
            # Ignore race if already exited
        }
    }

    try {
        $pyProcs = Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe' OR Name = 'python.exe'" -ErrorAction SilentlyContinue
        foreach ($proc in $pyProcs) {
            if ($proc.ProcessId -ne $PID -and $proc.CommandLine -and ($proc.CommandLine -match "(?i)\bscreenqr\b")) {
                Write-Info "Stopping ScreenQR Python process (PID $($proc.ProcessId))..."
                Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue
            }
        }
    } catch {
        # CIM optional fallback
    }

    # Wait for processes & Windows image-section locks to release completely
    $deadline = (Get-Date).AddSeconds(10)
    while ((Get-Date) -lt $deadline) {
        $alive = @(Get-Process -Name "ScreenQR" -ErrorAction SilentlyContinue)
        if ($alive.Count -eq 0) { break }
        Start-Sleep -Milliseconds 150
    }
    Start-Sleep -Milliseconds 350
}

function Copy-BinaryWithRetry {
    param(
        [Parameter(Mandatory = $true)][string]$SourcePath,
        [Parameter(Mandatory = $true)][string]$DestPath
    )

    $stagedPath = "$DestPath.new"
    $oldPath = "$DestPath.old"
    if (Test-Path -LiteralPath $oldPath) {
        Remove-Item -LiteralPath $oldPath -Force -ErrorAction SilentlyContinue
    }
    Copy-Item -LiteralPath $SourcePath -Destination $stagedPath -Force

    for ($attempt = 1; $attempt -le 20; $attempt++) {
        try {
            if (Test-Path -LiteralPath $DestPath) {
                try {
                    Remove-Item -LiteralPath $DestPath -Force
                } catch {
                    # Windows permits renaming a transiently-locked executable
                    if (Test-Path -LiteralPath $oldPath) {
                        Remove-Item -LiteralPath $oldPath -Force -ErrorAction SilentlyContinue
                    }
                    Move-Item -LiteralPath $DestPath -Destination $oldPath -Force
                }
            }
            Move-Item -LiteralPath $stagedPath -Destination $DestPath -Force
            if (Test-Path -LiteralPath $oldPath) {
                Remove-Item -LiteralPath $oldPath -Force -ErrorAction SilentlyContinue
            }
            return
        } catch {
            if ($attempt -eq 20) { throw }
            Start-Sleep -Milliseconds 250
        }
    }
}

function Find-SystemPython {
    $candidates = @()
    $repoVenvPy = Join-Path $SourceRoot ".venv\Scripts\python.exe"
    if (Test-Path $repoVenvPy) {
        $candidates += $repoVenvPy
    }
    $pyCmd = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($pyCmd) {
        $candidates += $pyCmd.Source
    }
    $pyLauncher = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        try {
            $resolved = & $pyLauncher.Source -3 -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and -not [string]::IsNullOrWhiteSpace($resolved)) {
                $candidates += $resolved.Trim()
            }
        } catch {
            # Ignore launcher probe error
        }
    }

    foreach ($exe in ($candidates | Select-Object -Unique)) {
        if (-not (Test-Path $exe)) { continue }
        try {
            $verOut = & $exe -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
            if ($LASTEXITCODE -eq 0 -and $verOut) {
                $parts = $verOut.Trim().Split(".")
                if ([int]$parts[0] -ge 3 -and [int]$parts[1] -ge 10) {
                    return $exe
                }
            }
        } catch {
            continue
        }
    }
    return $null
}

function Find-OnedirRuntime {
    $candidates = @(
        (Join-Path $SourceRoot "dist\ScreenQR\ScreenQR.exe"),
        (Join-Path $ScriptDir "runtime\ScreenQR.exe"),
        (Join-Path $ScriptDir "ScreenQR\ScreenQR.exe")
    )
    foreach ($cand in $candidates) {
        if (Test-Path $cand) {
            return (Resolve-Path (Split-Path -Parent $cand)).Path
        }
    }
    return $null
}

function Find-StandaloneExe {
    $candidates = @(
        (Join-Path $SourceRoot "dist\ScreenQR.exe"),
        (Join-Path $ScriptDir "ScreenQR.exe")
    )
    foreach ($cand in $candidates) {
        if (Test-Path $cand) {
            return (Resolve-Path $cand).Path
        }
    }
    return $null
}

function New-ShortcutFile {
    param(
        [string]$ShortcutPath,
        [string]$TargetPath,
        [string]$Arguments = "",
        [string]$WorkingDirectory = "",
        [string]$Description = "ScreenQR On-Screen QR Scanner",
        [string]$IconLocation = ""
    )

    if ($DryRun) {
        Write-Info "Would create shortcut: $ShortcutPath -> $TargetPath $Arguments"
        return
    }

    $parent = Split-Path -Parent $ShortcutPath
    if (-not (Test-Path $parent)) {
        New-Item -ItemType Directory -Path $parent -Force | Out-Null
    }

    $shell = New-Object -ComObject WScript.Shell
    $lnk = $shell.CreateShortcut($ShortcutPath)
    $lnk.TargetPath = $TargetPath
    $lnk.Arguments = $Arguments
    if (-not [string]::IsNullOrWhiteSpace($WorkingDirectory)) {
        $lnk.WorkingDirectory = $WorkingDirectory
    }
    $lnk.Description = $Description
    if (-not [string]::IsNullOrWhiteSpace($IconLocation)) {
        $lnk.IconLocation = $IconLocation
    }
    $lnk.Save()
}

function Register-WatchdogTask {
    param(
        [string]$TaskName,
        [string]$CommandPath,
        [string]$Arguments,
        [string]$WorkingDir
    )

    $escapedCmd = Escape-Xml $CommandPath
    $escapedArgs = Escape-Xml $Arguments
    $escapedDir = Escape-Xml $WorkingDir
    $escapedUser = Escape-Xml ("$env:USERDOMAIN\$env:USERNAME")

    $xmlContent = @"
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Author>ScreenQR</Author>
    <Description>Starts ScreenQR silently on logon, verifies it stays alive every 5 minutes (--ensure-running), and restarts automatically after unexpected exits.</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Repetition>
        <Interval>PT5M</Interval>
        <StopAtDurationEnd>false</StopAtDurationEnd>
      </Repetition>
      <Enabled>true</Enabled>
      <UserId>$escapedUser</UserId>
      <Delay>PT5S</Delay>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>$escapedUser</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>999</Count>
    </RestartOnFailure>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>$escapedCmd</Command>
      <Arguments>$escapedArgs</Arguments>
      <WorkingDirectory>$escapedDir</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"@

    if ($DryRun) {
        Write-Step "Would register Scheduled Task '$TaskName' (LogonTrigger PT5S + PT5M repeating --ensure-running + RestartOnFailure 1m x 999)."
        Write-Info "Command: $CommandPath $Arguments"
        return
    }

    $tempXml = Join-Path $env:TEMP ("screenqr_task_" + [Guid]::NewGuid().ToString("N") + ".xml")
    try {
        [System.IO.File]::WriteAllText($tempXml, $xmlContent, [System.Text.Encoding]::Unicode)
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        $out = & schtasks.exe /Create /TN $TaskName /XML $tempXml /F 2>&1
        $createRc = $LASTEXITCODE
        $ErrorActionPreference = $prevEap
        if ($createRc -ne 0) {
            Write-Warning "Scheduled Task registration returned code ${createRc}: $out (HKCU Run autostart remains active)."
        } else {
            Write-Step "Registered self-healing watchdog task '$TaskName' (PT5M --ensure-running)."
            # Clean up legacy task names from earlier versions if present (PS 5.1 stderr-safe)
            foreach ($legacyTask in @("ScreenQR", "ScreenQR_Autostart")) {
                $existingLegacy = Get-ScheduledTask -TaskName $legacyTask -ErrorAction SilentlyContinue
                if ($null -ne $existingLegacy) {
                    $prevEap2 = $ErrorActionPreference
                    $ErrorActionPreference = "Continue"
                    $null = & schtasks.exe /Delete /TN $legacyTask /F 2>&1
                    $ErrorActionPreference = $prevEap2
                }
            }
        }
    } finally {
        if (Test-Path $tempXml) {
            Remove-Item $tempXml -Force -ErrorAction SilentlyContinue
        }
    }
}

Write-Host ""
Write-Host "============================================================" -ForegroundColor DarkCyan
Write-Host "  ScreenQR v1.2.2 - Windows Smart Installer (Zero-UAC)" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor DarkCyan
Write-Info "Source root : $SourceRoot"
Write-Info "Install dir : $InstallDir"
Write-Info "Flags       : DryRun=$DryRun, NoStart=$NoStart, NoWatchdog=$NoWatchdog"
Write-Host ""

Stop-RunningScreenQR

$OnedirSource = Find-OnedirRuntime
$StandaloneSource = Find-StandaloneExe
$IconSource = Join-Path $ScriptDir "screenqr.ico"
$InstalledIcon = Join-Path $InstallDir "screenqr.ico"
$LaunchTarget = ""
$LaunchTrayArgs = ""
$LaunchWatchdogArgs = ""
$LaunchScanArgs = ""
$IconLocation = ""
$InstallMode = ""

if (-not $DryRun) {
    New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
}

if ($OnedirSource) {
    $InstallMode = "standalone-fast"
    $RuntimeDest = Join-Path $InstallDir "runtime"
    $InstalledExe = Join-Path $RuntimeDest "ScreenQR.exe"
    Write-Step "Detected instant-start onedir runtime: $OnedirSource (zero unpack lag)"
    if ($DryRun) {
        Write-Info "Would mirror $OnedirSource -> $RuntimeDest"
    } else {
        $stagingDir = Join-Path $InstallDir "runtime.new"
        $oldDir = Join-Path $InstallDir "runtime.old"
        if (Test-Path -LiteralPath $stagingDir) { Remove-Item -LiteralPath $stagingDir -Recurse -Force -ErrorAction SilentlyContinue }
        if (Test-Path -LiteralPath $oldDir) { Remove-Item -LiteralPath $oldDir -Recurse -Force -ErrorAction SilentlyContinue }
        Copy-Item -Path $OnedirSource -Destination $stagingDir -Recurse -Force
        if (Test-Path -LiteralPath $RuntimeDest) {
            Move-Item -LiteralPath $RuntimeDest -Destination $oldDir -Force
        }
        Move-Item -LiteralPath $stagingDir -Destination $RuntimeDest -Force
        if (Test-Path -LiteralPath $oldDir) { Remove-Item -LiteralPath $oldDir -Recurse -Force -ErrorAction SilentlyContinue }
        # Clean legacy top-level onefile ScreenQR.exe if present
        $legacyExe = Join-Path $InstallDir "ScreenQR.exe"
        if (Test-Path -LiteralPath $legacyExe) {
            Remove-Item -LiteralPath $legacyExe -Force -ErrorAction SilentlyContinue
        }
    }
    $LaunchTarget = $InstalledExe
    $LaunchTrayArgs = "--tray"
    $LaunchWatchdogArgs = "--ensure-running"
    $LaunchScanArgs = "--scan-now"
    $IconLocation = "$InstalledExe,0"
} elseif ($StandaloneSource) {
    $InstallMode = "standalone"
    $InstalledExe = Join-Path $InstallDir "ScreenQR.exe"
    Write-Step "Detected standalone binary: $StandaloneSource"
    if ($DryRun) {
        Write-Info "Would copy $StandaloneSource -> $InstalledExe"
    } else {
        Copy-BinaryWithRetry -SourcePath $StandaloneSource -DestPath $InstalledExe
    }
    $LaunchTarget = $InstalledExe
    $LaunchTrayArgs = "--tray"
    $LaunchWatchdogArgs = "--ensure-running"
    $LaunchScanArgs = "--scan-now"
    $IconLocation = "$InstalledExe,0"
} else {
    $InstallMode = "venv"
    Write-Step "No dist\ScreenQR.exe found; configuring isolated Python venv mode (zero-console pythonw.exe)."
    $DesktopPkgDir = Join-Path $SourceRoot "desktop"
    if (-not (Test-Path (Join-Path $DesktopPkgDir "pyproject.toml"))) {
        throw "Neither dist\ScreenQR.exe nor desktop\pyproject.toml was found under '$SourceRoot'."
    }

    $SystemPython = Find-SystemPython
    if (-not $SystemPython) {
        throw "Python 3.10+ is required for venv installation mode. Install Python 3.10+ or build dist\ScreenQR.exe first."
    }
    Write-Info "Using Python interpreter: $SystemPython"

    $VenvDir = Join-Path $InstallDir ".venv"
    $VenvPython = Join-Path $VenvDir "Scripts\python.exe"
    $VenvPythonW = Join-Path $VenvDir "Scripts\pythonw.exe"
    $InstalledDesktop = Join-Path $InstallDir "desktop"
    $InstalledPwa = Join-Path $InstallDir "mobile\pwa"
    $SourcePwa = Join-Path $SourceRoot "mobile\pwa"

    if ($DryRun) {
        Write-Info "Would create virtual environment at $VenvDir"
        Write-Info "Would copy desktop sources -> $InstalledDesktop and install via pip"
        if (Test-Path $SourcePwa) {
            Write-Info "Would copy mobile/pwa assets -> $InstalledPwa"
        }
    } else {
        if (-not (Test-Path $VenvPython)) {
            & $SystemPython -m venv $VenvDir
            if ($LASTEXITCODE -ne 0) {
                throw "Failed to create virtual environment at $VenvDir."
            }
        }

        if (Test-Path $InstalledDesktop) {
            Remove-Item -Path $InstalledDesktop -Recurse -Force
        }
        Copy-Item -Path $DesktopPkgDir -Destination $InstalledDesktop -Recurse -Force

        if (Test-Path $SourcePwa) {
            if (Test-Path $InstalledPwa) {
                Remove-Item -Path $InstalledPwa -Recurse -Force
            }
            New-Item -ItemType Directory -Path (Split-Path -Parent $InstalledPwa) -Force | Out-Null
            Copy-Item -Path $SourcePwa -Destination $InstalledPwa -Recurse -Force
        }

        Write-Step "Installing ScreenQR package into isolated venv..."
        & $VenvPython -m pip install --disable-pip-version-check --quiet $InstalledDesktop
        if ($LASTEXITCODE -ne 0) {
            throw "pip install failed for $InstalledDesktop (exit code $LASTEXITCODE)."
        }
    }

    if ((Test-Path $VenvPythonW) -or $DryRun) {
        $LaunchTarget = $VenvPythonW
    } else {
        $LaunchTarget = $VenvPython
    }
    $LaunchTrayArgs = "-m screenqr --tray"
    $LaunchWatchdogArgs = "-m screenqr --ensure-running"
    $LaunchScanArgs = "-m screenqr --scan-now"

    if (Test-Path $IconSource) {
        if (-not $DryRun) {
            Copy-Item -Path $IconSource -Destination $InstalledIcon -Force
        }
        $IconLocation = "$InstalledIcon,0"
    }
}

# Copy icon and uninstaller into InstallDir so uninstall always works standalone
$UninstallSource = Join-Path $ScriptDir "uninstall.ps1"
$InstalledUninstall = Join-Path $InstallDir "uninstall.ps1"
if (Test-Path $UninstallSource) {
    if ($DryRun) {
        Write-Info "Would copy $UninstallSource -> $InstalledUninstall"
    } else {
        Copy-Item -Path $UninstallSource -Destination $InstalledUninstall -Force
    }
}
if ((Test-Path $IconSource) -and ($InstallMode -eq "standalone")) {
    if (-not $DryRun) {
        Copy-Item -Path $IconSource -Destination $InstalledIcon -Force
    }
}

# 1. Register HKCU Run autostart
$RunCommandValue = "`"$LaunchTarget`" $LaunchTrayArgs"
Write-Step "Registering HKCU startup entry ($RunRegPath\$RunRegName)..."
if ($DryRun) {
    Write-Info "Would set Registry value '$RunRegName' = $RunCommandValue"
} else {
    if (-not (Test-Path $RunRegPath)) {
        New-Item -Path $RunRegPath -Force | Out-Null
    }
    Set-ItemProperty -Path $RunRegPath -Name $RunRegName -Value $RunCommandValue
}

# 2. Register Scheduled Task self-healing watchdog (--ensure-running every 5 min)
if (-not $NoWatchdog) {
    Register-WatchdogTask -TaskName $WatchdogTaskName -CommandPath $LaunchTarget -Arguments $LaunchWatchdogArgs -WorkingDir $InstallDir
} else {
    Write-Info "Skipping Scheduled Task watchdog (-NoWatchdog specified)."
}

# 3. Create Start Menu shortcuts
Write-Step "Creating Start Menu shortcuts under $StartMenuDir..."
New-ShortcutFile `
    -ShortcutPath (Join-Path $StartMenuDir "ScreenQR.lnk") `
    -TargetPath $LaunchTarget `
    -Arguments $LaunchTrayArgs `
    -WorkingDirectory $InstallDir `
    -Description "ScreenQR - On-Screen QR Scanner (System Tray)" `
    -IconLocation $IconLocation

New-ShortcutFile `
    -ShortcutPath (Join-Path $StartMenuDir "ScreenQR - Instant Scan.lnk") `
    -TargetPath $LaunchTarget `
    -Arguments $LaunchScanArgs `
    -WorkingDirectory $InstallDir `
    -Description "ScreenQR - Trigger Instant Screen QR Scan" `
    -IconLocation $IconLocation

if (Test-Path $UninstallSource) {
    $PsExe = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    New-ShortcutFile `
        -ShortcutPath (Join-Path $StartMenuDir "Uninstall ScreenQR.lnk") `
        -TargetPath $PsExe `
        -Arguments "-NoProfile -ExecutionPolicy Bypass -File `"$InstalledUninstall`"" `
        -WorkingDirectory $InstallDir `
        -Description "Uninstall ScreenQR cleanly" `
        -IconLocation "imageres.dll,84"
}

# 4. Create Desktop shortcut
if (-not $NoDesktopShortcut) {
    Write-Step "Creating Desktop shortcut..."
    New-ShortcutFile `
        -ShortcutPath (Join-Path $DesktopDir "ScreenQR.lnk") `
        -TargetPath $LaunchTarget `
        -Arguments $LaunchTrayArgs `
        -WorkingDirectory $InstallDir `
        -Description "ScreenQR - On-Screen QR Scanner" `
        -IconLocation $IconLocation
}

# 5. Start immediately unless -NoStart or -DryRun
if (-not $NoStart) {
    if ($DryRun) {
        Write-Step "Would launch ScreenQR in background: $LaunchTarget $LaunchTrayArgs"
    } else {
        Write-Step "Starting ScreenQR in system tray..."
        Start-Process -FilePath $LaunchTarget -ArgumentList $LaunchTrayArgs -WorkingDirectory $InstallDir
    }
} else {
    Write-Info "Skipping immediate launch (-NoStart specified)."
}

Write-Host ""
Write-Host "============================================================" -ForegroundColor DarkGreen
if ($DryRun) {
    Write-Host "  [DRY-RUN COMPLETE] No system changes were made." -ForegroundColor Cyan
} else {
    Write-Host "  ScreenQR installed successfully! (Mode: $InstallMode)" -ForegroundColor Green
}
Write-Host "  Hotkeys:" -ForegroundColor White
Write-Host "    Ctrl+Shift+Q  -> Instant full-screen QR scan" -ForegroundColor Gray
Write-Host "    Ctrl+Alt+Q    -> Hold-to-Scan live radar" -ForegroundColor Gray
Write-Host "    Ctrl+Shift+A  -> Region snip QR scan" -ForegroundColor Gray
Write-Host "  Autostart: Enabled (HKCU Run + 5-min self-healing watchdog)" -ForegroundColor Gray
Write-Host "============================================================" -ForegroundColor DarkGreen
Write-Host ""
