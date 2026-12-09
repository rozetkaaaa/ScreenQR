# ScreenQR Architecture & Engineering Specification (v1.2.0)

This document describes the end-to-end architecture, **Quiet Glass Design System** ([`DESIGN_SYSTEM.md`](DESIGN_SYSTEM.md) · [`design/tokens.json`](design/tokens.json)), **Low-RAM / Zero-CPU Idle Runtime**, latency-optimized lazy-`cv2` QR decoding pipeline, **Always-On Self-Healing Cross-OS Persistence**, **Cross-Device OTA Auto-Update System**, coordinate-space invariants, and security/privacy model of **ScreenQR v1.2.0**.

**Canonical Public Endpoints & Specs:**
- **GitHub Repository:** `https://github.com/rozetkaaaa/ScreenQR`
- **Live Offline PWA (GitHub Pages):** `https://rozetkaaaa.github.io/ScreenQR/`
- **Canonical OTA Manifest (GitHub Pages CDN):** `https://rozetkaaaa.github.io/ScreenQR/version.json`
- **Fallback Release API:** `https://api.github.com/repos/rozetkaaaa/ScreenQR/releases/latest`
- **iOS Install Guide & Shortcut Portal:** `https://rozetkaaaa.github.io/ScreenQR/ios/INSTALL_IOS.html`
- **Design System Spec & Tokens:** `DESIGN_SYSTEM.md`, `design/tokens.json`

---

## 1. System Overview

ScreenQR is organized into cleanly separated layers sharing strict domain contracts (`desktop/screenqr/contracts.py`), unified Quiet Glass design tokens (`design/tokens.json`), and zero machine-specific paths:

```mermaid
flowchart TB
    subgraph Triggers["Global Triggers & Entrypoints"]
        HK["HotkeyManager<br/>Win32 RegisterHotKey / pynput<br/>Instant | Hold-to-Scan | Snip"]
        TRAY["TrayController<br/>Obsidian Quiet Glass Icon + Test QR + Update Notice"]
        CLI["CLI & SingleInstanceGuard<br/>--tray | --ensure-running | Mutex/flock + :18741 IPC"]
    end

    subgraph Platform["Cross-OS Platform Adapters"]
        DPI["platform/dpi.py<br/>Per-Monitor DPI V2, Work Areas, Cursor"]
        CAP["platform/capture.py<br/>mss / ImageGrab / screencapture / Wayland"]
        AUTO["platform/autostart.py<br/>HKCU + 5m Watchdog XML | LaunchAgent BG | systemd 96M"]
    end

    subgraph Core["Deterministic Low-RAM Core Engine"]
        MEM["core/memory.py<br/>RSS Probe + EmptyWorkingSet/malloc_trim + BELOW_NORMAL"]
        DEC["core/decoder.py + preprocess.py<br/>Stage 1 zxing-cpp (0 cv2) + Lazy cv2 Stage 2/3"]
        PAY["core/payload.py<br/>13 PayloadKinds + Security Shield"]
        ACT["core/actions.py<br/>Clipboard, Safe URL, Wi-Fi, PCM Chime"]
        UPD["core/updater.py<br/>AutoUpdater + SHA-256 + Atomic Swap/Rollback"]
        STATE["core/{config,history,i18n}.py<br/>Atomic JSON, SQLite WAL, RU/EN"]
    end

    subgraph UI["Quiet Glass Native-Chrome Desktop UI"]
        THM["ui/theme.py<br/>design/tokens.json + Win32 DWM Dark/Round + PillButton"]
        LASER["ui/overlay.py<br/>Click-Through 2px LaserOverlay + Radar"]
        HUD["ui/hud.py<br/>368px Spotlight ActionHUD + 300px EmptyToast"]
        SNIP["ui/snip.py<br/>Frozen-Screen RegionSnipOverlay"]
        SET["ui/settings_ui.py<br/>Settings, History, Updates, Phone & DPI-Safe Test QR"]
    end

    subgraph Mobile["Mobile & Companion Ecosystem (Quiet Glass v1.2.0)"]
        SRV["companion/server.py<br/>LAN HTTP :18742 + /api/push-to-desktop"]
        PWA["mobile/pwa/<br/>Offline SW v1.2.0 + Dark/Light + BarcodeDetector + jsQR"]
        AND["mobile/android/<br/>Kotlin M3 (v1.2.0/vc3) + AccessibilityService + AppUpdater"]
        IOS["mobile/ios/<br/>SwiftUI HIG (v1.2.0/b3) + Vision + UpdateChecker + BackTap"]
    end

    subgraph OTA["GitHub CI/CD & Public CDN"]
        GHA["GitHub Actions / Publisher<br/>release-all.workflow.yml + generate_version_manifest.py"]
        GHR["GitHub Releases<br/>Binaries + APK + SHA256SUMS.txt + version.json"]
        GHP["GitHub Pages CDN<br/>PWA + version.json + ios/ Portal"]
    end

    Triggers --> CAP
    Triggers --> MEM
    DPI --> CAP
    CAP -->|"CaptureFrame (RGB, origin_x/y)"| DEC
    DEC -->|"QRDetection[] (virtual screen coords)"| PAY
    DEC -->|"post-scan GC + trim"| MEM
    PAY -->|"ParsedPayload + RiskLevel"| HUD
    DEC --> LASER
    THM --> HUD
    THM --> SET
    THM --> LASER
    THM --> SNIP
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

## 2. Quiet Glass Design System & Native OS Chrome (v1.2.0)

Every desktop, web, and mobile surface implements the shared **Quiet Glass** specification defined in [`DESIGN_SYSTEM.md`](DESIGN_SYSTEM.md) and [`design/tokens.json`](design/tokens.json):

### 2.1 Monochrome-First Token Architecture
- **Dark Surface Hierarchy (Default):** `bg_canvas=#0C0D10`, `bg_surface=#13151A`, `bg_elevated=#1A1D24`, `bg_hover=#22262F`, `border_subtle=#242832`, `text_primary=#F3F4F6`, `text_secondary=#9CA3AF`, `text_muted=#6B7280`.
- **Light Surface Hierarchy:** `bg_canvas=#F7F8FA`, `bg_surface=#FFFFFF`, `bg_elevated=#F1F3F6`, `bg_hover=#E8EBF0`, `border_subtle=#E4E7EC`, `text_primary=#111318`, `text_secondary=#4B5563`, `text_muted=#7C8594`.
- **Inverted Monochrome Primary CTA:** `#F3F4F6` fill / `#0C0D10` ink in Dark mode; `#111318` fill / `#FFFFFF` ink in Light mode — zero screaming neon buttons.
- **Micro-Dose Semantic Accents:** `#34D399` emerald is restricted strictly to `2px` laser corner ticks on screen, the `6px` "Copied" status dot, and the single indicator dot on the obsidian app/tray icon; `#FBBF24` amber and `#F87171` crimson are restricted strictly to Security Shield banners.

