"""tests.test_node_exec_claude —— 外层 node 走 claude 时的工具面 / 失败分类 / 材料守卫。

守的现场（2026-10-19）：n=-1 无材料 + write 工具面 + --max-turns 6 ⇒
每回合一个工具调用，6 回合耗尽、正文 0 字、claude rc=1；旧口径判「环境类」，
同一份坏输入原样重试三次。这里全部离线（假 run_claude，不启动真进程）。
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.contracts.stages import Decl  # noqa: E402
from design_system.orchestration.stages.executor import (  # noqa: E402
    EXIT_ENV, EXIT_SHAPE, ST_ABORT, ST_ENV, ST_OK, StageContext)
from design_system.infrastructure.execution.node_exec import NodeExecutor  # noqa: E402
from design_system.infrastructure.storage.stages_loader import load_stages

STAGES = ROOT / "config" / "stages.yaml"
REQ_ID = "llm-gateway-reliability"


class TestClaudeNode(unittest.TestCase):
    def setUp(self):
        self.decl = load_stages(STAGES)
        self.tmp = Path(tempfile.mkdtemp(prefix="t-claude-node-"))
        self.staging = self.tmp / "staging" / "req"
        self.staging.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _ctx(self, req_id: str = REQ_ID):
        return StageContext(req_id=req_id, root=ROOT, staging_dir=self.staging,
                            decl=self.decl, client=None)

    @staticmethod
    def _fake(**result):
        base = {"state": "done", "text": "# 入口SOP\n\n正文", "tool_calls": 1,
                "error": None, "stderr_tail": "", "rc": 0,
                "max_turns_hit": False, "empty_output": False, "raw_stdout": ""}
        base.update(result)
        return base

    def _run(self, fake, ctx=None, env=None):
        calls = []

        def run_claude(prompt, **kw):
            calls.append({"prompt": prompt, **kw})
            return fake

        full_env = {"ORCH_NODE_KIND": "claude", "ORCH_NODE_CLAUDE_TOOLS": "none"}
        full_env.update(env or {})
        with mock.patch.dict(os.environ, full_env, clear=False), \
             mock.patch("design_system.infrastructure.execution.claude_cli.run_claude", run_claude):
            res = NodeExecutor().run(self.decl.get(-1), ctx or self._ctx())
        return res, calls

    def test_默认工具面是none(self):
        res, calls = self._run(self._fake())
        self.assertEqual(res.status, ST_OK)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["tool_profile"], "none")
        self.assertTrue((self.staging / "ENTRY.md").read_text().startswith("# 入口SOP"))

    def test_可显式回退write(self):
        env = {"ORCH_NODE_KIND": "claude", "ORCH_NODE_CLAUDE_TOOLS": "write"}
        calls = []

        def run_claude(prompt, **kw):
            calls.append(kw)
            return self._fake()

        with mock.patch.dict(os.environ, env, clear=False), \
             mock.patch("design_system.infrastructure.execution.claude_cli.run_claude", run_claude):
            NodeExecutor().run(self.decl.get(-1), self._ctx())
        self.assertEqual(calls[0]["tool_profile"], "write")

    def test_回合耗尽判形状_不判环境(self):
        res, _ = self._run(self._fake(
            state="failed", text="", max_turns_hit=True, rc=1,
            error="达到最大回合数（max_turns=12），未产出正文；rc=1"))
        self.assertEqual(res.status, ST_ABORT)
        self.assertEqual(res.exit_class, EXIT_SHAPE)
        self.assertIn("最大回合数", res.notes)
        self.assertTrue(res.receipts[0]["max_turns_hit"])
        self.assertEqual(res.receipts[0]["kind"], "claude")

    def test_普通失败仍是环境类且带现场(self):
        res, _ = self._run(self._fake(
            state="failed", text="", rc=1, empty_output=True,
            error="connection reset", stderr_tail="upstream 502"))
        self.assertEqual(res.status, ST_ENV)
        self.assertEqual(res.exit_class, EXIT_ENV)
        self.assertIn("connection reset", res.notes)
        self.assertIn("upstream 502", res.receipts[0]["stderr_tail"])

    def test_空输出且无诊断_判形状_不重试(self):
        # ★ 复刻现场：claude rc=1、stdout/stderr 双空 ⇒ 不再归环境类空烧三次
        res, _ = self._run(self._fake(
            state="failed", text="", rc=1, empty_output=True, raw_stdout="",
            error="claude 无输出；rc=1；max_turns=12（未达上限）；stdout/stderr 均为空"))
        self.assertEqual(res.status, ST_ABORT)
        self.assertEqual(res.exit_class, EXIT_SHAPE)
        self.assertIn("空输出且无任何诊断", res.notes)

    def test_声明at_req但文件不存在_不调模型(self):
        res, calls = self._run(self._fake(), ctx=self._ctx(req_id="no-such-req-xyz"),
                               env={"ORCH_REQUIRE_INPUTS": "1"})
        self.assertEqual(calls, [])                     # ★ 一次模型调用都不许发
        self.assertEqual(res.status, ST_ABORT)
        self.assertEqual(res.exit_class, EXIT_SHAPE)
        self.assertIn("REQ", res.notes)


if __name__ == "__main__":
    unittest.main(verbosity=2)
