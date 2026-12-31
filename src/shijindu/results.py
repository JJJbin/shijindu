"""Local, turn-scoped test observations. No transcripts, raw prompts or logs on disk."""
import json
import re
import time

from . import lessons
from .db import meta, put_meta
from .model import fingerprint, now

WINDOW = 6*3600
RUN = re.compile(r"^(?:(?:python(?:3(?:\.\d+)?)?)(?: -B)? -m )?(pytest|unittest)\b|^(cargo test|node --test|go test)\b")
BAD = re.compile(r"(?i)skipp?ed|xfailed|xpassed|deselected|expected failures|unexpected successes|cancelled|timed out|truncated|interrupted|no tests|collect.only|[1-9]\d* (?:ignored|filtered out)")
ESCAPE = re.compile(r"\x1b\[[0-9;]*m")


def unpack(value):
    if isinstance(value,list) and len(value)==1 and isinstance(value[0],dict):
        value=value[0].get("text")
    if isinstance(value,str):
        try:
            value=json.loads(value)
        except ValueError:
            match=re.fullmatch(r"(?:Chunk ID: [^\n]*\n)?Wall time: [^\n]*\nProcess exited with code (\d+)\n(?:Original token count: \d+\n)?Output:\n(.*)",value,re.S)
            if not match:
                match=re.fullmatch(r"Exit code: (\d+)\nWall time: [^\n]+\nOutput:\n(.*)",value,re.S)
            return (int(match[1]),match[2]) if match else (None,"")
    if not isinstance(value,dict):
        return None,""
    code=value.get("exit_code",value.get("metadata",{}).get("exit_code"))
    output=value.get("output",value.get("stdout",""))
    if value.get("truncated") or value.get("timed_out") or type(code)!=int or not isinstance(output,str):
        return None,""
    return code,output


def parse(event):
    if event.get("tool_name")!="Bash":
        return None
    cmd=event["tool_input"]["command"].strip()
    test_command=RUN.match(cmd)
    if not test_command or re.search(r"[;&|<>$\x60\n\r\\]|--collect-only|--list|--dry-run|--help|--version|--no-run|--working-directory|--chdir",cmd):
        return None
    response=event.get("tool_response")
    code,text=unpack(response)
    summary_only=code is None and isinstance(response,str)
    if summary_only:
        # Some Codex builds provide only stdout. Never infer an exit code.
        if response.lstrip().startswith(("{","[","Exit code:","Wall time:","Chunk ID:")):
            return None
        text=response
    if (code is None and not summary_only) or not text or BAD.search(re.sub(r"(?m)^# skipped 0$","",text)):
        return None
    text=ESCAPE.sub("",text).strip()
    name=test_command[1] or test_command[2]
    if name=="pytest":
        ok=re.search(r"(?m)^=*\s*[1-9]\d* passed(?:, \d+ warnings?)? in [^\n=]+?=*\s*\Z",text)
        fail=re.search(r"(?m)^=*\s*[1-9]\d* failed\b[^\n]*\Z",text)
        cases=re.findall(r"(?m)^(\S+::\S+) +(PASSED|FAILED)(?: +\[\s*\d+%\])? *$",text)
    elif name=="unittest":
        ok=re.search(r"Ran [1-9]\d* tests? in [\d.]+s\s+OK\Z",text)
        fail=re.search(r"Ran [1-9]\d* tests? in [\d.]+s\s+FAILED \(failures=[1-9]\d*\)\Z",text)
        cases=re.findall(r"(?m)^(test\S* [^\n]+?) \.\.\. (ok|FAIL) *$",text)
    elif name=="cargo test":
        ok=re.search(r"test result: ok\. [1-9]\d* passed; 0 failed;",text)
        fail=re.search(r"test result: FAILED\. \d+ passed; [1-9]\d* failed;",text)
        cases=re.findall(r"(?m)^test (\S+) \.\.\. (ok|FAILED) *$",text)
    elif name=="go test":
        ok=re.search(r"(?m)^ok\s+\S+\s+[\d.]+s\s*\Z",text)
        fail=re.search(r"(?m)^FAIL\s*\Z",text)
        cases=re.findall(r"(?m)^--- (PASS|FAIL): (\S+) \(",text)
        cases=[(b,a) for a,b in cases]
    else:
        ok=re.search(r"(?m)^# pass [1-9]\d*$",text) and re.search(r"(?m)^# fail 0$",text)
        fail=re.search(r"(?m)^# fail [1-9]\d*$",text)
        cases=re.findall(r"(?m)^(ok|not ok) \d+ - (.+)$",text)
        cases=[(b,a) for a,b in cases]
    if (code==0 or summary_only) and ok and not fail and not any(s in ("FAIL","FAILED","not ok") for _,s in cases) and not re.search(r"(?i)\b(?:failed|errors?)\b(?![=:]0)",re.sub(r"\b0 (?:failed|errors?)","",text)):
        status="pass"
    elif (code in (1,101) or summary_only) and fail and not ok:
        status="fail"
    else:
        return None
    if summary_only:
        return name,"summary_"+status,[]
    labels=[label for label,state in cases if (state in ("ok","PASS","PASSED"))==(status=="pass")]
    return name,status,labels[:1000]