### 2.2 Desktop Theme Toolkit (`desktop/screenqr/ui/theme.py`)
- **`apply_native_window_chrome(window, theme, rounded=True, border=True, caption_color=None)`:** Calls Win32 `DwmSetWindowAttribute` on Windows 10/11 for `DWMWA_USE_IMMERSIVE_DARK_MODE (20)` (with fallback `19`), `DWMWA_WINDOW_CORNER_PREFERENCE (33) = DWMWCP_ROUND (2)`, `DWMWA_BORDER_COLOR (34)` (`border_subtle`), and `DWMWA_CAPTION_COLOR (35)` (`bg_canvas`). Guarantees **zero white titlebars** across `ActionHUD`, `EmptyToast`, `SettingsHistoryWindow`, and `TestQRWindow`, while degrading safely to a no-op returning `False` on non-Windows or headless Tk.
- **Typography (`ui_font`):** Resolves `Segoe UI Variable Text` → `Segoe UI` on Windows, `SF Pro Text` on macOS, and `Inter` / `Ubuntu` on Linux.
- **Minimalist Canvas Widgets:** `PillButton` (rounded CTA/ghost/subtle/danger button with hover transitions and muted right-aligned keycap hints `↵`, `C`, `R`, `H`, `Esc`), `SegmentedTabs` (Linear-style tab switcher), and `MinimalToggle` (smooth pill switch).
- **DPI-Safe Zero-Clipping Layout:** `ActionHUD` (`368px` Spotlight card, max 3 visual zones, domain displayed once without repetition), `EmptyToast` (`300px` auto-fading pill), `SettingsHistoryWindow` (`>=640x560`), and `TestQRWindow` (`>=620x430`) compute geometry dynamically via `update_idletasks()` and explicit wraplengths so RU/EN copy never clips across `100%–200%` display scaling.

### 2.3 Cross-Platform Visual Parity
- **Offline PWA (`mobile/pwa/`):** Single-screen glass deck following `prefers-color-scheme` with manual Dark/Light switcher, SW cache `v1.2.0`, monochrome CTA, and zero domain repetition.
- **Android Native (`mobile/android/`, `v1.2.0`, `versionCode=3`):** Material 3 dark & light color resources aligned with `design/tokens.json`, `1dp` hairline outlined cards, pill CTA Bottom Sheet.
- **iOS Native & Portal (`mobile/ios/`, `v1.2.0`, `build 3`):** Apple HIG adaptive `ultraThinMaterial`, SF Symbols, and redesigned adaptive Dark/Light `INSTALL_IOS.html`.
- **App & Tray Icons (`ui/tray.py`, `installers/windows/build_exe.py`):** Matching obsidian rounded tile (`#13151A`), subtle `#2D3340` rim, crisp white `#F3F4F6` QR finder squares, muted `#9CA3AF` structural modules, and a single `#34D399` emerald indicator dot.

---

## 3. Low-RAM & Zero-CPU Idle Architecture (v1.2.0)

ScreenQR is engineered to remain resident 24/7 with minimal memory footprint and **0% idle CPU**:

