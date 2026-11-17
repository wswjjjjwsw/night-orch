"""tests.test_service —— 公开入口 submit/status/advance 的端到端合同（离线）。

使用桩 LLAAT + 临时 stages.yaml；不起任何外部进程。
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.contracts.design import (  # noqa: E402
    DELIVERY_DEGRADED, DELIVERY_VERIFIED, EXEC_FINISHED, EXEC_READY,
    DesignRequest)
from design_system.orchestration.stages.orchestrator import OrchConfig  # noqa: E402
from design_system.entrypoints.integration.service import DesignService, RunNotFound, ServiceConfig, ServiceError  # noqa: E402
from tests.stub_llaat import StubLlaat  # noqa: E402

STAGES_TMPL = """version: 1
delivery: []
stages:
  - n: 0
    name: 环节甲
    form: node
    covers: [0]
    prompt: prompts/orchestration/00-scope.md
    artifact: 00-甲.md
    gate: stage-filled
    l3: []
    inputs: []
  - n: 1
    name: 环节乙
    form: node
    covers: [1]
    prompt: prompts/orchestration/01-requirements.md
    artifact: 01-乙.md
    gate: stage-filled
    l3: []
    inputs: []
"""


class TestService(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name) / "ws"
        self.stages = Path(self.tmp.name) / "stages.yaml"
        self.stages.write_text(STAGES_TMPL, encoding="utf-8")
        self.stub = StubLlaat()
        self.svc = DesignService(
            ServiceConfig(workspace=self.ws, stages_path=self.stages),
            self.stub, orch_config=OrchConfig(max_rework=0, max_env_retry=0))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _req(self, **kw):
        base = dict(request_id="req-1", goal="做一个测试设计")
        base.update(kw)
        return DesignRequest(**base)

    def test_提交并推进到可消费终态(self):
        res = self.svc.submit(self._req())
        self.assertEqual(res.execution, EXEC_FINISHED)
        self.assertEqual(res.delivery, DELIVERY_VERIFIED)
        self.assertEqual(res.manifest is not None, True)
        self.assertEqual(len(res.manifest.artifacts), 2)
        for a in res.manifest.artifacts:
            self.assertTrue(Path(a.ref).exists(), a)
            self.assertEqual(len(a.digest), 64)
        self.assertEqual(len(self.stub.calls), 2)

    def test_重复提交只生成一个run(self):
        a = self.svc.submit(self._req())
        calls = len(self.stub.calls)
        b = self.svc.submit(self._req())
        self.assertEqual(a.run_id, b.run_id)
        self.assertEqual(len(self.stub.calls), calls)      # 不再调用模型

    def test_同ID不同内容冲突(self):
        self.svc.submit(self._req())
        from design_system.infrastructure.storage.registry import RequestConflict
        with self.assertRaises(RequestConflict):
            self.svc.submit(self._req(goal="另一个目标"))

    def test_先登记后推进(self):
        r = self.svc.submit(self._req(), advance=False)
        self.assertEqual(r.execution, EXEC_READY)
        self.assertEqual(len(self.stub.calls), 0)
        r2 = self.svc.advance(r.run_id)
        self.assertEqual(r2.execution, EXEC_FINISHED)
        self.assertEqual(r2.run_id, r.run_id)

    def test_预算触顶停止派发并降级(self):
        res = self.svc.submit(self._req(
            request_id="req-budget", params={"budget_exploration_calls": 1}))
        self.assertEqual(res.execution, EXEC_FINISHED)
        self.assertEqual(res.delivery, DELIVERY_DEGRADED)
        self.assertEqual(len(self.stub.calls), 1)
        self.assertEqual(res.budget["exploration"]["used"], 1)
        self.assertEqual(res.budget["convergence"]["used"], 0)
        self.assertTrue(any(i.reason == "partial" for i in res.open_items))

    def test_已闭合run不再推进(self):
        a = self.svc.submit(self._req())
        calls = len(self.stub.calls)
        b = self.svc.advance(a.run_id)
        self.assertEqual(b.execution, EXEC_FINISHED)
        self.assertEqual(len(self.stub.calls), calls)

    def test_status不依赖私有文件(self):
        a = self.svc.submit(self._req())
        run_dir = self.ws / "design-runs" / a.run_id
        (run_dir / "ledger.jsonl").unlink()
        for p in (run_dir / "out").glob("*"):
            p.unlink()
        res = self.svc.status(a.run_id)
        self.assertEqual(res.execution, EXEC_FINISHED)
        self.assertEqual(res.delivery, DELIVERY_VERIFIED)
        self.assertEqual(len(res.manifest.artifacts), 2)

    def test_配置漂移拒绝恢复(self):
        r = self.svc.submit(self._req(), advance=False)
        self.stages.write_text(STAGES_TMPL.replace("环节甲", "漂移后"), encoding="utf-8")
        with self.assertRaises(ServiceError):
            self.svc.advance(r.run_id)

    def test_未知run(self):
        with self.assertRaises(RunNotFound):
            self.svc.status("run-nope")

    def test_status_json可序列化(self):
        a = self.svc.submit(self._req())
        obj = a.to_obj()
        text = json.dumps(obj, ensure_ascii=False)
        self.assertIn("manifest", text)
        self.assertNotIn("ledger", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
