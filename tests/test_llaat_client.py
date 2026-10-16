"""tests.test_llaat_client —— LLAAT 客户端（只读连通性；不可达则 skip）。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from common.llaat import LlaatClient, LlaatError, LlaatUnreachable  # noqa: E402


class TestLlaatReadOnly(unittest.TestCase):
    """★ 全部是只读探测：不 submit、不起任何进程、不改 LLAAT 一个字节。"""

    def setUp(self) -> None:
        self.cli = LlaatClient()
        try:
            self.health = self.cli.health()
        except LlaatUnreachable as exc:
            raise unittest.SkipTest(f"LLAAT 不可达，跳过：{exc}")

    def test_health_键齐全(self):
        # 只断言稳定存在的键；served_model 等随 LLAAT 版本可能缺省（客户端用 .get 兜底）
        for k in ("ok", "window_open", "running", "model_ok", "judge_kinds",
                  "total_max"):
            self.assertIn(k, self.health, k)

    def test_self_check_可达(self):
        check = self.cli.self_check()
        self.assertTrue(check["reachable"])
        self.assertIn("health", check)
        self.assertIn("judge_kinds", check)

    def test_不存在的任务回_None(self):
        self.assertIsNone(self.cli.get("llaat-definitely-not-here-xyz"))

    def test_read_only_不直连pi(self):
        # 客户端模块里不应出现起 pi 进程的痕迹（这正是「不直连 pi」的机械可核点）
        src = (ROOT / "common" / "llaat.py").read_text(encoding="utf-8")
        self.assertNotIn("subprocess", src)
        self.assertNotIn("pi-coding-agent", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
