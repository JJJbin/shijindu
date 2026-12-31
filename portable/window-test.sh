#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
source portable/build-lock.sh
fresh=$(mktemp -d "$PWD/.local/distribution/window-XXXXXX")
app="$(cd "$(cat .local/distribution/installation)" && pwd)/new/Applications/拾进度.app"
mkdir "$fresh/user"
sed -e 's@let host = Bundle.main.bundleURL@let host = URL(fileURLWithPath:CommandLine.arguments[1])@' -e '/^app.run()/d' portable/main.swift > "$fresh/main.swift"
python3 - "$fresh/main.swift" <<'PYTHON'
from pathlib import Path
import sys
p=Path(sys.argv[1])
s=p.read_text().replace('if panel.runModal() == .OK, let url=panel.url {\n            setupFolder(url)', 'do {\n            setupFolder(testHome.appendingPathComponent("示例项目"))')
s=s.replace('return a.runModal() == .alertSecondButtonReturn','return action=="启用 MCP 和 Skill" && details.contains(testHome.path) || action=="启用自动简报" && details.contains("report_progress") && details.contains(testHome.path)')
p.write_text(s)
PYTHON
cat portable/WindowTests.swift >> "$fresh/main.swift"
echo 'app.run()' >> "$fresh/main.swift"
swiftc -module-cache-path "$PWD/.local/swift-cache" "$fresh/main.swift" portable/Update.swift -o "$fresh/check"
env -i HOME="$fresh/user" CODEX_HOME="$fresh/user/.codex" PATH=/no-python LANG=en_US.UTF-8 "$fresh/check" "$app"
test -f "$fresh/user/.codex/config.toml"
echo "${fresh#$PWD/}/user" > .local/distribution/window-home
