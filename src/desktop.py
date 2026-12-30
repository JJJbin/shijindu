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



def skill_file():
    base = CONFIG.parent/"skills"
    folder = base/"shijindu-progress"
    target = folder/"SKILL.md"
    source = Path(__file__).parent/"skills/shijindu-progress/SKILL.md"
    if any(x.is_symlink() for x in (CONFIG.parent,base,folder,target)):
        raise Problem("Skill 目录含链接，请手动核对。")
    content = source.read_bytes()
    if folder.exists() and (not folder.is_dir() or set(folder.iterdir()) != {target}
            or not target.is_file() or target.read_bytes()!=content):
        raise Problem("已有不同的同名 Skill，未覆盖。")
    return target,content


def bridge(lib,task,args):
    from shijindu.history import History
    target,content = skill_file()
    if task=="remove-skill":
        if target.exists():
            target.unlink()
            target.parent.rmdir()
        return "已移除配套 Skill。MCP 权限请在「各项目」单独管理。"
    paths = sorted(History(DATA).scope.values())
    records = folders_for_bridge(lib)
    allowed = []
    for name in paths:
        path = Path(name)
        if (not path.is_dir() or path.resolve()!=path or Path.home().is_relative_to(path)
                or path.is_relative_to(DATA) or path.is_relative_to(CONFIG.parent)
                or not path.is_relative_to(Path.home()) or path.parent==Path.home() and
                path.name in {"Documents","Desktop","Library","Downloads","Projects","Developer"}):
            continue
        if any(v["path"]==name and (not v["enabled"] or v.get("relink")) for v in records.values()):
            continue
        allowed.append(name)
    if not allowed:
        raise Problem("没有可自动接入的目录。请在「各项目」手动选择具体项目。")
    _,existing = config()
    if existing is not None and existing!=ENTRY:
        raise Problem("已有不同的同名 MCP，保留原设置。历史整理仍可使用。")
    proof = fingerprint([allowed,records])
    if task=="bridge-preview":
        return proof+"\n"+"\n".join(allowed)+f"\n共 {len(allowed)} 个目录，跳过 {len(paths)-len(allowed)} 个。"
    if args != [proof]:
        raise Problem("授权范围变化，请重新预览。")
    connect()
    if not target.exists():
        target.parent.mkdir(parents=True,mode=0o700,exist_ok=True)
        with target.open("xb") as f:
            f.write(content)
    with lib.connect(write=True) as cx:
        if meta(cx,"folders",{})!=records:
            raise Problem("项目已变化。MCP 和 Skill 已登记，请重新核对项目。")
        for name in allowed:
            if any(v["path"]==name for v in records.values()):
                continue
            key = "p-"+fingerprint(name)[:20]
            if key in records:
                raise Problem("项目已迁移，请手动关联。")
            records[key]=dict(path=name,label=Path(name).name[:80],aliases="",index=False,enabled=True)
        put_meta(cx,"folders",records)
        put_meta(cx,"scope",{"enabled":sorted(Projects().enabled(cx))})
    return f"已为 {len(allowed)} 个项目接入 MCP 和 Skill。请在 Codex 新开会话。"


def folders_for_bridge(lib):
    with lib.connect() as cx:
        return meta(cx,"folders",{})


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
    if task in ("bridge-preview","bridge","remove-skill"):
        print(bridge(lib,task,sys.argv[2:]))
        return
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
