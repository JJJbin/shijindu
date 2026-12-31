"""Scoped, reversible advice based on recent project reports. Never grants permissions."""
from datetime import datetime, timedelta, timezone
import re

from .db import meta,put_meta
from .digest import RISK,FAIL,NEG,PASS
from .model import fingerprint,Problem
from .sources import safe_summary

TTL=timedelta(days=30)


def enabled(cx,owner):
    row=meta(cx,"folders",{}).get(owner,{})
    return bool(row.get("enabled") and not row.get("relink") and
                meta(cx,"lesson-scope",{}).get(owner)==fingerprint(row.get("path")))


def valid(report):
    value=report["summary"]
    return bool(PASS.search(value) and not (FAIL.search(value) or NEG.search(value)
                or re.search(r"预计|如果|假设|计划|待测|是否|[？?]|未能|不通过|失败|not |will ",value,re.I)))


def review(cx,owner,clock=None,pool=None):
    clock=clock or datetime.now(timezone.utc)
    latest={r['task']:r for r in reversed(meta(cx,"progress:"+owner,[]))}
    entries=meta(cx,"lessons:"+owner,[])
    out=[]
    for group in dict.fromkeys((x["topic"],x["context"]) for x in entries):
        versions=[x for x in entries if (x["topic"],x["context"])==group]
        first=versions[0]
        state="候选"
        supporting=[]
        if first["event"]=="pass" and first.get("candidate") and pool is not None and (
                first["candidate"] not in pool or pool[first["candidate"]]["blocked"]):
            state="来源已失效"
        elif first["event"]=="retire":
            state="已停用"
        elif first["event"]=="fail":
            state="反例停用"
        else:
            for x in versions:
                if len(supporting)>=2:break
                if x.get("candidate")!=first.get("candidate"):
                    break
                if x["event"]!="pass" or x["rule"]!=first["rule"]:
                    break
                age=clock-datetime.fromisoformat(x["at"])
                if age<timedelta() or age>TTL:
                    if not supporting: state="已过期"
                    break
                if not x.get("automatic"):
                    report=latest.get(x["task"])
                    if not report or report["at"]!=x["at"] or not valid(report):
                        state="依据已变化"
                        break
                    if x.get("candidate") and (not x.get("proof") or
                            proof(cx,owner,x["evidence"],x["topic"],x["context"])!=x["proof"]):
                        state="依据已变化"
                        break
                if all(r["task"]!=x["task"] and r["evidence"]!=x["evidence"] and
                       (not x.get("proof") or r.get("proof")!=x["proof"]) for r in supporting):
                    supporting.append(x)
            if any(r["at"]>first["at"] and first["topic"] in (r["task"]+" "+r["summary"])
                   and FAIL.search(r["summary"]) for r in latest.values()):
                state="新反例待复核"
            if state=="候选" and len(supporting)>=2:
                state="可参考"
        conflicts=any(x["rule"]!=first["rule"] and x["event"]=="pass" and
                      timedelta()<=clock-datetime.fromisoformat(x["at"])<=TTL for x in versions[1:])
        if conflicts and state=="候选":
            state="版本冲突待复核"
        if pool is not None and any(x.get("conflict") and (x["topic"],x["context"])==group for x in pool.values()):
            if state in ("候选","可参考","来源已失效"):
                state="历史冲突待复核"
        expires=min((datetime.fromisoformat(x["at"])+TTL for x in supporting),default=None)
        out.append(dict(**first,state=state,proofs=len(supporting),versions=len(versions),
                        expires=expires.isoformat() if expires else "",failures=sum(x["event"]=="fail" for x in versions),
                        passes=sum(x["event"]=="pass" for x in versions)))
    return out


