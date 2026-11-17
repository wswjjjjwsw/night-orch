"""kernel.store 单测（state.json 原子读写 + jsonl 追加 + doc/out 落盘）。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.infrastructure.storage.tree_store import JSONL_NAMES, Store, StoreError  # noqa: E402


class TestStore(unittest.TestCase):
    def setUp(self) -> None:
        self.td = tempfile.TemporaryDirectory()
        self.st = Store(Path(self.td.name) / "run")

    def tearDown(self) -> None:
        self.td.cleanup()

    def test_state_roundtrip(self) -> None:
        self.assertEqual(self.st.load_state()["nodes"], {})
        self.st.save_state({"nodes": {"root": {"state": "在跑"}}, "round": 2})
        got = self.st.load_state()
        self.assertEqual(got["nodes"]["root"]["state"], "在跑")
        self.assertEqual(got["round"], 2)

    def test_jsonl_append_and_read(self) -> None:
        self.st.append_jsonl("rounds.jsonl", {"role": "根", "act": "plan"})
        self.st.append_jsonl("rounds.jsonl", {"role": "执行", "act": None})
        rows = self.st.read_jsonl("rounds.jsonl")
        self.assertEqual(len(rows), 2)
        self.assertIn("at", rows[0])

    def test_jsonl_白名单(self) -> None:
        # ★ design-system-v1 §5.1：新增 facts.jsonl（事实账本）与 exposures.jsonl（暴露集）。
        self.assertEqual(
            set(JSONL_NAMES),
            {"rounds.jsonl", "violations.jsonl", "audit.jsonl", "pi-log.jsonl", "rescue.jsonl",
             "plan-audit.jsonl", "facts.jsonl", "exposures.jsonl"},
        )
        with self.assertRaises(StoreError):
            self.st.append_jsonl("不存在.jsonl", {})

    def test_doc_落盘(self) -> None:
        p = self.st.write_doc("root.c1.0", "节点正文")
        self.assertTrue(p.exists())
        self.assertEqual(self.st.read_doc("root.c1.0"), "节点正文\n")

    def test_out_落盘(self) -> None:
        self.st.write_out("迭代计划.md", "计划正文")
        self.assertEqual(self.st.read_out("迭代计划.md"), "计划正文\n")

    def test_heartbeat(self) -> None:
        self.st.heartbeat(3, {"nodes": 5})
        hb = self.st.read_heartbeat(3)
        self.assertEqual(hb["snapshot"], {"nodes": 5})
        self.assertIn("at", hb)
        self.assertIsNone(self.st.read_heartbeat(99))


if __name__ == "__main__":
    unittest.main()