### 3.1 Lazy OpenCV (`cv2`) Loading (`desktop/screenqr/core/decoder.py`)
- **Hard Invariant:** `cv2` is **never** imported at module import time or during the Stage 1 (`zxing-cpp`) fast path. After launching `ScreenQRApp` and decoding standard/inverted 1080p QR codes, `"cv2" not in sys.modules` holds true.
- **Impact:** Saves **~40–60 MB** of resident RAM and eliminates OpenCV DLL initialization from cold startup.
- **Rescue Path:** When Stage 1 returns 0 detections or `deep=True` is requested (e.g., Region Snip or severely blurred/warped codes), Stage 2/3 helpers import `cv2` lazily on demand.

### 3.2 Working-Set Trimming & Priority Control (`desktop/screenqr/core/memory.py`)
Pure-stdlib cross-OS runtime helpers:
- **`get_process_rss_mb() -> float`:** Reads live `WorkingSetSize` via Win32 `psapi.GetProcessMemoryInfo` / `kernel32.K32GetProcessMemoryInfo`, Linux `/proc/self/statm` resident pages, or POSIX `resource.getrusage`.
- **`trim_working_set(*, run_gc: bool = True) -> dict[str, float]`:** Runs `gc.collect()` followed by Win32 `EmptyWorkingSet` (with `SetProcessWorkingSetSizeEx(-1, -1, -1)` fallback) or Linux `libc.malloc_trim(0)`, returning `{"before_mb", "after_mb", "reclaimed_mb"}`. Invoked automatically after tray startup and after scan completion / HUD dismissal so transient RGB capture buffers never linger in RAM.
- **`set_process_priority(level: Literal["idle", "normal", "high"] = "idle") -> bool`:** Sets `BELOW_NORMAL_PRIORITY_CLASS` (`0x4000`) on Windows (`os.nice(+5)` best-effort on POSIX) while idle in the system tray, and temporarily raises priority during active screen scans (`HIGH_PRIORITY_CLASS` / `NORMAL_PRIORITY_CLASS`) before returning to `"idle"`.

### 3.3 Zero-CPU Idle Hotkey Loop & Trimmed Standalone Bundle
- On Windows, global hotkeys run on a blocking Win32 `GetMessageW` / `RegisterHotKey` loop consuming **0% CPU** until pressed.
- Heavy UI and QR-generation dependencies are imported lazily when Settings, Test QR, or Companion Server windows are opened.
- `installers/windows/build_exe.py` bundles all `screenqr` submodules (`--collect-submodules screenqr`, explicitly including `screenqr.ui.theme`, `screenqr.core.memory`, `screenqr.core.updater`) and excludes unused scientific, GUI, and stdlib/test modules (`pytest`, `unittest`, `pydoc`, `doctest`, `lib2to3`, `test`, `tkinter.test`, `PIL.ImageQt`, `matplotlib`, `scipy`, `pandas`, `IPython`, `jupyter`, `notebook`, `PyQt*`, `PySide*`, `wx`) to minimize executable size and startup latency.

---

## 4. Multi-Stage QR Decoding Latency Pipeline

To guarantee **<50 ms median latency on 1080p** with zero idle OpenCV memory overhead while still rescuing adversarial cases (48 px QR codes on 4K displays, dark-mode inverted QRs, 15°/45°/90° rotations, Gaussian blur, low contrast, and multi-QR screens), `screenqr.core.decoder.QRDecoder` executes an early-exit 3-stage cascade:

```mermaid
flowchart LR
    IN["CaptureFrame<br/>H x W x 3 RGB uint8<br/>(origin_x, origin_y)"] --> S1

    S1["Stage 1: zxing_fast (0 cv2)<br/>zxingcpp.read_barcodes<br/>QRCode | MicroQR | RMQR<br/>rotate + downscale + invert<br/>(~10-25 ms @ 1080p)"]
    S1 -->|"Found & !deep"| MAP
    S1 -->|"Empty or deep=True<br/>(lazy import cv2)"| S2

    S2["Stage 2: Contrast & Fallback<br/>1. Grayscale + CLAHE + Unsharp Mask<br/>2. zxing_inverted / GlobalHistogram<br/>3. cv2.QRCodeDetectorAruco<br/>4. cv2.QRCodeDetector (std & inverted)"]
    S2 -->|"Found & !deep"| MAP
    S2 -->|"Empty or deep=True"| S3

    S3["Stage 3: Spatial Rescue<br/>1. cursor_roi: 640x640 around cursor @ 2x<br/>2. tiled_4k: 2x2 tiles (15% overlap) @ 2x<br/>3. region_upscale: 2x/3x for small snips"]
    S3 --> MAP

    MAP["Coordinate Transform & Dedup<br/>virtual_x = origin_x + offset_x + x / scale<br/>Dedup by (raw_text, IoU > 0.45)<br/>Sort by distance_to_cursor ASC"]
    MAP --> OUT["tuple[list[QRDetection], decode_ms]<br/>+ post-scan trim_working_set()"]
```

### Latency Budget & Stage Responsibilities

