"""Package a fixed set of source files. Never recurse into local projects or data."""
from pathlib import Path
import plistlib
import shutil

app = Path(".local/distribution/stage/拾进度.app/Contents")
res = app / "Resources"
files = ["skills/shijindu-progress/SKILL.md", "desktop.py", "rules.py", "transfer.py"]
files += ["shijindu/" + name + ".py" for name in
          ("__init__", "catalog", "db", "mcp", "model", "server", "sources", "history")]
files += ["web/" + name for name in ("app.js", "codex.js", "interactions.js", "index.html", "style.css")]
for name in files:
    src = Path("src") / name
    if src.resolve() != src.absolute():
        raise ValueError("Symbolic links cannot be bundled")
    if src.suffix == ".py":
        compile(src.read_bytes(), name, "exec")
    target = res / "code" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, target)
shutil.copyfile("LICENSE.md",res/"MIT-LICENSE.txt")
shutil.copyfile(".local/mac/App.icns",res/"App.icns")
(app/"Info.plist").write_bytes(plistlib.dumps(dict(
    CFBundleName="拾进度",CFBundleDisplayName="拾进度",
    CFBundleIdentifier="local.shijindu.personal",CFBundleVersion="200",CFBundleShortVersionString="2.0.0",
    CFBundleExecutable="Shijindu",CFBundleIconFile="App",CFBundlePackageType="APPL",
    NSHighResolutionCapable=True,LSMinimumSystemVersion="13.0",NSAppTransportSecurity={"NSAllowsLocalNetworking":True},
    NSDocumentsFolderUsageDescription="只访问您选择的本机项目。",NSDesktopFolderUsageDescription="只访问您选择的本机项目。",
    NSDownloadsFolderUsageDescription="只访问您选择的本机项目。")))
