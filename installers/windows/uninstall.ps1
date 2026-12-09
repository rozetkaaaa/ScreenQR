<#
.SYNOPSIS
    Cleanly uninstalls ScreenQR from Windows.

.DESCRIPTION
    Stops running ScreenQR instances, removes HKCU Run autostart key,
    removes Scheduled Task watchdog entries, deletes Start Menu and Desktop
    shortcuts, and removes the %LOCALAPPDATA%\ScreenQR application directory.

.PARAMETER DryRun
    Preview all uninstall actions without modifying the system.

.PARAMETER PurgeConfig
    Also delete user configuration and scan history under %APPDATA%\ScreenQR.

.PARAMETER InstallDir
    Application directory to remove (defaults to %LOCALAPPDATA%\ScreenQR).
#>
[CmdletBinding()]
param(
    [switch]$DryRun,
    [switch]$PurgeConfig,
    [string]$InstallDir = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($InstallDir)) {
    $InstallDir = Join-Path $env:LOCALAPPDATA "ScreenQR"
}

$RunRegPath = "HKCU:\Software\Microsoft\CurrentVersion\Run"
$RunRegName = "ScreenQR"
$TaskNames = @("ScreenQR-Watchdog", "ScreenQR", "ScreenQR_Autostart")
$StartMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\ScreenQR"
$DesktopShortcut = Join-Path ([Environment]::GetFolderPath("Desktop")) "ScreenQR.lnk"
$ConfigDir = Join-Path $env:APPDATA "ScreenQR"

function Write-Step {
    param([string]$Message)
    if ($DryRun) {
        Write-Host "[DRY-RUN] $Message" -ForegroundColor Cyan
    } else {
        Write-Host "[ScreenQR] $Message" -ForegroundColor Yellow
    }
}

Write-Host ""
Write-Host "============================================================" -ForegroundColor DarkYellow
Write-Host "  ScreenQR - Windows Clean Uninstaller" -ForegroundColor Yellow
Write-Host "============================================================" -ForegroundColor DarkYellow
Write-Host ""

# 1. Stop running processes
Write-Step "Stopping running ScreenQR processes..."
if (-not $DryRun) {
    Get-Process -Name "ScreenQR" -ErrorAction SilentlyContinue | ForEach-Object {
        Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue
    }
    try {
        $pyProcs = Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe' OR Name = 'python.exe'" -ErrorAction SilentlyContinue
        foreach ($proc in $pyProcs) {
            if ($proc.ProcessId -ne $PID -and $proc.CommandLine -and ($proc.CommandLine -match "(?i)\bscreenqr\b")) {
                Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue
            }
        }
    } catch {
        # Best effort
    }
    Start-Sleep -Milliseconds 400
}

# 2. Remove HKCU Run Registry entry
Write-Step "Removing Registry startup entry ($RunRegPath\$RunRegName)..."
if (-not $DryRun) {
    if (Test-Path $RunRegPath) {
        $prop = Get-ItemProperty -Path $RunRegPath -Name $RunRegName -ErrorAction SilentlyContinue
        if ($null -ne $prop) {
            Remove-ItemProperty -Path $RunRegPath -Name $RunRegName -Force -ErrorAction SilentlyContinue
        }
    }
}

# 3. Remove Scheduled Task watchdog(s) (PS 5.1 stderr-safe)
foreach ($task in $TaskNames) {
    Write-Step "Removing Scheduled Task '$task' (if present)..."
    if (-not $DryRun) {
        $existingTask = Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue
        if ($null -ne $existingTask) {
            $prevEap = $ErrorActionPreference
            $ErrorActionPreference = "Continue"
            $null = & schtasks.exe /Delete /TN $task /F 2>&1
            $ErrorActionPreference = $prevEap
        }
    }
}

# 4. Remove Start Menu and Desktop shortcuts
if (Test-Path $StartMenuDir) {
    Write-Step "Removing Start Menu folder: $StartMenuDir"
    if (-not $DryRun) {
        Remove-Item -Path $StartMenuDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}

if (Test-Path $DesktopShortcut) {
    Write-Step "Removing Desktop shortcut: $DesktopShortcut"
    if (-not $DryRun) {
        Remove-Item -Path $DesktopShortcut -Force -ErrorAction SilentlyContinue
    }
}

# 5. Remove application installation directory
if (Test-Path $InstallDir) {
    $CurrentScript = $MyInvocation.MyCommand.Path
    $RunningInsideInstallDir = $false
    if ($CurrentScript) {
        $ResolvedInstall = (Resolve-Path $InstallDir).Path.TrimEnd("\")
        $ResolvedScript = (Resolve-Path $CurrentScript).Path
        if ($ResolvedScript.StartsWith($ResolvedInstall, [System.StringComparison]::OrdinalIgnoreCase)) {
            $RunningInsideInstallDir = $true
        }
    }

    Write-Step "Removing installation directory: $InstallDir"
    if (-not $DryRun) {
        if ($RunningInsideInstallDir) {
            $cmdLine = "/c ping 127.0.0.1 -n 3 >nul & rmdir /s /q `"$InstallDir`""
            Start-Process -FilePath "cmd.exe" -ArgumentList $cmdLine -WindowStyle Hidden
        } else {
            Remove-Item -Path $InstallDir -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
} else {
    Write-Step "Installation directory not present: $InstallDir (nothing to remove)."
}

# 6. Optional user config/history purge
if ($PurgeConfig) {
    Write-Step "Purging user config and scan history: $ConfigDir"
    if (-not $DryRun -and (Test-Path $ConfigDir)) {
        Remove-Item -Path $ConfigDir -Recurse -Force -ErrorAction SilentlyContinue
    }
} else {
    Write-Host "           User config/history preserved at $ConfigDir (pass -PurgeConfig to delete)." -ForegroundColor Gray
}

Write-Host ""
if ($DryRun) {
    Write-Host "  [DRY-RUN COMPLETE] No system changes were made." -ForegroundColor Cyan
} else {
    Write-Host "  ScreenQR has been uninstalled cleanly." -ForegroundColor Green
}
Write-Host ""
