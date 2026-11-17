"""kernel.engine 单测（三层树离线跑通 / 多轮 / 强制收束 / resume / 重试耗尽）。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.entrypoints.cli.tree import offline_responder                     # noqa: E402
from design_system.infrastructure.execution.model_gateway import StubRunner                            # noqa: E402
from design_system.kernel.lifecycle.nodes import Node, POST_DONE, POST_PENDING      # noqa: E402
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


class TestReviewScope(unittest.TestCase):
    """审核 must_fix 的作用域：第一个 WP 是负责方，别的 WP 不许代劳。"""

    def setUp(self):
        self.run_dir = Path(tempfile.mkdtemp())

    def _eng(self):
        eng, _, _ = make_offline(self.run_dir)
        eng.start(run_id="t")
        return eng

    def _review(self):
        return json.dumps({
            "must_fix": [{
                "id": "R1",
                "title": "WP1.2 的 TTL 过期判定必须与 WP1.1 的 key 规则共用同一套 CacheEntry 字段",
                "where": "src-01.md:10-16",
            }]
        }, ensure_ascii=False)

    def test_review_scope_owner_is_first_wp(self):
        eng = self._eng()
        eng._set_review(self._review())
        self.assertEqual(eng.rework_wps, {"WP1"})
        self.assertEqual(eng.review_scopes[0][1], "WP1.2")

    def test_plan_context_scopes_constraint_and_shows_own_sections(self):
        eng = self._eng()
        eng._set_review(self._review())
        root = eng.tree.root()
        root.result = {"work_packages": [
            {"id": "WP1.1", "required_sections": ["字段定义", "key 算法"]},
            {"id": "WP1.2", "required_sections": ["过期判定", "过期后行为"]},
        ]}
        foreign = Node(id="root.c2.0", parent="root", role="规划",
                       merge={"wp": "WP1.1", "summary": "字段与 key"})
        owner = Node(id="root.c2.1", parent="root", role="规划",
                     merge={"wp": "WP1.2", "summary": "TTL 判定"})
        eng.tree.add(foreign)
        eng.tree.add(owner)

        ctx_foreign = eng._context(eng.tree, foreign, "plan")
        ctx_owner = eng._context(eng.tree, owner, "plan")

        self.assertIn("[负责方 WP1.2；不属于你的 WP]", ctx_foreign)
        self.assertIn("[你负责]", ctx_owner)

        own_foreign = ctx_foreign.split("# 本 WP 的 required_sections")[1].split("# 你要做的")[0]
        self.assertIn("字段定义", own_foreign)
        self.assertNotIn("过期判定", own_foreign)

        own_owner = ctx_owner.split("# 本 WP 的 required_sections")[1].split("# 你要做的")[0]
        self.assertIn("过期判定", own_owner)
        self.assertNotIn("字段定义", own_owner)
