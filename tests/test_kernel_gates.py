"""kernel.gates 单测（五道硬闸 + 记账）。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.kernel.actions import gates as kg  # noqa: E402
from design_system.infrastructure.storage.tree_store import Store  # noqa: E402


class TestFiveGates(unittest.TestCase):
    def test_闸1_may_spawn(self) -> None:
        self.assertIsNone(kg.gate_may_spawn(True, True))
        self.assertIsNone(kg.gate_may_spawn(False, False))
        v = kg.gate_may_spawn(False, True)
        self.assertIsNotNone(v)
        self.assertIn("越权", v.detail)

    def test_闸2_children_per_round(self) -> None:
        self.assertIsNone(kg.gate_children_per_round(3, limit=3))
        self.assertIsNotNone(kg.gate_children_per_round(4, limit=3))

    def test_闸3_min_shape(self) -> None:
        self.assertIsNone(kg.gate_min_shape(8192, 3000, 4096, 1500))
        self.assertIsNotNone(kg.gate_min_shape(1000, 3000, 4096, 1500))
        self.assertIsNotNone(kg.gate_min_shape(8192, 200, 4096, 1500))
        # None 表示不设该下限
        self.assertIsNone(kg.gate_min_shape(1000, 200, None, None))

    def test_闸4_nodes_max(self) -> None:
        self.assertIsNone(kg.gate_nodes_max(77, 3, 80))
        self.assertIsNotNone(kg.gate_nodes_max(78, 5, 80))
        allowed, dropped = kg.clamp_nodes(78, 5, 80)
        self.assertEqual((allowed, dropped), (2, 3))

    def test_闸5_max_rounds(self) -> None:
        self.assertIsNone(kg.gate_max_rounds(8, 8))
        self.assertIsNotNone(kg.gate_max_rounds(9, 8))

    def test_闸名清单(self) -> None:
        self.assertEqual(
            list(kg.HARD_GATES),
            ["may_spawn", "children_per_round", "min_shape", "nodes_max", "max_rounds"],
        )


class TestViolations(unittest.TestCase):
    def test_内存记账(self) -> None:
        rec = kg.Violations()
        rec.record(kg.Violation("g", "d"))
        self.assertEqual(len(rec.all()), 1)
        self.assertEqual(rec.read()[0]["gate"], "g")

    def test_落盘记账(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            st = Store(td)
            rec = kg.Violations(store=st)
            rec.record(kg.Violation("nodes_max", "越顶"))
            rows = st.read_jsonl("violations.jsonl")
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["gate"], "nodes_max")
            self.assertIn("at", rows[0])  # 自动 ISO 时间戳


if __name__ == "__main__":
    unittest.main()
