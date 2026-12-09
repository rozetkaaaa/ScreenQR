#!/usr/bin/env bash
# ScreenQR macOS 1-command installer (zero-sudo, LaunchAgent reboot-persistent)
set -euo pipefail

DRY_RUN=0
NO_START=0

usage() {
    cat <<'EOF'
Usage: install.sh [--dry-run] [--no-start] [--help]

Installs ScreenQR into ~/Applications/ScreenQR.app, registers the
~/Library/LaunchAgents/com.screenqr.agent.plist background daemon
(RunAtLoad=true, KeepAlive=true), and checks Screen Recording and
Accessibility permissions.
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --dry-run)  DRY_RUN=1; shift ;;
        --no-start) NO_START=1; shift ;;
        -h|--help)  usage; exit 0 ;;
        *)          echo "[ERROR] Unknown option: $1" >&2; usage; exit 2 ;;
    esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
APP_BUNDLE="${HOME}/Applications/ScreenQR.app"
APP_CONTENTS="${APP_BUNDLE}/Contents"
APP_MACOS="${APP_CONTENTS}/MacOS"
APP_RESOURCES="${APP_CONTENTS}/Resources"
APP_BIN="${APP_MACOS}/ScreenQR"
VENV_DIR="${APP_RESOURCES}/venv"
PWA_DEST="${APP_RESOURCES}/mobile/pwa"
LOG_DIR="${HOME}/Library/Logs/ScreenQR"
LAUNCH_AGENTS_DIR="${HOME}/Library/LaunchAgents"
PLIST_DEST="${LAUNCH_AGENTS_DIR}/com.screenqr.agent.plist"
PLIST_TPL="${SCRIPT_DIR}/com.screenqr.agent.plist.tpl"
LABEL="com.screenqr.agent"

log_step() {
    if [[ "$DRY_RUN" -eq 1 ]]; then
        printf "[DRY-RUN] %s\n" "$1"
    else
        printf "[ScreenQR] %s\n" "$1"
    fi
}

find_python() {
    local candidate
    for candidate in "${REPO_ROOT}/.venv/bin/python3" python3.13 python3.12 python3.11 python3.10 python3 python; do
        if command -v "$candidate" >/dev/null 2>&1 || [[ -x "$candidate" ]]; then
            local py_bin
            py_bin="$(command -v "$candidate" 2>/dev/null || echo "$candidate")"
            if "$py_bin" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
                printf "%s\n" "$py_bin"
                return 0
            fi
        fi
    done
    return 1
}

echo ""
echo "============================================================"
echo "  ScreenQR v1.0.0 - macOS Installer (LaunchAgent)"
echo "============================================================"
echo "  App bundle : ${APP_BUNDLE}"
echo "  LaunchAgent: ${PLIST_DEST}"
echo "  Flags      : dry_run=${DRY_RUN}, no_start=${NO_START}"
echo ""

# 1. Stop existing LaunchAgent if loaded
if [[ "$DRY_RUN" -eq 0 ]]; then
    if command -v launchctl >/dev/null 2>&1; then
        launchctl bootout "gui/$(id -u)/${LABEL}" >/dev/null 2>&1 || \
            launchctl unload "${PLIST_DEST}" >/dev/null 2>&1 || true
    fi
    pkill -f "ScreenQR.app/Contents/MacOS/ScreenQR" >/dev/null 2>&1 || true
else
    log_step "Would stop existing LaunchAgent (${LABEL}) if running."
fi

# 2. Prepare bundle structure
log_step "Creating application bundle under ${APP_BUNDLE}..."
if [[ "$DRY_RUN" -eq 0 ]]; then
    mkdir -p "${APP_MACOS}" "${APP_RESOURCES}" "${LOG_DIR}" "${LAUNCH_AGENTS_DIR}"
fi