def compact(value):
    return re.sub(r"[\W_]+","",value.casefold())


def turn(event,owner):
    keys=[event.get(k) for k in ("session_id","turn_id")]
    if all(isinstance(k,str) and 0<len(k)<=200 for k in keys):
        return fingerprint([owner,event["cwd"],*keys])


def authorized(cx,owner):
    return (lessons.enabled(cx,owner) and meta(cx,"lesson-events",{}).get(owner)==
            fingerprint(meta(cx,"folders",{})[owner]["path"]) and
            meta(cx,"lesson-cycle",{}).get(owner)==meta(cx,"lesson-events",{}).get(owner))


def begin(lib,owner,event,linked):
    key=turn(event,owner)
    prompt=" ".join(event.get("prompt","").split())
    if not key or not prompt:
        return
    with lib.connect(write=True) as cx:
        if not authorized(cx,owner):
            return
        runs=recent(cx,owner)
        if key in runs:
            return
        blocked=re.search(r"只读|不要写入|不记录|不要记录|read.only|do not (?:record|write)",prompt,re.I)
        if blocked or event.get("permission_mode")=="plan":
            return
        candidates={}
        for r in linked:
            if all(lessons.safe_candidate(r[k]) for k in ("topic","context","rule")):
                candidates[r["id"]]=bool(r["rule"] in prompt and r["context"] in prompt)
        runs[key]=dict(at=time.time(),started=now(),task=fingerprint(prompt)[:24],links=candidates,tests={})
        put_meta(cx,"test-turns:"+owner,dict(sorted(runs.items(),key=lambda p:p[1]["at"])[-64:]))


def recent(cx,owner):
    return {k:r for k,r in meta(cx,"test-turns:"+owner,{}).items() if 0<=time.time()-r["at"]<WINDOW}


def eligible(cx,owner,data):
    pool=lessons.history_candidates(cx,owner,data)
    result={k:v for k,v in pool.items() if not v["blocked"]}
    for row in lessons.review(cx,owner,pool=pool):
        k=row.get("candidate") or fingerprint([owner,row["topic"],row["context"],row["rule"]])[:20]
        if row["state"] in ("反例停用","已停用","新反例待复核","来源已失效"):
            result.pop(k,None)
        elif not row.get("candidate") and row["state"] in ("候选","可参考","版本冲突待复核") and k not in pool:
            result[k]=row
    return result


