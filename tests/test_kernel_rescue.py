"""common.claude + kernel.rescue 单测（★ 时序用假 claude，绝不真拉）。"""
from __future__ import annotations

import stat
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.infrastructure.execution.claude import (                          # noqa: E402
    INJECT_PROMPT, ClaudeLauncher, TreeDownSignals, whole_tree_down)
from design_system.kernel.actions.acts import Tree                         # noqa: E402
from design_system.kernel.lifecycle.nodes import Node                        # noqa: E402
from design_system.infrastructure.process.tree_rescue import DryLauncher, TreeRescue    # noqa: E402
from design_system.infrastructure.storage.tree_store import Store                       # noqa: E402


def _fake_claude(dirpath: Path) -> Path:
    p = dirpath / "fake_claude.sh"
    p.write_text(
        "#!/bin/sh\n"
        "printf '%s' \"$ORCH_RESCUE_PROMPT\" > \"$ORCH_RESCUE_LOG\"\n"
        "sleep 30\n", encoding="utf-8")
    p.chmod(p.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    return p


class TestWholeTreeDown(unittest.TestCase):
    def test_not_down(self):
        self.assertFalse(whole_tree_down(TreeDownSignals())["down"])

    def test_root_blocked(self):
        v = whole_tree_down(TreeDownSignals(root_blocked=True))
        self.assertTrue(v["down"])

    def test_leaf_streak(self):
        v = whole_tree_down(TreeDownSignals(leaf_fail_streak=3, leaf_fail_threshold=3))
        self.assertTrue(v["down"])

    def test_env_exhausted(self):
        self.assertTrue(whole_tree_down(TreeDownSignals(env_exhausted=True))["down"])

    def test_dict_form(self):
        self.assertTrue(whole_tree_down({"stop_requested": True})["down"])


class TestClaudeLauncherFake(unittest.TestCase):
    def test_timer_and_killpg_with_fake_claude(self):
        d = Path(tempfile.mkdtemp())
        marker = d / "marker.txt"
        fake = _fake_claude(d)
        launcher = ClaudeLauncher(cmd=[str(fake)], interval_s=0.05, timeout_s=0.4,
                                  env={"ORCH_RESCUE_LOG": str(marker)})
        res = launcher.launch(INJECT_PROMPT)
        self.assertTrue(res.started)
        self.assertTrue(res.timed_out)                       # 超时 killpg
        self.assertTrue(marker.exists())
        self.assertEqual(marker.read_text(), INJECT_PROMPT)  # 注入逐字
        self.assertGreaterEqual(res.checks, 1)               # timer 起了


class TestTreeRescue(unittest.TestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()))
        self.store.ensure_dirs()
        self.tree = Tree(run_id="r")
        self.tree.add(Node(id="root", role="根"))

    def test_dry_launcher_no_process(self):
        r = TreeRescue(self.store)              # 默认 DryLauncher
        self.assertIsInstance(r.launcher, DryLauncher)
        out = r.on_tree_down(self.tree, err="boom",
                             signals=TreeDownSignals(root_blocked=True))
        self.assertTrue(out.down)
        self.assertTrue(self.tree.stop)          # 立即停住
        events = [e.get("event") for e in self.store.read_jsonl("rescue.jsonl")]
        self.assertIn("stop", events)

    def test_fake_claude_full_sequence(self):
        d = Path(tempfile.mkdtemp())
        marker = d / "m.txt"
        launcher = ClaudeLauncher(cmd=[str(_fake_claude(d))], interval_s=0.05,
                                  timeout_s=0.4, env={"ORCH_RESCUE_LOG": str(marker)})
        r = TreeRescue(self.store, launcher=launcher)
        out = r.on_tree_down(self.tree, err="boom",
                             signals=TreeDownSignals(env_exhausted=True))
        self.assertTrue(out.down and out.stopped and out.launched)
        self.assertTrue(out.timed_out)
        self.assertTrue(out.inject_ok)
        self.assertEqual(marker.read_text(), INJECT_PROMPT)
        events = [e.get("event") for e in self.store.read_jsonl("rescue.jsonl")]
        self.assertLess(events.index("stop"), events.index("launched"))   # 停住在先
        self.assertIn("timeout_killpg", events)

    def test_not_down_does_nothing(self):
        r = TreeRescue(self.store)
        out = r.on_tree_down(self.tree, err="x", signals=TreeDownSignals())
        self.assertFalse(out.down)
        self.assertFalse(self.tree.stop)


if __name__ == "__main__":
    unittest.main()
