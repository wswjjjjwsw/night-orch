"""两段式规划（plan + plan_audit）单测：补丁合并 / 合同 / 报告 / 离线桩不触发。"""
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

from design_system.contracts import tree as contract_mod          # noqa: E402
from design_system.kernel.actions.acts import Tree                          # noqa: E402
from design_system.entrypoints.cli.tree import offline_responder              # noqa: E402
from design_system.kernel.lifecycle.nodes import Node, POST_DONE              # noqa: E402
from design_system.kernel.lifecycle.report import Report                      # noqa: E402
from design_system.infrastructure.storage.tree_store import Store                        # noqa: E402
from tests.stub_tree import make_offline              # noqa: E402


def _wps():
    return {"要点": ["甲包", "乙包"], "work_packages": [
        {"id": "WP1", "title": "甲", "covers": ["3", "4", "5"],
         "required_sections": ["s1", "s2"], "acceptance": "有正文"},
        {"id": "WP2", "title": "乙", "covers": ["6", "7"],
         "required_sections": ["s3", "s4"], "acceptance": "有正文"},
    ]}


AUDIT_JSON = {
    "coverage": {"missing": [{"what": "测试设计", "why": "没人写"}], "overlaps": []},
    "patches": [{"id": "WP1", "decisions": ["d1", "d2"],
                 "section_questions": {"s1": "谁调用？"},
                 "contracts_add": ["字段 X 不可为空"],
                 "integration_check": "跑一遍脚本"}],
    "open_questions": ["要不要支持离线？"],
}


class TestPlanAudit(unittest.TestCase):
    def setUp(self):
        os.environ["ORCH_PLAN_AUDIT"] = "1"
        os.environ["ORCH_PLAN_AUDIT_FORCE"] = "1"
        self.addCleanup(os.environ.pop, "ORCH_PLAN_AUDIT_FORCE", None)
        self.addCleanup(os.environ.pop, "ORCH_PLAN_AUDIT", None)

    def test_audit_merges_patch_and_reaches_child_context(self):
        run_dir = Path(tempfile.mkdtemp())
        seen = {"audit": 0}

        def responder(prompt, params):
            if "覆盖与职责审计" in prompt:
                seen["audit"] += 1
                return json.dumps(AUDIT_JSON, ensure_ascii=False)
            if params.get("act") == "plan" and params.get("role") == "根":
                return json.dumps(_wps(), ensure_ascii=False)
            return offline_responder(prompt, params)

        eng, runner, store = make_offline(run_dir, responder=responder)
        eng.start(run_id="r", input_text="上游")
        eng.run()
        root = eng.tree.root()
        self.assertEqual(seen["audit"], 1)
        wp1 = [w for w in root.result["work_packages"] if w["id"] == "WP1"][0]
        self.assertEqual(wp1["decisions"], ["d1", "d2"])
        self.assertEqual(wp1["section_questions"], {"s1": "谁调用？"})
        self.assertIn("字段 X 不可为空", wp1["contracts"])
        self.assertEqual(wp1["integration_check"], "跑一遍脚本")
        audit = root.result["plan_audit"]
        self.assertEqual(audit["applied"], ["WP1"])
        self.assertEqual(audit["coverage"]["missing"][0]["what"], "测试设计")
        self.assertEqual(audit["open_questions"], ["要不要支持离线？"])
        audit_calls = [c for c in runner.calls if "覆盖与职责审计" in c["prompt"]]
        self.assertEqual(len(audit_calls), 1)
        self.assertEqual(audit_calls[0]["params"]["thinking"], "off")
        self.assertEqual(audit_calls[0]["params"]["max_tokens"], 6000)
        kids = [n for n in eng.tree.all() if n.merge and n.merge.get("wp") == "WP1"]
        self.assertTrue(kids)
        self.assertTrue(any("已拍定的设计取舍" in (k.context or "") for k in kids))
        self.assertTrue(any("谁调用？" in (k.context or "") for k in kids))
        self.assertTrue(any("字段 X 不可为空" in (k.context or "") for k in kids))

    def test_stub_runner_skips_audit_by_default(self):
        os.environ.pop("ORCH_PLAN_AUDIT_FORCE", None)
        run_dir = Path(tempfile.mkdtemp())
        seen = {"audit": 0}

        def responder(prompt, params):
            if "覆盖与职责审计" in prompt:
                seen["audit"] += 1
            return offline_responder(prompt, params)

        eng, runner, store = make_offline(run_dir, responder=responder)
        eng.start(run_id="r", input_text="上游")
        eng.run()
        self.assertEqual(seen["audit"], 0)
        self.assertNotIn("plan_audit", eng.tree.root().result or {})


class TestContractAndReport(unittest.TestCase):
    def test_contract_accepts_extended_wp_fields(self):
        p = _wps()
        p["work_packages"][0].update({
            "contracts": ["c"], "depends_on": ["WP2"], "integration_check": "x",
            "failure_modes": ["f"], "decisions": ["d"],
            "section_questions": {"s1": "q"}})
        self.assertTrue(contract_mod.check("plan", p).ok)

    def test_contract_rejects_bad_section_questions(self):
        p = _wps()
        p["work_packages"][0]["section_questions"] = ["不是对象"]
        cr = contract_mod.check("plan", p)
        self.assertFalse(cr.ok)
        self.assertTrue(any("section_questions" in v for v in cr.violations))

    def test_report_shows_contracts_and_audit(self):
        run_dir = Path(tempfile.mkdtemp())
        store = Store(run_dir)
        store.ensure_dirs()
        tree = Tree(run_id="r")
        wp = _wps()["work_packages"][0]
        wp.update({"contracts": ["共享字段 A"], "depends_on": ["WP2"],
                   "integration_check": "跑脚本", "failure_modes": ["漏字段"],
                   "decisions": ["拍定 D1"], "section_questions": {"s1": "谁调用？"}})
        tree.add(Node(id="root", role="根", state=POST_DONE,
                      result={"work_packages": [wp],
                              "plan_audit": {"coverage": {"missing": [], "overlaps": []},
                                             "open_questions": ["待拍 Q"], "applied": ["WP1"]}},
                      reply="根收拢", batch=0))
        text = Report(store).assemble_plan(tree)
        for needle in ("覆盖与职责审计", "工作包契约", "共享字段 A", "拍定 D1",
                       "谁调用？", "待拍板：待拍 Q", "集成校验：跑脚本"):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()


class TestCoverageRepairIds(unittest.TestCase):
    """2026-10-20：补覆盖闸连查两轮不得撞 id（旧实现第二轮抛 ActsError）。"""

    def test_repair_twice_no_duplicate(self):
        os.environ.pop("ORCH_PLAN_AUDIT_FORCE", None)
        run_dir = Path(tempfile.mkdtemp())
        eng, runner, store = make_offline(run_dir)
        tree = eng.start(run_id="r", input_text="in")
        root = tree.root()
        root.result = {"work_packages": _wps()["work_packages"], "要点": ["甲", "乙"]}
        self.assertEqual(eng._repair_one(tree, root), 2)
        ids1 = sorted(n.id for n in tree.children(root.id))
        self.assertEqual(eng._repair_one(tree, root), 0)
        ids2 = sorted(n.id for n in tree.children(root.id))
        self.assertEqual(ids1, ids2)


if __name__ == "__main__":
    unittest.main()
