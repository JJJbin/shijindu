"""Offline tests. Only temporary directories and in-memory test records."""
import sys,unittest,tempfile
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"src"))
from shijindu import catalog
from shijindu.db import Library
from shijindu.sources import Projects, source_rows, read_at
from shijindu.mcp import Bridge
from shijindu.model import Problem
from desktop import add
import rules

class LocalTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name).resolve()
        self.project=self.home/"example"
        self.project.mkdir()
        db=self.home/"data"/"library.sqlite3"
        cfg=patch.object(catalog,"DB",db)
        cfg.start()
        self.addCleanup(cfg.stop)
        self.lib=Library(db)
        self.sources=Projects()
        self.bridge=Bridge(db.parent,self.project)
    def write(self,**body):
        return self.lib.record(uuid4().hex,body,catalog.folders())[0]["item"]
    def task(self):
        return self.write(action="capture",kind="need",text="Test")
    def test_deny_before_authorization(self):
        self.assertEqual([],self.bridge.tools())
    def test_project_isolation_and_revocation(self):
        key=add(self.lib,self.project,False)
        other=self.home/"other"
        other.mkdir()
        other_key=add(self.lib,other,False)
        self.assertEqual(8,len(self.bridge.tools()))
        self.assertRaises(Problem,self.bridge.call,"get_today",{"project":other_key})
        self.sources.authorize(self.lib,uuid4().hex,dict(proof=self.sources.preview()["proof"],enabled=[other_key]))
        self.assertEqual([],self.bridge.tools())
        self.assertNotEqual(other_key,key)
    def test_manual_and_automatic_are_separate(self):
        key=add(self.lib,self.project,False)
        self.assertFalse((self.project/"AGENTS.md").exists())
        old=b"Keep this instruction.\n"
        f=self.project/"AGENTS.md"
        f.write_bytes(old)
        for _ in range(2):
            rev=rules.rule_action("preview",key).splitlines()[0]
            rules.rule_action("rules",key,rev)
        self.assertEqual(f.read_bytes(),old)
    def test_capture_and_restore(self):
        item=self.task()
        for op,expected in (("archive",True),("restore",False)):
            item=self.write(action=op,id=item["id"],rev=item["rev"])
            self.assertEqual(item["archived"],expected)
    def test_no_lost_edits(self):
        item=self.task()
        self.write(action="pin",id=item["id"],rev=1,value=True)
        self.assertRaises(Problem,self.write,action="archive",id=item["id"],rev=1)
    def test_reject_unsafe_links(self):
        item=self.task()
        self.assertRaises(Problem,self.write,action="result",id=item["id"],rev=1,title="Example",
                          summary="draft",url="https://example.org/?secret=1")
    def test_duplicate_report(self):
        add(self.lib,self.project,False)
        body=dict(task="Example",summary="Draft",evidence="note.md",next="Review")
        for expected in (True,False):
            self.assertEqual(self.bridge.call("report_progress",body)["changed"],expected)
    def test_duplicate_index(self):
        self.assertRaises(ValueError,source_rows,"tasks:\n  - id: signup\n  - id: signup\n")
    def test_directory_escape(self):
        secret=self.home/"other"
        secret.write_text("test")
        (self.project/"ptr").symlink_to(secret)
        for path in ("ptr","../other","/etc/hosts"):
            with self.assertRaises((OSError,ValueError)):
                read_at(self.project,path)
    def test_card_conflict_and_archive(self):
        root=self.project/"work_tracker"
        (root/"tasks").mkdir(parents=True)
        index=root/"active_tasks.yml"
        index.write_text("tasks:\n  - id: signup\n    status: active\n    title: Signup\n")
        card=root/"tasks/signup.md"
        card.write_text("| id | signup |\n| status | active |\n")
        add(self.lib,self.project,True)
        def refresh():
            self.sources.refresh(self.lib,uuid4().hex,{})
            return self.lib.overview(self.sources)["refs"][0]
        self.assertEqual(refresh()["status"],"active")
        card.write_text("| id | signup |\n| status | done |\n")
        self.assertTrue(refresh()["conflict"])
        target=root/"archive/2025/signup.md"
        target.parent.mkdir(parents=True)
        target.write_text(card.read_text()+"## Closeout\n| final_state | done |\n| archive_reason | Verified |\n")
        card.unlink()
        index.write_text("tasks: []\n")
        self.assertEqual(refresh()["status"],"archived")