| Stage | `decoder_stage` Tags | When Executed | Target Cost (1080p) | Solves |
| :--- | :--- | :--- | :---: | :--- |
| **Capture** | `mss` (thread-local handle) | Always first | 8–20 ms | Full virtual desktop RGB buffer |
| **Stage 1** | `zxing_fast` | Always (pure `zxing-cpp`, **no `cv2`**) | 10–25 ms | Standard, dark-mode inverted, rotated, multi-QR, UTF-8/Cyrillic |
| **Stage 2** | `zxing_inverted`, `opencv_aruco`, `opencv_std` | Only if Stage 1 empty or `deep=True` (lazy `cv2`) | +15–45 ms | Low-contrast, Gaussian blur, perspective warp, noisy anti-aliasing |
| **Stage 3** | `cursor_roi`, `tiled_4k`, `region_upscale` | Only if Stage 2 empty or `deep=True` | +25–90 ms | Tiny 48 px QR on 3840×2160 4K displays, dense UI corners |

---

## 5. Zero-Drift Virtual Coordinate Space & DPI Law

Multi-monitor desktops frequently have negative coordinates (e.g., a left secondary monitor at `x = -1920, y = 0`) and mixed DPI scaling (`100%` + `150%` / `200%`). ScreenQR enforces a strict **single coordinate space invariant**:

1. **DPI Awareness First:** `screenqr.platform.dpi.enable_dpi_awareness()` runs at startup before creating any Tk window, invoking `SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)` (`-4`) on Windows with graceful fallback to `SetProcessDpiAwareness(2)` / `SetProcessDPIAware()`.
2. **Virtual Origin Propagation:** Every `CaptureFrame` carries exact `origin_x` and `origin_y` (matching `mss.monitors[0]["left"]` / `["top"]`, or the selected crop origin for `capture_region`).
3. **Invariant Coordinates on Every Detection:** Every `QRDetection.bbox` and `QRDetection.polygon` is mapped into virtual screen coordinates:
   $$\text{screen\_x} = \text{frame.origin\_x} + \text{tile\_offset\_x} + \frac{\text{local\_x}}{\text{upscale\_factor}}$$
4. **Click-Through Laser Overlay:** `LaserOverlay` positions borderless transparent windows directly at each detection's virtual-screen `BoundingBox` with crisp `2px` `#34D399` corner ticks. On Windows, it applies `WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE` with `-transparentcolor #010101` so clicks pass straight through and focus never leaves the user's active app.
5. **Work-Area Clamped HUD:** `ActionHUD` resolves the active monitor via `get_monitor_for_point(anchor)` and clamps the `368px` Quiet Glass card inside `MonitorInfo.effective_work_area()` (`GetMonitorInfoW` `rcWork`), preventing off-screen overflow or clipping behind the taskbar/Dock.

---

## 6. Cross-Device Auto-Update Architecture (OTA v1.2.0)

ScreenQR ships an end-to-end **Zero-Touch OTA Update Pipeline** so pushing a release to `main` or tagging `v*` automatically builds, hashes, publishes, and rolls out verified updates to Windows, macOS, Linux, Android, iOS, and Web PWA devices.

### 6.1 End-to-End Release & OTA Distribution Flow

```mermaid
sequenceDiagram
    participant Dev as Developer (git push main / tag v* / publish_release.ps1)
    participant CI as GitHub Actions (release-all.workflow.yml)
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

### 6.2 Canonical `version.json` Manifest Schema

Generated deterministically by `scripts/generate_version_manifest.py` and published both to GitHub Pages (`https://rozetkaaaa.github.io/ScreenQR/version.json`) and as a GitHub Release asset:

```json
{
  "schema_version": 1,
  "app": "ScreenQR",
  "version": "1.2.0",
  "tag": "v1.2.0",
  "repo": "rozetkaaaa/ScreenQR",
  "published_at": "2026-12-09T02:00:00Z",
  "release_page_url": "https://github.com/rozetkaaaa/ScreenQR/releases/tag/v1.2.0",
  "pwa_url": "https://rozetkaaaa.github.io/ScreenQR/",
  "release_notes": "Quiet Glass cross-OS design system, low-RAM lazy-cv2 runtime, always-on 5m watchdog persistence, and OTA auto-updates.",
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

### 6.3 Desktop `AutoUpdater` Contract (`desktop/screenqr/core/updater.py`)

- **Core primitives:** `UpdateVerificationError(RuntimeError)`, `parse_semver(version)`, `is_newer_version(latest, current)` (supports `v`-prefixes, prereleases like `1.3.0-beta.1`, and build metadata `1.2.0+build`), and `compute_file_sha256(path)`.
- **`AutoUpdater.check_for_update(timeout_sec=10.0) -> UpdateInfo`:**
  - Fetches `config.update_manifest_url` (`https://rozetkaaaa.github.io/ScreenQR/version.json`) via stdlib `urllib.request` (`User-Agent: ScreenQR/<version>`).
  - Automatically falls back to `https://api.github.com/repos/{config.update_repo}/releases/latest` (and parses `SHA256SUMS.txt` when attached).
  - Enforces strict HTTPS-only URLs (allowing `http://127.0.0.1` / `http://localhost` exclusively for local unit tests).
  - Maps the host OS to its exact asset key (`windows_exe`, `macos_zip`, `linux_tar`).
