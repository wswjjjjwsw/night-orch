"""tests.test_ledger —— 事件溯源账本：append / 读回 round-trip / 三态读 / 派生视图。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.infrastructure.journal.stage_ledger import (  # noqa: E402
    Ledger, LedgerError, ST_PENDING, ST_SUBMITTED, ST_VERIFIED,
    EV_STAGE_SUBMIT, EV_STAGE_VERIFIED, EV_STAGE_REWORK, EV_REDO, EV_FREEZE)


class TestLedger(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="orch-ledger-test-"))
        self.path = self.tmp / "ledger.jsonl"
        self.led = Ledger.at(self.path)

    def test_空账(self):
        self.assertEqual(self.led.read(), [])
        self.assertEqual(self.led.status(0), ST_PENDING)
        # 空账：三个环节都 pending，最小未 verified 环节 = -1
        self.assertEqual(self.led.current_stage([-1, 0, 1]), -1)

    def test_round_trip(self):
        e1 = self.led.append(EV_STAGE_SUBMIT, n=-1, name="入口SOP", form="node")
        self.assertTrue(e1.ts)  # ISO 8601 非空
        self.led.append(EV_STAGE_VERIFIED, n=-1, artifact="ENTRY.md")
        back = self.led.read()
        self.assertEqual(len(back), 2)
        self.assertEqual(back[0].event, EV_STAGE_SUBMIT)
        self.assertEqual(back[0].n, -1)
        self.assertEqual(back[0].data["name"], "入口SOP")
        self.assertEqual(back[1].data["artifact"], "ENTRY.md")
        # 磁盘上确实是只增的一行一行
        lines = [l for l in self.path.read_text(encoding="utf-8").splitlines() if l.strip()]
        self.assertEqual(len(lines), 2)
        self.assertEqual(json.loads(lines[1])["event"], EV_STAGE_VERIFIED)

    def test_三态读(self):
        self.assertEqual(self.led.status(0), ST_PENDING)
        self.led.append(EV_STAGE_SUBMIT, n=0, name="问题界定", form="node")
        self.assertEqual(self.led.status(0), ST_SUBMITTED)
        self.led.append(EV_STAGE_VERIFIED, n=0, artifact="00-问题界定.md")
        self.assertEqual(self.led.status(0), ST_VERIFIED)
        # 打回 => 回到 submitted（后出现覆盖先出现）
        self.led.append(EV_STAGE_REWORK, n=0, why="缺现象表")
        self.assertEqual(self.led.status(0), ST_SUBMITTED)
        # 定向回环（arb）同样使它脱离 verified
        self.led.append(EV_STAGE_VERIFIED, n=0, artifact="00-问题界定.md")
        self.led.append(EV_REDO, n=0, why="冲突裁决回环")
        self.assertEqual(self.led.status(0), ST_SUBMITTED)

    def test_current_stage(self):
        self.assertEqual(self.led.current_stage([-1, 0, 1]), -1)
        self.led.append(EV_STAGE_VERIFIED, n=-1, artifact="ENTRY.md")
        self.assertEqual(self.led.current_stage([-1, 0, 1]), 0)
        self.led.append(EV_STAGE_VERIFIED, n=0, artifact="00.md")
        self.led.append(EV_STAGE_VERIFIED, n=1, artifact="01.md")
        self.assertIsNone(self.led.current_stage([-1, 0, 1]))

    def test_派生视图(self):
        self.led.append(EV_STAGE_SUBMIT, n=-1, name="入口SOP", form="node")
        self.led.append(EV_STAGE_VERIFIED, n=-1, artifact="ENTRY.md")
        self.led.append(EV_STAGE_SUBMIT, n=0, form="node", retry=True)
        self.led.append(EV_FREEZE)  # 文件级事件，n=None
        view = self.led.derive()
        self.assertEqual(view["n_events"], 4)
        self.assertEqual(view["verified"], [-1])
        self.assertIsNotNone(view["frozen"])
        stages = {s["n"]: s for s in view["stages"]}
        self.assertEqual(stages[-1]["status"], ST_VERIFIED)
        self.assertEqual(stages[0]["status"], ST_SUBMITTED)
        self.assertEqual(stages[0]["tries"], 1)

    def test_write_view(self):
        self.led.append(EV_STAGE_VERIFIED, n=-1, artifact="ENTRY.md")
        vp = self.led.write_view()
        self.assertTrue(vp.exists())
        self.assertEqual(vp.name, "ledger.json")
        obj = json.loads(vp.read_text(encoding="utf-8"))
        self.assertEqual(obj["verified"], [-1])

    def test_坏行_raise(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("{not json}\n", encoding="utf-8")
        with self.assertRaises(LedgerError):
            self.led.read()

    def test_append_校验n(self):
        with self.assertRaises(LedgerError):
            self.led.append(EV_STAGE_SUBMIT, n="zero")


if __name__ == "__main__":
    unittest.main(verbosity=2)
