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

from orch.decl import Decl  # noqa: E402
from orch.leo import (  # noqa: E402
    DELIVER_REVIEW_STAGES, DryLeoRunner, Leo)
from orch.orchestrator import RC_OK, Orchestrator, OrchConfig  # noqa: E402
from tests.stub_llaat import StubLlaat  # noqa: E402

STAGES = ROOT / "stages.yaml"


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
        v = leo.review_prompt_change("diff --git a/prompts/00-scope.md ...",
                                     paths=["prompts/00-scope.md"])
        self.assertEqual(v.kind, "prompt_change")
        call = stub.calls[-1]
        self.assertEqual(call["kind"], "prompt_change")
        self.assertIn("prompts/00-scope.md", call["prompt"])
        self.assertIn("视同代码改动", call["prompt"])

    def test_非json回吐_判需修改_不静默通过(self):
        class BadRunner:
            def run(self, prompt, *, kind, stage=None):
                return "I think it's fine"           # 不是 JSON

        leo = Leo(self.d, runner=BadRunner())
        v = leo.final_review(10)
        self.assertEqual(v.verdict, "需修改")
        self.assertEqual(v.must_fix[0]["id"], "L-shape")


class TestLeoWiredInOrchestrator(unittest.TestCase):
    """★ A4·接到调用点：离线全链里交付层 ⑧/⑩ 确实被 leo-profile 调起。"""

    def setUp(self):
        self.req = "t05leo-" + uuid.uuid4().hex[:8]
        self.staging = ROOT / "staging" / self.req

    def tearDown(self):
        os.environ.pop("ORCH_TREE_OFFLINE", None)
        shutil.rmtree(self.staging, ignore_errors=True)

    def test_交付层_leo终审被调起(self):
        os.environ["ORCH_TREE_OFFLINE"] = "1"
        decl = Decl.load(STAGES)
        stub_leo = StubLeoRunner()
        leo = Leo(self.staging, runner=stub_leo)          # 注入桩 runner
        orch = Orchestrator(decl, ROOT, StubLlaat(), OrchConfig(), leo=leo)
        rc = orch.run(self.req)
        self.assertEqual(rc, RC_OK)
        stages_called = [c["stage"] for c in stub_leo.calls]
        # ⑧ 与 ⑩ 都该被调起（交付层判者）
        self.assertIn(8, stages_called)
        self.assertIn(10, stages_called)
        self.assertEqual(set(DELIVER_REVIEW_STAGES) & set(stages_called),
                         {8, 10})


if __name__ == "__main__":
    unittest.main(verbosity=2)