- **`AutoUpdater.download_and_verify(info, ...) -> Path`:**
  - Streams download into a `.part` temporary file, hashes incrementally with SHA-256, compares against `info.sha256`, deletes `.part` and raises `UpdateVerificationError` on any mismatch, and atomically renames to the verified staging path on success.
- **`AutoUpdater.apply_update(info, ..., dry_run=False, relaunch=True) -> ActionOutcome`:**
  - Supports `dry_run=True` (returns exact planned actions without touching live binaries) and platform-native atomic swap + `.bak` rollback.
- **Background polling (`start_background_loop` / `stop_background_loop`):**
  - Clean daemon thread coordinated via `threading.Event` (15 s initial delay, periodic check every `config.update_check_interval_hours`, zero leaked threads on shutdown).

### 6.4 Per-Platform Atomic Swap, Rollback & Refresh Matrix

| Platform | Updater Module | Delivery & Integrity | Atomic Apply & Rollback Strategy |
| :--- | :--- | :--- | :--- |
| **Windows Standalone** | `screenqr.core.updater` | `version.json` → `ScreenQR.exe` + SHA-256 | Detached swap script waits for `current_pid` exit → moves current binary to `ScreenQR.exe.bak` → moves new `ScreenQR.exe` into place → runs `--version` smoke check (**auto-restores `.bak` if verification fails**) → relaunches `ScreenQR.exe --tray`. |
| **macOS Standalone** | `screenqr.core.updater` | `version.json` → `ScreenQR-macos-universal.zip` + SHA-256 | Extracts into staging directory → atomically swaps `runtime/` with `.bak` rollback → exits cleanly so `LaunchAgent` (`KeepAlive=true`, `ProcessType=Background`) automatically respawns the updated app. |
| **Linux Standalone** | `screenqr.core.updater` | `version.json` → `ScreenQR-linux-x64.tar.gz` + SHA-256 | Extracts into staging directory → atomically swaps `runtime/` with `.bak` rollback → exits cleanly so `systemd --user` (`Restart=always`, `MemoryHigh=96M`) automatically respawns the updated daemon. |
| **Dev / Source Checkout** | `screenqr.core.updater` | `version.json` / Releases API | Checks clean working tree for safe `git pull --ff-only` or returns manual release page URL without clobbering local edits. |
| **Android (Native)** | `mobile/android/.../core/AppUpdater.kt` | `version.json` (fallback GitHub Releases API) → `ScreenQR-android.apk` + SHA-256 | Downloads verified APK to app cache directory → launches Android package installer via `androidx.core.content.FileProvider` (`ACTION_VIEW`, `application/vnd.android.package-archive`, `REQUEST_INSTALL_PACKAGES` check on API 26+). |
| **iOS (Native + Portal)** | `mobile/ios/ScreenQR/Sources/UpdateChecker.swift` | `version.json` semver check | Displays subtle in-app update banner linking to GitHub Releases & live Pages portal (`https://rozetkaaaa.github.io/ScreenQR/ios/INSTALL_IOS.html` & `ScreenQR-BackTap.shortcut`). |
| **Web PWA** | `mobile/pwa/{sw.js,app.js}` | Service Worker cache `v1.2.0` + **network-first** `version.json` | Calls `registration.update()` on startup and `visibilitychange`, detects waiting SW via `updatefound`, displays a 1-tap Quiet Glass update toast, sends `{type: 'SKIP_WAITING'}`, and reloads smoothly on `controllerchange`. |

### 6.5 Built-In 10-Second Verification Mode (`--test-qr`)

`ScreenQRApp.show_test_qr_window()` (triggered via `--test-qr`, Tray «Показать тестовый QR», or Settings → Updates) opens a DPI-safe, native dark-chrome Quiet Glass test window (`>=620x430`, zero clipped text) displaying two live scannable QR codes — a standard HTTPS URL QR and a dark-mode inverted Wi-Fi QR — alongside inline instructions for `Ctrl+Shift+Q`, `Ctrl+Alt+Q`, and `Ctrl+Shift+A`.

---

## 7. Cross-OS Capture, Hotkey & Always-On Persistence Matrix

### 7.1 Desktop Operating Systems