# Write Info.plist for ScreenQR.app (LSUIElement=true -> menu-bar app, zero Dock clutter)
log_step "Writing ${APP_CONTENTS}/Info.plist..."
if [[ "$DRY_RUN" -eq 0 ]]; then
    cat > "${APP_CONTENTS}/Info.plist" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDevelopmentRegion</key>
    <string>en</string>
    <key>CFBundleDisplayName</key>
    <string>ScreenQR</string>
    <key>CFBundleExecutable</key>
    <string>ScreenQR</string>
    <key>CFBundleIdentifier</key>
    <string>com.screenqr.app</string>
    <key>CFBundleInfoDictionaryVersion</key>
    <string>6.0</string>
    <key>CFBundleName</key>
    <string>ScreenQR</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>1.0.0</string>
    <key>CFBundleVersion</key>
    <string>1.0.0</string>
    <key>LSMinimumSystemVersion</key>
    <string>12.0</string>
    <key>LSUIElement</key>
    <true/>
    <key>NSHighResolutionCapable</key>
    <true/>
    <key>NSScreenCaptureUsageDescription</key>
    <string>ScreenQR captures your display locally in memory to decode QR codes on screen. No screenshots ever leave your Mac.</string>
</dict>
</plist>
EOF
fi

# 3. Install standalone binary/bundle (release DMG/ZIP or repo dist/) OR isolated venv
STANDALONE_DIR=""
STANDALONE_FILE=""
if [[ -f "${SCRIPT_DIR}/runtime/ScreenQR" && -x "${SCRIPT_DIR}/runtime/ScreenQR" ]]; then
    STANDALONE_DIR="${SCRIPT_DIR}/runtime"
elif [[ -f "${SCRIPT_DIR}/dist/ScreenQR/ScreenQR" && -x "${SCRIPT_DIR}/dist/ScreenQR/ScreenQR" ]]; then
    STANDALONE_DIR="${SCRIPT_DIR}/dist/ScreenQR"
elif [[ -f "${SCRIPT_DIR}/dist/ScreenQR" && -x "${SCRIPT_DIR}/dist/ScreenQR" && -d "${SCRIPT_DIR}/dist/_internal" ]]; then
    STANDALONE_DIR="${SCRIPT_DIR}/dist"
elif [[ -f "${REPO_ROOT}/dist/ScreenQR/ScreenQR" && -x "${REPO_ROOT}/dist/ScreenQR/ScreenQR" ]]; then
    STANDALONE_DIR="${REPO_ROOT}/dist/ScreenQR"
elif [[ -f "${SCRIPT_DIR}/dist/ScreenQR" && -x "${SCRIPT_DIR}/dist/ScreenQR" ]]; then
    STANDALONE_FILE="${SCRIPT_DIR}/dist/ScreenQR"
elif [[ -f "${SCRIPT_DIR}/ScreenQR" && -x "${SCRIPT_DIR}/ScreenQR" ]]; then
    STANDALONE_FILE="${SCRIPT_DIR}/ScreenQR"
elif [[ -f "${REPO_ROOT}/dist/ScreenQR" && -x "${REPO_ROOT}/dist/ScreenQR" ]]; then
    STANDALONE_FILE="${REPO_ROOT}/dist/ScreenQR"
fi

if [[ -n "$STANDALONE_DIR" ]]; then
    log_step "Detected standalone macOS runtime bundle: ${STANDALONE_DIR}"
    if [[ "$DRY_RUN" -eq 0 ]]; then
        rm -rf "${APP_RESOURCES}/runtime"
        cp -R "${STANDALONE_DIR}" "${APP_RESOURCES}/runtime"
        chmod +x "${APP_RESOURCES}/runtime/ScreenQR"
        cat > "${APP_BIN}" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "$0")/../Resources/runtime" && pwd)"
exec "${DIR}/ScreenQR" "$@"
EOF
        chmod +x "${APP_BIN}"
    fi