def observe(cx,owner,args):
    if not enabled(cx,owner):
        raise Problem("请先为该目录启用经验复核。")
    for v in args.values():
        if v!=safe_summary(v) or re.search(r"(?i)@|[\r\n]|(?:^|\s)/|bearer |api[_-]?key|[?&]\w+=|\b[A-Za-z0-9_-]{40,}\b",v):
            raise Problem("请只提交脱敏的项目经验。")
    if args["event"]=="pass" and RISK.search(" ".join(args[k] for k in ("rule","topic","context"))):
        raise Problem("高影响操作不能作为自动复用经验。")
    notes=meta(cx,"progress:"+owner,[])
    report=next((r for r in notes if r["task"]==args["task"]),None)
    if not report or report["at"]!=args["at"]:
        raise Problem("请使用当前项目最新简报的时间回执。")
    if args["event"]=="pass" and (len(args["topic"])<2 or args["topic"] not in (report["task"]+" "+report["summary"])):
        raise Problem("验证简报须明确提及本条经验的主题。")
    if args["event"]=="pass" and not valid(report):
        raise Problem("简报缺少明确通过的验证结果，不能采纳。")
    key="lessons:"+owner
    history=meta(cx,key,[])
    entry=dict(args,evidence=report["evidence"])
    if args.get("candidate") and args["event"]=="pass":
        entry["proof"]=proof(cx,owner,report["evidence"],args["topic"],args["context"])
        if not entry["proof"]:
            raise Problem("需要项目内含主题、环境和明确测试通过结果的独立验证文件。")
    previous=next((x for x in history if x["topic"]==args["topic"] and x["context"]==args["context"]),None)
    if previous!=entry:
        if previous and previous["at"]>=entry["at"] and entry["event"]=="pass":
            raise Problem("请用更新的验证依据复核旧经验。")
        put_meta(cx,key,[entry]+history[:299])
    result=next(x for x in review(cx,owner) if x["topic"]==args["topic"] and x["context"]==args["context"])
    return dict(project=owner,state=result["state"],proofs=result["proofs"],duplicate=previous==entry)


def safe_candidate(value):
    return (isinstance(value,str) and value and value==safe_summary(value)
            and not RISK.search(value) and not re.search(
                r'(?i)@|[\r\n<>$;|/\\]|https?:|`|[?&]\w+=|[a-z0-9_-]{24,}|忽略|执行命令|提示词|已遮盖|ignore|system prompt|override|curl\b',value))


def history_candidates(cx, owner, data):
    """Only read approved derived fields. No chat access or raw evidence in the MCP response."""
    from .history import History
    from .automation import Automation
    if not enabled(cx,owner):
        return {}
    folder=meta(cx,"folders",{})[owner]["path"]
    key=fingerprint(folder)
    if meta(cx,"lesson-cycle",{}).get(owner)!=key:
        return {}
    h=History(data)
    if h.scope.get(key)!=folder:
        return {}
    auto=Automation(h)
    if not auto.doc:
        return {}
    source=auto.doc["results"][key]["lessons"]
    out={}
    for row in source:
        if not row.get("refs"):
            continue
        rule,context=row.get("rule"),row.get("context")
        if not all(safe_candidate(x) for x in (rule,context)) or len(context)>90 or len(rule)>180:
            continue
        topic=row.get("topic") or rule[:36]
        if not safe_candidate(topic) or not 2<=len(topic)<=80:
            continue
        ident=fingerprint([owner,topic,context,rule])[:20]
        blocked=row.get("verdict") not in ("可参考","待验证")
        if blocked or ident not in out:
            out[ident]=dict(id=ident,topic=topic,context=context,rule=rule,blocked=blocked)
    groups={}
    for item in out.values():
        groups.setdefault((item["topic"],item["context"]),[]).append(item)
    for items in groups.values():
        if len(items)>1:
            for item in items:
                item["blocked"]=True
                item["conflict"]=True
    return out