| Subsystem | Windows 10 / 11 | macOS 12+ | Linux (X11) | Linux (Wayland) |
| :--- | :--- | :--- | :--- | :--- |
| **Screen Capture** | Thread-local `mss` primary → `PIL.ImageGrab` fallback | `mss` (CoreGraphics) → `screencapture -x` fallback; pre-checked via `CGPreflightScreenCaptureAccess` | Thread-local `mss` (X11) | Auto-detected via `XDG_SESSION_TYPE` / `WAYLAND_DISPLAY`: `grim` → `spectacle -b -n -o` → `gnome-screenshot -f` → `xdg-desktop-portal` DBus |
| **Global Hotkeys** | Native Win32 `RegisterHotKey` on dedicated message-pump thread (0% idle CPU, layout-independent VK codes, works over fullscreen apps) | `pynput.keyboard.Listener` (requires Accessibility permission) | `pynput.keyboard.Listener` | Compositor keybindings invoking `screenqr --scan-now` / `--snip` (wakes running daemon via local IPC) |
| **Hold-to-Scan Radar** | `HoldToScanStateMachine` polling `GetAsyncKeyState` at `hold_poll_hz` (default 10 Hz) strictly while chord is held | `HoldToScanStateMachine` driven by `pynput` pressed-key set | `HoldToScanStateMachine` driven by `pynput` pressed-key set | Triggered via instant scan / snip IPC or Tray |
| **Idle Memory & Priority** | Lazy `cv2` + `EmptyWorkingSet` + `BELOW_NORMAL_PRIORITY_CLASS` | Lazy `cv2` + `gc.collect()` + `ProcessType=Background` | Lazy `cv2` + `libc.malloc_trim(0)` + `MemoryHigh=96M` | Lazy `cv2` + `libc.malloc_trim(0)` + `MemoryHigh=96M` |
| **Clipboard** | `pyperclip` + Win32 / Tk fallback | `pyperclip` (`pbcopy`) | `pyperclip` (`xclip` / `xsel`) | `wl-copy` (`wl-clipboard`) + fallback |
| **Wi-Fi Connect** | `netsh wlan add profile` (temp XML, `shell=False`) + `netsh wlan connect` | `networksetup -setairportnetwork` | `nmcli dev wifi connect` | `nmcli dev wifi connect` |
| **Always-On Persistence** | `HKCU\Software\Microsoft\CurrentVersion\Run` (`ScreenQR`) + Scheduled Task XML (`ScreenQR-Watchdog`: `LogonTrigger` (`Delay=PT5S`) + repeating **`PT5M` 5-minute watchdog** executing `--ensure-running`, `MultipleInstancesPolicy=IgnoreNew`, `Priority=7`, battery-safe, `ExecutionTimeLimit=PT0S`, `LeastPrivilege`) | `~/Library/LaunchAgents/com.screenqr.agent.plist` (`RunAtLoad=true`, `KeepAlive=true`, `ProcessType=Background`, `ThrottleInterval=5`) | `~/.config/systemd/user/screenqr.service` (`StartLimitIntervalSec=0`, `Restart=always`, `RestartSec=3`, `Nice=5`, `MemoryHigh=96M`) + `~/.config/autostart/screenqr.desktop` | Same `systemd --user` (`Nice=5`, `MemoryHigh=96M`) + XDG autostart |
| **Installer Artifacts** | `installers/windows/{install.ps1,Install-ScreenQR.bat,uninstall.ps1,build_exe.py}` | `installers/macos/{install.sh,uninstall.sh,com.screenqr.agent.plist.tpl}` | `installers/linux/{install.sh,uninstall.sh,screenqr.service.tpl,screenqr.desktop.tpl}` | Same Linux installer with Wayland auto-detect |

### 7.2 Mobile Operating Systems

| Platform | Implementation | Trigger & Capture Mechanism | Reboot Persistence |
| :--- | :--- | :--- | :--- |
| **Android 7–15** | `mobile/android/` (Kotlin, Material 3 Quiet Glass `v1.2.0`/`versionCode=3`, ZXing 3.5.3, `AppUpdater.kt`) | **Android 11+ (API 30+):** `ScreenQRAccessibilityService` calls `takeScreenshot(Display.DEFAULT_DISPLAY)` directly without MediaProjection popups, triggered by `ScreenQRTileService` (Quick Settings Tile) or **Volume Up + Volume Down** chord. **Android 7–10:** Share Sheet (`ShareReceiverActivity`) or MediaProjection fallback. | System Server auto-restarts enabled `AccessibilityService`; `BootReceiver` handles `ACTION_BOOT_COMPLETED` and `MY_PACKAGE_REPLACED`. |
| **iOS / iPadOS 16–18** | `mobile/ios/ScreenQR/` (SwiftUI HIG `v1.2.0`/`build 3`, Apple Vision, AppIntents, Share Extension, `UpdateChecker.swift`) + `mobile/ios/shortcut/` | **Apple Vision:** 5-stage `VNDetectBarcodesRequest` (`[.qr, .microQR]`) with CoreImage invert/contrast/2x2 tile rescue. **Zero-App-Store Shortcut (`ScreenQR-BackTap.shortcut`):** Take Screenshot → Detect QR → Choose/Copy/Open → Delete Screenshot, bound to **Back Tap**, **Action Button**, or **iOS 18 Control Center**. | Native OS trigger bindings (Back Tap, Action Button, Control Center, Share Extension) persist across all reboots natively. |
| **Offline PWA** | `mobile/pwa/` (Quiet Glass Dark/Light HTML/CSS/ES6 + vendored `jsqr.js` + `sw.js` `v1.2.0` + `manifest.json`), hosted at `https://rozetkaaaa.github.io/ScreenQR/` | Native `window.BarcodeDetector` primary + multi-pass `jsQR` (normal, inverted, 2x center crop, 2x2 tiles, multi-QR masking). Supports Android Web Share Target (`POST /share-target`), clipboard paste, `getDisplayMedia`, file picker, and camera. | Cache-first Service Worker (`sw.js` `v1.2.0`, network-first `version.json`) enables 100% offline execution after first load with seamless OTA refresh. |

