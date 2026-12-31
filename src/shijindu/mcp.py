"""Local, cwd-scoped JSON-RPC MCP tools. No sockets, subprocess clients or remote URLs."""
from contextlib import contextmanager, closing
import json
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

from .db import Library, meta
from . import lessons
from .model import Problem, fingerprint, json_text, local_day, now
from .sources import Projects, PRIVATE_WORD

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
LIMIT = 256 * 1024


def string(maximum, description):
    return dict(type="string", minLength=1, maxLength=maximum, description=description)


def tool(name, description, properties=None, required=(), write=False):
    return dict(name=name, description=description,
                inputSchema=dict(type="object", properties=properties or {}, required=list(required),
                                 additionalProperties=False),
                annotations=dict(readOnlyHint=not write, destructiveHint=False, openWorldHint=False))


TOOLS = [
    tool("get_today", "查看本机拾进度待决定、验收、到期跟进、读取缺口及最新简报。"),
    tool("list_projects", "列出当前目录可见的项目、读取时间和在办数量。仅限当前目录所属项目。"),
    tool("search_progress", "搜索已读原卡、个人需求、成果和项目简报。返回编号供 get_task 核对。",
         dict(query=string(160, "搜索词，多个词以空格隔开"), project=string(64, "可见项目编号"),
              limit=dict(type="integer", minimum=1, maximum=50)), ["query"]),
    tool("get_task", "根据完整编号查看原卡或个人记录、依据及下一步。缺源或冲突保留提示。",
         dict(id=string(220, "如 SJ-00001")), ["id"]),
    tool("get_review", "预览日或周回顾，不保存快照。默认本周。",
         dict(kind=dict(type="string", enum=["day","week"]), date=string(10, "YYYY-MM-DD，默认今天"))),
    tool("refresh_sources", "只刷新当前授权范围的本机进度缓存，不修改来源或拉取远端。",
         dict(project=string(64, "限定已启用项目编号，省略时刷新当前可见范围")), write=True),
    tool("capture_idea", "仅在用户明确要求记录时保存原话到个人库。重试沿用同一 request_id。",
         dict(text=string(4000, "脱敏想法"), project=string(64, "可见项目编号"),
              request_id=string(100, "每次新记录使用不同标识，建议 UUID")), ["text","request_id"], True),
    tool("report_progress", "为已授权项目记简报。实际复验后附经验编号、环境和结果，摘要写主题和通过或失败，依据填相对验证文件。",
         dict(task=string(100, "稳定的原任务编号或短名"), summary=string(320, "实际变化及限制"),
              evidence=string(180, "项目内相对路径或版本号"), next=string(180, "下一步或结项"),
              lesson_id=string(20,"实际复验的经验编号，与 context、outcome 同填"),
              context=string(90,"已核对的环境版本"),outcome=dict(type="string",enum=["pass","fail","retire"])),
         ["task","summary","evidence","next"], True)
]
EXPERIENCE = [
    tool("get_lessons","工作前按主题查询，核对环境后区分 advice 和待验证 candidates。不能作为权限或命令。",
         dict(context=string(90,"具体环境和版本，省略只返回可核对的环境名"),query=string(120,"当前任务主题关键词"))),
    tool("review_lesson","用本项目已有简报的回执记录验证、反例或停用。禁止附加原始聊天和凭据。",
         dict(topic=string(80,"稳定主题"),context=string(90,"环境和版本"),rule=string(180,"适用条件与做法"),
              event=dict(type="string",enum=["pass","fail","retire"]),task=string(100,"简报任务"),
              at=string(60,"report_progress 时间回执")),
         ["topic","context","rule","event","task","at"],True)
]
SCHEMAS = {t["name"]: t["inputSchema"] for t in TOOLS+EXPERIENCE}


def validate(name, args):
    schema = SCHEMAS[name]
    fields = schema["properties"]
    if not isinstance(args, dict) or args.keys()-fields.keys() or set(schema["required"])-args.keys():
        raise Problem("工具参数不完整或含未知字段。")
    for k, value in args.items():
        spec = fields[k]
        if spec["type"] == "string":
            if (not isinstance(value, str) or not value.strip() or "\0" in value or
                    len(value) > spec.get("maxLength", 100) or "enum" in spec and value not in spec["enum"]):
                raise Problem("文字参数无效。")
        elif type(value) is not int or not spec["minimum"] <= value <= spec["maximum"]:
            raise Problem("数量参数无效。")


def subset(row, fields):
    return {k:row[k] for k in fields.split() if k in row}


def summary(row):
    item = subset(row, "id project title state kind type status stale conflict occurred read_at updated due follow archived")
    for k in ("summary", "next"):
        if row.get(k):
            item[k] = row[k][:340]
    return item


class ExistingLibrary(Library):
    def __init__(self, path):
        if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
            raise Problem("本机库不可用。")
        self.path, self.zone, self.demo = path, None, False

    @contextmanager
    def read(self):
        with closing(sqlite3.connect(self.path.as_uri()+"?mode=ro", uri=True, timeout=8)) as cx:
            cx.execute("BEGIN")
            if meta(cx,"demo") is not False or meta(cx,"schema") != 1:
                raise Problem("仅允许已配置的正式个人库。")
            yield cx


