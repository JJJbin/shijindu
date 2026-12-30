#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
testdir=$(mktemp -d "$PWD/.local/distribution/install-XXXXXX")
mount="$testdir/volume"
mkdir -p "$mount" "$testdir/new/Applications"
hdiutil attach -readonly -nobrowse -mountpoint "$mount" dist/拾进度-2.0.0-universal.dmg
trap 'hdiutil detach "$mount" >/dev/null' EXIT
test "$(ls -A "$mount" | wc -l)" -eq 3
ls -la@ "$mount"
xattr -rs "$mount" | cut -d: -f2- | sort | uniq -c
test "$(readlink "$mount/Applications")" = /Applications
app="$testdir/new/Applications/拾进度.app"
ditto "$mount/拾进度.app" "$app"
cmp "$mount/先读我 - 安装与使用.txt" GUIDE.txt
diff -qr .local/distribution/stage/拾进度.app "$app"
codesign --verify --strict --deep "$app"
hdiutil detach "$mount"
trap - EXIT
echo "$testdir" > .local/distribution/installation
echo "installed and detached"
