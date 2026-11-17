"""tests.test_rerun —— 断点重跑：只重跑失败环节，已验证产物保留（mtime 不变）。"""
from __future__ import annotations

import os
import shutil
import sys
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.infrastructure.execution.claude import DryLauncher  # noqa: E402
from design_system.contracts.stages import Decl  # noqa: E402
from design_system.infrastructure.journal.stage_ledger import Ledger, ST_VERIFIED  # noqa: E402
from design_system.orchestration.stages.orchestrator import RC_ENV, RC_OK, Orchestrator, OrchConfig  # noqa: E402
from design_system.infrastructure.process.stage_rescue import StageRescue  # noqa: E402
from design_system.entrypoints.integration.rerun import plan_rerun, rerun  # noqa: E402
from design_system.infrastructure.storage.stages_loader import load_stages
from tests.stub_llaat import StubLlaat  # noqa: E402
from tests.orchkit import make_orchestrator

# 合成 decl：主推进域 [-1,0,1,2] 全是 node（无 tree），delivery 空 ⇒ rerun 能干净收口
RAW = {"version": 1, "delivery": [], "stages": [
    {"n": -1, "name": "入口SOP", "form": "node", "covers": [-1],
     "prompt": "prompts/-1-entry.md", "artifact": "ENTRY.md", "gate": "entry-check", "l3": []},
    {"n": 0, "name": "问题界定", "form": "node", "covers": [0],
     "prompt": "prompts/orchestration/00-scope.md", "artifact": "00-问题界定.md", "gate": "stage-close", "l3": []},
    {"n": 1, "name": "需求结构化", "form": "node", "covers": [1],
     "prompt": "prompts/orchestration/01-requirements.md", "artifact": "01-需求结构化.md", "gate": "stage-close", "l3": []},
    {"n": 2, "name": "选驱动", "form": "node", "covers": [2],
     "prompt": "prompts/orchestration/02-drivers.md", "artifact": "02-驱动清单.md", "gate": "stage-close", "l3": []},
]}

# 全链 decl（含交付层 8/9/10 + 中段 tree 环节 3）——D1 复现用
STAGES = ROOT / "config" / "stages.yaml"


class TestRerun(unittest.TestCase):
    def setUp(self) -> None:
        self.req = "rerun-" + uuid.uuid4().hex[:8]
        self.staging = ROOT / "staging" / self.req

    def tearDown(self) -> None:
        shutil.rmtree(self.staging, ignore_errors=True)

    def test_只重跑失败环节_已verified产物保留(self):
        decl = Decl.from_dict(RAW)
        # 第一趟：stage 1 故意失败（-1、0 成功，2 未跑）
        stub1 = StubLlaat(fail_stages={1})
        # ★ D2：env 失败会触发救火 hook ⇒ 显式注入 DryLauncher（绝不真拉 claude）。
        orch = make_orchestrator(decl, ROOT, stub1, OrchConfig(max_env_retry=0, max_rework=0),
                            rescue=StageRescue(self.staging, launcher=DryLauncher()))
        rc1 = orch.run(self.req)
        self.assertEqual(rc1, RC_ENV)                     # 环境类失败耗尽
        led = Ledger.at(self.staging / "ledger.jsonl")
        self.assertEqual(led.status(-1), ST_VERIFIED)
        self.assertEqual(led.status(0), ST_VERIFIED)
        self.assertNotEqual(led.status(1), ST_VERIFIED)

        # 记录已验证产物 mtime（纳秒）
        m_entry = (self.staging / "ENTRY.md").stat().st_mtime_ns
        m_scope = (self.staging / "00-问题界定.md").stat().st_mtime_ns

        # 计划：跳过 -1、0；将重跑 1、2
        plan = plan_rerun(decl, led, self.staging)
        self.assertEqual(plan.floor, 1)
        self.assertEqual(plan.to_run, [1, 2])
        self.assertEqual([s["n"] for s in plan.skipped], [-1, 0])

        # 第二趟：rerun（桩全成功）
        stub2 = StubLlaat()
        rc2 = rerun(decl, ROOT, stub2, self.req, config=OrchConfig())
        self.assertEqual(rc2, RC_OK)                      # 补齐后全 verified ⇒ 冻结
        led2 = Ledger.at(self.staging / "ledger.jsonl")
        self.assertEqual(led2.status(1), ST_VERIFIED)
        self.assertEqual(led2.status(2), ST_VERIFIED)

        # ★ 铁律举证：-1、0 的产物 mtime 未变（没被重跑/覆盖）
        self.assertEqual((self.staging / "ENTRY.md").stat().st_mtime_ns, m_entry)
        self.assertEqual((self.staging / "00-问题界定.md").stat().st_mtime_ns, m_scope)
        # ★ 桩2 只被执行了 1、2（-1、0 被跳过 ⇒ 没有全量重跑）
        self.assertEqual(len(stub2.calls), 2)
        self.assertEqual({c["tags"]["stage"] for c in stub2.calls}, {1, 2})

    def test_from_抬高地板(self):
        decl = Decl.from_dict(RAW)
        stub = StubLlaat()
        orch = make_orchestrator(decl, ROOT, stub, OrchConfig())
        orch.run(self.req, max_stages=2)                  # 只跑 -1、0
        led = Ledger.at(self.staging / "ledger.jsonl")
        plan = plan_rerun(decl, led, self.staging, from_n=2)
        self.assertEqual(plan.floor, 2)
        self.assertEqual(plan.to_run, [2])                # 1 未 verified 但在 floor 之下 ⇒ 不动
        self.assertEqual([s["n"] for s in plan.skipped], [-1, 0])

    def test_无失败点_无需重跑(self):
        decl = Decl.from_dict(RAW)
        stub = StubLlaat()
        orch = make_orchestrator(decl, ROOT, stub, OrchConfig())
        orch.run(self.req)                                # 全跑完（全 verified）
        rc = rerun(decl, ROOT, StubLlaat(), self.req, config=OrchConfig())
        self.assertEqual(rc, RC_OK)
        # 全 verified ⇒ to_run 空
        led = Ledger.at(self.staging / "ledger.jsonl")
        self.assertEqual(plan_rerun(decl, led, self.staging).to_run, [])


