"""tests.test_t05_offline —— A1 离线电池：桩 LLAAT + 桩 tree 跑 -1..3 全链（含交付层）。

★ 全离线：不联网、不 submit 真 LLAAT、不起真模型；tree 环节走 ``bin/tree --offline``。
一条命令即全链：``Orchestrator.run`` 推 -1/0/1/2/3（3 是 form=tree）+ 尾段交付 8/9/10。
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.contracts.stages import Decl  # noqa: E402
from design_system.infrastructure.journal.stage_ledger import EV_STAGE_SUBMIT, Ledger, ST_VERIFIED  # noqa: E402
from design_system.orchestration.stages.orchestrator import RC_OK, Orchestrator, OrchConfig  # noqa: E402
from design_system.infrastructure.storage.stages_loader import load_stages
from tests.stub_llaat import StubLlaat  # noqa: E402
from tests.orchkit import make_orchestrator

STAGES = ROOT / "config" / "stages.yaml"

# 各环节产物（前段 node + 中段 tree 收口 + 交付层）
ARTIFACTS = ("ENTRY.md", "00-问题界定.md", "01-需求结构化.md", "02-驱动清单.md",
             "07-迭代计划.md", "review-08.json", "FINAL.md", "fidelity-10.json")


class TestOfflineBattery(unittest.TestCase):
    def setUp(self) -> None:
        self.req = "t05-" + uuid.uuid4().hex[:8]
        self.staging = ROOT / "staging" / self.req
        os.environ["ORCH_TREE_OFFLINE"] = "1"

    def tearDown(self) -> None:
        os.environ.pop("ORCH_TREE_OFFLINE", None)
        shutil.rmtree(self.staging, ignore_errors=True)

    def test_全链_离线跑通(self):
        decl = load_stages(STAGES)
        stub = StubLlaat()
        orch = make_orchestrator(decl, ROOT, stub, OrchConfig())
        rc = orch.run(self.req)
        self.assertEqual(rc, RC_OK)

        # 1) 各环节产物都在且非空
        for a in ARTIFACTS:
            p = self.staging / a
            self.assertTrue(p.exists() and p.stat().st_size > 0, f"缺产物 {a}")

        # 2) ledger.jsonl 有 stage_submit；全环节 verified
        led = Ledger.at(self.staging / "ledger.jsonl")
        events = [e.event for e in led.read()]
        self.assertIn(EV_STAGE_SUBMIT, events)
        for n in (-1, 0, 1, 2, 3, 8, 9, 10):
            self.assertEqual(led.status(n), ST_VERIFIED, f"n={n} 未 verified")

        # 3) 内核 verdict.json 键齐全
        vp = self.staging / "tree-s3" / "verdict.json"
        self.assertTrue(vp.exists(), "内核 verdict.json 未生成")
        vobj = json.loads(vp.read_text(encoding="utf-8"))
        for k in ("run_id", "root_state", "ok", "verdict", "exit_class",
                  "nodes", "rounds", "produces"):
            self.assertIn(k, vobj, f"verdict 缺键 {k}")
        self.assertTrue(vobj["ok"])
        self.assertEqual(vobj["root_state"], "完成")

        # 4) tree 收口：07-迭代计划.md 由内核 out/迭代计划.md 收口而来（内容一致）
        kernel_out = (self.staging / "tree-s3" / "out" / "迭代计划.md").read_text(encoding="utf-8")
        outer = (self.staging / "07-迭代计划.md").read_text(encoding="utf-8")
        self.assertTrue(kernel_out.strip())
        self.assertEqual(outer.strip(), kernel_out.strip())

        # 5) 未决清单（内核 pending）在
        self.assertTrue((self.staging / "tree-s3" / "out" / "未决清单.md").exists())

        # 6) 外层 pi-log.jsonl 每拍四字段
        beats = _read_jsonl(self.staging / "pi-log.jsonl")
        self.assertGreaterEqual(len(beats), 4)                 # -1..3 至少 5 拍 + 交付
        for b in beats:
            for k in ("seconds", "out_chars", "tool_calls", "fails"):
                self.assertIn(k, b, f"pi-log 缺字段 {k}")

        # 7) 内核 pi-log 也有（每拍四字段）
        kbeats = _read_jsonl(self.staging / "tree-s3" / "pi-log.jsonl")
        self.assertTrue(kbeats)
        for b in kbeats:
            for k in ("seconds", "out_chars", "tool_calls", "fails"):
                self.assertIn(k, b)

    def test_进程退出码_成功(self):
        """同一条命令的 rc 语义：全链成功 ⇒ 0。"""
        decl = load_stages(STAGES)
        rc = make_orchestrator(decl, ROOT, StubLlaat(), OrchConfig()).run(self.req)
        self.assertEqual(rc, 0)


def _read_jsonl(p: Path):
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out


if __name__ == "__main__":
    unittest.main(verbosity=2)
