"""Opt-in, previewed project instructions. Never edit the project's business files."""
import os
from pathlib import Path
import stat
from shijindu.catalog import folders
from shijindu.model import Problem, fingerprint

BEGIN="<!-- shijindu-progress:v1 -->"
END="<!-- /shijindu-progress -->"
RULE=BEGIN+"""
## 拾进度项目简报

仅在本机已启用 shijindu MCP 且用户授权执行的项目中使用。阶段交付、遇到阻塞、待验收、重开或结项时，主动用 list_projects 核对当前项目。确认匹配后，用 report_progress 记录稳定任务名、已验证的变化与限制、可共享的相对证据位置和下一步，并核对返回项目。沿用原项目任务规则。
普通问答、只读任务、没有变化或无法核实目录时跳过。不得写入凭据、聊天或个人明细。未接入或被拒绝时不得扩权、改用其他目录、发布或派工。
"""+END


def rule_action(action,key,proof=None):
    entry=folders().get(key)
    if not entry or not entry["enabled"] or entry.get("relink"):
        raise Problem("请先关联并启用项目。")
    path=Path(entry["path"])
    if path.resolve()!=path or not path.is_dir():
        raise Problem("项目位置已变化。")
    f=path/"AGENTS.md"
    if f.is_symlink() or f.exists() and (not f.is_file() or f.stat().st_nlink!=1 or f.stat().st_size>512000):
        raise Problem("请检查 AGENTS.md 的类型、大小和链接。")
    original=f.read_bytes() if f.exists() else None
    text=(original or b"").decode()
    if BEGIN in text or END in text:
        if text.count(BEGIN)!=1 or text.count(END)!=1 or RULE not in text:
            raise Problem("规则已被手动编辑，已保留原文。")
        op="移除"
        new=text.replace(RULE,"",1)
        if text.endswith(RULE+"\n"):
            new=text[:-len(RULE)-1].removesuffix("\n\n")
    else:
        op="追加" if original is not None else "创建"
        new=text+("\n\n" if original is not None else "")+RULE+"\n"
    expected=fingerprint([str(f),original is None,text,new])
    if action=="preview":
        return expected+"\n"+op+"\n"+str(f)+"\n\n"+RULE
    if proof!=expected:
        raise Problem("文件已变化，请重新预览。")
    if original is None:
        with f.open("xb") as stream:
            stream.write(new.encode())
    else:
        if os.name=="nt":
            from shijindu.winfiles import open_safe
            fd=open_safe(path,[f.name],write=True)
        else:
            fd=os.open(f,os.O_RDWR|os.O_NOFOLLOW)
        with os.fdopen(fd,"r+b") as stream:
            if os.fstat(stream.fileno()).st_nlink!=1 or stream.read()!=original:
                raise Problem("文件已变化。")
            stream.seek(0)
            stream.write(new.encode())
            stream.truncate()
    return "已"+op+"项目规则。请在新会话使用。"
