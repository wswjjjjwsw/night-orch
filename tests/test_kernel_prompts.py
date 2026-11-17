"""kernel.prompts 单测（三段组装 + 契约段逐字 + ctx_budget 截断）。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.cognition.context import prompt_assembly as kp  # noqa: E402


class TestAssemble(unittest.TestCase):
    def test_三段齐全(self) -> None:
        text = kp.assemble("角色方法正文", "上下文正文", "merge")
        self.assertIn(kp.SECTION_ROLE, text)
        self.assertIn(kp.SECTION_CTX, text)
        self.assertIn(kp.SECTION_CONTRACT % "merge", text)
        self.assertIn("角色方法正文", text)
        self.assertIn("上下文正文", text)

    def test_四契约逐字(self) -> None:
        for act in ("merge", "spawn", "plan", "leaf"):
            block = kp.CONTRACT_TEXT[act]
            text = kp.assemble("R", "C", act)
            self.assertIn(block, text, "act=%s 的契约段未逐字包含" % act)

    def test_leaf默认契约(self) -> None:
        text = kp.assemble("R", "C", None)
        self.assertIn(kp.CONTRACT_TEXT["leaf"], text)

    def test_未知act报错(self) -> None:
        with self.assertRaises(ValueError):
            kp.contract_block("nope")

    def test_est_tokens(self) -> None:
        self.assertEqual(kp.est_tokens(""), 0)
        self.assertEqual(kp.est_tokens("x" * 10), int(10 / kp.CHARS_PER_TOKEN))


class TestCtxBudget(unittest.TestCase):
    def test_截断context(self) -> None:
        huge = "字" * 100000
        rep = kp.assemble_report("角色方法", huge, "merge", ctx_budget=16384)
        self.assertTrue(rep["truncated"])
        self.assertLessEqual(rep["total_tokens"], 16384)

    def test_小context不截断(self) -> None:
        rep = kp.assemble_report("角色方法", "短上下文", "plan", ctx_budget=32768)
        self.assertFalse(rep["truncated"])

    def test_roleprompt与契约不被截(self) -> None:
        huge = "字" * 100000
        text = kp.assemble("角色方法正文", huge, "merge", ctx_budget=2000)
        self.assertIn("角色方法正文", text)              # role_prompt 完整
        self.assertIn(kp.CONTRACT_TEXT["merge"], text)   # 契约段完整


if __name__ == "__main__":
    unittest.main()
