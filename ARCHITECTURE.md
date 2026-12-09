# ScreenQR Architecture & Engineering Specification

This document describes the end-to-end architecture, latency-optimized QR decoding pipeline, cross-OS capture/hotkey/persistence matrices, **Cross-Device OTA Auto-Update System (v1.1.0)**, coordinate-space invariants, and security/privacy model of **ScreenQR v1.1.0**.

**Canonical Public Endpoints:**
- **GitHub Repository:** `https://github.com/rozetkaaaa/ScreenQR`
- **Live Offline PWA (GitHub Pages):** `https://rozetkaaaa.github.io/ScreenQR/`
- **Canonical OTA Manifest (GitHub Pages CDN):** `https://rozetkaaaa.github.io/ScreenQR/version.json`
- **Fallback Release API:** `https://api.github.com/repos/rozetkaaaa/ScreenQR/releases/latest`
- **iOS Install Guide & Shortcut Portal:** `https://rozetkaaaa.github.io/ScreenQR/ios/INSTALL_IOS.html`

---

## 1. System Overview

ScreenQR is organized into cleanly separated layers sharing strict domain contracts (`desktop/screenqr/contracts.py`) and zero machine-specific paths:

```mermaid
flowchart TB
    subgraph Triggers["Global Triggers & Entrypoints"]
        HK["HotkeyManager<br/>Win32 RegisterHotKey / pynput<br/>Instant | Hold-to-Scan | Snip"]
        TRAY["TrayController<br/>pystray daemon + Test QR + Update Notice"]
        CLI["CLI & SingleInstanceGuard<br/>Mutex/flock + 127.0.0.1:18741 IPC"]
    end

    subgraph Platform["Cross-OS Platform Adapters"]
        DPI["platform/dpi.py<br/>Per-Monitor DPI V2, Work Areas, Cursor"]
        CAP["platform/capture.py<br/>mss / ImageGrab / screencapture / Wayland"]
        AUTO["platform/autostart.py<br/>HKCU Run + Task XML | LaunchAgent | systemd"]
    end

    subgraph Core["Deterministic Core Engine"]
        DEC["core/decoder.py + preprocess.py<br/>3-Stage zxing-cpp + OpenCV + ROI/4K Tiles"]
        PAY["core/payload.py<br/>13 PayloadKinds + Security Shield"]
        ACT["core/actions.py<br/>Clipboard, Safe URL, Wi-Fi, PCM Chime"]
        UPD["core/updater.py<br/>AutoUpdater + SHA-256 + Atomic Swap/Rollback"]
        STATE["core/{config,history,i18n}.py<br/>Atomic JSON, SQLite WAL, RU/EN"]
    end

    subgraph UI["Zero-Focus-Steal Desktop UI"]
        LASER["ui/overlay.py<br/>Click-Through LaserOverlay + Radar"]
        HUD["ui/hud.py<br/>Clamped Dark-Glass ActionHUD"]
        SNIP["ui/snip.py<br/>Frozen-Screen RegionSnipOverlay"]
        SET["ui/settings_ui.py<br/>Settings, History, Updates & Phone Pairing"]
    end

    subgraph Mobile["Mobile & Companion Ecosystem"]
        SRV["companion/server.py<br/>LAN HTTP :18742 + /api/push-to-desktop"]
        PWA["mobile/pwa/<br/>Offline SW + BarcodeDetector + jsQR + OTA Banner"]
        AND["mobile/android/<br/>Kotlin AccessibilityService + Quick Tile + AppUpdater"]
        IOS["mobile/ios/<br/>SwiftUI Vision + UpdateChecker + BackTap Shortcut"]
    end

    subgraph OTA["GitHub CI/CD & Public CDN"]
        GHA["GitHub Actions<br/>release-all.yml + generate_version_manifest.py"]
        GHR["GitHub Releases<br/>Binaries + APK + SHA256SUMS.txt + version.json"]
        GHP["GitHub Pages CDN<br/>PWA + version.json + ios/ Portal"]
    end

    Triggers --> CAP
    DPI --> CAP
    CAP -->|"CaptureFrame (RGB, origin_x/y)"| DEC
    DEC -->|"QRDetection[] (virtual screen coords)"| PAY
    PAY -->|"ParsedPayload + RiskLevel"| HUD
    DEC --> LASER
    HUD --> ACT
    PAY --> STATE
    SNIP -->|"BoundingBox"| CAP
    SET --> AUTO
    SET --> SRV
    SET --> UPD
    TRAY --> UPD
    SRV <-->|"LAN HTTP / Push Clipboard"| PWA
    GHA --> GHR
    GHA --> GHP
    GHP -.->|"version.json / SW OTA"| UPD
    GHP -.->|"version.json / SW OTA"| PWA
    GHP -.->|"version.json"| AND
    GHP -.->|"version.json + ios/"| IOS
    GHR -.->|"SHA-256 Verified Binaries"| UPD
    GHR -.->|"SHA-256 Verified APK"| AND
```

