"""Opt-in local Codex rollouts. Messages stay in RAM, outside exports and MCP."""
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import threading
import time

from .model import Problem, fingerprint

LIMIT = 2 * 1024 * 1024
STATES = ("待核实", "进行中", "待你确认", "受阻", "报告完成")
SECRET = re.compile(r"(?i)(?:bearer\s+\S+|(?:pass(?:word|wd)|token|secret|api[_-]?key|密码|密钥)\s*[:=：]\s*\S+|(?:sk-|gh[pousr]_|github_pat_)\S{10,}|-----BEGIN .*PRIVATE KEY-----|https?://\S+\?\S+)")
FILE = re.compile(r"[^\s/\[\]()<>：，。]{1,160}\.(?:pdf|docx?|xlsx?|pptx?|csv|md|txt|html?|zip|dmg|png|js|py|swift|tsx?)\b",re.I)


def clean(text):
    if not isinstance(text,str):
        return ""
    if "# My request for Codex:" in text and text.lstrip().startswith("# Context from my IDE"):
        text = text.split("# My request for Codex:",1)[1]
    text = text[:32000].encode("utf-8","replace").decode()
    text = re.sub(r"-----BEGIN [^-]*PRIVATE KEY-----.*?(?:-----END [^-]*PRIVATE KEY-----|$)", "[已遮盖]", text, flags=re.S)
    text = re.sub(r"```.*?(?:```|$)", " [代码省略] ", text, flags=re.S)
    text = re.sub(r"<(?:environment_context|permissions instructions|app-context)>.*?</(?:environment_context|permissions|app-context)>","",text,flags=re.S)
    if text.strip().startswith(("# AGENTS.md instructions", "<environment_context>", "<turn_aborted>", "<permissions instructions>")):
        return ""
    text = SECRET.sub("[已遮盖]",text)
    return re.sub(r"\s+", " ", text.replace(str(Path.home()),"~")).strip()


def classify(text):
    if not text:
        return "待核实"
    if re.search(r"不需要你|无需(?:你|用户)?确认|未受阻|没有受阻|无需等待|not blocked",text,re.I):
        return "待核实"
    if re.search(r"需要你|等待你|待(?:你|用户|您)?(?:确认|验收|决定)|请(?:你|您)?确认|awaiting (?:your )?approval",text,re.I):
        return "待你确认"
    if re.search(r"受阻|被阻塞|无法继续|缺少权限|blocked by|permission denied",text,re.I):
        return "受阻"
    if re.search(r"未完成|没完成|未修复|无法确认|未解决|不能确认|不可用|还没|不代表完成|未交付|部分完成|计划完成|尚未|暂未|未验证|没有完成|还需|失败|待办|未通过|仍有|not (?:done|complete|fixed)|remaining|failed|[?？]",text,re.I):
        return "待核实"
    if re.search(r"进行中|正在|继续处理|in progress",text,re.I):
        return "进行中"
    if re.search(r"下一步|接下来|next steps?",text,re.I):
        return "待核实"
    if re.search(r"已(?:全部|经)?完成|全部通过|已修复|已交付|\b(?:completed|done|fixed)\b",text,re.I):
        return "报告完成"
    return "待核实"


def message(event):
    obj = event.get("payload")
    if not isinstance(obj,dict):
        return None
    kind = obj.get("type")
    if event.get("type") == "event_msg":
        if kind == "user_message":
            return "user",obj.get("message")
        if kind == "agent_message" and obj.get("phase") != "commentary":
            return "assistant",obj.get("message")
        if kind == "task_complete":
            return "assistant",obj.get("last_agent_message")
    if event.get("type") == "response_item" and kind == "message":
        role = obj.get("role")
        content = obj.get("content")
        if role in ("user","assistant") and obj.get("phase") != "commentary" and isinstance(content,list):
            return role," ".join(x["text"] for x in content if isinstance(x,dict)
                and x.get("type") in ("input_text","output_text") and isinstance(x.get("text"),str))


