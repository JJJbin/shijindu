"""Private, bounded safety copies. Never rotate manual exports or restore points."""
from contextlib import closing
from datetime import datetime
import os
if os.name=='nt':
    from .winfiles import lockfile,lock
else:
    import fcntl
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import tempfile

from .model import Problem
from .catalog import DATA, DB

VERSION = "3.0.0-beta.1" if os.name=="nt" else "2.6.0"
ARCHIVE = DATA.parent / "Shijindu-Automatic"
LIMITS = {"daily": 7, "upgrade": 3}


def read_index():
    index = ARCHIVE / "managed.json"
    if ARCHIVE.is_symlink() or index.is_symlink() or index.is_file() and index.stat().st_size>65536:
        raise Problem("备份目录不能使用链接。")
    if not index.exists():
        return {"version":"", "entries":[]}
    doc = json.loads(index.read_text())
    if not isinstance(doc,dict) or not isinstance(doc.get("entries"),list):
        raise Problem("备份索引异常。")
    for e in doc["entries"]:
        if (not isinstance(e,dict) or e.get("kind") not in LIMITS or
                not re.fullmatch(r"(?:daily|upgrade)-[0-9]{8}-[a-f0-9]{12}\.sjbackup",e.get("name",""))):
            raise Problem("备份索引异常。")
    return doc


def signature(path):
    if path.is_symlink() or not path.is_file():
        return None
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def save_index(doc):
    with tempfile.NamedTemporaryFile(dir=ARCHIVE,mode="w",delete=False) as f:
        json.dump(doc,f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name,ARCHIVE/"managed.json")


def maintain():
    from transfer import write_backup
    from uuid import uuid4
    if not DB.is_file():
        return
    if DB.is_symlink() or DATA.is_symlink() or ARCHIVE.is_symlink():
        raise Problem("请检查本机数据与备份目录。")
    ARCHIVE.mkdir(mode=0o700,exist_ok=True)
    fd=lockfile(ARCHIVE) if os.name=='nt' else os.open(ARCHIVE,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        if os.name!='nt' and (os.fstat(fd).st_uid!=os.getuid() or os.fstat(fd).st_mode & 0o077):
            raise Problem("自动备份目录只允许当前用户访问。")
        lock(fd, True) if os.name=='nt' else fcntl.flock(fd,fcntl.LOCK_EX)
        doc=read_index()
        today=datetime.now().strftime("%Y%m%d")
        kind="upgrade" if doc.get("version")!=VERSION else "daily"
        entries=doc["entries"]
        if kind=="daily" and entries and entries[0].get("day")==today and (
                signature(ARCHIVE/entries[0]["name"])==entries[0].get("hash") and entries[0].get("hash")):
            return
        name=f"{kind}-{today}-{uuid4().hex[:12]}.sjbackup"
        with closing(sqlite3.connect(DB.as_uri()+"?mode=ro",uri=True,timeout=8)) as cx:
            cx.execute("BEGIN")
            if cx.execute("PRAGMA quick_check(1)").fetchone()!=("ok",):
                raise Problem("数据库需要检查，已保留全部备份。")
            write_backup(cx,ARCHIVE/name)
        entries.insert(0,dict(kind=kind,name=name,day=today,hash=signature(ARCHIVE/name)))
        doc["version"]=VERSION
        old=[e for e in entries if e["kind"]==kind][LIMITS[kind]:]
        doc["entries"]=[e for e in entries if e not in old]
        save_index(doc)
        for e in old:
            path=ARCHIVE/e["name"]
            if e.get("hash") and signature(path)==e["hash"]:
                path.unlink()
    finally:
        os.close(fd)


def diagnose(desktop):
    from .inference import executable
    result={"拾进度":VERSION}
    def check(key,probe):
        try:
            result[key]=probe()
        except Exception:
            result[key]="需检查"
    check("Codex",lambda:"已找到" if executable() else "未找到")
    check("MCP 配置",lambda:"已接入" if desktop.config()[1]==desktop.ENTRY else "未接入或配置不同")
    def skills():
        count=0
        for name in ("shijindu-progress","shijindu-lessons"):
            target,content=desktop.skill_file(name)
            count+=int(target.exists() and target.read_bytes()==content)
        return f"{count} / 2"
    check("Skill 文件",skills)
    def hooks():
        _,before,after=desktop.hook_plan()
        return "4 / 4 已配置" if before and before==after else "尚未完整配置"
    check("钩子配置",hooks)
    def database():
        with closing(sqlite3.connect(DB.as_uri()+"?mode=ro",uri=True)) as cx:
            return "正常" if cx.execute("PRAGMA quick_check(1)").fetchone()==("ok",) else "需检查"
    check("数据库",database)
    def copies():
        entries=read_index()["entries"]
        if not entries:return "暂无自动备份"
        last=entries[0]
        if not last.get("hash") or signature(ARCHIVE/last["name"])!=last["hash"]:
            return "最新备份需检查"
        return last["day"]+" · 已校验 · "+str(len(entries))+" 份"
    check("本机自动备份",copies)
    return result
