"""tests.test_llaat_client —— LLAAT 客户端（只读连通性；不可达则 skip）。"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.infrastructure.execution.llaat import LlaatClient, LlaatError, LlaatUnreachable  # noqa: E402


class TestLlaatReadOnly(unittest.TestCase):
    """★ 全部是只读探测：不 submit、不起任何进程、不改 LLAAT 一个字节。"""

    def setUp(self) -> None:
        # live 组：默认离线全绿，设 ORCH_LIVE=1 才连本机 LLAAT。
        if os.environ.get("ORCH_LIVE") != "1":
            raise unittest.SkipTest("live 组：需 ORCH_LIVE=1（需本机 LLAAT 在线）")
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
        src = (ROOT / "src" / "design_system" / "infrastructure" / "execution" / "llaat.py").read_text(encoding="utf-8")
        self.assertNotIn("subprocess", src)
        self.assertNotIn("pi-coding-agent", src)


class TestSubmitTierDefault(unittest.TestCase):
    """★ tier 默认 instant（闭窗不被挂起）；显式传入不覆盖。全程离线（不联网、不起进程）。"""

    @staticmethod
    def _install_capture(cli):
        seen = {}

        def fake_request(method, path, body=None, timeout=None):
            seen["method"] = method
            seen["path"] = path
            seen["body"] = body
            return 202, {"id": "tid-1"}

        cli._request = fake_request            # 只替换本实例的 HTTP 底层
        return seen

    def test_submit_agent_默认补_instant(self):
        cli = LlaatClient()
        seen = self._install_capture(cli)
        tid = cli.submit_agent("hi", workdir=".")
        self.assertEqual(tid, "tid-1")
        self.assertEqual(seen["path"], "/submit")
        self.assertEqual(seen["body"].get("tier"), "instant")     # ★ 默认补 instant
        self.assertEqual(seen["body"]["tags"]["src"], "orch")     # 原有默认仍在

    def test_submit_text_默认补_instant(self):
        cli = LlaatClient()
        seen = self._install_capture(cli)
        cli.submit_text("hi", {"kind": "any"})
        self.assertEqual(seen["body"].get("tier"), "instant")

    def test_显式tier_不被覆盖(self):
        cli = LlaatClient()
        seen = self._install_capture(cli)
        cli.submit_agent("hi", workdir=".", tier="night")         # 调用方显式给
        self.assertEqual(seen["body"].get("tier"), "night")       # 不被覆盖


if __name__ == "__main__":
    unittest.main(verbosity=2)
