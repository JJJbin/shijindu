"""Local folder grants. Never discover folders, inspect Git or follow a link."""
from datetime import datetime,date,time,timedelta,timezone
from collections import defaultdict
import json
import os
import re
import stat
import hashlib
from pathlib import Path, PurePosixPath
from .catalog import folders
from .db import meta, put_meta, unpack
from .model import Problem, field, fingerprint, json_text, local_day, now

STATUS = {
    "archived": "已归档",
    "planned": "待安排", "active": "进行中", "candidate": "候选待验证",
    "review": "待核对", "blocked": "推进受阻", "paused": "已暂停", "decision": "等我决定",
    "acceptance": "等我验收", "acceptance_external": "待独立验收", "external": "等他人",
    "data": "等数据", "closed": "原卡已关闭", "verified": "已有核验", "released": "已发布",
    "failed": "原记录有失败", "asset": "入口资料", "activity": "仅有活动",
    "unknown": "状态需核实", "conflict": "来源有冲突",
}

WAITING = {"decision", "acceptance", "acceptance_external", "external", "data", "blocked", "review", "failed", "conflict", "unknown", "candidate"}

SOURCE_STATES = {
    "pending": "尚未读取", "unavailable": "未接入", "excluded": "已排除", "paused": "已暂停读取",
    "docs": "仅部分记录", "partial": "仅部分记录", "ready": "在办索引已读取",
    "empty": "无可用记录", "failed": "读取失败", "activity": "仅有活动",
}

RAW = {
    "planned": "planned", "active": "active", "review": "review", "blocked": "blocked",
    "waiting_user": "external", "waiting_external": "external", "waiting_data": "data",
    "waiting_acceptance": "acceptance_external", "development_pending": "external",
    "paused": "paused", "done": "closed", "cancelled": "closed",
}

PRIVATE_WORD = re.compile(r"credential|password|secret|凭据|口令|密钥|access[_-]?token", re.I)

ID = re.compile(r"[A-Za-z0-9][\w.-]{0,150}\Z", re.ASCII)

def path_parts(value):
    if not isinstance(value, str):
        raise ValueError("需要源目录内的相对路径")
    path = PurePosixPath(value)
    if (not value or path.is_absolute() or "\\" in value
            or any(part in (".", "..") or part.startswith(".") for part in value.split("/"))
            or str(path) != value or any(part.casefold() in {"node_modules", "vendor"} for part in path.parts)):
        raise ValueError("目录或引用超出已登记的读取范围")
    if os.name=="nt" and any(os.path.isreserved(p) or ":" in p for p in path.parts):
        raise ValueError("保留路径")
    return path.parts

def open_directory(root, parts):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(root, flags)
    try:
        for part in parts:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise

def archive_years(root, folder):
    # List year names only. Probe exact known IDs, never list archived cards.
    if os.name=="nt":
        from .winfiles import local
        archive=local(Path(root).joinpath(*path_parts(folder + "/archive")))
        years=sorted(n for n in os.listdir(archive) if re.fullmatch(r"[0-9]{4}",n))
        if len(years)>100:
            raise ValueError("归档年份超出范围")
        return years
    fd = open_directory(root, path_parts(folder + "/archive"))
    try:
        years = sorted(name for name in os.listdir(fd) if re.fullmatch(r"[0-9]{4}", name))
        if len(years) > 100:
            raise ValueError("归档年份超出范围")
        return years
    finally:
        os.close(fd)