elif [[ -n "$STANDALONE_FILE" ]]; then
    log_step "Detected standalone macOS binary: ${STANDALONE_FILE}"
    if [[ "$DRY_RUN" -eq 0 ]]; then
        cp "${STANDALONE_FILE}" "${APP_BIN}"
        chmod +x "${APP_BIN}"
    fi
else
    log_step "Setting up isolated Python virtual environment in ${VENV_DIR}..."
    PYTHON_BIN="$(find_python || true)"
    if [[ -z "$PYTHON_BIN" ]]; then
        if [[ "$DRY_RUN" -eq 1 ]]; then
            log_step "Python 3.10+ not detected in PATH (would require python3 >= 3.10 on real install)."
        else
            echo "[ERROR] Python 3.10+ is required on macOS. Install via Homebrew: brew install python python-tk" >&2
            exit 1
        fi
    else
        log_step "Using Python: ${PYTHON_BIN}"
    fi
    if [[ "$DRY_RUN" -eq 0 ]]; then
        if [[ ! -x "${VENV_DIR}/bin/python" ]]; then
            "${PYTHON_BIN}" -m venv "${VENV_DIR}"
        fi
        rm -rf "${APP_RESOURCES}/desktop"
        cp -R "${REPO_ROOT}/desktop" "${APP_RESOURCES}/desktop"
        "${VENV_DIR}/bin/python" -m pip install --disable-pip-version-check --quiet "${APP_RESOURCES}/desktop"

        cat > "${APP_BIN}" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
APP_RES="$(cd "$(dirname "$0")/../Resources" && pwd)"
export SCREENQR_PWA_DIR="${APP_RES}/mobile/pwa"
exec "${APP_RES}/venv/bin/python" -m screenqr "$@"
EOF
        chmod +x "${APP_BIN}"
    fi
fi

# Copy mobile/pwa assets & uninstaller into bundle
PWA_SRC=""
if [[ -d "${REPO_ROOT}/mobile/pwa" ]]; then
    PWA_SRC="${REPO_ROOT}/mobile/pwa"
elif [[ -n "${STANDALONE_DIR}" && -d "${STANDALONE_DIR}/_internal/mobile/pwa" ]]; then
    PWA_SRC="${STANDALONE_DIR}/_internal/mobile/pwa"
elif [[ -d "${SCRIPT_DIR}/mobile/pwa" ]]; then
    PWA_SRC="${SCRIPT_DIR}/mobile/pwa"
fi
if [[ -n "$PWA_SRC" ]]; then
    log_step "Bundling mobile/pwa companion assets (${PWA_SRC}) -> ${PWA_DEST}..."
    if [[ "$DRY_RUN" -eq 0 ]]; then
        rm -rf "${PWA_DEST}"
        mkdir -p "$(dirname "${PWA_DEST}")"
        cp -R "${PWA_SRC}" "${PWA_DEST}"
    fi
fi

if [[ -f "${REPO_ROOT}/installers/windows/screenqr.png" && "$DRY_RUN" -eq 0 ]]; then
    cp "${REPO_ROOT}/installers/windows/screenqr.png" "${APP_RESOURCES}/screenqr.png"
fi
if [[ -f "${SCRIPT_DIR}/uninstall.sh" && "$DRY_RUN" -eq 0 ]]; then
    cp "${SCRIPT_DIR}/uninstall.sh" "${APP_RESOURCES}/uninstall.sh"
    chmod +x "${APP_RESOURCES}/uninstall.sh"
fi

# 4. Render & install LaunchAgent plist (RunAtLoad=true, KeepAlive=true)
log_step "Installing LaunchAgent -> ${PLIST_DEST}..."
if [[ ! -f "${PLIST_TPL}" ]]; then
    echo "[ERROR] Missing template: ${PLIST_TPL}" >&2
    exit 1
fi

