#!/usr/bin/env bash
# Regenerate docs/screenshots from the demo daemon on a private virtual display (Xvfb).
# Needs: xvfb, and the system PyGObject (GTK 4 + libadwaita). Nothing real is shown; no session is needed.
set -euo pipefail
cd "$(dirname "$0")/.."
DEMO_HOME=$(mktemp -d)
DECLAUDE_HOME="$DEMO_HOME" python3 -m declaude.cli --proxy-port 18899 serve --demo --ui-port 18898 >/dev/null 2>&1 &
DEMO_PID=$!; trap 'kill $DEMO_PID 2>/dev/null; rm -rf "$DEMO_HOME"' EXIT; sleep 3
export DECLAUDE_API=http://127.0.0.1:18898
rm -rf "${TMPDIR:-/tmp}/declaude-demo-ui"      # demo runs keep their UI preferences here; start every render fresh
mkdir -p docs/screenshots
for pg in overview usage sessions resources findings access permissions instructions extensions ownership brain network protection; do
  for try in 1 2 3; do
    out=$(xvfb-run -a -s "-screen 0 1400x960x24" env -u WAYLAND_DISPLAY GDK_BACKEND=x11 GSK_RENDERER=cairo timeout 70 python3 -m declaude.cli app --screenshot "docs/screenshots/$pg.png" --page "$pg" 2>&1 | grep -E '^screenshot' || true)
    case "$out" in "screenshot failed"*|"") ;; *) echo "$pg ok"; break;; esac
  done
done
