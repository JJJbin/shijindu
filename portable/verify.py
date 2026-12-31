"""Exercise the installed DMG copy with two empty, independent home directories."""
import sqlite3
from contextlib import closing
import hashlib, http.client, json, os, shutil, subprocess as sp, sys, tempfile, tomllib, zipfile
from pathlib import Path
from uuid import uuid4
win=os.name=="nt"
if not win:
    from clean_build import build_lock
    build_lock()
storage="Local/Shijindu" if win else "Library/Application Support/Shijindu"
opts=["-X","utf8","-B","-m","desktop"] if win else []

app=Path(sys.argv[1]).resolve(strict=True)
exe=app/("runtime/python.exe" if win else "Contents/MacOS/ProgressHost")
prefix=["/usr/bin/arch","-x86_64"] if "--intel" in sys.argv else []

def digest():
    data=hashlib.sha256()
    for f in sorted(app.rglob("*")):
        assert not f.is_symlink()
        if f.is_file():
            assert f.suffix not in (".sqlite",".sqlite3",".toml",".db",".json",".pyc",".yml",".env")
            content=f.read_bytes()
            data.update(content)
            if not win and f.suffix==".zip":
                with zipfile.ZipFile(f) as z:
                    assert all(n.endswith('.py') for n in z.namelist())
                    content=b"".join(z.read(n) for n in z.namelist())
            for marker in [str(Path.home()).encode(),b"BEGIN PRIVATE KEY-----",b"shijindu/.local"]:
                assert marker.lower() not in content.lower(),(f,marker)
    return data.digest()

def launch(h):
    if win:
        return dict(USERPROFILE=str(h),LOCALAPPDATA=str(h/"Local"),APPDATA=str(h/"Roaming"),
                    SYSTEMROOT=os.environ["SYSTEMROOT"],PATH=os.environ["SYSTEMROOT"]+"\\System32",
                    TEMP=str(h),TMP=str(h),CODEX_HOME=str(h/".codex"))
    return dict(HOME=str(h),PATH="/no-python",CODEX_HOME=str(h/".codex"),LANG="en_US.UTF-8")

class Session:
    def __init__(self,home):
        self.p=sp.Popen([*prefix,exe,*opts,"serve"],stdin=sp.PIPE,stdout=sp.PIPE,env=launch(home),cwd=home)
        self.url,self.secret=self.p.stdout.readline().decode().strip().split()
        assert self.url.startswith("http://127.0.0.1:")
        assert self.request("/",auth=False)[0]==403
        code,_,headers=self.request("/")
        assert code==200
        self.cookie=headers["Set-Cookie"].split(";")[0]
        for path in ["/app.js","/style.css","/interactions.js"]:
            assert self.request(path)[0]==200

    def request(self,path,body=None,auth=True):
        conn=http.client.HTTPConnection(self.url[7:],timeout=10)
        headers={}
        if auth:
            if hasattr(self,"cookie"):headers["Cookie"]=self.cookie
            else:headers["Authorization"]="Bearer "+self.secret
        if body is not None:
            headers.update({"Content-Type":"application/json","Idempotency-Key":uuid4().hex,
                            "Origin":self.url,"X-Shijindu":self.csrf})
        conn.request("GET" if body is None else "POST",path,body=json.dumps(body) if body is not None else None,headers=headers)
        r=conn.getresponse()
        result=r.status,r.read(),dict(r.getheaders())
        conn.close()
        return result

    def api(self,path="/state",body=None):
        status,data,_=self.request("/api"+path,body)
        assert status==200,(status,data[:200])
        value=json.loads(data)
        if path=="/state":self.csrf=value["csrf"]
        return value

    def close(self):
        self.p.stdin.close()
        assert self.p.wait(timeout=5)==0

def run(h,*args,accepted=True):
    v=sp.run([*prefix,exe,*opts,*args],env=launch(h),cwd=h,capture_output=True,text=True)
    assert (v.returncode==0)==accepted,(v.stdout,v.stderr)
    return v.stdout.strip()

def blank(home):
    root=home/storage
    with closing(sqlite3.connect((root/"library.sqlite3").as_uri()+"?mode=ro",uri=True)) as cx:
        tables={t for t, in cx.execute("select name from sqlite_master where type='table'")}
        assert tables=={"items","events","requests","coverage","refs","ref_events","reviews","sqlite_sequence","meta"}
        for t in tables-{"meta"}:
            assert not cx.execute("select 1 from "+t).fetchone(),t
        assert dict(cx.execute("select * from meta"))=={"schema":"1","demo":"false"}
    assert set(f.name for f in root.iterdir()) <= {"instance.lock","library.sqlite3","library.sqlite3-shm","library.sqlite3-wal"}
    print("zero rows in 8 tables; only schema and demo=false in meta")
