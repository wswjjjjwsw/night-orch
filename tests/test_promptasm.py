"""tests.test_promptasm —— 五层装配 L0..L4 + 预算截断。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.contracts.stages import Decl  # noqa: E402
from design_system.infrastructure.execution.promptasm import PromptAsm  # noqa: E402
from design_system.infrastructure.storage.stages_loader import load_stages

STAGES = ROOT / "config" / "stages.yaml"


class TestPromptAsm(unittest.TestCase):
    def setUp(self) -> None:
        self.decl = load_stages(STAGES)

    def test_含五层与预算(self):
        asm = PromptAsm(ROOT, budget=4000)
        built = asm.assemble_report(self.decl.get(2), upstream_text="上游产物示例")
        text, rep = built["text"], built["report"]
        self.assertIn("L0 · 系统框", text)
        self.assertIn("L1 · 环节骨架", text)
        self.assertIn("L4 · 这一拍", text)
        self.assertLessEqual(rep.total, 4000)
        self.assertIn("budget=4000", "\n".join(rep.lines()))

    def test_知识层进入_L3(self):
        asm = PromptAsm(ROOT, budget=8000)
        text = asm.assemble(self.decl.get(2))     # stage 2 的 l3 = [打分.md]
        self.assertIn("L3 · 知识层", text)
        self.assertIn("打分", text)

    def test_预算小则截断可选层(self):
        asm = PromptAsm(ROOT, budget=600)         # 必说项之外的余量极小
        built = asm.assemble_report(self.decl.get(2), upstream_text="X" * 3000)
        rep = built["report"]
        self.assertTrue(rep.truncated or rep.omitted)
        # 必说项永不丢
        self.assertIn("L0 · 系统框", built["text"])
        self.assertIn("L1 · 环节骨架", built["text"])

    def test_必说项超预算仍返回(self):
        asm = PromptAsm(ROOT, budget=10)
        built = asm.assemble_report(self.decl.get(2))
        self.assertIn("L0 · 系统框", built["text"])
        self.assertTrue(built["report"].over_budget)


if __name__ == "__main__":
    unittest.main(verbosity=2)