---

## 2. Multi-Stage QR Decoding Latency Pipeline

To guarantee **<50 ms median latency on 1080p** while still rescuing adversarial cases (48 px QR codes on 4K displays, dark-mode inverted QRs, 15°/45°/90° rotations, Gaussian blur, low contrast, and multi-QR screens), `screenqr.core.decoder.QRDecoder` executes an early-exit 3-stage cascade:

```mermaid
flowchart LR
    IN["CaptureFrame<br/>H x W x 3 RGB uint8<br/>(origin_x, origin_y)"] --> S1

    S1["Stage 1: zxing_fast<br/>zxingcpp.read_barcodes<br/>QRCode | MicroQR | RMQR<br/>rotate + downscale + invert<br/>(~10-25 ms @ 1080p)"]
    S1 -->|"Found & !deep"| MAP
    S1 -->|"Empty or deep=True"| S2

    S2["Stage 2: Contrast & Fallback<br/>1. Grayscale + CLAHE + Unsharp Mask<br/>2. zxing_inverted / GlobalHistogram<br/>3. cv2.QRCodeDetectorAruco<br/>4. cv2.QRCodeDetector (std & inverted)"]
    S2 -->|"Found & !deep"| MAP
    S2 -->|"Empty or deep=True"| S3

    S3["Stage 3: Spatial Rescue<br/>1. cursor_roi: 640x640 around cursor @ 2x<br/>2. tiled_4k: 2x2 tiles (15% overlap) @ 2x<br/>3. region_upscale: 2x/3x for small snips"]
    S3 --> MAP

    MAP["Coordinate Transform & Dedup<br/>virtual_x = origin_x + offset_x + x / scale<br/>Dedup by (raw_text, IoU > 0.45)<br/>Sort by distance_to_cursor ASC"]
    MAP --> OUT["tuple[list[QRDetection], decode_ms]"]
```

### Latency Budget & Stage Responsibilities

| Stage | `decoder_stage` Tags | When Executed | Target Cost (1080p) | Solves |
| :--- | :--- | :--- | :---: | :--- |
| **Capture** | `mss` (thread-local handle) | Always first | 8–20 ms | Full virtual desktop RGB buffer |
| **Stage 1** | `zxing_fast` | Always | 10–25 ms | Standard, dark-mode inverted, rotated, multi-QR, UTF-8/Cyrillic |
| **Stage 2** | `zxing_inverted`, `opencv_aruco`, `opencv_std` | Only if Stage 1 empty or `deep=True` | +15–45 ms | Low-contrast, Gaussian blur, perspective warp, noisy anti-aliasing |
| **Stage 3** | `cursor_roi`, `tiled_4k`, `region_upscale` | Only if Stage 2 empty or `deep=True` | +25–90 ms | Tiny 48 px QR on 3840×2160 4K displays, dense UI corners |

---

## 3. Zero-Drift Virtual Coordinate Space & DPI Law

Multi-monitor desktops frequently have negative coordinates (e.g., a left secondary monitor at `x = -1920, y = 0`) and mixed DPI scaling (`100%` + `150%` / `200%`). ScreenQR enforces a strict **single coordinate space invariant**:

