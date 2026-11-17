"""tests.test_leo_direct —— leo-profile 直连降级 + 材料章节导航（2026-10-17）。

守两条当天定的口径：
1. **leo-profile 不走 LLAAT**（Leo 2026-10-17）：LLAAT 的 kind=agent 只认 pi/qwen，
   装不下 "leo-profile" 这个身份 ⇒ 装不下就**降级直连 deepseek**，别的异常照旧抛。
2. **减输入量而不是纠结 prefill**（Leo 2026-10-17）：材料清单给「小节 + 行号」，
   让 agent 只读需要的几十行，而不是整篇 read（src-81 一篇 5187 字）。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.infrastructure.execution.leo import DirectPiLeoRunner, LlaatLeoRunner  # noqa: E402
from design_system.infrastructure.execution.node_exec import NodeExecutor  # noqa: E402


class _RejectingClient:
    """模拟 LLAAT 拒收 leo-profile 身份（真实错误原文）。"""

    def submit_agent(self, *a, **k):
        raise RuntimeError("kind=agent 的 agent 只支持 pi / qwen")

    def wait(self, tid):
        return {"text": ""}


class _BoomClient(_RejectingClient):
    def submit_agent(self, *a, **k):
        raise RuntimeError("别的错，不该降级")


class _FakeFallback:
    def __init__(self):
        self.calls = []

    def run(self, prompt, *, kind, stage=None):
        self.calls.append((prompt, kind, stage))
        return "直连回话"


class TestLeoFallback(unittest.TestCase):
    def test_装不下_降级直连(self):
        fb = _FakeFallback()
        runner = LlaatLeoRunner(_RejectingClient(), fallback=fb)
        self.assertEqual(runner.run("p", kind="prompt_change", stage=8), "直连回话")
        self.assertEqual(len(fb.calls), 1)
        self.assertEqual(fb.calls[0][1], "prompt_change")

    def test_别的异常_不降级(self):
        runner = LlaatLeoRunner(_BoomClient(), fallback=_FakeFallback())
        with self.assertRaises(RuntimeError):
            runner.run("p", kind="x")

    def test_没注入_fallback_时照旧抛(self):
        runner = LlaatLeoRunner(_RejectingClient())
        with self.assertRaises(RuntimeError):
            runner.run("p", kind="x")

    def test_直连_describe_仍是_leo_profile(self):
        d = DirectPiLeoRunner().describe()
        self.assertEqual(d["agent"], "leo-profile")     # 下游/测试按这个字段认身份
        self.assertEqual(d["runner"], "direct-http")
        self.assertFalse(d["dry"])
        self.assertEqual(d["model"], "deepseek-flash")


class TestHeadings(unittest.TestCase):
    def test_抽章节带行号(self):
        text = "# 一、起因\n正文\n## 二、组成\n细节\n### 三、边界\n"
        nav = NodeExecutor._headings(text)
        self.assertEqual(nav[0], "L1 一、起因")
        self.assertIn("L3 二、组成", nav)
        self.assertIn("L5 三、边界", nav)

    def test_没有标题时为空(self):
        self.assertEqual(NodeExecutor._headings("纯正文\n没有标题\n"), [])

    def test_最多五条(self):
        text = "\n".join("# 节%d" % i for i in range(1, 10))
        self.assertEqual(len(NodeExecutor._headings(text)), 5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
