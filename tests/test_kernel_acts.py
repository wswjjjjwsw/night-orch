"""kernel.acts 单测（Tree 容器 + 四 act 落树 + 两道闸）。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.kernel.actions.acts import Acts, ActsError, Tree                    # noqa: E402
from design_system.contracts.roles import Config                                 # noqa: E402
from design_system.kernel.lifecycle.nodes import Node, POST_PENDING                      # noqa: E402
from design_system.infrastructure.storage.tree_store import Store                                   # noqa: E402
from design_system.infrastructure.config.roles_loader import load_roles


def _cfg():
    return load_roles(ROOT / "config" / "roles.yaml")


def _acts(store=None):
    return Acts(_cfg(), store)


def _child(role="执行", **kw):
    base = {"role": role, "summary": "子节点说明（测试）", "context": "ctx",
            "judge": {"chars_min": 10}, "验收标准": "ok", "auth": "all"}
    base.update(kw)
    return base


class TestTree(unittest.TestCase):
    def test_add_get_children(self):
        t = Tree(run_id="r")
        t.add(Node(id="root", role="根"))
        t.add(Node(id="root.c1.0", parent="root", role="执行", batch=1))
        self.assertEqual(t.root().id, "root")
        self.assertEqual([c.id for c in t.children("root")], ["root.c1.0"])
        self.assertEqual([c.id for c in t.batch_children("root", 1)], ["root.c1.0"])
        self.assertEqual(t.batch_children("root", 2), [])

    def test_nodes_max_cap(self):
        t = Tree(run_id="r", nodes_max=2)
        self.assertTrue(t.add(Node(id="a")))
        self.assertTrue(t.add(Node(id="b")))
        self.assertFalse(t.add(Node(id="c")))     # 超顶硬截

    def test_state_roundtrip(self):
        t = Tree(run_id="r")
        t.add(Node(id="root", role="根", batch=0))
        t.add(Node(id="root.c1.0", parent="root", role="执行", batch=1, 未决=[{"what": "q"}]))
        back = Tree.from_state(t.to_state())
        self.assertEqual(back.node_ids(), t.node_ids())
        self.assertEqual(back.get("root.c1.0").未决, [{"what": "q"}])


class TestActsPlanSpawnMergeLeaf(unittest.TestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()))
        self.store.ensure_dirs()
        self.acts = _acts(self.store)
        self.tree = Tree(run_id="r")
        self.tree.add(Node(id="root", role="根"))

    def test_plan(self):
        node = self.tree.root()
        self.acts.plan(node, {"要点": ["a", "b"]})
        self.assertEqual(node.result["要点"], ["a", "b"])

    def test_spawn_creates_children(self):
        node = self.tree.root()
        out = self.acts.spawn(node, {"children": [_child(), _child("规划")]},
                              self.tree, batch=1)
        self.assertEqual(len(out.created), 2)
        kids = self.tree.children("root")
        self.assertEqual(kids[0].id, "root.c1.0")
        self.assertEqual(kids[0].role, "执行")
        self.assertEqual(kids[0].batch, 1)
        self.assertEqual(kids[0].state, POST_PENDING)
        self.assertEqual(kids[0].role_prompt, "prompts/cognition/执行.md")

    def test_spawn_clamps_children_per_round(self):
        node = self.tree.root()   # 根 max_children_per_round=4（2026-10-19）
        kids = [_child() for _ in range(5)]
        out = self.acts.spawn(node, {"children": kids}, self.tree, batch=1)
        self.assertEqual(len(out.created), 4)
        self.assertEqual(out.clamped, 1)
        self.assertTrue(any(v.gate == "children_per_round" for v in self.acts.violations.all()))

    def test_spawn_drops_wp_not_in_parent_wbs(self):
        node = self.tree.root()
        node.result = {"work_packages": [{"id": "WP1"}, {"id": "WP2"}]}
        out = self.acts.spawn(node, {"children": [_child(wp="WP3")]},
                              self.tree, batch=1)
        self.assertEqual(out.created, [])
        self.assertTrue(any(v.gate == "wp_domain" for v in self.acts.violations.all()))

    def test_spawn_reuses_done_wp_unless_rework(self):
        node = self.tree.root()
        done = Node(id="root.done1", parent="root", role="执行", state="完成", batch=1)
        done.merge = {"wp": "WP1", "summary": "已完成的 WP1"}
        self.tree.add(done)
        out = self.acts.spawn(node, {"children": [_child(wp="WP1"), _child(wp="WP2")]},
                              self.tree, batch=2)
        self.assertEqual(len(out.created), 1)
        self.assertEqual(out.created[0], "root.c2.1")
        # ★ 重复派发返回已有结果引用，不空转（design-system-v1 §7）
        self.assertEqual(out.reused, ["root.done1"])
        self.assertTrue(any(v.gate == "duplicate_wp_reused"
                            for v in self.acts.violations.all()))
        # 审核点名的 WP 允许重做
        self.acts.rework_wps = {"WP1"}
        out2 = self.acts.spawn(node, {"children": [_child(wp="WP1"), _child(wp="WP2")]},
                               self.tree, batch=3)
        self.assertEqual(len(out2.created), 2)

    def test_spawn_caps_repeated_failed_wp(self):
        node = self.tree.root()
        node.result = {"work_packages": [{"id": "WP1"}, {"id": "WP2"}]}
        for i in range(2):
            bad = Node(id="root.bad%d" % i, parent="root", role="执行",
                       state="失败", batch=1)
            bad.merge = {"wp": "WP1", "summary": "失败重试"}
            self.tree.add(bad)
        out = self.acts.spawn(node, {"children": [_child(wp="WP1"), _child(wp="WP2")]},
                              self.tree, batch=2)
        self.assertEqual(out.created, ["root.c2.1"])
        self.assertTrue(any(v.gate == "wp_fail_cap" for v in self.acts.violations.all()))
        # 审核点名的 WP 仍允许重做
        self.acts.rework_wps = {"WP1"}
        out2 = self.acts.spawn(node, {"children": [_child(wp="WP1")]},
                               self.tree, batch=3)
        self.assertEqual(len(out2.created), 1)

    def test_spawn_nodes_max_clamp(self):
        self.tree.nodes_max = 3     # root 已占 1 ⇒ 只能再加 2
        node = self.tree.root()
        out = self.acts.spawn(node, {"children": [_child() for _ in range(3)]},
                              self.tree, batch=1)
        self.assertEqual(len(out.created), 2)
        self.assertEqual(out.dropped, 1)

    def test_spawn_bad_role_raises(self):
        with self.assertRaises(ActsError):
            self.acts.spawn(self.tree.root(), {"children": [_child("不存在")]},
                            self.tree, batch=1)

    def test_spawn_bad_overrides_raises(self):
        bad = _child("执行", overrides={"thinking": "low"})   # 能力不可授予
        with self.assertRaises(ActsError):
            self.acts.spawn(self.tree.root(), {"children": [bad]}, self.tree, batch=1)

    def test_spawn_ok_overrides_budget(self):
        ok = _child("执行", overrides={"out_budget": 4000})
        out = self.acts.spawn(self.tree.root(), {"children": [ok]}, self.tree, batch=1)
        self.assertEqual(len(out.created), 1)
        self.assertEqual(self.tree.children("root")[0].overrides, {"out_budget": 4000})

    def test_merge_returns_direction(self):
        node = self.tree.root()
        d = self.acts.merge(node, {"去向": "收束", "reply": "r", "未决": [], "uncovered": []})
        self.assertEqual(d, "收束")
        self.assertEqual(node.result["去向"], "收束")

    def test_leaf(self):
        node = Node(id="root.c1.0", parent="root", role="执行")
        self.acts.leaf(node, {"reply": "hi", "未决": [{"what": "q"}], "doc": "正文"})
        self.assertEqual(node.reply, "hi")
        self.assertEqual(len(node.未决), 1)


if __name__ == "__main__":
    unittest.main()