def read_at(root, relative, limit=2_000_000, binary=False, excerpt=False, tail=False):
    """Open a named regular file beneath root without following symlinks."""
    parts = path_parts(relative)
    fd = None if os.name=='nt' else open_directory(root, parts[:-1])
    try:
        if fd is None:
            from .winfiles import open_safe
            handle=open_safe(root,parts)
        else:
            handle = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(handle, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or (not excerpt and info.st_size > limit):
                raise ValueError("来源不是范围内的普通小文件")
            data = stream.read(limit if excerpt else limit + 1)
            if tail and info.st_size > limit:
                # Some trackers put Closeout after a long execution history.
                start = max(limit, info.st_size - limit)
                stream.seek(start)
                if start > limit:
                    data += b"\n[...omitted...]\n"
                data += stream.read(limit)
            elif len(data) > limit:
                raise ValueError("来源超过可读取大小")
        decoded = data if binary else data.decode("utf-8", errors="ignore" if excerpt else "strict")
        return decoded, hashlib.sha256(data).hexdigest()
    finally:
        if fd is not None:
            os.close(fd)

def source_rows(value):
    """Read a tasks list containing JSON rows or plain mappings."""
    lines = value.splitlines()
    if not lines or lines[0].strip() not in {"tasks:", "tasks: []"}:
        raise ValueError("未识别在办索引格式")
    if lines[0].strip() == "tasks: []":
        if any(line.strip() and not line.lstrip().startswith("#") for line in lines[1:]):
            raise ValueError("空索引含有未识别条目")
        return []
    blocks = re.split(r"(?m)^  - ", value)
    if blocks[0].splitlines()[0].strip() != "tasks:" or any(
            line.strip() and not line.lstrip().startswith("#") for line in blocks[0].splitlines()[1:]):
        raise ValueError("索引中有未识别条目")
    output = []
    for block in blocks[1:]:
        raw = block.splitlines()
        if raw[0].startswith("{"):
            record = json.loads(raw[0])
        else:
            fields = re.findall(r"(?m)^(?:    )?([a-z_]+):[ \t]+(.*)$", block)
            record = {name: val.strip() for name, val in fields if name not in {"id", "path", "task_file", "status"}}
            for name in {"id", "path", "task_file", "status"}:
                choices = [val.strip().strip("\"'") for f, val in fields if f == name]
                if len(choices) > 1:
                    raise ValueError("索引条目的关键字段重复")
                if choices:
                    record[name] = choices[0]
        if not isinstance(record, dict) or not isinstance(record.get("id"), str) or not ID.fullmatch(record["id"]):
            raise ValueError("索引含无效的原任务编号")
        output.append(record)
    if len(output) > 500 or len({row["id"] for row in output}) != len(output):
        raise ValueError("索引过大或含重复的原任务编号")
    return output

def card_fields(raw):
    # Structured headers describe the current card, before any embedded history.
    header = re.match(r"<!-- [\w.-]+\s*\n(.*?)\n-->\s*", raw, re.S)
    if header and header[1].lstrip().startswith("{"):
        obj = json.loads(header[1])
        if not isinstance(obj, dict):
            raise ValueError("无效的任务摘要")
        if "status" in obj or "id" in obj:
            if any(not isinstance(obj[k], str) for k in ("id", "status") if k in obj):
                raise ValueError("无效的任务字段")
            return obj
    decision = re.search(r"(?m)^## (\d{4}-\d{2}-\d{2}) 当前处置[ \t]*\r?\n(?:[ \t]*\r?\n)*状态为 `([a-z_]+)`。", raw[:5000])
    if decision and not re.search(r"(?m)^## ", raw[:decision.start()]):
        return {"last_updated":decision[1], "status":decision[2]}
    fields = {}
    for match in re.finditer(r"(?m)^\|\s*(id|title|status|current_step|next_action|last_updated|owner|blocked_by)\s*\|\s*([^\n|]{0,1200})\|", raw[:5000]):
        fields.setdefault(match[1], match[2].strip().strip("`"))
    return fields

def safe_summary(value, maximum=700):
    if not isinstance(value, str) or PRIVATE_WORD.search(value):
        return ""
    value = re.sub(r"(?i)https?://\S+", "[链接见原卡]", value)
    value = re.sub(r"(?<!\w)/(?:Users|home|private|tmp|var|opt|etc)/[^\s`]+", "[本机路径]", value)
    value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", value)
    value = value.strip()
    return value[:maximum].rstrip() + ("…" if len(value) > maximum else "")

def source_day(value):
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10]).isoformat()
        except ValueError:
            pass
    return ""

def blank_ref(project, ident, title, **fields):
    return {
        "id": f"{project}/{ident}", "key": ident, "project": project, "title": title, "type": "task",
        "status": "unknown", "raw": "", "summary": "", "next": "", "owner": "",
        "wait": "", "follow": "", "due": "", "occurred": "", "aliases": "", "url": "",
        "links": [], "evidence": [], "proposal": "", "impact": "", "parent": "",
        "version": "", "branch": "", "commit": "", "path": "", "checkout": "", **fields,
    }

