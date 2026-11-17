"""tests.test_orch_leo —— A4 leo-profile 终审：接到调用点 + 注入内容正确（★ 桩 runner）。"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.contracts.stages import Decl  # noqa: E402
from design_system.infrastructure.execution.leo import (  # noqa: E402
    DELIVER_REVIEW_STAGES, DryLeoRunner, Leo, collect_prompt_inputs)
from design_system.orchestration.stages.orchestrator import RC_OK, Orchestrator, OrchConfig  # noqa: E402
from design_system.infrastructure.storage.stages_loader import load_stages
from tests.stub_llaat import StubLlaat  # noqa: E402
from tests.orchkit import make_orchestrator

STAGES = ROOT / "config" / "stages.yaml"


class StubLeoRunner:
    """桩 runner：记录每次注入 + 回预置 verdict（不起任何进程）。"""

    def __init__(self, verdict: str = "通过",
                 must_fix: Optional[List[Dict[str, Any]]] = None) -> None:
        self.verdict = verdict
        self.must_fix = list(must_fix or [])
        self.calls: List[Dict[str, Any]] = []

    def run(self, prompt: str, *, kind: str, stage: Optional[int] = None) -> str:
        self.calls.append({"prompt": prompt, "kind": kind, "stage": stage})
        return json.dumps({"verdict": self.verdict, "must_fix": self.must_fix},
                          ensure_ascii=False)


class TestLeoUnit(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def test_默认_dry(self):
        leo = Leo(self.d)
        self.assertIsInstance(leo.runner, DryLeoRunner)
        v = leo.final_review(8, artifact_text="x")
        self.assertEqual(v.verdict, "通过")
        self.assertTrue(v.dry)

    def test_final_review_被调起_注入内容正确(self):
        (self.d / "review-08.json").write_text('{"verdict": "通过"}', encoding="utf-8")
        stub = StubLeoRunner(verdict="需修改",
                             must_fix=[{"id": "L1", "title": "t", "where": "w", "stage": 3}])
        leo = Leo(self.d, runner=stub)
        v = leo.final_review(8, artifact_path=self.d / "review-08.json")
        self.assertEqual(v.verdict, "需修改")
        self.assertEqual(v.must_fix[0]["stage"], 3)
        call = stub.calls[-1]
        self.assertEqual(call["kind"], "final_review")
        self.assertEqual(call["stage"], 8)
        # 注入内容正确：含环节号 / 产物正文 / 外部判者身份 / 回吐格式
        self.assertIn("n=8", call["prompt"])
        self.assertIn("review-08.json", call["prompt"])
        self.assertIn("外部终审判者", call["prompt"])
        self.assertIn("verdict", call["prompt"])
        # 记账
        log = leo.read_log()
        self.assertTrue(log)
        self.assertEqual(log[-1]["kind"], "final_review")

    def test_prompt改动审核(self):
        stub = StubLeoRunner()
        leo = Leo(self.d, runner=stub)
        v = leo.review_prompt_change("diff --git a/prompts/orchestration/00-scope.md ...",
                                     paths=["prompts/orchestration/00-scope.md"])
        self.assertEqual(v.kind, "prompt_change")
        call = stub.calls[-1]
        self.assertEqual(call["kind"], "prompt_change")
        self.assertIn("prompts/orchestration/00-scope.md", call["prompt"])
        self.assertIn("视同代码改动", call["prompt"])

    def test_非json回吐_判需修改_不静默通过(self):
        class BadRunner:
            def run(self, prompt, *, kind, stage=None):
                return "I think it's fine"           # 不是 JSON

        leo = Leo(self.d, runner=BadRunner())
        v = leo.final_review(10)
        self.assertEqual(v.verdict, "需修改")
        self.assertEqual(v.must_fix[0]["id"], "L-shape")

    def test_prompt改动审核_基线比对(self):
        """guard_prompt_changes：首轮记基线不审；改动后真调 review_prompt_change 并记账。"""
        pf = self.d / "00-scope.md"
        pf.write_text("v1 正文", encoding="utf-8")
        stub = StubLeoRunner()
        leo = Leo(self.d, runner=stub)
        self.assertIsNone(leo.guard_prompt_changes([pf]))       # 首轮：无既有基线 ⇒ 不审
        self.assertEqual([c for c in stub.calls if c["kind"] == "prompt_change"], [])
        pf.write_text("v2 改过的正文", encoding="utf-8")
        v = leo.guard_prompt_changes([pf])                      # 有改动 ⇒ 真审
        self.assertIsNotNone(v)
        self.assertEqual(v.kind, "prompt_change")
        self.assertEqual(stub.calls[-1]["kind"], "prompt_change")
        self.assertTrue(any(r.get("kind") == "prompt_change" for r in leo.read_log()))


class TestLeoWiredInmake_orchestrator(unittest.TestCase):
    """★ A4·接到调用点：离线全链里交付层 ⑧/⑩ 确实被 leo-profile 调起。"""

    def setUp(self):
        self.req = "t05leo-" + uuid.uuid4().hex[:8]
        self.staging = ROOT / "staging" / self.req

    def tearDown(self):
        os.environ.pop("ORCH_TREE_OFFLINE", None)
        shutil.rmtree(self.staging, ignore_errors=True)

    def test_交付层_leo终审被调起(self):
        os.environ["ORCH_TREE_OFFLINE"] = "1"
        decl = load_stages(STAGES)
        stub_leo = StubLeoRunner()
        leo = Leo(self.staging, runner=stub_leo)          # 注入桩 runner
        orch = make_orchestrator(decl, ROOT, StubLlaat(), OrchConfig(), leo=leo)
        rc = orch.run(self.req)
        self.assertEqual(rc, RC_OK)
        stages_called = [c["stage"] for c in stub_leo.calls]
        # ⑧ 与 ⑩ 都该被调起（交付层判者）
        self.assertIn(8, stages_called)
        self.assertIn(10, stages_called)
        self.assertEqual(set(DELIVER_REVIEW_STAGES) & set(stages_called),
                         {8, 10})


class TestLeoProdWiring(unittest.TestCase):
    """D3: 生产装配默认注入 LlaatLeoRunner(非 dry); review_prompt_change 有真实调用点。"""

    def setUp(self) -> None:
        self.req = "leowire-" + uuid.uuid4().hex[:8]
        self.staging = ROOT / "staging" / self.req

    def tearDown(self):
        os.environ.pop("ORCH_TREE_OFFLINE", None)
        shutil.rmtree(self.staging, ignore_errors=True)

    def _one_stage_decl(self) -> Decl:
        return Decl.from_dict({"version": 1, "delivery": [], "stages": [
            {"n": 0, "name": "x", "form": "node", "covers": [0],
             "prompt": "prompts/orchestration/00-scope.md", "artifact": "a.md",
             "gate": "stage-close", "l3": []}]})

    def test_装配默认_llaat_非dry(self):
        decl = self._one_stage_decl()
        orch = make_orchestrator(decl, ROOT, StubLlaat(), OrchConfig())   # 不注入 leo
        self.staging.mkdir(parents=True, exist_ok=True)
        orch._ensure_helpers(self.staging)
        d = orch.leo.describe()
        self.assertEqual(d["runner"]["runner"], "llaat")             # 生产默认: llaat
        self.assertFalse(d["runner"]["dry"])                         # 非 dry
        self.assertEqual(d["runner"]["agent"], "leo-profile")

    def test_prompt改动_由编排器真实调起(self):
        decl = load_stages(STAGES)                                     # 全链(prompt 输入齐全)
        stub_leo = StubLeoRunner()
        leo = Leo(self.staging, runner=stub_leo)
        orch = make_orchestrator(decl, ROOT, StubLlaat(), OrchConfig(), leo=leo)
        self.staging.mkdir(parents=True, exist_ok=True)
        orch._ensure_helpers(self.staging)
        # 预置旧基线: 把全部输入的 sha 写成错的, 下次即判有改动
        inputs = collect_prompt_inputs(decl, ROOT)
        manifest = {str(p): {"sha": "deadbeef", "text": "old"} for p in inputs}
        (self.staging / ".prompt-manifest.json").write_text(
            json.dumps({"files": manifest}, ensure_ascii=False), encoding="utf-8")
        orch._guard_prompt_changes(self.staging)                     # 真实调用点
        self.assertIn("prompt_change", [c["kind"] for c in stub_leo.calls])
        self.assertTrue(any(r.get("kind") == "prompt_change" for r in leo.read_log()))

    def test_无改动_不审(self):
        decl = load_stages(STAGES)
        stub_leo = StubLeoRunner()
        leo = Leo(self.staging, runner=stub_leo)
        orch = make_orchestrator(decl, ROOT, StubLlaat(), OrchConfig(), leo=leo)
        self.staging.mkdir(parents=True, exist_ok=True)
        orch._ensure_helpers(self.staging)
        orch._guard_prompt_changes(self.staging)                      # 首轮: 记基线, 不审
        self.assertEqual(stub_leo.calls, [])
        orch._guard_prompt_changes(self.staging)                      # 无改动: 仍不审
        self.assertEqual([c for c in stub_leo.calls if c["kind"] == "prompt_change"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
