"""tests.test_gate —— 收口闸三种返回码（0 过 / 1 判据不过 / 2 材料错）。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.infrastructure.storage.files import LocalFiles  # noqa: E402
from design_system.infrastructure.execution.gate import (  # noqa: E402
    RC_CLOSE, RC_MATERIAL, RC_REWORK, Gate, GateError)


class TestGate(unittest.TestCase):
    files = LocalFiles()
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="orch-gate-"))

    def test_rc0_非空产物(self):
        p = self.tmp / "ENTRY.md"
        p.write_text("有内容", encoding="utf-8")
        self.assertEqual(Gate.check("entry-check", p, self.files), RC_CLOSE)

    def test_rc1_空产物(self):
        p = self.tmp / "FINAL.md"
        p.write_text("   \n", encoding="utf-8")
        self.assertEqual(Gate.check("deliver-gate", p, self.files), RC_REWORK)

    def test_rc1_verdict不通过(self):
        p = self.tmp / "review-08.json"
        p.write_text('{"verdict": "需修改"}', encoding="utf-8")
        self.assertEqual(Gate.check("review-gate", p, self.files), RC_REWORK)

    def test_rc1_json不可解析(self):
        p = self.tmp / "fidelity-10.json"
        p.write_text("not json", encoding="utf-8")
        self.assertEqual(Gate.check("fidelity-gate", p, self.files), RC_REWORK)

    def test_rc2_产物缺失(self):
        self.assertEqual(Gate.check("stage-close", self.tmp / "nope.md", self.files), RC_MATERIAL)

    def test_rc0_verdict通过(self):
        p = self.tmp / "review-08.json"
        p.write_text('{"verdict": "通过"}', encoding="utf-8")
        self.assertEqual(Gate.check("review-gate", p, self.files), RC_CLOSE)

    def test_未知闸_raise(self):
        with self.assertRaises(GateError):
            Gate.check("no-such-gate", self.tmp / "x", self.files)

    def test_注册表(self):
        self.assertIn("entry-check", Gate.registered())
        self.assertIn("stage-close", Gate.registered())


if __name__ == "__main__":
    unittest.main(verbosity=2)