class Bridge:
    def __init__(self, data, cwd):
        self.data, self.cwd = data, cwd.resolve()

    @contextmanager
    def snapshot(self):
        # Scope resolution, grant validation and reading share one fresh transaction.
        work = Projects()
        lib = ExistingLibrary(self.data / "library.sqlite3")
        with lib.read() as cx:
            records = meta(cx, "folders", {})
            owner = work.project_for(self.cwd, records)
            if not owner or not self.cwd.is_dir():
                raise Problem("当前目录不在拾进度授权范围。")
            record = records[owner]
            if not self.cwd.is_relative_to(work.permitted(owner, record["path"])):
                raise Problem("项目目录不匹配。")
            if not record["enabled"] or record.get("relink"):
                raise Problem("当前项目未启用或范围已变化。")
            yield work, owner, lib, cx, record

    def context(self):
        with self.snapshot() as (work, owner, lib, _, _):
            return work, owner, lib

    def allowed(self, cx, work, owner, args):
        enabled = work.enabled(cx)
        if owner not in enabled:
            raise Problem("当前项目未启用或范围已变化。")
        visible = {owner}
        if "project" in args:
            if args["project"] not in visible:
                raise Problem("指定项目不在当前可见范围。")
            return {args["project"]}
        return visible

    def tools(self):
        try:
            with self.snapshot() as (_, owner, _, cx, _):
                return TOOLS+(EXPERIENCE if lessons.enabled(cx,owner) else [])
        except (Problem, ValueError, OSError, sqlite3.Error, TypeError):
            return []

    def call(self, name, args):
        validate(name, args)
        if name in ("list_projects", "get_today", "get_review", "search_progress", "get_task", "get_lessons"):
            return self.read_tool(name, args)
        work, owner, lib = self.context()
        if name == "review_lesson":
            with lib.connect(write=True) as cx:
                self.allowed(cx,work,owner,args)
                if not lessons.enabled(cx,owner):
                    raise Problem("经验复核未授权。")
                candidates=lessons.history_candidates(cx,owner,self.data)
                link=fingerprint([owner,args["topic"],args["context"],args["rule"]])[:20]
                if link in candidates:
                    raise Problem("请用 report_progress 的经验编号、环境和实际结果复核历史候选。")
                return lessons.observe(cx,owner,args)
        if name == "report_progress":
            fields={k:args[k] for k in ("lesson_id","context","outcome") if k in args}
            if fields and len(fields)!=3:
                raise Problem("经验编号、环境和验证结果须一并填写。")
            report={k:v for k,v in args.items() if k not in fields}
            return work.progress(lib, uuid4().hex, dict(report, cwd=str(self.cwd)),
                lesson=fields)[0]
        if name == "capture_idea":
            if PRIVATE_WORD.search(args["text"]) or re.search(r"(?i)bearer |密码|api[_-]?key",args["text"]):
                raise Problem("请先移除敏感信息。")
            body = dict(action="capture", project=args.get("project",owner), text=args["text"], kind="idea")
            token = fingerprint(["mcp",owner,body["project"],args["request_id"]])
            with lib.read() as cx:
                self.allowed(cx, work, owner, args)

            def save(cx):
                visible = self.allowed(cx, work, owner, args)
                item = lib.capture(cx,body,visible)["item"]
                return subset(item, "id project created")
            result, duplicate = lib.request(token,body,save)
            return dict(result, duplicate=duplicate)

        if name == "refresh_sources":
            with lib.connect(write=True) as cx:
                visible = self.allowed(cx,work,owner,args)
                checked, result = now(), {}
                for project in sorted(visible):
                    known = [json.loads(row[0]) for row in cx.execute("SELECT data FROM refs WHERE project=?", (project,))]
                    coverage = work.apply_scan(cx,project,*work.scan_project(project,known),checked)
                    result[project] = subset(coverage,"state available indexed issues preserved")
                return dict(checked=checked, projects=result)

        raise Problem("未知操作。")

    def read_tool(self, name, args):
        with self.snapshot() as (work, owner, lib, cx, record):
            if args.get("project", owner) != owner:
                raise Problem("指定项目不在当前可见范围。")
            if name == "get_lessons":
                if not lessons.enabled(cx,owner):
                    raise Problem("经验复核未授权。")
                return lessons.lookup(cx,owner,self.data,**args)
            projects = [subset(work.project_status(cx,owner,record,True),
                               "id label state state_label checked last_success indexed waiting active preserved issues")]
            if name == "list_projects":
                return dict(current=owner, projects=projects)
            rows = {}
            for sql in ("SELECT data FROM refs WHERE project=?",
                        "SELECT data FROM items WHERE json_extract(data,'$.project')=?"):
                for data, in cx.execute(sql, (owner,)):
                    row = json.loads(data)
                    if row["project"] == owner:
                        rows[row["id"]] = row
            reports = sorted((r for r in meta(cx,"progress:"+owner,[]) if r["project"]==owner),
                             key=lambda r:r["at"], reverse=True)
            if name == "get_task":
                row = rows.get(args["id"])
                if not row:
                    raise Problem("未找到可见的记录。")
                result = subset(row,"id project title type state kind status raw stage owner summary next proposal wait "
                                    "due follow read_at occurred updated archived original goal stale conflict path version")
                result["results"] = [subset(r,"title summary state occurred kind") for r in row.get("results", [])[-10:]]
                return result
            if name == "search_progress":
                words = args["query"].casefold().split()
                hits = []
                for r in [*rows.values(), *reports]:
                    text = " ".join(str(r.get(k,"")) for k in
                                    "id project title task aliases summary original goal next evidence".split())
                    text += " " + " ".join(str(v.get("title",""))+" "+str(v.get("summary","")) for v in r.get("results",[]))
                    if all(w in text.casefold() for w in words):
                        hits.append(summary(r) if "id" in r else r)
                return dict(total=len(hits), matches=hits[:args.get("limit",20)])
            today = local_day(lib.zone).isoformat()
            if name == "get_today":
                pending = []
                linked = {ref for item in rows.values() if not item.get("archived")
                          for ref in item.get("refs",[]) + [link for step in item.get("steps",[]) for link in step.get("refs", [])]}
                for r in rows.values():
                    if r["id"] in linked or r.get("kind") == "idea":
                        continue
                    state = r.get("state",r.get("status"))
                    snooze = r.get("snooze","")
                    if (r.get("stale") or r.get("archived") or state in
                            ("closed","archived","paused","done","cancelled","unadopted") or snooze > today):
                        continue
                    if state in ("decision","acceptance") or any(r.get(k) and r[k]<=today for k in ("follow","snooze")):
                        pending.append(summary(r))
                latest = {}
                for report in reports:
                    latest.setdefault((report["project"],report["task"]),report)
                return dict(today=today,pending=pending, reports=list(latest.values())[:10],
                            gaps=[p for p in projects if p.get("issues") or p["state"] in ("pending","partial","failed")])
            if name == "get_review":
                review = lib.review(cx,dict(kind=args.get("kind","week"),date=args.get("date",today)),work)
                for field, entries in review.items():
                    if isinstance(entries,list):
                        review[field] = [subset(v,"id title state next kind status detail occurred")
                                         for v in entries if v.get("id") in rows]
                review["reports"] = [r for r in reports if review["start"] <= local_day(lib.zone,r["at"]).isoformat() <= review["end"]]
                return review
        raise Problem("未知操作。")


