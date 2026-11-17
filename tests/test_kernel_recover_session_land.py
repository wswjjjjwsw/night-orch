"""kernel.recover / kernel.session / kernel.land 单测。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.kernel.actions.acts import Tree                          # noqa: E402
from design_system.kernel.lifecycle.land import Land                          # noqa: E402
from design_system.kernel.lifecycle.nodes import Node, POST_DONE, POST_RUNNING  # noqa: E402
from design_system.kernel.lifecycle.recover import Recover                    # noqa: E402
from design_system.infrastructure.storage.session import Session, session_id        # noqa: E402
from design_system.infrastructure.storage.tree_store import Store                        # noqa: E402


class TestRecover(unittest.TestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()))
        self.store.ensure_dirs()
        self.tree = Tree(run_id="r")
        self.tree.add(Node(id="root", role="根", state=POST_DONE))
        self.tree.add(Node(id="root.c1.0", parent="root", role="执行",
                           state=POST_RUNNING, llaat_id="t-nope"))

    def test_requeue_when_not_found(self):
        rec = Recover(self.store, client=None).reconcile(self.tree)
        self.assertEqual(rec["checked"], ["root.c1.0"])
        self.assertEqual(self.tree.get("root.c1.0").state, "待跑")

    def test_once_only(self):
        r = Recover(self.store)
        r.reconcile(self.tree)
        again = r.reconcile(self.tree)
        self.assertTrue(again.get("skipped") or again.get("once"))

    def test_client_says_failed(self):
        class C:
            def get(self, tid):
                return {"state": "failed"}
        self.tree.get("root.c1.0").state = POST_RUNNING
        rec = Recover(self.store, client=C()).reconcile(self.tree)
        self.assertEqual(rec["marked_failed"], ["root.c1.0"])
        self.assertEqual(self.tree.get("root.c1.0").state, "失败")


class TestSession(unittest.TestCase):
    def test_session_id_stable(self):
        self.assertEqual(session_id("run1", "root"), "run1::root")
        self.assertEqual(session_id("run1", "root"), session_id("run1", "root"))

    def test_setup_agent_dir(self):
        run_dir = Path(tempfile.mkdtemp())
        s = Session(run_dir)
        d = s.setup_agent_dir()
        self.assertTrue((d / "models.json").exists())
        self.assertTrue((d / "settings.json").exists())
        models = json.loads((d / "models.json").read_text())
        prov = models["providers"]["bonsai"]
        self.assertEqual(prov["models"][0]["compat"]["thinkingFormat"],
                         "qwen-chat-template")
        self.assertIn("8091", prov["baseUrl"])
        # ★ 绝不落 ~/.pi/agent
        self.assertNotIn(str(Path.home() / ".pi"), str(d))

    def test_history_roundtrip(self):
        run_dir = Path(tempfile.mkdtemp())
        s = Session(run_dir)
        s.setup_agent_dir()
        s.write_history("run1::root", "第1轮原文")
        self.assertIn("第1轮原文", s.read_history("run1::root"))


class TestLand(unittest.TestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()))
        self.store.ensure_dirs()
        self.land = Land(self.store)

    def test_node_text_prefers_doc(self):
        n = Node(id="root.c1.0", role="执行", reply="回话",
                 result={"doc": "正文", "reply": "回话"})
        self.assertEqual(self.land.node_text(n), "正文")

    def test_write_and_collect(self):
        n = Node(id="root.c1.0", role="执行", reply="回话")
        self.land.write_node_doc(n, "正文内容")
        self.assertTrue(self.store.doc_path("root.c1.0").exists())
        t = Tree(run_id="r")
        t.add(n)
        got = {n.id: text for (n, text) in self.land.collect(t)}
        self.assertIn("正文内容", got["root.c1.0"])


if __name__ == "__main__":
    unittest.main()
