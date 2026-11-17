"""tests.test_orch_rescue —— A2 环节级救火时序（★ 假 claude，绝不真拉）。"""
from __future__ import annotations

import json
import stat
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.infrastructure.execution.claude import (  # noqa: E402
    INJECT_PROMPT, ClaudeLauncher, DryLauncher, TreeDownSignals)
from design_system.contracts.stages import Decl, StageSpec  # noqa: E402
from design_system.orchestration.stages.orchestrator import Orchestrator, OrchConfig  # noqa: E402
from design_system.infrastructure.process.stage_rescue import StageRescue  # noqa: E402
from tests.stub_llaat import StubLlaat  # noqa: E402
from tests.orchkit import make_orchestrator


def _fake_claude(dirpath: Path) -> Path:
    """假 claude：把注入 prompt 落盘自证，然后 sleep（等超时 killpg）。"""
    p = dirpath / "fake_claude.sh"
    p.write_text(
        "#!/bin/sh\n"
        "printf '%s' \"$ORCH_RESCUE_PROMPT\" > \"$ORCH_RESCUE_LOG\"\n"
        "sleep 30\n", encoding="utf-8")
    p.chmod(p.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    return p


def _spec(n: int = 0) -> StageSpec:
    return StageSpec(n=n, name="问题界定", form="node", covers=[n],
                     prompt="prompts/orchestration/00-scope.md", artifact="00-问题界定.md",
                     gate="stage-close", l3=[])


def _events(path: Path):
    return [json.loads(l)["event"] for l in path.read_text(encoding="utf-8").splitlines()
            if l.strip()]


class TestStageRescue(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def test_默认_dry_不起进程(self):
        rs = StageRescue(self.d)                 # 默认 DryLauncher
        self.assertIsInstance(rs.launcher, DryLauncher)
        out = rs.on_tree_down(_spec(), err="boom",
                              signals=TreeDownSignals(env_exhausted=True))
        self.assertTrue(out.down)
        self.assertTrue(out.stopped)             # 立即停住
        self.assertFalse(out.launched)           # dry：没真拉
        events = _events(self.d / "rescue.jsonl")
        self.assertIn("stop", events)
        self.assertNotIn("timeout_killpg", events)

    def test_假claude_全时序(self):
        marker = self.d / "m.txt"
        launcher = ClaudeLauncher(cmd=[str(_fake_claude(self.d))], interval_s=0.05,
                                  timeout_s=2.0, env={"ORCH_RESCUE_LOG": str(marker)})
        rs = StageRescue(self.d, launcher=launcher)
        out = rs.on_tree_down(_spec(3), err="boom",
                              signals=TreeDownSignals(root_blocked=True, env_exhausted=True))
        # 整条链：停住 → 拉起 → timer → 超时 killpg
        self.assertTrue(out.down and out.stopped and out.launched and out.timed_out)
        self.assertTrue(out.inject_ok)
        self.assertGreaterEqual(out.checks, 1)
        self.assertTrue(marker.read_text(encoding="utf-8").startswith(INJECT_PROMPT))  # 注入短语在首行
        events = _events(self.d / "rescue.jsonl")
        self.assertLess(events.index("stop"), events.index("launched"))       # 停住在先
        self.assertIn("timeout_killpg", events)
        self.assertGreaterEqual(events.count("timer"), 1)

    def test_非整树倒下_什么都不做(self):
        rs = StageRescue(self.d)
        out = rs.on_tree_down(_spec(), err="x", signals=TreeDownSignals())
        self.assertFalse(out.down)
        self.assertFalse(out.stopped)
        self.assertFalse((self.d / "rescue.jsonl").exists())

    def test_注入prompt_逐字(self):
        rs = StageRescue(self.d)
        self.assertEqual(rs.inject, "不要质疑模型能力，从工程学上解决")

    def test_describe(self):
        d = StageRescue(self.d).describe()
        self.assertEqual(d["inject_prompt"], INJECT_PROMPT)
        self.assertTrue(d["launcher"]["dry"])

    def test_真launcher_describe_非dry(self):
        # ★ D2：真 ClaudeLauncher 的 describe() 明确 dry=False（与 DryLauncher 互为对照）。
        d = ClaudeLauncher().describe()
        self.assertFalse(d["dry"])
        self.assertTrue(d["cmd"])                        # 真会起一条命令（缺省 claude）
        self.assertIn(INJECT_PROMPT, d["inject_prompt"])


class TestTestFuse(unittest.TestCase):
    """★ 2026-10-18 现场：单测里**缺省命令**绝不真拉 claude（显式假桩不受限）。

    现场：test_node_exec_env 用桩 LLAAT 模拟「不可达」，却走生产装配默认真 launcher
    ⇒ `python -m unittest discover -s tests` 真拉起 claude、卡 1800s、耗额度。
    """

    def test_测试进程_能被识别(self):
        from design_system.infrastructure.execution.claude import under_test_runner
        self.assertTrue(under_test_runner())

    def test_缺省命令_测试进程拒拉(self):
        import os
        from design_system.infrastructure.execution.claude import ALLOW_REAL_ENV, ClaudeLaunchError
        if str(os.environ.get(ALLOW_REAL_ENV, "")).strip().lower() in (
                "1", "true", "yes", "on"):
            self.skipTest(f"{ALLOW_REAL_ENV}=1，本进程允许真拉")
        with self.assertRaises(ClaudeLaunchError) as cm:
            ClaudeLauncher(interval_s=0.01, timeout_s=0.1).launch()
        self.assertIn("拒绝真拉", str(cm.exception))


class TestRescueProdWiring(unittest.TestCase):
    """★ D2：orchestrator 装配 helper 时【默认注入真 ClaudeLauncher】（非 dry）。"""

    def setUp(self):
        self.req = "prodwire-" + __import__("uuid").uuid4().hex[:8]
        self.staging = ROOT / "staging" / self.req

    def tearDown(self):
        import shutil
        shutil.rmtree(self.staging, ignore_errors=True)

    def test_装配默认_真launcher(self):
        # L5 生产装配：orchestrator_kwargs 的 rescue_factory 必须注入真 ClaudeLauncher
        from design_system.entrypoints.assembly.wiring import orchestrator_kwargs
        kw = orchestrator_kwargs(ROOT, StubLlaat(), lambda rid: self.staging)
        rs = kw["rescue_factory"](self.staging)
        desc = rs.describe()
        self.assertIsInstance(rs.launcher, ClaudeLauncher)
        self.assertFalse(desc["launcher"].get("dry"))
        self.assertTrue(desc["launcher"]["cmd"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
