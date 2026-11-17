"""tests.test_journal —— seq / 单写者锁 / 残缺末行恢复 / 快照。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.infrastructure.journal.run_journal import (  # noqa: E402
    Journal, JournalError, JournalLockBusy, fold_state)


class TestJournal(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "run"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_append_seq单调(self):
        with Journal.writer(self.dir, "run1") as j:
            j.append("RunStarted", request={"request_id": "r"})
            j.append("ActionPlanned", key="k1", step=1)
            j.append("Accepted", key="k1", step=1, cost={"calls": 1})
            self.assertEqual(j.last_seq, 3)
            self.assertEqual([e.seq for e in j.read()], [1, 2, 3])
        with Journal.writer(self.dir, "run1") as j2:
            j2.append("RunClosed", delivery="VERIFIED")
            self.assertEqual(j2.last_seq, 4)

    def test_残缺末行被截除并记诊断(self):
        with Journal.writer(self.dir, "run1") as j:
            j.append("RunStarted")
        with (self.dir / Journal.FILENAME).open("a", encoding="utf-8") as fh:
            fh.write('{"seq":2,"type":"RunClosed"')     # 半行，无换行
        with Journal.writer(self.dir, "run1") as j:
            self.assertEqual(j.recovery.truncated_bytes > 0, True)
            types = [e.type for e in j.read()]
            self.assertEqual(types, ["RunStarted", "JournalRecovered"])

    def test_完整中间行损坏必须停机(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / Journal.FILENAME).write_text(
            '{"seq":1,"type":"RunStarted","at":"","run_id":"r","payload":{}}\n'
            'not-json\n'
            '{"seq":2,"type":"RunClosed","at":"","run_id":"r","payload":{}}\n',
            encoding="utf-8")
        with self.assertRaises(JournalError):
            Journal.writer(self.dir, "r")

    def test_seq断裂必须停机(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / Journal.FILENAME).write_text(
            '{"seq":1,"type":"RunStarted","at":"","run_id":"r","payload":{}}\n'
            '{"seq":3,"type":"RunClosed","at":"","run_id":"r","payload":{}}\n',
            encoding="utf-8")
        with self.assertRaises(JournalError):
            Journal.writer(self.dir, "r")

    def test_单写者锁(self):
        j1 = Journal.writer(self.dir, "r")
        try:
            with self.assertRaises(JournalLockBusy):
                Journal.writer(self.dir, "r")
        finally:
            j1.close()

    def test_快照applied_seq(self):
        with Journal.writer(self.dir, "r") as j:
            j.append("RunStarted")
            j.append("RunFrozen", partial=False)
            p = j.write_snapshot({"frozen": True})
            self.assertTrue(p.exists())
            snap = j.load_snapshot()
            self.assertEqual(snap["applied_seq"], 2)
            self.assertTrue(j.snapshot_is_current())

    def test_reducer(self):
        with Journal.writer(self.dir, "r") as j:
            j.append("RunStarted")
            j.append("ActionPlanned", key="k", step=1, budget_kind="exploration",
                     reserved_calls=1)
            j.append("Accepted", key="k", step=1, budget_kind="exploration",
                     reserved_calls=1)
            j.append("BudgetCharged", kind="exploration", calls=1)
            j.append("ArtifactSealed", id="a.md", digest="d", ref="/b", version=1)
            j.append("RunClosed", delivery="VERIFIED", manifest={})
            st = fold_state(j.read())
            self.assertTrue(st["started"])
            self.assertEqual(st["budget"]["exploration"]["used"], 1)
            self.assertEqual(st["budget"]["exploration"]["reserved"], 0)
            self.assertIn("a.md", st["artifacts"])
            self.assertEqual(st["close"]["delivery"], "VERIFIED")

    def test_kill9_planned后恢复不重复采纳(self):
        """Planned 后 kill -9：恢复读回 Planned；补 Accepted 只采纳一次。"""
        import subprocess
        import sys as _sys
        import time
        code = (
            "import sys, time\n"
            "from pathlib import Path\n"
            "sys.path.insert(0, %r)\n"
            "from design_system.infrastructure.journal.run_journal import Journal\n"
            "j = Journal.writer(Path(sys.argv[1]), 'r')\n"
            "j.append('ActionPlanned', key='k', step=1, reserved_calls=1)\n"
            "Path(sys.argv[1], 'ready').write_text('1')\n"
            "time.sleep(30)\n" % str(ROOT))
        self.dir.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT / "src")
        p = subprocess.Popen([_sys.executable, "-c", code, str(self.dir)], env=env)
        try:
            for _ in range(200):
                if (self.dir / "ready").exists():
                    break
                time.sleep(0.01)
            self.assertTrue((self.dir / "ready").exists(), "子进程未就绪")
        finally:
            p.kill()
            p.wait(timeout=10)
        with Journal.writer(self.dir, "r") as j:
            self.assertEqual([e.type for e in j.read()], ["ActionPlanned"])
            j.append("Accepted", key="k", step=1, reserved_calls=1)
            accepted = [e for e in j.read() if e.type == "Accepted"]
            self.assertEqual(len(accepted), 1)

    def test_快照落后可判定重建(self):
        with Journal.writer(self.dir, "r") as j:
            j.append("RunStarted")
            j.write_snapshot({"started": True})
            self.assertTrue(j.snapshot_is_current())
            j.append("RunFrozen", partial=False)
            self.assertFalse(j.snapshot_is_current())
            rebuilt = fold_state(j.read())
            self.assertTrue(rebuilt["frozen"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
