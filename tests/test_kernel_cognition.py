"""tests.test_kernel_cognition —— 最小合同 / 重复派发复用 / 叶预算 / 事实暴露集。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.contracts import tree as contract  # noqa: E402
from design_system.kernel.actions.acts import Acts, Tree
from design_system.kernel.budget.leaf_budget import LeafBudget, LeafLimits  # noqa: E402
from design_system.entrypoints.cli.tree import offline_responder  # noqa: E402
from design_system.contracts.roles import Config  # noqa: E402
from design_system.infrastructure.storage.facts import FactLedger  # noqa: E402
from design_system.kernel.lifecycle.nodes import Node, POST_DONE  # noqa: E402
from design_system.infrastructure.storage.tree_store import Store  # noqa: E402
from design_system.infrastructure.config.roles_loader import load_roles
from tests.stub_tree import make_offline  # noqa: E402


class TestMinimalSpawn(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name))
        self.acts = Acts(load_roles(ROOT / "config" / "roles.yaml"), self.store)
        self.tree = Tree(run_id="r")
        self.root = Node(id="root", role="根", auth="all")
        self.tree.add(self.root)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_合同接受最小子定义(self):
        r = contract.check("spawn", {"children": [
            {"目标": "写 A", "gap": "G1", "期望": "有 A 的正文"}]}, may_spawn=True)
        self.assertTrue(r.ok, r.violations)

    def test_合同缺期望被拒(self):
        r = contract.check("spawn", {"children": [{"目标": "写 A"}]}, may_spawn=True)
        self.assertFalse(r.ok)
        self.assertTrue(any("期望" in v for v in r.violations))

    def test_最小子定义由harness生成机械字段(self):
        out = self.acts.spawn(self.root, {"children": [
            {"目标": "写 A", "gap": "G1", "期望": "有 A 的正文"}]},
            self.tree, batch=1)
        self.assertEqual(len(out.created), 1)
        child = self.tree.get(out.created[0])
        self.assertEqual(child.role, "执行")
        self.assertEqual(child.merge.get("goal"), "写 A")
        self.assertEqual(child.merge.get("gap"), "G1")
        self.assertIn("# 任务目标", child.context)
        self.assertIn("# 关联 Gap", child.context)
        self.assertEqual(child.验收标准, "有 A 的正文")
        self.assertEqual(child.auth, "all")
        self.assertFalse(child.judge.get("chars_min"))   # 不默认把长度当质量证据

    def test_同轮相同逻辑派发只建一个(self):
        out = self.acts.spawn(self.root, {"children": [
            {"目标": "写 A", "gap": "G1", "期望": "x"},
            {"目标": "写 A", "gap": "G1", "期望": "x"}]},
            self.tree, batch=1)
        self.assertEqual(len(out.created), 1)
        self.assertEqual(out.reused, [out.created[0]])

    def test_求解叶预算触顶停止派发(self):
        self.tree.add(Node(id="root.e0", parent="root", role="执行", state="完成", batch=1))
        self.acts.leaf_budget = LeafBudget(LeafLimits(solve=1, probe=2, review=1))
        out = self.acts.spawn(self.root, {"children": [
            {"目标": "写 B", "期望": "y"}]}, self.tree, batch=2)
        self.assertEqual(out.created, [])
        self.assertEqual(out.dropped, 1)
        self.assertTrue(any(v.gate == "leaf_budget" for v in self.acts.violations.all()))
        counts = self.acts.leaf_budget.counts(self.tree)
        self.assertGreaterEqual(counts["solve"], 1)


class TestZeroLeafDelivery(unittest.TestCase):
    def test_根选择直接交付时不再扩树(self):
        run_dir = Path(tempfile.mkdtemp())

        def responder(prompt: str, params: dict) -> str:
            act = params.get("act")
            if act == "plan":
                return json.dumps({"要点": ["直接写"], "直接交付": True},
                                  ensure_ascii=False)
            if act == "leaf":
                return json.dumps({"reply": "# 结论\n\n这是一份不需要分治的完整正文。",
                                   "未决": []}, ensure_ascii=False)
            return offline_responder(prompt, params)

        eng, runner, store = make_offline(run_dir, responder=responder)
        tree = eng.start(run_id="r", input_text="小任务")
        rc = eng.run()
        self.assertEqual(rc, 0)
        self.assertEqual(tree.root().state, POST_DONE)
        self.assertEqual(len(tree.children("root")), 0)      # 零叶
        body = (run_dir / "out" / "迭代计划.md").read_text(encoding="utf-8")
        self.assertIn("不需要分治", body)


class TestFacts(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name))
        self.facts = FactLedger(self.store)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_版本递增与历史保留(self):
        a = self.facts.add("f1", "材料 A 的原文", source="src-1.md")
        b = self.facts.add("f1", "材料 A 的修订", source="src-1.md")
        self.assertEqual(a["version"], 1)
        self.assertEqual(b["version"], 2)
        self.assertEqual(self.facts.current()["f1"]["version"], 2)
        self.assertEqual(len(self.facts.events()), 2)

    def test_epoch与变更交集(self):
        self.facts.add("f1", "v1")
        epoch0 = self.facts.epoch()
        self.facts.add("f2", "v1")
        changed = self.facts.changed_since(epoch0)
        self.assertEqual([r["id"] for r in changed], ["f2"])
        exp = self.facts.expose("root", "merge", epoch0)
        self.assertEqual(exp["facts"]["f1"], 1)
        self.assertEqual(self.facts.last_exposure("root")["epoch"], epoch0)

    def test_render带版本与来源(self):
        self.facts.add("f1", "内容", source="src.md")
        text = self.facts.render()
        self.assertIn("f1 v1", text)
        self.assertIn("src.md", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
