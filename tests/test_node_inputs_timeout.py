"""tests.test_node_inputs_timeout —— 2026-10-17 三处修复的回归。

守的是三条被实测证明会「让流水线空转」的缺陷：

1) **node 环节的上游材料**（``spec.inputs`` → L2 清单）
   修前：只有 form=tree 有 input_globs，0/1/2/8/9/10 的 L2 永远是空壳
   （实测 201 字，全是模板那段说明），agent 只能自己 ls/cat 满目录找上下文。
2) **超时不再进退避重试**
   修前：``state != done`` 一律归环境类 ⇒ 退避重试 2 次 ⇒ 3×1800s=90 分钟才判「需人」。
3) **decl 对 ``inputs`` 的解析与「逐单覆盖重建」不丢字段**
   （``Decl.without`` 走 ``_stage_to_raw`` 往返，漏一个字段就会静默丢配置）。
"""
from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.contracts.stages import Decl  # noqa: E402
from design_system.orchestration.stages.executor import (  # noqa: E402
    EXIT_ENV, EXIT_TIMEOUT, ST_ABORT, ST_ENV, StageContext)
from design_system.infrastructure.execution.node_exec import NodeExecutor  # noqa: E402
from design_system.infrastructure.storage.stages_loader import load_stages


class _FakeClient:
    """submit_agent 立即回 id，wait 回一个**固定 task dict**（离线、不接模型）。"""

    def __init__(self, task):
        self.task = task

    def submit_agent(self, *a, **k):
        return "t-fake"

    def wait(self, tid):
        return self.task


class _WritingClient(_FakeClient):
    """模拟「agent 自己把产物写成文件」——wait 时往 workdir 里落一份 500 字正文。

    2026-10-17 实测：agent 会自己写文件（25KB 真产物），而 LLAAT 只回 stdout 尾部
    6000 字。驱动器若无条件用 stdout 覆盖，那一拍等于白跑（实测被压成 193 字）。
    """

    def __init__(self, task, staging, artifact):
        super().__init__(task)
        self.staging = staging
        self.artifact = artifact

    def wait(self, tid):
        (self.staging / self.artifact).write_text(
            "# agent 自己写的正文\n" + "x" * 500, encoding="utf-8")
        return self.task


class _Base(unittest.TestCase):
    def setUp(self):
        self.decl = load_stages(ROOT / "config" / "stages.yaml")
        self.tmp = Path(tempfile.mkdtemp(prefix="orch-inputs-"))
        self.staging = self.tmp / "staging" / "req"
        self.staging.mkdir(parents=True, exist_ok=True)
        (self.tmp / "REQ").mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _ctx(self, task=None):
        task = task or {"state": "done", "text": "正文"}
        return StageContext(req_id="req", root=self.tmp, staging_dir=self.staging,
                            decl=self.decl, client=_FakeClient(task))


class TestSpecInputs(_Base):
    def test_环节0_配了_REQ_与_src(self):
        spec = self.decl.get(0)
        self.assertIn("@req", spec.inputs)
        self.assertIn("src-*.md", spec.inputs)

    def test_没配_inputs的环节是空列表(self):
        # ★ stages.yaml 里 n=-1 已显式声明 @req（批量单没有现场对话，REQ 是唯一材料）。
        #   这里守的是 **StageSpec 的默认值**：没配 inputs 就是空列表。
        d = Decl.from_dict({"version": 1, "stages": [
            {"n": -1, "name": "入口SOP", "form": "node",
             "prompt": "prompts/-1-entry.md", "artifact": "ENTRY.md",
             "gate": "entry-check"}]})
        self.assertEqual(d.get(-1).inputs, [])

    def test_逐单覆盖重建不丢_inputs(self):
        """Decl.without 会经 _stage_to_raw 往返；漏写 inputs 就会静默丢配置。"""
        eff = self.decl.without([-1])
        self.assertIn("@req", eff.get(0).inputs)
        self.assertIn("src-*.md", eff.get(0).inputs)

    def test_交付层也配了上游材料(self):
        for n in (8, 9, 10):
            self.assertTrue(self.decl.get(n).inputs, "环节 %s 缺 inputs" % n)