---

## 8. Single-Instance Guard, `--ensure-running` Watchdog & LAN Companion Server

### 8.1 Single-Instance Guard & Zero-Race `--ensure-running` (`desktop/screenqr/core/instance.py`)

Running `HKCU\...\Run`, the 5-minute `ScreenQR-Watchdog` Task Scheduler trigger, and user-initiated `--scan-now` / `--snip` commands concurrently must never spawn duplicate daemons or trigger unsolicited popups:

- **Process Lock:** Win32 named mutex (`CreateMutexW`) on Windows; exclusive `fcntl.flock` lockfile in config dir on POSIX.
- **Silent Watchdog Check (`--ensure-running`):** Invoked every 5 minutes by `ScreenQR-Watchdog`. If no daemon holds the mutex, it starts the tray daemon cleanly at `BELOW_NORMAL` priority; if another instance is already running, it exits silently with exit code `0` in `<50 ms` **without** sending a `SCAN` command or disturbing the active desktop.
- **Authenticated Localhost IPC (`127.0.0.1:18741`):** The primary instance runs a loopback-only TCP listener guarded by a per-user random secret token stored in the user config directory. Explicit user commands (`--scan-now`, `--snip`) authenticate with the token, dispatch the IPC action (`SCAN` / `SNIP` / `SETTINGS`), and exit immediately in `<20 ms`.

### 8.2 LAN Companion Server (`desktop/screenqr/companion/server.py`) & Global PWA Pairing

- Serves `mobile/pwa/` on `0.0.0.0:18742` using Python's stdlib `ThreadingHTTPServer` (started on demand from Tray / Settings → Mobile tab or `--serve-mobile`).
- Settings → Mobile tab offers **both** the global HTTPS PWA QR (`https://rozetkaaaa.github.io/ScreenQR/` — works over 4G/5G without PC LAN) and the local LAN pairing QR (`http://<LAN-IP>:18742` — enables 1-tap `POST /api/push-to-desktop` to desktop clipboard, capped at 64 KB).
- Emits explicit MIME types (`.js`, `.css`, `.json`, `.webmanifest`, `.svg`, `.shortcut`) and `Service-Worker-Allowed: /`.
- Enforces strict path traversal protection (`target.resolve().relative_to(pwa_root)`).
- Resolves `mobile/pwa` seamlessly across source checkouts, `SCREENQR_PWA_DIR` env overrides, and PyInstaller bundles (`sys._MEIPASS/mobile/pwa`).

---

## 9. Security & Privacy Model

| Threat / Concern | Architectural Mitigation |
| :--- | :--- |
| **Screenshot Exfiltration** | Zero network calls during capture, decode, or payload parsing. Frames exist solely as transient NumPy arrays in RAM and are garbage-collected and returned to the OS via `trim_working_set()` immediately after scanning. |
| **OTA Tampering / MITM** | `AutoUpdater` and Android `AppUpdater` enforce `https://` URLs (loopback permitted only for local automated tests), stream downloads to `.part`, strictly verify SHA-256 hashes before swap/install (`UpdateVerificationError` deletes tampered artifacts immediately), and automatically roll back via `.bak` if post-swap `--version` verification fails. |
| **Malicious / Phishing QR Payloads** | `assess_url_risk()` inspects every URL before action: blocks dangerous schemes (`javascript:`, `vbscript:`, `data:`, `file://`, `ms-msdt:`, `shell:`, `cmd:`) and auto-open for executable extensions (`.exe`, `.msi`, `.apk`, `.bat`, `.ps1`, `.dmg`, etc.); flags Punycode (`xn--`), raw IP hosts, HTTP auth/bank keywords, and URL shorteners with explicit RU/EN warnings. |
| **2FA / TOTP Secret Leakage** | `otpauth://` payloads set `is_sensitive=True`: UI masks the secret parameter by default, and `HistoryStore` refuses to persist sensitive payloads to SQLite unless `save_sensitive_history=True` is explicitly enabled. |
| **Command / Shell Injection (Wi-Fi & Autostart)** | All OS subprocess invocations (`netsh`, `networksetup`, `nmcli`, `schtasks`, `launchctl`, `systemctl`) pass argument arrays (`shell=False`) and sanitize control characters / XML entities. |
| **Database Corruption on Power Loss** | `HistoryStore` uses SQLite in `WAL` journal mode; `config.py` writes JSON atomically via temp file + `os.replace()`. |
| **Portability / Path Leakage** | Zero hardcoded machine/user paths anywhere in source, installers, templates, workflows, or tests. Paths resolve dynamically via `Path.home()`, `SCREENQR_CONFIG_DIR`, `SCREENQR_PWA_DIR`, `%LOCALAPPDATA%`, and `XDG_CONFIG_HOME`. |

---

## 10. Repository Layout & Automated CI/CD Release Pipeline

