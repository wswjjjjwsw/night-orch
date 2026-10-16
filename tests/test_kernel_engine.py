"""kernel.engine 单测（三层树离线跑通 / 多轮 / 强制收束 / resume / 重试耗尽）。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from kernel.cli import offline_responder                     # noqa: E402
from kernel.llm import StubRunner                            # noqa: E402
from kernel.nodes import POST_DONE, POST_PENDING             # noqa: E402
from tests.stub_tree import make_offline                     # noqa: E402


def _run(run_dir, **kw):
    eng, runner, store = make_offline(run_dir, **kw)
    eng.start(run_id="r", input_text="# 上游（桩）问题界定 + 未决 Q1/Q2")
    rc = eng.run()
    return eng, runner, store, rc


class TestOfflineBattery(unittest.TestCase):
    def setUp(self):
        self.run_dir = Path(tempfile.mkdtemp())

    def test_three_layer_tree_and_products(self):
        eng, runner, store, rc = _run(self.run_dir)
        tree = eng.tree
        self.assertEqual(rc, 0)
        self.assertEqual(tree.root().state, POST_DONE)
        roles = {n.role for n in tree.all()}
        self.assertIn("根", roles)
        self.assertIn("规划", roles)
        self.assertIn("执行", roles)
        # 三层：root(0) → 规划(1) → 执行(2)
        execs = [n for n in tree.all() if n.role == "执行"]
        self.assertTrue(execs)
        # 产物
        self.assertTrue(list(store.doc_dir.glob("*.md")))
        self.assertTrue((self.run_dir / "out" / "迭代计划.md").exists())
        self.assertTrue((self.run_dir / "out" / "未决清单.md").exists())
        v = json.loads((self.run_dir / "verdict.json").read_text())
        self.assertEqual(v["root_state"], "完成")
        self.assertTrue(v["ok"])
        # 审计枝（每 3 个挂一次）
        self.assertTrue(any(n.role == "审计" for n in tree.all()))

    def test_audit_attached_for_batch_of_three(self):
        eng, runner, store, rc = _run(self.run_dir)
        audits = [n for n in eng.tree.all() if n.role == "审计"]
        self.assertTrue(audits)
        # 审计枝的父应为某规划（本批 3 个执行）
        for a in audits:
            self.assertIsNotNone(eng.tree.get(a.parent))

    def test_products_nonempty(self):
        eng, runner, store, rc = _run(self.run_dir)
        body = (self.run_dir / "out" / "迭代计划.md").read_text()
        self.assertIn("迭代计划", body)
        self.assertGreater(len(body.strip()), 10)


class TestMultiRoundAndForce(unittest.TestCase):
    def test_force_close_at_max_rounds(self):
        run_dir = Path(tempfile.mkdtemp())

        def remerge(prompt, params):
            if params.get("act") == "merge":
                return json.dumps({"去向": "再派", "reply": "继续",
                                   "未决": [], "下一批要点": ["x"]}, ensure_ascii=False)
            return offline_responder(prompt, params)

        eng, runner, store = make_offline(run_dir, responder=remerge)
        tree = eng.start(run_id="r", input_text="in")
        root = tree.root()
        # 直接把 root 置于「merge 轮、已到 max_rounds」
        root.act = "merge"
        root.round = eng.config.get("根").max_rounds
        root.state = POST_PENDING
        eng.run()
        self.assertEqual(root.state, POST_DONE)
        self.assertIn("_forced", root.result or {})

    def test_episode_plan_then_spawn_then_merge(self):
        run_dir = Path(tempfile.mkdtemp())
        eng, runner, store = make_offline(run_dir)
        eng.start(run_id="r", input_text="in")
        eng.run()
        acts = [r["act"] for r in store.read_jsonl("rounds.jsonl")
                if r["node"] == "root"]
        # root: plan → spawn → merge
        self.assertEqual(acts[:3], ["plan", "spawn", "merge"])
        self.assertEqual(runner.calls[0]["params"]["act"], "plan")


class TestResume(unittest.TestCase):
    def _mtime(self, store):
        return {p.stem: p.stat().st_mtime_ns for p in sorted(store.doc_dir.glob("*.md"))}

    def test_resume_only_failed(self):
        run_dir = Path(tempfile.mkdtemp())
        eng, runner, store, rc = _run(run_dir)
        before = self._mtime(store)
        leaf = next(n for n in eng.tree.all() if n.role == "执行")
        leaf.state = "失败"
        store.save_state(eng.tree.to_state())

        eng2, runner2, store2 = make_offline(run_dir, verbose=True)
        rc2 = eng2.resume()
        after = self._mtime(store2)
        called = [c["params"]["tags"].get("node_id") for c in runner2.calls]
        self.assertEqual(rc2, 0)
        self.assertEqual(called, [leaf.id])                 # 只重跑失败节点
        self.assertNotEqual(before[leaf.id], after[leaf.id])  # 该产物被重写
        for k in before:
            if k != leaf.id:
                self.assertEqual(before[k], after[k])         # 其余 mtime 未变


class TestRetryExhaustion(unittest.TestCase):
    def test_invalid_output_makes_root_fail(self):
        run_dir = Path(tempfile.mkdtemp())
        eng, runner, store = make_offline(run_dir, responder=lambda p, q: "不是 JSON")
        eng.start(run_id="r", input_text="in")
        rc = eng.run()
        self.assertEqual(rc, 1)
        self.assertEqual(eng.tree.root().state, "失败")
        self.assertTrue(any(e.get("event") == "node_failed"
                            for e in store.read_jsonl("violations.jsonl")))


if __name__ == "__main__":
    unittest.main()
