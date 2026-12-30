"""Normalize Finder icon coordinates and numeric file owners in a new makehybrid image.
Only leaf catalog records are touched. Require an exact match to the staging tree.
"""
from collections import Counter
from pathlib import Path
import sys
p=Path(sys.argv[1])
assert p.name=="clean.dmg" and p.parent.name.startswith("raw-release-")
d=bytearray(p.read_bytes())
def num(i,n=4):return int.from_bytes(d[i:i+n],"big")
h=d.index(b"H+\x00\x04")
assert h%512==0
unit=num(h+40)
start=h-1024+num(h+288)*unit
size=num(h+292)*unit
node=num(start+32,2)
assert node in (4096,8192,16384) and size%node==0
expected=Counter(f.name for f in Path(".local/distribution/stage").rglob("*"))
expected["拾进度 2.0.0"]+=1
found=Counter()
for a in range(start,start+size,node):
    if d[a+8]!=255:continue
    for k in range(num(a+10,2)):
        key=a+num(a+node-2*(k+1),2)
        row=key+2+num(key,2)
        assert a<key<row<a+node
        if num(row,2) not in (1,2):continue
        name=d[key+8:row].decode("utf-16-be")
        found[name]+=1
        assert name in expected
        d[row+32:row+40]=bytes(8)
        if name=="Applications":
            assert d[row+48:row+56]==b"slnkrhap"
            continue
        assert d[row+48:row+80]==bytes(10)+b"\xff"*4+bytes(18)
        d[row+58:row+62]=bytes(4)
assert found==expected
assert "com.apple.provenance".encode("utf-16-be") not in d
p.write_bytes(d)
print("Catalog verified",sum(found.values()))
