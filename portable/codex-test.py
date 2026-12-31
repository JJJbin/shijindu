"""Call the installed app through the configuration that the WebKit test just created."""
import json, os, subprocess, shutil, signal, tomllib
from pathlib import Path
from clean_build import build_lock

build_lock()
signal.alarm(80)
data=Path('.local/distribution')
home=Path((data/'window-home').read_text().strip()).resolve()
cfg=home/'.codex/config.toml'
entry=tomllib.loads(cfg.read_text())["mcp_servers"]["shijindu"]
project=home/'示例项目'
project.mkdir(exist_ok=True)
env=dict(HOME=str(home),CODEX_HOME=str(cfg.parent),PATH='/usr/bin:/bin',TMPDIR=os.environ['TMPDIR'],
         HTTPS_PROXY='http://127.0.0.1:1',HTTP_PROXY='http://127.0.0.1:1')
assert Path(entry['command']).is_relative_to(Path((data/'installation').read_text().strip()).resolve())
proc=subprocess.Popen([shutil.which("codex"),"app-server","--listen","stdio://"],env=env,cwd=home,
                     stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
def call(method,**params):
    m=dict(method=method,params=params)
    if method!="initialized":m["id"]=1
    print(json.dumps(m),file=proc.stdin,flush=True)
    if method=="initialized":return
    for line in proc.stdout:
        msg=json.loads(line)
        if msg.get("id")==1:
            if "error" in msg:raise RuntimeError(str(msg["error"])[:150])
            return msg["result"]
    raise RuntimeError('Codex terminated')
try:
    call('initialize',clientInfo=dict(name="standalone_check",title="test",version="1.0"),capabilities=dict(experimentalApi=True))
    call('initialized')
    skills=call("skills/list",cwds=[str(project)],forceReload=True)["data"]
    assert any(s["name"]=="shijindu-progress" for item in skills for s in item["skills"])
    assert any(s["name"]=="shijindu-lessons" for item in skills for s in item["skills"])
    print("PASS Codex discovered both Skills")
    import sys
    sys.path.insert(0,str(Path(entry["command"]).parents[1]/"Resources/code"))
    from shijindu.history import History
    from shijindu.automation import Automation
    from shijindu.model import fingerprint
    h=History(home/"Library/Application Support/Shijindu",cfg.parent)
    key=fingerprint(str(project))
    h.catalog={key:dict(path=str(project))}
    h.select([key])
    queue=Automation(h)
    queue.doc=dict(format=1,scope=queue.scope(),size=6,paused=True,results={key:dict(tasks=[],
        lessons=[dict(topic="字段验证",rule="按名称核对字段",context="组件 v1",refs=["test"],verdict="待验证")])})
    queue.save()
    hooks=call("hooks/list",cwds=[str(project)])["data"]
    found=[r for group in hooks for r in group["hooks"] if r["eventName"]=="userPromptSubmit" and "lesson-before" in str(r)]
    assert len(found)==1
    events=[r["eventName"] for group in hooks for r in group["hooks"] if "lesson-result" in str(r)]
    assert sorted(events)==["interrupt","postToolUse","stop"],events
    print("PASS Codex discovered all four lifecycle hooks")
    print("PASS Codex located preflight hook",found[0]["trustStatus"])
    for name in ("shijindu-progress","shijindu-lessons"):
        src=Path("src/skills")/name/"SKILL.md"
        target=home/".codex/skills"/name/"SKILL.md"
        assert target.read_bytes()==src.read_bytes()
        assert list(target.parent.iterdir())==[target]
    def preflight(cwd):
        event=dict(hook_event_name="UserPromptSubmit",cwd=str(cwd),prompt="完成字段验证")
        hook=subprocess.run([entry["command"],"lesson-before"],cwd=cwd,env=env,
            input=json.dumps(event),text=True,capture_output=True,check=True)
        return json.loads(hook.stdout)
    assert not preflight(home)
    hint=preflight(project)["hookSpecificOutput"]
    assert hint["hookEventName"]=="UserPromptSubmit" and "1 条参考" in hint["additionalContext"]
    assert "字段验证" not in str(hint)
    print("PASS installed skills byte match and scoped prompt hook")
    # Use output and exit status from actual isolated Python tests. No agent report.
    queue.doc["results"][key]["lessons"].append(dict(topic="尺寸检测",rule="核对宽度",context="布局 v2",
        refs=["sample"],verdict="待验证"))
    queue.save()
    for n in range(3):
        event=dict(session_id="synthetic",turn_id=str(n),cwd=str(project))
        def fire(kind,**fields):
            command="lesson-before" if kind=="UserPromptSubmit" else "lesson-result"
            got=subprocess.run([entry["command"],command],cwd=project,env=env,
                input=json.dumps(dict(event,hook_event_name=kind,**fields)),text=True,capture_output=True,check=True)
            return json.loads(got.stdout)
        assert fire("UserPromptSubmit",prompt=f"尺寸检测 {n}")["hookSpecificOutput"]
        module=f"test_size_{n}"
        (project/(module+".py")).write_text("import unittest\nclass Test(unittest.TestCase):\n    def test_尺寸检测_布局v2_核对宽度(self):\n        self.assertEqual(2,"+str(2 if n<2 else 3)+")\n")
        run=subprocess.run([sys.executable,"-B","-m","unittest","-v",module],cwd=project,env=env,
            text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        assert run.returncode==(0 if n<2 else 1)
        assert fire("PostToolUse",tool_name="Bash",tool_use_id=str(n),tool_input=dict(command="python3 -B -m unittest -v "+module),
                    tool_response=dict(exit_code=run.returncode,output=run.stdout))=={}
        assert fire("Stop",last_assistant_message="no report")=={}
        import sqlite3
        with sqlite3.connect((h.file.parent/"library.sqlite3").as_uri()+"?mode=ro",uri=True) as db:
            receipts=json.loads(db.execute("SELECT value FROM meta WHERE name LIKE 'lessons:%'").fetchone()[0])
            assert len(receipts)==n+1 and receipts[0]["automatic"]
            assert receipts[0]["event"]==("pass" if n<2 else "fail")
            assert not db.execute("SELECT 1 FROM meta WHERE name LIKE 'progress:%'").fetchone()
            from shijindu.lessons import review
            owner=db.execute("SELECT name FROM meta WHERE name LIKE 'lessons:%'").fetchone()[0].split(":")[1]
            assert review(db,owner)[0]["state"]==["候选","可参考","反例停用"][n]
    print("PASS installed hook replay with two real passes and real failure without agent reports")
    for folder in (project,home):
        ctx=call("thread/start",cwd=str(folder),ephemeral=True,approvalPolicy="never",sandbox="read-only")
        ident=ctx['thread']['id']
        servers=call("mcpServerStatus/list",threadId=ident,serverName="shijindu")["data"]
        tools=servers[0]["tools"] if servers else {}
        print("visible tools",len(tools))
        if folder==home:
            assert not tools
            continue
        assert len(tools)==10
        def invoke(name,**args):
            value=call("mcpServer/tool/call",threadId=ident,server="shijindu",tool=name,arguments=args)
            assert not value["isError"]
            return json.loads(value['content'][0]['text'])
        assert invoke("list_projects")["projects"][0]["label"]==project.name
        idea=invoke("capture_idea",text="独立安装验证",request_id="installed-test")
        assert invoke("get_task",id=idea["id"])["original"]=="独立安装验证"
        assert invoke("search_progress",query="独立安装验证")["total"]==1
        invoke("report_progress",task="单机验收",summary="完成",next="已结项",evidence="result.md")
        for n in ("A","B"):
            task="表头复核"+n
            receipt=invoke("report_progress",task=task,summary="表头校验测试通过",next="完成",evidence=n+".md")
            result=invoke("review_lesson",topic="表头校验",context="导出 v1",rule="按列名匹配",task=task,at=receipt["at"],event="pass")
        assert result["state"]=="可参考" and len(invoke("get_lessons",context="导出 v1")["advice"])==1
        candidate=invoke("get_lessons",context="组件 v1",query="字段验证")["candidates"][0]
        for n in ("甲","乙"):
            evidence="检查"+n+".md"
            (project/evidence).write_text("组件 v1 字段验证测试通过 "+n)
            result=invoke("report_progress",task="检查"+n,summary="字段验证测试通过",next="完成",
                evidence=evidence,lesson_id=candidate["id"],context="组件 v1",outcome="pass")
        assert result["lesson"]["state"]=="可参考"
        assert len(invoke("get_lessons",context="组件 v1")["advice"])==1
        invoke("report_progress",task="反例",summary="字段验证测试失败",next="修复",
            evidence="case.md",lesson_id=candidate["id"],context="组件 v1",outcome="fail")
        assert not invoke("get_lessons",context="组件 v1")["advice"]
        print("PASS historical candidate to verified advice to automatic suppression")
        assert invoke("get_today")["reports"]
        assert invoke("get_review",kind="day")["reports"]
        assert invoke("refresh_sources")["projects"]
    print('PASS Codex app-server with installed app, real button-generated config, no model turns')
finally:
    proc.terminate()
    proc.wait(timeout=8)
