/* ScreenQR PWA — 100% Offline Multi-Pass QR Scanner, Payload Intelligence & Companion Link */
'use strict';

(() => {
  const APP_VERSION = '1.2.2';
  const RELEASES_FALLBACK_URL = 'https://github.com/rozetkaaaa/ScreenQR/releases/latest';
  const IOS_SHORTCUT_FALLBACK_URL = 'https://rozetkaaaa.github.io/ScreenQR/ios/ScreenQR-BackTap.shortcut';
  const VERSION_MANIFEST_URL = './version.json';
  const STORAGE_LANG_KEY = 'screenqr_lang';
  const STORAGE_THEME_KEY = 'screenqr_theme';
  const STORAGE_HISTORY_KEY = 'screenqr_history_v1';
  const SHARE_CACHE_NAME = 'screenqr-share-inbox-v1';
  const SHARED_IMAGE_PATH = '/__screenqr_shared_image__';
  const SHARED_META_PATH = '/__screenqr_shared_meta__';
  const MAX_HISTORY_ITEMS = 100;

  // =========================================================================
  // 1. Localization (Auto-detect navigator.language + ?lang= override, EN default for non-RU)
  // =========================================================================

  const I18N = {
    ru: {
      page_title: 'ScreenQR — Сканер QR с экрана',
      badge_local: '100% локально',
      badge_pc_linked: 'ПК',
      btn_install: 'Установить',
      btn_guide: 'iOS / Android',
      btn_history: 'История',
      btn_open_history_aria: 'История сканирований',
      btn_open_guide_aria: 'Инструкция iOS и Android',
      theme_to_light: 'Переключить на светлую тему',
      theme_to_dark: 'Переключить на тёмную тему',
      latency_unit: 'мс',
      hero_title: 'Сканируйте любые QR-коды с экрана офлайн',
      hero_sub: '100% на устройстве · скриншоты, буфер, экран и камера',
      drop_hero_title: 'Выбрать скриншот или вставить',
      drop_hero_hint: 'PNG, JPG, WebP · перетащите сюда, Ctrl+V или «Поделиться»',
      action_pick_file: 'Выбрать скриншот',
      action_pick_file_hint: 'PNG, JPG, WebP из галереи',
      action_paste: 'Вставить из буфера (Ctrl+V)',
      action_paste_short: 'Вставить',
      action_paste_hint: 'Мгновенно из буфера обмена',
      action_screen: 'Захват экрана',
      action_screen_short: 'Экран',
      action_screen_hint: 'Окно или вкладка в реальном времени',
      action_screen_unavail: 'См. гид iOS / Android',
      action_camera: 'Камера',
      action_camera_short: 'Камера',
      action_camera_hint: 'Живой автофокус и мульти-QR',
      drop_zone_text: 'Перетащите скриншот сюда, нажмите Ctrl+V или используйте «Поделиться → ScreenQR»',
      drop_release: 'Отпустите скриншот для сканирования',
      privacy_short: 'Обработка 100% на устройстве',
      live_camera_title: 'Сканирование с камеры',
      live_screen_title: 'Захват экрана в реальном времени',
      live_searching: 'Поиск QR-кода…',
      btn_snap_now: 'Снять кадр',
      btn_torch: 'Фонарик',
      btn_switch_cam: 'Камера',
      btn_close: 'Закрыть',
      btn_clear: 'Очистить',
      shield_title: 'Щит безопасности ScreenQR',
      sbp_mark: 'СБП',
      sbp_badge_desc: 'Система быстрых платежей ЦБ РФ (НСПК)',
      bank_badge_desc: 'Банковские реквизиты (ГОСТ Р 56042)',
      label_raw: 'Содержимое QR',
      btn_reveal: 'Показать секрет',
      btn_hide: 'Скрыть секрет',
      danger_confirm_label: 'Я понимаю риск и хочу разблокировать переход',
      btn_copy: 'Копировать',
      btn_copied: 'Скопировано!',
      btn_send_pc: 'Отправить на ПК',
      btn_share: 'Поделиться',
      empty_qr_title: 'QR-код не найден',
      empty_qr_desc: 'Попробуйте обрезать скриншот ближе к коду или выбрать другое изображение.',
      btn_try_another: 'Выбрать другой скриншот',
      footer_privacy: 'Локально в браузере (BarcodeDetector + jsQR) · работает офлайн',
      history_title: 'История сканирований',
      history_search_ph: 'Поиск по истории…',
      btn_clear_unpinned: 'Очистить',
      history_empty: 'История пуста. Секретные 2FA/OTP коды не сохраняются ради приватности.',
      guide_title: 'Мгновенный запуск на телефоне и ПК',
      tab_desktop: 'ПК / ChromeOS',
      guide_and_1_t: 'Установите ScreenQR как приложение (PWA)',
      guide_and_1_d: 'В Chrome нажмите меню ⋮ → «Установить приложение» (или кнопку ниже). ScreenQR заработает полностью офлайн.',
      guide_and_2_t: 'Сканируйте любой скриншот через «Поделиться»',
      guide_and_2_d: 'Сделайте скриншот экрана → нажмите «Поделиться» → выберите <b>ScreenQR</b>. Приложение мгновенно откроется и расшифрует все QR-коды на снимке без интернета!',
      guide_and_3_t: 'Хотите сканировать вообще без скриншотов?',
      guide_and_3_d: 'Нативное Android-приложение ScreenQR добавляет плитку в шторку быстрых настроек и скан по кнопкам громкости — работает в один тап поверх любых приложений.',
      btn_install_now: 'Установить ScreenQR сейчас',
      guide_ios_1_t: 'Добавьте на экран «Домой» в Safari',
      guide_ios_1_d: 'Нажмите «Поделиться» (квадрат со стрелкой вверх) → «На экран «Домой»» → «Добавить». Приложение будет работать 100% офлайн.',
      guide_ios_2_t: 'Двойной стук по задней крышке (Back Tap)',
      guide_ios_2_d: 'Установите быструю команду <code>ScreenQR-BackTap.shortcut</code>, затем откройте: <b>Настройки → Универсальный доступ → Касание → Касание задней панели → Двойное касание → ScreenQR</b>. Работает навсегда, даже после перезагрузки iPhone!',
      guide_ios_3_t: 'Кнопка действия (iPhone 15 Pro / 16+) и Пункт управления',
      guide_ios_3_d: 'Назначьте быструю команду ScreenQR на кнопку действия или добавьте плитку в Пункт управления iOS 18 для сканирования экрана за 0.4 секунды.',
      guide_desk_1_t: 'Молниеносная вставка (Ctrl+V / Cmd+V)',
      guide_desk_1_d: 'Сделайте снимок области экрана в буфер обмена и просто нажмите <code>Ctrl+V</code> (или <code>⌘V</code>) в любом месте этого окна.',
      guide_desk_2_t: 'Прямой захват окна или экрана',
      guide_desk_2_d: 'Нажмите «Экран» — выберите нужное окно, и ScreenQR автоматически найдёт QR-код в реальном времени.',
      guide_desk_3_t: 'Связка с десктопным ScreenQR',
      guide_desk_3_d: 'Если PWA открыт через CompanionServer с вашего ПК, появится кнопка «Отправить на ПК» для мгновенной передачи QR в буфер обмена компьютера.',
      risk_safe: 'Безопасно',
      risk_caution: 'Внимание',
      risk_danger: 'Опасно',
      toast_copied: 'Скопировано в буфер обмена',
      toast_copy_fail: 'Не удалось скопировать — выделите текст вручную',
      toast_sent_pc: 'Отправлено в буфер обмена ПК!',
      toast_sent_pc_fail: 'Не удалось отправить на ПК',
      toast_paste_hint: 'Нажмите Ctrl+V (⌘V) чтобы вставить скриншот из буфера',
      toast_paste_empty: 'В буфере обмена нет изображения',
      toast_screen_unavail: 'Захват экрана не поддерживается этим браузером. Используйте «Поделиться» или iOS Back Tap.',
      toast_camera_denied: 'Нет доступа к камере. Проверьте разрешения браузера.',
      toast_screen_denied: 'Захват экрана отменён',
      toast_image_error: 'Не удалось прочитать изображение',
      toast_shared_loaded: 'Скриншот получен из Share Sheet',
      toast_found_n: 'Найдено QR-кодов: {n}',
      toast_history_cleared: 'Незакреплённая история очищена',
      pin: 'Закрепить',
      unpin: 'Открепить',
      del: 'Удалить',
      open: 'Открыть',
      reveal_short: 'Показать',
      hide_short: 'Скрыть',
      copy_pass: 'Пароль',
      kind_url: 'Ссылка',
      kind_wifi: 'Wi-Fi',
      kind_sbp: 'СБП',
      kind_russian_bank: 'Банк РФ',
      kind_otp: '2FA / OTP',
      kind_vcard: 'Контакт',
      kind_email: 'Email',
      kind_phone: 'Телефон',
      kind_sms: 'SMS',
      kind_geo: 'Геопозиция',
      kind_messenger: 'Мессенджер',
      kind_crypto: 'Крипто',
      kind_text: 'Текст',
      fld_ssid: 'Сеть (SSID)',
      fld_password: 'Пароль',
      fld_security: 'Шифрование',
      fld_hidden: 'Скрытая сеть',
      fld_yes: 'Да',
      fld_no: 'Нет',
      fld_recipient: 'Получатель',
      fld_amount: 'Сумма',
      fld_purpose: 'Назначение',
      fld_bank: 'Банк',
      fld_account: 'Счёт',
      fld_inn: 'ИНН',
      fld_bic: 'БИК',
      fld_issuer: 'Сервис',
      fld_otp_type: 'Тип',
      fld_secret: 'Секрет',
      fld_privacy_note: 'Приватность',
      fld_otp_not_saved: 'Не сохраняется в историю',
      fld_platform: 'Платформа',
      fld_target: 'Контакт / канал',
      fld_network: 'Сеть',
      fld_address: 'Адрес',
      fld_name: 'Имя',
      fld_phone: 'Телефон',
      fld_email: 'Email',
      fld_org: 'Организация',
      fld_subject: 'Тема',
      fld_body: 'Сообщение',
      fld_coords: 'Координаты',
      fld_host: 'Домен',
      fld_bank_id: 'ID банка',
      footer_updates: `Обновления и загрузки (v${APP_VERSION})`,
      footer_built_by: 'Автор: Аслан Гомма',
      release_modal_title: `ScreenQR v${APP_VERSION} — Обновления и загрузки`,
      update_status_idle: 'Автообновление включено',
      update_status_checking: 'Проверка обновлений…',
      update_status_latest: 'Установлена последняя версия',
      update_status_available: 'Доступна новая версия v{v}',
      update_status_offline: 'Офлайн-режим (проверка недоступна)',
      btn_check_updates: 'Проверить',
      release_notes_label: 'Что нового',
      release_downloads_label: 'Приложения для всех устройств',
      btn_open_releases: 'Все релизы на GitHub',
      btn_update_now: 'Обновить сейчас',
      update_banner_text: 'Доступна новая версия ScreenQR — Обновить',
      update_banner_text_ver: 'Доступна новая версия ScreenQR v{v} — Обновить',
      btn_update_reload: 'Обновить',
      btn_update_details: 'Подробнее',
      dl_windows: 'Windows (EXE)',
      dl_macos: 'macOS (Universal)',
      dl_linux: 'Linux (tar.gz)',
      dl_android: 'Android (APK)',
      dl_ios: 'iOS Back-Tap (.shortcut)',
      toast_up_to_date: 'У вас уже актуальная версия ScreenQR',
      toast_update_ready: 'Обновление готово — нажмите «Обновить»',
    },
    en: {
      page_title: 'ScreenQR — On-Screen QR Scanner',
      badge_local: '100% local',
      badge_pc_linked: 'PC',
      btn_install: 'Install',
      btn_guide: 'iOS / Android',
      btn_history: 'History',
      btn_open_history_aria: 'Scan history',
      btn_open_guide_aria: 'iOS & Android setup guide',
      theme_to_light: 'Switch to light theme',
      theme_to_dark: 'Switch to dark theme',
      latency_unit: 'ms',
      hero_title: 'Scan Any On-Screen QR Code Offline',
      hero_sub: '100% on-device · screenshots, clipboard, screen & camera',
      drop_hero_title: 'Pick a screenshot or paste',
      drop_hero_hint: 'PNG, JPG, WebP · drop file, Ctrl+V or Share Sheet',
      action_pick_file: 'Choose screenshot',
      action_pick_file_hint: 'PNG, JPG, WebP from gallery',
      action_paste: 'Paste from clipboard (Ctrl+V)',
      action_paste_short: 'Paste',
      action_paste_hint: 'Instant clipboard image decode',
      action_screen: 'Screen capture',
      action_screen_short: 'Screen',
      action_screen_hint: 'Live window or tab capture',
      action_screen_unavail: 'See iOS / Android guide',
      action_camera: 'Camera',
      action_camera_short: 'Camera',
      action_camera_hint: 'Live autofocus & multi-QR',
      drop_zone_text: 'Drop a screenshot here, press Ctrl+V, or use “Share → ScreenQR”',
      drop_release: 'Drop screenshot to scan',
      privacy_short: '100% on-device decoding',
      live_camera_title: 'Live Camera Scan',
      live_screen_title: 'Live Screen Capture',
      live_searching: 'Looking for QR codes…',
      btn_snap_now: 'Capture frame',
      btn_torch: 'Torch',
      btn_switch_cam: 'Flip',
      btn_close: 'Close',
      btn_clear: 'Clear',
      shield_title: 'ScreenQR Security Shield',
      sbp_mark: 'SBP',
      sbp_badge_desc: 'Faster Payments System (SBP / NSPK)',
      bank_badge_desc: 'Russian Bank Payment Details (GOST R 56042)',
      label_raw: 'Raw QR Payload',
      btn_reveal: 'Reveal secret',
      btn_hide: 'Hide secret',
      danger_confirm_label: 'I understand the risk and want to unlock opening',
      btn_copy: 'Copy',
      btn_copied: 'Copied!',
      btn_send_pc: 'Send to PC',
      btn_share: 'Share',
      empty_qr_title: 'No QR code found',
      empty_qr_desc: 'Try cropping closer to the QR code or selecting another screenshot.',
      btn_try_another: 'Pick another screenshot',
      footer_privacy: 'Runs locally in your browser (BarcodeDetector + jsQR) · works offline',
      history_title: 'Scan History',
      history_search_ph: 'Search history…',
      btn_clear_unpinned: 'Clear',
      history_empty: 'No scans yet. Sensitive 2FA/OTP secrets are never stored in history.',
      guide_title: 'Instant Mobile & Desktop Setup',
      tab_desktop: 'PC / ChromeOS',
      guide_and_1_t: 'Install ScreenQR as an offline PWA',
      guide_and_1_d: 'In Chrome tap menu ⋮ → “Install app” (or tap the button below). ScreenQR works 100% offline.',
      guide_and_2_t: 'Scan any screenshot via Android Share Sheet',
      guide_and_2_d: 'Take a screenshot → tap Share → choose <b>ScreenQR</b>. The app opens immediately and decodes all QR codes offline!',
      guide_and_3_t: 'Want zero-screenshot 1-tap screen scanning?',
      guide_and_3_d: 'The native Android ScreenQR app adds a Quick Settings Tile and optional Volume-chord trigger that scans over any app.',
      btn_install_now: 'Install ScreenQR Now',
      guide_ios_1_t: 'Add to Home Screen in Safari',
      guide_ios_1_d: 'Tap Share → “Add to Home Screen” → Add. Works completely offline.',
      guide_ios_2_t: 'Double-tap the back of your iPhone (Back Tap)',
      guide_ios_2_d: 'Install <code>ScreenQR-BackTap.shortcut</code>, then go to: <b>Settings → Accessibility → Touch → Back Tap → Double Tap → ScreenQR</b>. Survives every reboot forever!',
      guide_ios_3_t: 'Action Button (iPhone 15 Pro / 16+) & Control Center',
      guide_ios_3_d: 'Bind the ScreenQR shortcut to the Action Button or iOS 18 Control Center for 0.4s on-screen scanning.',
      guide_desk_1_t: 'Instant clipboard paste (Ctrl+V / Cmd+V)',
      guide_desk_1_d: 'Copy any screen snip to clipboard and press <code>Ctrl+V</code> (or <code>⌘V</code>) anywhere on this page.',
      guide_desk_2_t: 'Direct window or screen capture',
      guide_desk_2_d: 'Click “Screen” to pick a window or display — ScreenQR detects QR codes live.',
      guide_desk_3_t: 'Desktop Companion link',
      guide_desk_3_d: 'When opened from desktop ScreenQR CompanionServer, a “Send to PC” button appears to push scanned QR text straight to your PC clipboard.',
      risk_safe: 'Safe',
      risk_caution: 'Caution',
      risk_danger: 'Danger',
      toast_copied: 'Copied to clipboard',
      toast_copy_fail: 'Could not copy — please select manually',
      toast_sent_pc: 'Sent to PC clipboard!',
      toast_sent_pc_fail: 'Failed to send to PC',
      toast_paste_hint: 'Press Ctrl+V (⌘V) to paste a screenshot from clipboard',
      toast_paste_empty: 'No image found in clipboard',
      toast_screen_unavail: 'Screen capture is unavailable in this browser. Use Share Sheet or iOS Back Tap.',
      toast_camera_denied: 'Camera access denied. Check browser permissions.',
      toast_screen_denied: 'Screen capture cancelled',
      toast_image_error: 'Could not load image',
      toast_shared_loaded: 'Screenshot received from Share Sheet',
      toast_found_n: 'Found {n} QR codes',
      toast_history_cleared: 'Unpinned history cleared',
      pin: 'Pin',
      unpin: 'Unpin',
      del: 'Delete',
      open: 'Open',
      reveal_short: 'Reveal',
      hide_short: 'Hide',
      copy_pass: 'Password',
      kind_url: 'URL',
      kind_wifi: 'Wi-Fi',
      kind_sbp: 'SBP',
      kind_russian_bank: 'RU Bank',
      kind_otp: '2FA / OTP',
      kind_vcard: 'Contact',
      kind_email: 'Email',
      kind_phone: 'Phone',
      kind_sms: 'SMS',
      kind_geo: 'Location',
      kind_messenger: 'Messenger',
      kind_crypto: 'Crypto',
      kind_text: 'Text',
      fld_ssid: 'Network (SSID)',
      fld_password: 'Password',
      fld_security: 'Security',
      fld_hidden: 'Hidden',
      fld_yes: 'Yes',
      fld_no: 'No',
      fld_recipient: 'Recipient',
      fld_amount: 'Amount',
      fld_purpose: 'Purpose',
      fld_bank: 'Bank',
      fld_account: 'Account',
      fld_inn: 'Tax ID (INN)',
      fld_bic: 'BIC',
      fld_issuer: 'Issuer',
      fld_otp_type: 'Type',
      fld_secret: 'Secret',
      fld_privacy_note: 'Privacy',
      fld_otp_not_saved: 'Never saved to history',
      fld_platform: 'Platform',
      fld_target: 'Target',
      fld_network: 'Network',
      fld_address: 'Address',
      fld_name: 'Name',
      fld_phone: 'Phone',
      fld_email: 'Email',
      fld_org: 'Organization',
      fld_subject: 'Subject',
      fld_body: 'Message',
      fld_coords: 'Coordinates',
      fld_host: 'Host',
      fld_bank_id: 'Bank ID',
      footer_updates: `Updates & Downloads (v${APP_VERSION})`,
      footer_built_by: 'Built by Aslan Gomma',
      release_modal_title: `ScreenQR v${APP_VERSION} — Updates & Downloads`,
      update_status_idle: 'Auto-update active',
      update_status_checking: 'Checking for updates…',
      update_status_latest: 'You are on the latest version',
      update_status_available: 'New version v{v} available',
      update_status_offline: 'Offline mode (update check paused)',
      btn_check_updates: 'Check now',
      release_notes_label: "What's new",
      release_downloads_label: 'Apps for all devices',
      btn_open_releases: 'All GitHub Releases',
      btn_update_now: 'Update now',
      update_banner_text: 'New ScreenQR version available — Update',
      update_banner_text_ver: 'New ScreenQR v{v} available — Update',
      btn_update_reload: 'Update',
      btn_update_details: 'Details',
      dl_windows: 'Windows (EXE)',
      dl_macos: 'macOS (Universal)',
      dl_linux: 'Linux (tar.gz)',
      dl_android: 'Android (APK)',
      dl_ios: 'iOS Back-Tap (.shortcut)',
      toast_up_to_date: 'ScreenQR is already up to date',
      toast_update_ready: 'Update ready — tap Update to reload',
    },
  };

  let currentLang = (() => {
    try {
      const urlLang = (new URLSearchParams(window.location.search).get('lang') || '').toLowerCase().trim();
      if (urlLang === 'en' || urlLang === 'ru') return urlLang;
    } catch (_) {}
    try {
      const saved = localStorage.getItem(STORAGE_LANG_KEY);
      if (saved === 'en' || saved === 'ru') return saved;
    } catch (_) {}
    try {
      const langs = Array.isArray(navigator.languages) && navigator.languages.length
        ? navigator.languages
        : [navigator.language || 'en'];
      const primary = String(langs[0] || 'en').toLowerCase();
      return primary.startsWith('ru') ? 'ru' : 'en';
    } catch (_) {}
    return 'en';
  })();

  function t(key, vars) {
    const dict = I18N[currentLang] || I18N.ru;
    let str = dict[key] !== undefined ? dict[key] : (I18N.ru[key] || key);
    if (vars) {
      for (const [k, v] of Object.entries(vars)) {
        str = str.replace(new RegExp(`\\{${k}\\}`, 'g'), String(v));
      }
    }
    return str;
  }

  function pick(lang, ru, en) {
    return lang === 'en' ? en : ru;
  }

  // =========================================================================
  // 1b. Quiet Glass Dark / Light Theme Switcher (prefers-color-scheme + localStorage)
  // =========================================================================

  function getSystemTheme() {
    try {
      if (window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches) {
        return 'light';
      }
    } catch (_) {}
    return 'dark';
  }

  function readSavedTheme() {
    try {
      const saved = localStorage.getItem(STORAGE_THEME_KEY);
      if (saved === 'dark' || saved === 'light') return saved;
    } catch (_) {}
    return null;
  }

  let currentTheme = readSavedTheme() || getSystemTheme();

  function updateThemeToggleUi() {
    const isLight = currentTheme === 'light';
    const sun = $('theme-icon-sun');
    const moon = $('theme-icon-moon');
    const btn = $('btn-theme-toggle');
    if (sun) sun.hidden = isLight;
    if (moon) moon.hidden = !isLight;
    if (btn) {
      const label = t(isLight ? 'theme_to_dark' : 'theme_to_light');
      btn.setAttribute('aria-label', label);
      btn.setAttribute('title', label);
    }
  }

  function applyTheme(theme, opts = {}) {
    currentTheme = theme === 'light' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', currentTheme);
    const meta = $('meta-theme-color');
    if (meta) {
      meta.setAttribute('content', currentTheme === 'light' ? '#F7F8FA' : '#0C0D10');
    }
    if (opts.persist) {
      try { localStorage.setItem(STORAGE_THEME_KEY, currentTheme); } catch (_) {}
    }
    updateThemeToggleUi();
    if (typeof state !== 'undefined' && state.sourceImage) {
      renderPreviewCanvas();
    }
    return currentTheme;
  }

  function initThemeWatcher() {
    try {
      if (!window.matchMedia) return;
      const mq = window.matchMedia('(prefers-color-scheme: light)');
      const onChange = (e) => {
        if (readSavedTheme()) return; // Respect manual override
        applyTheme(e.matches ? 'light' : 'dark', { persist: false });
      };
      if (typeof mq.addEventListener === 'function') {
        mq.addEventListener('change', onChange);
      } else if (typeof mq.addListener === 'function') {
        mq.addListener(onChange);
      }
    } catch (_) {}
  }

  // =========================================================================
  // 2. Payload Parser & Security Shield (matches desktop contracts.py / payload.py)
  // =========================================================================

  const DANGEROUS_SCHEMES = new Set([
    'javascript', 'vbscript', 'data', 'file', 'ms-msdt', 'shell', 'cmd',
  ]);

  const EXECUTABLE_EXTENSIONS = [
    '.exe', '.bat', '.cmd', '.scr', '.msi', '.apk', '.ps1',
    '.vbs', '.hta', '.com', '.pif', '.jar', '.dmg', '.pkg', '.sh', '.appimage',
  ];

  const AUTH_SUBSTR_KEYWORDS = [
    'login', 'signin', 'sign-in', 'log-in', 'oauth', 'password', 'passwd',
    'account', 'verify', 'payment', 'checkout', 'wallet', 'billing',
    'confirm', 'sber', 'tinkoff', 'gosuslugi',
  ];

  const AUTH_TOKEN_KEYWORDS = new Set([
    'auth', 'bank', 'pay', 'token', 'admin', 'sso', '2fa', 'otp', 'card', 'session',
  ]);

  const SHORTENER_HOSTS = new Set([
    'bit.ly', 'tinyurl.com', 't.co', 'goo.gl', 'clck.ru', 'rb.gy',
    'is.gd', 'cutt.ly', 'shorturl.at', 'ow.ly', 'buff.ly', 'vk.cc',
    'ya.cc', 'qps.ru', 'rebrand.ly',
  ]);

  const SBP_HOSTS = new Set(['qr.nspk.ru', 'sub.nspk.ru', 'web.qr.nspk.ru']);

  const MESSENGER_HOSTS = {
    't.me': 'Telegram',
    'telegram.me': 'Telegram',
    'telegram.dog': 'Telegram',
    'wa.me': 'WhatsApp',
    'api.whatsapp.com': 'WhatsApp',
    'chat.whatsapp.com': 'WhatsApp',
    'vk.com': 'VK',
    'm.vk.com': 'VK',
    'vk.me': 'VK',
  };

  const MESSENGER_SCHEMES = {
    tg: 'Telegram',
    whatsapp: 'WhatsApp',
    viber: 'Viber',
    signal: 'Signal',
  };

  const CRYPTO_SCHEMES = {
    bitcoin: 'Bitcoin',
    ethereum: 'Ethereum',
    ton: 'TON',
    tron: 'TRON',
    litecoin: 'Litecoin',
    solana: 'Solana',
    dogecoin: 'Dogecoin',
    bitcoincash: 'Bitcoin Cash',
    monero: 'Monero',
  };

  const RISK_ORDER = { safe: 0, caution: 1, danger: 2 };

  function escalateRisk(current, candidate) {
    return RISK_ORDER[candidate] > RISK_ORDER[current] ? candidate : current;
  }

  function truncate(str, limit = 64) {
    const clean = String(str || '').replace(/\s+/g, ' ').trim();
    if (clean.length <= limit) return clean;
    return clean.slice(0, limit - 1).trimEnd() + '…';
  }

  function formatKopecks(value, currency = 'RUB') {
    const raw = String(value || '').replace(/\s+/g, '').trim();
    if (!raw) return '';
    const upperCur = String(currency || 'RUB').toUpperCase();
    const symbol = (upperCur === 'RUB' || upperCur === 'RUR' || upperCur === '643' || upperCur === '') ? '₽' : upperCur;
    const num = (raw.includes('.') || raw.includes(','))
      ? Number.parseFloat(raw.replace(',', '.'))
      : Number.parseInt(raw, 10) / 100;
    if (!Number.isFinite(num)) return raw;
    const fixed = num.toFixed(2);
    const [whole, frac] = fixed.split('.');
    const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
    return `${grouped}.${frac} ${symbol}`;
  }

  function maskSecret(secret) {
    const clean = String(secret || '').trim();
    if (!clean) return '••••••••';
    if (clean.length >= 8) {
      return `${clean.slice(0, 2)}••••••${clean.slice(-2)}`;
    }
    return '••••••••';
  }

  function splitUnescaped(text, delimiter) {
    const parts = [];
    let buf = '';
    let escaped = false;
    for (let i = 0; i < text.length; i += 1) {
      const ch = text[i];
      if (escaped) {
        buf += '\\' + ch;
        escaped = false;
      } else if (ch === '\\') {
        escaped = true;
      } else if (ch === delimiter) {
        parts.push(buf);
        buf = '';
      } else {
        buf += ch;
      }
    }
    if (escaped) buf += '\\';
    parts.push(buf);
    return parts;
  }

  function splitFirstUnescaped(text, delimiter) {
    let escaped = false;
    for (let i = 0; i < text.length; i += 1) {
      const ch = text[i];
      if (escaped) {
        escaped = false;
      } else if (ch === '\\') {
        escaped = true;
      } else if (ch === delimiter) {
        return [text.slice(0, i), text.slice(i + 1)];
      }
    }
    return null;
  }

  function unescapeQrValue(value) {
    let out = '';
    for (let i = 0; i < value.length; i += 1) {
      const ch = value[i];
      if (ch === '\\' && i + 1 < value.length) {
        const nxt = value[i + 1];
        if ('\\;:,"'.includes(nxt)) {
          out += nxt;
          i += 1;
          continue;
        }
      }
      out += ch;
    }
    return out;
  }

  function isRawIp(hostname) {
    if (!hostname) return false;
    const host = hostname.replace(/^\[|\]$/g, '');
    // IPv4
    if (/^(\d{1,3}\.){3}\d{1,3}$/.test(host)) {
      return host.split('.').every((oct) => Number(oct) >= 0 && Number(oct) <= 255);
    }
    // IPv6
    if (host.includes(':') && /^[0-9a-fA-F:]+$/.test(host)) return true;
    // Decimal or hex integer IP obfuscation
    if (/^\d+$/.test(host)) return true;
    if (/^0x[0-9a-f]+$/i.test(host)) return true;
    return false;
  }

  function hasAuthKeywords(host, path, query) {
    const haystack = `${host}/${path}?${query}`.toLowerCase();
    const tokens = new Set(haystack.split(/[^a-z0-9]+/).filter(Boolean));
    for (const tk of tokens) {
      if (AUTH_TOKEN_KEYWORDS.has(tk)) return true;
    }
    const pq = `${path}?${query}`.toLowerCase();
    const hl = host.toLowerCase();
    for (const kw of AUTH_SUBSTR_KEYWORDS) {
      if (tokens.has(kw) || pq.includes(kw) || hl.includes(kw)) return true;
    }
    return false;
  }

  function safeDecodeURIComponent(val) {
    try {
      return decodeURIComponent(val);
    } catch (_) {
      return val;
    }
  }

  function assessUrlRisk(url, lang = currentLang) {
    const text = String(url || '').trim();
    if (!text) return { riskLevel: 'safe', riskReasons: [] };

    const parseTarget = /^www\.[A-Za-z0-9.\-]+\.[A-Za-z]{2,}(?:\/\S*)?$/i.test(text)
      ? `https://${text}`
      : text;

    const schemeMatch = parseTarget.match(/^([A-Za-z][A-Za-z0-9+.\-]*):/);
    const scheme = schemeMatch ? schemeMatch[1].toLowerCase() : '';

    if (scheme === 'javascript') {
      return {
        riskLevel: 'danger',
        riskReasons: [pick(lang,
          'Опасная схема javascript: — риск выполнения вредоносного кода',
          'Dangerous javascript: scheme — potential malicious code execution')],
      };
    }
    if (scheme === 'vbscript') {
      return {
        riskLevel: 'danger',
        riskReasons: [pick(lang,
          'Опасная схема vbscript: — риск выполнения скрипта',
          'Dangerous vbscript: scheme — potential script execution')],
      };
    }
    if (scheme === 'data') {
      return {
        riskLevel: 'danger',
        riskReasons: [pick(lang,
          'Опасная схема data: — встроенное содержимое может использоваться для фишинга',
          'Dangerous data: URI — embedded content may be used for phishing')],
      };
    }
    if (scheme === 'file') {
      return {
        riskLevel: 'danger',
        riskReasons: [pick(lang,
          'Локальная схема file:// — попытка открыть файл на устройстве',
          'Local file:// scheme — attempts to access local files on the device')],
      };
    }
    if (DANGEROUS_SCHEMES.has(scheme)) {
      return {
        riskLevel: 'danger',
        riskReasons: [pick(lang,
          `Опасная системная схема ${scheme}: — возможный запуск команд`,
          `Dangerous system scheme ${scheme}: — potential command execution`)],
      };
    }

    let parsed;
    try {
      parsed = new URL(parseTarget);
    } catch (_) {
      return {
        riskLevel: 'caution',
        riskReasons: [pick(lang,
          'Некорректный формат URL — проверьте адрес перед открытием',
          'Malformed URL syntax — inspect carefully before opening')],
      };
    }

    let risk = 'safe';
    const reasons = [];
    const hostname = (parsed.hostname || '').toLowerCase();
    const path = safeDecodeURIComponent(parsed.pathname || '');
    const query = safeDecodeURIComponent(parsed.search || '');

    // 1. Embedded credentials / '@' host spoofing
    if (parsed.username || parsed.password) {
      risk = escalateRisk(risk, 'danger');
      reasons.push(pick(lang,
        "URL содержит символ '@' (учётные данные в адресе) — частый приём фишинга",
        "URL embeds credentials with '@' — common phishing host-spoofing technique"));
    }

    // 2. Punycode / IDN homograph check
    if (hostname && hostname.split('.').some((lbl) => lbl.startsWith('xn--'))) {
      risk = escalateRisk(risk, 'caution');
      reasons.push(pick(lang,
        `Punycode-домен (${hostname}) — проверьте подмену похожих символов`,
        `Punycode/IDN domain (${hostname}) — check for homograph character spoofing`));
    }

    // 3. Raw IP host
    if (isRawIp(hostname)) {
      risk = escalateRisk(risk, 'caution');
      reasons.push(pick(lang,
        `Прямой IP-адрес (${hostname}) вместо доменного имени`,
        `Raw IP address (${hostname}) used instead of a domain name`));
    }

    // 4. Executable / installer extension in path or query
    const lowerPath = path.toLowerCase().replace(/\/+$/, '');
    let matchedExt = EXECUTABLE_EXTENSIONS.find((ext) => lowerPath.endsWith(ext)) || null;
    if (!matchedExt && parsed.searchParams) {
      for (const [, val] of parsed.searchParams.entries()) {
        const vlow = val.trim().toLowerCase();
        const found = EXECUTABLE_EXTENSIONS.find((ext) => vlow.endsWith(ext));
        if (found) {
          matchedExt = found;
          break;
        }
      }
    }
    if (matchedExt) {
      risk = escalateRisk(risk, 'danger');
      reasons.push(pick(lang,
        `Ссылка ведёт на исполняемый файл (${matchedExt}) — риск загрузки вредоносного ПО`,
        `Link points to an executable/installer (${matchedExt}) — malware download risk`));
    }

    // 5. Non-TLS HTTP with auth/payment keywords
    if (scheme === 'http' && !['localhost', '127.0.0.1', '[::1]', '::1'].includes(hostname)) {
      if (hasAuthKeywords(hostname, path, query)) {
        risk = escalateRisk(risk, 'danger');
        reasons.push(pick(lang,
          'Незащищённый HTTP со словами входа/оплаты — данные передаются без шифрования',
          'Unencrypted HTTP with login/payment keywords — credentials could be intercepted'));
      }
    }

    // 6. Known URL shorteners
    if (SHORTENER_HOSTS.has(hostname)) {
      risk = escalateRisk(risk, 'caution');
      reasons.push(pick(lang,
        `Сокращённая ссылка (${hostname}) — конечный адрес скрыт`,
        `Shortened URL (${hostname}) — final destination is hidden`));
    }

    // 7. Deeply nested subdomains
    if (hostname && !isRawIp(hostname) && hostname.split('.').length >= 5) {
      risk = escalateRisk(risk, 'caution');
      reasons.push(pick(lang,
        'Подозрительно глубокий поддомен — проверьте основной домен',
        'Suspiciously deep subdomain chain — verify the real root domain'));
    }

    return { riskLevel: risk, riskReasons: reasons };
  }

  function parseWifi(raw, text, lang) {
    const body = text.slice(5);
    const tokens = splitUnescaped(body, ';');
    const params = {};
    for (const token of tokens) {
      if (!token) continue;
      const pair = splitFirstUnescaped(token, ':');
      if (!pair) continue;
      params[pair[0].trim().toUpperCase()] = unescapeQrValue(pair[1]);
    }
    const ssid = params.S || '';
    const password = params.P || '';
    const rawSec = (params.T || '').trim();
    let security = 'WPA';
    if (!rawSec) {
      security = password ? 'WPA' : 'nopass';
    } else if (['nopass', 'none', 'open'].includes(rawSec.toLowerCase())) {
      security = 'nopass';
    } else {
      security = rawSec.toUpperCase();
    }
    const hidden = ['true', '1', 'yes'].includes((params.H || '').trim().toLowerCase());

    let secLabel = security === 'nopass'
      ? pick(lang, 'Открытая сеть', 'Open network')
      : `${security}${password ? pick(lang, ' · С паролем', ' · Password protected') : ''}`;
    if (hidden) secLabel += pick(lang, ' · Скрытая', ' · Hidden');

    return {
      kind: 'wifi',
      raw,
      title: ssid || 'Wi-Fi',
      subtitle: secLabel,
      primaryAction: password ? 'copy_wifi' : 'copy_text',
      primaryLabel: password
        ? pick(lang, 'Копировать пароль Wi-Fi', 'Copy Wi-Fi password')
        : pick(lang, 'Копировать данные Wi-Fi', 'Copy Wi-Fi details'),
      fields: { ssid, password, security, hidden: hidden ? 'true' : 'false' },
      riskLevel: 'safe',
      riskReasons: [],
      isSensitive: false,
    };
  }

  function parseOtp(raw, text, lang) {
    let parsed;
    try {
      parsed = new URL(text);
    } catch (_) {
      parsed = null;
    }
    let otpType = parsed ? (parsed.hostname || 'totp').toLowerCase() : 'totp';
    if (text.toLowerCase().startsWith('otpauth-migration:')) otpType = 'migration';

    const labelPath = parsed ? safeDecodeURIComponent(parsed.pathname.replace(/^\/+/, '')) : '';
    let labelIssuer = '';
    let account = labelPath;
    if (labelPath.includes(':')) {
      const idx = labelPath.indexOf(':');
      labelIssuer = labelPath.slice(0, idx).trim();
      account = labelPath.slice(idx + 1).trim();
    }

    const issuer = ((parsed && parsed.searchParams.get('issuer')) || labelIssuer || '').trim();
    const secretRaw = (parsed && parsed.searchParams.get('secret')) || '';
    const masked = maskSecret(secretRaw);
    const digits = (parsed && parsed.searchParams.get('digits')) || '6';
    const period = (parsed && parsed.searchParams.get('period')) || '30';
    const algorithm = ((parsed && parsed.searchParams.get('algorithm')) || 'SHA1').toUpperCase();

    const displayName = issuer || account || 'OTP';
    const secretNote = pick(lang, `Секрет скрыт (${masked})`, `Secret masked (${masked})`);

    return {
      kind: 'otp',
      raw,
      maskedRaw: raw.replace(/(secret=)([^&]+)/i, (_, p1, p2) => `${p1}${maskSecret(p2)}`),
      title: `2FA (${otpType.toUpperCase()}): ${displayName}`,
      subtitle: account && account !== displayName ? `${account} • ${secretNote}` : secretNote,
      primaryAction: 'copy_text',
      primaryLabel: pick(lang, 'Копировать OTP-ссылку', 'Copy OTP URI'),
      fields: {
        type: otpType.toUpperCase(),
        issuer,
        account,
        secret: secretRaw,
        secret_masked: masked,
        digits,
        period,
        algorithm,
      },
      riskLevel: 'safe',
      riskReasons: [],
      isSensitive: true,
    };
  }

  function parseRussianBank(raw, text, lang, delimiter) {
    const parts = text.split(delimiter);
    const header = (parts[0] || 'ST00012').trim();
    const kv = {};
    for (let i = 1; i < parts.length; i += 1) {
      const seg = parts[i];
      const eq = seg.indexOf('=');
      if (eq <= 0) continue;
      kv[seg.slice(0, eq).trim().toLowerCase()] = seg.slice(eq + 1).trim();
    }
    const name = kv.name || '';
    const sumRaw = kv.sum || '';
    const amount = sumRaw ? formatKopecks(sumRaw, 'RUB') : '';
    const purpose = kv.purpose || '';
    const bankName = kv.bankname || '';

    const fields = {
      standard: header,
      name,
      amount,
      purpose,
      bank_name: bankName,
      account: kv.personalacc || '',
      bic: kv.bic || '',
      inn: kv.payeeinn || '',
      kpp: kv.kpp || '',
    };

    const title = name
      ? pick(lang, `Платёж: ${truncate(name, 48)}`, `Bank Payment: ${truncate(name, 48)}`)
      : pick(lang, 'Банковский платёж (ГОСТ Р 56042)', 'Russian Bank Payment (GOST)');

    const subParts = [amount, purpose ? truncate(purpose, 52) : '', bankName].filter(Boolean);
    return {
      kind: 'russian_bank',
      raw,
      title,
      subtitle: subParts.slice(0, 2).join(' • ') || header,
      primaryAction: 'copy_text',
      primaryLabel: pick(lang, 'Копировать реквизиты', 'Copy payment details'),
      fields,
      riskLevel: 'safe',
      riskReasons: [],
      isSensitive: false,
    };
  }

  function parseSbp(raw, text, lang) {
    const parsed = new URL(text);
    const host = (parsed.hostname || '').toLowerCase();
    const sumRaw = parsed.searchParams.get('sum') || '';
    const currency = parsed.searchParams.get('cur') || 'RUB';
    const bankId = parsed.searchParams.get('bank') || '';
    const amount = sumRaw ? formatKopecks(sumRaw, currency) : '';
    const isSub = host === 'sub.nspk.ru' || host.startsWith('sub.');

    const assessed = assessUrlRisk(text, lang);
    let riskLevel = assessed.riskLevel;
    const riskReasons = [...assessed.riskReasons];
    if (parsed.protocol === 'http:') {
      riskLevel = escalateRisk(riskLevel, 'caution');
      riskReasons.push(pick(lang,
        'Ссылка СБП использует HTTP вместо HTTPS',
        'SBP link uses HTTP instead of HTTPS'));
    }

    const fallbackTitle = isSub
      ? pick(lang, 'Подписка СБП (НСПК)', 'SBP Subscription (NSPK)')
      : pick(lang, 'Оплата по СБП (НСПК)', 'SBP Payment (NSPK)');

    return {
      kind: 'sbp',
      raw,
      title: amount || fallbackTitle,
      subtitle: amount ? `${host} · ${isSub ? pick(lang, 'Подписка СБП', 'SBP Subscription') : pick(lang, 'Оплата по СБП', 'SBP Payment')}` : host,
      primaryAction: 'open_sbp',
      primaryLabel: pick(lang, 'Открыть платёж СБП', 'Open SBP payment'),
      fields: { url: text, host, amount, bank_id: bankId },
      riskLevel,
      riskReasons,
      isSensitive: false,
    };
  }

  function parseMessenger(raw, text, lang, platform) {
    let parsed = null;
    try { parsed = new URL(text); } catch (_) {}
    const scheme = parsed ? parsed.protocol.replace(/:$/, '').toLowerCase() : '';
    let target = '';
    if (parsed && (scheme === 'http' || scheme === 'https')) {
      const pathClean = parsed.pathname.replace(/^\/+|\/+$/g, '');
      if (platform === 'Telegram' && pathClean) {
        const first = pathClean.split('/')[0];
        target = first.startsWith('+') ? first : `@${first.replace(/^@/, '')}`;
      } else if (platform === 'WhatsApp') {
        if (pathClean && /^\+?\d+$/.test(pathClean)) {
          target = `+${pathClean.replace(/^\+/, '')}`;
        } else {
          target = parsed.searchParams.get('phone') || pathClean;
        }
      } else {
        target = pathClean;
      }
    } else if (parsed && scheme === 'tg') {
      const domain = parsed.searchParams.get('domain');
      if (domain) target = `@${domain.replace(/^@/, '')}`;
      else if (parsed.searchParams.get('invite')) target = pick(lang, 'Приглашение', 'Invite link');
      else target = parsed.hostname || parsed.pathname.replace(/^\/+/, '');
    } else if (parsed) {
      target = parsed.searchParams.get('phone') || parsed.hostname || parsed.pathname.replace(/^\/+/, '');
    }

    const assessed = (scheme === 'http' || scheme === 'https')
      ? assessUrlRisk(text, lang)
      : { riskLevel: 'safe', riskReasons: [] };

    return {
      kind: 'messenger',
      raw,
      title: target ? `${platform}: ${target}` : platform,
      subtitle: truncate(text, 64),
      primaryAction: 'open_messenger',
      primaryLabel: pick(lang, `Открыть в ${platform}`, `Open in ${platform}`),
      fields: { platform, target, url: text },
      riskLevel: assessed.riskLevel,
      riskReasons: assessed.riskReasons,
      isSensitive: false,
    };
  }

  function parseCrypto(raw, text, lang, scheme, network) {
    const rest = text.slice(scheme.length + 1).replace(/^\/\//, '');
    const [addrPart, queryPart = ''] = rest.split('?');
    const address = addrPart.replace(/^transfer\//i, '').trim();
    const params = new URLSearchParams(queryPart);
    const amount = params.get('amount') || params.get('value') || '';

    return {
      kind: 'crypto',
      raw,
      title: `${network}: ${truncate(address || text, 30)}`,
      subtitle: amount ? `${amount} ${network}` : pick(lang, 'Криптокошелёк', 'Crypto wallet address'),
      primaryAction: 'copy_text',
      primaryLabel: pick(lang, 'Копировать адрес', 'Copy address'),
      fields: { network, address, amount },
      riskLevel: 'safe',
      riskReasons: [],
      isSensitive: false,
    };
  }

  function parseVcard(raw, text, lang) {
    const fields = {};
    if (/^MECARD:/i.test(text)) {
      const tokens = splitUnescaped(text.slice(7), ';');
      for (const tok of tokens) {
        const pair = splitFirstUnescaped(tok, ':');
        if (!pair) continue;
        const k = pair[0].trim().toUpperCase();
        const v = unescapeQrValue(pair[1]).trim();
        if (k === 'N' && v) fields.name = v.replace(/,/g, ' ').trim();
        else if (k === 'TEL' && v && !fields.phone) fields.phone = v;
        else if (k === 'EMAIL' && v && !fields.email) fields.email = v;
        else if (k === 'ORG' && v) fields.org = v;
        else if (k === 'URL' && v) fields.url = v;
      }
    } else {
      const lines = text.split(/\r?\n/);
      for (const line of lines) {
        const colon = line.indexOf(':');
        if (colon <= 0) continue;
        const key = line.slice(0, colon).split(';')[0].trim().toUpperCase();
        const val = line.slice(colon + 1).trim();
        if (!val) continue;
        if (key === 'FN') fields.name = val;
        else if (key === 'N' && !fields.name) fields.name = val.split(';').filter(Boolean).reverse().join(' ');
        else if (key === 'TEL' && !fields.phone) fields.phone = val;
        else if (key === 'EMAIL' && !fields.email) fields.email = val;
        else if (key === 'ORG') fields.org = val.replace(/;/g, ' ').trim();
        else if (key === 'URL') fields.url = val;
      }
    }

    const displayName = fields.name || fields.org || pick(lang, 'Контакт', 'Contact');
    const sub = [fields.phone, fields.email, fields.org].filter(Boolean).slice(0, 2).join(' • ');
    return {
      kind: 'vcard',
      raw,
      title: displayName,
      subtitle: sub || 'vCard',
      primaryAction: fields.phone ? 'call_phone' : 'copy_text',
      primaryLabel: fields.phone
        ? pick(lang, 'Позвонить контакту', 'Call contact')
        : pick(lang, 'Копировать контакт', 'Copy contact'),
      fields,
      riskLevel: 'safe',
      riskReasons: [],
      isSensitive: false,
    };
  }

  function parseEmail(raw, text, lang) {
    let address = '';
    let subject = '';
    let body = '';
    if (/^MATMSG:/i.test(text)) {
      const tokens = splitUnescaped(text.slice(7), ';');
      for (const tok of tokens) {
        const pair = splitFirstUnescaped(tok, ':');
        if (!pair) continue;
        const k = pair[0].trim().toUpperCase();
        const v = unescapeQrValue(pair[1]).trim();
        if (k === 'TO') address = v;
        else if (k === 'SUB') subject = v;
        else if (k === 'BODY') body = v;
      }
    } else if (/^mailto:/i.test(text)) {
      const rest = text.slice(7);
      const [addrPart, queryPart = ''] = rest.split('?');
      address = safeDecodeURIComponent(addrPart.trim());
      const params = new URLSearchParams(queryPart);
      subject = params.get('subject') || '';
      body = params.get('body') || '';
    } else {
      address = text.trim();
    }

    const mailtoUrl = `mailto:${address}${subject || body ? '?' + new URLSearchParams({ ...(subject ? { subject } : {}), ...(body ? { body } : {}) }).toString() : ''}`;
    return {
      kind: 'email',
      raw,
      title: address || 'Email',
      subtitle: subject ? truncate(subject, 56) : pick(lang, 'Электронная почта', 'Email address'),
      primaryAction: 'open_mailto',
      primaryLabel: pick(lang, 'Написать письмо', 'Compose email'),
      fields: { email: address, subject, body, url: mailtoUrl },
      riskLevel: 'safe',
      riskReasons: [],
      isSensitive: false,
    };
  }

  function parsePhone(raw, text, lang) {
    const number = text.replace(/^tel:/i, '').trim();
    return {
      kind: 'phone',
      raw,
      title: number || pick(lang, 'Телефон', 'Phone'),
      subtitle: pick(lang, 'Телефонный номер', 'Phone number'),
      primaryAction: 'call_phone',
      primaryLabel: pick(lang, 'Позвонить', 'Call number'),
      fields: { phone: number, url: `tel:${number}` },
      riskLevel: 'safe',
      riskReasons: [],
      isSensitive: false,
    };
  }

  function parseSms(raw, text, lang) {
    let phone = '';
    let body = '';
    if (/^SMSTO:/i.test(text)) {
      const rest = text.slice(6);
      const idx = rest.indexOf(':');
      if (idx >= 0) {
        phone = rest.slice(0, idx).trim();
        body = rest.slice(idx + 1).trim();
      } else {
        phone = rest.trim();
      }
    } else {
      const rest = text.replace(/^sms:/i, '');
      const [numPart, qPart = ''] = rest.split('?');
      phone = numPart.trim();
      const params = new URLSearchParams(qPart);
      body = params.get('body') || '';
    }
    const smsUrl = `sms:${phone}${body ? `?body=${encodeURIComponent(body)}` : ''}`;
    return {
      kind: 'sms',
      raw,
      title: phone ? `SMS: ${phone}` : 'SMS',
      subtitle: body ? truncate(body, 60) : pick(lang, 'Текстовое сообщение', 'SMS message'),
      primaryAction: 'open_url',
      primaryLabel: pick(lang, 'Отправить SMS', 'Send SMS'),
      fields: { phone, body, url: smsUrl },
      riskLevel: 'safe',
      riskReasons: [],
      isSensitive: false,
    };
  }

  function parseGeo(raw, text, lang) {
    const m = text.match(/^geo:([+-]?\d+(?:\.\d+)?),([+-]?\d+(?:\.\d+)?)(?:,([+-]?\d+(?:\.\d+)?))?(?:\?(.*))?$/i);
    const lat = m ? m[1] : '';
    const lon = m ? m[2] : '';
    const coords = `${lat}, ${lon}`;
    const mapUrl = `https://www.openstreetmap.org/?mlat=${encodeURIComponent(lat)}&mlon=${encodeURIComponent(lon)}#map=16/${encodeURIComponent(lat)}/${encodeURIComponent(lon)}`;
    return {
      kind: 'geo',
      raw,
      title: pick(lang, `Координаты: ${coords}`, `Location: ${coords}`),
      subtitle: 'OpenStreetMap',
      primaryAction: 'open_map',
      primaryLabel: pick(lang, 'Открыть на карте', 'Open on map'),
      fields: { coords, lat, lon, url: mapUrl },
      riskLevel: 'safe',
      riskReasons: [],
      isSensitive: false,
    };
  }

  function parseUrl(raw, text, lang) {
    const openUrl = /^www\.[A-Za-z0-9.\-]+\.[A-Za-z]{2,}(?:\/\S*)?$/i.test(text)
      ? `https://${text}`
      : text;
    const assessed = assessUrlRisk(openUrl, lang);

    let host = '';
    let pathSubtitle = '';
    try {
      const parsed = new URL(openUrl);
      host = parsed.hostname || '';
      const rawPath = `${parsed.pathname || ''}${parsed.search || ''}${parsed.hash || ''}`;
      if (host) {
        pathSubtitle = rawPath && rawPath !== '/' ? truncate(rawPath, 72) : '';
      }
    } catch (_) {
      host = '';
    }

    return {
      kind: 'url',
      raw,
      title: host || truncate(text, 56),
      subtitle: host ? pathSubtitle : '',
      primaryAction: 'open_url',
      primaryLabel: assessed.riskLevel === 'danger'
        ? pick(lang, 'Открыть опасную ссылку', 'Open risky link')
        : pick(lang, 'Открыть ссылку', 'Open link'),
      fields: { url: openUrl, host },
      riskLevel: assessed.riskLevel,
      riskReasons: assessed.riskReasons,
      isSensitive: false,
    };
  }

  function parsePayload(rawText, lang = currentLang) {
    const raw = String(rawText == null ? '' : rawText);
    const text = raw.trim();
    if (!text) {
      return {
        kind: 'text',
        raw,
        title: pick(lang, 'Пустой QR-код', 'Empty QR'),
        subtitle: '',
        primaryAction: 'copy_text',
        primaryLabel: pick(lang, 'Копировать', 'Copy'),
        fields: {},
        riskLevel: 'safe',
        riskReasons: [],
        isSensitive: false,
      };
    }

    // 1. Wi-Fi
    if (/^WIFI:/i.test(text)) return parseWifi(raw, text, lang);

    // 2. OTP / 2FA
    if (/^otpauth(?:-migration)?:\/\//i.test(text)) return parseOtp(raw, text, lang);

    // 3. Russian Bank GOST R 56042 (ST00011 / ST00012 / ST00013)
    const bankMatch = text.match(/^ST0001[123](.)/s);
    if (bankMatch) return parseRussianBank(raw, text, lang, bankMatch[1]);

    // 4. vCard / MECARD
    if (/^BEGIN:VCARD/i.test(text) || /^MECARD:/i.test(text)) return parseVcard(raw, text, lang);

    // 5. Geo
    if (/^geo:[+-]?\d+(?:\.\d+)?,[+-]?\d+(?:\.\d+)?/i.test(text)) return parseGeo(raw, text, lang);

    // 6. SMS
    if (/^(?:SMSTO:|sms:)/i.test(text)) return parseSms(raw, text, lang);

    // 7. Phone
    if (/^tel:/i.test(text)) return parsePhone(raw, text, lang);

    // 8. Email
    if (/^(?:mailto:|MATMSG:)/i.test(text) || /^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$/.test(text)) {
      return parseEmail(raw, text, lang);
    }

    // 9. Scheme-based checks (dangerous schemes, messengers, crypto, SBP, HTTP/HTTPS URLs)
    const schemeMatch = text.match(/^([A-Za-z][A-Za-z0-9+.\-]*):/);
    if (schemeMatch) {
      const scheme = schemeMatch[1].toLowerCase();
      if (DANGEROUS_SCHEMES.has(scheme)) {
        return parseUrl(raw, text, lang);
      }
      if (MESSENGER_SCHEMES[scheme]) {
        return parseMessenger(raw, text, lang, MESSENGER_SCHEMES[scheme]);
      }
      if (CRYPTO_SCHEMES[scheme]) {
        return parseCrypto(raw, text, lang, scheme, CRYPTO_SCHEMES[scheme]);
      }
      if (scheme === 'http' || scheme === 'https') {
        try {
          const parsed = new URL(text);
          const host = (parsed.hostname || '').toLowerCase();
          if (SBP_HOSTS.has(host)) return parseSbp(raw, text, lang);
          if (MESSENGER_HOSTS[host]) return parseMessenger(raw, text, lang, MESSENGER_HOSTS[host]);
        } catch (_) {}
        return parseUrl(raw, text, lang);
      }
    }

    // 10. Bare www. URL
    if (/^www\.[A-Za-z0-9.\-]+\.[A-Za-z]{2,}(?:\/\S*)?$/i.test(text)) {
      return parseUrl(raw, text, lang);
    }

    // 11. Plain text fallback
    const lines = text.split(/\r?\n/).filter(Boolean);
    return {
      kind: 'text',
      raw,
      title: truncate(lines[0] || text, 54),
      subtitle: lines.length > 1
        ? pick(lang, `${lines.length} строк • ${text.length} симв.`, `${lines.length} lines • ${text.length} chars`)
        : pick(lang, `Текст • ${text.length} симв.`, `Plain text • ${text.length} chars`),
      primaryAction: 'copy_text',
      primaryLabel: pick(lang, 'Копировать текст', 'Copy text'),
      fields: {},
      riskLevel: 'safe',
      riskReasons: [],
      isSensitive: false,
    };
  }

  // =========================================================================
  // 3. Multi-Pass Client-Side QR Decode Engine (BarcodeDetector + jsQR)
  // =========================================================================

  let nativeDetectorPromise = null;

  function getNativeBarcodeDetector() {
    if (nativeDetectorPromise !== null) return nativeDetectorPromise;
    nativeDetectorPromise = (async () => {
      if (typeof window.BarcodeDetector !== 'function') return null;
      try {
        if (typeof window.BarcodeDetector.getSupportedFormats === 'function') {
          const formats = await window.BarcodeDetector.getSupportedFormats();
          if (!formats.includes('qr_code')) return null;
        }
        return new window.BarcodeDetector({ formats: ['qr_code'] });
      } catch (_) {
        return null;
      }
    })();
    return nativeDetectorPromise;
  }

  function bboxFromPolygon(polygon) {
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    for (const pt of polygon) {
      if (pt.x < minX) minX = pt.x;
      if (pt.y < minY) minY = pt.y;
      if (pt.x > maxX) maxX = pt.x;
      if (pt.y > maxY) maxY = pt.y;
    }
    return {
      x: Math.max(0, Math.round(minX)),
      y: Math.max(0, Math.round(minY)),
      width: Math.max(1, Math.round(maxX - minX)),
      height: Math.max(1, Math.round(maxY - minY)),
    };
  }

  function computeIoU(a, b) {
    const x1 = Math.max(a.x, b.x);
    const y1 = Math.max(a.y, b.y);
    const x2 = Math.min(a.x + a.width, b.x + b.width);
    const y2 = Math.min(a.y + a.height, b.y + b.height);
    const interW = Math.max(0, x2 - x1);
    const interH = Math.max(0, y2 - y1);
    const inter = interW * interH;
    if (inter <= 0) return 0;
    const union = a.width * a.height + b.width * b.height - inter;
    return union > 0 ? inter / union : 0;
  }

  function isDuplicateDetection(list, candidate) {
    for (const existing of list) {
      if (existing.rawText !== candidate.rawText) continue;
      if (computeIoU(existing.bbox, candidate.bbox) > 0.35) return true;
      const cx1 = existing.bbox.x + existing.bbox.width / 2;
      const cy1 = existing.bbox.y + existing.bbox.height / 2;
      const cx2 = candidate.bbox.x + candidate.bbox.width / 2;
      const cy2 = candidate.bbox.y + candidate.bbox.height / 2;
      const dist = Math.hypot(cx1 - cx2, cy1 - cy2);
      const refSize = Math.max(existing.bbox.width, existing.bbox.height, candidate.bbox.width, candidate.bbox.height, 24);
      if (dist < refSize * 0.45) return true;
    }
    return false;
  }

  function mapPolygon(polygon, offsetX, offsetY, scaleX, scaleY) {
    return polygon.map((pt) => ({
      x: offsetX + pt.x * scaleX,
      y: offsetY + pt.y * scaleY,
    }));
  }

  function maskPolygonOnContext(ctx, polygon, padRatio = 0.12) {
    const box = bboxFromPolygon(polygon);
    const padX = Math.max(6, Math.round(box.width * padRatio));
    const padY = Math.max(6, Math.round(box.height * padRatio));
    ctx.save();
    ctx.fillStyle = '#808080';
    ctx.fillRect(
      Math.max(0, box.x - padX),
      Math.max(0, box.y - padY),
      box.width + padX * 2,
      box.height + padY * 2
    );
    ctx.restore();
  }

  /**
   * Run jsQR in a multi-QR masking loop on a canvas.
   * Finds normal AND inverted (dark-mode) QRs via `inversionAttempts: 'attemptBoth'`.
   */
  function runJsQrMultiLoop(canvas, opts = {}) {
    if (typeof window.jsQR !== 'function') return [];
    const {
      maxQrs = 8,
      offsetX = 0,
      offsetY = 0,
      scaleX = 1,
      scaleY = 1,
      stage = 'jsqr_full',
      preMaskPolygons = [],
    } = opts;

    const w = canvas.width;
    const h = canvas.height;
    if (w < 16 || h < 16) return [];

    // Clone canvas so masking never mutates the caller's source canvas
    const work = document.createElement('canvas');
    work.width = w;
    work.height = h;
    const ctx = work.getContext('2d', { willReadFrequently: true });
    ctx.drawImage(canvas, 0, 0);

    for (const poly of preMaskPolygons) {
      maskPolygonOnContext(ctx, poly, 0.1);
    }

    const found = [];
    for (let iter = 0; iter < maxQrs; iter += 1) {
      const imgData = ctx.getImageData(0, 0, w, h);
      const res = window.jsQR(imgData.data, w, h, { inversionAttempts: 'attemptBoth' });
      if (!res || !res.data) break;

      const loc = res.location;
      const localPoly = [
        loc.topLeftCorner,
        loc.topRightCorner,
        loc.bottomRightCorner,
        loc.bottomLeftCorner,
      ];

      const mappedPoly = mapPolygon(localPoly, offsetX, offsetY, scaleX, scaleY);
      const det = {
        rawText: res.data,
        polygon: mappedPoly,
        bbox: bboxFromPolygon(mappedPoly),
        stage: iter === 0 ? stage : 'jsqr_multi',
      };

      if (!isDuplicateDetection(found, det)) {
        found.push(det);
      }

      // Mask out found QR and continue searching for additional QR codes on the screenshot
      maskPolygonOnContext(ctx, localPoly, 0.14);
    }
    return found;
  }

  /**
   * Histogram contrast stretch rescue for very low-contrast grey-on-grey screenshots.
   */
  function runJsQrContrastStretch(canvas, scaleX, scaleY) {
    if (typeof window.jsQR !== 'function') return [];
    const w = canvas.width;
    const h = canvas.height;
    const ctx = canvas.getContext('2d', { willReadFrequently: true });
    const src = ctx.getImageData(0, 0, w, h);
    const data = new Uint8ClampedArray(src.data);

    let minL = 255;
    let maxL = 0;
    for (let i = 0; i < data.length; i += 4) {
      const lum = (data[i] * 77 + data[i + 1] * 150 + data[i + 2] * 29) >> 8;
      if (lum < minL) minL = lum;
      if (lum > maxL) maxL = lum;
    }
    const span = maxL - minL;
    if (span < 4 || span > 230) return [];

    const factor = 255 / span;
    for (let i = 0; i < data.length; i += 4) {
      const lum = (data[i] * 77 + data[i + 1] * 150 + data[i + 2] * 29) >> 8;
      const v = Math.max(0, Math.min(255, Math.round((lum - minL) * factor)));
      data[i] = v;
      data[i + 1] = v;
      data[i + 2] = v;
    }

    const res = window.jsQR(data, w, h, { inversionAttempts: 'attemptBoth' });
    if (!res || !res.data) return [];
    const loc = res.location;
    const mappedPoly = mapPolygon(
      [loc.topLeftCorner, loc.topRightCorner, loc.bottomRightCorner, loc.bottomLeftCorner],
      0,
      0,
      scaleX,
      scaleY
    );
    return [{
      rawText: res.data,
      polygon: mappedPoly,
      bbox: bboxFromPolygon(mappedPoly),
      stage: 'jsqr_contrast',
    }];
  }

  function createCroppedUpscaledCanvas(srcCanvas, sx, sy, sw, sh, targetScale) {
    const maxEdge = 1800;
    let dw = Math.round(sw * targetScale);
    let dh = Math.round(sh * targetScale);
    const largest = Math.max(dw, dh);
    if (largest > maxEdge) {
      const shrink = maxEdge / largest;
      dw = Math.max(32, Math.round(dw * shrink));
      dh = Math.max(32, Math.round(dh * shrink));
    }
    const tile = document.createElement('canvas');
    tile.width = dw;
    tile.height = dh;
    const tctx = tile.getContext('2d', { willReadFrequently: true });
    tctx.imageSmoothingEnabled = false;
    tctx.drawImage(srcCanvas, sx, sy, sw, sh, 0, 0, dw, dh);
    return {
      canvas: tile,
      scaleBackX: sw / dw,
      scaleBackY: sh / dh,
    };
  }

  /**
   * Main multi-pass QR decode pipeline.
   * @param {HTMLImageElement|ImageBitmap|HTMLCanvasElement|HTMLVideoElement} source
   * @param {{ fastOnly?: boolean }} options
   */
  async function decodeImageSource(source, options = {}) {
    const t0 = performance.now();
    const fastOnly = Boolean(options.fastOnly);

    const origW = source.naturalWidth || source.videoWidth || source.width || 0;
    const origH = source.naturalHeight || source.videoHeight || source.height || 0;
    if (origW <= 0 || origH <= 0) {
      return { detections: [], decodeMs: 0, engine: 'none', width: 0, height: 0, sourceCanvas: null };
    }

    // Cap working copy only for extreme resolutions (> 3840px)
    const maxWorkEdge = fastOnly ? 1280 : 3840;
    let workW = origW;
    let workH = origH;
    if (Math.max(origW, origH) > maxWorkEdge) {
      const r = maxWorkEdge / Math.max(origW, origH);
      workW = Math.round(origW * r);
      workH = Math.round(origH * r);
    }
    const scaleX = origW / workW;
    const scaleY = origH / workH;

    const workCanvas = document.createElement('canvas');
    workCanvas.width = workW;
    workCanvas.height = workH;
    const wctx = workCanvas.getContext('2d', { willReadFrequently: true });
    wctx.drawImage(source, 0, 0, workW, workH);

    const detections = [];
    const enginesUsed = new Set();

    const addUnique = (items) => {
      let added = 0;
      for (const item of items) {
        if (!isDuplicateDetection(detections, item)) {
          detections.push(item);
          added += 1;
        }
      }
      return added;
    };

    // Pass 1: Hardware-accelerated native window.BarcodeDetector (Chrome Android / Edge / macOS)
    const nativeDetector = await getNativeBarcodeDetector();
    if (nativeDetector) {
      try {
        const nativeResults = await nativeDetector.detect(workCanvas);
        if (nativeResults && nativeResults.length > 0) {
          enginesUsed.add('BarcodeDetector');
          const mapped = nativeResults
            .filter((r) => r && r.rawValue)
            .map((r) => {
              const pts = (r.cornerPoints && r.cornerPoints.length >= 4)
                ? r.cornerPoints.map((p) => ({ x: p.x * scaleX, y: p.y * scaleY }))
                : [
                    { x: r.boundingBox.x * scaleX, y: r.boundingBox.y * scaleY },
                    { x: (r.boundingBox.x + r.boundingBox.width) * scaleX, y: r.boundingBox.y * scaleY },
                    { x: (r.boundingBox.x + r.boundingBox.width) * scaleX, y: (r.boundingBox.y + r.boundingBox.height) * scaleY },
                    { x: r.boundingBox.x * scaleX, y: (r.boundingBox.y + r.boundingBox.height) * scaleY },
                  ];
              return {
                rawText: r.rawValue,
                polygon: pts,
                bbox: bboxFromPolygon(pts),
                stage: 'barcode_detector',
              };
            });
          addUnique(mapped);
        }
      } catch (_) {
        // Fall through cleanly to jsQR
      }
    }

    if (fastOnly && detections.length > 0) {
      return {
        detections,
        decodeMs: Math.round(performance.now() - t0),
        engine: Array.from(enginesUsed).join(' + ') || 'BarcodeDetector',
        width: origW,
        height: origH,
        sourceCanvas: workCanvas,
      };
    }

    // Pass 2: jsQR full-frame multi-QR masking loop (attemptBoth: normal + dark-mode inverted)
    const preMasks = detections.map((d) =>
      d.polygon.map((p) => ({ x: p.x / scaleX, y: p.y / scaleY }))
    );

    // For very large 4K images, run a fast 1600px pass first to grab normal QRs in <25ms, then native/tiles
    let fullPassCanvas = workCanvas;
    let fpScaleX = scaleX;
    let fpScaleY = scaleY;
    if (Math.max(workW, workH) > 1600) {
      const r = 1600 / Math.max(workW, workH);
      const sw = Math.round(workW * r);
      const sh = Math.round(workH * r);
      fullPassCanvas = document.createElement('canvas');
      fullPassCanvas.width = sw;
      fullPassCanvas.height = sh;
      fullPassCanvas.getContext('2d', { willReadFrequently: true }).drawImage(workCanvas, 0, 0, sw, sh);
      fpScaleX = origW / sw;
      fpScaleY = origH / sh;
    }

    const fpPreMasks = detections.map((d) =>
      d.polygon.map((p) => ({ x: p.x / fpScaleX, y: p.y / fpScaleY }))
    );

    const pass2 = runJsQrMultiLoop(fullPassCanvas, {
      maxQrs: fastOnly ? 2 : 8,
      scaleX: fpScaleX,
      scaleY: fpScaleY,
      stage: 'jsqr_full',
      preMaskPolygons: fpPreMasks,
    });
    if (pass2.length > 0) {
      enginesUsed.add('jsQR');
      addUnique(pass2);
    }

    if (fastOnly) {
      return {
        detections,
        decodeMs: Math.round(performance.now() - t0),
        engine: Array.from(enginesUsed).join(' + ') || 'jsQR',
        width: origW,
        height: origH,
        sourceCanvas: workCanvas,
      };
    }

    // Pass 3: Rescue passes when nothing found yet (or tiny QRs on high-res screenshots)
    if (detections.length === 0) {
      // 3a. 2x Upscaled Center Crop (62% center window)
      const cw = Math.max(64, Math.round(workW * 0.62));
      const ch = Math.max(64, Math.round(workH * 0.62));
      const cx = Math.floor((workW - cw) / 2);
      const cy = Math.floor((workH - ch) / 2);
      const centerUp = createCroppedUpscaledCanvas(workCanvas, cx, cy, cw, ch, 2.0);
      const centerRes = runJsQrMultiLoop(centerUp.canvas, {
        maxQrs: 4,
        offsetX: cx * scaleX,
        offsetY: cy * scaleY,
        scaleX: centerUp.scaleBackX * scaleX,
        scaleY: centerUp.scaleBackY * scaleY,
        stage: 'jsqr_center_2x',
      });
      if (centerRes.length > 0) {
        enginesUsed.add('jsQR 2x');
        addUnique(centerRes);
      }
    }

    // 3b. 2x2 Overlapping Tiles with 2x upscale (rescues tiny QRs anywhere on a 1080p/4K screenshot!)
    if (detections.length === 0) {
      const overlap = 0.18;
      const tileW = Math.ceil(workW * (0.5 + overlap / 2));
      const tileH = Math.ceil(workH * (0.5 + overlap / 2));
      const xs = [0, Math.max(0, workW - tileW)];
      const ys = [0, Math.max(0, workH - tileH)];

      for (const ty of ys) {
        for (const tx of xs) {
          const rw = Math.min(tileW, workW - tx);
          const rh = Math.min(tileH, workH - ty);
          const tileUp = createCroppedUpscaledCanvas(workCanvas, tx, ty, rw, rh, 2.0);
          const tileRes = runJsQrMultiLoop(tileUp.canvas, {
            maxQrs: 4,
            offsetX: tx * scaleX,
            offsetY: ty * scaleY,
            scaleX: tileUp.scaleBackX * scaleX,
            scaleY: tileUp.scaleBackY * scaleY,
            stage: 'jsqr_tile_2x',
          });
          if (tileRes.length > 0) {
            enginesUsed.add('jsQR tiles');
            addUnique(tileRes);
          }
        }
      }
    }

    // 3c. Contrast-stretched rescue for low-contrast screenshots
    if (detections.length === 0) {
      const contrastRes = runJsQrContrastStretch(fullPassCanvas, fpScaleX, fpScaleY);
      if (contrastRes.length > 0) {
        enginesUsed.add('jsQR contrast');
        addUnique(contrastRes);
      }
    }

    // Sort detections reading-order (top-to-bottom, left-to-right) for intuitive #1, #2 numbering
    detections.sort((a, b) => {
      const rowDiff = Math.floor(a.bbox.y / 60) - Math.floor(b.bbox.y / 60);
      return rowDiff !== 0 ? rowDiff : a.bbox.x - b.bbox.x;
    });

    return {
      detections,
      decodeMs: Math.max(1, Math.round(performance.now() - t0)),
      engine: Array.from(enginesUsed).join(' + ') || (nativeDetector ? 'BarcodeDetector + jsQR' : 'jsQR'),
      width: origW,
      height: origH,
      sourceCanvas: workCanvas,
    };
  }

  // =========================================================================
  // 4. Application State & DOM Wiring
  // =========================================================================

  const state = {
    sourceImage: null,       // HTMLCanvasElement of last scanned image
    imageWidth: 0,
    imageHeight: 0,
    detections: [],          // Array<{ rawText, bbox, polygon, stage }>
    payloads: [],            // Array<ParsedPayload>
    selectedIndex: 0,
    decodeMs: 0,
    engine: '',
    revealSecret: false,
    revealWifiPass: false,
    companionAvailable: false,
    deferredInstallPrompt: null,
    history: [],
    liveStream: null,
    liveMode: null,          // 'camera' | 'screen' | null
    liveTimer: null,
    liveBusy: false,
    facingMode: 'environment',
    torchOn: false,
    swRegistration: null,
    waitingWorker: null,
    swRefreshing: false,
    lastSwCheckTs: 0,
    releaseManifest: null,
    manifestHasUpdate: false,
    updateBannerDismissed: false,
    updateCheckState: 'idle', // 'idle' | 'checking' | 'latest' | 'available' | 'offline'
  };

  const $ = (id) => document.getElementById(id);

  function loadHistory() {
    try {
      const raw = localStorage.getItem(STORAGE_HISTORY_KEY);
      if (!raw) return [];
      const arr = JSON.parse(raw);
      return Array.isArray(arr) ? arr : [];
    } catch (_) {
      return [];
    }
  }

  function saveHistory() {
    try {
      localStorage.setItem(STORAGE_HISTORY_KEY, JSON.stringify(state.history.slice(0, MAX_HISTORY_ITEMS)));
    } catch (_) {}
    updateHistoryCount();
  }

  function addHistoryItems(payloads) {
    let changed = false;
    for (const p of payloads) {
      if (!p || !p.raw || p.isSensitive) continue;
      // Avoid duplicate consecutive identical scan at the top
      const existingIdx = state.history.findIndex((item) => item.raw === p.raw);
      const pinned = existingIdx >= 0 ? Boolean(state.history[existingIdx].pinned) : false;
      if (existingIdx >= 0) state.history.splice(existingIdx, 1);

      state.history.unshift({
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        raw: p.raw,
        kind: p.kind,
        title: p.title,
        subtitle: p.subtitle,
        riskLevel: p.riskLevel,
        pinned,
        ts: Date.now(),
      });
      changed = true;
    }

    if (changed) {
      // Prune unpinned items beyond MAX_HISTORY_ITEMS
      while (state.history.length > MAX_HISTORY_ITEMS) {
        const dropIdx = [...state.history].reverse().findIndex((it) => !it.pinned);
        if (dropIdx < 0) break;
        state.history.splice(state.history.length - 1 - dropIdx, 1);
      }
      saveHistory();
      renderHistory();
    }
  }

  function updateHistoryCount() {
    const badge = $('history-count');
    if (!badge) return;
    if (state.history.length > 0) {
      badge.textContent = String(state.history.length);
      badge.hidden = false;
    } else {
      badge.hidden = true;
    }
  }

  // =========================================================================
  // 5. Toast Helper & Clipboard Helper
  // =========================================================================

  function showToast(message, variant = 'ok') {
    const container = $('toast-container');
    if (!container) return;
    const el = document.createElement('div');
    el.className = `toast${variant === 'warn' ? ' toast-warn' : variant === 'error' ? ' toast-error' : ''}`;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => {
      el.style.opacity = '0';
      el.style.transition = 'opacity 0.2s ease';
      setTimeout(() => el.remove(), 220);
    }, 2700);
  }

  async function copyText(text) {
    if (!text) return false;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        showToast(t('toast_copied'));
        return true;
      }
    } catch (_) {}

    // Fallback textarea copy
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand('copy');
      ta.remove();
      if (ok) {
        showToast(t('toast_copied'));
        return true;
      }
    } catch (_) {}

    showToast(t('toast_copy_fail'), 'warn');
    return false;
  }

  // =========================================================================
  // 6. Visual Preview Canvas Rendering (with Emerald QR Bounding Boxes)
  // =========================================================================

  function renderPreviewCanvas() {
    const canvas = $('preview-canvas');
    if (!canvas || !state.sourceImage) return;

    const src = state.sourceImage;
    const w = src.width;
    const h = src.height;
    canvas.width = w;
    canvas.height = h;

    const ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, w, h);
    ctx.drawImage(src, 0, 0, w, h);

    if (state.detections.length === 0) return;

    const sx = w / (state.imageWidth || w);
    const sy = h / (state.imageHeight || h);
    const lineScale = Math.max(1, Math.min(w, h) / 520);
    const isLight = currentTheme === 'light';
    const laserPrimary = isLight ? '#10B981' : '#34D399';
    const laserSecondary = isLight ? '#6B7280' : '#9CA3AF';
    const showIndexBadges = state.detections.length > 1;

    state.detections.forEach((det, idx) => {
      const selected = idx === state.selectedIndex;
      const poly = det.polygon.map((p) => ({ x: p.x * sx, y: p.y * sy }));
      const box = {
        x: det.bbox.x * sx,
        y: det.bbox.y * sy,
        width: det.bbox.width * sx,
        height: det.bbox.height * sy,
      };

      // Ultra-subtle polygon highlight + hairline perimeter
      ctx.save();
      ctx.beginPath();
      poly.forEach((pt, i) => {
        if (i === 0) ctx.moveTo(pt.x, pt.y);
        else ctx.lineTo(pt.x, pt.y);
      });
      ctx.closePath();
      ctx.fillStyle = selected ? 'rgba(52, 211, 153, 0.06)' : 'rgba(156, 163, 175, 0.05)';
      ctx.fill();
      ctx.lineWidth = Math.max(1, 1.15 * lineScale);
      ctx.strokeStyle = selected ? 'rgba(52, 211, 153, 0.34)' : 'rgba(156, 163, 175, 0.4)';
      ctx.stroke();

      // Thin refined #34D399 laser corner brackets
      const pad = Math.round(5 * lineScale);
      const bx = Math.max(2, box.x - pad);
      const by = Math.max(2, box.y - pad);
      const bw = Math.min(w - bx - 2, box.width + pad * 2);
      const bh = Math.min(h - by - 2, box.height + pad * 2);
      const arm = Math.max(10 * lineScale, Math.min(bw, bh) * 0.22);

      ctx.strokeStyle = selected ? laserPrimary : laserSecondary;
      ctx.lineWidth = (selected ? 2.4 : 1.8) * lineScale;
      ctx.lineCap = 'round';
      ctx.lineJoin = 'round';

      const corners = [
        [[bx, by + arm], [bx, by], [bx + arm, by]],
        [[bx + bw - arm, by], [bx + bw, by], [bx + bw, by + arm]],
        [[bx, by + bh - arm], [bx, by + bh], [bx + arm, by + bh]],
        [[bx + bw - arm, by + bh], [bx + bw, by + bh], [bx + bw, by + bh - arm]],
      ];
      for (const [p1, p2, p3] of corners) {
        ctx.beginPath();
        ctx.moveTo(p1[0], p1[1]);
        ctx.lineTo(p2[0], p2[1]);
        ctx.lineTo(p3[0], p3[1]);
        ctx.stroke();
      }

      // Quiet monochrome numbered pill (#1, #2, ...) ONLY when multiple QRs are present
      if (showIndexBadges) {
        const label = `#${idx + 1}`;
        const fontSize = Math.max(12, Math.round(13 * lineScale));
        ctx.font = `600 ${fontSize}px Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif`;
        const textW = ctx.measureText(label).width;
        const dotGap = selected ? 10 * lineScale : 0;
        const pillW = textW + 14 * lineScale + dotGap;
        const pillH = fontSize + 9 * lineScale;
        const px = Math.min(w - pillW - 4, Math.max(4, bx));
        const py = by > pillH + 6 ? by - pillH - 5 : by + 5;

        ctx.fillStyle = selected ? '#13151A' : 'rgba(19, 21, 26, 0.88)';
        ctx.beginPath();
        const rad = pillH / 2;
        ctx.roundRect ? ctx.roundRect(px, py, pillW, pillH, rad) : ctx.rect(px, py, pillW, pillH);
        ctx.fill();
        ctx.lineWidth = 1.2 * lineScale;
        ctx.strokeStyle = selected ? '#343A46' : '#242832';
        ctx.stroke();

        if (selected) {
          ctx.fillStyle = laserPrimary;
          ctx.beginPath();
          ctx.arc(px + 9 * lineScale, py + pillH / 2, 2.8 * lineScale, 0, Math.PI * 2);
          ctx.fill();
        }

        ctx.fillStyle = '#F3F4F6';
        ctx.textBaseline = 'middle';
        ctx.fillText(label, px + 7 * lineScale + dotGap, py + pillH / 2 + 0.5);
      }
      ctx.restore();
    });
  }

  // =========================================================================
  // 7. Smart Action Card & Multi-QR Tabs Rendering
  // =========================================================================

  function renderQrTabs() {
    const tabsEl = $('qr-tabs');
    if (!tabsEl) return;
    if (state.detections.length <= 1) {
      tabsEl.hidden = true;
      tabsEl.innerHTML = '';
      return;
    }

    tabsEl.hidden = false;
    tabsEl.innerHTML = '';
    state.payloads.forEach((p, idx) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = `qr-tab-btn${idx === state.selectedIndex ? ' active' : ''}`;
      btn.setAttribute('role', 'tab');
      btn.setAttribute('aria-selected', idx === state.selectedIndex ? 'true' : 'false');

      const num = document.createElement('span');
      num.className = 'qr-tab-num';
      num.textContent = String(idx + 1);

      const label = document.createElement('span');
      label.textContent = `${t(`kind_${p.kind}`)} · ${truncate(p.title, 22)}`;

      btn.append(num, label);
      btn.addEventListener('click', () => {
        state.selectedIndex = idx;
        state.revealSecret = false;
        state.revealWifiPass = false;
        renderPreviewCanvas();
        renderQrTabs();
        renderActiveActionCard();
      });
      tabsEl.appendChild(btn);
    });
  }

  function addFieldRow(container, label, value, opts = {}) {
    if (!value) return;
    const row = document.createElement('div');
    row.className = 'field-row';

    const kEl = document.createElement('span');
    kEl.className = 'field-key';
    kEl.textContent = label;

    const vWrap = document.createElement('span');
    vWrap.className = 'field-val-wrap';

    const vEl = document.createElement('span');
    vEl.className = `field-val${opts.mono ? ' mono' : ''}`;
    vEl.textContent = value;
    vWrap.appendChild(vEl);

    if (opts.actions) {
      for (const act of opts.actions) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'mini-btn';
        btn.textContent = act.label;
        btn.addEventListener('click', act.onClick);
        vWrap.appendChild(btn);
      }
    }

    row.append(kEl, vWrap);
    container.appendChild(row);
  }

  function renderActiveActionCard() {
    const actionCard = $('action-card');
    const emptyState = $('empty-state');
    if (!actionCard || !emptyState) return;

    if (state.payloads.length === 0) {
      actionCard.hidden = true;
      emptyState.hidden = false;
      return;
    }

    emptyState.hidden = true;
    actionCard.hidden = false;

    const payload = state.payloads[state.selectedIndex] || state.payloads[0];
    const kindBadge = $('result-kind-badge');
    kindBadge.textContent = t(`kind_${payload.kind}`);
    kindBadge.className = `kind-label kind-${payload.kind}`;

    const metaLatency = $('result-meta-latency');
    if (metaLatency) {
      const hasLatency = state.decodeMs > 0;
      metaLatency.textContent = hasLatency ? `${state.decodeMs} ${t('latency_unit')}` : '';
      metaLatency.hidden = !hasLatency;
      const prevSep = metaLatency.previousElementSibling;
      if (prevSep && prevSep.classList.contains('meta-sep')) {
        prevSep.hidden = !hasLatency;
      }
    }

    const riskBadge = $('result-risk-badge');
    riskBadge.textContent = t(`risk_${payload.riskLevel}`);
    riskBadge.className = `risk-indicator risk-${payload.riskLevel}`;

    // Security Shield Warning Banner (shown ONLY for caution / danger)
    const riskBanner = $('risk-banner');
    const riskList = $('risk-reasons-list');
    if (payload.riskLevel !== 'safe' && payload.riskReasons.length > 0) {
      riskBanner.hidden = false;
      riskBanner.className = `risk-banner${payload.riskLevel === 'danger' ? ' banner-danger' : ''}`;
      riskList.innerHTML = '';
      for (const reason of payload.riskReasons) {
        const li = document.createElement('li');
        li.textContent = reason;
        riskList.appendChild(li);
      }
    } else {
      riskBanner.hidden = true;
    }

    // SBP / Russian Bank Strip
    const sbpStrip = $('sbp-strip');
    const sbpText = $('sbp-strip-text');
    if (payload.kind === 'sbp') {
      sbpStrip.hidden = false;
      sbpText.textContent = t('sbp_badge_desc');
    } else if (payload.kind === 'russian_bank') {
      sbpStrip.hidden = false;
      sbpText.textContent = t('bank_badge_desc');
    } else {
      sbpStrip.hidden = true;
    }

    $('result-title').textContent = payload.title;
    const subEl = $('result-subtitle');
    subEl.textContent = payload.subtitle || '';
    subEl.hidden = !payload.subtitle;

    // Structured fields (zero redundancy — omit fields already shown in Hero/Subtitle)
    const fieldsBox = $('payload-fields');
    fieldsBox.innerHTML = '';
    const f = payload.fields || {};

    if (payload.kind === 'wifi') {
      if (f.password) {
        const shownPass = state.revealWifiPass ? f.password : '•'.repeat(Math.min(Math.max(f.password.length, 6), 12));
        addFieldRow(fieldsBox, t('fld_password'), shownPass, {
          mono: true,
          actions: [
            {
              label: state.revealWifiPass ? t('hide_short') : t('reveal_short'),
              onClick: () => {
                state.revealWifiPass = !state.revealWifiPass;
                renderActiveActionCard();
              },
            },
            {
              label: t('copy_pass'),
              onClick: () => copyText(f.password),
            },
          ],
        });
      }
      if (f.hidden === 'true') addFieldRow(fieldsBox, t('fld_hidden'), t('fld_yes'));
    } else if (payload.kind === 'russian_bank') {
      addFieldRow(fieldsBox, t('fld_recipient'), f.name);
      addFieldRow(fieldsBox, t('fld_amount'), f.amount);
      addFieldRow(fieldsBox, t('fld_purpose'), f.purpose);
      addFieldRow(fieldsBox, t('fld_bank'), f.bank_name);
      addFieldRow(fieldsBox, t('fld_account'), f.account, { mono: true });
      addFieldRow(fieldsBox, t('fld_inn'), f.inn, { mono: true });
      addFieldRow(fieldsBox, t('fld_bic'), f.bic, { mono: true });
    } else if (payload.kind === 'sbp') {
      addFieldRow(fieldsBox, t('fld_bank_id'), f.bank_id, { mono: true });
    } else if (payload.kind === 'otp') {
      addFieldRow(fieldsBox, t('fld_otp_type'), `${f.type} (${f.digits} / ${f.algorithm})`);
      addFieldRow(fieldsBox, t('fld_issuer'), f.issuer);
      addFieldRow(fieldsBox, t('fld_account'), f.account);
      addFieldRow(fieldsBox, t('fld_secret'), state.revealSecret ? (f.secret || f.secret_masked) : f.secret_masked, {
        mono: true,
        actions: [
          {
            label: state.revealSecret ? t('hide_short') : t('reveal_short'),
            onClick: () => {
              state.revealSecret = !state.revealSecret;
              renderActiveActionCard();
            },
          },
        ],
      });
      addFieldRow(fieldsBox, t('fld_privacy_note'), t('fld_otp_not_saved'));
    } else if (payload.kind === 'messenger') {
      addFieldRow(fieldsBox, t('fld_platform'), f.platform);
      addFieldRow(fieldsBox, t('fld_target'), f.target);
    } else if (payload.kind === 'crypto') {
      addFieldRow(fieldsBox, t('fld_network'), f.network);
      addFieldRow(fieldsBox, t('fld_address'), f.address, { mono: true });
      addFieldRow(fieldsBox, t('fld_amount'), f.amount);
    } else if (payload.kind === 'vcard') {
      addFieldRow(fieldsBox, t('fld_phone'), f.phone, { mono: true });
      addFieldRow(fieldsBox, t('fld_email'), f.email);
      addFieldRow(fieldsBox, t('fld_org'), f.org);
    } else if (payload.kind === 'email') {
      addFieldRow(fieldsBox, t('fld_subject'), f.subject);
      addFieldRow(fieldsBox, t('fld_body'), truncate(f.body, 80));
    } else if (payload.kind === 'sms') {
      addFieldRow(fieldsBox, t('fld_body'), truncate(f.body, 80));
    }
    // Note: `url`, `geo`, `phone`, `text` intentionally avoid repeating hero host/coords/number in fieldsBox.

    fieldsBox.hidden = fieldsBox.children.length === 0;

    // Raw text (masked for OTP unless revealed; collapsed by default to eliminate repetition)
    const rawBox = $('raw-payload-box');
    const toggleMaskBtn = $('btn-toggle-raw-mask');
    const rawDetails = $('raw-details');
    if (payload.isSensitive && payload.maskedRaw) {
      toggleMaskBtn.hidden = false;
      toggleMaskBtn.textContent = state.revealSecret ? t('btn_hide') : t('btn_reveal');
      rawBox.textContent = state.revealSecret ? payload.raw : payload.maskedRaw;
    } else {
      toggleMaskBtn.hidden = true;
      rawBox.textContent = payload.raw;
    }
    if (rawDetails) {
      rawDetails.open = payload.kind === 'text' && payload.raw.length > 54;
    }

    // Danger unlock checkbox for dangerous links
    const dangerRow = $('danger-confirm-row');
    const dangerCb = $('danger-confirm-checkbox');
    const primaryBtn = $('btn-primary-action');
    const primaryLabel = $('btn-primary-label');
    primaryLabel.textContent = payload.primaryLabel;

    const isDangerousOpen =
      payload.riskLevel === 'danger' &&
      ['open_url', 'open_sbp', 'open_messenger'].includes(payload.primaryAction);

    if (isDangerousOpen) {
      dangerRow.hidden = false;
      dangerCb.checked = false;
      primaryBtn.disabled = true;
      primaryBtn.classList.add('btn-danger-cta');
    } else {
      dangerRow.hidden = true;
      primaryBtn.disabled = false;
      primaryBtn.classList.remove('btn-danger-cta');
    }

    // Companion "Send to PC" & Web Share buttons
    $('btn-send-pc').hidden = !state.companionAvailable;
    $('btn-web-share').hidden = typeof navigator.share !== 'function';
  }

  function showDecodedResults(scanRes, opts = {}) {
    state.sourceImage = scanRes.sourceCanvas;
    state.imageWidth = scanRes.width;
    state.imageHeight = scanRes.height;
    state.detections = scanRes.detections;
    state.payloads = scanRes.detections.map((d) => parsePayload(d.rawText, currentLang));
    state.selectedIndex = 0;
    state.decodeMs = scanRes.decodeMs;
    state.engine = scanRes.engine;
    state.revealSecret = false;
    state.revealWifiPass = false;

    const previewCard = $('preview-card');
    previewCard.hidden = !scanRes.sourceCanvas;
    const grid = document.querySelector('.results-grid');
    if (grid) grid.classList.toggle('no-preview', !scanRes.sourceCanvas);

    $('scan-meta-latency').textContent = `${scanRes.decodeMs} ${t('latency_unit')}`;
    $('scan-meta-engine').textContent = scanRes.engine || 'jsQR';
    $('scan-meta-dims').textContent = `${scanRes.width}×${scanRes.height}`;

    $('results-section').hidden = false;
    renderPreviewCanvas();
    renderQrTabs();
    renderActiveActionCard();

    if (state.payloads.length > 0 && !opts.skipHistory) {
      addHistoryItems(state.payloads);
      if (state.payloads.length > 1) {
        showToast(t('toast_found_n', { n: state.payloads.length }));
      }
    }

    $('results-section').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }

  function showPayloadWithoutImage(rawText) {
    const parsed = parsePayload(rawText, currentLang);
    state.sourceImage = null;
    state.imageWidth = 0;
    state.imageHeight = 0;
    state.detections = [{ rawText, bbox: { x: 0, y: 0, width: 0, height: 0 }, polygon: [], stage: 'direct' }];
    state.payloads = [parsed];
    state.selectedIndex = 0;
    state.decodeMs = 0;
    state.revealSecret = false;
    state.revealWifiPass = false;

    $('preview-card').hidden = true;
    const grid = document.querySelector('.results-grid');
    if (grid) grid.classList.add('no-preview');
    $('results-section').hidden = false;
    renderQrTabs();
    renderActiveActionCard();
  }

  // =========================================================================
  // 8. Image Loading & Scanning Flow
  // =========================================================================

  function setScanningBusy(busy) {
    const bar = $('scanning-bar');
    if (bar) bar.hidden = !busy;
  }

  async function loadImageFromBlob(blob) {
    if (typeof createImageBitmap === 'function') {
      try {
        return await createImageBitmap(blob);
      } catch (_) {}
    }
    return new Promise((resolve, reject) => {
      const url = URL.createObjectURL(blob);
      const img = new Image();
      img.onload = () => {
        URL.revokeObjectURL(url);
        resolve(img);
      };
      img.onerror = (err) => {
        URL.revokeObjectURL(url);
        reject(err);
      };
      img.src = url;
    });
  }

  async function scanBlob(blob, opts = {}) {
    if (!blob) return;
    stopLiveCapture();
    setScanningBusy(true);
    try {
      const imgSource = await loadImageFromBlob(blob);
      const res = await decodeImageSource(imgSource, { fastOnly: false });
      if (typeof imgSource.close === 'function') {
        try { imgSource.close(); } catch (_) {}
      }
      showDecodedResults(res, opts);
    } catch (_) {
      showToast(t('toast_image_error'), 'error');
    } finally {
      setScanningBusy(false);
    }
  }

  // =========================================================================
  // 9. Actions (Open, Copy, Send to PC, Web Share)
  // =========================================================================

  function executePrimaryAction() {
    const payload = state.payloads[state.selectedIndex];
    if (!payload) return;

    const action = payload.primaryAction;
    const f = payload.fields || {};

    if (action === 'copy_wifi') {
      copyText(f.password || payload.raw);
      return;
    }
    if (action === 'copy_text') {
      copyText(payload.kind === 'crypto' && f.address ? f.address : payload.raw);
      return;
    }
    if (action === 'call_phone' && f.phone) {
      window.location.href = `tel:${f.phone}`;
      return;
    }
    if (action === 'open_mailto' && f.url) {
      window.location.href = f.url;
      return;
    }

    const targetUrl = f.url || payload.raw;
    // Block javascript:/data:/vbscript:/file: execution even if unlocked unless safe http(s)/app scheme
    if (/^(javascript|vbscript|data|file):/i.test(targetUrl.trim())) {
      copyText(payload.raw);
      return;
    }

    if (action === 'open_url' || action === 'open_sbp' || action === 'open_messenger' || action === 'open_map') {
      window.open(targetUrl, '_blank', 'noopener,noreferrer');
    } else {
      copyText(payload.raw);
    }
  }

  function isCompanionServerHost() {
    const proto = window.location.protocol;
    if (proto !== 'http:' && proto !== 'https:') return false;
    try {
      const params = new URLSearchParams(window.location.search);
      if (params.get('companion') === '1') return true;
    } catch (_) {}
    const host = (window.location.hostname || '').toLowerCase();
    if (!host || host === 'github.io' || host.endsWith('.github.io')) return false;
    if (host === 'localhost' || host === '127.0.0.1' || host === '::1' || host === '[::1]' || host.endsWith('.local')) {
      return true;
    }
    if (/^10\.\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(host)) return true;
    if (/^192\.168\.\d{1,3}\.\d{1,3}$/.test(host)) return true;
    if (/^172\.(1[6-9]|2\d|3[0-1])\.\d{1,3}\.\d{1,3}$/.test(host)) return true;
    return false;
  }

  async function checkCompanionServer() {
    if (!isCompanionServerHost()) return;
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    const timer = controller ? setTimeout(() => controller.abort(), 1600) : null;
    try {
      const res = await fetch('./api/health', {
        method: 'GET',
        cache: 'no-store',
        signal: controller ? controller.signal : undefined,
      });
      if (!res.ok) return;
      const data = await res.json();
      if (data && (data.ok === true || data.status === 'ok')) {
        state.companionAvailable = true;
        const pill = $('pc-status-pill');
        if (pill) pill.hidden = false;
        const btn = $('btn-send-pc');
        if (btn && state.payloads.length > 0) btn.hidden = false;
      }
    } catch (_) {
      // Offline or standalone — stay silent
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  async function sendActiveToDesktop() {
    const payload = state.payloads[state.selectedIndex];
    if (!payload) return;
    try {
      const res = await fetch('./api/push-to-desktop', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          text: payload.raw,
          kind: payload.kind,
          title: payload.title,
        }),
      });
      const data = await res.json();
      if (res.ok && data && data.ok) {
        showToast(t('toast_sent_pc'));
      } else {
        showToast(t('toast_sent_pc_fail'), 'error');
      }
    } catch (_) {
      showToast(t('toast_sent_pc_fail'), 'error');
    }
  }

  // =========================================================================
  // 10. Live Camera & Screen Capture (getUserMedia / getDisplayMedia)
  // =========================================================================

  function stopLiveCapture() {
    if (state.liveTimer) {
      clearInterval(state.liveTimer);
      state.liveTimer = null;
    }
    if (state.liveStream) {
      for (const track of state.liveStream.getTracks()) {
        try { track.stop(); } catch (_) {}
      }
      state.liveStream = null;
    }
    const video = $('live-video');
    if (video) video.srcObject = null;
    const stage = $('live-stage');
    if (stage) stage.hidden = true;
    state.liveMode = null;
    state.liveBusy = false;
    state.torchOn = false;
  }

  async function captureLiveFrame(fullDeep = false) {
    const video = $('live-video');
    if (!video || video.readyState < 2 || video.videoWidth <= 0) return null;
    return decodeImageSource(video, { fastOnly: !fullDeep });
  }

  function startLiveAutoScanLoop() {
    if (state.liveTimer) clearInterval(state.liveTimer);
    state.liveTimer = setInterval(async () => {
      if (state.liveBusy || !state.liveStream) return;
      state.liveBusy = true;
      try {
        const res = await captureLiveFrame(false);
        if (res && res.detections.length > 0) {
          stopLiveCapture();
          showDecodedResults(res);
        }
      } catch (_) {
      } finally {
        state.liveBusy = false;
      }
    }, 220);
  }

  async function startCameraScanner() {
    if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== 'function') {
      showToast(t('toast_camera_denied'), 'error');
      return;
    }
    stopLiveCapture();
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: { ideal: state.facingMode },
          width: { ideal: 1920 },
          height: { ideal: 1080 },
        },
        audio: false,
      });
      state.liveStream = stream;
      state.liveMode = 'camera';

      const video = $('live-video');
      video.srcObject = stream;
      await video.play();

      $('live-title').textContent = t('live_camera_title');
      $('live-stage').hidden = false;

      // Torch capability check
      const track = stream.getVideoTracks()[0];
      const caps = track && typeof track.getCapabilities === 'function' ? track.getCapabilities() : {};
      $('btn-live-torch').hidden = !caps.torch;

      // Multiple camera check
      try {
        const devices = await navigator.mediaDevices.enumerateDevices();
        const cams = devices.filter((d) => d.kind === 'videoinput');
        $('btn-live-switch').hidden = cams.length < 2;
      } catch (_) {
        $('btn-live-switch').hidden = true;
      }

      $('live-stage').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      startLiveAutoScanLoop();
    } catch (_) {
      showToast(t('toast_camera_denied'), 'error');
    }
  }

  async function startScreenCaptureScanner() {
    const supported = Boolean(
      navigator.mediaDevices && typeof navigator.mediaDevices.getDisplayMedia === 'function'
    );
    if (!supported) {
      showToast(t('toast_screen_unavail'), 'warn');
      openGuideModal();
      return;
    }
    stopLiveCapture();
    try {
      const stream = await navigator.mediaDevices.getDisplayMedia({
        video: { cursor: 'never' },
        audio: false,
      });
      state.liveStream = stream;
      state.liveMode = 'screen';

      const track = stream.getVideoTracks()[0];
      if (track) {
        track.addEventListener('ended', () => stopLiveCapture());
      }

      const video = $('live-video');
      video.srcObject = stream;
      await video.play();

      $('live-title').textContent = t('live_screen_title');
      $('btn-live-torch').hidden = true;
      $('btn-live-switch').hidden = true;
      $('live-stage').hidden = false;
      $('live-stage').scrollIntoView({ behavior: 'smooth', block: 'nearest' });

      startLiveAutoScanLoop();
    } catch (_) {
      showToast(t('toast_screen_denied'), 'warn');
    }
  }

  // =========================================================================
  // 11. Share Target (`/?shared=1`), LaunchQueue & Clipboard Handling
  // =========================================================================

  async function consumeSharedPayloadFromSw() {
    const params = new URLSearchParams(window.location.search);
    if (params.get('shared') !== '1') return false;

    // Clean URL query cleanly so reload doesn't re-trigger
    try {
      const cleanUrl = new URL(window.location.href);
      cleanUrl.searchParams.delete('shared');
      window.history.replaceState({}, '', cleanUrl.pathname + cleanUrl.search + cleanUrl.hash);
    } catch (_) {}

    // Try virtual SW endpoint first, then direct Cache API fallback
    let imgBlob = null;
    try {
      const res = await fetch(`.${SHARED_IMAGE_PATH}?consume=1`, { cache: 'no-store' });
      if (res.ok) {
        imgBlob = await res.blob();
      }
    } catch (_) {}

    if (!imgBlob && 'caches' in window) {
      try {
        const cache = await caches.open(SHARE_CACHE_NAME);
        const cached = await cache.match(SHARED_IMAGE_PATH);
        if (cached) {
          imgBlob = await cached.blob();
          await cache.delete(SHARED_IMAGE_PATH);
        }
      } catch (_) {}
    }

    if (imgBlob && imgBlob.size > 0) {
      showToast(t('toast_shared_loaded'));
      await scanBlob(imgBlob);
      return true;
    }

    // Fallback: shared text / URL without image file
    try {
      const metaRes = await fetch(`.${SHARED_META_PATH}?consume=1`, { cache: 'no-store' });
      if (metaRes.ok) {
        const meta = await metaRes.json();
        const sharedText = meta.url || meta.text || meta.title || '';
        if (sharedText) {
          showPayloadWithoutImage(sharedText);
          return true;
        }
      }
    } catch (_) {}

    return false;
  }

  async function handleClipboardReadButton() {
    if (!navigator.clipboard || typeof navigator.clipboard.read !== 'function') {
      showToast(t('toast_paste_hint'), 'warn');
      return;
    }
    try {
      const items = await navigator.clipboard.read();
      for (const item of items) {
        const imgType = item.types.find((tp) => tp.startsWith('image/'));
        if (imgType) {
          const blob = await item.getType(imgType);
          await scanBlob(blob);
          return;
        }
      }
      showToast(t('toast_paste_empty'), 'warn');
    } catch (_) {
      showToast(t('toast_paste_hint'), 'warn');
    }
  }

  function handleWindowPaste(event) {
    // Ignore paste while user is typing in search box
    if (document.activeElement && document.activeElement.tagName === 'INPUT') return;
    const cd = event.clipboardData;
    if (!cd || !cd.items) return;

    for (const item of cd.items) {
      if (item.type && item.type.startsWith('image/')) {
        const blob = item.getAsFile();
        if (blob) {
          event.preventDefault();
          scanBlob(blob);
          return;
        }
      }
    }
  }

  // =========================================================================
  // 12. History Drawer & Guide Modal
  // =========================================================================

  function renderHistory() {
    const list = $('history-list');
    const empty = $('history-empty');
    const search = ($('history-search') ? $('history-search').value : '').trim().toLowerCase();
    if (!list || !empty) return;

    const sorted = [...state.history].sort((a, b) => {
      if (Boolean(a.pinned) !== Boolean(b.pinned)) return a.pinned ? -1 : 1;
      return (b.ts || 0) - (a.ts || 0);
    });

    const filtered = search
      ? sorted.filter((it) =>
          (it.title || '').toLowerCase().includes(search) ||
          (it.raw || '').toLowerCase().includes(search) ||
          (it.kind || '').toLowerCase().includes(search)
        )
      : sorted;

    list.innerHTML = '';
    empty.hidden = filtered.length > 0;

    for (const item of filtered) {
      const card = document.createElement('div');
      card.className = `history-item${item.pinned ? ' pinned' : ''}`;

      const top = document.createElement('div');
      top.className = 'history-top';

      const meta = document.createElement('div');
      meta.className = 'history-meta';

      const kindSpan = document.createElement('span');
      kindSpan.className = 'history-kind';
      kindSpan.textContent = t(`kind_${item.kind || 'text'}`);

      const timeSpan = document.createElement('span');
      try {
        timeSpan.textContent = new Date(item.ts).toLocaleString(
          currentLang === 'en' ? 'en-US' : 'ru-RU',
          { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }
        );
      } catch (_) {
        timeSpan.textContent = '';
      }

      meta.append(kindSpan, timeSpan);
      top.append(meta);
      if (item.pinned) {
        const pinDot = document.createElement('span');
        pinDot.className = 'history-pin-dot';
        pinDot.setAttribute('aria-hidden', 'true');
        top.append(pinDot);
      }

      const title = document.createElement('div');
      title.className = 'history-title';
      title.textContent = item.title || truncate(item.raw, 48);
      title.addEventListener('click', () => {
        closeHistoryDrawer();
        showPayloadWithoutImage(item.raw);
      });

      const sub = document.createElement('div');
      sub.className = 'history-sub';
      sub.textContent = item.raw;

      const actions = document.createElement('div');
      actions.className = 'history-actions';

      const copyBtn = document.createElement('button');
      copyBtn.type = 'button';
      copyBtn.className = 'mini-btn';
      copyBtn.textContent = t('btn_copy');
      copyBtn.addEventListener('click', () => copyText(item.raw));

      const pinBtn = document.createElement('button');
      pinBtn.type = 'button';
      pinBtn.className = 'mini-btn';
      pinBtn.textContent = item.pinned ? t('unpin') : t('pin');
      pinBtn.addEventListener('click', () => {
        item.pinned = !item.pinned;
        saveHistory();
        renderHistory();
      });

      const delBtn = document.createElement('button');
      delBtn.type = 'button';
      delBtn.className = 'mini-btn';
      delBtn.textContent = t('del');
      delBtn.addEventListener('click', () => {
        state.history = state.history.filter((x) => x.id !== item.id);
        saveHistory();
        renderHistory();
      });

      actions.append(copyBtn, pinBtn, delBtn);
      card.append(top, title, sub, actions);
      list.appendChild(card);
    }
  }

  function openHistoryDrawer() {
    renderHistory();
    $('history-backdrop').hidden = false;
    $('history-drawer').hidden = false;
  }

  function closeHistoryDrawer() {
    $('history-backdrop').hidden = true;
    $('history-drawer').hidden = true;
  }

  function openGuideModal(initialTab) {
    if (initialTab) {
      selectGuideTab(initialTab);
    } else {
      const ua = navigator.userAgent || '';
      if (/iPhone|iPad|iPod/i.test(ua)) selectGuideTab('ios');
      else if (/Android/i.test(ua)) selectGuideTab('android');
      else selectGuideTab('desktop');
    }
    $('guide-backdrop').hidden = false;
    $('guide-modal').hidden = false;
  }

  function closeGuideModal() {
    $('guide-backdrop').hidden = true;
    $('guide-modal').hidden = true;
  }

  function selectGuideTab(tabName) {
    document.querySelectorAll('[data-guide-tab]').forEach((btn) => {
      const isActive = btn.dataset.guideTab === tabName;
      btn.classList.toggle('active', isActive);
      btn.setAttribute('aria-selected', String(isActive));
    });
    ['android', 'ios', 'desktop'].forEach((name) => {
      const panel = $(`guide-panel-${name}`);
      if (panel) panel.hidden = name !== tabName;
    });
  }

  // =========================================================================
  // 13. Language Switching
  // =========================================================================

  function applyLanguage(lang, opts = {}) {
    const persist = opts.persist !== false;
    currentLang = lang === 'en' ? 'en' : 'ru';
    if (persist) {
      try { localStorage.setItem(STORAGE_LANG_KEY, currentLang); } catch (_) {}
    }
    document.documentElement.lang = currentLang;
    document.title = t('page_title');

    $('btn-lang-ru').classList.toggle('active', currentLang === 'ru');
    $('btn-lang-en').classList.toggle('active', currentLang === 'en');

    document.querySelectorAll('[data-i18n]').forEach((el) => {
      const key = el.getAttribute('data-i18n');
      const val = t(key);
      if (val.includes('<b>') || val.includes('<code>')) {
        el.innerHTML = val;
      } else {
        el.textContent = val;
      }
    });

    document.querySelectorAll('[data-i18n-placeholder]').forEach((el) => {
      el.setAttribute('placeholder', t(el.getAttribute('data-i18n-placeholder')));
    });

    // Update header icon button tooltips & theme button labels
    const histBtn = $('btn-open-history');
    if (histBtn) {
      histBtn.setAttribute('aria-label', t('btn_open_history_aria'));
      histBtn.setAttribute('title', t('btn_history'));
    }
    const guideBtn = $('btn-open-guide');
    if (guideBtn) {
      guideBtn.setAttribute('aria-label', t('btn_open_guide_aria'));
      guideBtn.setAttribute('title', t('btn_guide'));
    }
    updateThemeToggleUi();

    // Update screen capture hint if unsupported
    const screenSupported = Boolean(
      navigator.mediaDevices && typeof navigator.mediaDevices.getDisplayMedia === 'function'
    );
    if (!screenSupported) {
      const sub = $('screen-capture-sub');
      if (sub) sub.textContent = t('action_screen_unavail');
      const btn = $('btn-screen-capture');
      if (btn) {
        btn.classList.add('tile-disabled');
        btn.setAttribute('title', t('action_screen_unavail'));
      }
    }

    // Re-parse active detections in the new language
    if (state.detections.length > 0) {
      if (state.decodeMs > 0) {
        const scanLat = $('scan-meta-latency');
        if (scanLat) scanLat.textContent = `${state.decodeMs} ${t('latency_unit')}`;
      }
      state.payloads = state.detections.map((d) => parsePayload(d.rawText, currentLang));
      renderQrTabs();
      renderActiveActionCard();
    }
    renderHistory();
    renderUpdateBannerState();
    renderReleaseModalContent();
  }

  // =========================================================================
  // 14. Initialization & Event Listeners
  // =========================================================================

  function bindEvents() {
    // Language & Theme toggles
    $('btn-lang-ru').addEventListener('click', () => applyLanguage('ru'));
    $('btn-lang-en').addEventListener('click', () => applyLanguage('en'));
    const themeToggleBtn = $('btn-theme-toggle');
    if (themeToggleBtn) {
      themeToggleBtn.addEventListener('click', () => {
        applyTheme(currentTheme === 'dark' ? 'light' : 'dark', { persist: true });
      });
    }

    // File picker
    const fileInput = $('file-input');
    const triggerFilePick = () => fileInput.click();
    $('btn-pick-file').addEventListener('click', (e) => {
      e.stopPropagation();
      triggerFilePick();
    });
    $('btn-retry-pick').addEventListener('click', triggerFilePick);
    fileInput.addEventListener('change', (e) => {
      const file = e.target.files && e.target.files[0];
      if (file) scanBlob(file);
      fileInput.value = '';
    });

    // Drop zone & global drag-and-drop
    const dropZone = $('drop-zone');
    const winOverlay = $('window-drop-overlay');
    let dragCounter = 0;

    dropZone.addEventListener('click', triggerFilePick);

    window.addEventListener('dragenter', (e) => {
      if (!e.dataTransfer || !Array.from(e.dataTransfer.types || []).includes('Files')) return;
      e.preventDefault();
      dragCounter += 1;
      winOverlay.hidden = false;
      dropZone.classList.add('drag-active');
    });
    window.addEventListener('dragover', (e) => {
      if (!e.dataTransfer || !Array.from(e.dataTransfer.types || []).includes('Files')) return;
      e.preventDefault();
    });
    window.addEventListener('dragleave', () => {
      dragCounter = Math.max(0, dragCounter - 1);
      if (dragCounter === 0) {
        winOverlay.hidden = true;
        dropZone.classList.remove('drag-active');
      }
    });
    window.addEventListener('drop', (e) => {
      e.preventDefault();
      dragCounter = 0;
      winOverlay.hidden = true;
      dropZone.classList.remove('drag-active');
      const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (file) scanBlob(file);
    });

    // Clipboard paste (button + Ctrl+V)
    $('btn-paste').addEventListener('click', handleClipboardReadButton);
    window.addEventListener('paste', handleWindowPaste);

    // Screen capture & Camera
    $('btn-screen-capture').addEventListener('click', startScreenCaptureScanner);
    $('btn-camera').addEventListener('click', startCameraScanner);

    // Live scanner controls
    $('btn-live-snap').addEventListener('click', async () => {
      setScanningBusy(true);
      try {
        const res = await captureLiveFrame(true);
        stopLiveCapture();
        if (res) showDecodedResults(res);
      } finally {
        setScanningBusy(false);
      }
    });
    $('btn-live-stop').addEventListener('click', stopLiveCapture);
    $('btn-live-torch').addEventListener('click', async () => {
      if (!state.liveStream) return;
      const track = state.liveStream.getVideoTracks()[0];
      if (!track) return;
      state.torchOn = !state.torchOn;
      try {
        await track.applyConstraints({ advanced: [{ torch: state.torchOn }] });
      } catch (_) {
        state.torchOn = false;
      }
    });
    $('btn-live-switch').addEventListener('click', () => {
      state.facingMode = state.facingMode === 'environment' ? 'user' : 'environment';
      startCameraScanner();
    });

    // Canvas click-to-select QR bounding box
    $('preview-canvas').addEventListener('click', (e) => {
      if (state.detections.length <= 1 || !state.imageWidth) return;
      const canvas = $('preview-canvas');
      const rect = canvas.getBoundingClientRect();
      const clickX = ((e.clientX - rect.left) / rect.width) * state.imageWidth;
      const clickY = ((e.clientY - rect.top) / rect.height) * state.imageHeight;

      const hit = state.detections.findIndex((d) =>
        clickX >= d.bbox.x &&
        clickX <= d.bbox.x + d.bbox.width &&
        clickY >= d.bbox.y &&
        clickY <= d.bbox.y + d.bbox.height
      );
      if (hit >= 0 && hit !== state.selectedIndex) {
        state.selectedIndex = hit;
        state.revealSecret = false;
        state.revealWifiPass = false;
        renderPreviewCanvas();
        renderQrTabs();
        renderActiveActionCard();
      }
    });

    // Result card buttons
    $('btn-clear-result').addEventListener('click', () => {
      $('results-section').hidden = true;
      state.detections = [];
      state.payloads = [];
      state.sourceImage = null;
    });

    $('danger-confirm-checkbox').addEventListener('change', (e) => {
      $('btn-primary-action').disabled = !e.target.checked;
    });

    $('btn-primary-action').addEventListener('click', executePrimaryAction);
    $('btn-copy').addEventListener('click', () => {
      const payload = state.payloads[state.selectedIndex];
      if (payload) copyText(payload.raw);
    });
    $('btn-send-pc').addEventListener('click', sendActiveToDesktop);
    $('btn-web-share').addEventListener('click', async () => {
      const payload = state.payloads[state.selectedIndex];
      if (!payload || typeof navigator.share !== 'function') return;
      try {
        await navigator.share({
          title: payload.title,
          text: payload.raw,
          url: /^https?:\/\//i.test(payload.raw) ? payload.raw : undefined,
        });
      } catch (_) {}
    });
    $('btn-toggle-raw-mask').addEventListener('click', () => {
      state.revealSecret = !state.revealSecret;
      renderActiveActionCard();
    });

    // History drawer
    $('btn-open-history').addEventListener('click', openHistoryDrawer);
    $('btn-close-history').addEventListener('click', closeHistoryDrawer);
    $('history-backdrop').addEventListener('click', closeHistoryDrawer);
    $('history-search').addEventListener('input', renderHistory);
    $('btn-clear-history').addEventListener('click', () => {
      state.history = state.history.filter((it) => it.pinned);
      saveHistory();
      renderHistory();
      showToast(t('toast_history_cleared'));
    });

    // Guide modal
    $('btn-open-guide').addEventListener('click', () => openGuideModal());
    $('btn-close-guide').addEventListener('click', closeGuideModal);
    $('guide-backdrop').addEventListener('click', closeGuideModal);
    document.querySelectorAll('[data-guide-tab]').forEach((btn) => {
      btn.addEventListener('click', () => selectGuideTab(btn.dataset.guideTab));
    });

    // Version pill, Release Notes & OTA Update Banner
    $('version-pill').addEventListener('click', openReleaseModal);
    $('btn-footer-updates').addEventListener('click', openReleaseModal);
    $('btn-close-release').addEventListener('click', closeReleaseModal);
    $('release-backdrop').addEventListener('click', closeReleaseModal);
    $('btn-check-updates-now').addEventListener('click', () => checkForUpdates({ manual: true }));
    $('btn-release-apply-update').addEventListener('click', applyAppUpdate);
    $('btn-update-reload').addEventListener('click', applyAppUpdate);
    $('btn-update-details').addEventListener('click', () => {
      openReleaseModal();
    });
    $('btn-update-dismiss').addEventListener('click', () => {
      state.updateBannerDismissed = true;
      const banner = $('update-banner');
      if (banner) banner.hidden = true;
    });

    // Escape closes modals / drawers / live view
    window.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        closeGuideModal();
        closeReleaseModal();
        closeHistoryDrawer();
        if (state.liveStream) stopLiveCapture();
      }
    });

    // PWA Install Prompt
    const triggerInstall = async () => {
      if (!state.deferredInstallPrompt) return;
      state.deferredInstallPrompt.prompt();
      try {
        await state.deferredInstallPrompt.userChoice;
      } catch (_) {}
      state.deferredInstallPrompt = null;
      $('btn-install-pwa').hidden = true;
      $('btn-guide-install-pwa').hidden = true;
    };
    window.addEventListener('beforeinstallprompt', (e) => {
      e.preventDefault();
      state.deferredInstallPrompt = e;
      $('btn-install-pwa').hidden = false;
      $('btn-guide-install-pwa').hidden = false;
    });
    $('btn-install-pwa').addEventListener('click', triggerInstall);
    $('btn-guide-install-pwa').addEventListener('click', triggerInstall);
  }

  // =========================================================================
  // 15. OTA Auto-Update Lifecycle (Service Worker + Live version.json)
  // =========================================================================

  function parseSemver(ver) {
    const cleaned = String(ver || '').trim().replace(/^v/i, '');
    const m = cleaned.match(/^(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:[-+](.+))?$/);
    if (!m) return [0, 0, 0, ''];
    return [
      Number.parseInt(m[1], 10) || 0,
      Number.parseInt(m[2] || '0', 10) || 0,
      Number.parseInt(m[3] || '0', 10) || 0,
      m[4] || '',
    ];
  }

  function isNewerVersion(latest, current) {
    const a = parseSemver(latest);
    const b = parseSemver(current);
    for (let i = 0; i < 3; i += 1) {
      if (a[i] !== b[i]) return a[i] > b[i];
    }
    if (a[3] === b[3]) return false;
    if (!a[3] && b[3]) return true;
    if (a[3] && !b[3]) return false;
    return a[3] > b[3];
  }

  function isSafeHttpsUrl(url) {
    try {
      const parsed = new URL(String(url || ''));
      return parsed.protocol === 'https:';
    } catch (_) {
      return false;
    }
  }

  function hasPendingUpdate() {
    return Boolean(state.waitingWorker || state.manifestHasUpdate);
  }

  function renderUpdateBannerState() {
    const banner = $('update-banner');
    const pill = $('version-pill');
    const textEl = $('update-banner-text');
    const notesEl = $('update-banner-notes');
    const detailsBtn = $('btn-update-details');

    const updateReady = hasPendingUpdate();
    if (pill) {
      pill.textContent = `v${APP_VERSION}`;
      pill.classList.toggle('has-update', updateReady);
    }

    if (!banner) return;
    if (!updateReady || state.updateBannerDismissed) {
      banner.hidden = true;
      return;
    }

    const remoteVer = state.releaseManifest && state.releaseManifest.version
      ? String(state.releaseManifest.version).replace(/^v/i, '')
      : '';
    if (textEl) {
      textEl.textContent = remoteVer && isNewerVersion(remoteVer, APP_VERSION)
        ? t('update_banner_text_ver', { v: remoteVer })
        : t('update_banner_text');
    }

    const notes = state.releaseManifest && state.releaseManifest.release_notes
      ? String(state.releaseManifest.release_notes).trim()
      : '';
    if (notesEl) {
      if (notes) {
        notesEl.textContent = truncate(notes, 96);
        notesEl.hidden = false;
      } else {
        notesEl.hidden = true;
      }
    }
    if (detailsBtn) {
      detailsBtn.hidden = !state.releaseManifest;
    }
    banner.hidden = false;
  }

  function renderReleaseModalContent() {
    const currentPill = $('release-current-pill');
    const statusEl = $('release-remote-status');
    const notesWrap = $('release-notes-wrap');
    const notesText = $('release-notes-text');
    const listEl = $('release-downloads-list');
    const releasesLink = $('link-github-releases');
    const applyBtn = $('btn-release-apply-update');

    if (currentPill) currentPill.textContent = `v${APP_VERSION}`;

    const manifest = state.releaseManifest;
    const remoteVer = manifest && manifest.version ? String(manifest.version).replace(/^v/i, '') : '';

    if (statusEl) {
      if (state.updateCheckState === 'checking') {
        statusEl.textContent = t('update_status_checking');
      } else if (hasPendingUpdate()) {
        statusEl.textContent = remoteVer
          ? t('update_status_available', { v: remoteVer })
          : t('update_banner_text');
      } else if (state.updateCheckState === 'latest') {
        statusEl.textContent = t('update_status_latest');
      } else if (state.updateCheckState === 'offline') {
        statusEl.textContent = t('update_status_offline');
      } else {
        statusEl.textContent = t('update_status_idle');
      }
    }

    if (notesWrap && notesText) {
      const notes = manifest && manifest.release_notes ? String(manifest.release_notes).trim() : '';
      if (notes) {
        notesText.textContent = notes;
        notesWrap.hidden = false;
      } else {
        notesWrap.hidden = true;
      }
    }

    if (releasesLink) {
      const pageUrl = manifest && isSafeHttpsUrl(manifest.release_page_url)
        ? manifest.release_page_url
        : RELEASES_FALLBACK_URL;
      releasesLink.href = pageUrl;
    }

    if (applyBtn) {
      applyBtn.hidden = !hasPendingUpdate();
    }

    if (listEl) {
      const assets = (manifest && manifest.assets && typeof manifest.assets === 'object') ? manifest.assets : {};
      const entries = [
        { key: 'windows_exe', labelKey: 'dl_windows', fallbackFile: 'ScreenQR.exe', fallbackUrl: RELEASES_FALLBACK_URL },
        { key: 'android_apk', labelKey: 'dl_android', fallbackFile: 'ScreenQR-android.apk', fallbackUrl: RELEASES_FALLBACK_URL },
        { key: 'macos_zip', labelKey: 'dl_macos', fallbackFile: 'ScreenQR-macos-universal.zip', fallbackUrl: RELEASES_FALLBACK_URL },
        { key: 'linux_tar', labelKey: 'dl_linux', fallbackFile: 'ScreenQR-linux-x64.tar.gz', fallbackUrl: RELEASES_FALLBACK_URL },
        { key: 'ios_shortcut', labelKey: 'dl_ios', fallbackFile: 'ScreenQR-BackTap.shortcut', fallbackUrl: IOS_SHORTCUT_FALLBACK_URL },
      ];

      listEl.innerHTML = '';
      for (const item of entries) {
        const asset = assets[item.key] || {};
        const href = isSafeHttpsUrl(asset.url) ? asset.url : item.fallbackUrl;
        const filename = asset.name ? String(asset.name) : item.fallbackFile;

        const a = document.createElement('a');
        a.className = 'download-card';
        a.href = href;
        a.target = '_blank';
        a.rel = 'noopener noreferrer';

        const plat = document.createElement('span');
        plat.className = 'download-card-platform';
        plat.textContent = t(item.labelKey);

        const fileSpan = document.createElement('span');
        fileSpan.className = 'download-card-file';
        fileSpan.textContent = filename;

        a.append(plat, fileSpan);
        listEl.appendChild(a);
      }
    }
  }

  function openReleaseModal() {
    renderReleaseModalContent();
    $('release-backdrop').hidden = false;
    $('release-modal').hidden = false;
    if (!state.releaseManifest) {
      checkForUpdates({ manual: false });
    }
  }

  function closeReleaseModal() {
    $('release-backdrop').hidden = true;
    $('release-modal').hidden = true;
  }

  function notifyWaitingWorker(worker) {
    if (!worker) return;
    state.waitingWorker = worker;
    state.updateBannerDismissed = false;
    if (state.updateCheckState !== 'available') {
      state.updateCheckState = 'available';
    }
    renderUpdateBannerState();
    renderReleaseModalContent();
  }

  function applyAppUpdate() {
    const waiting = state.waitingWorker || (state.swRegistration && state.swRegistration.waiting);
    if (waiting) {
      try {
        waiting.postMessage({ type: 'SKIP_WAITING' });
      } catch (_) {
        window.location.reload();
        return;
      }
      // Fallback reload if controllerchange does not fire promptly
      setTimeout(() => {
        if (!state.swRefreshing) {
          state.swRefreshing = true;
          window.location.reload();
        }
      }, 1500);
      return;
    }

    if (state.swRegistration) {
      state.swRegistration.update().finally(() => {
        window.location.reload();
      });
    } else {
      window.location.reload();
    }
  }

  async function checkVersionManifest({ manual = false } = {}) {
    if (window.location.protocol !== 'http:' && window.location.protocol !== 'https:') return null;
    state.updateCheckState = 'checking';
    renderReleaseModalContent();

    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    const timer = controller ? setTimeout(() => controller.abort(), 4500) : null;
    try {
      const res = await fetch(`${VERSION_MANIFEST_URL}?t=${Date.now()}`, {
        method: 'GET',
        cache: 'no-store',
        signal: controller ? controller.signal : undefined,
      });
      if (!res.ok) {
        state.updateCheckState = navigator.onLine ? 'idle' : 'offline';
        renderReleaseModalContent();
        return null;
      }
      const data = await res.json();
      if (!data || typeof data !== 'object' || !data.version) {
        state.updateCheckState = 'idle';
        renderReleaseModalContent();
        return null;
      }
      state.releaseManifest = data;
      const newer = isNewerVersion(data.version, APP_VERSION);
      state.manifestHasUpdate = newer;
      if (newer) {
        state.updateBannerDismissed = false;
        state.updateCheckState = 'available';
        if (state.swRegistration) {
          state.swRegistration.update().catch(() => {});
        }
        if (manual) showToast(t('toast_update_ready'));
      } else if (state.waitingWorker) {
        state.updateCheckState = 'available';
        if (manual) showToast(t('toast_update_ready'));
      } else {
        state.updateCheckState = 'latest';
        if (manual) showToast(t('toast_up_to_date'));
      }
      renderUpdateBannerState();
      renderReleaseModalContent();
      return data;
    } catch (_) {
      state.updateCheckState = navigator.onLine ? 'idle' : 'offline';
      renderReleaseModalContent();
      return null;
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  async function checkForUpdates({ manual = false } = {}) {
    if (state.swRegistration) {
      try {
        await state.swRegistration.update();
        if (state.swRegistration.waiting) {
          notifyWaitingWorker(state.swRegistration.waiting);
        }
      } catch (_) {}
    }
    return checkVersionManifest({ manual });
  }

  function registerServiceWorker() {
    if (!('serviceWorker' in navigator)) return;
    const isSecure = window.isSecureContext || window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1';
    if (!isSecure) return;

    let hadController = Boolean(navigator.serviceWorker.controller);

    navigator.serviceWorker.addEventListener('controllerchange', () => {
      if (!hadController) {
        hadController = true;
        return;
      }
      if (state.swRefreshing) return;
      state.swRefreshing = true;
      window.location.reload();
    });

    navigator.serviceWorker.register('./sw.js', { scope: './' })
      .then((reg) => {
        state.swRegistration = reg;

        // If an updated Service Worker is already waiting on load, show banner immediately
        if (reg.waiting && navigator.serviceWorker.controller) {
          notifyWaitingWorker(reg.waiting);
        }

        reg.addEventListener('updatefound', () => {
          const newWorker = reg.installing;
          if (!newWorker) return;
          newWorker.addEventListener('statechange', () => {
            if (newWorker.state === 'installed' && navigator.serviceWorker.controller) {
              notifyWaitingWorker(newWorker);
            }
          });
        });

        // Proactively check for an updated SW on startup
        state.lastSwCheckTs = Date.now();
        reg.update().catch(() => {});

        // Re-check whenever user returns to the app / foregrounds PWA
        document.addEventListener('visibilitychange', () => {
          if (document.visibilityState !== 'visible') return;
          const now = Date.now();
          if (now - state.lastSwCheckTs < 30000) return;
          state.lastSwCheckTs = now;
          reg.update().catch(() => {});
          checkVersionManifest({ manual: false });
        });

        window.addEventListener('online', () => {
          reg.update().catch(() => {});
          checkVersionManifest({ manual: false });
        });
      })
      .catch(() => {});
  }

  function handleLaunchQueueAndShortcuts() {
    if (window.launchQueue && typeof window.launchQueue.setConsumer === 'function') {
      window.launchQueue.setConsumer(async (launchParams) => {
        if (!launchParams || !launchParams.files || launchParams.files.length === 0) return;
        try {
          const file = await launchParams.files[0].getFile();
          if (file) scanBlob(file);
        } catch (_) {}
      });
    }

    const action = new URLSearchParams(window.location.search).get('action');
    if (action === 'camera') {
      startCameraScanner();
    } else if (action === 'clipboard') {
      handleClipboardReadButton();
    }
  }

  async function init() {
    state.history = loadHistory();
    updateHistoryCount();
    applyTheme(currentTheme, { persist: false });
    initThemeWatcher();
    const pasteKbd = $('paste-kbd');
    if (pasteKbd && /Mac|iPhone|iPad|iPod/i.test(navigator.platform || navigator.userAgent || '')) {
      pasteKbd.textContent = '⌘V';
    }
    bindEvents();
    applyLanguage(currentLang, { persist: false });
    registerServiceWorker();
    checkCompanionServer();
    checkVersionManifest({ manual: false });
    getNativeBarcodeDetector(); // warm up capability probe

    const handledShare = await consumeSharedPayloadFromSw();
    if (!handledShare) {
      handleLaunchQueueAndShortcuts();
    }
  }

  // Expose clean API for diagnostics & E2E verification
  window.ScreenQR = {
    version: APP_VERSION,
    decodeImageSource,
    parsePayload,
    assessUrlRisk,
    scanBlob,
    checkForUpdates,
    applyAppUpdate,
    parseSemver,
    isNewerVersion,
    setTheme: (theme) => applyTheme(theme, { persist: true }),
    getTheme: () => currentTheme,
    applyLanguage,
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
