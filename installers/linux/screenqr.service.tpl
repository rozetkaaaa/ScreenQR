[Unit]
Description=ScreenQR On-Screen QR Scanner Daemon
Documentation=https://github.com/screenqr/screenqr
After=graphical-session.target
PartOf=graphical-session.target
StartLimitIntervalSec=0

[Service]
Type=simple
ExecStart=__SCREENQR_BIN__ --tray
WorkingDirectory=__SCREENQR_HOME__
Environment="PYTHONUNBUFFERED=1" "SCREENQR_PWA_DIR=__SCREENQR_PWA_DIR__"
Restart=always
RestartSec=3
Nice=5
MemoryHigh=96M

[Install]
WantedBy=graphical-session.target default.target
