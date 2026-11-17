"""tests.test_node_exec_env —— node_exec 的环境类失败归类（§2.9）。

点火的 shell 走的就是 node_exec；LLAAT 不可达时必须是**受控的 StageResult（rc=3 环境）**，
**不是**裸 traceback / rc=1。这条守设计（§2.9），不改设计。
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.infrastructure.execution.claude import DryLauncher  # noqa: E402
from design_system.infrastructure.execution.llaat import LlaatError, LlaatUnreachable  # noqa: E402
from design_system.contracts.stages import Decl  # noqa: E402
from design_system.orchestration.stages.executor import (  # noqa: E402
    EXIT_ENV, EXIT_SHAPE, ST_ENV, ST_REWORK, StageContext)
from design_system.infrastructure.execution.node_exec import NodeExecutor  # noqa: E402
from design_system.orchestration.stages.orchestrator import RC_ENV, Orchestrator, OrchConfig  # noqa: E402
from design_system.infrastructure.process.stage_rescue import StageRescue  # noqa: E402
from design_system.infrastructure.storage.stages_loader import load_stages
from tests.orchkit import make_orchestrator

STAGES = ROOT / "config" / "stages.yaml"


class _RaisingClient:
    """submit_agent / wait 一律抛指定异常（模拟 LLAAT 不可达 / 拒收）。"""
    def __init__(self, exc):
        self.exc = exc

    def submit_agent(self, *a, **k):
        raise self.exc

    def wait(self, *a, **k):
        raise self.exc


class TestNodeExecEnvClass(unittest.TestCase):
    def setUp(self):
        self.decl = load_stages(STAGES)
        self.staging = Path(tempfile.mkdtemp(prefix="t05-env-")) / "staging" / "req"
        self.staging.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(Path(self.staging).parent.parent, ignore_errors=True)

    def _ctx(self, client):
        return StageContext(req_id="req", root=ROOT, staging_dir=self.staging,
                            decl=self.decl, client=client)

    def test_不可达_归环境_rc3(self):
        res = NodeExecutor().run(self.decl.get(-1),
                                 self._ctx(_RaisingClient(LlaatUnreachable("conn refused"))))
        self.assertEqual(res.status, ST_ENV)
        self.assertEqual(res.exit_class, EXIT_ENV)
        self.assertIn("不可达", res.notes)

    def test_拒收_归形状(self):
        res = NodeExecutor().run(self.decl.get(-1),
                                 self._ctx(_RaisingClient(LlaatError("judge 不合规"))))
        self.assertEqual(res.status, ST_REWORK)
        self.assertEqual(res.exit_class, EXIT_SHAPE)

    def test_编排层_不可达_返回_rc3_不裸崩(self):
        req = "env-" + uuid.uuid4().hex[:8]
        staging = ROOT / "staging" / req
        try:
            # ★ 2026-10-18 现场：本用例走的是**生产装配**（Orchestrator._ensure_helpers），
            #   环境类耗尽会触发救火 hook ⇒ 不注入就会**真拉 claude**：
            #   测试套件卡住 1800s、耗额度，staging 现场留在仓库里（env-<uuid8>）。
            #   ⇒ env 类用例一律注入 DryLauncher（与 test_rerun / test_orchestrator 同口径）。
            rescue = StageRescue(staging, launcher=DryLauncher())
            orch = make_orchestrator(self.decl, ROOT, _RaisingClient(LlaatUnreachable("down")),
                                OrchConfig(max_env_retry=0), rescue=rescue)
            rc = orch.run(req)
            self.assertEqual(rc, RC_ENV)          # 环境不可用 ⇒ 3（而非裸 traceback/1）

            # 自证：救火只「停住」，没有真拉（rescue.jsonl 无 launched / claude_done）
            events = [json.loads(l)["event"]
                      for l in (staging / "rescue.jsonl").read_text(encoding="utf-8").splitlines()
                      if l.strip()]
            self.assertIn("stop", events)
            self.assertNotIn("launched", events)
            self.assertNotIn("claude_done", events)
        finally:
            shutil.rmtree(staging, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
