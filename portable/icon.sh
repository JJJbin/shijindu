#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
mkdir -p .local/mac/App.iconset .local/swift-cache
swift -module-cache-path "$PWD/.local/swift-cache" portable/icon.swift .local/mac/App.iconset
python3 - <<'PY'
import pathlib,struct
def block(name,data):
    return name.encode()+struct.pack(">I",len(data)+8)+data
images=b""
for size,kinds in [(16,"icp4 ic11"),(32,"icp5 ic12"),(128,"ic07 ic13"),(256,"ic08 ic14"),(512,"ic09 ic10")]:
    for kind,suffix in zip(kinds.split(), ["","@2x"]):
        images+=block(kind,pathlib.Path(f".local/mac/App.iconset/icon_{size}x{size}{suffix}.png").read_bytes())
pathlib.Path(".local/mac/App.icns").write_bytes(block("icns",images))
PY
