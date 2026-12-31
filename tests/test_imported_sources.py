"""Offline tests for existing local libraries."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from shijindu.sources import Projects, card_fields, tracker


class MigratedSources(unittest.TestCase):
    def test_nested_tracker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            base = root / "docs/work_tracker"
            (base / "tasks").mkdir(parents=True)
            (base / "active_tasks.yml").write_text('tasks:\n  - id: alpha\n    status: active\n    path: tasks/alpha.md\n')
            f = base / "tasks/alpha.md"
            f.write_text('<!-- item-v1\n{"id":"alpha","status":"active"}\n-->\n| status | paused |')
            record = dict(path=str(root), index=True, index_base="docs")
            with patch("shijindu.sources.folders",return_value={"p":record}):
                rows,issues,_,state = Projects().scan_project("p")
                self.assertEqual((state,issues),("ready",[]))
                self.assertFalse(rows["p/alpha"]["conflict"])
                f.write_text('| status | paused |')
                self.assertTrue(Projects().scan_project("p")[0]["p/alpha"]["conflict"])
            for bad in ("/tmp","../docs","x/.hidden"):
                with self.assertRaises(ValueError):
                    tracker(dict(index_base=bad))

    def test_structured_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            prior=dict(key="alpha",title="Example",links=[],parent="")
            for ident in ("alpha","other"):
                body=dict(id=ident,status="done",closeout=dict(reason="complete"))
                (root/"alpha.md").write_text("<!-- task-v1\n"+json.dumps(body)+"\n-->")
                args=("p",root,str(root),prior,"alpha.md",{})
                if ident=="alpha":
                    self.assertEqual(Projects.archive_ref(*args)["status"],"archived")
                else:
                    with self.assertRaises(ValueError):
                        Projects.archive_ref(*args)

    def test_dated_status(self):
        raw="# Example\n## 2026-01-01 当前处置\n状态为 `done`。\n| status | active |"
        self.assertEqual(card_fields(raw)["status"],"done")

    def test_dated_closeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            prior = dict(key="alpha", title="Example", links=[], parent="")
            def read(text):
                (root/"alpha.md").write_text(text)
                return Projects.archive_ref("sample",root,str(root),prior,"alpha.md",{})
            card = ("# alpha\n\n## Summary\n| 标题 | 示例 |\n| 状态 | done |\n"
                    "## 2025-04-12 结项\n- final_state / current_step: done。完成。\n"
                    "- archive_reason: 核验通过\n## 历史\n| status | active |\n- archive_reason: 旧记录")
            for text in (card,card.replace("状态","status").replace("标题","title").replace("\n","\r\n"),
                         card.replace("done","cancelled").replace(" / current_step","")):
                result = read(text)
                self.assertEqual((result["status"],result["occurred"],result["summary"],result["title"]),
                                 ("archived","2025-04-12","核验通过","示例"))

            for bad in (card.replace("# alpha","# beta"),card.replace("标题 | 示例","id | beta"),
                        card.replace("| done |","| active |"),card.replace(": done",": cancelled"),
                        card.replace("核验通过",""),card.replace("- archive_reason: 核验通过",""),
                        card.replace("04-12","02-30"),card+"\n## Closeout\n",card+"\n## 2025-04-13 结项\n",
                        card.replace("## Summary","## Summary\n| status | done |")):
                with self.assertRaises(ValueError):
                    read(bad)
