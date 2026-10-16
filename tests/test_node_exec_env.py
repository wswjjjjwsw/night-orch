"""tests.test_node_exec_env —— node_exec 的环境类失败归类（§2.9）。

点火的 shell 走的就是 node_exec；LLAAT 不可达时必须是**受控的 StageResult（rc=3 环境）**，
**不是**裸 traceback / rc=1。这条守设计（§2.9），不改设计。
"""
from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from common.llaat import LlaatError, LlaatUnreachable  # noqa: E402
from orch.decl import Decl  # noqa: E402
from orch.executor import (  # noqa: E402
    EXIT_ENV, EXIT_SHAPE, ST_ENV, ST_REWORK, StageContext)
from orch.node_exec import NodeExecutor  # noqa: E402
from orch.orchestrator import RC_ENV, Orchestrator, OrchConfig  # noqa: E402

STAGES = ROOT / "stages.yaml"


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
        self.decl = Decl.load(STAGES)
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
            orch = Orchestrator(self.decl, ROOT, _RaisingClient(LlaatUnreachable("down")),
                                OrchConfig(max_env_retry=0))
            rc = orch.run(req)
            self.assertEqual(rc, RC_ENV)          # 环境不可用 ⇒ 3（而非裸 traceback/1）
        finally:
            shutil.rmtree(staging, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
