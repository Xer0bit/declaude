#!/usr/bin/env bash
# Install declaude for the current user: launcher, login service for the daemon, app-menu entries, icon.
set -euo pipefail
REPO="$(cd "$(dirname "$0")" && pwd)"
PY=/usr/bin/python3                       # needs system PyGObject (GTK4 + libadwaita), not a venv
BIN="$HOME/.local/bin"; APPS="$HOME/.local/share/applications"; ICONS="$HOME/.local/share/icons/hicolor/scalable/apps"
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
