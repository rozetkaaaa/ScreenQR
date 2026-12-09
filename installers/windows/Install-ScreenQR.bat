@echo off
setlocal EnableExtensions
title ScreenQR - Windows 1-Click Installer

set "SCRIPT_DIR=%~dp0"
set "PS_SCRIPT=%SCRIPT_DIR%install.ps1"

if not exist "%PS_SCRIPT%" (
    echo [ERROR] Could not find "%PS_SCRIPT%".
    echo Please run this script from the installers\windows folder.
    pause
    exit /b 1
)

echo Launching ScreenQR Windows Installer...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%PS_SCRIPT%" %*
set "EXIT_CODE=%ERRORLEVEL%"

if not "%EXIT_CODE%"=="0" (
    echo.
    echo [ERROR] Installation failed with exit code %EXIT_CODE%.
    if not defined CI pause
    exit /b %EXIT_CODE%
)

echo.
echo ScreenQR setup finished cleanly.
echo %* | findstr /I /C:"-DryRun" /C:"-NoStart" >nul
if errorlevel 1 (
    if not defined CI pause
)
exit /b 0
