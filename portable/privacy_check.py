"""Fail the build on local paths in distributable material without printing matches."""
from pathlib import Path
import re
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[1]


def local_info(blob, home, checkout):
    needles = [s for s in (str(home), str(checkout)) if len(s) > 4]
    if len(home.name)>=6 and home.name.encode().lower() in blob.lower():
        # Match an account component rather than a common word within a variable.
        if re.search(rb"(?<![a-z0-9_-])"+re.escape(home.name.encode().lower())+rb"(?![a-z0-9_-])",blob.lower()):
            return True
    for text in needles:
        for form in ("NFC", "NFD"):
            for encoding in ("utf8", "utf-16-le", "utf-16-be"):
                if unicodedata.normalize(form,text).encode(encoding).lower() in blob.lower():
                    return True
    return bool(re.search(rb"/Users/[a-zA-Z0-9_.-]+/", blob))


def main():
    problems = []
    for p in ROOT.rglob("*"):
        rel = p.relative_to(ROOT)
        if rel.parts[0] in (".git", ".local", "dist", ".venv", "build") or "__pycache__" in rel.parts:
            continue
        if p.is_symlink() or (p.is_file() and local_info(p.read_bytes(), Path.home(), ROOT)):
            problems.append(str(rel))
    if problems:
        sys.exit("检测到本机路径或链接，请核对以下文件 " + ", ".join(problems))
    print("通过本机路径检查")


if __name__ == "__main__":
    main()