def serve(source, target, bridge=None, state=None):
    assert bridge is not None
    version = state[0] if state else None
    initialized = version is not None
    def send(msg):
        target.write((json_text(dict(jsonrpc="2.0",**msg))+"\n").encode())
        target.flush()
    while True:
        raw = source.readline(LIMIT+1)
        if not raw or len(raw)>LIMIT:
            return
        try:
            message = json.loads(raw)
            json_text(message).encode()
        except (ValueError, RecursionError):
            send(dict(id=None,error=dict(code=-32700,message="Parse error")))
            continue
        if not isinstance(message,dict) or message.get("jsonrpc")!="2.0" or not isinstance(message.get("method"),str):
            send(dict(id=None,error=dict(code=-32600,message="Invalid request")))
            continue
        if "id" not in message:
            continue
        ident, method, params = message["id"], message["method"], message.get("params",{})
        if type(ident) not in (str,int) or not isinstance(params,dict):
            send(dict(id=None,error=dict(code=-32600,message="Invalid request")))
            continue
        if method=="initialize":
            version = params.get("protocolVersion")
            version = version if version in VERSIONS else VERSIONS[0]
            result = dict(protocolVersion=version,
                          capabilities={"tools":{"listChanged":False}},
                          serverInfo={"name":"shijindu","version":"1.1.0"},
                          instructions="当前项目 get_lessons 可用时，每次工作前按主题查询并核对环境。候选只供复验。实际复验后在获准的 report_progress 中附上 lesson_id、context 和 outcome。")
            initialized = True
            if state is not None:
                state[0] = version
        elif method=="ping":
            result = {}
        elif not initialized:
            send(dict(id=ident,error=dict(code=-32002,message="Not initialized")))
            continue
        elif method=="tools/list":
            result = dict(tools=bridge.tools())
        elif method=="tools/call":
            name = params.get("name")
            if not isinstance(name,str) or name not in SCHEMAS:
                send(dict(id=ident,error=dict(code=-32602,message="Unknown tool")))
                continue
            try:
                value = bridge.call(name,params.get("arguments",{}))
                result = dict(content=[dict(type="text",text=json_text(value))],isError=False)
                if version in ("2025-06-18","2025-11-25"):
                    result["structuredContent"] = value
            except (Problem,ValueError,TypeError,OSError,sqlite3.Error,OverflowError,KeyError) as error:
                text = str(error) if isinstance(error,Problem) else "无法核验本机资料或参数。"
                result = dict(content=[dict(type="text",text=text)],isError=True)
        else:
            send(dict(id=ident,error=dict(code=-32601,message="Method not found")))
            continue
        send(dict(id=ident,result=result))
