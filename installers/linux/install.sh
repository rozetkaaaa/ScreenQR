#!/usr/bin/env bash
# ScreenQR Linux 1-command installer (X11 & Wayland auto-detect, systemd --user + XDG autostart)
set -euo pipefail

DRY_RUN=0
NO_START=0

usage() {
    cat <<'EOF'
Usage: install.sh [--dry-run] [--no-start] [--help]

Auto-detects X11 vs Wayland capture/clipboard helpers, installs ScreenQR under
~/.local/share/screenqr, links ~/.local/bin/screenqr, and configures reboot
persistence via systemd --user (Restart=always) + ~/.config/autostart/screenqr.desktop.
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
INSTALL_DIR="${HOME}/.local/share/screenqr"
BIN_DIR="${HOME}/.local/bin"
LAUNCHER="${BIN_DIR}/screenqr"
VENV_DIR="${INSTALL_DIR}/.venv"
PWA_DEST="${INSTALL_DIR}/mobile/pwa"
ICON_DIR="${HOME}/.local/share/icons/hicolor/256x256/apps"
ICON_DEST="${ICON_DIR}/screenqr.png"
SYSTEMD_DIR="${HOME}/.config/systemd/user"
SERVICE_DEST="${SYSTEMD_DIR}/screenqr.service"
AUTOSTART_DIR="${HOME}/.config/autostart"
AUTOSTART_DEST="${AUTOSTART_DIR}/screenqr.desktop"
APPS_DIR="${HOME}/.local/share/applications"
APP_DESKTOP_DEST="${APPS_DIR}/screenqr.desktop"

SERVICE_TPL="${SCRIPT_DIR}/screenqr.service.tpl"
DESKTOP_TPL="${SCRIPT_DIR}/screenqr.desktop.tpl"

log_step() {
    if [[ "$DRY_RUN" -eq 1 ]]; then
        printf "[DRY-RUN] %s\n" "$1"
    else
        printf "[ScreenQR] %s\n" "$1"
    fi
}

detect_pkg_hint() {
    local pkgs="$1"
    if command -v apt-get >/dev/null 2>&1; then
        echo "sudo apt install -y ${pkgs}"
    elif command -v dnf >/dev/null 2>&1; then
        echo "sudo dnf install -y ${pkgs}"
    elif command -v pacman >/dev/null 2>&1; then
        echo "sudo pacman -S --needed ${pkgs}"
    elif command -v zypper >/dev/null 2>&1; then
        echo "sudo zypper install -y ${pkgs}"
    else
        echo "Install via your distro package manager: ${pkgs}"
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

# Detect display session (Wayland vs X11)
SESSION_TYPE="${XDG_SESSION_TYPE:-}"
if [[ -z "$SESSION_TYPE" ]]; then
    if [[ -n "${WAYLAND_DISPLAY:-}" ]]; then
        SESSION_TYPE="wayland"
    elif [[ -n "${DISPLAY:-}" ]]; then
        SESSION_TYPE="x11"
    else
        SESSION_TYPE="unknown"
    fi
fi

echo ""
echo "============================================================"
echo "  ScreenQR v1.0.0 - Linux Installer (${SESSION_TYPE})"
echo "============================================================"
echo "  Install dir : ${INSTALL_DIR}"
echo "  Launcher    : ${LAUNCHER}"
echo "  Systemd unit: ${SERVICE_DEST}"
echo "  Autostart   : ${AUTOSTART_DEST}"
echo "  Flags       : dry_run=${DRY_RUN}, no_start=${NO_START}"
echo ""

# 1. Check display-server capture & clipboard tools
check_display_dependencies() {
    if [[ "$SESSION_TYPE" == "wayland" ]]; then
        log_step "Wayland session detected — checking screenshot & clipboard utilities..."
        local cap_found=""
        for tool in grim spectacle gnome-screenshot; do
            if command -v "$tool" >/dev/null 2>&1; then
                cap_found="$tool"
                break
            fi
        done
        if [[ -n "$cap_found" ]]; then
            echo "           [OK] Wayland screenshot backend: ${cap_found}"
        else
            echo "           [WARN] No Wayland screenshot helper found (grim / spectacle / gnome-screenshot)."
            echo "                  Recommended: $(detect_pkg_hint 'grim wl-clipboard')"
        fi

        if command -v wl-copy >/dev/null 2>&1; then
            echo "           [OK] Wayland clipboard utility: wl-copy"
        else
            echo "           [WARN] wl-copy not found. Install wl-clipboard: $(detect_pkg_hint 'wl-clipboard')"
        fi
    else
        log_step "X11/default session detected — checking clipboard & Tk utilities..."
        if command -v xclip >/dev/null 2>&1; then
            echo "           [OK] X11 clipboard utility: xclip"
        elif command -v xsel >/dev/null 2>&1; then
            echo "           [OK] X11 clipboard utility: xsel"
        else
            echo "           [WARN] Neither xclip nor xsel found. Recommended: $(detect_pkg_hint 'xclip')"
        fi
    fi
}

check_display_dependencies

# 2. Stop running daemon if active
if [[ "$DRY_RUN" -eq 0 ]]; then
    if command -v systemctl >/dev/null 2>&1; then
        systemctl --user stop screenqr.service >/dev/null 2>&1 || true
    fi
    pkill -f "screenqr.*--tray" >/dev/null 2>&1 || true
    mkdir -p "${INSTALL_DIR}" "${BIN_DIR}" "${ICON_DIR}" "${SYSTEMD_DIR}" "${AUTOSTART_DIR}" "${APPS_DIR}"
else
    log_step "Would stop existing screenqr.service and create install directories."
fi

# 3. Install standalone binary/bundle (release tarball or repo dist/) OR isolated venv
STANDALONE_DIR=""
STANDALONE_FILE=""
if [[ -f "${SCRIPT_DIR}/runtime/ScreenQR" && -x "${SCRIPT_DIR}/runtime/ScreenQR" ]]; then
    STANDALONE_DIR="${SCRIPT_DIR}/runtime"
elif [[ -f "${SCRIPT_DIR}/dist/ScreenQR" && -x "${SCRIPT_DIR}/dist/ScreenQR" && -d "${SCRIPT_DIR}/dist/_internal" ]]; then
    STANDALONE_DIR="${SCRIPT_DIR}/dist"
elif [[ -f "${SCRIPT_DIR}/dist/ScreenQR/ScreenQR" && -x "${SCRIPT_DIR}/dist/ScreenQR/ScreenQR" ]]; then
    STANDALONE_DIR="${SCRIPT_DIR}/dist/ScreenQR"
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
    log_step "Detected standalone Linux runtime bundle: ${STANDALONE_DIR}"
    if [[ "$DRY_RUN" -eq 0 ]]; then
        rm -rf "${INSTALL_DIR}/runtime"
        cp -R "${STANDALONE_DIR}" "${INSTALL_DIR}/runtime"
        chmod +x "${INSTALL_DIR}/runtime/ScreenQR"
        cat > "${LAUNCHER}" <<EOF
#!/usr/bin/env bash
set -euo pipefail
if [[ -d "${PWA_DEST}" ]]; then
    export SCREENQR_PWA_DIR="${PWA_DEST}"
fi
exec "${INSTALL_DIR}/runtime/ScreenQR" "\$@"
EOF
        chmod +x "${LAUNCHER}"
    fi
elif [[ -n "$STANDALONE_FILE" ]]; then
    log_step "Detected standalone Linux binary: ${STANDALONE_FILE}"
    if [[ "$DRY_RUN" -eq 0 ]]; then
        cp "${STANDALONE_FILE}" "${INSTALL_DIR}/ScreenQR"
        chmod +x "${INSTALL_DIR}/ScreenQR"
        cat > "${LAUNCHER}" <<EOF
#!/usr/bin/env bash
set -euo pipefail
if [[ -d "${PWA_DEST}" ]]; then
    export SCREENQR_PWA_DIR="${PWA_DEST}"
fi
exec "${INSTALL_DIR}/ScreenQR" "\$@"
EOF
        chmod +x "${LAUNCHER}"
    fi
else
    log_step "Setting up isolated Python virtual environment in ${VENV_DIR}..."
    PYTHON_BIN="$(find_python || true)"
    if [[ -z "$PYTHON_BIN" ]]; then
        if [[ "$DRY_RUN" -eq 1 ]]; then
            log_step "Python 3.10+ not detected in PATH (would require python3 >= 3.10 on real install)."
        else
            echo "[ERROR] Python 3.10+ is required. Install python3, python3-venv, and python3-tk." >&2
            exit 1
        fi
    elif ! "$PYTHON_BIN" -c 'import tkinter' >/dev/null 2>&1; then
        echo "           [WARN] tkinter is not installed for ${PYTHON_BIN}."
        echo "                  Install via: $(detect_pkg_hint 'python3-tk')"
    fi
    if [[ "$DRY_RUN" -eq 0 ]]; then
        if [[ ! -x "${VENV_DIR}/bin/python" ]]; then
            "${PYTHON_BIN}" -m venv "${VENV_DIR}"
        fi
        rm -rf "${INSTALL_DIR}/desktop"
        cp -R "${REPO_ROOT}/desktop" "${INSTALL_DIR}/desktop"
        "${VENV_DIR}/bin/python" -m pip install --disable-pip-version-check --quiet "${INSTALL_DIR}/desktop"

        cat > "${LAUNCHER}" <<EOF
#!/usr/bin/env bash
set -euo pipefail
export SCREENQR_PWA_DIR="${PWA_DEST}"
exec "${VENV_DIR}/bin/python" -m screenqr "\$@"
EOF
        chmod +x "${LAUNCHER}"
    fi
fi

# Bundle PWA assets, icon & uninstaller
PWA_SRC=""
if [[ -d "${REPO_ROOT}/mobile/pwa" ]]; then
    PWA_SRC="${REPO_ROOT}/mobile/pwa"
elif [[ -n "${STANDALONE_DIR}" && -d "${STANDALONE_DIR}/_internal/mobile/pwa" ]]; then
    PWA_SRC="${STANDALONE_DIR}/_internal/mobile/pwa"
elif [[ -d "${SCRIPT_DIR}/mobile/pwa" ]]; then
    PWA_SRC="${SCRIPT_DIR}/mobile/pwa"
fi
if [[ -n "$PWA_SRC" ]]; then
    log_step "Bundling mobile/pwa assets (${PWA_SRC}) -> ${PWA_DEST}..."
    if [[ "$DRY_RUN" -eq 0 ]]; then
        rm -rf "${PWA_DEST}"
        mkdir -p "$(dirname "${PWA_DEST}")"
        cp -R "${PWA_SRC}" "${PWA_DEST}"
    fi
fi

ICON_VALUE="screenqr"
if [[ -f "${REPO_ROOT}/installers/windows/screenqr.png" ]]; then
    if [[ "$DRY_RUN" -eq 0 ]]; then
        cp "${REPO_ROOT}/installers/windows/screenqr.png" "${ICON_DEST}"
    fi
    ICON_VALUE="${ICON_DEST}"
fi

if [[ -f "${SCRIPT_DIR}/uninstall.sh" && "$DRY_RUN" -eq 0 ]]; then
    cp "${SCRIPT_DIR}/uninstall.sh" "${INSTALL_DIR}/uninstall.sh"
    chmod +x "${INSTALL_DIR}/uninstall.sh"
fi

# 4. Install systemd --user service (Restart=always)
log_step "Installing systemd --user unit -> ${SERVICE_DEST}..."
if [[ ! -f "${SERVICE_TPL}" || ! -f "${DESKTOP_TPL}" ]]; then
    echo "[ERROR] Missing templates in ${SCRIPT_DIR}" >&2
    exit 1
fi

if [[ "$DRY_RUN" -eq 0 ]]; then
    sed \
        -e "s|__SCREENQR_BIN__|${LAUNCHER}|g" \
        -e "s|__SCREENQR_HOME__|${INSTALL_DIR}|g" \
        -e "s|__SCREENQR_PWA_DIR__|${PWA_DEST}|g" \
        "${SERVICE_TPL}" > "${SERVICE_DEST}"

    # 5. Install XDG autostart + application menu entry
    sed \
        -e "s|__SCREENQR_BIN__|${LAUNCHER}|g" \
        -e "s|__SCREENQR_ICON__|${ICON_VALUE}|g" \
        "${DESKTOP_TPL}" > "${APP_DESKTOP_DEST}"
    cp "${APP_DESKTOP_DEST}" "${AUTOSTART_DEST}"

    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database "${APPS_DIR}" >/dev/null 2>&1 || true
    fi

    if command -v systemctl >/dev/null 2>&1; then
        systemctl --user daemon-reload >/dev/null 2>&1 || true
        if [[ "$NO_START" -eq 0 ]]; then
            systemctl --user enable --now screenqr.service >/dev/null 2>&1 || \
                echo "           [INFO] systemd user bus not active in this shell; XDG autostart is enabled."
        else
            systemctl --user enable screenqr.service >/dev/null 2>&1 || true
        fi
    fi
else
    log_step "Would render ${SERVICE_DEST}, ${AUTOSTART_DEST}, and ${APP_DESKTOP_DEST}."
fi

echo ""
echo "============================================================"
if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "  [DRY-RUN COMPLETE] No system files or services were changed."
else
    echo "  ScreenQR installed on Linux! (${SESSION_TYPE})"
fi
echo "  CLI command : ${LAUNCHER} --scan-now | --snip | --tray"
echo "  Hotkeys (X11): Ctrl+Shift+Q (scan), Ctrl+Alt+Q (hold), Ctrl+Shift+A (snip)"
if [[ "$SESSION_TYPE" == "wayland" ]]; then
    echo "  Wayland Tip  : Bind a compositor shortcut in GNOME/KDE/Hyprland/Sway to:"
    echo "                 ${LAUNCHER} --scan-now   (instant full-screen scan)"
    echo "                 ${LAUNCHER} --snip       (region snip scan)"
fi
echo "  Autostart    : systemd --user (Restart=always) + XDG autostart"
echo "============================================================"
echo ""
