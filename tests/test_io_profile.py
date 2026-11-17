"""tests.test_io_profile —— 环节的输入/输出形态声明（owner 2026-10-17 夜）。

守三件事：
1. ``stages.yaml`` 的 ``io:`` 只接受三个已知值，拼错的**当场报错**，不静默当默认；
2. ``Decl.without`` 逐单覆盖重建（``_stage_to_raw`` 往返）不能把 ``io`` 弄丢；
3. 声明了才渲染形态提示，没声明**一个字都不多花**。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.contracts.stages import (IO_BALANCED, IO_PROFILES, IO_READ, IO_WRITE,  # noqa: E402
                       Decl, DeclError, StageSpec)
from design_system.infrastructure.execution.promptasm import PromptAsm  # noqa: E402
from design_system.infrastructure.storage.stages_loader import load_stages

STAGES = ROOT / "config" / "stages.yaml"


class TestIoField(unittest.TestCase):
    def test_三个值是约定的(self):
        self.assertEqual(set(IO_PROFILES), {"read-heavy", "write-heavy", "balanced"})

    def test_解析与取值(self):
        decl = load_stages(STAGES)
        self.assertEqual(decl.get(0).io, IO_BALANCED)     # 取证 + 写现象表
        self.assertEqual(decl.get(8).io, IO_READ)          # 审核类：读远多于写
        self.assertEqual(decl.get(2).io, IO_WRITE)         # 打分写清单
        self.assertEqual(decl.get(3).io, "")               # tree：prompt 走内核，不声明

    def test_非法值当场报错(self):
        with self.assertRaises(DeclError):
            Decl.from_dict({"version": 1, "stages": [
                {"n": 0, "name": "x", "form": "node", "prompt": "p", "artifact": "a",
                 "io": "heavy"}]})

    def test_逐单覆盖重建不丢_io(self):
        eff = load_stages(STAGES).without([-1])
        self.assertEqual(eff.get(0).io, IO_BALANCED)
        self.assertEqual(eff.get(9).io, IO_READ)


class TestIoRender(unittest.TestCase):
    def setUp(self):
        self.asm = PromptAsm(ROOT)

    def _spec(self, **kw):
        base = dict(n=0, name="问题界定", form="node", prompt="prompts/orchestration/00-scope.md",
                    artifact="00-问题界定.md", gate="stage-close")
        base.update(kw)
        return StageSpec(**base)

    def test_声明了就有形态提示(self):
        text = self.asm._l4(self._spec(io=IO_READ))
        self.assertIn("读重写轻", text)
        self.assertIn("read-heavy", text)
        self.assertIn("grep -n", text)          # 给出的是可执行动作，不是空话

    def test_没声明就不多花字(self):
        text = self.asm._l4(self._spec())
        self.assertNotIn("这一拍的形态", text)
        self.assertNotIn("read-heavy", text)

    def test_三种形态各有各的话(self):
        self.assertIn("读写都重", self.asm._l4(self._spec(io=IO_BALANCED)))
        self.assertIn("写重读少", self.asm._l4(self._spec(io=IO_WRITE)))

    def test_形态出现在_L4_层(self):
        built = self.asm.assemble(self._spec(io=IO_READ))
        l4 = built.split("===== L4")[1]
        self.assertIn("这一拍的形态", l4)


if __name__ == "__main__":
    unittest.main(verbosity=2)