if [[ "$DRY_RUN" -eq 0 ]]; then
    sed \
        -e "s|__SCREENQR_BIN__|${APP_BIN}|g" \
        -e "s|__SCREENQR_HOME__|${APP_RESOURCES}|g" \
        -e "s|__SCREENQR_PWA_DIR__|${PWA_DEST}|g" \
        -e "s|__SCREENQR_LOG_DIR__|${LOG_DIR}|g" \
        "${PLIST_TPL}" > "${PLIST_DEST}"
    chmod 644 "${PLIST_DEST}"

    if [[ "$NO_START" -eq 0 ]] && command -v launchctl >/dev/null 2>&1; then
        log_step "Loading LaunchAgent (${LABEL})..."
        launchctl bootstrap "gui/$(id -u)" "${PLIST_DEST}" 2>/dev/null || \
            launchctl load -w "${PLIST_DEST}" 2>/dev/null || true
    fi
else
    log_step "Would render ${PLIST_TPL} -> ${PLIST_DEST} and load ${LABEL}."
fi

# 5. Check macOS Screen Recording & Accessibility permissions
check_macos_permissions() {
    if [[ "$(uname -s)" != "Darwin" ]]; then
        return 0
    fi
    local py_check
    py_check="$(find_python || true)"
    if [[ -z "$py_check" ]]; then
        return 0
    fi
    "$py_check" - <<'PYEOF' || true
import ctypes
import ctypes.util

def check_screen_recording():
    try:
        cg_path = ctypes.util.find_library("CoreGraphics")
        if not cg_path:
            return None
        cg = ctypes.CDLL(cg_path)
        cg.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool
        return bool(cg.CGPreflightScreenCaptureAccess())
    except Exception:
        return None

def check_accessibility():
    try:
        as_path = ctypes.util.find_library("ApplicationServices")
        if not as_path:
            return None
        app_svc = ctypes.CDLL(as_path)
        app_svc.AXIsProcessTrusted.restype = ctypes.c_bool
        return bool(app_svc.AXIsProcessTrusted())
    except Exception:
        return None

sr = check_screen_recording()
ax = check_accessibility()
print(f"  [Permission] Screen Recording : {'GRANTED' if sr else 'ACTION REQUIRED' if sr is False else 'UNKNOWN'}")
print(f"  [Permission] Accessibility    : {'GRANTED' if ax else 'ACTION REQUIRED' if ax is False else 'UNKNOWN'}")
PYEOF
}

echo ""
check_macos_permissions
echo ""
echo "============================================================"
if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "  [DRY-RUN COMPLETE] No files or LaunchAgents were modified."
else
    echo "  ScreenQR installed! / ScreenQR установлен!"
fi
echo ""
echo "  macOS Permissions Guide / Настройка прав macOS (1 раз):"
echo "  1) Screen Recording / Запись экрана (для захвата QR с экрана):"
echo "     System Settings -> Privacy & Security -> Screen & System Audio Recording"
echo "     Системные настройки -> Конфиденциальность и безопасность -> Запись экрана"
echo "     -> Включите ScreenQR.app (или Terminal/Python)."
echo "     Quick open: open 'x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture'"
echo ""
echo "  2) Accessibility / Универсальный доступ (для глобальных хоткеев):"
echo "     System Settings -> Privacy & Security -> Accessibility"
echo "     Системные настройки -> Конфиденциальность и безопасность -> Универсальный доступ"
echo "     -> Включите ScreenQR.app."
echo "     Quick open: open 'x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility'"
echo ""
echo "  Hotkeys / Горячие клавиши:"
echo "    Cmd+Shift+Q  -> Instant screen QR scan / Мгновенный скан экрана"
echo "    Cmd+Alt+Q    -> Hold-to-Scan live radar / Живой радар при удержании"
echo "    Cmd+Shift+A  -> Region snip QR scan / Выделение области"
echo "  Autostart: LaunchAgent active (RunAtLoad=true, KeepAlive=true)"
echo "============================================================"
echo ""