def summarize(f, row, limit, cancelled):
    while f.tell() < limit:
        if cancelled():
            return False
        start = f.tell()
        line = f.readline(min(LIMIT,limit-start))
        if not line:
            break
        if not line.endswith(b"\n"):
            if len(line) == LIMIT:
                while line and not line.endswith(b"\n"):
                    line = f.readline(min(LIMIT,limit-f.tell()))
                row["skips"] += 1
                continue
            f.seek(start)
            break
        if not any(tag in line for tag in (b'"user_message"', b'"agent_message"', b'"task_complete"', b'"message"')):
            continue
        try:
            event = json.loads(line)
        except (ValueError,RecursionError):
            row["skips"] += 1
            continue
        pair = message(event) if isinstance(event,dict) else None
        if not pair:
            continue
        role,raw = pair
        text = clean(raw)
        if not text:
            continue
        if role == "user":
            if row.get("answer") and text[:280] != row.get("request"):
                # Retain only short milestones, never a full transcript.
                step = dict(request=row["request"][:120],answer=row["answer"][:180],
                            status=row["status"],time=row["time"])
                row["steps"] = (row["steps"]+[step])[-4:]
            if not row.get("title"):
                row["title"] = text[:180]
                row["topic"] = fingerprint(text)
            row.update(request=text[:280],answer="",status=STATES[0],next="")
        elif row.get("title"):
            hint = re.search(r"(?:下一步|接下来|待办|还需|建议|请你|next step)[:： ]?[^。！？\n]{1,160}",text,re.I)
            row.update(answer=text[:520],status=classify(text),next=hint[0] if hint else "")
            row["files"] = list(dict.fromkeys(row["files"]+[s[:100] for s in FILE.findall(text)]))[-6:]
        stamp = event.get("timestamp")
        if isinstance(stamp,str):
            try:
                row["time"] = datetime.fromisoformat(stamp).astimezone(timezone.utc).isoformat()
            except (ValueError,OverflowError,OSError):
                pass
    row["pos"] = f.tell()
    return True


