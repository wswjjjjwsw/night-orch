"""tests.test_registry —— 并发 submit 幂等 / 同 ID 冲突。"""
from __future__ import annotations

import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.contracts.design import DesignRequest  # noqa: E402
from design_system.infrastructure.storage.registry import RequestConflict, RequestRegistry  # noqa: E402


class TestRegistry(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.reg = RequestRegistry(Path(self.tmp.name) / "requests")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_并发同请求只登记一次(self):
        req = DesignRequest(request_id="same", goal="目标")
        results = []
        errors = []

        def worker() -> None:
            try:
                results.append(self.reg.register(req, "run-1"))
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        ts = [threading.Thread(target=worker) for _ in range(12)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 12)
        self.assertEqual({r[0] for r in results}, {"run-1"})
        self.assertEqual(sum(1 for r in results if r[1]), 1)   # 只有一个赢家

    def test_同ID不同内容冲突(self):
        self.reg.register(DesignRequest(request_id="x", goal="A"), "run-a")
        with self.assertRaises(RequestConflict):
            self.reg.register(DesignRequest(request_id="x", goal="B"), "run-b")

    def test_lookup(self):
        self.reg.register(DesignRequest(request_id="x", goal="A"), "run-a")
        rec = self.reg.lookup("x")
        self.assertEqual(rec["run_id"], "run-a")
        self.assertEqual(rec["digest"], DesignRequest(request_id="x", goal="A").digest())


if __name__ == "__main__":
    unittest.main(verbosity=2)