```text
ScreenQR/
├── DESIGN_SYSTEM.md                    # ScreenQR Quiet Glass cross-OS design specification (v1.2.0)
├── design/
│   └── tokens.json                     # Canonical Dark/Light color, radius, spacing, typography & layout tokens
├── desktop/
│   ├── pyproject.toml                  # Python package & entry point (`screenqr`, v1.2.0)
│   └── screenqr/
│       ├── __init__.py                 # Single source of truth: __version__ ("1.2.0"), __default_repo__, URLs
│       ├── contracts.py                # Immutable domain contracts (incl. UpdateInfo, AppConfig)
│       ├── __main__.py                 # CLI parser (--tray, --ensure-running, --test-qr, --check-update, ...)
│       ├── app.py                      # ScreenQRApp orchestrator (lazy UI, RSS trim, AutoUpdater, Test QR)
│       ├── core/                       # memory, preprocess, decoder (lazy cv2), payload, actions, updater, config, i18n, history, instance
│       ├── platform/                   # dpi, capture, hotkeys, autostart (5m watchdog / LaunchAgent BG / systemd 96M)
│       ├── ui/                         # theme (DWM chrome + widgets), overlay, hud, snip, tray, settings_ui
│       └── companion/                  # server.py (LAN CompanionServer)
├── mobile/
│   ├── pwa/                            # Offline Quiet Glass PWA (index.html, styles.css, app.js, sw.js v1.2.0, manifest.json, vendor/jsqr.js)
│   ├── android/                        # Native Kotlin M3 Android Studio / Gradle project (v1.2.0, vc=3, API 24–35, core/AppUpdater.kt)
│   └── ios/
│       ├── ScreenQR/                   # Native SwiftUI HIG (v1.2.0, build 3) + Vision + AppIntents + ShareExtension + UpdateChecker.swift
│       └── shortcut/                   # generate_shortcut.py, ScreenQR-BackTap.shortcut, INSTALL_IOS.html
├── installers/
│   ├── windows/                        # install.ps1, Install-ScreenQR.bat, uninstall.ps1, build_exe.py, entry_point.py, screenqr.{ico,png}
│   ├── macos/                          # install.sh, uninstall.sh, com.screenqr.agent.plist.tpl
│   └── linux/                          # install.sh, uninstall.sh, screenqr.service.tpl, screenqr.desktop.tpl
├── scripts/
│   ├── generate_version_manifest.py    # Deterministic SHA-256 + version.json & SHA256SUMS.txt generator
│   ├── release-all.workflow.yml        # Canonical GitHub Actions CI/CD + GitHub Release + GitHub Pages OTA pipeline
│   └── publish_release.ps1             # One-command Windows release & GitHub Pages OTA publisher
├── tests/                              # pytest suites (ui_theme, perf_memory, decoder, payload/actions, state, capture, runtime, updater, integration)
├── README.md                           # User guide (Russian + English quick-ref, Quiet Glass, Low-RAM, Always-On, OTA)
└── ARCHITECTURE.md                     # Technical architecture & engineering specification
```

### CI/CD Release & OTA Workflow (`scripts/release-all.workflow.yml` → `.github/workflows/release-all.yml`)

Triggered automatically on **`push` to `main`**, **`push` of `v*` tags**, or manual **`workflow_dispatch`**:
1. **`test-desktop`**: Runs `pytest -v`, `screenqr --version`, `screenqr --self-test`, and `py_compile` on `ubuntu-latest`, `macos-latest`, and `windows-latest`.
2. **`build-windows`**: Builds trimmed windowed standalone `dist/ScreenQR.exe` via `build_exe.py`, runs `--version` + `--self-test` + `install.ps1 -DryRun -NoStart`, packages `ScreenQR-windows-x64.zip`.
3. **`build-macos`**: Builds macOS bundle, packages `ScreenQR-macos-universal.zip` and `ScreenQR-macos.dmg` with `ProcessType=Background` LaunchAgent installer.
4. **`build-linux`**: Builds Linux bundle, packages `ScreenQR-linux-x64.tar.gz` and `ScreenQR-linux-x64.AppImage` with `MemoryHigh=96M` systemd unit template.
5. **`build-android`**: Runs Gradle `testDebugUnitTest assembleDebug` on JDK 17 and stages the canonical `ScreenQR-android.apk`.
6. **`publish-release`**: Resolves `v<__version__>` (`v1.2.0`) from `desktop/screenqr/__init__.py` (or git tag on `v*` pushes), downloads all built artifacts, stages `mobile/ios/shortcut/ScreenQR-BackTap.shortcut`, runs `python scripts/generate_version_manifest.py` to produce `version.json` and `SHA256SUMS.txt`, validates all 6 SHA-256 asset hashes, uploads `version.json` as an artifact for GitHub Pages, and publishes/updates the GitHub Release via `softprops/action-gh-release@v2` (`make_latest: true`).
7. **`deploy-pages`**: Runs after `publish-release` succeeds (ensuring every download URL inside `version.json` is already live), validates PWA JS/manifest syntax, bundles `mobile/pwa/*` + `version.json` at the site root (`https://rozetkaaaa.github.io/ScreenQR/`) and `mobile/ios/shortcut/{INSTALL_IOS.html,ScreenQR-BackTap.shortcut}` under `ios/` (`https://rozetkaaaa.github.io/ScreenQR/ios/`), and deploys to GitHub Pages.