1. **DPI Awareness First:** `screenqr.platform.dpi.enable_dpi_awareness()` runs at startup before creating any Tk window, invoking `SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)` (`-4`) on Windows with graceful fallback to `SetProcessDpiAwareness(2)` / `SetProcessDPIAware()`.
2. **Virtual Origin Propagation:** Every `CaptureFrame` carries exact `origin_x` and `origin_y` (matching `mss.monitors[0]["left"]` / `["top"]`, or the selected crop origin for `capture_region`).
3. **Invariant Coordinates on Every Detection:** Every `QRDetection.bbox` and `QRDetection.polygon` is mapped into virtual screen coordinates:
   $$\text{screen\_x} = \text{frame.origin\_x} + \text{tile\_offset\_x} + \frac{\text{local\_x}}{\text{upscale\_factor}}$$
4. **Click-Through Laser Overlay:** `LaserOverlay` positions borderless transparent windows directly at each detection's virtual-screen `BoundingBox`. On Windows, it applies `WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE` with `-transparentcolor #010101` so clicks pass straight through and focus never leaves the user's active app.
5. **Work-Area Clamped HUD:** `ActionHUD` resolves the active monitor via `get_monitor_for_point(anchor)` and clamps the HUD card inside `MonitorInfo.effective_work_area()` (`GetMonitorInfoW` `rcWork`), preventing off-screen overflow or clipping behind the taskbar/Dock.

---

## 4. Cross-Device Auto-Update Architecture (v1.1.0)

ScreenQR v1.1.0 ships an end-to-end **Zero-Touch OTA Update Pipeline** so pushing a version bump (or fix) to `main` or tagging `v*` automatically builds, hashes, publishes, and rolls out verified updates to Windows, macOS, Linux, Android, iOS, and Web PWA devices.

### 4.1 End-to-End Release & OTA Distribution Flow

```mermaid
sequenceDiagram
    participant Dev as Developer (git push main / tag v*)
    participant CI as GitHub Actions (release-all.yml)
    participant Rel as GitHub Releases (rozetkaaaa/ScreenQR)
    participant Pages as GitHub Pages CDN (rozetkaaaa.github.io/ScreenQR)
    participant Desk as Desktop (Win / macOS / Linux)
    participant Mob as Mobile (Android / iOS / PWA)

    Dev->>CI: Push to main or tag vX.Y.Z
    CI->>CI: Test matrix (Ubuntu / macOS / Windows)
    CI->>CI: Build EXE, macOS ZIP/DMG, Linux tar.gz/AppImage, Android APK
    CI->>CI: Stage iOS .shortcut + run scripts/generate_version_manifest.py
    CI->>Rel: Publish/update tag vX.Y.Z (binaries + SHA256SUMS.txt + version.json, make_latest=true)
    CI->>Pages: Deploy PWA root + version.json + ios/INSTALL_IOS.html + ios/ScreenQR-BackTap.shortcut
    Desk->>Pages: GET /version.json (fallback: GitHub Releases API)
    Desk->>Rel: Stream asset to .part + verify SHA-256
    Desk->>Desk: Atomic swap + .bak rollback + relaunch/respawn
    Mob->>Pages: GET /version.json + Service Worker update()
    Mob->>Rel: Android AppUpdater downloads APK + verifies SHA-256 -> FileProvider install
```

> **Ordering Invariant:** `deploy-pages` depends on `publish-release`. GitHub Pages only publishes the new `version.json` **after** every binary asset URL referenced inside it is already live on GitHub Releases — eliminating 404 races during rollout.

### 4.2 Canonical `version.json` Manifest Schema

Generated deterministically by `scripts/generate_version_manifest.py` and published both to GitHub Pages (`https://rozetkaaaa.github.io/ScreenQR/version.json`) and as a GitHub Release asset:

