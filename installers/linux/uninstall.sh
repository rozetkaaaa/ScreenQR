#!/usr/bin/env bash
# ScreenQR Linux clean uninstaller
set -euo pipefail

DRY_RUN=0
PURGE_CONFIG=0

while [[ $# -gt 0 ]]; do
    case "$1" in
        --dry-run)      DRY_RUN=1; shift ;;
        --purge-config) PURGE_CONFIG=1; shift ;;
        -h|--help)
            echo "Usage: uninstall.sh [--dry-run] [--purge-config]"
            exit 0
            ;;
        *) echo "[ERROR] Unknown option: $1" >&2; exit 2 ;;
    esac
done

INSTALL_DIR="${HOME}/.local/share/screenqr"
LAUNCHER="${HOME}/.local/bin/screenqr"
ICON_DEST="${HOME}/.local/share/icons/hicolor/256x256/apps/screenqr.png"
SERVICE_DEST="${HOME}/.config/systemd/user/screenqr.service"
AUTOSTART_DEST="${HOME}/.config/autostart/screenqr.desktop"
APP_DESKTOP_DEST="${HOME}/.local/share/applications/screenqr.desktop"
CONFIG_DIR="${XDG_CONFIG_HOME:-${HOME}/.config}/screenqr"

log_step() {
    if [[ "$DRY_RUN" -eq 1 ]]; then
        printf "[DRY-RUN] %s\n" "$1"
    else
        printf "[ScreenQR] %s\n" "$1"
    fi
}

log_step "Disabling and stopping screenqr.service..."
if [[ "$DRY_RUN" -eq 0 ]]; then
    if command -v systemctl >/dev/null 2>&1; then
        systemctl --user disable --now screenqr.service >/dev/null 2>&1 || true
    fi
    pkill -f "screenqr.*--tray" >/dev/null 2>&1 || true
fi

for target in "${SERVICE_DEST}" "${AUTOSTART_DEST}" "${APP_DESKTOP_DEST}" "${LAUNCHER}" "${ICON_DEST}"; do
    if [[ -e "$target" || -L "$target" ]]; then
        log_step "Removing ${target}..."
        [[ "$DRY_RUN" -eq 0 ]] && rm -f "$target"
    fi
done

if [[ "$DRY_RUN" -eq 0 ]] && command -v systemctl >/dev/null 2>&1; then
    systemctl --user daemon-reload >/dev/null 2>&1 || true
fi

if [[ -d "${INSTALL_DIR}" ]]; then
    log_step "Removing ${INSTALL_DIR}..."
    [[ "$DRY_RUN" -eq 0 ]] && rm -rf "${INSTALL_DIR}"
fi

if [[ "$PURGE_CONFIG" -eq 1 && -d "${CONFIG_DIR}" ]]; then
    log_step "Purging user config/history at ${CONFIG_DIR}..."
    [[ "$DRY_RUN" -eq 0 ]] && rm -rf "${CONFIG_DIR}"
else
    echo "           User config preserved at ${CONFIG_DIR} (use --purge-config to remove)."
fi

echo ""
if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "  [DRY-RUN COMPLETE] No files or services were changed."
else
    echo "  ScreenQR uninstalled cleanly from Linux."
fi
echo ""
