<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.screenqr.agent</string>
    <key>ProgramArguments</key>
    <array>
        <string>__SCREENQR_BIN__</string>
        <string>--tray</string>
    </array>
    <key>WorkingDirectory</key>
    <string>__SCREENQR_HOME__</string>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>ThrottleInterval</key>
    <integer>5</integer>
    <key>ProcessType</key>
    <string>Interactive</string>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PYTHONUNBUFFERED</key>
        <string>1</string>
        <key>SCREENQR_PWA_DIR</key>
        <string>__SCREENQR_PWA_DIR__</string>
    </dict>
    <key>StandardOutPath</key>
    <string>__SCREENQR_LOG_DIR__/screenqr.stdout.log</string>
    <key>StandardErrorPath</key>
    <string>__SCREENQR_LOG_DIR__/screenqr.stderr.log</string>
</dict>
</plist>
