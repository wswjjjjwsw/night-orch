"""tests.test_contracts —— 公开合同 v1 的形状/版本/状态校验。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.contracts.design import (  # noqa: E402
    CONTRACT_VERSION, DELIVERY_VERIFIED, EXEC_FINISHED, EXEC_WAITING,
    ContractError, DesignRequest, DesignResult, Manifest, OpenItem)


class TestDesignRequest(unittest.TestCase):
    def _req(self, **kw):
        base = dict(request_id="r1", goal="做一个设计")
        base.update(kw)
        return DesignRequest(**base)

    def test_版本不匹配直接报错(self):
        with self.assertRaises(ContractError):
            self._req(contract_version="design.v0").validate()

    def test_必填缺失报错(self):
        with self.assertRaises(ContractError):
            DesignRequest(request_id="", goal="x").validate()
        with self.assertRaises(ContractError):
            DesignRequest(request_id="r", goal="").validate()

    def test_params白名单(self):
        with self.assertRaises(ContractError):
            self._req(params={"unknown": 1}).validate()
        self._req(params={"budget_exploration_calls": 3}).validate()

    def test_digest稳定且与键顺序无关(self):
        a = self._req(params={"budget_exploration_calls": 3, "nodes_max": 8})
        b = self._req(params={"nodes_max": 8, "budget_exploration_calls": 3})
        self.assertEqual(a.digest(), b.digest())
        c = self._req(goal="换一个目标")
        self.assertNotEqual(a.digest(), c.digest())

    def test_roundtrip(self):
        r = self._req(materials=["m1"], delivery_requirements=["d1"])
        self.assertEqual(DesignRequest.from_obj(r.to_obj()).digest(), r.digest())


class TestDesignResult(unittest.TestCase):
    def test_waiting必须说明等待谁(self):
        r = DesignResult(run_id="x", execution=EXEC_WAITING)
        with self.assertRaises(ContractError):
            r.validate()
        r.waiting_on = {"kind": "worker", "detail": "等推进"}
        r.validate()

    def test_交付状态只在FINISHED后(self):
        r = DesignResult(run_id="x", execution="RUNNING", delivery=DELIVERY_VERIFIED)
        with self.assertRaises(ContractError):
            r.validate()

    def test_roundtrip(self):
        r = DesignResult(run_id="x", execution=EXEC_FINISHED,
                         delivery=DELIVERY_VERIFIED,
                         manifest=Manifest(version=1),
                         open_items=[OpenItem("q", blocking=False)])
        back = DesignResult.from_obj(r.to_obj())
        self.assertEqual(back.execution, EXEC_FINISHED)
        self.assertEqual(back.delivery, DELIVERY_VERIFIED)
        self.assertEqual(back.contract_version, CONTRACT_VERSION)


if __name__ == "__main__":
    unittest.main(verbosity=2)
