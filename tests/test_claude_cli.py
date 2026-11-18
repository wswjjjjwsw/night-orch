"""tests.test_claude_cli —— Claude Code 调用的工具面 / 回合上限 / 失败现场。

全程离线：不启动真 claude，用假 Popen 喂 stdout/stderr/rc，只验驱动器行为。

守的现场（2026-10-19）：n=-1 三次尝试各恰好 6 次上游请求后 claude rc=1、
stdout/stderr 双空 —— 上层只看到「claude rc=1」，被误判成环境类重试。
"""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.infrastructure.execution import claude_cli  # noqa: E402


class _FakeProc:
    def __init__(self, out: str = "", err: str = "", rc: int = 0):
        self._out, self._err, self.returncode = out, err, rc
        self.pid = 999999

    def communicate(self, *a, **k):
        return self._out, self._err

    def kill(self):
        pass


def _run(out: str = "", err: str = "", rc: int = 0, **kw):
    """以假进程调一次 run_claude，返回 (result, argv)。"""
    seen = {}

    def fake_popen(argv, **popen_kw):
        seen["argv"] = argv
        seen["popen_kw"] = popen_kw
        return _FakeProc(out, err, rc)

    env = {"ORCH_CLAUDE_BIN": sys.executable}
    env.update(kw.pop("env", {}))
    # 本文件约定全程离线：不探 LLAAT，直接把本地后端固定成假值。
    with mock.patch.dict(os.environ, env, clear=False), \
         mock.patch.object(claude_cli, "_local_backend",
                           lambda: ("http://127.0.0.1:18999", "test-model")), \
         mock.patch.object(claude_cli.subprocess, "Popen", fake_popen):
        res = claude_cli.run_claude("测试 prompt", workdir="/tmp", **kw)
    return res, seen["argv"]


def _disallowed(argv):
    i = argv.index("--disallowedTools")
    return set(argv[i + 1].split(","))


class TestToolProfile(unittest.TestCase):
    def test_none_不给任何工具(self):
        ok = json.dumps({"type": "result", "is_error": False,
                         "result": "# 产物\n正文", "num_turns": 1})
        res, argv = _run(out=ok, rc=0, tool_profile="none")
        self.assertNotIn("--allowedTools", argv)
        denied = _disallowed(argv)
        # ★ 没有工具面 ⇒ 不可能出现「模型每回合发一个工具调用、6 回合耗尽」
        for name in ("Read", "Write", "Edit", "Bash", "Glob", "Grep"):
            self.assertIn(name, denied)
        self.assertTrue(res["ok"])

    def test_write_才给读写工具(self):
        _, argv = _run(tool_profile="write")
        i = argv.index("--allowedTools")
        self.assertEqual(argv[i + 1], "Read,Write,Edit")
        self.assertIn("Bash", _disallowed(argv))

    def test_read_明确禁写(self):
        _, argv = _run(tool_profile="read")
        i = argv.index("--allowedTools")
        self.assertEqual(argv[i + 1], "Read")
        self.assertIn("Write", _disallowed(argv))
        self.assertIn("Edit", _disallowed(argv))


class TestMaxTurns(unittest.TestCase):
    def test_默认上限是20且可配(self):
        _, argv = _run()
        i = argv.index("--max-turns")
        self.assertEqual(argv[i + 1], "20")
        _, argv = _run(env={"ORCH_CLAUDE_MAX_TURNS": "3"})
        i = argv.index("--max-turns")
        self.assertEqual(argv[i + 1], "3")

    def test_max_turns_命中时error带原因(self):
        obj = {"type": "result", "is_error": True, "subtype": "error_max_turns",
               "num_turns": 6, "result": ""}
        res, _ = _run(out=json.dumps(obj), rc=1,
                      env={"ORCH_CLAUDE_MAX_TURNS": "6"})
        self.assertEqual(res["state"], "failed")
        self.assertTrue(res["max_turns_hit"])
        self.assertIn("最大回合数", res["error"])
        self.assertIn("max_turns=6", res["error"])


class TestFailureDiagnostics(unittest.TestCase):
    def test_rc1_双空_不再只剩rc1(self):
        res, _ = _run(out="", err="", rc=1, env={"ORCH_CLAUDE_MAX_TURNS": "6"})
        self.assertEqual(res["state"], "failed")
        # ★ 现场必须自带：rc + 回合上限 + 「stdout/stderr 均为空」
        self.assertIn("rc=1", res["error"])
        self.assertIn("max_turns=6", res["error"])
        self.assertIn("stdout/stderr 均为空", res["error"])
        self.assertTrue(res["empty_output"])

    def test_stderr_被保留(self):
        res, _ = _run(out="", err="API Error: 401 invalid api key", rc=1)
        self.assertIn("401", res["error"])
        self.assertIn("401", res["stderr_tail"])
        self.assertEqual(res["rc"], 1)

    def test_rc0_空输出也判失败且说明(self):
        res, _ = _run(out="", err="", rc=0)
        self.assertEqual(res["state"], "failed")
        self.assertFalse(res["ok"])
        self.assertIn("无输出", res["error"])

    def test_正常输出(self):
        obj = {"type": "result", "is_error": False, "result": "# 产物\n正文",
               "num_turns": 1}
        res, _ = _run(out=json.dumps(obj), rc=0)
        self.assertEqual(res["state"], "done")
        self.assertEqual(res["text"], "# 产物\n正文")


if __name__ == "__main__":
    unittest.main(verbosity=2)
