"""Call the installed app through the configuration that the WebKit test just created."""
import json, os, subprocess, shutil, signal, tomllib
from pathlib import Path
signal.alarm(45)
data=Path('.local/distribution')
home=Path((data/'window-home').read_text().strip())
cfg=home/'.codex/config.toml'
entry=tomllib.loads(cfg.read_text())["mcp_servers"]["shijindu"]
project=home/'示例项目'
project.mkdir(exist_ok=True)
env=dict(HOME=str(home),CODEX_HOME=str(cfg.parent),PATH='/usr/bin:/bin',TMPDIR=os.environ['TMPDIR'],
         HTTPS_PROXY='http://127.0.0.1:1',HTTP_PROXY='http://127.0.0.1:1')
assert Path(entry['command']).is_relative_to(Path((data/'installation').read_text().strip()))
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
    print("PASS Codex discovered bundled Skill")
    for folder in (project,home):
        ctx=call("thread/start",cwd=str(folder),ephemeral=True,approvalPolicy="never",sandbox="read-only")
        ident=ctx['thread']['id']
        servers=call("mcpServerStatus/list",threadId=ident,serverName="shijindu")["data"]
        tools=servers[0]["tools"] if servers else {}
        print("visible tools",len(tools))
        if folder==home:
            assert not tools
            continue
        assert len(tools)==8
        def invoke(name,**args):
            value=call("mcpServer/tool/call",threadId=ident,server="shijindu",tool=name,arguments=args)
            assert not value["isError"]
            return json.loads(value['content'][0]['text'])
        assert invoke("list_projects")["projects"][0]["label"]==project.name
        idea=invoke("capture_idea",text="独立安装验证",request_id="installed-test")
        assert invoke("get_task",id=idea["id"])["original"]=="独立安装验证"
        assert invoke("search_progress",query="独立安装验证")["total"]==1
        invoke("report_progress",task="单机验收",summary="完成",next="已结项",evidence="result.md")
        assert invoke("get_today")["reports"]
        assert invoke("get_review",kind="day")["reports"]
        assert invoke("refresh_sources")["projects"]
    print('PASS Codex app-server with installed app, real button-generated config, no model turns')
finally:
    proc.terminate()
    proc.wait(timeout=8)