```json
{
  "schema_version": 1,
  "app": "ScreenQR",
  "version": "1.1.0",
  "tag": "v1.1.0",
  "repo": "rozetkaaaa/ScreenQR",
  "published_at": "2026-12-09T01:30:00Z",
  "release_page_url": "https://github.com/rozetkaaaa/ScreenQR/releases/tag/v1.1.0",
  "pwa_url": "https://rozetkaaaa.github.io/ScreenQR/",
  "release_notes": "Cross-device OTA auto-update system, GitHub Pages PWA, built-in QR test mode.",
  "assets": {
    "windows_exe":  {"name": "ScreenQR.exe",                "url": "...", "sha256": "...", "size": 0},
    "windows_zip":  {"name": "ScreenQR-windows-x64.zip",    "url": "...", "sha256": "...", "size": 0},
    "macos_zip":    {"name": "ScreenQR-macos-universal.zip","url": "...", "sha256": "...", "size": 0},
    "linux_tar":    {"name": "ScreenQR-linux-x64.tar.gz",   "url": "...", "sha256": "...", "size": 0},
    "android_apk":  {"name": "ScreenQR-android.apk",        "url": "...", "sha256": "...", "size": 0},
    "ios_shortcut": {"name": "ScreenQR-BackTap.shortcut",   "url": "...", "sha256": "...", "size": 0}
  }
}
```

### 4.3 Desktop `AutoUpdater` Contract (`desktop/screenqr/core/updater.py`)

- **Core primitives:** `UpdateVerificationError(RuntimeError)`, `parse_semver(version)`, `is_newer_version(latest, current)` (supports `v`-prefixes, prereleases like `1.2.0-beta.1`, and build metadata `1.1.0+build`), and `compute_file_sha256(path)`.
- **`AutoUpdater.check_for_update(timeout_sec=10.0) -> UpdateInfo`:**
  - Fetches `config.update_manifest_url` (`https://rozetkaaaa.github.io/ScreenQR/version.json`) with stdlib `urllib.request` (`User-Agent: ScreenQR/<version>`).
  - Automatically falls back to `https://api.github.com/repos/{config.update_repo}/releases/latest` (and parses `SHA256SUMS.txt` when attached).
  - Enforces strict HTTPS-only URLs (allowing `http://127.0.0.1` / `http://localhost` exclusively for local unit tests).
  - Maps the host OS to its exact asset key (`windows_exe`, `macos_zip`, `linux_tar`).
- **`AutoUpdater.download_and_verify(info, ...) -> Path`:**
  - Streams download into a `.part` temporary file, hashes incrementally with SHA-256, compares against `info.sha256`, deletes `.part` and raises `UpdateVerificationError` on any mismatch, and atomically renames to the verified staging path on success.
- **`AutoUpdater.apply_update(info, ..., dry_run=False, relaunch=True) -> ActionOutcome`:**
  - Supports `dry_run=True` (returns exact planned actions without touching live binaries).
  - Uses platform-native atomic swap and rollback strategies (detailed in 4.4 below).
- **Background polling (`start_background_loop` / `stop_background_loop`):**
  - Clean daemon thread coordinated via `threading.Event` (15 s initial delay, periodic check every `config.update_check_interval_hours`, zero leaked threads on shutdown).
  - Wired into `ScreenQRApp`, `TrayController` (dynamic `"⬇ Обновить до vX.Y.Z"` item), `SettingsHistoryWindow` (Updates section + live status), and CLI (`--check-update`, `--apply-update`).

### 4.4 Per-Platform Atomic Swap, Rollback & Refresh Matrix