def check(home):
    home.mkdir()
    config=home/".codex/config.toml"
    server=Session(home)
    start=server.api()
    assert not any(start[k] for k in ("items","refs","reports","projects"))
    blank(home)
    assert not config.exists()
    print("empty start, browser authentication, bundled runtime OK")
    folder=home/"新项目 甲"
    folder.mkdir()
    run(home,"add",str(folder),"reports")
    project=server.api()["projects"][0]["id"]
    server.api("/records",dict(action="capture",text="第一次记录",project=project))
    server.close()
    server=Session(home)
    assert server.api()["items"][0]["original"]=="第一次记录"
    print("save, quit and relaunch OK")
    run(home,"connect")
    original=config.read_bytes()
    run(home,"connect")
    assert run(home,"status")=="on" and original==config.read_bytes()
    m=tomllib.loads(config.read_text())["mcp_servers"]["shijindu"]
    assert m["command"]==str(exe)
    def tools(cwd,actions):
        p=sp.Popen([*prefix,m["command"],*m["args"]],stdin=sp.PIPE,stdout=sp.PIPE,env=launch(home),cwd=cwd,text=True)
        def rpc(method,**params):
            print(json.dumps(dict(id=1,jsonrpc="2.0",method=method,params=params)),flush=True,file=p.stdin)
            return json.loads(p.stdout.readline())["result"]
        rpc("initialize",protocolVersion="2025-11-25")
        names=rpc("tools/list")["tools"]
        assert len(names)==(8 if actions else 0)
        for name,args in actions:
            result=rpc("tools/call",name=name,arguments=args)
            assert not result["isError"],result
        p.stdin.close()
        assert p.wait(timeout=4)==0
    tools(home,[])
    tools(folder,[("list_projects",{}),("capture_idea",dict(text="想法二",request_id="idea-a")),
                  ("report_progress",dict(task="验收",summary="已完成",next="核实",evidence="test.md")),
                  ("get_today",{}),("get_review",dict(kind="week")),("refresh_sources",{}),
                  ("get_task",dict(id="SJ-00001")),("search_progress",dict(query="记录"))])
    assert len(server.api()["items"])==2 and len(server.api()["reports"])==1
    print("one-click config, all 8 MCP calls and directory isolation OK")
    aux=home/"辅助"
    tasks=aux/"work_tracker/tasks"
    tasks.mkdir(parents=True)
    (tasks/"a.md").write_text("# a\n| status | active |\n")
    (tasks.parent/"active_tasks.yml").write_text("tasks:\n  - id: a\n    title: 调试\n    status: active\n    task_file: tasks/a.md\n")
    run(home,"add",str(aux),"index")
    server.api("/work/refresh",{})
    assert server.api()["refs"][0]["title"]=="调试"
    scope=server.api("/work/scope")
    server.api("/work/scope",dict(proof=scope["proof"],enabled=[]))
    tools(folder,[])
    assert not server.api()["refs"]
    server.close()
    print("optional index and immediate revocation OK")

