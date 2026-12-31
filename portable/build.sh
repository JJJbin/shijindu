#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
source portable/build-lock.sh
python3 -B portable/privacy_check.py
d=.local/distribution
app="$d/stage/拾进度.app"
c="$app/Contents"
framework="$c/Frameworks"
runtime="$d/unpack/Python_Framework.pkg/Payload/Versions/3.14"
if [[ ! -f "$d/runtime.pkg" ]]; then
  mkdir -p "$d"
  curl --fail --location https://www.python.org/ftp/python/3.14.7/python-3.14.7-macos11.pkg -o "$d/runtime.pkg"
fi
echo "70c5239ad2d62925d2947e46921d0ddd3d35be3d2f0a2d50db33da507dbcb419  $d/runtime.pkg" | shasum -a 256 -c -
if [[ ! -d "$runtime" ]]; then
 pkgutil --check-signature "$d/runtime.pkg"
 pkgutil --expand-full "$d/runtime.pkg" "$d/unpack"
fi
if [[ -d "$d/stage" ]]; then mv "$d/stage" "$d/previous-$(date +%s)"; fi
mkdir -p .local/swift-cache "$framework/modules" "$c/MacOS" "$c/Resources" "$d/build"
for arch in arm64 x86_64; do
 if [[ ! -f "$d/build/$arch" || portable/Update.swift -nt "$d/build/$arch" || portable/main.swift -nt "$d/build/$arch" ]]; then
  swiftc -target "$arch-apple-macos13.0" -module-cache-path "$PWD/.local/swift-cache" portable/main.swift portable/Update.swift -o "$d/build/$arch"
 fi
done
lipo -create "$d/build/arm64" "$d/build/x86_64" -output "$c/MacOS/Shijindu"
cp "$runtime/Python" "$framework/libpython.dylib"
install_name_tool -id '@executable_path/../Frameworks/libpython.dylib' "$framework/libpython.dylib"
clang -arch arm64 -arch x86_64 -mmacosx-version-min=13.0 -I"$runtime/include/python3.14" portable/runtime.c "$framework/libpython.dylib" -o "$c/MacOS/ProgressHost"
cp "$runtime/lib/python3.14/LICENSE.txt" "$c/Resources/Python-LICENSE.txt"
for name in _bisect _blake2 _bz2 _csv _decimal _heapq _hmac _json _lzma _md5 _pickle _posixsubprocess _queue _random _scproxy _sha1 _sha2 _sha3 _socket _sqlite3 _struct _uuid _zoneinfo array binascii fcntl grp math mmap select termios unicodedata zlib; do
 cp "$runtime/lib/python3.14/lib-dynload/$name".*.so "$framework/modules/"
done
python3 - "$runtime" "$c" <<'PY'
from pathlib import Path
import sys,zipfile
lib=Path(sys.argv[1])/"lib/python3.14"
with zipfile.ZipFile(Path(sys.argv[2])/"Resources/python.zip","w",zipfile.ZIP_STORED) as z:
 for f in sorted(lib.rglob("*.py")):
  p=f.relative_to(lib)
  if (len(p.parts)==1 or p.parts[0] in "collections concurrent email encodings html http importlib json logging pathlib re string sqlite3 tomllib urllib wsgiref xml zipfile zoneinfo".split()) and not p.name.startswith("_sysconfigdata"):
   z.write(f,p)
PY
bash portable/icon.sh
python3 -B portable/package.py
otool -arch all -L "$framework/modules/"*.so "$framework/libpython.dylib" "$c/MacOS/"* > "$d/dependencies.txt"
if grep -E '^[[:space:]]+/' "$d/dependencies.txt"|grep -vE '^[[:space:]]+/(System/Library|usr/lib)/';then exit 1;fi
for binary in "$framework/modules/"*.so "$framework/libpython.dylib" "$c/MacOS/"*; do
 archs=$(lipo -archs "$binary"); [[ "$archs" == *arm64* && "$archs" == *x86_64* ]]
 codesign -f -s - "$binary" 2>/dev/null
done
codesign -f -s - "$app"
codesign --verify --deep --strict "$app"
ln -s /Applications "$d/stage/Applications"
cp GUIDE.txt "$d/stage/先读我 - 安装与使用.txt"
