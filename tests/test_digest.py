import sys,unittest,tempfile,json
from pathlib import Path
from unittest.mock import patch
from datetime import datetime,timezone,timedelta
from uuid import uuid4
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from shijindu.digest import analyze,verdict,validate_plan,apply_plans
from shijindu.history import History
from shijindu.db import Library,put_meta
from shijindu import catalog,lessons
from shijindu.model import Problem,fingerprint
from shijindu.mcp import Bridge
from desktop import add

def thread(name,*turns,project="p",date=1):
    events=[dict(request=q,answer=a,time=f"2026-12-{date:02d}T08:{i:02d}:00Z") for i,(q,a) in enumerate(turns)]
    return dict(kind="dialog",project=project,session=name,archived=False,steps=events[:-1],**events[-1])

class Digest(unittest.TestCase):
    def test_group(self):
        rows=[thread("one",("修复登录页手机端白屏问题","已完成，测试通过"),("另外帮我设计邮件模板","正在整理")),
              thread("two",("帮我解决登录页手机端白屏故障","仍然失败"),date=2)]
        items,_=analyze(rows)
        self.assertEqual(len(items),2)
        self.assertEqual(items[0]["sessions"],2)
        self.assertEqual(items[0]["entries"][0]["status"],"需返工")
    def test_ticket(self):
        q=("修复 APP-101 手机布局","已完成")
        items,_=analyze([thread("one",q,("现在呢","请确认")),thread("two",("APP-101 还有问题","验证失败"),date=2),
                         thread("other",q,project="p2"),thread("last",("补充 APP-102 手机布局","报告"))])
        self.assertEqual(len(items),3)
        self.assertEqual(len(items[0]["entries"]),3)
        self.assertEqual(items[0]["entries"][0]["status"],"需返工")
    def test_shared_answer(self):
        items,_=analyze([thread("one",("请修复手机号校验。另外请增加用户头像","已完成"))])
        self.assertEqual(len(items),2)
        self.assertTrue(all(i["entries"][0]["status"]=="待核实" for i in items))
    def test_opposite(self):
        items,_=analyze([thread("a",("启用活动报名表所有字段的实时校验","OK"),("关闭活动报名表所有字段的实时校验","OK"))])
        self.assertEqual(len(items),2)
    def test_same_prefix_different_goals(self):
        common="相同的开场白"*20
        rows=[thread(str(n),(common,"准备中")) for n in range(3)]
        for n,row in enumerate(rows):
            row.update(length=180,request_hash=fingerprint([common,n%2]))
        items,_=analyze(rows)
        self.assertEqual(len(items),2)
        self.assertEqual(sorted(i["sessions"] for i in items),[1,2])
    def test_tentative(self):
        for a in ["已完成部分开发，尚未验证","如果测试通过就算已完成","未完成","已完成？"]:
            self.assertEqual(verdict("",a)[0],"待核实")
        self.assertEqual(verdict("验收通过","好的")[0],"用户确认")
        self.assertEqual(verdict("还是有问题","")[0],"需返工")
        self.assertEqual(verdict("更新程序","没有权限，无法继续")[0],"受阻")
    def test_plans(self):
        items,_=analyze([thread("a",("设计活动海报","已完成"),("创建报名表单","正在处理"))])
        refs=[i["entries"][0]["ref"] for i in items]
        self.assertRaises(Problem,validate_plan,items,refs,[[refs[0]]])
        self.assertRaises(Problem,validate_plan,items,refs,[refs,refs])
        self.assertRaises(Problem,validate_plan,items,refs,[["extra"]])
        merged=apply_plans(items,[validate_plan(items,refs,[refs])])
        self.assertEqual(len(merged),1)
        self.assertEqual(len(apply_plans(items,[[refs],[[r] for r in refs]])),2)
        items[0]["project"]="other"
        self.assertRaises(Problem,validate_plan,items,refs,[refs])
        self.assertEqual(len(apply_plans(items,[[refs]])),2)

class Advice(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
        home=Path(d.name).resolve()
        self.p=home/"test";self.p.mkdir()
        db=home/"data/library.sqlite3"
        cfg=patch.object(catalog,"DB",db);cfg.start();self.addCleanup(cfg.stop)
        self.lib=Library(db)
        self.owner=add(self.lib,self.p,False)
        self.bridge=Bridge(db.parent,self.p)
        self.assertEqual(len(self.bridge.tools()),8)
        with self.lib.connect(write=True) as cx:
            put_meta(cx,"lesson-scope",{self.owner:fingerprint(str(self.p))})
        self.assertEqual(len(self.bridge.tools()),10)
    def record(self,i,event="pass",rule="读取表头后核对字段",summary="导出表头测试通过"):
        task="样本"+str(i)
        r=self.bridge.call("report_progress",dict(task=task,summary=summary,evidence=f"test{i}.md",next="复查"))
        return self.bridge.call("review_lesson",dict(topic="导出表头",context="组件 v1",rule=rule,event=event,task=task,at=r['at']))
    def read(self,version="组件 v1"):
        return self.bridge.call("get_lessons",dict(context=version))["advice"]
    def test_lifecycle(self):
        self.assertEqual(self.record(1)["state"],"候选")
        self.assertTrue(self.record(1)["duplicate"])
        self.assertFalse(self.read())
        self.record(2)
        self.assertEqual(len(self.read()),1)
        self.assertFalse(self.read("组件 v2"))
        with self.lib.read() as cx:
            self.assertEqual(lessons.review(cx,self.owner,datetime.now(timezone.utc)+timedelta(days=31))[0]["state"],"已过期")
        self.record(3,"fail",summary="验证失败")
        self.assertFalse(self.read())
        self.assertRaises(Problem,self.record,1)
        self.record(4,rule="对齐新版本列名")
        self.assertFalse(self.read())
        self.record(5,rule="对齐新版本列名")
        self.assertEqual(self.read()[0]["rule"],"对齐新版本列名")
        self.record(6,"retire")
        self.assertFalse(self.read())
    def test_weak(self):
        for i,s in enumerate(["仅完成","导出表头测试失败","导出表头如果测试通过","导出表头未通过测试","其他问题测试通过"]):
            self.assertRaises(Problem,self.record,i,summary=s)
        self.assertRaises(Problem,self.record,10,rule="直接删除文件")
    def test_superseded_report(self):
        self.record(1);self.record(2)
        self.bridge.call("report_progress",dict(task="样本1",summary="验证失败",evidence="first.md",next="修复"))
        self.assertFalse(self.read())
    def test_revocation(self):
        self.record(1);self.record(2)
        with self.lib.connect(write=True) as cx:put_meta(cx,"lesson-scope",{})
        self.assertRaises(Problem,self.read)
        self.assertEqual(len(self.bridge.tools()),8)

class Reports(unittest.TestCase):
    def test_newer_failure(self):
        from shijindu.digest import reconcile
        items,_=analyze([thread("s",("修复 APP-123 布局","已完成"))])
        report=dict(task="APP-123 窄屏",at="2026-12-03",summary="回归失败",project="p")
        records={"p":dict(path="/sample",enabled=True)}
        def status(path):
            return reconcile(items,{"p":path},records,[report])[0]["entries"][0]["status"]
        self.assertEqual(status("/sample"),"需返工")
        self.assertEqual(status("/another"),"报告完成")
        report["at"]="2026-11-30"
        self.assertEqual(status("/sample"),"报告完成")
    def test_code_isolation(self):
        items,_=analyze([thread("s",("修复报告导出异常 APP-210","已完成"),("修复报告导出异常 APP-211","失败"))])
        self.assertEqual(len(items),2)
