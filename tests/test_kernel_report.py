"""kernel.report 单测（收拢文档 / 未决清单 / verdict / 落盘）。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.kernel.actions.acts import Tree                       # noqa: E402
from design_system.kernel.lifecycle.nodes import Node, POST_DONE           # noqa: E402
from design_system.kernel.lifecycle.report import Report                   # noqa: E402
from design_system.infrastructure.storage.tree_store import Store                     # noqa: E402


class TestReport(unittest.TestCase):
    def setUp(self):
        self.run_dir = Path(tempfile.mkdtemp())
        self.store = Store(self.run_dir)
        self.store.ensure_dirs()
        self.report = Report(self.store)
        self.tree = Tree(run_id="r")
        self.tree.add(Node(id="root", role="根", state=POST_DONE,
                           result={"去向": "收束"}, reply="根收拢", batch=0))
        self.tree.add(Node(id="root.c1.0", parent="root", role="执行", batch=1,
                           reply="执行回话",
                           未决=[{"type": "缺信息", "what": "Q1", "why": "缺"}]))

    def test_assemble_plan_has_sections(self):
        text = self.report.assemble_plan(self.tree)
        self.assertIn("迭代计划", text)
        self.assertIn("root.c1.0", text)

    def test_pending_list(self):
        text = self.report.pending_list(self.tree)
        self.assertIn("未决清单", text)
        self.assertIn("Q1", text)

    def test_verdict_keys(self):
        v = self.report.verdict(self.tree, exit_class="完成",
                                produces_rel="out/迭代计划.md",
                                pending_rel="out/未决清单.md")
        self.assertTrue(v["ok"])
        self.assertEqual(v["verdict"], "通过")
        self.assertEqual(v["root_state"], "完成")

    def test_verdict_coverage_ignores_failed_nodes(self):
        self.tree.root().result = {"work_packages": [
            {"id": "WP1", "title": "字段定义", "required_sections": ["s"]},
        ]}
        self.tree.add(Node(id="root.c1.1", parent="root", role="执行",
                           state="失败", batch=1, merge={"wp": "WP1"},
                           result={"失败": "字数不够", "机械模板": True}))
        v = self.report.verdict(self.tree, exit_class="完成",
                                produces_rel="out/迭代计划.md",
                                pending_rel="out/未决清单.md")
        self.assertEqual(v["wbs_total"], 1)
        self.assertEqual(v["wbs_covered"], 0)
        self.assertEqual(v["uncovered_wps"], ["WP1"])

    def test_write_all(self):
        self.store.append_jsonl("rounds.jsonl",
                                {"node": "root", "role": "根", "act": "merge",
                                 "seconds": 1.0, "chars": 10, "exit_class": "完成"})
        v = self.report.write_all(self.tree, produces_rel="out/迭代计划.md",
                                  pending_rel="out/未决清单.md", exit_class="完成")
        self.assertTrue((self.run_dir / "out" / "迭代计划.md").exists())
        self.assertTrue((self.run_dir / "out" / "未决清单.md").exists())
        self.assertTrue((self.run_dir / "out" / "单价表.md").exists())
        vpath = self.run_dir / "verdict.json"
        self.assertTrue(vpath.exists())
        self.assertEqual(json.loads(vpath.read_text())["run_id"], "r")


if __name__ == "__main__":
    unittest.main()
