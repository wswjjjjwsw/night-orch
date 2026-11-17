"""kernel.contract 单测（四契约正 / 负样例，键名逐字）。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.contracts import tree as kc  # noqa: E402
from design_system.contracts import judge as kj  # noqa: E402


class TestMerge(unittest.TestCase):
    def test_再派正(self) -> None:
        r = kc.check("merge", {"去向": "再派", "reply": "再派一批", "未决": [],
                               "下一批要点": ["A", "B"]}, may_spawn=True)
        self.assertTrue(r.ok, r.violations)

    def test_切分正(self) -> None:
        r = kc.check("merge", {"去向": "切分", "reply": "拆细", "未决": [],
                               "下一批要点": ["x"], "切分目标": ["n-3-a"]}, may_spawn=True)
        self.assertTrue(r.ok, r.violations)

    def test_收束正带uncovered(self) -> None:
        r = kc.check("merge", {"去向": "收束", "reply": "敲定", "未决": [],
                               "uncovered": [{"what": "w", "why": "y"}]}, may_spawn=True)
        self.assertTrue(r.ok, r.violations)

    def test_缺条件必填(self) -> None:
        r = kc.check("merge", {"去向": "收束", "reply": "敲定", "未决": []})
        self.assertFalse(r.ok)
        self.assertTrue(any("uncovered" in v for v in r.violations))

    def test_自创字段(self) -> None:
        r = kc.check("merge", {"去向": "收束", "reply": "x", "未决": [],
                               "uncovered": [], "自创": 1})
        self.assertFalse(r.ok)
        self.assertEqual(r.exit_class, kj.EXIT_SHAPE)
        self.assertTrue(any("自创字段" in v for v in r.violations))

    def test_对审计发现处置枚举(self) -> None:
        ok = kc.check("merge", {"去向": "收束", "reply": "x", "未决": [], "uncovered": [],
                                "对审计发现": [{"item": "i", "处置": "解掉", "说明": "s"}]})
        self.assertTrue(ok.ok, ok.violations)
        bad = kc.check("merge", {"去向": "收束", "reply": "x", "未决": [], "uncovered": [],
                                 "对审计发现": [{"item": "i", "处置": "乱写", "说明": "s"}]})
        self.assertFalse(bad.ok)


class TestSpawn(unittest.TestCase):
    def test_正(self) -> None:
        r = kc.check("spawn", {"children": [
            {"role": "执行", "summary": "子节点说明", "context": "c",
             "judge": {}, "验收标准": "s", "auth": "a"}]},
            may_spawn=True)
        self.assertTrue(r.ok, r.violations)

    def test_串角色越权(self) -> None:
        r = kc.check("spawn", {"children": [], "去向": "再派"}, may_spawn=True)
        self.assertTrue(r.越权)

    def test_child缺键(self) -> None:
        r = kc.check("spawn", {"children": [{"role": "执行"}]}, may_spawn=True)
        self.assertFalse(r.ok)
        self.assertTrue(any("缺键" in v for v in r.violations))

    def test_child自创字段(self) -> None:
        r = kc.check("spawn", {"children": [
            {"role": "执行", "summary": "子节点说明", "context": "c",
             "judge": {}, "验收标准": "s", "auth": "a", "多余": 1}]},
            may_spawn=True)
        self.assertFalse(r.ok)


class TestPlan(unittest.TestCase):
    def test_正(self) -> None:
        self.assertTrue(kc.check("plan", {"要点": ["块1", "块2"]}).ok)

    def test_空要点(self) -> None:
        self.assertFalse(kc.check("plan", {"要点": []}).ok)

    def test_自创字段(self) -> None:
        self.assertFalse(kc.check("plan", {"要点": ["x"], "多余": 1}).ok)


class TestLeaf(unittest.TestCase):
    def test_正(self) -> None:
        self.assertTrue(kc.check("leaf", {"reply": "r", "未决": [], "doc": "正文"},
                                 may_spawn=False).ok)

    def test_缺必填(self) -> None:
        self.assertFalse(kc.check("leaf", {"reply": "r"}, may_spawn=False).ok)

    def test_带children越权(self) -> None:
        r = kc.check("leaf", {"reply": "r", "未决": [], "children": []}, may_spawn=False)
        self.assertFalse(r.ok)
        self.assertTrue(r.越权)

    def test_kind已删(self) -> None:
        r = kc.check("leaf", {"reply": "r", "未决": [], "kind": "answer"}, may_spawn=False)
        self.assertFalse(r.ok)
        self.assertTrue(any("自创字段" in v for v in r.violations))


class TestContractErrors(unittest.TestCase):
    def test_未知act(self) -> None:
        with self.assertRaises(kc.ContractError):
            kc.check("nope", {})

    def test_payload非映射(self) -> None:
        r = kc.check("plan", ["不是dict"])
        self.assertFalse(r.ok)
        self.assertEqual(r.exit_class, kj.EXIT_SHAPE)


if __name__ == "__main__":
    unittest.main()