| Platform | Updater Module | Delivery & Integrity | Atomic Apply & Rollback Strategy |
| :--- | :--- | :--- | :--- |
| **Windows Standalone** | `screenqr.core.updater` | `version.json` → `ScreenQR.exe` + SHA-256 | Detached swap script waits for `current_pid` exit → moves current binary to `ScreenQR.exe.bak` → moves new `ScreenQR.exe` into place → runs `--version` smoke check (**auto-restores `.bak` if verification fails**) → relaunches `ScreenQR.exe --tray`. |
| **macOS Standalone** | `screenqr.core.updater` | `version.json` → `ScreenQR-macos-universal.zip` + SHA-256 | Extracts into staging directory → atomically swaps `runtime/` with `.bak` rollback → exits cleanly so `LaunchAgent` (`KeepAlive=true`) automatically respawns the updated app. |
| **Linux Standalone** | `screenqr.core.updater` | `version.json` → `ScreenQR-linux-x64.tar.gz` + SHA-256 | Extracts into staging directory → atomically swaps `runtime/` with `.bak` rollback → exits cleanly so `systemd --user` (`Restart=always`) automatically respawns the updated daemon. |
| **Dev / Source Checkout** | `screenqr.core.updater` | `version.json` / Releases API | Checks clean working tree for safe `git pull --ff-only` or returns manual release page URL without clobbering local edits. |
| **Android (Native)** | `mobile/android/.../core/AppUpdater.kt` | `version.json` (fallback GitHub Releases API) → `ScreenQR-android.apk` + SHA-256 | Downloads verified APK to app cache directory → launches Android package installer via `androidx.core.content.FileProvider` (`ACTION_VIEW`, `application/vnd.android.package-archive`, `REQUEST_INSTALL_PACKAGES` check on API 26+). |
| **iOS (Native + Portal)** | `mobile/ios/ScreenQR/Sources/UpdateChecker.swift` | `version.json` semver check | Displays subtle in-app update banner linking to GitHub Releases & live Pages portal (`https://rozetkaaaa.github.io/ScreenQR/ios/INSTALL_IOS.html` & `ScreenQR-BackTap.shortcut`). |
| **Web PWA** | `mobile/pwa/{sw.js,app.js}` | Service Worker cache `v1.1.0` + **network-first** `version.json` | Calls `registration.update()` on startup and `visibilitychange`, detects waiting SW via `updatefound`, displays a 1-tap dark-glass update toast, sends `{type: 'SKIP_WAITING'}`, and reloads smoothly on `controllerchange`. |

### 4.5 Built-In 10-Second Verification Mode (`--test-qr`)

To make end-to-end verification effortless on any desktop without hunting for external QR codes, `ScreenQRApp.show_test_qr_window()` (triggered via `--test-qr`, Tray «Показать тестовый QR», or Settings → Updates) opens a dark-glass test window displaying two live scannable QR codes — a standard HTTPS URL QR and a dark-mode inverted Wi-Fi QR — alongside inline instructions for `Ctrl+Shift+Q`, `Ctrl+Alt+Q`, and `Ctrl+Shift+A`.

---

## 5. Cross-OS Capture, Hotkey & Persistence Matrix

### 5.1 Desktop Operating Systems

| Subsystem | Windows 10 / 11 | macOS 12+ | Linux (X11) | Linux (Wayland) |
| :--- | :--- | :--- | :--- | :--- |
| **Screen Capture** | Thread-local `mss` primary → `PIL.ImageGrab` fallback | `mss` (CoreGraphics) → `screencapture -x` fallback; pre-checked via `CGPreflightScreenCaptureAccess` | Thread-local `mss` (X11) | Auto-detected via `XDG_SESSION_TYPE` / `WAYLAND_DISPLAY`: `grim` → `spectacle -b -n -o` → `gnome-screenshot -f` → `xdg-desktop-portal` DBus |
| **Global Hotkeys** | Native Win32 `RegisterHotKey` on dedicated message-pump thread (0% idle CPU, layout-independent VK codes, works over fullscreen apps) | `pynput.keyboard.Listener` (requires Accessibility permission) | `pynput.keyboard.Listener` | Compositor keybindings invoking `screenqr --scan-now` / `--snip` (wakes running daemon via local IPC) |
| **Hold-to-Scan Radar** | `HoldToScanStateMachine` polling `GetAsyncKeyState` at `hold_poll_hz` (default 10 Hz) strictly while chord is held | `HoldToScanStateMachine` driven by `pynput` pressed-key set | `HoldToScanStateMachine` driven by `pynput` pressed-key set | Triggered via instant scan / snip IPC or Tray |
| **Clipboard** | `pyperclip` + Win32 / Tk fallback | `pyperclip` (`pbcopy`) | `pyperclip` (`xclip` / `xsel`) | `wl-copy` (`wl-clipboard`) + fallback |
| **Wi-Fi Connect** | `netsh wlan add profile` (temp XML, `shell=False`) + `netsh wlan connect` | `networksetup -setairportnetwork` | `nmcli dev wifi connect` | `nmcli dev wifi connect` |
| **Reboot Persistence** | `HKCU\Software\Microsoft\CurrentVersion\Run` (`ScreenQR`) + Scheduled Task XML (`ScreenQR-Watchdog`, `LogonTrigger`, `<RestartOnFailure>PT1M x 999</RestartOnFailure>`, `LeastPrivilege`) | `~/Library/LaunchAgents/com.screenqr.agent.plist` (`RunAtLoad=true`, `KeepAlive=true`, `ThrottleInterval=5`) | `~/.config/systemd/user/screenqr.service` (`Restart=always`, `RestartSec=2`) + `~/.config/autostart/screenqr.desktop` | Same `systemd --user` + XDG autostart |
| **Installer Artifacts** | `installers/windows/{install.ps1,Install-ScreenQR.bat,uninstall.ps1,build_exe.py}` | `installers/macos/{install.sh,uninstall.sh,com.screenqr.agent.plist.tpl}` | `installers/linux/{install.sh,uninstall.sh,screenqr.service.tpl,screenqr.desktop.tpl}` | Same Linux installer with Wayland auto-detect |

