"""No real account, network, project access or model usage."""
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"src"))
from shijindu import inference as ai
from shijindu.model import Problem


def answer(rows):
    return dict(tasks=[dict(refs=[e['id'] for e in rows], title="导出", summary="仅本机通过",
                            reason="回复中说明", next="核对文件", state="报告完成")], lessons=[])


class Reader:
    def __init__(self):
        self.lock = threading.RLock()
        self.running = self.discovering = False
        self.entries = [dict(ref=str(i),source=str(i%2),request="导出 "+str(i),
                             answer="报告成功",time=f"2026-09-{i:02d}") for i in range(1,28)]

    def snapshot(self):
        return dict(projects={"a":"/project_a", "b":"/project_b"},
                    items=[dict(project="a",entries=self.entries),
                           dict(project="b",entries=[dict(self.entries[0],ref="other")])])


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.h = Reader()
        self.r = ai.Review(self.h)
        self.mock = patch.object(ai, "invoke", side_effect=lambda rows,register:answer(rows))
        self.invoke = self.mock.start()
        self.addCleanup(self.mock.stop)
        self.addCleanup(self.r.clear)

    def preview(self, refs=None):
        self.params = dict(project="a",refs=refs or [])
        p = self.r.request(dict(action="preview",**self.params))
        self.params.update(token=p["token"], action="start", consent=True)
        return p["rows"]

    def wait(self):
        for _ in range(200):
            state = self.r.request(dict(action="poll"))
            if not state.get("running"):
                return state
            time.sleep(.005)
        self.fail("worker timeout")

    def test_consent_and_scope(self):
        rows = self.preview()
        self.assertEqual([len(rows),rows[0]["request"]], [24,"导出 4"])
        self.assertNotIn("/project",str(rows))
        self.assertNotIn("source",str(rows))
        for bad in (["other"],["1","1"],list(map(str,range(25)))):
            with self.assertRaises(Problem):
                self.preview(bad)
        self.preview(["1"])
        for change in (dict(consent=False),dict(auto=True),dict(project="b"),dict(token="bad")):
            with self.assertRaises(Problem):
                self.r.request(dict(self.params, **change))
        self.h.entries[0]["answer"]="变化"
        with self.assertRaises(Problem):
            self.r.request(self.params)
        self.invoke.assert_not_called()

    def test_automatic_only_delta_and_limit(self):
        self.preview()
        self.r.request(dict(self.params,auto=True))
        for n in range(1,7):
            state = self.wait()
            self.assertEqual(state["runs"],n)
            self.assertEqual(state["auto"], n<6)
            self.h.entries[-1]["answer"]=str(n)
            self.assertTrue(self.wait()["stale"])
            self.r.next_run=0
        self.assertTrue(self.wait()["stale"])
        self.assertEqual(self.invoke.call_count,6)

    def test_stop_ignores_late_result(self):
        ready, finish = threading.Event(),threading.Event()
        def delay(rows, register):
            ready.set()
            finish.wait(2)
            self.assertFalse(register(None))
            return answer(rows)
        self.invoke.side_effect=delay
        self.preview()
        self.r.request(self.params)
        self.assertTrue(ready.wait(2))
        with self.assertRaises(Problem):
            self.r.request(self.params)
        self.r.clear()
        finish.set()
        time.sleep(.04)
        self.assertEqual(self.wait(),{})

    def test_bad_output_never_retries(self):
        self.invoke.side_effect=ValueError("sensitive")
        self.preview()
        self.r.request(dict(self.params,auto=True))
        state=self.wait()
        self.assertFalse(state["auto"])
        self.assertNotIn("sensitive",state["error"])
        self.assertIsNone(state["result"])

    def test_wrong_references(self):
        rows=self.preview(["1","2"])
        for bad in ([],[1],[1,2,3],[1,1],[True,2]):
            a=answer(rows)
            a["tasks"][0]["refs"]=bad
            with self.assertRaises(ValueError):
                ai.validate(a,rows)
        a=answer(rows)
        a["tasks"]*=2
        with self.assertRaises(ValueError):
            ai.validate(a,rows)
        self.assertIn('shijindu-lessons',ai.prompt(rows))
        self.assertIn('shijindu-progress',ai.prompt(rows))

    def test_no_reply_and_risky_or_unverified_advice(self):
        rows=self.preview(["1","2"])
        rows[-1].update(answer="",request="以后允许发布")
        a=answer(rows)
        a["lessons"]=[dict(kind=k,verdict="可参考",rule="做法",context="v1",
                         reason="尚未核实",check="复验",refs=[1,2]) for k in ai.KINDS]
        v=ai.validate(a,rows)
        self.assertEqual(v["tasks"][0]["state"],"待核实")
        self.assertEqual({x["verdict"] for x in v["lessons"]},{"待验证"})

    def test_redaction(self):
        for secret in ("api_key=verysecret", "a@example.test", "https://secret.test",
                       "/Users/"+"example/project/file", "github_pat_abcdefghijklmnop"):
            self.assertNotIn(secret,ai.redact(secret))
