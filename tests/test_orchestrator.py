"""tests.test_orchestrator —— 桩 LLAAT 下跑编排：推进 / 中间物 / 冻结交付 / 失败分类。"""
from __future__ import annotations

import os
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
from design_system.contracts.stages import Decl  # noqa: E402
from design_system.infrastructure.journal.stage_ledger import EV_OVERRIDE, Ledger, ST_PENDING, ST_VERIFIED  # noqa: E402
from design_system.orchestration.stages.orchestrator import (  # noqa: E402
    RC_ENV, RC_NEED_HUMAN, RC_OK, RC_WALL, Orchestrator, OrchConfig)
from design_system.infrastructure.process.stage_rescue import StageRescue  # noqa: E402
from design_system.infrastructure.storage.stages_loader import load_stages
from tests.stub_llaat import StubLlaat  # noqa: E402
from tests.orchkit import make_orchestrator

STAGES = ROOT / "config" / "stages.yaml"


def _cfg(verbose: bool = False, max_rework: int = 2, max_env_retry: int = 2) -> OrchConfig:
    return OrchConfig(max_rework=max_rework, max_env_retry=max_env_retry, verbose=verbose)


def _tree_decl(executor: str) -> Decl:
    """只含一个 n=3 form=tree 环节的 decl（executor 可指定）。"""
    return Decl.from_dict({"version": 1, "delivery": [], "stages": [
        {"n": 3, "name": "设计推敲", "form": "tree", "covers": [3],
         "prompt": "prompts/orchestration/03-design-tree.md", "artifact": "07-迭代计划.md",
         "gate": "stage-close", "l3": [],
         "tree": {"executor": executor,
                  "argv": ["run", "--input", "{input}", "--run-id", "{run_id}"],
                  "input_globs": ["00-*.md"],
                  "run_dir": "staging/{req_id}/tree-s3",
                  "produces": "out/迭代计划.md", "pending": "out/未决清单.md"}},
    ]})