def semantic(ref):
    return [ref.get(name) for name in ("title", "type", "raw", "status", "summary", "next", "owner", "wait",
                                       "proposal", "impact", "links", "follow", "due", "source_follow")]

def feed_value(event, ref, occurred, discovered):

    detail = (ref["conflict"] if event in {"missing", "conflict"} else
              "来源已恢复，可查看最新原卡。" if event == "recovered" else ref["summary"])
    return {"id": ref["id"], "title": ref["title"], "kind": event,
            "status": ref["status"], "detail": detail, "occurred": occurred, "discovered": discovered}

def dated_closeout(raw, key):
    """Read the current summary and a single dated decision, never historical fields."""
    sections = re.split(r"(?m)^##[ \t]+([^\r\n]+)\r?$", raw)
    headings = [h.strip() for h in sections[1::2]]
    decisions = [h for h in headings if re.fullmatch(r"\d{4}-\d{2}-\d{2}\s+结项", h)]
    if not decisions:
        return None
    if (len(decisions) != 1 or "Closeout" in headings or len(headings) < 2
            or headings[0] not in ("Summary", "摘要") or headings[1] != decisions[0]
            or sections[0].partition("\n")[0].strip() != "# " + key):
        raise ValueError("归档身份或结项记录不符")
    day = date.fromisoformat(decisions[0][:10]).isoformat()
    summary, decision = sections[2], sections[4]
    fields = {"last_updated": day, "id": key}
    for name, names in (("status","status|状态"), ("title","title|标题"), ("id","id|编号")):
        values = re.findall(r"(?m)^\|[ \t]*(?:"+names+r")[ \t]*\|([^|\r\n]*)\|", summary)
        if len(values)>1:
            raise ValueError("归档摘要字段重复")
        if values:
            fields[name] = values[0].strip().strip("`")
    states = re.findall(r"(?m)^-[ \t]+final_state(?:[ \t]*/[ \t]*current_step)?[ \t]*[:：](.*)$", decision)
    reasons = re.findall(r"(?m)^-[ \t]+archive_reason[ \t]*[:：](.*)$", decision)
    if (fields["id"] != key or fields.get("status") not in ("done","cancelled")
            or len(states)!=1 or len(reasons)!=1
            or re.split(r"[。；;]",states[0],maxsplit=1)[0].strip().strip("`") != fields["status"]):
        raise ValueError("归档结论不符")
    fields["closeout"] = {"reason": reasons[0].strip()}
    return fields


def tracker(record):
    base = record.get("index_base")
    return "/".join((*path_parts(base), "work_tracker")) if base else "work_tracker"


