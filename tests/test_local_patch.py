"""tests.test_local_patch —— 局部补丁产新版本 / 复用旧版本 / 收束预算有界。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.infrastructure.storage.artifacts import ArtifactStore  # noqa: E402
from design_system.infrastructure.journal.budget_account import BudgetAccount, BudgetExhausted, BudgetLimits  # noqa: E402
from design_system.infrastructure.journal.run_journal import Journal  # noqa: E402
from design_system.orchestration.repair.local_patch import LocalPatcher, PatchError  # noqa: E402


class TestLocalPatch(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "run"
        self.j = Journal.writer(self.dir, "r")
        self.store = ArtifactStore(self.dir, self.j)
        self.budget = BudgetAccount(
            self.j, BudgetLimits(exploration_calls=4, convergence_calls=2))
        self.v1 = self.store.seal("plan.md", "# 计划\n\n旧的 A 节\n旧的 B 节\n")

    def tearDown(self) -> None:
        self.j.close()
        self.tmp.cleanup()

    def test_产出新版本且旧版本保留(self):
        patcher = LocalPatcher(self.store, self.j, self.budget,
                               runner=lambda p: "# 计划\n\n新的 A 节\n旧的 B 节\n")
        res = patcher.patch("plan.md", ["A 节结论错误"], evidence="src-1")
        self.assertEqual(res.artifact.version, 2)
        self.assertNotEqual(res.artifact.digest, self.v1.digest)
        self.assertTrue(Path(self.v1.ref).exists())          # 旧 blob 保留
        self.assertTrue(Path(res.artifact.ref).read_text(encoding="utf-8")
                        .startswith("# 计划\n\n新的 A 节"))
        self.assertEqual(self.budget.view()["convergence"]["used"], 1)
        self.assertEqual(self.budget.view()["exploration"]["used"], 0)

    def test_目标不存在报错(self):
        patcher = LocalPatcher(self.store, self.j, self.budget, runner=lambda p: "x")
        with self.assertRaises(PatchError):
            patcher.patch("nope.md", ["x"])

    def test_输出为空不冒充成功(self):
        patcher = LocalPatcher(self.store, self.j, self.budget, runner=lambda p: "")
        with self.assertRaises(PatchError):
            patcher.patch("plan.md", ["x"])

    def test_收束预算不足时不启动(self):
        self.budget.charge("convergence", 2)
        patcher = LocalPatcher(self.store, self.j, self.budget, runner=lambda p: "x")
        with self.assertRaises(BudgetExhausted):
            patcher.patch("plan.md", ["x"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
