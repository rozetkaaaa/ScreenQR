[Desktop Entry]
Type=Application
Version=1.0
Name=ScreenQR
GenericName=On-Screen QR Code Scanner
GenericName[ru]=Сканер QR-кодов с экрана
Comment=Ultra-fast on-screen QR scanner with global hotkeys and Hold-to-Scan radar
Comment[ru]=Мгновенный сканер QR-кодов прямо с экрана по горячей клавише
Exec=__SCREENQR_BIN__ --tray
Icon=__SCREENQR_ICON__
Terminal=false
Categories=Utility;Graphics;Office;
Keywords=qr;scanner;barcode;screen;capture;wifi;sbp;
StartupNotify=false
X-GNOME-Autostart-enabled=true
Actions=ScanNow;RegionSnip;

[Desktop Action ScanNow]
Name=Scan Screen Now
Name[ru]=Сканировать экран сейчас
Exec=__SCREENQR_BIN__ --scan-now

[Desktop Action RegionSnip]
Name=Scan Screen Region
Name[ru]=Выделить область для QR
Exec=__SCREENQR_BIN__ --snip
