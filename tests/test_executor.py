"""tests.test_executor —— dispatch + 统一接口 + tree 未接内核的明确错误。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from orch.decl import Decl, StageSpec  # noqa: E402
from orch.executor import (  # noqa: E402
    EXIT_ENV, ST_ABORT, ST_OK, StageContext, StageExecutor, StageResult,
    dispatch)
from orch.node_exec import NodeExecutor  # noqa: E402
from orch.tree_exec import TreeExecutor  # noqa: E402
from tests.stub_llaat import StubLlaat  # noqa: E402

STAGES = ROOT / "stages.yaml"


class TestDispatch(unittest.TestCase):
    def setUp(self) -> None:
        self.decl = Decl.load(STAGES)
        self.ctx = StageContext(req_id="t", root=ROOT,
                                staging_dir=Path("/tmp/none"), decl=self.decl,
                                client=StubLlaat())

    def test_node_分派(self):
        self.assertIsInstance(dispatch(self.decl.get(0), self.ctx), NodeExecutor)

    def test_tree_分派(self):
        self.assertIsInstance(dispatch(self.decl.get(3), self.ctx), TreeExecutor)

    def test_协议(self):
        self.assertIsInstance(dispatch(self.decl.get(0), self.ctx), StageExecutor)

    def test_未知form_raise(self):
        bad = StageSpec(n=99, name="x", form="weird", prompt="p", artifact="a")
        with self.assertRaises(Exception):
            dispatch(bad, self.ctx)


class TestTreeNotWired(unittest.TestCase):
    def test_tree_明确错误_不当成功(self):
        decl = Decl.load(STAGES)
        ctx = StageContext(req_id="t", root=ROOT, staging_dir=Path("/tmp/none"),
                           decl=decl, client=StubLlaat())
        res = TreeExecutor().run(decl.get(3), ctx)
        self.assertNotEqual(res.status, ST_OK)          # 绝不当成功
        self.assertEqual(res.status, ST_ABORT)
        self.assertEqual(res.exit_class, EXIT_ENV)
        self.assertIn("T04", res.notes)
        self.assertIn("kernel/bin/tree", res.notes)
        self.assertFalse(res.receipts[0]["wired"])


class TestStageResult(unittest.TestCase):
    def test_ok_属性(self):
        self.assertTrue(StageResult(ST_OK).ok)
        self.assertFalse(StageResult(ST_ABORT).ok)


if __name__ == "__main__":
    unittest.main(verbosity=2)
