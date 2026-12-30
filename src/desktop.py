"""One installation, one private database per OS account."""
import sqlite3
from zipfile import BadZipFile
import json
import os
from pathlib import Path
import sys
import tempfile
import tomllib

from shijindu.catalog import DATA, DB
from shijindu.db import Library, meta, put_meta
from shijindu.model import Problem, fingerprint
from shijindu.sources import Projects

EXE = Path(__file__).resolve().parents[2] / "MacOS/ProgressHost"
CONFIG = Path(os.environ.get("CODEX_HOME") or Path.home()/".codex") / "config.toml"
ENTRY = {"command":str(EXE),"args":["mcp"]}


def config():
    if CONFIG.is_symlink() or CONFIG.parent.is_symlink() or not CONFIG.is_absolute():
        raise Problem("请在 Codex 中手动管理链接的配置目录。")
    before=CONFIG.read_bytes() if CONFIG.exists() else b""
    try:
        data=tomllib.loads(before.decode())
        current=data.get("mcp_servers",{}).get("shijindu")
    except (ValueError,AttributeError):
        raise Problem("Codex 配置无法解析，原文件未改动。")
    return before,current


def connect():
    if str(EXE).startswith("/Volumes/") or "/AppTranslocation/" in str(EXE):
        raise Problem("请先把拾进度拖入“应用程序”，再从那里打开。")
    before,existing=config()
    if existing is not None:
        if existing!=ENTRY:
            raise Problem("已有同名 MCP 配置。为保护原设置，未覆盖。")
        return "本机 MCP 已接入。请在已添加的项目中打开 Codex 新会话。"
    CONFIG.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    addition='\n[mcp_servers.shijindu]\ncommand = '+json.dumps(str(EXE),ensure_ascii=False)+'\nargs = ["mcp"]\n'
    after=before+addition.encode()
    if tomllib.loads(after.decode())["mcp_servers"]["shijindu"]!=ENTRY:
        raise Problem("未通过配置检查。")
    with tempfile.NamedTemporaryFile(dir=CONFIG.parent,delete=False) as f:
        tmp=Path(f.name)
        f.write(after)
        f.flush()
        os.fsync(f.fileno())
    try:
        if config()[0]!=before:
            raise Problem("Codex 配置正在变化，请重试。")
        os.replace(tmp,CONFIG)
    finally:
        tmp.unlink(missing_ok=True)
    if config()[1]!=ENTRY:
        raise Problem("请检查 Codex 本机配置。")
    return "已接入本机 MCP。请在已添加的项目中打开 Codex 新会话。"


def add(lib, location, index, bind=None):
    path=Path(location).resolve(strict=True)
    if not path.is_dir() or Path.home().is_relative_to(path) or path.is_relative_to(DATA) or "\n" in str(path):
        raise Problem("请选择具体项目文件夹。")
    if index and not (path/"work_tracker/active_tasks.yml").is_file():
        raise Problem("未找到标准在办索引。可选择仅接收简报。")
    with lib.connect(write=True) as cx:
        records=meta(cx,"folders",{})
        match=next((k for k,v in records.items() if v["path"]==str(path)),None)
        if bind and (bind not in records or match and bind!=match):
            raise Problem("目录已关联其他项目，或原项目不存在。")
        key=bind or match or "p-"+fingerprint(str(path))[:20]
        if not bind and not match and key in records:
            from uuid import uuid4
            key="p-"+uuid4().hex[:20]
        if bind and records[key]["index"]!=index:
            raise Problem("请按原项目选择相同的索引读取方式。")
        if key in records and records[key]["index"] and not index:
            raise Problem("该项目已登记任务索引，需要停用时请在项目权限中取消勾选。")
        records[key]=dict(path=str(path),label=records.get(key,{}).get("label",path.name)[:80],
                          aliases=records.get(key,{}).get("aliases",""),index=index,enabled=True)
        put_meta(cx,"folders",records)
        put_meta(cx,"scope",{"enabled":sorted(Projects().enabled(cx))})
    return key


def main():
    os.umask(0o077)
    task=sys.argv[1]
    if task=="mcp":
        from shijindu.mcp import Bridge,serve
        serve(sys.stdin.buffer,sys.stdout.buffer,Bridge(DATA,Path.cwd()))
        return
    if task=="connect":
        print(connect())
        return
    if task=="status":
        print("on" if config()[1]==ENTRY else "off")
        return
    lib=Library(DB)
    if task in ("export","backup","inspect","restore"):
        from transfer import transfer
        print(transfer(lib,task,sys.argv[2:]))
        return
    if task in ("preview","rules"):
        from rules import rule_action
        print(rule_action(task,*sys.argv[2:]))
        return
    if task=="guide":
        with lib.connect(write=True) as cx:
            put_meta(cx,"showGuide",sys.argv[2]=="show")
        print("已更新入门指引")
        return
    if task=="setup":
        # Reject conflicts before granting a directory. Never overwrite another server.
        _, existing = config()
        if existing is not None and existing != ENTRY:
            raise Problem("已有其他同名 MCP 配置，未授权项目。请先核对 Codex 设置。")
        path = Path(sys.argv[2]).resolve(strict=True)
        if str(EXE).startswith("/Volumes/") or "/AppTranslocation/" in str(EXE):
            raise Problem("请将应用复制到应用程序目录后再连接。")
        key = add(lib, path, False)
        try:
            connect()
        except (OSError,Problem) as exc:
            raise Problem(f"已添加目录，MCP 未接入。可在项目权限中撤销。{exc}") from exc
        print(key)
        return
    if task=="add":
        add(lib,sys.argv[2],sys.argv[3]=="index",*sys.argv[4:])
        print("已添加 "+Path(sys.argv[2]).name)
        return
    if task=="serve":
        from shijindu.server import Server
        import threading
        with Server(0,lib,Projects(),DATA) as server:
            print(server.origin+" "+server.token,flush=True)
            def stop():
                sys.stdin.buffer.read()
                server.shutdown()
            threading.Thread(target=stop,daemon=True).start()
            server.serve_forever(poll_interval=.25)


if __name__=="__main__":
    try:
        main()
    except Problem as error:
        print(str(error))
        sys.exit(1)
    except (BadZipFile,sqlite3.Error,KeyError,AttributeError,TypeError,IndexError,RuntimeError,OverflowError):
        print("文件内容或数据库未通过验证，请检查版本和完整性。")
        sys.exit(1)
    except (OSError,ValueError):
        print("本机文件无法访问。请检查目录和写入权限。")
        sys.exit(1)