class TestCollectInputs(_Base):
    def test_清单带路径字数与首行(self):
        (self.staging / "src-a.md").write_text("# 标题甲\n正文\n", encoding="utf-8")
        out = NodeExecutor._collect_inputs(self.decl.get(0), self._ctx())
        self.assertIn("src-a.md", out)
        self.assertIn("# 标题甲", out)
        self.assertIn("上游材料清单", out)

    def test_清单收_REQ_本体(self):
        (self.tmp / "REQ" / "req.md").write_text("我要一个自驱循环\n", encoding="utf-8")
        out = NodeExecutor._collect_inputs(self.decl.get(0), self._ctx())
        self.assertIn("req.md", out)
        self.assertIn("我要一个自驱循环", out)

    def test_没有材料时返回空(self):
        self.assertEqual(NodeExecutor._collect_inputs(self.decl.get(2), self._ctx()), "")

    def test_glob_不命中不出错(self):
        self.assertEqual(NodeExecutor._collect_inputs(self.decl.get(9), self._ctx()), "")

    def test_空文件也能列出(self):
        (self.staging / "src-empty.md").write_text("", encoding="utf-8")
        out = NodeExecutor._collect_inputs(self.decl.get(0), self._ctx())
        self.assertIn("src-empty.md", out)
        self.assertIn("空文件", out)

    def test_同一文件被多个_glob_命中只列一次(self):
        (self.staging / "src-x.md").write_text("甲\n", encoding="utf-8")
        out = NodeExecutor._collect_inputs(self.decl.get(0), self._ctx())
        self.assertEqual(out.count("src-x.md"), 1)


class TestTimeoutNotRetried(_Base):
    def test_超时_直接撞墙_不归环境(self):
        res = NodeExecutor().run(
            self.decl.get(0),
            self._ctx({"state": "failed",
                       "error": "超时（1800s，agent 未在期限内结束）"}))
        self.assertEqual(res.status, ST_ABORT)
        self.assertEqual(res.exit_class, EXIT_TIMEOUT)
        self.assertIn("超时", res.notes)

    def test_其他失败仍归环境(self):
        res = NodeExecutor().run(
            self.decl.get(0), self._ctx({"state": "failed", "error": "boom"}))
        self.assertEqual(res.status, ST_ENV)
        self.assertEqual(res.exit_class, EXIT_ENV)

    def test_正常完成仍收口(self):
        res = NodeExecutor().run(
            self.decl.get(0), self._ctx({"state": "done", "text": "# 现象表\n- 甲\n"}))
        self.assertEqual(res.status, "ok")
        self.assertTrue(Path(res.artifact).exists())


class TestArtifactChannel(_Base):
    """产物通道：agent 自己写的文件**不许**被 stdout 覆盖。"""

    def test_agent_自己写的产物被采用(self):
        spec = self.decl.get(0)
        ctx = StageContext(req_id="req", root=self.tmp, staging_dir=self.staging,
                           decl=self.decl,
                           client=_WritingClient({"state": "done", "text": "我不回吐正文"},
                                                 self.staging, spec.artifact))
        res = NodeExecutor().run(spec, ctx)
        self.assertEqual(res.status, "ok")
        text = Path(res.artifact).read_text(encoding="utf-8")
        self.assertIn("# agent 自己写的正文", text)      # 真产物还在
        self.assertNotIn("我不回吐正文", text)            # 没被 stdout 覆盖
        by = [r for r in res.receipts if "artifact_by" in r]
        self.assertEqual(by[0]["artifact_by"], "agent")

    def test_agent_没写时用_stdout_落盘(self):
        spec = self.decl.get(0)
        res = NodeExecutor().run(
            spec, self._ctx({"state": "done", "text": "```md\n# 回吐的正文\n```"}))
        text = Path(res.artifact).read_text(encoding="utf-8")
        self.assertIn("# 回吐的正文", text)
        by = [r for r in res.receipts if "artifact_by" in r]
        self.assertEqual(by[0]["artifact_by"], "driver")

    def test_产物没变长也不算_agent_写过(self):
        """agent 只跑了 ls、产物仍是提交前那份（mtime/size 不变）⇒ 落盘走 driver。"""
        spec = self.decl.get(0)
        p = self.staging / spec.artifact
        p.write_text("# 旧产物\n", encoding="utf-8")
        res = NodeExecutor().run(
            spec, self._ctx({"state": "done", "text": "```md\n# 新正文\n```"}))
        self.assertIn("# 新正文", Path(res.artifact).read_text(encoding="utf-8"))
        by = [r for r in res.receipts if "artifact_by" in r]
        self.assertEqual(by[0]["artifact_by"], "driver")


if __name__ == "__main__":
    unittest.main(verbosity=2)
