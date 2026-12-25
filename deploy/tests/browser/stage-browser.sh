#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# TEST ONLY (F-035): stages the browser checks' runtime read-only for an unprivileged account.
# Usage (root): stage-browser.sh <new-dest-dir> <node-install-dir> <browser-user>
#   - downloads the Chrome Headless Shell archive named in chromium.lock for this architecture
#     and refuses it unless its SHA-256 matches the pin;
#   - copies Node.js and the locked Playwright modules (npm ci in this directory first);
#   - everything is root-owned and not writable by the browser account;
#   - if the kernel restricts unprivileged user namespaces through AppArmor (Ubuntu 24.04), loads
#     a profile that allows them for this one binary, so Chromium's own sandbox can start;
#   - writes manifest.txt (versions, source URL, archive and binary SHA-256).
set -euo pipefail
[ "$#" -eq 3 ] || { echo "usage: $0 <new-dest-dir> <node-install-dir> <browser-user>" >&2; exit 64; }
DEST=$1 NODE=$2 USER_NAME=$3
HERE=$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 64; }
[ ! -e "$DEST" ] || { echo "destination must not exist: $DEST" >&2; exit 64; }
[ -x "$NODE/bin/node" ] || { echo "no Node.js at $NODE" >&2; exit 64; }
[ -d "$HERE/node_modules/playwright-core" ] || { echo "run npm ci in $HERE first" >&2; exit 64; }
uid=$(id -u "$USER_NAME"); [ "$uid" != 0 ] || { echo "browser user must not be root" >&2; exit 64; }
if grep -qx docker < <(id -nG "$USER_NAME" | tr ' ' '\n'); then echo "browser user must not be in the docker group" >&2; exit 64; fi
read -r _ VERSION URL SUM < <(grep -E "^$(uname -m) " "$HERE/chromium.lock") || { echo "no pin for $(uname -m)" >&2; exit 1; }
mkdir -p "$DEST"; chmod 0755 "$DEST"
ARCHIVE=$(mktemp); trap 'rm -f "$ARCHIVE"' EXIT
curl -fsSL --proto '=https' --tlsv1.2 -o "$ARCHIVE" "$URL"
echo "$SUM  $ARCHIVE" | sha256sum -c - >/dev/null || { echo "archive SHA-256 does not match the pin" >&2; rm -rf "$DEST"; exit 1; }
(cd "$DEST" && unzip -q "$ARCHIVE")
cp -a "$NODE" "$DEST/node"
cp -a "$HERE/node_modules" "$DEST/node_modules"
EXE=$(find "$DEST" -maxdepth 2 -type f -name chrome-headless-shell | head -1)
[ -n "$EXE" ] || { echo "no chrome-headless-shell in the archive" >&2; exit 1; }
chown -R root:root "$DEST"; chmod -R u+rwX,go+rX,go-w "$DEST"
if [ "$(cat /proc/sys/kernel/apparmor_restrict_unprivileged_userns 2>/dev/null || echo 0)" = 1 ]; then
  cat > /etc/apparmor.d/aegis-test-chrome <<PROFILE
abi <abi/4.0>,
include <tunables/global>
# TEST ONLY (AEGIS deployment suite): lets this one pinned binary create the user namespaces of
# Chromium's sandbox under Ubuntu's unprivileged user namespace restriction.
profile aegis-test-chrome $EXE flags=(unconfined) {
  userns,
  include if exists <local/aegis-test-chrome>
}
PROFILE
  apparmor_parser -r /etc/apparmor.d/aegis-test-chrome
  APPARMOR="profile aegis-test-chrome loaded for $EXE (kernel.apparmor_restrict_unprivileged_userns=1)"
else
  APPARMOR="no AppArmor user namespace restriction on this host"
fi
{
  echo "architecture $(uname -m)"
  echo "browser chrome-headless-shell $VERSION"
  echo "source $URL"
  echo "archive_sha256 $SUM (verified against deploy/tests/browser/chromium.lock)"
  echo "executable $EXE"
  echo "executable_sha256 $(sha256sum "$EXE" | cut -d' ' -f1)"
  echo "node $("$DEST/node/bin/node" --version)"
  echo "playwright-core $("$DEST/node/bin/node" -p "require('$DEST/node_modules/playwright-core/package.json').version")"
  echo "browser_user $USER_NAME uid=$uid groups=$(id -nG "$USER_NAME" | tr ' ' ',')"
  echo "apparmor $APPARMOR"
} > "$DEST/manifest.txt"
chmod 0644 "$DEST/manifest.txt"
cat "$DEST/manifest.txt"
