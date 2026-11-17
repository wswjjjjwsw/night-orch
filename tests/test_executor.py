"""tests.test_executor —— dispatch + 统一接口 + tree 执行器未就绪的明确错误。"""
from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.contracts.stages import Decl, StageSpec  # noqa: E402
from design_system.orchestration.stages.executor import (  # noqa: E402
    EXIT_ENV, ST_ABORT, ST_OK, StageContext, StageExecutor, StageResult,
    dispatch)
from design_system.infrastructure.execution.node_exec import NodeExecutor  # noqa: E402
from design_system.infrastructure.execution.tree_exec import TreeExecutor  # noqa: E402
from design_system.infrastructure.storage.stages_loader import load_stages
from tests.stub_llaat import StubLlaat  # noqa: E402

STAGES = ROOT / "config" / "stages.yaml"


class TestDispatch(unittest.TestCase):
    def setUp(self) -> None:
        self.decl = load_stages(STAGES)
        self.ctx = StageContext(req_id="t", root=ROOT,
                                staging_dir=Path("/tmp/none"), decl=self.decl,
                                client=StubLlaat(),
                                executors={"node": NodeExecutor(),
                                           "tree": TreeExecutor()})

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


class TestTreeExecutorNotReady(unittest.TestCase):
    """★ T04 已接线 tree 执行器；此测试守「内核未就绪时明确报错、绝不当成功」。

    用一个不存在的执行体路径构造「未就绪」（不再依赖「T04 未接线」这一历史状态，
    也**不**去起真内核子进程 —— 保持离线）。
    """

    def test_tree_内核未就绪_明确错误_不当成功(self):
        decl = load_stages(STAGES)
        ctx = StageContext(req_id="t", root=ROOT, staging_dir=Path("/tmp/none"),
                           decl=decl, client=StubLlaat())
        spec = decl.get(3)
        bad = replace(spec, tree=replace(spec.tree, executor="kernel/bin/__missing__"))
        res = TreeExecutor().run(bad, ctx)
        self.assertNotEqual(res.status, ST_OK)          # 绝不当成功
        self.assertEqual(res.status, ST_ABORT)
        self.assertEqual(res.exit_class, EXIT_ENV)
        self.assertIn("不存在", res.notes)
        self.assertFalse(res.receipts[0]["wired"])

    def test_tree_无tree绑定_防御兜底(self):
        spec = StageSpec(n=98, name="x", form="tree", prompt="p", artifact="a",
                         covers=[98], tree=None)
        ctx = StageContext(req_id="t", root=ROOT, staging_dir=Path("/tmp/none"),
                           decl=load_stages(STAGES), client=StubLlaat())
        res = TreeExecutor().run(spec, ctx)
        self.assertNotEqual(res.status, ST_OK)


class TestStageResult(unittest.TestCase):
    def test_ok_属性(self):
        self.assertTrue(StageResult(ST_OK).ok)
        self.assertFalse(StageResult(ST_ABORT).ok)


if __name__ == "__main__":
    unittest.main(verbosity=2)
