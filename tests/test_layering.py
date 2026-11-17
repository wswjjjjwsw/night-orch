"""tests.test_layering —— 六层架构检查器（声明 + AST）的正例与负例。"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

_spec = importlib.util.spec_from_file_location(
    "check_layers", ROOT / "tools" / "check_layers.py")
check_layers = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_layers)   # type: ignore[union-attr]

LAYER_DECLS = {
    "contracts": {"layer": "L0", "name": "contracts", "owns": ["合同"],
                  "exports": ["design_system.contracts.*"], "depends_on": {},
                  "io": False},
    "infrastructure": {"layer": "L1", "name": "infrastructure", "owns": ["I/O"],
                       "exports": ["design_system.infrastructure.*"],
                       "depends_on": {"L0": ["design_system.contracts.*"]},
                       "io": True},
    "kernel": {"layer": "L2", "name": "kernel", "owns": ["内核"],
               "exports": ["design_system.kernel.*"],
               "depends_on": {"L0": ["design_system.contracts.*"]}, "io": False},
    "cognition": {"layer": "L3", "name": "cognition", "owns": ["策略"],
                  "exports": ["design_system.cognition.*"],
                  "depends_on": {"L0": ["design_system.contracts.*"],
                                 "L2": ["design_system.kernel.public"]}, "io": False},
    "orchestration": {"layer": "L4", "name": "orchestration", "owns": ["编排"],
                      "exports": ["design_system.orchestration.*"],
                      "depends_on": {"L0": ["design_system.contracts.*"]},
                      "io": False},
    "entrypoints": {"layer": "L5", "name": "entrypoints", "owns": ["入口"],
                    "exports": ["design_system.entrypoints.*"],
                    "depends_on": {"L0": ["design_system.contracts.*"],
                                   "L1": ["design_system.infrastructure.*"],
                                   "L2": ["design_system.kernel.*"],
                                   "L3": ["design_system.cognition.*"],
                                   "L4": ["design_system.orchestration.*"]},
                    "io": True},
}


def _write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(textwrap.dedent(text), encoding="utf-8")


def _make_tree(root: Path) -> None:
    base = root / "src" / "design_system"
    for name, decl in LAYER_DECLS.items():
        _write(base, "%s/__init__.py" % name, "")
        _write(base, "%s/layer.json" % name, json.dumps(decl))
    _write(base, "__init__.py", "")


class TestLayeringNegative(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        _make_tree(self.root)
        base = self.root / "src" / "design_system"
        _write(base, "kernel/bad_io.py", "import os\n")
        _write(base, "kernel/priv.py", "")
        _write(base, "kernel/public.py", "")
        _write(base, "cognition/bad_private.py",
               "from design_system.kernel.priv import x\n")
        _write(base, "cognition/bad_infra.py",
               "from design_system.infrastructure.storage.x import y\n")
        _write(base, "infrastructure/bad_reverse.py",
               "from design_system.kernel.bad_io import y\n")
        _write(base, "kernel/acycle.py", "from design_system.kernel.bcycle import z\n")
        _write(base, "kernel/bcycle.py", "from design_system.kernel.acycle import z\n")
        _write(base, "unassigned.py", "x = 1\n")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_负例命中(self):
        result = check_layers.check(self.root)
        rules = {v["rule"] for v in result["violations"]}
        self.assertIn("illegal_io", rules)
        self.assertIn("private_import", rules)
        self.assertIn("reverse_dependency", rules)
        self.assertIn("infrastructure_leak", rules)
        self.assertIn("cycle", rules)
        self.assertIn("unassigned_source", rules)


class TestRepoLayers(unittest.TestCase):
    def test_本仓库零违规(self):
        result = check_layers.check(ROOT)
        self.assertEqual(result["violations"], [], result["violations"][:5])
        self.assertEqual(result["cycles"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
