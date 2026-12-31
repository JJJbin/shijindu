"""Exercise persistent review against temporary local history, never a real account."""
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from shijindu.history import History
from shijindu.model import Problem, fingerprint
from shijindu.automation import Automation
from test_history import record, user, answer


def respond(rows, register):
    return dict(tasks=[dict(refs=[r["id"]],title="处理进展",summary="有记录",
        state="待核实",reason="测试",next="核对") for r in rows],lessons=[])


class QueueTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data=Path(tmp.name).resolve()
        self.root=self.data/"source"
        self.h=History(self.data,self.root)
        self.q=Automation(self.h)
        self.addCleanup(lambda:self.q.close())
        m=patch("shijindu.inference.invoke",side_effect=respond)
        self.invoke=m.start()
        self.addCleanup(m.stop)
        self.a=self.project("a",8)
        self.b=self.project("b",2)
        self.h.scan(0,True)
        self.h.select([self.a,self.b])
        self.scan()

    def project(self,name,count):
        p=self.root/"sessions"/(name+".jsonl")
        p.parent.mkdir(exist_ok=True,parents=True)
        cwd=str(self.data/name)
        p.write_text(record("session_meta",id=name,cwd=cwd)+"".join(
            user(name+" 需要开发查询报表 "+str(i))+answer("独立回复样本 "+str(i)) for i in range(count)))
        return fingerprint(cwd)

    def scan(self):
        self.h.scan(self.h.generation,False)

    def restart(self):
        self.q.close()
        self.h=History(self.data,self.root)
        self.q=Automation(self.h)
        self.scan()

    def enable(self):
        plan=self.q.request(dict(action="preview",size=6))
        self.q.request(dict(action="enable",token=plan["token"],size=6,consent=True))
        return plan

    def poll(self):
        return self.q.request(dict(action="poll"))

    def run_one(self):
        with self.h.lock:
            self.q.doc["next"]=0
            self.q.tick()
        for _ in range(200):
            if not self.poll()["running"]:
                return self.poll()
            time.sleep(.005)
        self.fail("worker timeout")

    def test_consent_and_empty_preview(self):
        self.assertFalse(self.poll()["enabled"])
        p=self.q.preview(6)
        self.assertEqual(p["counts"],{self.a:8,self.b:2})
        self.assertEqual(p["batches"],3)
        for body in (dict(consent=False),dict(size=12),dict(daily=0),dict(token="wrong")):
            args=dict(action="enable",size=6,token=p["token"],consent=True)
            args.update(body)
            with self.assertRaises(Problem):
                self.q.request(args)
        self.invoke.assert_not_called()

    def test_round_robin_restart_and_privacy(self):
        self.enable()
        for _ in range(3):
            self.run_one()
            self.restart()
        self.assertEqual(self.run_one()["runs"],3)
        calls=[a.args[0] for a in self.invoke.call_args_list]
        self.assertEqual(sorted(map(len,calls)),[2,2,6])
        self.assertNotEqual(calls[0][0]["request"][0],calls[1][0]["request"][0])
        self.assertTrue(all(len(set(r["request"][0] for r in batch))==1 for batch in calls))
        self.assertEqual(len({r["request"] for batch in calls for r in batch}),10)
        self.assertEqual(self.q.file.stat().st_mode & 0o777,0o600)
        for secret in ["独立回复样本","需要开发查询报表",str(self.data)]:
            self.assertNotIn(secret,self.q.file.read_text())

    def test_increment_and_change_only(self):
        f=self.root/"sessions/a.jsonl"
        with f.open("a") as out:
            out.write(user("核对长字段"+"字段"*90)+answer("长回复"*156))
        self.scan()
        self.enable()
        for _ in range(3):self.run_one()
        self.restart()
        with f.open("a") as out:out.write(user("新增合同任务")+answer("完成新增任务"))
        self.scan()
        self.run_one()
        self.assertEqual([r["request"] for r in self.invoke.call_args.args[0]],["新增合同任务"])
        f.write_text(f.read_text().replace(answer("独立回复样本 3"),answer("修正回复样本 3")))
        self.scan()
        self.run_one()
        self.assertEqual([r["answer"] for r in self.invoke.call_args.args[0]],["修正回复样本 3"])
        f.write_text(f.read_text().replace(answer("修正回复样本 3"),answer("再次修正更长的回复样本 3")))
        self.scan()
        self.run_one()
        self.assertEqual([r["answer"] for r in self.invoke.call_args.args[0]],["再次修正更长的回复样本 3"])
        (self.root/"archived_sessions").mkdir()
        f.rename(self.root/"archived_sessions/a.jsonl")
        self.scan()
        self.assertEqual(self.run_one()["runs"],6)

    def test_pause_resume_rotate_revoke(self):
        self.enable()
        self.run_one()
        self.q.request(dict(action="pause"))
        self.restart()
        self.assertTrue(self.run_one()["paused"])
        self.q.request(dict(action="resume"))
        self.run_one()
        self.assertEqual(self.invoke.call_count,2)
        c=self.project("c",1)
        self.h.scan(self.h.generation,True)
        with self.assertRaises(Problem):
            self.q.select(dict(action="select",ids=[self.a,c]))
        with self.h.lock:
            self.q.select(dict(action="select",ids=[self.a,c],autoScope=self.q.scope()))
        while self.h.running:time.sleep(.01)
        self.restart()
        self.assertNotIn(self.b,self.q.file.read_text())
        self.assertEqual(self.poll()["projects"][self.a]["pending"],2)
        self.assertEqual(self.poll()["projects"][c]["pending"],1)
        self.q.select(dict(action="select",ids=[]))
        self.assertFalse(self.q.file.exists())
        self.restart()
        self.assertFalse(self.poll()["enabled"])

    def test_failure_cannot_block_other_project(self):
        self.enable()
        self.invoke.side_effect=ValueError("secret")
        state=self.run_one()
        self.assertNotIn("secret",str(state))
        failed=next(p for p,v in state["projects"].items() if v["failure"])
        self.invoke.side_effect=respond
        self.run_one()
        self.assertNotEqual(self.q.doc["cursor"],failed)
        self.assertEqual(self.poll()["projects"][failed]["tasks"],[])

    def test_daily_resume(self):
        self.enable()
        self.q.doc.update(day=time.strftime("%Y-%m-%d"),used=24)
        self.q.save()
        self.restart()
        self.assertEqual(self.run_one()["runs"],0)
        self.q.doc.update(day="2000-01-01")
        self.assertEqual(self.run_one()["used"],1)

    def test_late_reply_cannot_restore_cleared_results(self):
        ready,release,done=threading.Event(),threading.Event(),threading.Event()
        def late(rows,register):
            ready.set()
            release.wait(3)
            done.set()
            return respond(rows,register)
        self.invoke.side_effect=late
        self.enable()
        with self.h.lock:self.q.tick()
        self.assertTrue(ready.wait(2))
        self.q.request(dict(action="clear"))
        release.set()
        self.assertTrue(done.wait(2))
        self.assertFalse(self.poll()["enabled"])
        self.assertFalse(self.q.file.exists())

    def test_scope_rotation_invalidates_old_queue(self):
        self.enable()
        self.h.select([self.a,self.b])
        self.restart()
        self.assertFalse(self.poll()["enabled"])
