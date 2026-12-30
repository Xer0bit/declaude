#!/usr/bin/env bash
# Build dist/declaude_<version>_all.deb from this checkout. Needs: dpkg-deb, fakeroot.
set -euo pipefail
umask 022                                  # the build must not depend on the builder's umask
cd "$(dirname "$0")/.."
VERSION=$(python3 -c "import re;print(re.search(r'__version__ = \"([^\"]+)\"', open('declaude/__init__.py').read()).group(1))")
MAINT="${DECLAUDE_MAINTAINER:-$(git config user.name) <$(git config user.email)>}"
OUT="dist/declaude_${VERSION}_all.deb"
S=$(mktemp -d); trap 'rm -rf "$S"' EXIT; chmod 0755 "$S"
install -d "$S/DEBIAN" "$S/usr/lib/declaude/declaude" "$S/usr/bin" "$S/usr/share/applications" \
           "$S/usr/share/icons/hicolor/scalable/apps" "$S/usr/lib/systemd/user" "$S/usr/share/doc/declaude"
install -m 0644 declaude/*.py declaude/icon.svg "$S/usr/lib/declaude/declaude/"
install -m 0755 packaging/declaude "$S/usr/bin/declaude"
install -m 0644 packaging/dev.declaude.App.desktop packaging/dev.declaude.Claude.desktop "$S/usr/share/applications/"
install -m 0644 assets/icon.svg "$S/usr/share/icons/hicolor/scalable/apps/dev.declaude.App.svg"
for n in 32 64 256 512; do
  install -d "$S/usr/share/icons/hicolor/${n}x${n}/apps"
  install -m 0644 "assets/icon-${n}.png" "$S/usr/share/icons/hicolor/${n}x${n}/apps/dev.declaude.App.png"
done
install -m 0644 packaging/declaude.service "$S/usr/lib/systemd/user/declaude.service"
install -m 0644 README.md packaging/README.Debian "$S/usr/share/doc/declaude/"
gzip -9n -c CHANGELOG.md > "$S/usr/share/doc/declaude/CHANGELOG.md.gz"
cat > "$S/usr/share/doc/declaude/copyright" <<C
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: declaude
Source: https://github.com/Xer0bit/declaude

Files: *
Copyright: $(date +%Y) ${MAINT%% <*}
License: Expat
$(sed -e '1,/^$/d' -e 's/^$/ ./' -e 's/^/ /' LICENSE)
C
install -m 0755 packaging/postinst packaging/prerm "$S/DEBIAN/"
SIZE=$(du -sk "$S" | cut -f1)
cat > "$S/DEBIAN/control" <<C
Package: declaude
Version: ${VERSION}
Architecture: all
Maintainer: ${MAINT}
Installed-Size: ${SIZE}
Depends: python3 (>= 3.9), python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1 (>= 1.5), nftables, git
Recommends: libglib2.0-bin, xdg-utils, sudo
Section: utils
Priority: optional
Homepage: https://github.com/Xer0bit/declaude
Description: Anti-spy and control panel for Claude Desktop and Claude Code
 DeClaude shows what Claude Desktop and Claude Code run, touch and send on a
 Linux desktop, and lets you control it. It lists every process with its real
 cost, the folders, tools and secrets names Claude can reach, and every host it
 connects to. It can block connections with a per-app proxy and nftables
 firewall, hide your machine identity, manage sessions, instructions, skills,
 plugins and MCP servers, show usage and plan limits, and remove Claude's credit
 line from your commits.
 .
 Independent project, not affiliated with Anthropic.
C
# Debian policy: directories 0755, files 0644 (scripts 0755)
find "$S" -type d -exec chmod 0755 {} +
find "$S" -type f ! -perm /111 -exec chmod 0644 {} +
mkdir -p dist
fakeroot dpkg-deb --build --root-owner-group "$S" "$OUT" >/dev/null
echo "built $OUT ($(du -h "$OUT" | cut -f1))"
