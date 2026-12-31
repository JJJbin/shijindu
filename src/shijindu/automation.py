"""Local checkpoints for the opt-in history queue. Never persist the input rows."""
import os
if os.name=='nt':
    from .winfiles import lockfile,lock
else:
    import fcntl
import json
import tempfile
import threading
import time

from . import inference as ai
from .digest import TICKET
from .model import Problem, fingerprint

INTERVAL = 60
SIZES = (6, 12, 24)
DAILY = (12, 24, 60, 0)


def empty():
    return dict(tasks=[], lessons=[])


def narrow(record, available):
    """Remove obsolete text, including mixed results that still cite a removed turn."""
    out = empty()
    for kind in out:
        for row in record[kind]:
            keep = [k for k in row["refs"] if k in available]
            if keep == row["refs"]:
                out[kind].append(row)
            elif keep and kind=="tasks":
                out[kind].append(dict(refs=keep, title="原分组的部分依据已变化", state="待核实",
                    summary="历史结论已撤下，仍可查看其余依据。", reason="有请求已变化或移除。",
                    next="请对照最新进展。"))
    return out


class Automation:
    def __init__(self, history, manual=None):
        self.h = history
        self.manual = manual
        self.file = history.file.with_name("review-queue.json")
        self.doc = None
        self.error = ""
        self.process = self.job = None
        self.closed = threading.Event()
        self.owner = None
        self.revision = -1
        self.index = {}
        self.pending = {}
        self.groups = {}
        self.serial = 0
        self.changes = 0
        if manual is not None:
            # Only one running desktop service may change scope or dispatch work.
            fd = lockfile(self.file.parent) if os.name=='nt' else os.open(self.file.parent,os.O_RDONLY)
            try:
                lock(fd,False) if os.name=='nt' else fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                self.owner = fd
            except OSError:
                os.close(fd)
                self.error = "另一窗口正在管理自动整理，请只打开一个拾进度。"
                return
        if self.file.is_file() and not self.file.is_symlink():
            try:
                data = json.loads(self.file.read_bytes())
                if data["scope"]==self.scope() and self.h.scope and data["format"]==1:
                    if (data["size"] not in SIZES or type(data["paused"]) is not bool or
                            set(data["results"]) != set(self.h.scope)):
                        raise ValueError
                    for record in data["results"].values():
                        for kind in ("tasks", "lessons"):
                            for row in record[kind]:
                                if not isinstance(row["refs"],list) or not all(isinstance(k,str) for k in row["refs"]):
                                    raise ValueError
                    self.doc = data
            except (ValueError, OSError, KeyError, TypeError, RecursionError):
                self.error = "本地整理记录无法读取，已停止自动发送。请清除记录后重新授权。"

    def scope(self):
        return fingerprint([str(self.h.root),self.h.grant,sorted(self.h.scope),self.h.children,self.h.commands])

    def save(self):
        self.changes += 1
        tmp = None
        try:
            if not self.doc:
                self.file.unlink(missing_ok=True)
                return
            with tempfile.NamedTemporaryFile(dir=self.file.parent,delete=False) as f:
                tmp = f.name
                f.write(json.dumps(self.doc,ensure_ascii=False).encode())
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp,self.file)
        except OSError:
            self.error = "无法保存整理进度，已停止发送。请检查本机空间和写入权限。"
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
            raise Problem(self.error) from None

    def abort(self):
        self.serial += 1
        ai.stop_process(self.process)
        self.process = self.job = None
        self.changes += 1

    def close(self):
        with self.h.lock:
            self.closed.set()
            self.abort()
            if self.owner is not None:
                os.close(self.owner)
                self.owner = None

    def reset(self):
        self.abort()
        self.doc = None
        self.error = ""
        self.revision = -1
        self.index, self.groups, self.pending = {}, {}, {}
        self.save()

    def select(self, body):
        # History.select rotates its grant so an interrupted scope change fails closed.
        if self.manual is not None and self.owner is None:
            raise Problem(self.error)
        if self.doc and body.get("ids") and body.get("autoScope") != self.doc["scope"]:
            raise Problem("自动整理范围有变化，请刷新后重新核对目录。")
        result = self.h.request(body)
        self.abort()
        self.index, self.groups, self.pending = {}, {}, {}
        self.revision = -1
        if not self.h.scope:
            self.reset()
        elif self.doc:
            if self.doc["cursor"] not in self.h.scope:
                self.doc["cursor"] = ""
            self.doc["failures"] = {k:v for k,v in self.doc["failures"].items() if k in self.h.scope}
            self.doc.update(scope=self.scope(), results={
                k:self.doc["results"].get(k,empty()) for k in self.h.scope})
            self.save()
        return result

    def ready(self):
        return (not self.closed.is_set() and self.h.scanned and self.h.scope and not self.h.running
                and not self.h.discovering and not self.h.error)

    def sync(self):
        if not self.ready() or self.revision==self.h.revision:
            return
        self.index = {k:{} for k in self.h.scope}
        self.groups = {}
        for item in self.h.snapshot()["items"]:
            for e in item["entries"]:
                key = e["version"]
                self.index[item["project"]][key] = e
                self.groups[key] = item["id"]
        self.revision = self.h.revision
        self.changes += 1
        if self.doc:
            changed = False
            for k, entries in self.index.items():
                record = self.doc["results"][k]
                if not self.h.stats.get("unreadable"):
                    fresh = narrow(record, entries)
                    if fresh != record:
                        self.doc["results"][k] = fresh
                        changed = True
            if changed:
                self.save()
        self.plan()

    def plan(self):
        self.pending = {}
        for project, entries in self.index.items():
            tasks = self.doc["results"][project]["tasks"] if self.doc else []
            done = {k for t in tasks for k in t["refs"]}
            self.pending[project] = sorted((k for k in entries if k not in done),
                key=lambda k:entries[k]["time"],reverse=True)

    def preview(self, size, daily=24):
        if type(daily)!=int or daily not in DAILY:
            raise Problem("请选择每日模型调用上限。")
        if not self.ready() or size not in SIZES or type(size)!=int:
            raise Problem("请等待会话读取完成，并选择批量大小。")
        self.sync()
        counts = {p:len(entries) for p,entries in self.index.items()}
        token = fingerprint([self.scope(),size,daily,[sorted(v) for _,v in sorted(self.index.items())]])
        return dict(token=token,counts=counts,batches=sum((n+size-1)//size for n in counts.values()))

    def request(self, body):
        with self.h.lock:
            op = body.get("action")
            if self.manual is not None and self.owner is None and op!="poll":
                raise Problem(self.error)
            if op=="clear":
                self.reset()
            elif op in ("preview","enable"):
                if self.doc or self.error:
                    raise Problem("已有自动整理记录，请先核对。")
                size = body.get("size")
                daily = body.get("daily",24)
                preview = self.preview(size,daily)
                if op=="preview":
                    return preview
                if body.get("consent") is not True or body.get("token")!=preview["token"]:
                    raise Problem("范围或内容已变化，请重新确认。")
                self.doc = dict(format=1,scope=self.scope(),size=size,paused=False,
                    cursor="",runs=0,next=0,day="",used=0,daily=daily,results={p:empty() for p in self.index},failures={})
                self.save()
            elif op in ("pause","resume"):
                if not self.doc or self.error:
                    raise Problem("请先开启自动整理。")
                self.abort()
                self.doc["paused"] = op=="pause"
                if op=="resume":
                    self.doc["failures"] = {}
                self.save()
            elif op!="poll":
                raise Problem("未知的自动整理操作。")
            return self.view()

    def view(self):
        if not self.doc:
            return dict(enabled=False,error=self.error)
        self.sync()
        d = self.doc
        status = dict(enabled=True, scope=d["scope"],size=d["size"],paused=d["paused"],
            running=self.job or "", runs=d["runs"],error=self.error, revision=self.changes,
            projects={}, next=d["next"], daily=d["daily"],
            used=d["used"] if d["day"]==time.strftime("%Y-%m-%d") else 0)
        for p, entries in self.index.items():
            result = narrow(d["results"][p],entries)
            latest = {}
            for k,e in entries.items():
                group = self.groups[k]
                latest[group] = max(latest.get(group,""),e["time"])
            # Reconstruct citations from the live read-only index. Join only unambiguous
            # continuations of the same local topic, without sending previous rows.
            combined = {}
            for row in sorted(result["tasks"],key=lambda t:max(entries[k]["time"] for k in t["refs"]),reverse=True):
                ids = {self.groups[k] for k in row["refs"]}
                group = next(iter(ids)) if len(ids)==1 else None
                # Use the verified group for cross-session continuations, while
                # preserving separate titles for a split multi-goal request.
                tickets = {v.upper() for k in row["refs"] for v in TICKET.findall(entries[k]["request"])}
                label = ("ticket",next(iter(tickets))) if len(tickets)==1 else ("title",row["title"])
                key = (group,label) if group else tuple(row["refs"])
                if key in combined:
                    combined[key]["refs"].extend(row["refs"])
                else:
                    combined[key] = dict(row,refs=row["refs"].copy())
            result["tasks"] = list(combined.values())
            result["lessons"].sort(key=lambda r:max(entries[k]["time"] for k in r["refs"]),reverse=True)
            for pos,lesson in enumerate(result["lessons"]):
                if lesson["verdict"]=="可参考":
                    related = {self.groups[k] for k in lesson["refs"]}
                    stamp = max(entries[k]["time"] for k in lesson["refs"])
                    if any(latest[g]>stamp for g in related):
                        result["lessons"][pos] = dict(lesson,verdict="待验证")
            status["projects"][p] = dict(total=len(entries),pending=len(self.pending[p]),
                failure=d["failures"].get(p),**result)
        return status

    def background(self):
        while not self.closed.wait(2 if self.doc and not self.doc.get("paused") else 10):
            with self.h.lock:
                if self.owner is None or not self.h.scope or self.error or (self.doc and self.doc["paused"]):
                    continue
                try:
                    if (not self.h.running and not self.h.discovering and
                            (not self.h.scanned or time.monotonic()-self.h.last>=60)):
                        self.h.request({"action":"poll"})
                    if self.doc:
                        self.tick()
                except Exception:
                    self.error = "自动整理已暂停，请检查本机记录和授权。"

    def tick(self):
        d = self.doc
        if (not d or self.job or d["paused"] or self.error or not self.ready() or
                self.manual and self.manual.state.get("running")):
            return
        self.sync()
        now = time.time()
        if now<d["next"]:
            return
        today = time.strftime("%Y-%m-%d")
        if d["day"]!=today:
            d.update(day=today,used=0)
        if d["daily"] and d["used"]>=d["daily"]:
            return
        order = sorted(self.index)
        if d["cursor"] in order:
            i = order.index(d["cursor"])+1
            order = order[i:]+order[:i]
        for project in order:
            keys = self.pending[project][:d["size"]]
            if not keys or d["failures"].get(project,{}).get("retry",0)>now:
                continue
            refs = [self.index[project][k]["ref"] for k in keys]
            rows = ai.batch(self.h.snapshot(),project,refs)["rows"]
            keys.sort(key=lambda k:(self.index[project][k]["time"],self.index[project][k]["ref"]))
            d.update(cursor=project,runs=d["runs"]+1,used=d["used"]+1,next=now+INTERVAL)
            self.save()
            self.job = project
            self.serial += 1
            threading.Thread(target=self.worker,args=(self.serial,project,keys,rows),daemon=True).start()
            break

    def worker(self,serial,project,keys,rows):
        def register(process):
            with self.h.lock:
                if serial!=self.serial or self.closed.is_set():
                    return False
                self.process = process
                return True
        try:
            result = ai.validate(ai.invoke(rows, register),rows)
            for items in result.values():
                for item in items:
                    item["refs"] = [keys[n-1] for n in item["refs"]]
            error = ""
        except Problem as exc:
            error = str(exc)
        except Exception:
            error = "调用失败或返回引用不完整。"
        with self.h.lock:
            if serial!=self.serial or not self.doc:
                return
            self.process = self.job = None
            failures = self.doc["failures"]
            if error:
                count = failures.get(project,{}).get("count",0)+1
                failures[project] = dict(count=count,error=error,retry=time.time()+min(3600,60*2**min(count,6)))
            else:
                failures.pop(project,None)
                record = self.doc["results"][project]
                for kind in result:
                    record[kind].extend(result[kind])
                self.plan()
                self.revision = -1
            try:
                self.save()
            except Problem:
                pass
