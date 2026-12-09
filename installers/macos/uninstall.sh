#!/usr/bin/env bash
# ScreenQR macOS clean uninstaller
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

LABEL="com.screenqr.agent"
PLIST_DEST="${HOME}/Library/LaunchAgents/${LABEL}.plist"
APP_BUNDLE="${HOME}/Applications/ScreenQR.app"
LOG_DIR="${HOME}/Library/Logs/ScreenQR"
CONFIG_DIR="${HOME}/Library/Application Support/ScreenQR"

log_step() {
    if [[ "$DRY_RUN" -eq 1 ]]; then
        printf "[DRY-RUN] %s\n" "$1"
    else
        printf "[ScreenQR] %s\n" "$1"
    fi
}

log_step "Unloading LaunchAgent ${LABEL}..."
if [[ "$DRY_RUN" -eq 0 ]]; then
    if command -v launchctl >/dev/null 2>&1; then
        launchctl bootout "gui/$(id -u)/${LABEL}" >/dev/null 2>&1 || \
            launchctl unload -w "${PLIST_DEST}" >/dev/null 2>&1 || true
    fi
    pkill -f "ScreenQR.app/Contents/MacOS/ScreenQR" >/dev/null 2>&1 || true
fi

if [[ -f "${PLIST_DEST}" ]]; then
    log_step "Removing ${PLIST_DEST}..."
    [[ "$DRY_RUN" -eq 0 ]] && rm -f "${PLIST_DEST}"
fi

if [[ -d "${APP_BUNDLE}" ]]; then
    log_step "Removing ${APP_BUNDLE}..."
    [[ "$DRY_RUN" -eq 0 ]] && rm -rf "${APP_BUNDLE}"
fi

if [[ -d "${LOG_DIR}" ]]; then
    log_step "Removing logs at ${LOG_DIR}..."
    [[ "$DRY_RUN" -eq 0 ]] && rm -rf "${LOG_DIR}"
fi

if [[ "$PURGE_CONFIG" -eq 1 && -d "${CONFIG_DIR}" ]]; then
    log_step "Purging user config/history at ${CONFIG_DIR}..."
    [[ "$DRY_RUN" -eq 0 ]] && rm -rf "${CONFIG_DIR}"
else
    echo "           User config preserved at ${CONFIG_DIR} (use --purge-config to remove)."
fi

echo ""
if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "  [DRY-RUN COMPLETE] No changes were made."
else
    echo "  ScreenQR uninstalled cleanly from macOS."
fi
echo ""