class TestStubRun(unittest.TestCase):
    def setUp(self) -> None:
        self.req = "t02-" + uuid.uuid4().hex[:8]
        self.staging = ROOT / "staging" / self.req

    def tearDown(self) -> None:
        shutil.rmtree(self.staging, ignore_errors=True)

    def test_推到_1到2_verified(self):
        decl = load_stages(STAGES)
        stub = StubLlaat()
        orch = make_orchestrator(decl, ROOT, stub, _cfg())
        rc = orch.run(self.req, max_stages=4)
        self.assertEqual(rc, RC_WALL)                 # 停于限值 ⇒ 如实报「未走完」
        led = Ledger.at(self.staging / "ledger.jsonl")
        for n in (-1, 0, 1, 2):
            self.assertEqual(led.status(n), ST_VERIFIED, f"n={n}")
        self.assertNotEqual(led.status(3), ST_VERIFIED)   # tree 环节未跑
        for a in ("ENTRY.md", "00-问题界定.md", "01-需求结构化.md", "02-驱动清单.md"):
            self.assertTrue((self.staging / a).exists(), a)
        self.assertEqual(len(stub.calls), 4)              # 正好 4 拍

    def test_node_一趟中间物(self):
        decl = load_stages(STAGES)
        stub = StubLlaat()
        orch = make_orchestrator(decl, ROOT, stub, _cfg())
        orch.run(self.req, max_stages=1)
        call = stub.calls[0]
        self.assertIn("L0 · 系统框", call["prompt"])       # 装配含五层
        self.assertIn("L1 · 环节骨架", call["prompt"])
        self.assertIn("L4 · 这一拍", call["prompt"])
        # ★ 2026-10-18：node 环节默认走 kind=text（LLAT 纯文本转换，无工具面）。
        #   agent 路径仍可用 ORCH_NODE_KIND=agent 回退；默认值见 orch/node_exec.py。
        self.assertEqual(call["kind"], "text")             # 经 LLAAT（text 一拍）
        self.assertEqual(call["tags"]["stage"], -1)
        # 落账 + 产物
        led = Ledger.at(self.staging / "ledger.jsonl")
        self.assertEqual(led.status(-1), ST_VERIFIED)
        self.assertTrue((self.staging / "ENTRY.md").read_text(encoding="utf-8").strip())

    def test_全流程_冻结_交付(self):
        raw = {"version": 1, "delivery": [9], "stages": [
            {"n": -1, "name": "入口SOP", "form": "node", "covers": [-1],
             "prompt": "prompts/-1-entry.md", "artifact": "ENTRY.md",
             "gate": "entry-check", "l3": []},
            {"n": 0, "name": "问题界定", "form": "node", "covers": [0],
             "prompt": "prompts/orchestration/00-scope.md", "artifact": "00-问题界定.md",
             "gate": "stage-close", "l3": []},
            {"n": 9, "name": "压缩交付", "form": "node", "covers": [9],
             "prompt": "prompts/orchestration/09-deliver.md", "artifact": "FINAL.md",
             "gate": "deliver-gate", "l3": []},
        ]}
        decl = Decl.from_dict(raw)
        stub = StubLlaat()
        orch = make_orchestrator(decl, ROOT, stub, _cfg())
        rc = orch.run(self.req)
        self.assertEqual(rc, RC_OK)
        led = Ledger.at(self.staging / "ledger.jsonl")
        for n in (-1, 0, 9):
            self.assertEqual(led.status(n), ST_VERIFIED, f"n={n}")
        self.assertTrue((self.staging / "FINAL.md").exists())
        self.assertIsNotNone(led.derive()["frozen"])

    def test_内容失败_判断需人(self):
        decl = load_stages(STAGES)
        stub = StubLlaat(responder=lambda tags: "")      # 空正文 ⇒ 闸 rc=1 ⇒ 回退
        orch = make_orchestrator(decl, ROOT, stub, _cfg(max_rework=1))
        rc = orch.run(self.req, max_stages=1)
        self.assertEqual(rc, RC_NEED_HUMAN)

    def test_tree环节_环境不可用硬停(self):
        # ★ T04 已接线 tree 执行器；此处用「执行体缺失」构造环境不可用 ⇒ 硬停 RC_ENV。
        # ★ D2：env 失败会触发救火 hook ⇒ 注入 DryLauncher（绝不真拉 claude）。
        decl = _tree_decl("kernel/bin/__missing__")
        stub = StubLlaat()
        orch = make_orchestrator(decl, ROOT, stub, _cfg(),
                            rescue=StageRescue(self.staging, launcher=DryLauncher()))
        rc = orch.run(self.req)
        self.assertEqual(rc, RC_ENV)
        led = Ledger.at(self.staging / "ledger.jsonl")
        self.assertNotEqual(led.status(3), ST_VERIFIED)
        self.assertEqual(len(stub.calls), 0)              # tree 不经桩客户端（走子进程）

    def test_tree环节_离线跑通(self):
        # ★ 端到端：外层 → bin/tree 子进程（离线桩 runner）→ 读回 produces ⇒ verified。
        decl = _tree_decl("bin/tree")
        stub = StubLlaat()
        orch = make_orchestrator(decl, ROOT, stub, _cfg())
        os.environ["ORCH_TREE_OFFLINE"] = "1"
        try:
            rc = orch.run(self.req)
        finally:
            os.environ.pop("ORCH_TREE_OFFLINE", None)
        self.assertEqual(rc, RC_OK)
        led = Ledger.at(self.staging / "ledger.jsonl")
        self.assertEqual(led.status(3), ST_VERIFIED)
        produces = self.staging / "tree-s3" / "out" / "迭代计划.md"
        self.assertTrue(produces.exists() and produces.stat().st_size > 0)


