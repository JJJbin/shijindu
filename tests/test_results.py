import unittest,sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import test_cycle
from shijindu import results,lessons
from shijindu.db import meta,put_meta


class Results(unittest.TestCase):
    def setUp(self):
        self.f=test_cycle.Cycle()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.lib=self.f.lib
        self.owner=self.f.owner
        with self.lib.connect(write=True) as cx:
            put_meta(cx,"lesson-events",{self.owner:self.f.key})
        self.row=self.f.get()["candidates"][0]
        self.turn=0

    def begin(self,task="",mode="default"):
        self.turn+=1
        self.base=dict(session_id="session",turn_id=str(self.turn),cwd=str(self.f.p),permission_mode=mode)
        results.begin(self.lib,self.owner,dict(self.base,prompt=task or "检查字段 "+str(self.turn)),[self.row])

    def event(self,action="Stop",**args):
        results.handle(self.lib,self.owner,self.f.data,dict(self.base,hook_event_name=action,**args))

    def test_run(self):
        for n in range(2):
            self.begin()
            self.emit_case(str(n))
            self.emit_case(str(n))
            self.event()
            self.event()
        self.assertEqual(self.f.get()["advice"][0]["proofs"],2)
        with self.lib.read() as cx:
            self.assertEqual(len(meta(cx,"lessons:"+self.owner)),2)
            self.assertFalse(meta(cx,"progress:"+self.owner,[]))
            self.assertNotIn("检查字段",str(meta(cx,"test-turns:"+self.owner)))
        self.begin()
        self.emit_case("2",fail=True)
        self.event()
        self.assertFalse(self.f.get()["advice"])
        self.assertFalse(self.f.get()["candidates"])

    def emit_case(self,n,fail=False,call="a",label=None):
        label=label or "test_sj_"+self.f.id+"_"+n
        state,final=("FAIL","FAILED (failures=1)") if fail else ("ok","OK")
        text=label+" (checks.Test) ... "+state+"\nRan 1 test in 0.002s\n"+final
        self.event("PostToolUse",tool_name="Bash",tool_use_id=call,
            tool_input={"command":"python3 -m unittest -v"},tool_response=dict(output=text,exit_code=int(fail)))

    def test_interrupt_and_no_proof(self):
        self.begin()
        self.emit_case("0")
        self.event("Interrupt")
        self.event()
        self.begin()
        self.event(last_assistant_message="已完成，所有测试通过")
        self.begin(mode="plan")
        self.emit_case("1")
        self.event()
        self.begin("只读，不要记录")
        self.emit_case("2")
        self.event()
        with self.lib.read() as cx:self.assertFalse(lessons.review(cx,self.owner))

    def test_same_and_unrelated(self):
        for n in range(3):
            self.begin()
            self.emit_case("same")
            self.event()
        self.begin()
        self.emit_case("other",label="test_unrelated")
        self.event()
        with self.lib.read() as cx:
            self.assertEqual(lessons.review(cx,self.owner)[0]["proofs"],1)
            self.assertEqual(meta(cx,"last-tests:"+self.owner)["updated"],0)

    def test_named_and_mixed(self):
        self.begin("组件 v1 按名称核对字段")
        self.emit_case("a",label="test_字段检查")
        self.event()
        self.begin()
        self.emit_case("a")
        self.emit_case("b",True,call="b")
        self.event()
        with self.lib.read() as cx:
            self.assertEqual(len(meta(cx,"lessons:"+self.owner)),2)
            self.assertEqual(lessons.review(cx,self.owner)[0]["state"],"反例停用")

    def test_scope_revoked(self):
        self.begin()
        self.emit_case("1")
        with self.lib.connect(write=True) as cx:put_meta(cx,"lesson-events",{})
        self.event()
        with self.lib.read() as cx:self.assertFalse(lessons.review(cx,self.owner))

    def test_plain_stdout_never_updates_advice(self):
        self.begin()
        for i,status in enumerate(("OK","FAILED (failures=1)")):
            self.event("PostToolUse",tool_name="Bash",tool_use_id=str(i),
                tool_input={"command":"python3 -B -m unittest -v sample"},
                tool_response="Ran 1 test in 0.001s\n\n"+status+"\n")
        self.event()
        with self.lib.read() as cx:
            r=meta(cx,"last-tests:"+self.owner)
            self.assertEqual([r[k] for k in ("summary_pass","summary_fail","passed","failed","updated")],[1,1,0,0,0])
            self.assertFalse(lessons.review(cx,self.owner))
        for output in ("OK","Exit code: 1\nRan 1 test in 0.01s\nOK","truncated\nRan 1 test in 0.01s\nOK"):
            self.assertIsNone(results.parse(dict(tool_name="Bash",tool_input={"command":"python3 -m unittest"},tool_response=output)))

    def test_parsing(self):
        for command,output in [("pytest -v","test_a.py::test_a PASSED [100%]\n=== 1 passed in 0.01s ==="),
            ("go test -v","--- PASS: TestA (0.01s)\nPASS\nok pkg 0.01s"),
            ("node --test","ok 1 - example\n# pass 1\n# fail 0\n# skipped 0"),
            ("cargo test","test examples::test ... ok\ntest result: ok. 1 passed; 0 failed; 0 ignored;")]:
            def parse(command,code=0,text=output):
                return results.parse(dict(tool_name="Bash",tool_input={"command":command},
                    tool_response=dict(output=text,exit_code=code)))
            self.assertEqual(parse(command)[1],"pass")
            self.assertFalse(parse(command,1))
            self.assertFalse(parse(command+" || true"))
            self.assertFalse(parse(command,text="skipped\n"+output))
            self.assertFalse(parse(command,text="passed"))
