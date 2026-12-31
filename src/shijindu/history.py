"""Opt-in local Codex rollouts. Messages stay in RAM, outside exports and MCP."""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import secrets
import tempfile
import threading
import time

from .digest import SPLIT,analyze,apply_plans,validate_plan,verdict
from .model import Problem, fingerprint

LIMIT = 2 * 1024 * 1024
MESSAGE_LIMIT = 16 * 1024 * 1024
STATES = ("待核实", "进行中", "待你确认", "受阻", "报告完成")
SECRET = re.compile(r"(?i)(?:bearer\s+\S+|(?:pass(?:word|wd)|token|secret|api[_-]?key|密码|密钥)\s*[:=：]\s*\S+|(?:sk-|gh[pousr]_|github_pat_)\S{10,}|-----BEGIN .*PRIVATE KEY-----|https?://\S+\?\S+)")
FILE = re.compile(r"[^\s/\[\]()<>：，。]{1,160}\.(?:pdf|docx?|xlsx?|pptx?|csv|md|txt|html?|zip|dmg|png|js|py|swift|tsx?)\b",re.I)


def clean(text):
    if not isinstance(text,str):
        return ""
    text = re.sub(r"^\s*<(recommended_plugins|codex_internal_context)>.*?</\1>\s*", "", text, flags=re.S)
    if text.lstrip().startswith(("<external_codex_apps_", "<codex_internal_context", "<recommended_plugins",
                                "<send_user_message_question_reply>", "<image>")):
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


def source_kind(meta):
    source = meta.get("source")
    kind = meta.get("thread_source")
    child = source.get("subagent") if isinstance(source,dict) else None
    if kind == "guardian_review" or isinstance(child,dict) and child.get("other")=="guardian":
        return None
    if kind=="subagent" or child is not None:
        return "child" if isinstance(child,dict) and "thread_spawn" in child else None
    if kind=="agent_created_thread":
        return "delegated"
    return "command" if source=="exec" else "dialog"


def temporary_run(path,kind):
    if os.name=="nt":
        return kind=="command" and Path(path).is_relative_to(tempfile.gettempdir())
    return kind=="command" and any(Path(path).is_relative_to(d)
        for d in ("/tmp","/private/tmp","/var/folders","/private/var/folders"))


def milestone(row):
    return dict(request=row["request"],answer=row["answer"],answer_hash=row.get("answer_hash"),
                status=row["status"],time=row["time"],signal=row.get("signal"),check=row.get("check"),
                request_hash=row.get("request_hash"),length=row.get("length",len(row["request"])))


def merge_segments(cache):
    sessions = {}
    for row in cache.values():
        if row["title"]:
            sessions.setdefault(row["session"],[]).append(row)
    for parts in sessions.values():
        if len(parts)==1:
            yield parts[0]
            continue
        parts.sort(key=lambda r:(r["time"],r["mtime"]))
        latest = dict(parts[-1])
        steps = []
        for part in parts:
            steps.extend(part["steps"])
            steps.append(milestone(part))
        unique = {(v["time"],v["request"],v["answer"]):v for v in steps}
        latest["steps"] = sorted(unique.values(),key=lambda v:v["time"])[:-1]
        first = min(parts,key=lambda r:r["first"] or r["time"])
        latest.update(title=first["title"],topic=first["topic"],first=first["first"])
        latest["files"] = list(dict.fromkeys(name for r in parts for name in r["files"]))[-6:]
        yield latest