class History:
    def __init__(self,data,root=None):
        self.root = Path(root or os.environ.get("CODEX_HOME") or Path.home()/".codex")
        self.file = data/"codex-scope.json"
        self.lock = threading.RLock()
        self.generation = self.last = self.revision = 0
        self.running = self.discovering = False
        self.cache, self.catalog, self.scope = {}, {}, {}
        self.error = ""
        self.stats = {}
        if self.file.is_file() and not self.file.is_symlink():
            try:
                settings = json.loads(self.file.read_bytes())
                if settings["root"] == str(self.root):
                    self.scope = {fingerprint(p):p for p in settings["paths"] if isinstance(p,str) and Path(p).is_absolute()}
            except (ValueError,TypeError,KeyError,OSError):
                self.error = "授权文件无法读取，请重新选择。"

    def select(self,ids):
        if not isinstance(ids,list) or any(not isinstance(i,str) for i in ids):
            raise Problem("请重新选择项目。")
        choices = {**self.scope, **{k:v["path"] for k,v in self.catalog.items()}}
        if any(i not in choices for i in ids):
            raise Problem("项目列表已变化，请重新发现。")
        new = {i:choices[i] for i in ids}
        if new:
            with tempfile.NamedTemporaryFile(dir=self.file.parent,delete=False) as f:
                f.write(json.dumps(dict(root=str(self.root),paths=list(new.values()))).encode())
            os.replace(f.name,self.file)
        else:
            self.file.unlink(missing_ok=True)
        self.generation += 1
        self.scope, self.catalog = new, {}
        self.cache = {k:r for k,r in self.cache.items() if r["project"] in new}
        self.discovering = False
        self.stats, self.error = {}, ""
        self.revision += 1
        self.last = 0

    def files(self,stats):
        root = self.root
        if not root.is_absolute() or root.resolve()!=root or not root.is_dir():
            raise Problem("未找到本机 Codex 记录。请先在 Codex 中开始一次会话。")
        def fail(_):
            stats["unreadable"] += 1
        for folder in ("sessions","archived_sessions"):
            base = root/folder
            if not base.is_dir() or base.is_symlink():
                continue
            for _,_,names,fd in os.fwalk(base,onerror=fail,follow_symlinks=False):
                for name in names:
                    if not name.endswith(".jsonl"):
                        continue
                    try:
                        info = os.stat(name,dir_fd=fd,follow_symlinks=False)
                        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
                            continue
                        with os.fdopen(os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd),"rb") as f:
                            info = os.fstat(f.fileno())
                            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
                                continue
                            yield f,info,folder=="archived_sessions"
                    except OSError as exc:
                        fail(exc)

    def scan(self,generation,discover):
        stats,found,cache,seen = Counter(),{},{},set()
        cancelled = lambda: generation != self.generation
        error = ""
        with self.lock:
            scope,previous = self.scope,self.cache
        try:
            for f,info,archived in self.files(stats):
                if cancelled():
                    return
                try:
                    header = json.loads(f.readline(LIMIT))
                    meta = header["payload"]
                    if header["type"]!="session_meta" or not isinstance(meta,dict):
                        raise ValueError()
                    path,sid = meta["cwd"],meta["id"]
                    if (not isinstance(sid,str) or not sid or not isinstance(path,str)
                            or not Path(path).is_absolute() or any(ord(x)<32 for x in path)):
                        raise ValueError()
                    try:
                        path.encode()
                        sid.encode()
                    except UnicodeError:
                        raise ValueError()
                    if isinstance(meta.get("source"),dict) and "subagent" in meta["source"]:
                        continue
                    key = fingerprint(path)
                    if (key,sid) in seen:
                        continue
                    seen.add((key,sid))
                    if discover:
                        entry = found.setdefault(key,dict(path=path,count=0,archived=0))
                        entry["count"] += 1
                        entry["archived"] += int(archived)
                        continue
                    if key not in scope:
                        continue
                    stats["sessions"] += 1
                    identity = fingerprint([path,sid])
                    old = previous.get(identity,{})
                    inode = [info.st_dev,info.st_ino]
                    reuse = old.get("inode")==inode and old.get("header")==fingerprint(meta) and (
                        old["size"]<info.st_size or (old["size"]==info.st_size and old["mtime"]==info.st_mtime_ns))
                    row = dict(old) if reuse else dict(project=key,identity=identity,files=[],steps=[],skips=0,
                        inode=inode,header=fingerprint(meta),time="",title="")
                    if reuse:
                        f.seek(row["pos"])
                    if not summarize(f,row,info.st_size,cancelled):
                        return
                    row.update(archived=archived,mtime=info.st_mtime_ns,size=info.st_size)
                    cache[identity] = row
                    stats["skipped"] += row["skips"]
                    if not row["time"]:
                        row["time"] = datetime.fromtimestamp(info.st_mtime,timezone.utc).isoformat()
                    if not row["title"]:
                        stats["empty"] += 1
                except (TypeError,ValueError,KeyError,RecursionError,OSError,OverflowError):
                    stats["unreadable"] += 1
        except (OSError,Problem) as exc:
            error = str(exc) if isinstance(exc,Problem) else "无法读取 Codex 会话目录。"
        finally:
            with self.lock:
                self.running = False
                if not cancelled():
                    if discover:
                        self.catalog = found
                        self.discovering = True
                    else:
                        self.cache = cache
                    self.error,self.stats = error,dict(stats)
                    self.last = time.monotonic()
                    self.revision += 1

    def snapshot(self):
        groups = {}
        for row in sorted(self.cache.values(),key=lambda r:r["time"],reverse=True):
            if not row["title"]:
                continue
            topic = row["topic"] if len(row["title"])>=10 else row["identity"]
            k = fingerprint([row["project"],topic])
            group = groups.setdefault(k,dict(id=k,project=row["project"],title=row["title"],entries=[]))
            group["entries"].append({n:row[n] for n in ("time","request","answer","status","next","files","archived","steps")})
        return dict(projects=self.scope,groups=list(groups.values()),choices=self.catalog,
                    running=self.running,discovering=self.discovering,stats=self.stats,
                    error=self.error,revision=self.revision)

    def request(self,body):
        with self.lock:
            action = body.get("action","poll")
            if action == "select":
                self.select(body.get("ids"))
            elif action == "cancel":
                self.discovering = False
                self.catalog = {}
                self.generation += 1
                self.revision += 1
            elif action not in ("discover","refresh","poll"):
                raise Problem("未知的整理操作。")
            discover = action=="discover"
            if discover and self.running:
                raise Problem("正在整理，请稍后重试。")
            if not self.running and (discover or (self.scope and not self.discovering and
                    (action!="poll" or time.monotonic()-self.last>=60))):
                self.running = True
                threading.Thread(target=self.scan,args=(self.generation,discover),daemon=True).start()
            return self.snapshot()
