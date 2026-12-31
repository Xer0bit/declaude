#!/usr/bin/env bash
# Build dist/DeClaude-<version>-<arch>.dmg: the app with its daemon inside, plus an Applications shortcut.
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION=$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' declaude/__init__.py)
OUT="dist/DeClaude-${VERSION}-$(uname -m).dmg"
T=$(mktemp -d); S="$T/src"; M="$T/mnt"; mkdir "$S" "$M"
trap 'hdiutil detach "$M" -force >/dev/null 2>&1 || true; rm -rf "$T"' EXIT
./scripts/build_mac_app.sh >/dev/null
cp -R macapp/build/DeClaude.app "$S/"
ln -s /Applications "$S/Applications"
mkdir -p dist
cp "$S/DeClaude.app/Contents/Resources/AppIcon.icns" "$S/.VolumeIcon.icns"
# The volume only shows its icon with the custom-icon flag (0x0400) on its root, and that needs a mounted writable image.
hdiutil create -volname DeClaude -srcfolder "$S" -format UDRW "$T/rw.dmg" >/dev/null
hdiutil attach "$T/rw.dmg" -nobrowse -mountpoint "$M" >/dev/null
xattr -wx com.apple.FinderInfo "$(printf '%016d0400%044d' 0 0)" "$M"
hdiutil detach "$M" >/dev/null
hdiutil convert "$T/rw.dmg" -format UDZO -ov -o "$OUT" >/dev/null
echo "$OUT"