### 5.2 Mobile Operating Systems

| Platform | Implementation | Trigger & Capture Mechanism | Reboot Persistence |
| :--- | :--- | :--- | :--- |
| **Android 7–15** | `mobile/android/` (Kotlin, Material 3, ZXing 3.5.3, `AppUpdater.kt`) | **Android 11+ (API 30+):** `ScreenQRAccessibilityService` calls `takeScreenshot(Display.DEFAULT_DISPLAY)` directly without MediaProjection popups, triggered by `ScreenQRTileService` (Quick Settings Tile) or **Volume Up + Volume Down** chord. **Android 7–10:** Share Sheet (`ShareReceiverActivity`) or MediaProjection fallback. | System Server auto-restarts enabled `AccessibilityService`; `BootReceiver` handles `ACTION_BOOT_COMPLETED` and `MY_PACKAGE_REPLACED`. |
| **iOS / iPadOS 16–18** | `mobile/ios/ScreenQR/` (SwiftUI, Apple Vision, AppIntents, Share Extension, `UpdateChecker.swift`) + `mobile/ios/shortcut/` | **Apple Vision:** 5-stage `VNDetectBarcodesRequest` (`[.qr, .microQR]`) with CoreImage invert/contrast/2x2 tile rescue. **Zero-App-Store Shortcut (`ScreenQR-BackTap.shortcut`):** Take Screenshot → Detect QR → Choose/Copy/Open → Delete Screenshot, bound to **Back Tap**, **Action Button**, or **iOS 18 Control Center**. | Native OS trigger bindings (Back Tap, Action Button, Control Center, Share Extension) persist across all reboots natively. |
| **Offline PWA** | `mobile/pwa/` (HTML/CSS/ES6 + vendored `jsqr.js` + `sw.js` + `manifest.json`), hosted at `https://rozetkaaaa.github.io/ScreenQR/` | Native `window.BarcodeDetector` primary + multi-pass `jsQR` (normal, inverted, 2x center crop, 2x2 tiles, multi-QR masking). Supports Android Web Share Target (`POST /share-target`), clipboard paste, `getDisplayMedia`, file picker, and camera. | Cache-first Service Worker (`sw.js`, network-first `version.json`) enables 100% offline execution after first load with seamless OTA refresh. |

---

## 6. Single-Instance Guard, IPC & LAN Companion Server

### 6.1 Single-Instance Guard (`desktop/screenqr/core/instance.py`)

Running both `HKCU\...\Run` and the Task Scheduler watchdog (or triggering `screenqr --scan-now` from a desktop shortcut / Wayland hotkey) must never spawn duplicate daemons:

- **Process Lock:** Win32 named mutex (`CreateMutexW`) on Windows; exclusive `fcntl.flock` lockfile in config dir on POSIX.
- **Authenticated Localhost IPC (`127.0.0.1:18741`):** The primary instance starts a loopback-only TCP listener guarded by a per-user random secret token stored in the user config directory. A secondary invocation (`--scan-now`, `--snip`, or `--tray`) detects the active lock, authenticates with the token, dispatches the appropriate IPC command (`SCAN` / `SNIP` / `SETTINGS`), and exits immediately in <20 ms.

