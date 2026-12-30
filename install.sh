#!/usr/bin/env bash
# Install declaude for the current user. Detects the OS:
#   Linux: launcher, systemd user service, app-menu entries, icon
#   macOS: SwiftUI app bundle, launchd agent for the daemon, launcher
set -euo pipefail
REPO="$(cd "$(dirname "$0")" && pwd)"
BIN="$HOME/.local/bin"

install_linux() {
  PY=/usr/bin/python3                       # needs system PyGObject (GTK4 + libadwaita), not a venv
  APPS="$HOME/.local/share/applications"; ICONS="$HOME/.local/share/icons/hicolor/scalable/apps"
  UNITS="$HOME/.config/systemd/user"
  mkdir -p "$BIN" "$APPS" "$ICONS" "$UNITS"

  cat > "$BIN/declaude" <<EOF
#!/usr/bin/env bash
cd "$REPO" && exec $PY -m declaude.cli "\$@"
EOF
  chmod +x "$BIN/declaude"

  cp "$REPO/assets/icon.svg" "$ICONS/dev.declaude.App.svg"
  gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" 2>/dev/null || true

  cat > "$UNITS/declaude.service" <<EOF
[Unit]
Description=DeClaude daemon (proxy, inspector, firewall control)
After=graphical-session.target

[Service]
WorkingDirectory=$REPO
ExecStart=$PY -m declaude.cli serve
Restart=on-failure
RestartSec=2

[Install]
WantedBy=default.target
EOF

  cat > "$APPS/dev.declaude.App.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=DeClaude
Comment=Anti-spy for Claude Desktop: use Claude Code safely on your desktop
Exec=$BIN/declaude app
Icon=dev.declaude.App
Terminal=false
Categories=Utility;Security;System;
StartupWMClass=dev.declaude.App
EOF

  cat > "$APPS/dev.declaude.Claude.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Claude (guarded)
Comment=Claude Desktop inside the guard: proxy, firewall, masked identity
Exec=$BIN/declaude run --sandbox
Icon=dev.declaude.App
Terminal=false
Categories=Utility;Development;
EOF

  systemctl --user daemon-reload
  systemctl --user enable --now declaude.service
  update-desktop-database "$APPS" 2>/dev/null || true
  echo "installed. app: 'DeClaude' in the menu, or: declaude app"
}

install_mac() {
  local py
  py="$(command -v python3 || true)"
  if [ -z "$py" ] || ! "$py" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'; then
    echo "declaude: Python 3.11+ is required (python3 on PATH)." >&2
    exit 1
  fi
  local app="$HOME/Applications/DeClaude.app"
  local plist="$HOME/Library/LaunchAgents/dev.declaude.daemon.plist"
  local label="dev.declaude.daemon"
  local logdir="$HOME/.config/declaude"
  mkdir -p "$BIN" "$HOME/Applications" "$HOME/Library/LaunchAgents" "$logdir"

  printf '#!/usr/bin/env bash\ncd "%s" && exec "%s" -m declaude.cli "$@"\n' "$REPO" "$py" > "$BIN/declaude"
  chmod +x "$BIN/declaude"

  "$REPO/scripts/build_mac_app.sh" >/dev/null
  rm -rf "$app"
  cp -R "$REPO/macapp/build/DeClaude.app" "$app"

  cat > "$plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$label</string>
  <key>ProgramArguments</key>
  <array>
    <string>$py</string>
    <string>-m</string>
    <string>declaude.cli</string>
    <string>serve</string>
  </array>
  <key>WorkingDirectory</key><string>$REPO</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key>
    <string>$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
  </dict>
  <key>StandardOutPath</key><string>$logdir/daemon.log</string>
  <key>StandardErrorPath</key><string>$logdir/daemon.log</string>
</dict>
</plist>
EOF

  launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$plist"
  echo "installed. app: $app; start Claude in the guard with: declaude run"
}

case "$(uname -s)" in
  Linux) install_linux ;;
  Darwin) install_mac ;;
  *) echo "declaude: unsupported OS: $(uname -s)" >&2; exit 1 ;;
esac
