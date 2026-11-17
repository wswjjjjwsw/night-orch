"""tests.test_layering —— AST 分层检查器的正例与本仓库基线。

负例覆盖：orch↔kernel 私有 import、common 向上 import、领域直接 I/O、循环依赖。
"""
from __future__ import annotations

import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import layering_check  # noqa: E402


def _write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(textwrap.dedent(text), encoding="utf-8")


class TestLayeringNegative(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        _write(self.root, "orch/__init__.py", "")
        _write(self.root, "kernel/__init__.py", "")
        _write(self.root, "common/__init__.py", "")
        _write(self.root, "orch/bad.py", """
            from kernel import engine
        """)
        _write(self.root, "kernel/bad.py", """
            import orch.cli
        """)
        _write(self.root, "common/bad.py", """
            from orch import cli
        """)
        _write(self.root, "kernel/gates.py", """
            import subprocess
        """)
        _write(self.root, "orch/a.py", """
            from orch import b
        """)
        _write(self.root, "orch/b.py", """
            from orch import a
        """)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_负例全部命中(self):
        result = layering_check.check(self.root)
        rules = {v["rule"] for v in result["violations"]}
        self.assertIn("R1_orch_imports_kernel", rules)
        self.assertIn("R1_kernel_imports_orch", rules)
        self.assertIn("R2_common_upward", rules)
        self.assertIn("R3_domain_io", rules)
        self.assertIn("R4_cycle", rules)


class TestLayeringRepo(unittest.TestCase):
    def test_本仓库无新增分层违规(self):
        result = layering_check.check(ROOT)
        self.assertEqual(result["violations"], [], result["violations"])
        self.assertEqual(result["cycles"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
