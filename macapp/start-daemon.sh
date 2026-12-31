#!/bin/sh
# Shipped in DeClaude.app/Contents/Resources: run the bundled daemon in the foreground. Exits 3 without Python 3.11+.
# It runs from a copy outside the bundle, because it outlives the app window and the app may sit on a mounted DMG.
src="$(cd "$(dirname "$0")" && pwd)/declaude"
conf="${DECLAUDE_HOME:-$HOME/.config/declaude}"
for py in "$HOME/.local/bin/python3" /opt/homebrew/bin/python3 /usr/local/bin/python3 \
          /Library/Frameworks/Python.framework/Versions/Current/bin/python3; do
  if [ -x "$py" ] && "$py" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
    mkdir -p "$conf/app" && rm -rf "$conf/app/declaude" && cp -R "$src" "$conf/app/declaude" && cd "$conf/app" || exit 1
    unset __CFBundleIdentifier XPC_SERVICE_NAME      # would be inherited by the Claude it launches
    export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    exec "$py" -m declaude.cli serve >> "$conf/daemon.log" 2>&1
  fi
done
exit 3