def summarize(f, row, limit, cancelled):
    while f.tell() < limit:
        if cancelled():
            return False
        start = f.tell()
        line = f.readline(min(LIMIT,limit-start))
        if len(line)==LIMIT and not line.endswith(b"\n") and b'"message"' in line[:500] and b'"user"' in line[:500]:
            line += f.readline(min(MESSAGE_LIMIT-LIMIT,limit-f.tell()))
        if not line:
            break
        if not line.endswith(b"\n"):
            if len(line) >= LIMIT and limit-f.tell()>0:
                while line and not line.endswith(b"\n"):
                    line = f.readline(min(LIMIT,limit-f.tell()))
                row["skips"] += 1
                continue
            f.seek(start)
            break
        if not any(tag in line for tag in (b'"task_started"', b'"turn_context"', b'"user_message"', b'"agent_message"', b'"task_complete"', b'"message"')):
            continue
        try:
            event = json.loads(line)
        except (ValueError,RecursionError):
            row["skips"] += 1
            continue
        if isinstance(event,dict) and isinstance(event.get("payload"),dict):
            payload = event["payload"]
            if (event.get("type")=="turn_context" or
                    event.get("type")=="event_msg" and payload.get("type")=="task_started"):
                turn = payload.get("turn_id")
                row["pending_check"] = fingerprint([row["session"],turn]) if isinstance(turn,str) and turn else None
                continue
        pair = message(event) if isinstance(event,dict) else None
        if not pair:
            continue
        role,raw = pair
        text = clean(raw)
        if not text:
            continue
        if (role=="assistant" and row.get("inferred") and row.get("answer") and
                row["answer"]!=text[:520]):
            row["steps"].append(milestone(row))
        if role=="assistant" and not row.get("title") and row["kind"] in ("child","delegated"):
            row.update(title="协作回复（缺少原始需求）",request="未找到独立的用户请求",
                       topic=row["session"],inferred=True)
        if role == "user":
            if row.get("answer"):
                # Retain only short milestones, never a full transcript.
                row["steps"].append(milestone(row))
            if not row.get("title") or row.get("inferred"):
                row["inferred"] = False
                row["title"] = text[:180]
                row["topic"] = fingerprint(text)
            initial=verdict(text,"")
            row.update(check=row.pop("pending_check",None),request=text[:280],request_hash=fingerprint(text),
                       length=len(text),answer_hash=None,answer="",status=initial[0] if initial[0] in
                       ("用户确认","已取消","已暂停") else STATES[0],next="",signal=initial)
        elif row.get("title"):
            hint = re.search(r"(?:下一步|接下来|待办|还需|建议|请你|next step)[:： ]?[^。！？\n]{1,160}",text,re.I)
            row.update(answer=text[:520],answer_hash=fingerprint(text),status=classify(text),signal=verdict(row["request"],text),next=hint[0] if hint else "")
            parts = [p.strip() for p in SPLIT.split(row["request"]) if p.strip()]
            if len(parts)>1 and all(len(p)>=5 for p in parts):
                row["signal"]=("待核实","一条回复涉及多项需求，未单独验证")
                row["status"]="待核实"
            if row["signal"][0] in ("已暂停","已取消","用户确认","已实现待验证","需返工","报告验证通过"):
                row["status"]=row["signal"][0]
            row["files"] = list(dict.fromkeys(row["files"]+[s[:100] for s in FILE.findall(text)]))[-6:]
        stamp = event.get("timestamp")
        if isinstance(stamp,str):
            try:
                row["time"] = datetime.fromisoformat(stamp).astimezone(timezone.utc).isoformat()
                if not row["first"]: row["first"] = row["time"]
            except (ValueError,OverflowError,OSError):
                pass
    row["pos"] = f.tell()
    return True


def prefix_hash(stream, length):
    """A larger file may contain a correction rather than an append."""
    pos = stream.tell()
    stream.seek(0)
    digest = hashlib.sha256()
    while length:
        data = stream.read(min(length,1024*1024))
        if not data:
            raise OSError("incomplete history")
        digest.update(data)
        length -= len(data)
    stream.seek(pos)
    return digest.digest()


