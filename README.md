# ScreenQR — Instant Cross-OS On-Screen QR Scanner

**100% Offline · `<50 ms` 1080p Decoding · Low-RAM / Zero-CPU Idle · 154+ Automated Tests · MIT Licensed**

ScreenQR is a lightweight, privacy-first cross-platform QR scanner for **Windows, macOS, Linux (X11 & Wayland), Android, iOS/iPadOS, and Web PWA**. Press `Ctrl+Shift+Q` (`Cmd+Shift+Q` on macOS) or hold `Ctrl+Alt+Q` for live Hold-to-Scan radar to decode any QR code on any monitor — including dark-mode inverted, rotated, blurred, tiny 4K, and multi-QR screens — without stealing window focus or sending screenshots to the cloud.

### Live Demo & Endpoints
- **Live Offline Web PWA (runs locally in any browser/phone):** https://rozetkaaaa.github.io/ScreenQR/
- **Prebuilt Cross-OS Releases (Windows, macOS, Linux, Android):** https://github.com/rozetkaaaa/ScreenQR/releases/latest
- **iOS / iPadOS Back-Tap Shortcut Portal:** https://rozetkaaaa.github.io/ScreenQR/ios/INSTALL_IOS.html
- **SHA-256 OTA Update Manifest:** https://rozetkaaaa.github.io/ScreenQR/version.json
- **Quiet Glass Design System:** [`DESIGN_SYSTEM.md`](DESIGN_SYSTEM.md) · [`design/tokens.json`](design/tokens.json)
- **Author & Engineering Portfolio:** [Aslan Gomma — Portfolio](https://rozetkaaaa.github.io/studio-previews/portfolio/?lang=en) · Related systems: [AevumPayFlow](https://rozetkaaaa.github.io/aevum-payflow/) · [Delphi Evidence Agent](https://github.com/rozetkaaaa/delphi-evidence-agent)

### Core Engineering Highlights
- **Sub-50 ms Multi-Stage Decoding:** Fast `zxing-cpp` Stage 1 with lazy-loaded `OpenCV ArUco` / CLAHE fallback, cursor ROI prioritization, and 4K tiling for tiny, rotated, low-contrast, or inverted QR codes.
- **Low-RAM & 0% Idle CPU:** Lazy `cv2` import avoids ~40–60 MB RAM overhead on fast scans; `EmptyWorkingSet` (Win32) / `malloc_trim` (Linux) releases pages immediately after HUD close while idling at `BELOW_NORMAL` priority.
- **Built-in Security Shield & Privacy:** 100% on-device processing. Blocks dangerous schemes (`javascript:`, `file://`, executable installers) and unencrypted auth/payment HTTP links, flags Punycode IDN homographs, raw IP URLs, and link shorteners, and masks 2FA/OTP secrets (excluded from history by default).
- **13 Structured Payload Parsers:** URL, Wi-Fi (1-click OS connect), 2FA/OTP, vCard/MeCard, Crypto wallets, Messengers, Email, Phone, SMS, Geo coordinates, Payment QR (including SBP & GOST R 56042), and plain UTF-8 text.
- **Always-On Self-Healing Persistence (Zero-UAC):** Windows Task Scheduler 5-minute `--ensure-running` watchdog + named-mutex single-instance guard, macOS `LaunchAgent` (`KeepAlive`, `ProcessType=Background`), and Linux `systemd --user` (`Restart=always`, `MemoryHigh=96M`).
- **SHA-256 Verified Cross-Device OTA Updates:** Unified GitHub Actions release pipeline delivering signed/hashed updates with atomic `.bak` rollback across Desktop, Android, iOS, and Service Worker PWA.
- **Verified Reliability:** Backed by **154+ automated unit & integration tests** covering decoding, payload parsing, security heuristics, UI theme tokens, memory trimming, watchdog idempotency, and OTA integrity (`pytest -v`).

### Quick Start (Desktop & Tests)
```bash
# Install editable package with dev/test dependencies
python -m pip install -e "./desktop[dev]"

# Run the full 154+ automated test suite
python -m pytest -v

# Run offline self-diagnostics and 1080p latency benchmark
python -m screenqr --self-test
python -m screenqr --benchmark

# Launch resident system tray daemon (Ctrl+Shift+Q / Cmd+Shift+Q)
python -m screenqr --tray
```

| Action | Windows / Linux (X11) | macOS |
| :--- | :---: | :---: |
| **Instant multi-monitor scan** | `Ctrl + Shift + Q` | `Cmd + Shift + Q` |
| **Live Hold-to-Scan radar** | Hold `Ctrl + Alt + Q` | Hold `Cmd + Alt + Q` |
| **Frozen Region Snip (2x–3x deep decode)** | `Ctrl + Shift + A` | `Cmd + Shift + A` |

### License
Released under the [MIT License](LICENSE).

---

## Русская документация (Russian Documentation)

### ScreenQR v1.2.2 — Мгновенный кроссплатформенный сканер QR-кодов с экрана

**Публичные ссылки и спецификации / Public Live Endpoints & Specs:**
- **Репозиторий и релизы (GitHub):** https://github.com/rozetkaaaa/ScreenQR · [Последний релиз](https://github.com/rozetkaaaa/ScreenQR/releases/latest)
- **Живой оффлайн PWA (работает сразу на любом телефоне без ПК):** https://rozetkaaaa.github.io/ScreenQR/
- **Гид установки для iPhone / iPad (Back Tap Shortcut):** https://rozetkaaaa.github.io/ScreenQR/ios/INSTALL_IOS.html
- **OTA-манифест автообновлений (CDN):** https://rozetkaaaa.github.io/ScreenQR/version.json
- **Дизайн-система Quiet Glass:** [`DESIGN_SYSTEM.md`](DESIGN_SYSTEM.md) · [`design/tokens.json`](design/tokens.json)

---

## Содержание / Table of Contents

- [Почему ScreenQR v1.2.0?](#почему-screenqr-v120)
- [Дизайн-система Quiet Glass](#дизайн-система-quiet-glass)
- [Низкое потребление ОЗУ и 0% CPU в простое](#низкое-потребление-озу-и-0-cpu-в-простое)
- [Автономная живучесть 24/7 (Always-On Persistence)](#автономная-живучесть-247-always-on-persistence)
- [Как проверить работу за 10 секунд](#как-проверить-работу-за-10-секунд)
- [Кросс-девайс автообновление (OTA v1.2.0) / Cross-Device Auto-Update](#кросс-девайс-автообновление-ota-v120--cross-device-auto-update)
- [Матрица совместимости ОС / OS Compatibility Matrix](#матрица-совместимости-ос--os-compatibility-matrix)
- [Горячие клавиши и эргономика / Hotkeys & Ergonomics](#горячие-клавиши-и-эргономика--hotkeys--ergonomics)
- [Установка в 1 клик / 1-Click Install](#установка-в-1-клик--1-click-install)
  - [Windows 10 / 11](#windows-10--11)
  - [macOS 12+](#macos-12)
  - [Linux (X11 и Wayland)](#linux-x11-и-wayland)
  - [Android 7–15 (Material 3 + Quick Tile + OTA)](#android-715-material-3--quick-tile--ota)
  - [iOS / iPadOS 16–18 (Back Tap Shortcut + HIG Native App)](#ios--ipados-1618-back-tap-shortcut--hig-native-app)
  - [Мобильный оффлайн PWA и привязка телефона](#мобильный-оффлайн-pwa-и-привязка-телефона)
- [Умное распознавание 13 типов QR-кодов](#умное-распознавание-13-типов-qr-кодов)
- [Щит безопасности и приватность / Security Shield & Privacy](#щит-безопасности-и-приватность--security-shield--privacy)
- [Справочник CLI / CLI Reference](#справочник-cli--cli-reference)
- [Сборка Standalone EXE и тесты](#сборка-standalone-exe-и-тесты)

---

## Почему ScreenQR v1.2.0?

- **Невидимый и спокойный интерфейс (Quiet Glass):** единая минималистичная дизайн-система ([`DESIGN_SYSTEM.md`](DESIGN_SYSTEM.md), [`design/tokens.json`](design/tokens.json)) без кричащего неона и белых заголовков окон — чистый обсидиан (`#0C0D10` / `#13151A`), нативные скругления Windows 11 DWM, монохромная главная кнопка, тонкие `2px` уголки лазера и гарантированное отсутствие обрезанного текста при `100%–200%` DPI.
- **Минимальный расход ОЗУ и 0% CPU в простое:** ленивый импорт OpenCV (`cv2` не загружается в память на быстром пути `zxing-cpp`), сброс рабочего набора памяти `EmptyWorkingSet` / `malloc_trim` после каждого скана и приоритет `BELOW_NORMAL` в трее.
- **Молниеносность:** многоступенчатый движок (`zxing-cpp` Stage 1 + ленивый `OpenCV ArUco` / CLAHE + курсорный ROI + 4K-тайлинг) находит QR на Full HD экране за **~10–45 мс** без задержек интерфейса.
- **Читает «сложные» QR:** инвертированные QR в тёмной теме, мелкие 48 px QR на 4K-мониторах, повёрнутые на 15°/45°/90°, слегка размытые, низкоконтрастные и сразу несколько QR одновременно.
- **Неубиваемый фоновый режим 24/7:** самовосстанавливающийся 5-минутный watchdog (`--ensure-running`) в Windows Task Scheduler без UAC, `LaunchAgent` (`KeepAlive=true`, `ProcessType=Background`) в macOS и `systemd --user` (`Restart=always`, `MemoryHigh=96M`) в Linux.
- **Автообновление на всех устройствах (OTA):** единый конвейер GitHub Releases + GitHub Pages CDN (`version.json` + SHA-256 + атомарный откат `.bak`) обновляет Windows, macOS, Linux, Android, iOS и PWA автоматически.
- **100% локально и приватно:** ни один скриншот и ни один QR-код никогда не отправляется в облако; в сеть уходят только опциональные HTTPS-запросы проверки `version.json` (можно выключить в настройках).

---

## Дизайн-система Quiet Glass

Все поверхности ScreenQR v1.2.0 — **Windows 11, macOS, Linux, Offline PWA, Android Material 3 и iOS HIG** — синхронизированы по единой спецификации [`DESIGN_SYSTEM.md`](DESIGN_SYSTEM.md) и каноническим токенам [`design/tokens.json`](design/tokens.json):

- **Монохром прежде всего:** 95% интерфейса — спокойные обсидиановые поверхности (`#0C0D10` / `#13151A` / `#1A1D24`) в тёмной теме и керамические (`#F7F8FA` / `#FFFFFF`) в светлой. Главная кнопка действия — чёткий инвертированный монохром (`#F3F4F6` / `#0C0D10` в Dark; `#111318` / `#FFFFFF` в Light).
- **Микродозы семантического цвета:** изумрудный `#34D399` используется строго для тонких `2px` лазерных уголков на экране, `6px` точки статуса «Скопировано» и единой акцентной точки иконки приложения/трея; янтарный `#FBBF24` и алый `#F87171` — только для баннеров щита безопасности.
- **Нативный хром каждой ОС:** на Windows 10/11 все окна (`ActionHUD`, `EmptyToast`, `SettingsHistoryWindow`, `TestQRWindow`) применяют Win32 DWM (`DWMWA_USE_IMMERSIVE_DARK_MODE`, `DWMWCP_ROUND`, `DWMWA_BORDER_COLOR`, `DWMWA_CAPTION_COLOR`) через `desktop/screenqr/ui/theme.py` — **ноль белых заголовков на тёмных окнах**.
- **Компактная карточка `ActionHUD` (`368px`):** максимум 3 визуальные зоны, домен/заголовок показан ровно один раз без дублирования, тихие подсказки клавиш (`↵`, `C`, `R`, `H`, `Esc`) и динамический DPI-безопасный расчёт геометрии без обрезки русского и английского текста.

---

## Низкое потребление ОЗУ и 0% CPU в простое

ScreenQR v1.2.0 спроектирован как «невидимый» резидентный системный инструмент, который не мешает играм, IDE и батарее ноутбука:

1. **Ленивая загрузка OpenCV (`lazy cv2`):** `desktop/screenqr/core/decoder.py` никогда не импортирует `cv2` при запуске и на быстром пути Stage 1 (`zxing-cpp`). В штатном режиме `"cv2" not in sys.modules`, что экономит **~40–60 МБ ОЗУ** и сокращает время холодного старта. OpenCV загружается динамически только в Stage 2/3 для сложных/размытых QR или при `deep=True`.
2. **Освобождение рабочего набора (`EmptyWorkingSet` / `malloc_trim`):** модуль `desktop/screenqr/core/memory.py` (`get_process_rss_mb`, `trim_working_set`, `set_process_priority`) запускает `gc.collect()` и возвращает неиспользуемые страницы памяти ОС через Win32 `EmptyWorkingSet` / `SetProcessWorkingSetSizeEx(-1, -1, -1)` (или `libc.malloc_trim(0)` на Linux) после инициализации и после закрытия HUD / завершения сканирования.
3. **Фоновый приоритет `BELOW_NORMAL` + 0% CPU в ожидании:** в режиме ожидания в трее процесс работает с `BELOW_NORMAL_PRIORITY_CLASS` (`os.nice(+5)` на POSIX) и ждёт события Win32 `RegisterHotKey` в спящем message loop (`0%` CPU). При нажатии хоткея приоритет кратковременно повышается на время декодирования и возвращается обратно в `idle`.
4. **Облегчённая сборка EXE:** `installers/windows/build_exe.py` явно собирает все модули (`--collect-submodules screenqr`, включая `screenqr.ui.theme`, `screenqr.core.memory`, `screenqr.core.updater`) и исключает ненужный stdlib/test-балласт (`unittest`, `pydoc`, `doctest`, `lib2to3`, `test`, `tkinter.test`, `PIL.ImageQt`).

---

## Автономная живучесть 24/7 (Always-On Persistence)

ScreenQR автоматически поднимается после перезагрузки и сам восстанавливается при аварийном завершении — **без прав администратора (Zero-UAC)**:

| Платформа | Механизм автозапуска и самовосстановления | Защита от дублей и ресурсные ограничения |
| :--- | :--- | :--- |
| **Windows 10 / 11** | `HKCU\Software\Microsoft\CurrentVersion\Run` + задача планировщика **`ScreenQR-Watchdog`** с `LogonTrigger` (`Delay=PT5S`) **и повторяющимся 5-минутным триггером (`PT5M`)**, запускающим `ScreenQR.exe --ensure-running` (`LeastPrivilege`, `Priority=7`, работает от батареи, `ExecutionTimeLimit=PT0S`) | `SingleInstanceGuard` (Win32 named mutex): `--ensure-running` тихо выходит с кодом `0` за `<50 мс`, если процесс уже жив (без ложных сканов), и мгновенно перезапускает трей, если процесс пропал |
| **macOS 12+** | `~/Library/LaunchAgents/com.screenqr.agent.plist` (`RunAtLoad=true`, `KeepAlive=true`, `ThrottleInterval=5`) | **`ProcessType=Background`** — энергоэффективное фоновое планирование macOS + `LSUIElement=true` (без лишней иконки в Dock) |
| **Linux (X11 / Wayland)** | `~/.config/systemd/user/screenqr.service` (`Restart=always`, `RestartSec=3`, `StartLimitIntervalSec=0`) + `~/.config/autostart/screenqr.desktop` | **`MemoryHigh=96M` + `Nice=5`** — мягкий cgroup-лимит ОЗУ и фоновый приоритет, удерживающие резидентный демон в минимальном бюджете ресурсов |

---

## Как проверить работу за 10 секунд

Не нужно искать QR-коды в интернете — в ScreenQR встроен интерактивный тестовый стенд Quiet Glass с 2 реальными QR-кодами (обычный URL + инвертированный тёмный Wi-Fi QR):

1. **Откройте тестовое окно с QR-кодами** любым из 2 способов:
   - **Через системный трей:** правый клик по обсидиановой иконке ScreenQR в трее → **«Показать тестовый QR»** *(также кнопка есть в «Настройки → Обновления»)*.
   - **Через CLI:**
     ```powershell
     ScreenQR.exe --test-qr
     # или из исходников:
     python -m screenqr --test-qr
     ```
2. **Проверьте все 3 режима сканирования прямо поверх тестового окна:**
   - Нажмите **`Ctrl+Shift+Q`** *(macOS: `Cmd+Shift+Q`)* — мгновенный скан всех мониторов: оба QR подсветятся тонкими `2px` изумрудными уголками, ближний к курсору скопируется в буфер, а рядом появится спокойная карточка `ActionHUD` (переключение между QR клавишами `1` / `2`).
   - Удерживайте **`Ctrl+Alt+Q`** *(macOS: `Cmd+Alt+Q`)* — включится живой радар **Hold-to-Scan**, фиксирующий QR на лету.
   - Нажмите **`Ctrl+Shift+A`** *(macOS: `Cmd+Shift+A`)* — экран заморозится, и вы сможете обвести конкретный QR мышкой (**Region Snip**).
3. **Проверьте самодиагностику, watchdog-флаг и автообновление из терминала:**
   ```powershell
   # Полная автономная проверка декодера, парсера и щита безопасности:
   ScreenQR.exe --self-test

   # Безопасная проверка/подъём фонового демона (как в 5-минутном watchdog):
   ScreenQR.exe --ensure-running

   # Проверка наличия новой версии через GitHub Pages CDN / GitHub Releases:
   ScreenQR.exe --check-update
   ScreenQR.exe --check-update --json
   ```

---

## Кросс-девайс автообновление (OTA v1.2.0) / Cross-Device Auto-Update

Все клиенты ScreenQR получают обновления автоматически из единого конвейера доставки:

1. **Единый источник истины:** `push` в ветку `main` (или тег `v*`) запускает GitHub Actions (шаблон [`scripts/release-all.workflow.yml`](scripts/release-all.workflow.yml)), который прогоняет тесты на Windows / macOS / Linux, собирает бинарники и Android APK, вычисляет контрольные суммы SHA-256 скриптом [`scripts/generate_version_manifest.py`](scripts/generate_version_manifest.py), публикует GitHub Release (`make_latest: true`) и выкладывает `version.json` + PWA + iOS-гид на GitHub Pages. Для локальной публикации Windows-релиза и Pages в 1 команду также доступен [`scripts/publish_release.ps1`](scripts/publish_release.ps1).
2. **CDN-манифест + резервный API:** клиенты опрашивают [`https://rozetkaaaa.github.io/ScreenQR/version.json`](https://rozetkaaaa.github.io/ScreenQR/version.json) (быстрый GitHub Pages CDN без лимитов API), а при недоступности автоматически переключаются на [`https://api.github.com/repos/rozetkaaaa/ScreenQR/releases/latest`](https://api.github.com/repos/rozetkaaaa/ScreenQR/releases/latest) + `SHA256SUMS.txt`.
3. **Строгая проверка целостности (SHA-256 + HTTPS):** допускаются только `https://`-адреса (кроме `127.0.0.1`/`localhost` в локальных тестах). Любой скачанный файл сначала пишется во временный `.part` и строго сверяется по SHA-256 — при несовпадении файл немедленно удаляется (`UpdateVerificationError`), а рабочая установка остаётся нетронутой.

### Как обновляется каждая платформа

| Платформа | Артефакт из `version.json` | Механизм безопасного обновления и отката |
| :--- | :--- | :--- |
| **Windows 10 / 11** | `windows_exe` (`ScreenQR.exe`) | Фоновая проверка каждые 6 ч (через 15 с после старта), уведомление в трее (`⬇ Обновить до vX.Y.Z`) и кнопка в «Настройки → Обновления». После проверки SHA-256 автономный swap-скрипт ждёт выхода процесса, сохраняет резервную копию `ScreenQR.exe.bak`, атомарно подменяет `ScreenQR.exe`, проверяет запуск `--version` (**при сбое автоматически откатывает `.bak`**) и перезапускает `ScreenQR.exe --tray`. |
| **macOS 12+** | `macos_zip` (`ScreenQR-macos-universal.zip`) | Загрузка и проверка SHA-256 → распаковка во временный каталог → атомарная подмена `runtime/` с резервной копией `.bak` → чистое завершение процесса, после чего `LaunchAgent` (`KeepAlive=true`) автоматически запускает обновлённую версию. |
| **Linux (X11 / Wayland)** | `linux_tar` (`ScreenQR-linux-x64.tar.gz`) | Загрузка и проверка SHA-256 → распаковка во временный каталог → атомарная подмена `runtime/` с откатом `.bak` → чистое завершение процесса, после чего `systemd --user` (`Restart=always`) автоматически перезапускает обновлённый бинарник. |
| **Android 7–15** | `android_apk` (`ScreenQR-android.apk`) | Встроенный `AppUpdater` сравнивает semver с `version.json`, скачивает APK в кэш приложения, проверяет SHA-256 и открывает системный установщик Android через `FileProvider` (`ACTION_VIEW` + `REQUEST_INSTALL_PACKAGES`). |
| **Web PWA (iOS / Android / Desktop)** | `https://rozetkaaaa.github.io/ScreenQR/` | Service Worker (`sw.js`, кэш `v1.2.0`) всегда запрашивает `version.json` по стратегии **network-first**, проверяет обновления при открытии и возврате на вкладку (`registration.update()`) и показывает ненавязчивый баннер **«Доступна новая версия ScreenQR — Обновить»** (1 тап → `SKIP_WAITING` + мгновенная перезагрузка). |
| **iOS / iPadOS (Native + Shortcut)** | `ios_shortcut` (`ScreenQR-BackTap.shortcut`) | Нативное SwiftUI-приложение (`UpdateChecker.swift`) проверяет `version.json` и показывает баннер новой версии; актуальный `.shortcut` и Quiet Glass гид всегда доступны онлайн по адресу [`https://rozetkaaaa.github.io/ScreenQR/ios/INSTALL_IOS.html`](https://rozetkaaaa.github.io/ScreenQR/ios/INSTALL_IOS.html). |

> Автообновления можно проверить вручную (`--check-update`), протестировать без изменения файлов (`--apply-update --dry-run`) или полностью отключить переключателем **«Автопроверка обновлений»** в окне настроек (`auto_update_enabled: false`).

---

## Матрица совместимости ОС / OS Compatibility Matrix

| Платформа | Способ захвата экрана | Глобальный запуск | Типичная задержка | Автозапуск и самовосстановление | Автообновление (OTA) |
| :--- | :--- | :--- | :---: | :--- | :--- |
| **Windows 10 / 11** | `mss` (DXGI/GDI) + `ImageGrab`, Per-Monitor DPI V2, DWM Dark Chrome | Win32 `RegisterHotKey` (`Ctrl+Shift+Q`, `Ctrl+Alt+Q`, `Ctrl+Shift+A`) | ~10–40 мс | `HKCU\...\Run` + Task Scheduler `ScreenQR-Watchdog` (`Logon` + `5m --ensure-running`, без UAC) | Атомарная подмена `ScreenQR.exe` + `.bak` откат (SHA-256) |
| **macOS 12+** | `mss` / CoreGraphics + `screencapture -x` | `pynput` (`Cmd+Shift+Q`, `Cmd+Alt+Q`, `Cmd+Shift+A`) | ~20–55 мс | `~/Library/LaunchAgents/com.screenqr.agent.plist` (`RunAtLoad`, `KeepAlive`, `ProcessType=Background`) | Атомарная подмена `runtime/` + авто-рестарт `LaunchAgent` |
| **Linux (X11)** | `mss` (XShm/XGetImage) + `xclip`/`xsel` | `pynput` (`Ctrl+Shift+Q`, `Ctrl+Alt+Q`, `Ctrl+Shift+A`) | ~15–45 мс | `systemd --user` (`Restart=always`, `MemoryHigh=96M`) + `~/.config/autostart/screenqr.desktop` | Атомарная подмена `runtime/` + авто-рестарт `systemd --user` |
| **Linux (Wayland)** | Авто-каскад: `grim` → `spectacle` → `gnome-screenshot` → `xdg-desktop-portal`, `wl-copy` | Горячая клавиша композитора → `screenqr --scan-now` / `--snip` | ~40–120 мс | `systemd --user` (`Restart=always`, `MemoryHigh=96M`) + XDG autostart | Атомарная подмена `runtime/` + авто-рестарт `systemd --user` |
| **Android 7–15** (Native M3) | API 30+: `AccessibilityService.takeScreenshot()` (без диалогов!); API 24–29: Share Sheet / MediaProjection | Плитка **Quick Settings Tile**, аккорд **Громкость+ + Громкость−**, Share Sheet | ~80–150 мс | `BootReceiver` (`RECEIVE_BOOT_COMPLETED`) + системный рестарт AccessibilityService | `AppUpdater` + SHA-256 + нативная установка APK (`FileProvider`) |
| **iOS / iPadOS 16–18** (HIG) | Apple Vision `VNDetectBarcodesRequest` / Apple Shortcut Screenshot → Detect QR (автоудаление скриншота) | **Back Tap** (двойной/тройной тап по крышке), **Action Button**, Пункт управления iOS 18, Share Sheet | ~250–500 мс | Встроено в систему (переживает любую перезагрузку) | `UpdateChecker.swift` + живой портал `.../ios/INSTALL_IOS.html` |
| **Любое устройство (PWA)** | `BarcodeDetector` + многопроходный `jsQR` (буфер обмена, Share Target, `getDisplayMedia`, фото, камера) | Иконка на рабочем столе / Android Share Sheet / HTTPS-ссылка | ~30–120 мс | Service Worker `v1.2.0` (100% оффлайн-кэш + Dark/Light) | Автообновление Service Worker + 1-тап баннер |

---

## Горячие клавиши и эргономика / Hotkeys & Ergonomics

### Глобальные клавиши (Desktop)

| Действие | Windows / Linux (X11) | macOS | Назначение |
| :--- | :---: | :---: | :--- |
| **Мгновенный скан экрана** | `Ctrl + Shift + Q` | `Cmd + Shift + Q` | Сканирует все мониторы сразу, подсвечивает QR тонкими `2px` уголками, копирует в буфер и открывает Quiet Glass HUD |
| **Hold-to-Scan (Живой радар)** | Удерживать `Ctrl + Alt + Q` | Удерживать `Cmd + Alt + Q` | Сканирует экран на лету (~10 Гц), пока зажаты клавиши; мгновенно фиксирует первый найденный QR |
| **Выделение области (Snip)** | `Ctrl + Shift + A` | `Cmd + Shift + A` | Замораживает экран и позволяет обвести трудный/мелкий QR для глубокого 2x–3x декодирования |

### Быстрые клавиши внутри карточки `ActionHUD`

| Клавиша | Действие |
| :---: | :--- |
| `↵` (`Enter`) | Выполнить основное действие (открыть безопасную ссылку, подключить Wi-Fi, открыть СБП/мессенджер, скопировать) |
| `C` | Скопировать исходное содержимое в буфер обмена |
| `R` | Переключиться в режим выделения области (`Region Snip`) |
| `H` | Открыть окно настроек, истории сканирований, обновлений и привязки телефона |
| `1` … `9` | Переключиться между несколькими QR-кодами на одном экране (отсортированы по близости к курсору) |
| `Esc` | Закрыть HUD мгновенно *(наведение мыши на карточку ставит автоскрытие на паузу)* |

---

## Установка в 1 клик / 1-Click Install

Готовые сборки для всех платформ публикуются на странице релизов: **https://github.com/rozetkaaaa/ScreenQR/releases/latest**

### Windows 10 / 11

**Способ 1 (1 клик, рекомендуется):**
Скачайте `ScreenQR-windows-x64.zip` из [последнего релиза](https://github.com/rozetkaaaa/ScreenQR/releases/latest) (или клонируйте репозиторий) и дважды кликните на [`installers/windows/Install-ScreenQR.bat`](installers/windows/Install-ScreenQR.bat).

Скрипт автоматически:
1. Проверит наличие автономного `ScreenQR.exe` (установит в `%LOCALAPPDATA%\ScreenQR\ScreenQR.exe`) **или** создаст изолированное `.venv` с запуском через `pythonw.exe` (без консольного окна).
2. Пропишет автозапуск в `HKCU\Software\Microsoft\CurrentVersion\Run` и зарегистрирует самовосстанавливающуюся задачу планировщика `ScreenQR-Watchdog` (`LogonTrigger` + 5-минутный `--ensure-running` watchdog) — **без запроса прав администратора (Zero-UAC)**.
3. Создаст ярлыки в меню «Пуск» и на Рабочем столе и запустит Quiet Glass иконку в системном трее (с включённой автопроверкой обновлений и фоновым приоритетом `BELOW_NORMAL`).

**Способ 2 (PowerShell с параметрами и безопасным предпросмотром):**
```powershell
# Безопасный предпросмотр без изменений в системе:
powershell -ExecutionPolicy Bypass -File installers\windows\install.ps1 -DryRun -NoStart

# Установка без немедленного запуска:
powershell -ExecutionPolicy Bypass -File installers\windows\install.ps1 -NoStart

# Полное и чистое удаление (добавьте -PurgeConfig для удаления истории):
powershell -ExecutionPolicy Bypass -File installers\windows\uninstall.ps1
```

---

### macOS 12+

Скачайте `ScreenQR-macos-universal.zip` или `ScreenQR-macos.dmg` из [последнего релиза](https://github.com/rozetkaaaa/ScreenQR/releases/latest), либо запустите из корня репозитория:

```bash
bash installers/macos/install.sh
# Предпросмотр без изменений: bash installers/macos/install.sh --dry-run
# Удаление:                   bash installers/macos/uninstall.sh
```

Скрипт создаёт бандл `~/Applications/ScreenQR.app` (`LSUIElement=true` — без лишней иконки в Dock), устанавливает `~/Library/LaunchAgents/com.screenqr.agent.plist` (`RunAtLoad=true`, `KeepAlive=true`, `ProcessType=Background`) и проверяет разрешения macOS:
1. **Запись экрана / Screen Recording:** `Системные настройки → Конфиденциальность и безопасность → Запись экрана` → включите `ScreenQR.app`.
2. **Универсальный доступ / Accessibility:** `Системные настройки → Конфиденциальность и безопасность → Универсальный доступ` → включите `ScreenQR.app`.

---

### Linux (X11 и Wayland)

Скачайте `ScreenQR-linux-x64.tar.gz` (или `ScreenQR-linux-x64.AppImage`) из [последнего релиза](https://github.com/rozetkaaaa/ScreenQR/releases/latest), либо запустите из корня репозитория:

```bash
bash installers/linux/install.sh
# Предпросмотр без изменений: bash installers/linux/install.sh --dry-run
# Удаление:                   bash installers/linux/uninstall.sh
```

Установщик автоматически определяет сессию (`X11` vs `Wayland`), проверяет зависимости (`grim` / `spectacle` / `gnome-screenshot`, `wl-copy` или `xclip`, `python3-tk`), устанавливает приложение в `~/.local/share/screenqr`, создаёт команду `~/.local/bin/screenqr` и включает автозапуск через `systemd --user` (`Restart=always`, `MemoryHigh=96M`) + `~/.config/autostart/screenqr.desktop`.

> **Для Wayland (GNOME / KDE / Hyprland / Sway):** Wayland изолирует глобальный перехват клавиш ради безопасности. Назначьте в системных настройках комбинаций клавиш две команды:
> - `Ctrl+Shift+Q` → `~/.local/bin/screenqr --scan-now`
> - `Ctrl+Shift+A` → `~/.local/bin/screenqr --snip`

---

### Android 7–15 (Material 3 + Quick Tile + OTA)

Скачайте готовый **`ScreenQR-android.apk`** (`v1.2.0`, `versionCode=3`) напрямую из [последнего релиза](https://github.com/rozetkaaaa/ScreenQR/releases/latest) или соберите из исходников ([`mobile/android/`](mobile/android/)):

```bash
cd mobile/android
gradle testDebugUnitTest assembleDebug
# APK: mobile/android/app/build/outputs/apk/debug/app-debug.apk
```

После установки APK откройте ScreenQR (оформлен в Material 3 Quiet Glass с тёмной и светлой темой) и включите за 2 нажатия:
1. **Quick Settings Tile («Скан QR с экрана»):** добавьте плитку в шторку быстрых настроек.
2. **Accessibility Service (Android 11+ / API 30+):** даёт мгновенный захват экрана `takeScreenshot()` без всплывающих окон, поддерживает аккорд **Громкость+ + Громкость−** и автоматически восстанавливается системой после перезагрузки (`BootReceiver`).
3. **Share Sheet (Android 7+):** «Поделиться скриншотом» → ScreenQR декодирует его за <100 мс и открывает Quiet Glass Bottom Sheet.
4. **OTA-обновления:** нажмите **«Проверить обновления»** внутри приложения — ScreenQR сам скачает новый `ScreenQR-android.apk`, проверит SHA-256 и запустит установку.

---

### iOS / iPadOS 16–18 (Back Tap Shortcut + HIG Native App)

iOS не разрешает сторонним приложениям фоновый захват экрана, поэтому ScreenQR предлагает **3 нативных способа** (работают после любой перезагрузки):

1. **Живой интерактивный портал установки без App Store (рекомендуется):**
   - Откройте прямо на iPhone/iPad: **https://rozetkaaaa.github.io/ScreenQR/ios/INSTALL_IOS.html**
   - Прямая ссылка на готовую команду Apple Shortcuts: **https://rozetkaaaa.github.io/ScreenQR/ios/ScreenQR-BackTap.shortcut** (локально в репозитории: [`mobile/ios/shortcut/INSTALL_IOS.html`](mobile/ios/shortcut/INSTALL_IOS.html) и [`mobile/ios/shortcut/ScreenQR-BackTap.shortcut`](mobile/ios/shortcut/ScreenQR-BackTap.shortcut)).
   - Назначьте команду на **Касание задней панели (Back Tap)**: `Настройки → Универсальный доступ → Касание → Касание задней панели → Двойное/Тройное касание → ScreenQR`, на **Action Button** (iPhone 15 Pro / 16+) или в **Пункт управления iOS 18**.
   - Команда делает скриншот → распознаёт QR → копирует/открывает ссылку → **удаляет временный скриншот**, не засоряя Фотоплёнку.
2. **Мгновенный оффлайн PWA на экране «Домой»:**
   - Откройте **https://rozetkaaaa.github.io/ScreenQR/** в Safari → «Поделиться» → «На экран „Домой“». Работает в любом месте без ПК, поддерживает тёмную и светлую тему Quiet Glass и автоматически обновляется при выходе новых версий.
3. **Нативное SwiftUI-приложение + Share Extension + UpdateChecker (`v1.2.0`, `build 3`):**
   - Исходный код в стиле Apple HIG (`ultraThinMaterial`, SF Symbols) с Apple Vision (`VNDetectBarcodesRequest`), `AppIntents` и проверкой обновлений (`UpdateChecker.swift`) в [`mobile/ios/ScreenQR/`](mobile/ios/ScreenQR/) (генерация `.xcodeproj` через `xcodegen generate` из `project.yml`).

---

### Мобильный оффлайн PWA и привязка телефона

Работает **в 2 режимах** — глобально через GitHub Pages **и** локально через ваш ПК:

1. **Глобальный HTTPS PWA (работает везде — Wi-Fi, 4G, 5G, авиарежим после установки):**
   - Откройте на смартфоне **https://rozetkaaaa.github.io/ScreenQR/** (или отсканируйте QR во вкладке **«Настройки → Телефон»** на ПК).
   - Нажмите **«На экран Домой» / «Установить приложение»** — PWA (`sw.js` `v1.2.0`) кэширует декодер оффлайн, автоматически подстраивается под системную тему (`prefers-color-scheme` + ручной переключатель Dark/Light) и уведомляет о новых версиях.
2. **Локальная связка с ПК (`CompanionServer`, порт `18742`):**
   - В трее ScreenQR нажмите **«Подключить телефон (QR)»** (или запустите `screenqr --serve-mobile`), переключитесь на локальный LAN QR и отсканируйте камерой телефона — отсканированные на телефоне QR можно отправлять в буфер обмена ПК в 1 нажатие.

---

## Умное распознавание 13 типов QR-кодов

| Тип (`PayloadKind`) | Примеры форматов | Действие по умолчанию |
| :--- | :--- | :--- |
| **`sbp`** | `https://qr.nspk.ru/...`, `sub.nspk.ru` | Открытие ссылки СБП / копирование |
| **`russian_bank`** | `ST00012\|Name=...\|Sum=...\|Purpose=...` (ГОСТ Р 56042) | Разбор получателя, суммы в рублях и назначения платежа |
| **`wifi`** | `WIFI:T:WPA;S:Office;P:Secret;H:false;;` | 1-клик подключение (`netsh` / `networksetup` / `nmcli`) + скрытие/показ пароля |
| **`otp`** | `otpauth://totp/...`, `otpauth://hotp/...` | **Маскирование секрета** (`••••`), по умолчанию **не сохраняется в историю** |
| **`url`** | `https://...`, `http://...` | Проверка щитом безопасности + открытие в браузере |
| **`messenger`** | `t.me`, `tg://`, `wa.me`, `whatsapp://`, `vk.com` | Переход в Telegram / WhatsApp / VK |
| **`crypto`** | `bitcoin:`, `ethereum:`, `ton://`, `tron:` | Показ сети/адреса и копирование |
| **`vcard`** | `BEGIN:VCARD` / `MECARD:` | Извлечение имени, телефона, email, компании |
| **`email`** | `mailto:...`, `MATMSG:...`, обычный email | Открытие почтового клиента |
| **`phone`** | `tel:+7...` | Звонок / копирование номера |
| **`sms`** | `SMSTO:...`, `sms:...` | Копирование / открытие SMS |
| **`geo`** | `geo:55.7558,37.6173` | Открытие координат на карте |
| **`text`** | Любой текст, UTF-8 / кириллица | Копирование в буфер обмена |

---

## Щит безопасности и приватность / Security Shield & Privacy

Перед открытием любого URL модуль `screenqr.core.payload.assess_url_risk` автоматически классифицирует риск (`safe` / `caution` / `danger`) и **блокирует авто-открытие** опасных ссылок:

- **`danger` (Заблокировано по умолчанию):**
  - Исполняемые и инъекционные схемы: `javascript:`, `vbscript:`, `data:`, `file://`, `ms-msdt:`, `shell:`, `cmd:`.
  - Прямые ссылки на исполняемые/установочные файлы: `.exe`, `.bat`, `.cmd`, `.scr`, `.msi`, `.apk`, `.ps1`, `.vbs`, `.hta`, `.dmg`, `.pkg`, `.sh`, `.appimage`.
  - Нешифрованный `http://` с признаками фишинга/авторизации (`login`, `auth`, `bank`, `pay`, `sber`, `tinkoff`, `gosuslugi`, `wallet`, `password`).
- **`caution` (Предупреждение в HUD):**
  - Интернационализированные домены с Punycode (`xn--` — защита от IDN-омографов).
  - Прямой IP-адрес вместо доменного имени (`http://198.51.100.10/...`).
  - Сокращатели ссылок (`bit.ly`, `tinyurl.com`, `clck.ru`, `vk.cc`, `t.co` и др.), скрывающие конечный адрес.
- **Приватность и безопасность обновлений:**
  - Кадры экрана живут только в оперативной памяти (RAM) на время одного сканирования, немедленно собираются GC и освобождаются через `trim_working_set()`.
  - Коды 2FA/OTP (`is_sensitive=True`) не попадают в SQLite-историю, если вы явно не включите `save_sensitive_history` в настройках.
  - Все системные команды подключения Wi-Fi и автозапуска используют безопасную передачу аргументов без `shell=True`.
  - Автообновлятор принимает только `https://`-ссылки (и loopback в тестах), строго проверяет SHA-256 каждого артефакта и откатывается к `.bak` при любом сбое запуска новой версии.

---

## Справочник CLI / CLI Reference

Запуск из исходников (`python -m screenqr ...`) или через собранный `ScreenQR.exe`:

| Флаг | Описание |
| :--- | :--- |
| `--tray` *(по умолчанию)* | Запуск в системном трее с глобальными горячими клавишами, фоновой проверкой обновлений, `BELOW_NORMAL` приоритетом и защитой от дублей (`SingleInstanceGuard`) |
| `--ensure-running` | Идемпотентный запуск для 5-минутного watchdog: поднимает трей-демон, если ScreenQR не запущен; если другой экземпляр уже работает — мгновенно и тихо выходит с кодом `0` **без** запуска сканирования |
| `--test-qr` | Открыть встроенное тестовое окно Quiet Glass с 2 QR-кодами (URL + тёмный инвертированный Wi-Fi) для проверки хоткеев за 10 секунд |
| `--scan-now [--json]` | Мгновенно выполнить скан экрана (будит запущенный демон через IPC, либо выводит JSON при `--json`) |
| `--snip` | Запустить замороженное выделение области экрана (`RegionSnipOverlay`) |
| `--headless-scan <path> [--json]` | Декодировать QR из файла изображения без GUI (удобно для скриптов и CI) |
| `--check-update [--manifest-url URL] [--json]` | Проверить наличие новой версии через GitHub Pages `version.json` (с резервным переключением на GitHub Releases API) |
| `--apply-update [--manifest-url URL] [--dry-run] [--json]` | Скачать, проверить по SHA-256 и применить доступное обновление (с `--dry-run` показывает план подмены без изменения файлов) |
| `--benchmark [--iterations N]` | Замер реальной скорости захвата экрана и декодирования синтетического 1080p QR |
| `--self-test [--json]` | Встроенная самодиагностика (генерация синтетического QR → декодирование → парсинг → щит безопасности) |
| `--install-autostart [--dry-run] [--no-watchdog]` | Включить автозапуск текущей ОС (включая 5-минутный watchdog `--ensure-running` на Windows, с поддержкой `--dry-run`) |
| `--uninstall-autostart [--dry-run]` | Отключить автозапуск текущей ОС |
| `--autostart-status [--json]` | Показать статус и механизм автозапуска текущей ОС |
| `--serve-mobile [--port N] [--pwa-dir PATH]` | Запустить локальный LAN-сервер `CompanionServer` для мобильного PWA |
| `--version` (`-V`) | Вывести версию ScreenQR (`ScreenQR 1.2.0`) |

---

## Сборка Standalone EXE и тесты

```powershell
# 1. Установка зависимостей для разработки:
.venv\Scripts\python.exe -m pip install -e "./desktop[dev]"

# 2. Прогон полного набора unit и integration тестов (включая theme, memory/lazy-cv2, watchdog и OTA):
.venv\Scripts\python.exe -m pytest -v

# 3. Самодиагностика, бенчмарк и проверка обновлений:
.venv\Scripts\python.exe -m screenqr --self-test
.venv\Scripts\python.exe -m screenqr --benchmark
.venv\Scripts\python.exe -m screenqr --check-update --json

# 4. Генерация Quiet Glass иконок (.ico + 512px .png) без пересборки EXE:
.venv\Scripts\python.exe installers\windows\build_exe.py --icon-only

# 5. Сборка облегчённого автономного Windows EXE (windowed/noconsole + Quiet Glass .ico + встроенный mobile/pwa):
.venv\Scripts\python.exe installers\windows\build_exe.py --mode onefile

# 6. Быстрая проверка собранного бинарника:
.\dist\ScreenQR.exe --version
.\dist\ScreenQR.exe --self-test
```

Подробное описание архитектуры, дизайн-системы Quiet Glass, low-RAM/zero-CPU рантайма, всегда-активной персистентности, конвейера задержек, системы OTA-обновлений и модели безопасности см. в [`ARCHITECTURE.md`](ARCHITECTURE.md) и [`DESIGN_SYSTEM.md`](DESIGN_SYSTEM.md).