def handle(lib,owner,data,event):
    key=turn(event,owner)
    action=event.get("hook_event_name")
    if not key or action not in ("PostToolUse","Stop","Interrupt"):
        return
    with lib.connect(write=True) as cx:
        if not authorized(cx,owner):
            return
        runs=recent(cx,owner)
        job=runs.get(key)
        if not job or job.get("closed"):
            return
        if action=="PostToolUse":
            call=event.get("tool_use_id")
            if not isinstance(call,str) or not call:
                return
            cid=fingerprint(call)
            if cid in job["tests"]:
                return
            command = event.get("tool_input",{}).get("command","")
            if (event.get("tool_name")=="Bash" and isinstance(command,str) and
                    re.fullmatch(r"git commit(?: -[am]+)? [^;&|<>$`\\\r\n]+",command.strip())):
                code,output=unpack(event.get("tool_response"))
                if code==0 and re.match(r"^\[[^\]\n]+ [0-9a-f]{7,64}\]",output):
                    job["commit"]=True
                    put_meta(cx,"test-turns:"+owner,runs)
                return
            parsed=parse(event)
            if not parsed:
                if RUN.match(event.get("tool_input",{}).get("command","").strip()):
                    job["uncertain"]=True
                    put_meta(cx,"test-turns:"+owner,runs)
                return
            name,status,labels=parsed
            if len(job["tests"])>=100:
                runs[key]=dict(at=time.time(),closed=True)
                put_meta(cx,"test-turns:"+owner,runs)
                return
            if status.startswith("summary_"):
                job["uncertain"]=True
            eligible_rows={k:r for k,r in eligible(cx,owner,data).items() if k in job["links"]}
            matches={}
            for label in labels:
                normalized=compact(label)
                found=[]
                for k,r in eligible_rows.items():
                    topic=compact(r["topic"])
                    if (re.search(r"(?i)(?:^|[^a-z0-9])sj_"+k+r"(?![a-z0-9])",label)
                            or (len(topic)>=2 and topic in normalized and
                                (job["links"][k] or all(len(compact(r[v]))>=2 and compact(r[v]) in normalized
                                                       for v in ("rule","context"))))):
                        found.append(k)
                if len(found)==1:
                    matches.setdefault(found[0],fingerprint([name,normalized])[:24])
            job["tests"][cid]=dict(name=name,status=status,matches=matches)
        else:
            if action=="Stop" and (job["tests"] or job.get("commit")) and not event.get("stop_hook_active") and event.get("permission_mode")!="plan":
                if job["tests"]:
                    finish(cx,owner,data,job)
                # Keep only aggregate signals linked to this exact project, session and turn.
                session=fingerprint([event["cwd"],event["session_id"]])
                link=fingerprint([session,event["turn_id"]])
                checks=meta(cx,"turn-checks:"+owner,[])
                statuses=[t["status"] for t in job["tests"].values()]
                entry=dict(link=link,at=time.time(),commit=bool(job.get("commit")),
                           passed=statuses.count("pass"),failed=statuses.count("fail"),
                           uncertain=bool(job.get("uncertain") or any(s.startswith("summary_") for s in statuses)))
                put_meta(cx,"turn-checks:"+owner,[entry]+[x for x in checks if x["link"]!=link][:199])
            runs[key]=dict(at=time.time(),closed=True)
        put_meta(cx,"test-turns:"+owner,runs)


def finish(cx,owner,data,job):
    valid=eligible(cx,owner,data)
    history=meta(cx,"lessons:"+owner,[])
    applied=set()
    tests=list(job["tests"].values())
    for test in sorted(tests,key=lambda t:t["status"]!="fail"):
        for k,case in test["matches"].items():
            if k in applied or k not in valid:
                continue
            r=valid[k]
            previous=next((x for x in history if x["topic"]==r["topic"] and x["context"]==r["context"]),None)
            if previous and previous["rule"]!=r["rule"]:
                continue
            if previous and previous.get("automatic") and previous["task"]=="自动复验 "+job["task"] and previous["proof"]==case and previous["event"]==test["status"]:
                continue
            if previous and previous["at"]>=job["started"] and previous["event"]==test["status"]:
                continue
            if test["status"]=="pass" and (job.get("uncertain") or any(t["status"]=="fail" for t in tests)):
                continue
            entry=dict(topic=r["topic"],rule=r["rule"],context=r["context"],at=now(),
                       task="自动复验 "+job["task"],proof=case,event=test["status"],automatic=True,
                       evidence=test["name"]+" · "+case)
            if "id" in r:
                entry["candidate"]=k
            history.insert(0,entry)
            applied.add(k)
    if applied:
        put_meta(cx,"lessons:"+owner,history[:300])
    put_meta(cx,"last-tests:"+owner,dict(at=now(),passed=sum(t["status"]=="pass" for t in tests),
        failed=sum(t["status"]=="fail" for t in tests),updated=len(applied),
        summary_pass=sum(t["status"]=="summary_pass" for t in tests),
        summary_fail=sum(t["status"]=="summary_fail" for t in tests)))


def annotate(entry, evidence):
    item=dict(entry)
    check=evidence.get(item.pop("check",None))
    if not check or not 0<=time.time()-check["at"]<30*86400:
        return item
    if item.get("originalStatus") or item.get("reason","").startswith("一条回复涉及多项"):
        return item
    labels=[]
    if check["commit"]:
        labels.append("本轮 Git 提交成功，不代表已推送")
    if check["passed"]:
        labels.append(f'本轮 {check["passed"]} 次测试命令通过')
    if check["failed"]:
        labels.append(f'本轮 {check["failed"]} 次测试命令失败')
    if check["uncertain"]:
        labels.append("有测试结果无法核实")
    if item["status"] not in ("已取消","已暂停","用户确认","受阻","需返工"):
        if check["failed"] or check["uncertain"]:
            item["status"]="待核实"
        elif check["passed"] and item["status"] in ("报告完成","报告验证通过"):
            item["status"]="本轮测试通过"
    item["reason"]=" · ".join(filter(None,[item.get("reason",""),*labels]))
    return item
