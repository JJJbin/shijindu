"""Package a fixed set of source files. Never recurse into local projects or data."""
from pathlib import Path
import hashlib
import plistlib
import sys
windows = sys.platform=="win32"

# Only the two reviewed, generic instructions may enter the application.
approved = {"shijindu-lessons":"ee8fbae9805906b8f748a34be62c9d1f68b755c320841f9b39326e1fa25af5fa",
            "shijindu-progress":"1eea2b87653469fe91461ff8c91f8bb78f489b789becb32d3115f604a9bc52f5"}
root=Path("src/skills")
if {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() or p.is_symlink()}!={name+"/SKILL.md" for name in approved}:
    raise ValueError("Review unexpected skill assets before packaging")
for name,digest in approved.items():
    if hashlib.sha256((root/name/"SKILL.md").read_bytes()).hexdigest()!=digest:
        raise ValueError("Recheck skill privacy and portability before updating its checksum")

import shutil

app = Path(".local/distribution/stage/拾进度.app/Contents")
res = Path(".local/win/runtime") if windows else app / "Resources"
files = ["skills/shijindu-lessons/SKILL.md","skills/shijindu-progress/SKILL.md", "desktop.py", "rules.py", "transfer.py"]
files += ["shijindu/" + name + ".py" for name in
          ("__init__", "catalog", "db", "care", "mcp", "worker", "model", "server", "sources", "history", "digest", "lessons", "inference", "automation", "results")]
files += ["web/" + name for name in ("app.js", "codex.js", "digest.js", "interactions.js", "index.html", "style.css")]
if windows:
    files.append("shijindu/winfiles.py")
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
if windows:
    sys.exit(0)
shutil.copyfile(".local/mac/App.icns",res/"App.icns")
(app/"Info.plist").write_bytes(plistlib.dumps(dict(
    CFBundleName="拾进度",CFBundleDisplayName="拾进度",
    CFBundleIdentifier="local.shijindu.personal",CFBundleVersion="260",CFBundleShortVersionString="2.6.0",
    CFBundleExecutable="Shijindu",CFBundleIconFile="App",CFBundlePackageType="APPL",
    NSHighResolutionCapable=True,LSMinimumSystemVersion="13.0",NSAppTransportSecurity={"NSAllowsLocalNetworking":True},
    NSDocumentsFolderUsageDescription="只访问您选择的本机项目。",NSDesktopFolderUsageDescription="只访问您选择的本机项目。",
    NSDownloadsFolderUsageDescription="只访问您选择的本机项目。")))