class TestPerReqOverride(unittest.TestCase):
    """★ 逐单覆盖：REQ/<req_id>.md 的 EXPLORE_ENTRY_SOP=off ⇒ 跳过 -1 入口 SOP，且非静默。"""

    def setUp(self) -> None:
        self.req = "t01-" + uuid.uuid4().hex[:8]
        self.staging = ROOT / "staging" / self.req
        self.tmp_req = Path(tempfile.mkdtemp(prefix="orch-reqdir-"))

    def tearDown(self) -> None:
        shutil.rmtree(self.staging, ignore_errors=True)
        shutil.rmtree(self.tmp_req, ignore_errors=True)

    @staticmethod
    def _decl() -> Decl:
        raw = {"version": 1, "delivery": [9], "stages": [
            {"n": -1, "name": "入口SOP", "form": "node", "covers": [-1],
             "prompt": "prompts/-1-entry.md", "artifact": "ENTRY.md",
             "gate": "entry-check", "l3": []},
            {"n": 0, "name": "问题界定", "form": "node", "covers": [0],
             "prompt": "prompts/orchestration/00-scope.md", "artifact": "00-问题界定.md",
             "gate": "stage-close", "l3": []},
            {"n": 9, "name": "压缩交付", "form": "node", "covers": [9],
             "prompt": "prompts/orchestration/09-deliver.md", "artifact": "FINAL.md",
             "gate": "deliver-gate", "l3": []},
        ]}
        return Decl.from_dict(raw)

    def _write_req(self, text: str) -> None:
        (self.tmp_req / f"{self.req}.md").write_text(text, encoding="utf-8")

    def test_入口SOP_off_跳过_且非静默(self):
        self._write_req("细化我的超大型 react 系统\n\n---\n\n"
                        "本单 EXPLORE_ENTRY_SOP=off（入口 SOP 跳过）。\n")
        stub = StubLlaat()
        orch = make_orchestrator(self._decl(), ROOT, stub, _cfg(), req_dir=self.tmp_req)
        rc = orch.run(self.req)
        self.assertEqual(rc, RC_OK)
        led = Ledger.at(self.staging / "ledger.jsonl")
        self.assertEqual(led.status(-1), ST_PENDING)       # -1 被跳过（从未提交）
        self.assertEqual(led.status(0), ST_VERIFIED)
        self.assertEqual(led.status(9), ST_VERIFIED)
        self.assertEqual([c["tags"]["stage"] for c in stub.calls], [0, 9])  # 只跑 0/9
        # 非静默：ledger 记 override 事件
        self.assertIn(EV_OVERRIDE, [e.event for e in led.read()])
        # 非静默：FINAL.md 写明「SOP 未走」
        final = (self.staging / "FINAL.md").read_text(encoding="utf-8")
        self.assertIn("SOP 未走", final)

    def test_无REQ文件_不跳过(self):
        stub = StubLlaat()
        orch = make_orchestrator(self._decl(), ROOT, stub, _cfg(), req_dir=self.tmp_req)
        rc = orch.run(self.req)
        self.assertEqual(rc, RC_OK)
        led = Ledger.at(self.staging / "ledger.jsonl")
        self.assertEqual(led.status(-1), ST_VERIFIED)      # 正常跑 -1
        self.assertNotIn(EV_OVERRIDE, [e.event for e in led.read()])

    def test_SKIP_STAGES_跳过指定环节(self):
        self._write_req("一句话需求\n\nSKIP_STAGES=0\n")
        stub = StubLlaat()
        orch = make_orchestrator(self._decl(), ROOT, stub, _cfg(), req_dir=self.tmp_req)
        rc = orch.run(self.req)
        self.assertEqual(rc, RC_OK)
        led = Ledger.at(self.staging / "ledger.jsonl")
        self.assertEqual(led.status(0), ST_PENDING)        # 0 被逐单跳过
        self.assertEqual(led.status(-1), ST_VERIFIED)      # -1 正常
        self.assertEqual([c["tags"]["stage"] for c in stub.calls], [-1, 9])


if __name__ == "__main__":
    unittest.main(verbosity=2)
