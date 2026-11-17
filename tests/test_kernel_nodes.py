"""kernel.nodes 单测（20 字段 + 状态机 + 批次口径）。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.kernel.lifecycle import nodes as kn  # noqa: E402


class TestNodeFields(unittest.TestCase):
    def test_20字段(self) -> None:
        self.assertEqual(len(kn.NODE_FIELDS), 20)
        self.assertIn("验收标准", kn.NODE_FIELDS)
        self.assertIn("未决", kn.NODE_FIELDS)
        self.assertIn("batch", kn.NODE_FIELDS)

    def test_to_dict键逐字(self) -> None:
        n = kn.Node(id="root.c1.0", role="根")
        self.assertEqual(set(n.to_dict().keys()), set(kn.NODE_FIELDS))

    def test_roundtrip(self) -> None:
        n = kn.new_node("n-3-a", parent="root", role="执行", context="写 X",
                        judge={"chars_min": 1500}, 验收标准="X 说清", auth="doc/§X")
        d = n.to_dict()
        m = kn.Node.from_dict(d)
        self.assertEqual(m.to_dict(), d)

    def test_new_node中文键(self) -> None:
        n = kn.new_node("n", 验收标准="过", batch=2)
        self.assertEqual(n.验收标准, "过")
        self.assertEqual(n.batch, 2)


class TestStateMachine(unittest.TestCase):
    def test_合法迁移(self) -> None:
        n = kn.Node(id="x")
        for frm, to in [
            (kn.POST_PENDING, kn.POST_RUNNING),
            (kn.POST_RUNNING, kn.POST_WAITING),
            (kn.POST_WAITING, kn.POST_PENDING),
            (kn.POST_PENDING, kn.POST_RUNNING),
            (kn.POST_RUNNING, kn.POST_DONE),
            (kn.POST_RUNNING, kn.POST_FAILED),
        ]:
            n.state = frm
            kn.transition(n, to)
            self.assertEqual(n.state, to)

    def test_非法迁移被拒(self) -> None:
        n = kn.Node(id="x")
        for frm, to in [
            (kn.POST_DONE, kn.POST_RUNNING),
            (kn.POST_FAILED, kn.POST_PENDING),
            (kn.POST_PENDING, kn.POST_DONE),
            (kn.POST_WAITING, kn.POST_RUNNING),
            (kn.POST_WAITING, kn.POST_DONE),
        ]:
            n.state = frm
            with self.assertRaises(kn.NodesError):
                kn.transition(n, to)

    def test_终态封闭(self) -> None:
        self.assertEqual(kn.LEGAL_TRANSITIONS[kn.POST_DONE], frozenset())
        self.assertEqual(kn.LEGAL_TRANSITIONS[kn.POST_FAILED], frozenset())
        self.assertTrue(kn.is_terminal(kn.POST_DONE))
        self.assertTrue(kn.is_terminal(kn.POST_FAILED))
        self.assertFalse(kn.is_terminal(kn.POST_RUNNING))

    def test_未知状态(self) -> None:
        with self.assertRaises(kn.NodesError):
            kn.transition(kn.Node(id="x"), "不存在")


class TestBatch(unittest.TestCase):
    def test_按轮取批(self) -> None:
        kids = [
            kn.Node(id="a", parent="p", batch=1),
            kn.Node(id="b", parent="p", batch=1),
            kn.Node(id="c", parent="p", batch=2),
        ]
        self.assertEqual([n.id for n in kn.batch_children(kids, "p", 1)], ["a", "b"])
        self.assertEqual([n.id for n in kn.batch_children(kids, "p", 2)], ["c"])

    def test_等本批全终结(self) -> None:
        kids = [
            kn.Node(id="a", parent="p", batch=1, state=kn.POST_DONE),
            kn.Node(id="b", parent="p", batch=1, state=kn.POST_FAILED),  # 失败也是终态
            kn.Node(id="c", parent="p", batch=2, state=kn.POST_RUNNING),
        ]
        self.assertTrue(kn.all_batch_terminal(kids, "p", 1))
        self.assertFalse(kn.all_batch_terminal(kids, "p", 2))

    def test_空批返回False(self) -> None:
        self.assertFalse(kn.all_batch_terminal([], "p", 1))


class TestInvariants(unittest.TestCase):
    def test_轮数越界(self) -> None:
        n = kn.Node(id="x", state=kn.POST_RUNNING, round=9)
        probs = kn.check_invariants(n, max_rounds=8, has_children_in_wait=False)
        self.assertTrue(any("round" in p for p in probs))

    def test_合规(self) -> None:
        n = kn.Node(id="x", state=kn.POST_RUNNING, round=1)
        self.assertEqual(kn.check_invariants(n, max_rounds=8, has_children_in_wait=False), [])


if __name__ == "__main__":
    unittest.main()
