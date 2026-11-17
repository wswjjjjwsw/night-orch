"""orch.tree_exec 单测（起内核子进程 → StageResult；未就绪返回明确错误）。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.contracts.stages import Decl, StageSpec, TreeBinding      # noqa: E402
from design_system.orchestration.stages.executor import StageContext                   # noqa: E402
from design_system.infrastructure.execution.tree_exec import TreeExecutor                  # noqa: E402


def _spec(executor="bin/tree", **kw) -> StageSpec:
    tb = TreeBinding(
        executor=executor,
        argv=["run", "--input", "{input}", "--run-id", "{run_id}"],
        input_globs=["00-*.md", "01-*.md"],
        run_dir="staging/{req_id}/tree-s3",
        produces="out/迭代计划.md",
        pending="out/未决清单.md",
        **kw)
    return StageSpec(n=3, name="设计推敲", form="tree", covers=[3, 4, 5],
                     prompt="prompts/orchestration/03-design-tree.md", artifact="07-迭代计划.md",
                     gate="stage-close", l3=[], tree=tb)


class TestTreeExec(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.staging = self.base / "staging" / "reqX"
        self.staging.mkdir(parents=True)
        (self.staging / "00-问题界定.md").write_text("# 问题界定（桩）\n", encoding="utf-8")
        (self.staging / "01-需求结构化.md").write_text("# 需求结构化（桩）\n", encoding="utf-8")
        self.spec = _spec()
        self.decl = Decl(version=1, stages=[self.spec], delivery=[], meta={}, source=None)
        self.ctx = StageContext(req_id="reqX", root=ROOT, staging_dir=self.staging,
                                decl=self.decl, client=None)

    def test_run_dir_resolution(self):
        rd = TreeExecutor()._run_dir(self.spec, self.ctx)
        self.assertEqual(rd, ROOT / "staging" / "reqX" / "tree-s3")

    def test_build_argv_substitutes(self):
        argv = TreeExecutor()._build_argv(self.spec, self.ctx,
                                          ROOT / "staging" / "reqX" / "tree-s3", [])
        self.assertIn("run", argv)
        self.assertIn(str(self.staging), argv)          # {input}
        self.assertIn("reqX", argv)                      # {run_id}
        self.assertIn("--run-dir", argv)
        self.assertIn("--input-globs", argv)

    def test_kernel_not_ready_returns_error(self):
        spec = _spec(executor="kernel/bin/does-not-exist")
        res = TreeExecutor().run(spec, self.ctx)
        self.assertNotEqual(res.status, "ok")
        self.assertIn("不存在", res.notes)

    def test_end_to_end_offline_subprocess(self):
        os.environ["ORCH_TREE_OFFLINE"] = "1"
        try:
            res = TreeExecutor().run(self.spec, self.ctx)
        finally:
            os.environ.pop("ORCH_TREE_OFFLINE", None)
        # 若启动器不可执行（未 chmod +x），应返回明确环境错而非静默成功
        if res.status != "ok":
            self.assertIn(res.exit_class, ("环境",))
            self.assertTrue(res.notes)
        else:
            self.assertTrue(res.artifact)
            self.assertTrue(Path(res.artifact).exists())
            self.assertGreater(Path(res.artifact).stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()
