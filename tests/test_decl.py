"""tests.test_decl —— stages.yaml 加载 / 校验 / covers 展开。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from orch.decl import Decl, DeclError, FORM_NODE, FORM_TREE  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
STAGES = ROOT / "stages.yaml"


class TestValidDecl(unittest.TestCase):
    def setUp(self) -> None:
        self.decl = Decl.load(STAGES)

    def test_环节域(self):
        self.assertEqual(self.decl.domain, [-1, 0, 1, 2, 3, 8, 9, 10])
        self.assertEqual(self.decl.delivery, [8, 9, 10])
        self.assertEqual(self.decl.main_domain, [-1, 0, 1, 2, 3])

    def test_形态分工(self):
        # -1/0/1/2 单节点；3 是树；8/9/10 单节点（Leo 锁定）
        for n in (-1, 0, 1, 2, 8, 9, 10):
            self.assertEqual(self.decl.get(n).form, FORM_NODE, n)
        self.assertEqual(self.decl.get(3).form, FORM_TREE)

    def test_covers_含合并(self):
        s3 = self.decl.get(3)
        self.assertEqual(s3.covers, [3, 4, 5, 6, 7])
        self.assertTrue(s3.is_tree)
        self.assertIsNotNone(s3.tree)
        self.assertEqual(s3.tree.executor, "kernel/bin/tree")
        self.assertIn("00-*.md", s3.tree.input_globs)
        self.assertIn("src-*.md", s3.tree.input_globs)   # ★ 环节 3 吃原始材料 src-*.md

    def test_covers_map(self):
        cm = self.decl.covers_map()
        self.assertEqual(cm[3], 3)
        self.assertEqual(cm[4], 3)
        self.assertEqual(cm[7], 3)
        self.assertEqual(cm[-1], -1)
        self.assertEqual(cm[8], 8)

    def test_node_无tree(self):
        for s in self.decl.stages:
            if s.form == FORM_NODE:
                self.assertIsNone(s.tree, s.n)

    def test_prompt_是相对引用(self):
        s = self.decl.get(0)
        self.assertEqual(s.prompt, "prompts/00-scope.md")
        self.assertTrue(s.prompt_path(ROOT).as_posix().endswith("prompts/00-scope.md"))

    def test_摘要行(self):
        text = "\n".join(self.decl.summary_lines())
        self.assertIn("环节域", text)
        self.assertIn("covers 展开", text)


class TestValidMinimal(unittest.TestCase):
    def test_最小样例(self):
        d = Decl.load(FIX / "minimal-valid.yaml")
        self.assertEqual(d.domain, [0, 3])
        self.assertEqual(d.get(3).covers, [3, 4, 5, 6, 7])


class TestWithout(unittest.TestCase):
    """★ 逐单覆盖：Decl.without(skip) 去环节，不改原名、不改真源文件。"""

    def setUp(self) -> None:
        self.decl = Decl.load(STAGES)

    def test_去掉入口SOP_不改原对象(self):
        eff = self.decl.without([-1])
        self.assertNotIn(-1, eff.domain)
        self.assertEqual(eff.main_domain, [0, 1, 2, 3])
        self.assertIn(-1, self.decl.domain)            # 原名不变

    def test_去掉delivery环节_从delivery一并剔除(self):
        eff = self.decl.without([9])
        self.assertNotIn(9, eff.domain)
        self.assertEqual(eff.delivery, [8, 10])

    def test_空跳过_等价(self):
        self.assertEqual(self.decl.without([]).domain, self.decl.domain)

    def test_covers随被去环节消失(self):
        eff = self.decl.without([3])                   # 3 covers 3..7
        self.assertNotIn(3, eff.domain)
        cm = eff.covers_map()
        for c in (3, 4, 5, 6, 7):
            self.assertNotIn(c, cm)

    def test_重建保留tree绑定(self):
        eff = self.decl.without([-1])
        s3 = eff.get(3)
        self.assertEqual(s3.tree.executor, "kernel/bin/tree")
        self.assertIn("src-*.md", s3.tree.input_globs)


class TestInvalidDecl(unittest.TestCase):
    def test_缺form_raise(self):
        with self.assertRaises(DeclError) as ctx:
            Decl.load(FIX / "bad-missing-form.yaml")
        self.assertIn("form", str(ctx.exception))

    def test_tree形态缺tree子对象_raise(self):
        with self.assertRaises(DeclError) as ctx:
            Decl.load(FIX / "bad-tree-without-tree.yaml")
        self.assertIn("tree", str(ctx.exception))

    def test_node形态带tree子对象_raise(self):
        with self.assertRaises(DeclError):
            Decl.load(FIX / "bad-node-with-tree.yaml")

    def test_文件不存在_raise(self):
        with self.assertRaises(DeclError):
            Decl.load(ROOT / "no-such-file.yaml")

    def test_from_dict_缺version_raise(self):
        with self.assertRaises(DeclError):
            Decl.from_dict({"stages": [{"n": 0, "name": "x", "form": "node",
                                        "prompt": "a", "artifact": "b"}]})

    def test_重复covers_raise(self):
        raw = {
            "version": 1,
            "stages": [
                {"n": 3, "name": "a", "form": "node", "covers": [3, 4],
                 "prompt": "p", "artifact": "x"},
                {"n": 4, "name": "b", "form": "node", "covers": [4, 5],
                 "prompt": "p", "artifact": "y"},
            ],
        }
        with self.assertRaises(DeclError) as ctx:
            Decl.from_dict(raw)
        self.assertIn("covers", str(ctx.exception))

    def test_covers不含自身_raise(self):
        raw = {"version": 1, "stages": [
            {"n": 3, "name": "a", "form": "node", "covers": [4],
             "prompt": "p", "artifact": "x"}]}
        with self.assertRaises(DeclError):
            Decl.from_dict(raw)

    def test_delivery不在stages_raise(self):
        raw = {"version": 1, "delivery": [99], "stages": [
            {"n": 0, "name": "a", "form": "node", "prompt": "p", "artifact": "x"}]}
        with self.assertRaises(DeclError):
            Decl.from_dict(raw)


class TestMainCli(unittest.TestCase):
    def test_main_ok(self):
        from orch import decl as decl_mod
        self.assertEqual(decl_mod.main([str(STAGES)]), 0)

    def test_main_bad(self):
        from orch import decl as decl_mod
        self.assertEqual(decl_mod.main([str(FIX / "bad-missing-form.yaml")]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