class TestRerunDeliveryRecovery(unittest.TestCase):
    """D1 复现 QA 那条路径：交付层（环节 9）失败 ⇒ rerun 必须能恢复且 rc=0。

    修复前：plan_rerun 只取 decl.main_domain（排除交付层）⇒ 交付层失败时 to_run 恒为空
    ⇒ rerun 静默返回 rc=0，而 FINAL.md 根本没生成（「不强收、不装成功」被违反）。
    """

    def setUp(self) -> None:
        self.req = "d1-" + uuid.uuid4().hex[:8]
        self.staging = ROOT / "staging" / self.req
        os.environ["ORCH_TREE_OFFLINE"] = "1"

    def tearDown(self) -> None:
        os.environ.pop("ORCH_TREE_OFFLINE", None)
        shutil.rmtree(self.staging, ignore_errors=True)

    def _first_run_fail_at_delivery(self, req: str, staging: Path) -> None:
        """全链跑一趟，但交付环节 9 故意失败（注入 DryLauncher，绝不真拉 claude）。"""
        decl = load_stages(STAGES)
        stub1 = StubLlaat(fail_stages={9})
        orch1 = make_orchestrator(decl, ROOT, stub1, OrchConfig(),
                             rescue=StageRescue(staging, launcher=DryLauncher()))
        rc1 = orch1.run(req)
        self.assertNotEqual(rc1, RC_OK)
        self.assertFalse((staging / "FINAL.md").exists(),
                         "第一趟（交付 9 失败）不该有 FINAL.md")

    def test_交付层失败_rerun可恢复_rc0_且FINAL落盘(self):
        decl = load_stages(STAGES)
        self._first_run_fail_at_delivery(self.req, self.staging)

        led = Ledger.at(self.staging / "ledger.jsonl")
        for n in (-1, 0, 1, 2, 3, 8):                       # 主域 + 交付 8 已 verified
            self.assertEqual(led.status(n), ST_VERIFIED, f"n={n}")
        self.assertNotEqual(led.status(9), ST_VERIFIED)

        # 重跑计划：必须覆盖交付层（修复前此处 to_run 恒为空）
        plan = plan_rerun(decl, led, self.staging)
        self.assertIn(9, plan.to_run)
        self.assertIn(10, plan.to_run)
        self.assertIn(8, [s["n"] for s in plan.skipped])    # 8 已 verified ⇒ 跳过

        # 第二趟：rerun（桩全成功）⇒ FINAL.md 出现、rc=0
        rc2 = rerun(decl, ROOT, StubLlaat(), self.req, config=OrchConfig())
        self.assertEqual(rc2, RC_OK, "rerun 必须恢复交付层，不得静默 rc=0")
        self.assertTrue((self.staging / "FINAL.md").exists(), "rerun 后 FINAL.md 必须出现")
        self.assertGreater((self.staging / "FINAL.md").stat().st_size, 0)
        led2 = Ledger.at(self.staging / "ledger.jsonl")
        for n in (9, 10):
            self.assertEqual(led2.status(n), ST_VERIFIED, f"n={n}")

    def test_交付层失败_from9_与_from8_都能恢复(self):
        decl = load_stages(STAGES)
        for from_n in (9, 8):
            req = f"{self.req}-f{from_n}"
            staging = ROOT / "staging" / req
            try:
                self._first_run_fail_at_delivery(req, staging)
                rc2 = rerun(decl, ROOT, StubLlaat(), req, from_n=from_n, config=OrchConfig())
                self.assertEqual(rc2, RC_OK, f"--from {from_n} 应能恢复交付层")
                self.assertTrue((staging / "FINAL.md").exists(),
                                f"--from {from_n} 后 FINAL.md 缺失")
            finally:
                shutil.rmtree(staging, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