def transfer_checks(root):
    home=root/"source"
    home.mkdir()
    folder=home/"项目"
    folder.mkdir()
    a=Session(home)
    assert a.api()["showGuide"]
    run(home,"guide","hide")
    assert not a.api()["showGuide"]
    run(home,"guide","show")
    run(home,"add",str(folder),"reports")
    project=a.api()["projects"][0]["id"]
    agent=folder/"AGENTS.md"
    agent.write_text("原有规则")
    def plan():
        return run(home,"preview",project).splitlines()[0]
    rev=plan()
    assert agent.read_text()=="原有规则"
    agent.write_text("改动后的规则")
    run(home,"rules",project,rev,accepted=False)
    run(home,"rules",project,plan())
    assert agent.read_text().count("shijindu-progress:v1")==1
    run(home,"rules",project,plan())
    assert agent.read_text()=="改动后的规则"
    agent.unlink()
    if win:
        (folder/"elsewhere").write_text("test")
        os.link(folder/"elsewhere",agent)
    else:
        agent.symlink_to(folder/"elsewhere")
    run(home,"preview",project,accepted=False)
    assert (folder/"elsewhere").read_text()=="test" if win else not (folder/"elsewhere").exists()
    print("guide persistence and rule preview, conflict, rollback, symlink checks OK")
    a.api("/records",dict(action="capture",kind="need",text="跨机迁移",project=project))
    files=home/storage/"files"
    files.mkdir()
    (files/"附件.txt").write_text("本机附件")
    txt=root/"阅读.txt"
    run(home,"export",str(txt))
    assert "跨机迁移" in txt.read_text()
    run(home,"export",str(txt),accepted=False)
    backup=root/"旧 Mac.sjbackup"
    run(home,"backup",str(backup))
    run(home,"backup",str(backup),accepted=False)
    a.close()
    dest=root/"destination"
    dest.mkdir()
    b=Session(dest)
    b.api()
    b.api("/records",dict(action="capture",text="目标电脑"))
    key=run(dest,"inspect",str(backup)).splitlines()[0]
    bad=root/"corrupt.sjbackup"
    bad.write_bytes(backup.read_bytes()[:100])
    run(dest,"inspect",str(bad),accepted=False)
    run(dest,"restore",str(backup),"invalid",accepted=False)
    assert b.api()["items"][0]["original"]=="目标电脑"
    run(dest,"restore",str(backup),key)
    state=b.api()
    assert state["items"][0]["original"]=="跨机迁移"
    assert state["projects"][0]["relink"] and not state["projects"][0]["enabled"]
    assert not (dest/".codex").exists()
    data=dest/storage
    assert (data/"files/附件.txt").read_text()=="本机附件"
    previous=next((data/"恢复前备份").glob("*.sjbackup"))
    new=dest/"新的位置"
    new.mkdir()
    run(dest,"add",str(new),"reports",project)
    row=b.api()["projects"][0]
    assert row["id"]==project and row["enabled"] and row["paths"]==[str(new)]
    (data/"files/附件.txt").write_text("不同附件")
    run(dest,"restore",str(backup),key,accepted=False)
    assert b.api()["projects"][0]["enabled"]
    assert (data/"files/附件.txt").read_text()=="不同附件"
    proof=run(dest,"inspect",str(previous)).splitlines()[0]
    run(dest,"restore",str(previous),proof)
    assert b.api()["items"][0]["original"]=="目标电脑"
    b.close()
    print("backup, corrupt input, changed preview, migration, project relink, file conflict and rollback OK")


if "--upgrade" in sys.argv:
    with tempfile.TemporaryDirectory() as temp:
        home=Path(temp)
        current=exe
        exe=Path(sys.argv[sys.argv.index("--upgrade")+1]).resolve(strict=True)/"Contents/MacOS/ProgressHost"
        folder=home/"迁移项目"
        folder.mkdir()
        run(home,"add",str(folder),"reports")
        old=Session(home)
        project=old.api()["projects"][0]["id"]
        old.api("/records",dict(action="capture",text="升级保留",project=project))
        old.close()
        exe=current
        upgraded=Session(home)
        assert upgraded.api()["items"][0]["original"]=="升级保留"
        assert upgraded.api()["projects"][0]["id"]==project
        run(home,"backup",str(home/"升级后.sjbackup"))
        upgraded.close()
        print("upgrade: existing record, project identity and new backup OK")
    sys.exit(0)