class Projects:
    zone = None

    def locations(self, owner):
        return [folders()[owner]["path"]]

    def permitted(self, owner, location):
        path = Path(location)
        if str(path.resolve(strict=True)) != location or not path.is_dir():
            raise Problem("目录已移动，请重新选择。")
        return path

    def project_for(self, cwd, records=None):
        path = Path(cwd).resolve()
        records = folders() if records is None else records
        matches = [(len(v["path"]),k) for k,v in records.items() if path.is_relative_to(v["path"])]
        return max(matches)[1] if matches else ""

    def enabled(self, cx):
        return {k for k,v in meta(cx,"folders",{}).items() if v["enabled"] and not v.get("relink")}

    def preview(self):
        return {"root":"仅下列目录的 Codex 可以调用本机 MCP。取消勾选即可停用。",
                "proof":fingerprint(folders()),"projects":[self.describe(k,v) for k,v in folders().items()]}

    def describe(self,k,v):
        return dict(id=k,label=v["label"],paths=[v["path"]],relink=v.get("relink",False),index=v["index"],available="unavailable" if v.get("relink") else "pending",aliases=v.get("aliases",""),
                    custom_aliases=v.get("aliases",""), enabled=v["enabled"],
                    scope="项目简报及标准在办索引" if v["index"] else "仅项目简报，不读取文件",
                    allowed=[tracker(v)+"/active_tasks.yml",tracker(v)+"/tasks/<编号>.md",
                             tracker(v)+"/archive/年份/<编号>.md"] if v["index"] else ["无文件读取"])

    def authorize(self,lib,token,body):
        def save(cx):
            records=meta(cx,"folders",{})
            if body.get("proof") != fingerprint(records):
                raise Problem("项目已变化，请重新打开。")
            enabled=set(body["enabled"])
            if enabled-records.keys():
                raise Problem("项目未登记。")
            for key,v in records.items():
                if key in enabled and v.get("relink"):
                    raise Problem("恢复的项目须重新选择本机目录。")
                v["enabled"] = key in enabled
            put_meta(cx,"folders",records)
            put_meta(cx,"scope",{"enabled":sorted(enabled)})
            return {"message":"项目权限已保存"}
        return lib.request(token,body,save)

    def settings(self,lib,token,body):
        def save(cx):
            records=meta(cx,"folders",{})
            ident=field(body,"project",80,True)
            if ident not in records:
                raise Problem("项目未登记。")
            records[ident].update(label=field(body,"label",80,True),aliases=field(body,"aliases",500))
            put_meta(cx,"folders",records)
            return {"message":"已保存"}
        return lib.request(token,body,save)

    def project_status(self, cx, key, record, enabled):
        cov = unpack(cx.execute("SELECT data FROM coverage WHERE project=?", (key,)).fetchone()) or {}
        if record.get("relink"):
            cov = {}
        state = cov.get("state", "pending") if enabled else "paused"
        label = "待重新关联" if record.get("relink") else "仅简报" if state == "docs" else SOURCE_STATES[state]
        return {**cov, **self.describe(key, record), "state":state, "state_label":label}

    def dashboard(self,cx):
        visible=self.enabled(cx)
        projects=[self.project_status(cx,k,v,k in visible) for k,v in meta(cx,"folders",{}).items()]
        refs=[json.loads(data) for k,data in cx.execute("SELECT project,data FROM refs") if k in visible]
        notes=[r for key in visible for r in meta(cx,"progress:"+key,[])]
        return dict(projects=projects,refs=refs,showGuide=meta(cx,"showGuide",not projects),scope_saved=True,
                    reports=sorted(notes,key=lambda v:v["at"],reverse=True))

    def refresh(self,lib,token,body):
        def save(cx):
            result={}
            for k in self.enabled(cx):
                known=[json.loads(row[0]) for row in cx.execute("SELECT data FROM refs WHERE project=?",(k,))]
                result[k]=self.apply_scan(cx,k,*self.scan_project(k,known),now())
                result[k]["status"]=result[k]["state"]
            return dict(projects=result,message="已刷新本机项目")
        return lib.request(token,body,save)

    def scan_project(self,k,known=()):
        record=folders()[k]
        refs,issues={},[]
        try:
            root=self.permitted(k,record["path"])
            if not record["index"]:
                return {},[],[],"docs"
            folder=tracker(record)
            rows=source_rows(read_at(root,folder+"/active_tasks.yml")[0])
            active={r["id"] for r in rows}
            for row in rows:
                key=row["id"]
                if PRIVATE_WORD.search(key):
                    continue
                try:
                    pointer=row.get("task_file") or row.get("path") or f"tasks/{key}.md"
                    if not isinstance(pointer,str):
                        raise ValueError()
                    path=folder+"/"+pointer if pointer.startswith("tasks/") else pointer
                    if not path.startswith(folder+"/tasks/") or path_parts(path)[-1] != key+".md":
                        raise ValueError()
                    raw,digest=read_at(root,path,limit=32768,excerpt=True)
                    fields=card_fields(raw)
                    status=safe_summary(row.get("status"),60)
                    bad=fields.get("id",key)!=key or fields.get("status",status)!=status
                    ref=blank_ref(k,key,safe_summary(row.get("title")) or safe_summary(fields.get("title")) or key,
                        raw=status,status=RAW.get(status,"unknown"),summary=safe_summary(row.get("current_step")) or
                        safe_summary(fields.get("current_step")) or "已读取原卡",next=safe_summary(row.get("next_action"))
                        or safe_summary(fields.get("next_action")),occurred=source_day(row.get("last_updated")),
                        conflict="索引和原卡不一致" if bad else "",path=path,checkout=str(root),version=digest[:12],
                        evidence=[dict(path=path,label="原卡摘要",version=digest[:12])])
                    refs[ref["id"]]=ref
                except (OSError,TypeError,ValueError):
                    issues.append(key+" 无法核对")
            for prior in known:
                key=prior["key"]
                if prior.get("snapshot") or key in active or not ID.fullmatch(key):
                    continue
                matches=[]
                try:
                    for year in archive_years(root,folder):
                        path=f"{folder}/archive/{year}/{key}.md"
                        try:
                            matches.append(self.archive_ref(k,root,str(root),prior,path,{}))
                        except FileNotFoundError:
                            continue
                    if len(matches)==1:
                        refs[prior["id"]]=matches[0]
                except (OSError,ValueError,TypeError):
                    issues.append(key+" 归档待核对")
        except (OSError,ValueError,Problem,TypeError):
            return {},["项目目录或标准任务索引未能读取。"],[],"failed"
        return refs,issues,[],"partial" if issues else "ready"

    def evidence(self,lib,body):
        with lib.read() as cx:
            ref=unpack(cx.execute("SELECT data FROM refs WHERE id=?",(body.get("ref"),)).fetchone())
            if not ref or ref["project"] not in self.enabled(cx) or ref.get("stale"):
                raise Problem("当前原卡不可用。")
            folder=meta(cx,"folders")[ref["project"]]
            if not folder["index"]:
                raise Problem("未授权读取。")
            root=self.permitted(ref["project"],folder["path"])
            parts=path_parts(ref["path"])
            if not ref["path"].startswith((tracker(folder)+"/tasks/", tracker(folder)+"/archive/")) or parts[-1]!=ref["key"]+".md":
                raise Problem("不支持的原卡路径。")
            raw,digest=read_at(root,ref["path"],limit=32768,excerpt=True,tail=ref["type"]=="archive")
            if digest[:12]!=ref["version"]:
                raise Problem("原卡已变化，请刷新。")
            fields=(dated_closeout(raw,ref["key"]) if ref["type"]=="archive" else None) or card_fields(raw)
            values=[safe_summary(fields.get(key)) for key in ("title","status","current_step","next_action")]
            return dict(title=ref["title"],path=ref["path"],version=ref["version"],
                        excerpt="\n".join(filter(None,values)) or ref["summary"])

    @staticmethod
    def alternative(ref):
        return {name: ref.get(name, "") for name in
                ("title", "status", "summary", "next", "occurred", "checkout", "branch", "version", "path", "raw")}

    @staticmethod
    def archive_ref(project, root, location, prior, path, stamp):
        key = prior["key"]
        raw, digest = read_at(root, path, limit=32_768, excerpt=True, tail=True)
        fields = dated_closeout(raw, key) or card_fields(raw)
        if fields.get("status") not in ("done", "cancelled"):
            raise ValueError("归档状态无效")
        if "closeout" in fields:
            closeout = fields["closeout"]
            if fields.get("id") != key or not isinstance(closeout, dict):
                raise ValueError("归档身份或结项记录不符")
            reason = safe_summary(closeout.get("reason"))
        else:
            heading = raw.partition("\n")[0].removeprefix("# ").strip()
            identity = fields.get("id", heading)
            if "id" not in fields and heading == prior["title"] and not ID.fullmatch(heading):
                identity = key
            sections = re.split(r"(?m)^## Closeout[ \t]*\r?$", raw)
            if identity != key or len(sections) != 2:
                raise ValueError("归档身份或结项记录不符")
            section = re.split(r"(?m)^## ", sections[1], maxsplit=1)[0]
            rows = re.findall(r"(?m)^\| *(final_state|archive_reason) *\| *([^|\n]+)\|", section)
            final = dict(rows)
            if len(rows) != 2 or final.get("final_state", "").strip().strip("`") != fields["status"]:
                raise ValueError("归档结论不符")
            reason = safe_summary(final.get("archive_reason"))
        if not reason:
            raise ValueError("归档结论不完整")
        return blank_ref(project, key, safe_summary(fields.get("title")) or prior["title"],
                         type="archive", links=prior["links"], parent=prior["parent"], status="archived", raw=fields["status"],
                         summary=reason, next="已归档，详情见原卡。", path=path, checkout=location,
                         occurred=source_day(fields.get("last_updated")), version=digest[:12],
                         evidence=[{"path": path, "version": digest[:12], "label": "原卡摘要"}], **stamp)

    def progress(self, lib, token, body, lesson=None):
        """Local project reports are supplemental. Never overwrite an indexed task."""
        cwd = field(body, "cwd", 1024, True)
        if set(body) != {"cwd", "task", "summary", "next", "evidence"} or not Path(cwd).is_absolute():
            raise Problem("请从项目的真实目录记录简报。")
        project = self.project_for(cwd)
        if not Path(cwd).is_dir() or not project:
            raise Problem("此目录未获准接收简报。")
        note = {"project": project}
        for name, limit in (("task", 100), ("summary", 320), ("next", 180), ("evidence", 180)):
            value = field(body, name, limit, True)
            if (safe_summary(value, limit) != value or re.search(
                    r"(?i)@|[\r\n]|bearer |api[_-]?key|密[码钥]|(?:^|\s)/|[?&]\w+=|\b[A-Za-z0-9_-]{40,}\b", value)):
                raise Problem("请只写脱敏的短句和相对证据位置。")
            note[name] = value

        def save(cx):
            if project not in self.enabled(cx):
                raise Problem("项目未启用，未记录简报。", 403)
            history = meta(cx, "progress:" + project, [])
            old = next((v for v in history if v["task"] == note["task"]), None)
            changed = not old or any(old[k] != v for k, v in note.items())
            if changed:
                old = dict(note, at=now())
                put_meta(cx, "progress:" + project, [old] + history[:99])
            result={"project": project, "at": old["at"], "changed": changed}
            if lesson:
                from .lessons import outcome
                result["lesson"]=outcome(cx,project,lib.path.parent,lesson,old)
            return result
        return lib.request(token, dict(body,lesson=lesson) if lesson else body, save)

    def apply_scan(self, cx, project, scanned, issues, skipped, status, instant):
        old_coverage = unpack(cx.execute("SELECT data FROM coverage WHERE project=?", (project,)).fetchone()) or {}
        previous = {row[0]: json.loads(row[1]) for row in cx.execute(
            "SELECT id,data FROM refs WHERE project=?", (project,))}
        totals = {"available": 0, "preserved": 0}
        missing = []
        new_refs = {}
        for ident, ref in scanned.items():
            old = previous.get(ident)
            # A migrated summary is valid only while the card and its index data still match.
            if old and old.get("import_match") and not ref.get("conflict") and old["import_match"] == fingerprint(ref):
                ref = dict(old)
            if ref.get("conflict") or old and old["occurred"] and ref["occurred"] and ref["occurred"] < old["occurred"]:
                reason = ref.get("conflict") or "新的检出快照日期早于上次记录。"
                candidate = self.alternative(ref)
                base = old if old and old.get("status") != "conflict" else dict(ref, status="conflict", raw="")
                ref = dict(base, stale=True, checked=instant, conflict=reason, candidate=candidate,
                           alternates=ref.get("alternates", []))
                kind = "conflict"
                totals["preserved"] += bool(old and old.get("status") != "conflict")
                missing.append(f"{ref['key']}：{reason}")
            else:
                ref.update(stale=False, checked=instant, read_at=instant, conflict="", candidate=None)
                if old is None:
                    kind = "found"
                elif old.get("stale"):
                    kind = "recovered"
                else:
                    kind = "changed" if semantic(old) != semantic(ref) else ""
                totals["available"] += 1
            if kind == "conflict" and old and old.get("stale") and old.get("candidate") == ref.get("candidate"):
                kind = ""
            self.save_ref(cx, ref, kind, instant)
            new_refs[ident] = ref
        for ident in previous.keys() - scanned.keys():
            old = previous[ident]
            if old.get("snapshot"):
                # Imported historical sources have no live reader. Never present them as current.
                new_refs[ident] = old
                continue
            ref = dict(old, stale=True, checked=instant, conflict="本轮未读到原记录。保留上次读取值。")
            self.save_ref(cx, ref, "" if old.get("stale") else "missing", instant)
            new_refs[ident] = ref
            totals["preserved"] += 1
            missing.append(f"{ref['key']} 本轮未读到")
        if missing and status not in {"failed", "paused"}:
            status = "partial"
        available_tasks = [row for row in new_refs.values() if row["type"] == "task" and not row["stale"]]
        coverage = dict(state=status, checked=instant, last_success=instant if status in {"ready", "docs", "empty", "activity"}
                        else old_coverage.get("last_success", ""),
                        issues=list(dict.fromkeys(issues + missing)), excluded=skipped,
                        active=sum(row["status"] == "active" for row in available_tasks),
                        waiting=sum(row["status"] in WAITING for row in available_tasks),
                        indexed=len(available_tasks), **totals)
        cx.execute("INSERT INTO coverage VALUES(?,?) ON CONFLICT(project) DO UPDATE SET data=excluded.data",
                   (project, json_text(coverage)))
        return coverage

    def save_ref(self, cx, ref, event, instant):
        cx.execute("INSERT INTO refs VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
                   (ref["id"], ref["project"], json_text(ref)))
        if event:
            happened = ref["occurred"]
            if event in {"missing", "conflict", "recovered"} or not happened:
                occurred = instant
            else:
                occurred = datetime.combine(date.fromisoformat(happened), time.min).replace(
                    tzinfo=self.zone).astimezone(timezone.utc).isoformat(timespec="microseconds")
            cx.execute("INSERT INTO ref_events(ref,kind,occurred,discovered,data) VALUES(?,?,?,?,?)",
                       (ref["id"], event, occurred, instant, json_text(ref)))

    def feed(self, cx, since):
        enabled = self.enabled(cx)
        values = {}
        for _, event, occurred, discovered, data in cx.execute(
                "SELECT ref,kind,occurred,discovered,data FROM ref_events WHERE discovered>? ORDER BY seq", (since,)):
            ref = json.loads(data)
            if ref["project"] not in enabled or ref["status"] in {"asset", "activity"}:
                continue
            if event == "found" and ref["occurred"] and local_day(self.zone, since).isoformat() > ref["occurred"]:
                # Discover old catalog cards without turning the first refresh into a historical feed.
                before = cx.execute("SELECT 1 FROM ref_events WHERE ref=? AND discovered<?", (ref["id"], discovered)).fetchone()
                first_read = cx.execute("SELECT MIN(discovered) FROM ref_events").fetchone()[0]
                if not before and first_read == discovered:
                    continue
            values[ref["id"]] = feed_value(event, ref, occurred, discovered)
        return list(values.values())

    def review_events(self, cx, start, end):
        enabled = self.enabled(cx)
        result = {"changes": [], "gaps": [], "decisions": [], "followups": []}
        snapshots = {}
        changes = defaultdict(dict)
        final_day = min(local_day(self.zone, end) - timedelta(days=1), local_day(self.zone))
        for event, occurred, discovered, data in cx.execute(
                "SELECT kind,occurred,discovered,data FROM ref_events WHERE occurred<? ORDER BY occurred,seq", (end,)):
            ref = json.loads(data)
            if ref["project"] not in enabled or ref["status"] in {"asset", "activity"}:
                continue
            snapshots[ref["id"]] = ref
            if occurred >= start:
                slot = "gaps" if event in {"missing", "conflict"} else ref["status"]
                changes[ref["id"]][slot] = feed_value(event, ref, occurred, discovered)
        for ident, entries in changes.items():
            result["changes"].extend(v for k, v in entries.items() if k != "gaps")
            if "gaps" in entries:
                result["gaps"].append(entries["gaps"])
        for ref in snapshots.values():
            if ref.get("stale"):
                continue
            mini = {"id": ref["id"], "title": ref["title"], "state": ref["status"], "next": ref["next"]}
            if ref["status"] in {"decision", "acceptance"}:
                result["decisions"].append(mini)
            if ref["follow"] and ref["follow"] <= final_day.isoformat():
                result["followups"].append(mini)
        return result
