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
codesign --force --sign - "$APP" >/dev/null
echo "$APP"
