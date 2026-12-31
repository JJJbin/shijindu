"""Portable data only. Folder grants and Codex settings never transfer."""
from contextlib import closing
from datetime import datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
import hashlib
import json
import os
import sqlite3
import shutil
import tempfile
from uuid import uuid4
from zipfile import ZipFile, ZIP_DEFLATED

from shijindu.catalog import DATA
from shijindu.db import SCHEMA, meta, put_meta
from shijindu.model import Problem, json_text, now
from shijindu.sources import path_parts, read_at

TABLES=("meta","items","events","requests","coverage","refs","ref_events","reviews")
MAX=256*1024*1024
LIMIT=5000
FORMAT="shijindu-personal-1"


def digest(b):
    return hashlib.sha256(b).hexdigest()


def collect(cx):
    tables={t:cx.execute(f"SELECT * FROM {t}").fetchall() for t in TABLES}
    # Cached HTTP retries are not user records.
    tables["requests"]=[]
    tables["meta"]=[r for r in tables["meta"] if not r[0].startswith(("test-turns:","turn-checks:"))]
    files={}
    root=DATA/"files"
    if root.is_symlink():
        raise Problem("不能备份链接的附件目录。")
    total=0
    if root.is_dir():
        for path in root.rglob("*"):
            if path.is_symlink():
                raise Problem("附件含符号链接，请先检查。")
            if path.is_dir() or path.name==".DS_Store":
                continue
            name=path.relative_to(root).as_posix()
            blob=read_at(root,name,limit=16_000_000,binary=True)[0]
            total+=len(blob)
            if total>MAX or len(files)>=LIMIT:
                raise Problem("备份超出 256 MiB 或 5000 个附件。")
            files["files/"+name]=blob
    files["data.json"]=json_text(tables).encode()
    manifest=dict(format=FORMAT,created=now(),sizes={k:len(v) for k,v in files.items()},
                  digests={k:digest(v) for k,v in files.items()})
    files["manifest.json"]=json_text(manifest).encode()
    if sum(map(len,files.values()))>MAX:
        raise Problem("备份超出 256 MiB，请先整理附件。")
    return files


def write_backup(cx,target):
    if target.suffix!=".sjbackup" or target.exists() or target.is_symlink():
        raise Problem("请使用未占用的 .sjbackup 文件名。")
    if target.resolve().is_relative_to(DATA/"files"):
        raise Problem("请勿将备份放在附件目录内。")
    files=collect(cx)
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        tmp=Path(folder)/"copy.sjbackup"
        with ZipFile(tmp,"x",compression=ZIP_DEFLATED) as z:
            for name,value in files.items():
                z.writestr(name,value)
        read_backup(tmp)
        try:
            os.link(tmp,target)
        except FileExistsError:
            raise Problem("目标文件已存在。")
        except OSError:
            # USB drives using exFAT do not support hard links.
            with target.open("xb") as dest:
                try:
                    with tmp.open("rb") as src:
                        shutil.copyfileobj(src,dest)
                    dest.flush()
                    os.fsync(dest.fileno())
                    read_backup(target)
                except BaseException:
                    target.unlink(missing_ok=True)
                    raise


