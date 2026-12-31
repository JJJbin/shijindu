"""Installed Windows app + empty test account. No user threads or model turns."""
import base64, hashlib, json, os, subprocess as sp, sys, tempfile, threading, tomllib
from pathlib import Path

assert os.environ.get("GITHUB_ACTIONS")=="true" and sys.platform=="win32"
app=Path(sys.argv[1]).resolve()
test=Path(os.environ["RUNNER_TEMP"])/"integration"
test.mkdir()
package=test/"codex.tgz"
sp.run(["curl.exe","-fsSL","--retry","3","https://registry.npmjs.org/@openai/codex/-/codex-0.180.0-win32-x64.tgz","-o",str(package)],check=True)
assert base64.b64encode(hashlib.sha512(package.read_bytes()).digest()).decode()=="d2lvL89PG2IqUOoF66EeGOUP9swhXcXDrjcEUqf0oEwa6jUWbGGpi6pnZWugr4UsqsHNcPgMlA5JnHINRH6g0Q=="
sp.run(["tar.exe","-xzf",str(package),"-C",str(test)],check=True)
cli=next(test.rglob("codex.exe"))
home=test/"Test User"
project=home/"项目 A"
project.mkdir(parents=True)
cfg=home/".codex"
data=home/"Local/Shijindu"
data.mkdir(parents=True)
(data/"codex-scope.json").write_text(json.dumps(dict(root=str(cfg),paths=[str(project)],grant="synthetic")))
env=dict(USERPROFILE=str(home),HOME=str(home),APPDATA=str(home/"Roaming"),LOCALAPPDATA=str(data.parent),
         CODEX_HOME=str(cfg),TEMP=str(home),TMP=str(home),SYSTEMROOT=os.environ["SYSTEMROOT"],
         PATH=str(cli.parent)+";"+os.environ["SYSTEMROOT"]+r"\System32",
         HTTP_PROXY="http://127.0.0.1:1",HTTPS_PROXY="http://127.0.0.1:1")
def local(*args):
    return sp.check_output([app/"runtime/python.exe","-X","utf8","-B","-m","desktop",*args],env=env,cwd=project).decode()
local("bridge",local("bridge-preview").splitlines()[0])
entry=tomllib.loads((cfg/"config.toml").read_text())["mcp_servers"]["shijindu"]
assert Path(entry["command"]).is_relative_to(app)
assert json.loads(local("diagnose"))["Codex"]=="已找到"
proc=sp.Popen([cli,"app-server","--listen","stdio://"],env=env,cwd=project,stdin=sp.PIPE,stdout=sp.PIPE,
              stderr=sp.DEVNULL,text=True,encoding="utf8")
timer=threading.Timer(90,proc.kill)
timer.start()
def call(method,**params):
    msg={"method":method,"params":params}
    if method!="initialized":msg["id"]=1
    print(json.dumps(msg),file=proc.stdin,flush=True)
    if method=="initialized":return
    for line in proc.stdout:
        reply=json.loads(line)
        if reply.get("id")==1:
            assert "error" not in reply,(method,reply.get("error",{}).get("code"))
            return reply["result"]
    raise RuntimeError(method)
try:
    call("initialize",clientInfo=dict(name="windows_check",title="test",version="1.0"),capabilities=dict(experimentalApi=True))
    call("initialized")
    skills=call("skills/list",cwds=[str(project)],forceReload=True)["data"]
    assert {"shijindu-progress","shijindu-lessons"}<={s["name"] for item in skills for s in item["skills"]}
    hooks=call("hooks/list",cwds=[str(project)])["data"]
    names={h["eventName"] for item in hooks for h in item["hooks"] if "lesson-" in str(h)}
    assert names=={"userPromptSubmit","postToolUse","stop","interrupt"},names
    print("PASS installed Windows Skills and hook discovery")
    for folder in [project,home]:
        thread=call("thread/start",cwd=str(folder),ephemeral=True,approvalPolicy="never",sandbox="read-only")["thread"]["id"]
        servers=call("mcpServerStatus/list",threadId=thread,serverName="shijindu")["data"]
        tools=servers[0]["tools"] if servers else {}
        print("visible tools",len(tools))
        if folder==project:
            assert len(tools)==10
            reply=call("mcpServer/tool/call",threadId=thread,server="shijindu",tool="list_projects",arguments={})
            assert not reply["isError"] and json.loads(reply["content"][0]["text"])["projects"][0]["label"]==project.name
        else:
            assert not tools
finally:
    timer.cancel()
    proc.terminate()
    proc.wait(timeout=10)
