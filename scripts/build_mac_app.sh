#!/usr/bin/env bash
# Build the SwiftUI app and assemble a local, ad-hoc signed DeClaude.app bundle.
# Uses swiftc directly: SwiftPM's manifest tool fails to link against PackageDescription with CLT 6.0.3 on x86_64.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
APP="$REPO/macapp/build/DeClaude.app"
mkdir -p "$REPO/macapp/build"
swiftc -parse-as-library -O -target "$(uname -m)-apple-macos14.0" \
  -o "$REPO/macapp/build/DeClaude" "$REPO"/macapp/Sources/DeClaude/*.swift
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
mv "$REPO/macapp/build/DeClaude" "$APP/Contents/MacOS/DeClaude"
cp "$REPO/macapp/Info.plist" "$APP/Contents/Info.plist"
mkdir "$APP/Contents/Resources/declaude"
cp "$REPO"/declaude/*.py "$APP/Contents/Resources/declaude/"
cp "$REPO/macapp/start-daemon.sh" "$APP/Contents/Resources/"
# The logo fills its canvas; macOS icons keep a margin, or they look oversized in the Dock.
ICON="$REPO/macapp/build/icon.png"
sips -z 412 412 "$REPO/assets/icon-512.png" --out "$ICON" >/dev/null
sips -p 512 512 "$ICON" >/dev/null
sips -s format icns "$ICON" --out "$APP/Contents/Resources/AppIcon.icns" >/dev/null
rm "$ICON"
codesign --force --sign - "$APP" >/dev/null
echo "$APP"
