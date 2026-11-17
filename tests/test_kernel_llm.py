"""kernel.llm 单测（参数映射 / 经 LLAAT 描述 / 桩 runner / pi-log）。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.contracts.roles import Config                      # noqa: E402
from design_system.infrastructure.execution.model_gateway import (                              # noqa: E402
    THINKING_MAP, LlaatRunner, ModelGateway, StubRunner)
from design_system.infrastructure.storage.tree_store import Store                        # noqa: E402
from design_system.infrastructure.config.roles_loader import load_roles


class FakeClient:
    base_url = "http://127.0.0.1:8903"

    def __init__(self):
        self.tasks = {}
        self._n = 0

    def submit_text(self, prompt, judge, **kw):
        self._n += 1
        tid = "t%d" % self._n
        self.tasks[tid] = {"state": "done", "text": '{"要点": ["a"]}', "tool_calls": 2}
        return tid

    def submit_agent(self, prompt, workdir, **kw):
        self._n += 1
        tid = "t%d" % self._n
        self.tasks[tid] = {"state": "done", "text": '{"reply": "x", "未决": []}',
                           "tool_calls": 0}
        return tid

    def wait(self, tid, **kw):
        return self.tasks[tid]


class TestParams(unittest.TestCase):
    def setUp(self):
        self.cfg = load_roles(ROOT / "config" / "roles.yaml")
        self.store = Store(Path(tempfile.mkdtemp()))
        self.gw = ModelGateway(self.cfg, self.store, StubRunner(lambda p, q: "{}"))

    def test_thinking_map(self):
        self.assertEqual(THINKING_MAP["none"], "off")
        self.assertEqual(THINKING_MAP["low"], "low")
        self.assertEqual(THINKING_MAP["medium"], "low")

    def test_root_plan_params(self):
        p = self.gw.params_for("根", "plan")
        self.assertEqual(p["thinking"], "low")
        self.assertTrue(p["needs_thinking"])
        self.assertEqual(p["max_tokens"], 4096 + 12000)   # think+out（两段式规划）
        self.assertEqual(p["kind"], "text")
        self.assertEqual(p["retry_max"], 0)

    def test_params_override_for_internal_call(self):
        p = self.gw.params_for("根", "plan", thinking_override="off",
                               max_tokens_override=6000)
        self.assertEqual(p["thinking"], "off")
        self.assertFalse(p["needs_thinking"])
        self.assertEqual(p["max_tokens"], 6000)

    def test_root_spawn_params(self):
        p = self.gw.params_for("根", "spawn")
        self.assertEqual(p["thinking"], "off")
        self.assertFalse(p["needs_thinking"])
        self.assertEqual(p["max_tokens"], 0 + 3500)

    def test_leaf_params_agent(self):
        p = self.gw.params_for("执行", None)
        # ★ 2026-10-18：叶子默认改走 text（无工具面）；agent 路径由 env 退回。
        self.assertEqual(p["kind"], "text")
        self.assertEqual(p["thinking"], "off")
        self.assertEqual(p["max_tokens"], 0 + 8000)
        self.assertTrue(p["may_write"])


class TestRunners(unittest.TestCase):
    def test_llaat_describe(self):
        r = LlaatRunner(FakeClient(), src="tree/x")
        d = r.describe()
        self.assertEqual(d["kind"], "llaat")
        self.assertEqual(d["endpoint"], "http://127.0.0.1:8903")
        self.assertFalse(d["direct_pi"])

    def test_llaat_run_text(self):
        r = LlaatRunner(FakeClient())
        out = r.run("p", {"kind": "text", "judge": {}, "tags": {}})
        self.assertEqual(out["state"], "done")
        self.assertIn("要点", out["text"])

    def test_stub_describe_and_run(self):
        r = StubRunner(lambda p, q: "hello")
        self.assertEqual(r.describe()["kind"], "stub")
        out = r.run("p", {"kind": "text"})
        self.assertEqual(out["text"], "hello")
        self.assertEqual(len(r.calls), 1)


class TestGatewayCall(unittest.TestCase):
    def setUp(self):
        self.cfg = load_roles(ROOT / "config" / "roles.yaml")
        self.store = Store(Path(tempfile.mkdtemp()))
        self.store.ensure_dirs()

    def test_call_records_pilog_and_judges(self):
        runner = StubRunner(lambda p, q: '```json\n{"要点": ["a"]}\n```')
        gw = ModelGateway(self.cfg, self.store, runner)
        res = gw.call("根", "plan", "prompt", judge={"json_keys": ["要点"]},
                      node_id="root", run_id="r", beat=1)
        self.assertTrue(res.ok)
        self.assertEqual(res.exit_class, "完成")
        logs = self.store.read_jsonl("pi-log.jsonl")
        self.assertEqual(len(logs), 1)
        for k in ("seconds", "out_chars", "tool_calls", "fails"):
            self.assertIn(k, logs[0])

    def test_call_judge_fail(self):
        runner = StubRunner(lambda p, q: '{"x": 1}')
        gw = ModelGateway(self.cfg, self.store, runner)
        res = gw.call("根", "plan", "prompt", judge={"json_keys": ["要点"]},
                      node_id="root", run_id="r", beat=2)
        self.assertFalse(res.ok)
        self.assertEqual(res.exit_class, "形状不合")

    def test_call_runner_exception_is_env(self):
        def boom(p, q):
            raise RuntimeError("网断")
        gw = ModelGateway(self.cfg, self.store, StubRunner(boom))
        res = gw.call("根", "plan", "prompt", node_id="root", run_id="r", beat=3)
        self.assertEqual(res.exit_class, "环境")

    def test_describe_marks_no_direct_pi(self):
        gw = ModelGateway(self.cfg, self.store, StubRunner(lambda p, q: "{}"))
        self.assertIn("不直连 pi", gw.describe()["note"])


if __name__ == "__main__":
    unittest.main()
