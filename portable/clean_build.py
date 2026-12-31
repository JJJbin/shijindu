"""Preview by default. Only operate on disposable artifacts in this checkout."""
import argparse
import fcntl
import hashlib
import os
from pathlib import Path
import re
import shutil

ROOT = Path(__file__).resolve().parents[1]
IMAGE = re.compile(r"拾进度-([0-9]+)\.([0-9]+)\.([0-9]+)-universal\.dmg")
APP = "拾进度.app"


def build_lock(fd=None):
    # Bash holds this descriptor until exit. The kernel releases it even after interruption.
    if fd is None:
        fd = os.open(ROOT, os.O_RDONLY)
    if not os.path.samestat(os.fstat(fd), ROOT.stat()):
        raise ValueError("构建锁与仓库不匹配")
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit("另一个构建、清理或验收任务正在运行")
    return fd


def require_directory(path):
    if path.is_symlink() or not path.is_dir() or path.is_mount():
        raise ValueError(f"拒绝操作非普通目录 {path}")


def packages(dist):
    pairs = {}
    for image in dist.iterdir():
        match = IMAGE.fullmatch(image.name)
        if not match:
            continue
        checksum = image.with_suffix(".dmg.sha256")
        if any(p.is_symlink() or not p.is_file() for p in (image, checksum)):
            raise ValueError(f"文件或校验清单异常 {image.name}")
        with image.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        version = tuple(map(int, match.groups()))
        if version in pairs or checksum.read_text().strip() != f"{digest}  {image.name}":
            raise ValueError(f"版本重复或校验失败 {image.name}")
        pairs[version] = (image, checksum)
    if not pairs:
        raise ValueError("没有可校验的安装包")
    return [pairs[key] for key in sorted(pairs, reverse=True)]


def names(folder):
    require_directory(folder)
    return {p.name for p in folder.iterdir()} - {".DS_Store"}


def generated(path):
    name = path.name
    if re.fullmatch(r"raw-release-[A-Za-z0-9]{6}", name):
        return names(path) == {"clean.dmg"}
    if re.fullmatch(r"previous-[0-9]{10}", name):
        return (APP in names(path) <= {APP, "Applications", "先读我 - 安装与使用.txt"}
                and (path / APP / "Contents/MacOS/Shijindu").is_file()
                and (path / APP / "Contents/MacOS/ProgressHost").is_file())
    if re.fullmatch(r"install-[A-Za-z0-9]{6}", name):
        return (names(path) == {"new", "volume"} and not names(path / "volume")
                and names(path / "new") == {"Applications"}
                and names(path / "new/Applications") == {APP}
                and (path / "new/Applications" / APP / "Contents/Info.plist").is_file())
    if re.fullmatch(r"window-[A-Za-z0-9]{6}", name):
        return (names(path) == {"main.swift", "check", "user"}
                and names(path / "user") <= {".codex", "Library", "示例项目",
                                             "frame0.png", "frame1.png", "frame2.png", "frame3.png"})
    if name == "unpack":
        return ("Python_Framework.pkg" in names(path)
                and all(n.endswith(".pkg") or n in {"Distribution", "Resources"} for n in names(path)))
    if name == "swift-cache":
        return all(re.fullmatch(r"[0-9A-Z]+|.+\.swiftmodule|modules\.timestamp", n)
                   for n in names(path))
    return False


def safe_tree(path):
    # Never traverse links (including the staging alias to /Applications).
    for base, dirs, files in os.walk(path, followlinks=False):
        certificates = path.name == "unpack" and Path(base).parts[-2:] == ("test", "certdata")
        protected = (".sjbackup", ".bak") if certificates else (".sjbackup", ".bak", ".key", ".pem")
        if any(f.endswith(protected) for f in files):
            return False
        for d in dirs:
            child = Path(base) / d
            if not child.is_symlink() and child.is_mount():
                return False
    return True


def plan(root, expected=None):
    local, dist = root / ".local", root / "dist"
    work = local / "distribution"
    for directory in (local, dist, work):
        require_directory(directory)
    pairs = packages(dist)
    if expected and expected != pairs[0][0].name:
        raise ValueError("新包不是最高版本，跳过清理")
    targets = [file for pair in pairs[2:] for file in pair]
    for path in [*work.iterdir(), local / "swift-cache"]:
        if path.is_symlink() or not path.is_dir():
            continue
        if generated(path) and safe_tree(path):
            targets.append(path)
    for key in ("release-raw", "installation", "window-home", "showcase-home"):
        marker = work / key
        if marker.is_file() and not marker.is_symlink():
            value = root / marker.read_text().strip()
            if (value.parent if key.endswith("-home") else value) in targets:
                targets.append(marker)
    return targets


def clean(root, apply=False, expected=None):
    targets = plan(root, expected)
    for target in targets:
        print("清理" if apply else "预览", target.relative_to(root))
        if apply:
            if target.is_symlink():
                raise ValueError("清理目标发生变化")
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()
    print("合计", len(targets))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--expected")
    args = parser.parse_args()
    build_lock(9 if args.expected else None)
    clean(ROOT, args.apply, args.expected)