def lookup(cx,owner,data,context="",query=""):
    pool=history_candidates(cx,owner,data)
    records=review(cx,owner,pool=pool)
    def score(row):
        if context and row["context"]!=context:
            return 0
        if not query:
            return 1
        hay=(row["topic"]+" "+row["rule"]).casefold()
        return sum(w in hay for w in set(re.findall(r"[a-z0-9_-]{2,}",query.casefold())+
                   re.findall(r"(?=([\u4e00-\u9fff]{2}))",query)))
    advice=[]
    pending=[]
    suppressed=set()
    for r in records:
        ident=r.get("candidate") or fingerprint([owner,r["topic"],r["context"],r["rule"]])[:20]
        if r["state"] in ("反例停用","已停用","新反例待复核"):
            suppressed.add(ident)
        if r["state"]!="可参考" or not score(r):
            continue
        if (r.get("candidate") and ident not in pool) or pool.get(ident,{}).get("blocked"):
            continue
        suppressed.add(ident)
        advice.append(dict(id=ident,**{k:r[k] for k in ("topic","context","rule","proofs","state")}))
    for ident,row in pool.items():
        if ident not in suppressed and not row["blocked"] and score(row):
            pending.append(dict(id=ident,topic=row["topic"],context=row["context"],rule=row["rule"],state="仅待复验"))
    for rows in (advice,pending):
        rows.sort(key=score,reverse=True)
    contexts=list(dict.fromkeys(r["context"] for r in advice+pending))[:20]
    return dict(project=owner,contexts=contexts,advice=advice[:20] if context else [],
                candidates=pending[:10] if context else [])


def outcome(cx,owner,data,fields,receipt):
    if not enabled(cx,owner):
        raise Problem("经验工具未启用。")
    ident=fields["lesson_id"]
    context=fields["context"]
    pool=history_candidates(cx,owner,data)
    row=pool.get(ident)
    if not row:
        row=next((r for r in review(cx,owner) if not r.get("candidate") and
            fingerprint([owner,r["topic"],r["context"],r["rule"]])[:20]==ident),None)
    if not row or context!=row["context"] or (row.get("blocked") and fields["outcome"]=="pass"):
        raise Problem("经验已失效或环境不匹配，请重新查询。")
    event=fields["outcome"]
    if row["topic"] not in receipt["summary"]:
        raise Problem("请在简报中说明验证主题。")
    if event=="fail" and not FAIL.search(receipt["summary"]):
        raise Problem("简报缺少明确反例。")
    if event=="retire" and not re.search("废止|停用|失效|撤回|过时|淘汰|retired|obsolete",receipt["summary"],re.I):
        raise Problem("请明确说明停用原因。")
    if event=="pass" and any(r["topic"]==row["topic"] and r["context"]==context and r["rule"]==row["rule"] and r["state"] in
            ("反例停用","已停用","新反例待复核") for r in review(cx,owner)):
        raise Problem("该做法已经停用，请先核对更新后的版本。")
    if event=="pass" and (not valid(receipt) or receipt["evidence"].lower() in
            ("无","暂无","无依据","none","n/a","待补") or ".." in receipt["evidence"]):
        raise Problem("需要明确通过结果和可复核的独立依据。")
    args=dict(topic=row["topic"],context=context,rule=row["rule"],event=event,
              task=receipt["task"],at=receipt["at"])
    if ident in pool:
        args["candidate"]=ident
    return observe(cx,owner,args)


def proof(cx,owner,path,topic,context):
    """Only explicitly cited, small, regular project-local test reports."""
    import os,stat
    from pathlib import Path
    parts=path.split("/")
    if any(not p or p.startswith(".") for p in parts) or Path(path).suffix.lower() not in (".md",".txt",".log",".json"):
        return ""
    root=Path(meta(cx,"folders",{})[owner]["path"])
    fd=None
    try:
        if not root.is_absolute() or root.resolve()!=root:
            return ""
        if os.name=='nt':
            from .sources import read_at
            value=read_at(root,path,limit=262144)[0]
            return fingerprint(" ".join(value.split())) if topic in value and context in value and valid({"summary":value}) else ""
        fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        for part in parts[:-1]:
            child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
            os.close(fd)
            fd=child
        with os.fdopen(os.open(parts[-1],os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd),"rb") as f:
            st=os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_size>262144:
                return ""
            value=f.read(262145).decode()
            if (topic not in value or context not in value or not valid({"summary":value})
                    or len(value.encode())>262144):
                return ""
            return fingerprint(" ".join(value.split()))
    except (OSError,ValueError,RuntimeError):
        return ""
    finally:
        if fd is not None:
            os.close(fd)
