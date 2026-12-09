# ScreenQR for Android

Native Kotlin Android application (`v1.2.0`, `minSdk 24` / Android 7.0 → `targetSdk 35` / Android 15) built with **ScreenQR Quiet Glass Material 3** (Dark Obsidian + Light Ceramic Day/Night themes) for instant on-screen QR code scanning from any app, designed to persist in the background after every device reboot.

## Features

- **Zero-Popup Instant Capture (Android 11+ / API 30+)**: Uses `AccessibilityService.takeScreenshot(Display.DEFAULT_DISPLAY, ...)` with `canRetrieveWindowContent="false"` (privacy-first) for `<120ms` capture over any app.
- **Quick Settings Tile (`ScreenQRTileService`)**: 1-tap `"Scan Screen QR"` / `"Сканировать QR"` tile in the notification shade. Cleanly collapses the shade and triggers instant capture (or falls back to single-frame `MediaProjection` on Android 7–10).
- **Volume Up + Volume Down Chord**: Optional simultaneous volume-key chord trigger active from any app without breaking normal volume controls.
- **Share Sheet Instant Decode (`ShareReceiverActivity`)**: Share any screenshot or image to ScreenQR to decode in `<100ms`.
- **Reboot Persistence (`BootReceiver` + Android System Server)**: Enabled Accessibility Service automatically restarts on boot, and `BootReceiver` refreshes Quick Tile state across reboots and app updates.
- **Multi-Pass ZXing Decoder (`QrDecoder`)**: `QRCodeMultiReader` + `HybridBinarizer` + `GlobalHistogramBinarizer` + `InvertedLuminanceSource` (dark-mode QR) + 2x2 overlapping tiles & center crop rescue + 2x nearest-neighbor upscale rescue.
- **Payload Intelligence & Security Shield (`PayloadParser`)**: Russian SBP (`qr.nspk.ru`), ГОСТ Р 56042 (`ST00012`), Wi-Fi (`WIFI:...` with 1-tap `ACTION_WIFI_ADD_NETWORKS`), 2FA OTP (secret masked & excluded from history), Telegram/WhatsApp/VK, vCard/MeCard, phone, email, SMS, geo, crypto, plus URL Security Shield (`javascript:`, `data:`, `file://`, `intent://`, Punycode `xn--`, raw IP, `.apk`/`.exe`, unencrypted HTTP auth).
- **Full Localization**: Russian (`values-ru`) and English (`values`).

## Build & Test

Open `mobile/android` in **Android Studio** (JDK 17, Android SDK 35) or run via Gradle:

```bash
gradle testDebugUnitTest
gradle assembleDebug
```