### 6.2 LAN Companion Server (`desktop/screenqr/companion/server.py`) & Global PWA Pairing

- Serves `mobile/pwa/` on `0.0.0.0:18742` using Python's stdlib `ThreadingHTTPServer` (started on demand from Tray / Settings → Mobile tab or `--serve-mobile`).
- Settings → Mobile tab offers **both** the global HTTPS PWA QR (`https://rozetkaaaa.github.io/ScreenQR/` — works over 4G/5G without PC LAN) and the local LAN pairing QR (`http://<LAN-IP>:18742` — enables 1-tap `POST /api/push-to-desktop` to desktop clipboard, capped at 64 KB).
- Emits explicit MIME types (`.js`, `.css`, `.json`, `.webmanifest`, `.svg`, `.shortcut`) and `Service-Worker-Allowed: /`.
- Enforces strict path traversal protection (`target.resolve().relative_to(pwa_root)`).
- Resolves `mobile/pwa` seamlessly across source checkouts, `SCREENQR_PWA_DIR` env overrides, and PyInstaller bundles (`sys._MEIPASS/mobile/pwa`).

---

## 7. Security & Privacy Model

| Threat / Concern | Architectural Mitigation |
| :--- | :--- |
| **Screenshot Exfiltration** | Zero network calls during capture, decode, or payload parsing. Frames exist solely as transient NumPy arrays in RAM and are garbage-collected immediately after scanning. |
| **OTA Tampering / MITM** | `AutoUpdater` and Android `AppUpdater` enforce `https://` URLs (loopback permitted only for local automated tests), stream downloads to `.part`, strictly verify SHA-256 hashes before swap/install (`UpdateVerificationError` deletes tampered artifacts immediately), and automatically roll back via `.bak` if post-swap `--version` verification fails. |
| **Malicious / Phishing QR Payloads** | `assess_url_risk()` inspects every URL before action: blocks dangerous schemes (`javascript:`, `vbscript:`, `data:`, `file://`, `ms-msdt:`, `shell:`, `cmd:`) and auto-open for executable extensions (`.exe`, `.msi`, `.apk`, `.bat`, `.ps1`, `.dmg`, etc.); flags Punycode (`xn--`), raw IP hosts, HTTP auth/bank keywords, and URL shorteners with explicit RU/EN warnings. |
| **2FA / TOTP Secret Leakage** | `otpauth://` payloads set `is_sensitive=True`: UI masks the secret parameter by default, and `HistoryStore` refuses to persist sensitive payloads to SQLite unless `save_sensitive_history=True` is explicitly enabled. |
| **Command / Shell Injection (Wi-Fi & Autostart)** | All OS subprocess invocations (`netsh`, `networksetup`, `nmcli`, `schtasks`, `launchctl`, `systemctl`) pass argument arrays (`shell=False`) and sanitize control characters / XML entities. |
| **Database Corruption on Power Loss** | `HistoryStore` uses SQLite in `WAL` journal mode; `config.py` writes JSON atomically via temp file + `os.replace()`. |
| **Portability / Path Leakage** | Zero hardcoded machine/user paths anywhere in source, installers, templates, workflows, or tests. Paths resolve dynamically via `Path.home()`, `SCREENQR_CONFIG_DIR`, `SCREENQR_PWA_DIR`, `%LOCALAPPDATA%`, and `XDG_CONFIG_HOME`. |

---

## 8. Repository Layout & Automated CI/CD Release Pipeline