class History:
    def __init__(self,data,root=None):
        self.root = Path(root or os.environ.get("CODEX_HOME") or Path.home()/".codex")
        self.file = data/"codex-scope.json"
        self.grant = ""
        self.scanned = False
        self.lock = threading.RLock()
        self.generation = self.last = self.revision = 0
        self.running = self.discovering = False
        self.cache, self.catalog, self.scope = {}, {}, {}
        self.children = False
        self.commands = False
        self.plans=[]
        self.computed=-1
        self.error = ""
        self.stats = {}
        if self.file.is_file() and not self.file.is_symlink():
            try:
                settings = json.loads(self.file.read_bytes())
                if settings["root"] == str(self.root):
                    self.grant = settings.get("grant","")
                    raw=settings.get("plans",[])
                    if (isinstance(raw,list) and len(raw)<=200 and all(isinstance(plan,list) and
                        all(isinstance(g,list) and g and all(isinstance(r,str) and len(r)==20 for r in g)
                            for g in plan) for plan in raw)):
                        self.plans=raw
                    self.commands = settings.get("commands",True) is True
                    self.children = settings.get("children") is True
                    self.scope = {fingerprint(p):p for p in settings["paths"] if isinstance(p,str) and Path(p).is_absolute()}
            except (ValueError,TypeError,KeyError,OSError):
                self.error = "授权文件无法读取，请重新选择。"

    def select(self,ids,children=False,commands=False):
        if not isinstance(ids,list) or any(not isinstance(i,str) for i in ids):
            raise Problem("请重新选择项目。")
        choices = {**self.scope, **{k:v["path"] for k,v in self.catalog.items()}}
        if any(i not in choices for i in ids):
            raise Problem("项目列表已变化，请重新发现。")
        new = {i:choices[i] for i in ids}
        grant = secrets.token_hex(16)
        if new:
            with tempfile.NamedTemporaryFile(dir=self.file.parent,delete=False) as f:
                f.write(json.dumps(dict(root=str(self.root),paths=list(new.values()),grant=grant,children=children,commands=commands)).encode())
            os.replace(f.name,self.file)
        else:
            self.file.unlink(missing_ok=True)
        self.plans=[]
        self.generation += 1
        self.scope, self.catalog = new, {}
        self.grant = grant
        self.scanned = False
        self.children = children and bool(new)
        self.commands = commands and bool(new)
        self.cache = {k:r for k,r in self.cache.items() if r["project"] in new and (self.children or r["kind"]!="child")
                      and (self.commands or r["kind"]!="command")}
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
            if os.name=="nt":
                from .winfiles import sessions
                for stream,info in sessions(base,fail):
                    yield stream,info,folder=="archived_sessions"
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
            scope,previous,children,commands = self.scope,self.cache,self.children,self.commands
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
                    if os.name=="nt":
                        path=path.removeprefix("\\\\?\\")
                        if len(Path(path).drive)!=2:
                            continue
                        path=str(Path(path))
                    kind = source_kind(meta)
                    if not kind or (not discover and ((kind=="child" and not children) or (kind=="command" and not commands))):
                        continue
                    key = fingerprint(path)
                    session = fingerprint([path,sid])
                    if discover:
                        entry = found.setdefault(key,dict(path=path,count=0,archived=0,
                            temporary=temporary_run(path,kind),children=0,commands=0))
                        if session not in seen:
                            entry["count"] += 1
                            entry["archived"] += int(archived)
                            entry["children"] += int(kind=="child")
                            entry["commands"] += int(kind=="command")
                            entry["temporary"] &= temporary_run(path,kind)
                            seen.add(session)
                        continue
                    if key not in scope:
                        continue
                    if session not in seen:
                        stats["sessions"] += 1
                        seen.add(session)
                    else:
                        stats["extra_segments"] += 1
                    identity = fingerprint([session,info.st_dev,info.st_ino])
                    old = previous.get(identity,{})
                    inode = [info.st_dev,info.st_ino]
                    reuse = old.get("inode")==inode and old.get("header")==fingerprint(meta) and (
                        old["size"]<info.st_size or (old["size"]==info.st_size and old["mtime"]==info.st_mtime_ns))
                    if reuse and old["size"]<info.st_size:
                        reuse = prefix_hash(f,old["size"])==old.get("prefix")
                    row = dict(old,steps=old["steps"].copy()) if reuse else dict(session=session,kind=kind,first="",project=key,identity=identity,files=[],steps=[],skips=0,
                        inode=inode,header=fingerprint(meta),time="",title="")
                    if reuse:
                        f.seek(row["pos"])
                    if not summarize(f,row,info.st_size,cancelled):
                        return
                    if not reuse or old["size"]!=info.st_size:
                        row["prefix"] = prefix_hash(f,info.st_size)
                    row.update(archived=archived,mtime=info.st_mtime_ns,size=info.st_size)
                    cache[identity] = row
                    stats["skipped"] += row["skips"]
                    if not row["time"]:
                        row["time"] = datetime.fromtimestamp(info.st_mtime,timezone.utc).isoformat()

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
                        self.scanned = not error
                        self.cache = cache
                        stats["empty"] = len(seen - {r["session"] for r in cache.values() if r["title"]})
                    self.error,self.stats = error,dict(stats)
                    self.last = time.monotonic()
                    self.revision += 1

    def regroup(self,body):
        if self.running or self.discovering or not self.scope:
            raise Problem("请等待整理结束。")
        items=self.snapshot()["items"]
        plans=list(self.plans)
        if body.get("undo") is True:
            if plans:plans.pop()
        else:
            plans.append(validate_plan(items,body.get("refs"),body.get("groups")))
        if len(plans)>200:
            raise Problem("已达到复核上限，请先撤回旧分组。")
        with tempfile.NamedTemporaryFile(dir=self.file.parent,delete=False) as f:
            f.write(json.dumps(dict(root=str(self.root),paths=list(self.scope.values()),grant=self.grant,
                children=self.children,commands=self.commands,plans=plans)).encode())
        os.replace(f.name,self.file)
        self.plans=plans
        self.revision+=1

    def snapshot(self):
        groups = {}
        for row in sorted(merge_segments(self.cache),key=lambda r:r["time"],reverse=True):
            if not row["title"]:
                continue
            topic = row["topic"] if len(row["title"])>=10 else row["session"]
            k = fingerprint([row["project"],row["kind"],topic])
            group = groups.setdefault(k,dict(id=k,project=row["project"],title=row["title"],kind=row["kind"],entries=[]))
            group["entries"].append({"source":row["session"][:16], "check":row.get("check"),"reason":(row.get("signal") or ["",""])[1], **{n:row[n] for n in ("time","request","answer","status","next","files","archived","steps")}})
        if self.revision!=self.computed:
            base,self.hints=analyze(merge_segments(self.cache))
            self.items=apply_plans(base,self.plans)
            self.computed=self.revision
        return dict(items=self.items,hints=self.hints,plans=len(self.plans),projects=self.scope,children=self.children,commands=self.commands,groups=list(groups.values()),choices=self.catalog,
                    running=self.running,discovering=self.discovering,stats=self.stats,
                    error=self.error,revision=self.revision)

    def request(self,body):
        with self.lock:
            action = body.get("action","poll")
            if action=="regroup":
                self.regroup(body)
                return self.snapshot()
            if action == "select":
                self.select(body.get("ids"),body.get("children") is True,body.get("commands") is True)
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