def history_only(home):
    import time
    home.mkdir()
    project=home/"Demo"
    project.mkdir()
    folder=home/".codex/sessions/2026/01/01"
    folder.mkdir(parents=True)
    def entry(kind,**values):
        return json.dumps(dict(type=kind,payload=values,timestamp="2026-01-01T10:00:00Z"))+"\n"
    sample=folder/"rollout-demo.jsonl"
    sample.write_text(entry("session_meta",id="01",cwd=str(project))+
                      entry("event_msg",type="user_message",message="检查新的示例表单")+
                      entry("event_msg",type="agent_message",message="正在准备"))
    if win:
        # Elevated CI users may otherwise create fixtures owned by the Administrators group.
        sp.run(["icacls",str(sample),"/setowner",os.environ["USERNAME"]],check=True)
    baseline=sample.read_bytes()
    session=Session(home)
    session.api()
    def poll(action,**kw):
        res=session.api("/codex",dict(action=action,**kw))
        for _ in range(200):
            if not res["running"]:
                return res
            time.sleep(.03)
            res=session.api("/codex",{})
        raise AssertionError("scan timeout")
    assert not poll("poll")["choices"]
    listed=poll("discover")
    assert "表单" not in str(listed)
    assert listed["choices"],(listed["stats"],listed["error"])
    key,=listed["choices"]
    approved=poll("select",ids=[key])
    assert approved["groups"][0]["entries"][0]["status"]=="进行中"
    assert not approved["review"]
    preview=session.api("/inference",dict(action="preview",project=key,refs=[]))
    assert len(preview["rows"])==1 and "表单" in preview["rows"][0]["request"]
    assert str(home) not in str(preview)
    assert session.request("/api/inference",dict(action="start",project=key,refs=[],token=preview["token"]))[0]==400
    assert not session.api("/inference",dict(action="poll"))
    assert not approved["automation"]["enabled"]
    plan=session.api("/automation",dict(action="preview",size=6))
    assert plan["counts"]=={key:1} and plan["batches"]==1
    args=dict(action="enable",size=6,token=plan["token"])
    assert session.request("/api/automation",args)[0]==400
    assert session.api("/automation",dict(**args,consent=True))["enabled"]
    assert session.api("/automation",dict(action="pause"))["paused"]
    session.close()
    session=Session(home)
    session.api()
    after=poll("poll")["automation"]
    assert after["paused"] and after["projects"][key]["pending"]==1
    assert not session.api("/automation",dict(action="clear"))["enabled"]
    print("PASS history scope, auto consent, persisted pause, restart, purge")
    assert not session.api()["projects"]
    assert not (home/".codex/config.toml").exists()
    backup=home/"empty.sjbackup"
    run(home,"backup",str(backup))
    with zipfile.ZipFile(backup) as z:
        assert all(b"Demo" not in z.read(n) and "表单".encode() not in z.read(n) for n in z.namelist())
    session.close()
    assert sample.read_bytes()==baseline
    with sample.open("a") as f:
        f.write(entry("event_msg",type="user_message",message="再检查手机端"))
        f.write(entry("event_msg",type="agent_message",message="已完成，请确认附件 example.pdf"))
    session=Session(home)
    session.api()
    e=poll("poll")["groups"][0]["entries"][0]
    assert e["status"]=="待你确认" and len(e["steps"])==1 and e["files"]==["example.pdf"]
    proof=run(home,"bridge-preview").splitlines()[0]
    run(home,"bridge",proof)
    assert len(session.api()["projects"])==1
    assert not (project/"AGENTS.md").exists()
    assert (home/".codex/skills/shijindu-progress/SKILL.md").is_file()
    if win:
        assert json.loads(run(home,"diagnose"))["Skill 文件"]=="2 / 2"
        events=json.loads((home/".codex/hooks.json").read_bytes())["hooks"]
        assert set(events)=={"UserPromptSubmit","PostToolUse","Stop","Interrupt"}
        for event,group in events.items():
            hook=sp.run(group[0]["hooks"][0]["command"],cwd=project,env=launch(home),
                        input=json.dumps(dict(cwd=str(project),hook_event_name=event)).encode(),
                        capture_output=True,check=True)
            assert isinstance(json.loads(hook.stdout),dict)
        run(home,"safety-copy")
        assert "已校验" in json.loads(run(home,"diagnose"))["本机自动备份"]
        print("PASS Windows hook processes, Skill and automatic backup")
        config=home/".codex/config.toml"
        original=config.read_bytes()
        config.write_bytes(original.replace(b"args =",b"args  ="))
        run(home,"disconnect",accepted=False)
        assert (home/".codex/hooks.json").is_file()
        config.write_bytes(original+b'\n[other]\nvalue = 7\n')
        run(home,"disconnect")
        assert tomllib.loads(config.read_text())=={"other":{"value":7}}
        assert not (home/".codex/hooks.json").exists()
    else:
        run(home,"remove-skill")
    assert not (home/".codex/skills/shijindu-progress/SKILL.md").exists()
    assert not poll("select",ids=[])["groups"]
    assert len(session.api()["projects"])==1
    session.close()
    print("PASS history-only onboarding, no prior config, isolated backup, resume, bridge, revoke")


before=digest()
with tempfile.TemporaryDirectory(ignore_cleanup_errors=win) as temp:
    history_only(Path(temp).resolve()/"no-settings")
    root=Path(temp).resolve()
    transfer_checks(root)
    check(root/"新用户 A")
    h=root/"New B"
    h.mkdir()
    x=Session(h)
    assert all(not x.api()[k] for k in ("items","projects","reports","refs"))
    blank(h)
    x.close()
    cfg=h/".codex/config.toml"
    cfg.parent.mkdir()
    cfg.write_text('[mcp_servers.shijindu]\ncommand = "existing"\n')
    run(h,"connect",accepted=False)
    probe=h/"Example"
    probe.mkdir()
    run(h,"setup",str(probe),accepted=False)
    check_empty=Session(h)
    assert not check_empty.api()["projects"]
    check_empty.close()
    assert "existing" in cfg.read_text()
    cfg.write_text('[mcp_servers.other]\ncommand = "existing"\n')
    run(h,"connect")
    assert "existing" in cfg.read_text()
    key=run(h,"setup",str(probe))
    assert key==run(h,"setup",str(probe))
    assert not (probe/"AGENTS.md").exists()
    assert run(h,"status")=="on"
    print("second user empty, guided setup, existing settings and conflicting MCP protected")
assert digest()==before
print("payload clean and unchanged")