```text
ScreenQR/
├── desktop/
│   ├── pyproject.toml                  # Python package & entry point (`screenqr`, v1.1.0)
│   └── screenqr/
│       ├── __init__.py                 # Single source of truth: __version__, __default_repo__, URLs
│       ├── contracts.py                # Immutable domain contracts (incl. UpdateInfo, AppConfig)
│       ├── __main__.py                 # CLI parser (--tray, --test-qr, --check-update, --apply-update, ...)
│       ├── app.py                      # ScreenQRApp orchestrator (AutoUpdater loop + Test QR window)
│       ├── core/                       # preprocess, decoder, payload, actions, updater, config, i18n, history, instance
│       ├── platform/                   # dpi, capture, hotkeys, autostart
│       ├── ui/                         # overlay, hud, snip, tray, settings_ui
│       └── companion/                  # server.py (LAN CompanionServer)
├── mobile/
│   ├── pwa/                            # Offline PWA (index.html, styles.css, app.js, sw.js, manifest.json, vendor/jsqr.js)
│   ├── android/                        # Native Kotlin Android Studio / Gradle project (API 24–35 + core/AppUpdater.kt)
│   └── ios/
│       ├── ScreenQR/                   # Native SwiftUI + Vision + AppIntents + ShareExtension + UpdateChecker.swift
│       └── shortcut/                   # generate_shortcut.py, ScreenQR-BackTap.shortcut, INSTALL_IOS.html
├── installers/
│   ├── windows/                        # install.ps1, Install-ScreenQR.bat, uninstall.ps1, build_exe.py, entry_point.py
│   ├── macos/                          # install.sh, uninstall.sh, com.screenqr.agent.plist.tpl
│   └── linux/                          # install.sh, uninstall.sh, screenqr.service.tpl, screenqr.desktop.tpl
├── scripts/
│   └── generate_version_manifest.py    # Deterministic SHA-256 + version.json & SHA256SUMS.txt generator
├── tests/                              # pytest suites (decoder, payload/actions, state, capture, runtime, updater, integration)
├── .github/workflows/release-all.yml   # Push-to-main / tag v* multi-OS CI/CD + GitHub Release + GitHub Pages OTA CDN
├── README.md                           # User guide (Russian + English quick-ref, 10s quick test, OTA guide)
└── ARCHITECTURE.md                     # Technical architecture & engineering specification
```

### CI/CD Release & OTA Workflow (`.github/workflows/release-all.yml`)

Triggered automatically on **`push` to `main`**, **`push` of `v*` tags**, or manual **`workflow_dispatch`**:
1. **`test-desktop`**: Runs `pytest -v`, `screenqr --version`, and `screenqr --self-test` on `ubuntu-latest`, `macos-latest`, and `windows-latest`.
2. **`build-windows`**: Builds windowed standalone `dist/ScreenQR.exe` via `build_exe.py`, runs `--version` + `--self-test` + `install.ps1 -DryRun -NoStart`, packages `ScreenQR-windows-x64.zip`.
3. **`build-macos`**: Builds macOS bundle, packages `ScreenQR-macos-universal.zip` and `ScreenQR-macos.dmg` with LaunchAgent installer.
4. **`build-linux`**: Builds Linux bundle, packages `ScreenQR-linux-x64.tar.gz` and `ScreenQR-linux-x64.AppImage`.
5. **`build-android`**: Runs Gradle `testDebugUnitTest assembleDebug` on JDK 17 and stages the canonical `ScreenQR-android.apk`.
6. **`publish-release`**: Resolves `v<__version__>` from `desktop/screenqr/__init__.py` (or git tag on `v*` pushes), downloads all built artifacts, stages `mobile/ios/shortcut/ScreenQR-BackTap.shortcut`, runs `python scripts/generate_version_manifest.py` to produce `version.json` and `SHA256SUMS.txt`, uploads `version.json` as an artifact for GitHub Pages, and publishes/updates the GitHub Release via `softprops/action-gh-release@v2` (`make_latest: true`).
7. **`deploy-pages`**: Runs after `publish-release` succeeds (ensuring every download URL inside `version.json` is already live), validates PWA JS/manifest syntax, bundles `mobile/pwa/*` + `version.json` at the site root (`https://rozetkaaaa.github.io/ScreenQR/`) and `mobile/ios/shortcut/{INSTALL_IOS.html,ScreenQR-BackTap.shortcut}` under `ios/` (`https://rozetkaaaa.github.io/ScreenQR/ios/`), and deploys to GitHub Pages.
