"""kernel.audit 单测（每 3 挂一次 / 只数非审计 / 全量终审 / D10 快照）。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.kernel.actions.acts import Tree                       # noqa: E402
from design_system.cognition.review.audit import Audit                     # noqa: E402
from design_system.kernel.lifecycle.nodes import Node                      # noqa: E402
from design_system.infrastructure.storage.tree_store import Store                     # noqa: E402


def _tree_with_children(n_children: int, roles=None) -> Tree:
    t = Tree(run_id="r")
    t.add(Node(id="root", role="根"))
    roles = roles or ["执行"] * n_children
    for i, r in enumerate(roles):
        t.add(Node(id="root.c1.%d" % i, parent="root", role=r, batch=1))
    return t


class TestAudit(unittest.TestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()))
        self.store.ensure_dirs()
        self.audit = Audit(self.store)

    def test_due(self):
        self.assertFalse(self.audit.due(0))
        self.assertFalse(self.audit.due(1))
        self.assertFalse(self.audit.due(2))
        self.assertTrue(self.audit.due(3))
        self.assertTrue(self.audit.due(6))

    def test_count_excludes_audit(self):
        t = _tree_with_children(3, roles=["执行", "执行", "审计"])
        kids = t.children("root")
        self.assertEqual(self.audit.count_auditable(kids), 2)

    def test_attach_creates_readonly_branch(self):
        t = _tree_with_children(3)
        a = self.audit.attach(t.root(), t, batch=1, brothers=t.children("root"))
        self.assertIsNotNone(a)
        self.assertEqual(a.role, "审计")
        self.assertEqual(a.parent, "root")
        # 再次 attach 幂等（不重复挂）
        self.assertIsNone(self.audit.attach(t.root(), t, batch=1, brothers=t.children("root")))
        events = self.store.read_jsonl("audit.jsonl")
        self.assertEqual(events[0]["event"], "attach")

    def test_full_review_no_blocker(self):
        t = _tree_with_children(3)
        rec = self.audit.full_review(t)
        self.assertFalse(rec["blocker"])

    def test_full_review_failed_is_finding_not_blocker(self):
        # ★ 2026-10-18 改口径：失败节点记「未审」finding，不阻塞父收拢（76 §5.1）。
        t = _tree_with_children(1)
        t.get("root.c1.0").state = "失败"
        rec = self.audit.full_review(t)
        self.assertFalse(rec["blocker"])
        self.assertTrue(any("失败" in f for f in rec["findings"]))

    def test_shape_snapshot(self):
        t = _tree_with_children(3)
        snap = self.audit.shape_snapshot(t)
        self.assertEqual(snap["nodes"], 4)
        self.assertEqual(snap["max_width"], 3)
        self.assertEqual(snap["max_depth"], 1)

    def test_over_suggestion(self):
        t = Tree(run_id="r")
        t.add(Node(id="root", role="根"))
        for i in range(10):     # 宽度 10 > 建议 9
            t.add(Node(id="root.c1.%d" % i, parent="root", role="执行", batch=1))
        over = self.audit.over_suggestion(t)
        self.assertIsNotNone(over)
        self.assertIn("宽度", over["超的是"])


if __name__ == "__main__":
    unittest.main()
