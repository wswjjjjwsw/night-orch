"""tests.test_orch_arb —— A3 仲裁：冲突裁决链 + 定向回环。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.infrastructure.storage.arbitration import Arb, Conflict  # noqa: E402


class TestArb(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def test_冲突裁决链_定向回环到最上游(self):
        # ⑧ 说回环节 3；⑩ 说回环节 9 ⇒ 冲突：先回哪个？
        conflicts = [
            {"id": "R1", "title": "迭代计划与驱动矛盾", "stage": 3, "where": "07-迭代计划.md:L12"},
            {"id": "F1", "title": "断言缺原文支撑", "stage": 9, "where": "claims.jsonl:c-014"},
        ]
        dec = Arb(self.d).resolve(conflicts)
        self.assertEqual(dec.target, 3)                 # 定向回环 = 最上游
        self.assertEqual(dec.chain, [3, 9])             # 裁决链（升序）
        roles = {a["id"]: a["role"] for a in dec.actions}
        self.assertIn("回环点", roles["R1"])
        self.assertIn("覆盖", roles["F1"])
        # 落账
        log = Arb(self.d).read_log()
        self.assertTrue(log)
        self.assertEqual(log[-1]["target"], 3)
        self.assertEqual(log[-1]["chain"], [3, 9])

    def test_单条冲突(self):
        dec = Arb().resolve([{"id": "R1", "title": "t", "stage": 5}])
        self.assertEqual(dec.target, 5)
        self.assertEqual(dec.chain, [5])

    def test_无冲突(self):
        dec = Arb(self.d).resolve([])
        self.assertIsNone(dec.target)
        self.assertEqual(dec.chain, [])

    def test_from_review_must_fix(self):
        review = {"verdict": "需修改", "must_fix": [
            {"id": "R1", "title": "a", "where": "w", "stage": "3"},
            {"id": "R2", "title": "b", "where": "w2", "stage": 9}]}
        cs = Arb.conflicts_from_review(review, source_stage=8)
        self.assertEqual([c.target for c in cs], [3, 9])
        self.assertEqual(cs[0].source, 8)

    def test_conflict_from_obj_bad(self):
        with self.assertRaises(ValueError):
            Conflict.from_obj({"id": "x"})               # 无 stage/target

    def test_审核产物驱动回环(self):
        # 端到端：审核产物 → conflicts → resolve
        review = {"must_fix": [{"id": "F1", "title": "断言缺原文", "where": "c-1", "stage": 9}]}
        cs = Arb.conflicts_from_review(review, source_stage=10)
        dec = Arb(self.d).resolve(cs)
        self.assertEqual(dec.target, 9)


if __name__ == "__main__":
    unittest.main(verbosity=2)
