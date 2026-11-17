"""tests.test_kernel_independence —— L2 内核独立性与策略可替换验证。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.cognition.policies.design_policy import DesignPolicy  # noqa: E402
from tests.stub_tree import make_offline  # noqa: E402


class TestKernelIndependence(unittest.TestCase):
    def test_导入内核不拉起任何上层或L1模块(self):
        code = (
            "import sys\n"
            "import design_system.kernel.scheduler.engine\n"
            "bad = [m for m in sys.modules if m.startswith((\n"
            "  'design_system.infrastructure', 'design_system.cognition',\n"
            "  'design_system.orchestration', 'design_system.entrypoints'))]\n"
            "print(bad)\n"
            "raise SystemExit(1 if bad else 0)\n")
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT / "src")
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True,
                              text=True, env=env, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


class _AlwaysDirectPolicy(DesignPolicy):
    def direct_delivery(self, node) -> bool:
        return True


class TestPolicySwap(unittest.TestCase):
    def _run(self, policy, responder):
        run_dir = Path(tempfile.mkdtemp())
        eng, runner, store = make_offline(run_dir, responder=responder,
                                          policy=policy)
        eng.start(run_id="r", input_text="任务")
        rc = eng.run()
        return rc, eng.tree, runner

    def test_替换策略无需修改内核(self):
        from design_system.entrypoints.cli.tree import offline_responder
        from design_system.infrastructure.config.roles_loader import load_roles
        cfg = load_roles(ROOT / "config" / "roles.yaml")
        p1 = DesignPolicy(cfg, plan_audit_mode="off")
        p2 = _AlwaysDirectPolicy(cfg, plan_audit_mode="off")

        def direct(prompt: str, params: dict) -> str:
            act = params.get("act")
            if act == "plan":
                return json.dumps({"要点": ["直接写"], "直接交付": True},
                                  ensure_ascii=False)
            if act == "leaf":
                return json.dumps({"reply": "# 结论\n\n策略替换后的正文。",
                                   "未决": []}, ensure_ascii=False)
            return offline_responder(prompt, params)

        rc1, tree1, _ = self._run(p1, offline_responder)
        rc2, tree2, _ = self._run(p2, direct)
        self.assertEqual(rc1, 0)
        self.assertEqual(rc2, 0)
        # 同一内核：策略 A 分治（有子节点），策略 B 零叶直接交付
        self.assertGreater(len(tree1.children("root")), 0)
        self.assertEqual(len(tree2.children("root")), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
