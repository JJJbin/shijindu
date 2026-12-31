"""Disposable library, local input and synthetic turn evidence only."""
from datetime import datetime,timedelta
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
sys.path.insert(0,str(ROOT))
import transfer
from portable.privacy_check import local_info
from shijindu import care, results
from shijindu.db import Library,meta
from shijindu.digest import verdict
from shijindu.model import fingerprint,Problem
import test_history
import test_results
import test_digest


class Safety(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.db=self.root/"data/library.sqlite3"
        self.archive=self.root/"auto"
        for obj,name,path in ((care,"DB",self.db),(care,"DATA",self.db.parent),
                              (care,"ARCHIVE",self.archive),(transfer,"DATA",self.db.parent)):
            self.enterContext(patch.object(obj,name,path))
        self.lib=Library(self.db)

    def test_rotate_only_own_verified_copies(self):
        care.maintain()
        manual=self.archive/"manual.sjbackup"
        manual.write_bytes(b"untouched")
        for day in range(12):
            with patch.object(care,"datetime") as clock:
                clock.now.return_value=datetime.now()+timedelta(days=day)
                care.maintain()
                care.maintain()
        entries=care.read_index()["entries"]
        self.assertEqual(len(entries),8)
        self.assertEqual(manual.read_bytes(),b"untouched")
        self.assertEqual(len(list(self.archive.glob("*.sjbackup"))),9)
        for row in entries:
            transfer.read_backup(self.archive/row["name"])
        for n in range(5):
            with patch.object(care,"VERSION",str(n)):
                care.maintain()
        self.assertEqual(len(care.read_index()["entries"]),10)

    def test_failed_copy_preserves_previous(self):
        care.maintain()
        before=care.read_index()
        with patch.object(care,"VERSION","future"),patch.object(transfer,"write_backup",side_effect=OSError):
            self.assertRaises(OSError,care.maintain)
        self.assertEqual(before,care.read_index())
        transfer.read_backup(self.archive/before["entries"][0]["name"])

    def test_skip_foreign_link(self):
        self.archive.symlink_to(self.db.parent)
        self.assertRaises(Problem,care.maintain)

    def test_private_path_guard(self):
        fake=Path("/Users")/"sample-account"
        for encoding in ("utf8","utf-16-le","utf-16-be"):
            self.assertTrue(local_info(str(fake/"Documents").encode(encoding),fake,self.root))
        self.assertFalse(local_info(b"~/Documents",fake,self.root))


class Signals(unittest.TestCase):
    def test_exact_turn(self):
        f=test_history.HistoryTest()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.file("a",test_history.record("event_msg",type="task_started",turn_id="turn")+
               test_history.user("实现报名网站并检查手机端样式")+test_history.answer("已完成"))
        response=f.enable()
        key=fingerprint([fingerprint([str(f.project),"a"]),"turn"])
        proof=dict(at=time.time(),passed=1,failed=0,uncertain=False,commit=True)
        for name in ("items","groups"):
            entry=response[name][0]["entries"][0]
            self.assertEqual(entry["check"],key)
            self.assertEqual(results.annotate(entry,{"other":proof})["status"],"报告完成")
            value=results.annotate(entry,{key:proof})
            self.assertEqual(value["status"],"本轮测试通过")
            self.assertIn("不代表已推送",value["reason"])
            self.assertEqual(results.annotate(entry,{key:dict(proof,failed=1)})["status"],"待核实")
            self.assertEqual(results.annotate(entry,{key:dict(proof,uncertain=True)})["status"],"待核实")
            self.assertEqual(results.annotate(entry,{key:dict(proof,at=1)})["status"],"报告完成")

    def test_hook_counts_only(self):
        f=test_results.Results()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.begin()
        f.emit_case("1")
        f.event("PostToolUse",tool_name="Bash",tool_use_id="b",tool_input={"command":"git commit -m message"},
                tool_response={"exit_code":0,"output":"[main 1234567] private-subject"})
        f.event()
        with f.lib.read() as cx:
            stored=meta(cx,"turn-checks:"+f.owner)
            self.assertEqual(stored[0]["passed"],1)
            self.assertTrue(stored[0]["commit"])
            self.assertNotIn("private-subject",str(stored))
            self.assertNotIn("turn-checks:",str(transfer.collect(cx)["data.json"]))

    def test_progress(self):
        self.assertEqual(verdict("暂停任务","收到")[0],"已暂停")
        self.assertEqual(verdict("重新打开","正在查看")[0],"需返工")
        self.assertEqual(verdict("修复","已实现，尚未测试")[0],"已实现待验证")
        self.assertEqual(verdict("验收通过","好的")[0],"用户确认")

    def test_conflicting_advice(self):
        f=test_digest.Advice()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.record(1)
        f.record(2)
        self.assertEqual(f.record(3,rule="换一个核对方法")["state"],"版本冲突待复核")
        self.assertFalse(f.read())
        self.assertEqual(f.record(4,rule="换一个核对方法")["state"],"可参考")
