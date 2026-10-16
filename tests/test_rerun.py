"""tests.test_rerun —— 断点重跑：只重跑失败环节，已验证产物保留（mtime 不变）。"""
from __future__ import annotations

import shutil
import sys
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from orch.decl import Decl  # noqa: E402
from orch.ledger import Ledger, ST_VERIFIED  # noqa: E402
from orch.orchestrator import RC_ENV, RC_OK, Orchestrator, OrchConfig  # noqa: E402
from orch.rerun import plan_rerun, rerun  # noqa: E402
from tests.stub_llaat import StubLlaat  # noqa: E402

# 合成 decl：主推进域 [-1,0,1,2] 全是 node（无 tree），delivery 空 ⇒ rerun 能干净收口
RAW = {"version": 1, "delivery": [], "stages": [
    {"n": -1, "name": "入口SOP", "form": "node", "covers": [-1],
     "prompt": "prompts/-1-entry.md", "artifact": "ENTRY.md", "gate": "entry-check", "l3": []},
    {"n": 0, "name": "问题界定", "form": "node", "covers": [0],
     "prompt": "prompts/00-scope.md", "artifact": "00-问题界定.md", "gate": "stage-close", "l3": []},
    {"n": 1, "name": "需求结构化", "form": "node", "covers": [1],
     "prompt": "prompts/01-requirements.md", "artifact": "01-需求结构化.md", "gate": "stage-close", "l3": []},
    {"n": 2, "name": "选驱动", "form": "node", "covers": [2],
     "prompt": "prompts/02-drivers.md", "artifact": "02-驱动清单.md", "gate": "stage-close", "l3": []},
]}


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
        orch = Orchestrator(decl, ROOT, stub1, OrchConfig(max_env_retry=0, max_rework=0))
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
        orch = Orchestrator(decl, ROOT, stub, OrchConfig())
        orch.run(self.req, max_stages=2)                  # 只跑 -1、0
        led = Ledger.at(self.staging / "ledger.jsonl")
        plan = plan_rerun(decl, led, self.staging, from_n=2)
        self.assertEqual(plan.floor, 2)
        self.assertEqual(plan.to_run, [2])                # 1 未 verified 但在 floor 之下 ⇒ 不动
        self.assertEqual([s["n"] for s in plan.skipped], [-1, 0])

    def test_无失败点_无需重跑(self):
        decl = Decl.from_dict(RAW)
        stub = StubLlaat()
        orch = Orchestrator(decl, ROOT, stub, OrchConfig())
        orch.run(self.req)                                # 全跑完（全 verified）
        rc = rerun(decl, ROOT, StubLlaat(), self.req, config=OrchConfig())
        self.assertEqual(rc, RC_OK)
        # 全 verified ⇒ to_run 空
        led = Ledger.at(self.staging / "ledger.jsonl")
        self.assertEqual(plan_rerun(decl, led, self.staging).to_run, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
