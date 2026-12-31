#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
source portable/build-lock.sh
python3 -B portable/privacy_check.py
mkdir -p dist
image="dist/拾进度-2.6.0-universal.dmg"
export LC_ALL=en_US.UTF-8
raw=$(mktemp -d "$PWD/.local/distribution/raw-release-XXXXXX")
hdiutil makehybrid -hfs -hfs-volume-name '拾进度 2.6.0' -o "$raw/clean.dmg" .local/distribution/stage
python3 -B portable/catalog-clean.py "$raw/clean.dmg"
hdiutil convert "$raw/clean.dmg" -format UDZO -o "$image" -quiet
hdiutil verify "$image" >/dev/null
(cd dist && shasum -a 256 拾进度-2.6.0-universal.dmg > 拾进度-2.6.0-universal.dmg.sha256)
python3 -B portable/clean_build.py --apply --expected "${image##*/}"