def read_backup(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size>MAX+8*1024*1024:
        raise Problem("请选择有效的单机版备份文件。")
    with ZipFile(path) as z:
        names=z.namelist()
        if len(names)>LIMIT+2 or len(set(names))!=len(names) or sum(f.file_size for f in z.infolist())>MAX:
            raise Problem("备份过大或含重复文件。")
        header=json.loads(z.read("manifest.json"))
        if header["format"]!=FORMAT or set(names)!={"manifest.json",*header["digests"]}:
            raise Problem("备份版本或文件清单不匹配。")
        files={}
        for name,value in header["digests"].items():
            if name!="data.json" and (not name.startswith("files/") or len(path_parts(name))<2):
                raise Problem("附件路径有误。")
            b=z.read(name)
            if len(b)!=header["sizes"][name] or digest(b)!=value:
                raise Problem("备份校验失败。")
            files[name]=b
        tables=json.loads(files.pop("data.json"))
        if set(tables)!=set(TABLES):
            raise Problem("备份数据不完整。")
        return header,tables,files


def populate(cx,tables):
    for table in reversed(TABLES):
        cx.execute(f"DELETE FROM {table}")
    cx.execute("DELETE FROM sqlite_sequence")
    for table,rows in tables.items():
        if not isinstance(rows,list):
            raise Problem("备份数据格式不正确。")
    for table in TABLES:
        count=len(cx.execute(f"PRAGMA table_info({table})").fetchall())
        if table!="requests":
            cx.executemany(f"INSERT INTO {table} VALUES ("+",".join("?"*count)+")",tables[table])
    if meta(cx,"schema")!=1 or meta(cx,"demo") is not False:
        raise Problem("只支持单机版正式个人库。")
    folders=meta(cx,"folders",{})
    for ident,v in folders.items():
        if not isinstance(v.get("label"),str) or not isinstance(v.get("index"),bool) or not any(cls(v["path"]).is_absolute() for cls in (PurePosixPath,PureWindowsPath)):
            raise Problem("项目元数据异常。")
        v.update(enabled=False,relink=True)
    put_meta(cx,"folders",folders)
    put_meta(cx,"scope",{"enabled":[]})
    put_meta(cx,"lesson-scope",{})
    put_meta(cx,"lesson-cycle",{})
    put_meta(cx,"lesson-events",{})
    cx.execute("DELETE FROM meta WHERE name LIKE 'test-turns:%' OR name LIKE 'turn-checks:%'")
    for table in ("items","events","refs","ref_events","reviews","coverage"):
        for data, in cx.execute(f"SELECT data FROM {table}"):
            if not isinstance(json.loads(data),dict):
                raise Problem("无效的项目记录。")
    for ident,data in cx.execute("SELECT id,data FROM items"):
        v=json.loads(data)
        if v["id"]!=ident or v["kind"] not in ("idea","need") or not isinstance(v["title"],str):
            raise Problem("个人记录无法核实。")
    if cx.execute("PRAGMA foreign_key_check").fetchone() or cx.execute("PRAGMA integrity_check").fetchone()!=("ok",):
        raise Problem("关联记录校验未通过。")


def inspect(path):
    header,tables,files=read_backup(path)
    with closing(sqlite3.connect(":memory:")) as test:
        test.executescript(SCHEMA)
        populate(test,tables)
        projects=meta(test,"folders",{})
        info=(f"备份时间（UTC） {header['created'][:16].replace('T',' ')}\n"
              f"个人记录 {len(tables['items'])} 条 · 项目 {len(projects)} 个 · 附件 {len(files)} 个")
    return digest(json_text(header).encode()),info,tables,files


def export_notes(lib,target):
    if target.suffix!=".txt" or target.is_symlink() or target.exists():
        raise Problem("请选择一个新的 .txt 文件名。")
    from shijindu.model import STATES
    with lib.read() as cx:
        folders=meta(cx,"folders",{})
        lines=["拾进度 · 个人记录",datetime.now().strftime("%Y-%m-%d %H:%M"),""]
        for body, in cx.execute("SELECT data FROM items ORDER BY seq"):
            item=json.loads(body)
            name=folders.get(item["project"],{}).get("label","待归类")
            state="已归档" if item["archived"] else STATES.get(item["state"],item["state"])
            lines.extend([f"{item['id']}  {item['title']}",f"{name} · {state}",item["original"]])
            for k,label in (("goal","目标"),("summary","结论"),("next","下一步"),("follow","跟进日")):
                if item.get(k):
                    lines.append(label+"  "+item[k])
            for result in item.get("results",[]):
                lines.append("成果  "+result["title"]+"  "+result["summary"])
            lines.append("")
    with target.open("x",encoding="utf-8") as stream:
        stream.write("\n".join(lines))
    return "已导出个人记录文本。换机请使用完整备份。"


def transfer(lib,task,args):
    path=Path(args[0])
    if task=="export":
        return export_notes(lib,path)
    if task=="backup":
        with lib.read() as cx:
            write_backup(cx,path)
        return "已导出并校验备份。请妥善保管，文件未加密。"
    fingerprint,info,tables,files=inspect(path)
    if task=="inspect":
        return fingerprint+"\n"+info
    if args[1]!=fingerprint:
        raise Problem("预览后备份已变化，请重新选择。")
    safety=DATA/"恢复前备份"
    safety.mkdir(mode=0o700,exist_ok=True)
    if safety.is_symlink():
        raise Problem("自动备份位置无效。")
    target=safety/(datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+uuid4().hex[:6]+".sjbackup")
    made=[]
    try:
        with lib.connect(write=True) as cx:
            write_backup(cx,target)
            populate(cx,tables)
            for name,blob in files.items():
                f=DATA/name
                parent=DATA
                for part in path_parts(name)[:-1]:
                    parent=parent/part
                    if parent.is_symlink():
                        raise Problem("附件目录包含链接。")
                    parent.mkdir(exist_ok=True,mode=0o700)
                if f.is_symlink() or (f.exists() and (not f.is_file() or f.read_bytes()!=blob)):
                    raise Problem("存在同名不同内容的附件。为保护原文件，恢复已取消。")
                if not f.exists():
                    with f.open("xb") as stream:
                        made.append(f)
                        stream.write(blob)
    except BaseException:
        for f in made:
            f.unlink(missing_ok=True)
        raise
    return "恢复完成。请在「各项目」重新关联文件夹。恢复前副本已保存在数据目录的「恢复前备份」。"
