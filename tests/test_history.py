import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from shijindu.history import History, classify, clean, LIMIT
from shijindu.model import Problem, fingerprint
from shijindu.db import Library
import desktop


def record(kind, **payload):
    return json.dumps(dict(type=kind,payload=payload,timestamp="2026-01-01T12:00:00Z"))+"\n"


def user(message):
    return record("event_msg",type="user_message",message=message)


def answer(text):
    return record("response_item",type="message",role="assistant",phase="final_answer",
                  content=[dict(type="output_text",text=text)])


class HistoryTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name).resolve()
        self.root=self.home/".codex"
        self.project=self.home/"example"
        self.project.mkdir()
        self.key=fingerprint(str(self.project))
        self.data=self.home/"data"
        self.data.mkdir()
        self.h=History(self.data,self.root)
        self.f=self.file("a",user("实现报名网站并检查手机端样式")+answer("已完成。见 result.md"))
    def file(self,name,text,project=None,archive=False):
        path=self.root/("archived_sessions" if archive else "sessions/2026/01/01")/(name+".jsonl")
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(record("session_meta",id=name,cwd=str(project or self.project))+text)
        return path
    def wait(self,action="poll",**kw):
        r=self.h.request(dict(action=action,**kw))
        for _ in range(500):
            if not r["running"]:
                return r
            time.sleep(.01)
            with self.h.lock:
                r=self.h.snapshot()
        self.fail("worker timeout")
    def enable(self):
        self.wait("discover")
        return self.wait("select",ids=[self.key])
    def test_opt_in(self):
        self.assertFalse(self.wait()["choices"])
        other=self.file("b",user("private text"),self.home/"other")
        with patch("shijindu.history.summarize",side_effect=AssertionError):
            found=self.wait("discover")
        self.assertEqual(len(found["choices"]),2)
        self.assertNotIn("private text",str(found))
        self.assertRaises(Problem,self.wait,"select",ids=["invalid"])
        r=self.wait("select",ids=[self.key])
        self.assertNotIn("private text",str(r))
        self.assertEqual(r["stats"]["sessions"],1)
        self.assertNotIn("result.md",self.h.file.read_text())
        self.assertTrue(other.exists())
    def test_reopen_revoke(self):
        self.enable()
        self.h=History(self.data,self.root)
        self.assertEqual(self.wait()["groups"][0]["entries"][0]["files"],["result.md"])
        self.assertFalse(self.wait("select",ids=[])["groups"])
        self.assertFalse(self.h.file.exists())
        self.assertTrue(self.f.exists())
    def test_incremental_partial(self):
        self.enable()
        with self.f.open("a") as f:
            f.write(user("又有问题")+answer("请确认")[:-1])
        self.assertEqual(self.wait("refresh")["groups"][0]["entries"][0]["status"],"待核实")
        with self.f.open("a") as f: f.write("\n")
        self.assertEqual(self.wait("refresh")["groups"][0]["entries"][0]["status"],"待你确认")
        self.file("a",user("其他需求"))
        self.assertEqual(self.wait("refresh")["groups"][0]["title"],"其他需求")
        self.f.unlink()
        self.assertFalse(self.wait("refresh")["groups"])
    def test_archive_not_done(self):
        self.file("b",user("实现报名网站并检查手机端样式")+answer("尚未完成"),archive=True)
        r=self.enable()
        self.assertEqual(len(r["groups"]),1)
        entries=r["groups"][0]["entries"]
        self.assertEqual(len(entries),2)
        self.assertEqual(next(e for e in entries if e["archived"])["status"],"待核实")
    def test_exclude_non_messages(self):
        self.file("a",record("response_item",role="developer",type="message",content=[dict(type="input_text",text="hidden")])
                  +user("# AGENTS.md instructions for hidden")+user("问题")
                  +record("event_msg",type="agent_message",phase="commentary",message="hidden")
                  +record("response_item",type="function_call_output",output="hidden")
                  +answer("已完成，下一步请你核对。token=hidden"))
        self.assertNotIn("hidden",str(self.enable()))
    def test_limits(self):
        self.file("b",user("hello")+answer("x"*LIMIT)+answer("正在整理"))
        (self.f.parent/"link.jsonl").symlink_to(self.f)
        (self.f.parent/"bad.jsonl").write_text("bad")
        r=self.enable()
        self.assertEqual(r["stats"]["unreadable"],1)
        self.assertEqual(r["stats"]["skipped"],1)
        self.assertEqual(len(r["groups"]),2)
    def test_conservative(self):
        for text in ["未完成","尚未完成","已完成开发，但测试失败","已完成？",""]:
            self.assertEqual(classify(text),"待核实")
        self.assertEqual(classify("正在检查，下一步整理文档"),"进行中")
        self.assertEqual(classify("已完成检查，下一步执行"),"待核实")
        self.assertEqual(clean("# Context from my IDE:\n editor contents\n# My request for Codex: 修复按钮"),"修复按钮")
        self.assertEqual(classify("已完成"),"报告完成")
        self.assertNotIn("private",clean("api_key=private"))
    def test_skill(self):
        self.enable()
        lib=Library(self.data/"library.sqlite3")
        with patch.object(desktop,"DATA",self.data),patch.object(desktop,"CONFIG",self.root/"config.toml"),patch.object(Path,"home",return_value=self.home),patch.dict("os.environ",CODEX_HOME=str(self.root)):
            proof=desktop.bridge(lib,"bridge-preview",[]).splitlines()[0]
            self.assertRaises(Problem,desktop.bridge,lib,"bridge",["wrong"])
            desktop.bridge(lib,"bridge",[proof])
            self.assertFalse((self.project/"AGENTS.md").exists())
            self.assertEqual(len(desktop.folders_for_bridge(lib)),1)
            skill=desktop.skill_file()[0]
            self.assertTrue(skill.exists())
            desktop.bridge(lib,"remove-skill",[])
            self.assertFalse(skill.exists())
            skill.parent.mkdir()
            skill.write_text("existing")
            self.assertRaises(Problem,desktop.skill_file)
            self.assertEqual(skill.read_text(),"existing")
