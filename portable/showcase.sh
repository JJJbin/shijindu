#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
source portable/build-lock.sh
fresh=$(mktemp -d "$PWD/.local/distribution/window-XXXXXX")
app="$(cd "$(cat .local/distribution/installation)" && pwd)/new/Applications/拾进度.app"
mkdir "$fresh/user"
sed -e 's@let host = Bundle.main.bundleURL@let host = URL(fileURLWithPath:CommandLine.arguments[1])@' -e '/^app.run()/d' portable/main.swift > "$fresh/main.swift"
cat portable/Showcase.swift >> "$fresh/main.swift"
echo 'app.run()' >> "$fresh/main.swift"
swiftc -module-cache-path "$PWD/.local/swift-cache" "$fresh/main.swift" portable/Update.swift -o "$fresh/check"
env -i HOME="$fresh/user" CODEX_HOME="$fresh/user/.codex" PATH=/no-python LANG=en_US.UTF-8 "$fresh/check" "$app"
echo "${fresh#$PWD/}/user" > .local/distribution/showcase-home
