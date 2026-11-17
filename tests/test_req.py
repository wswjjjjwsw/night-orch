"""tests.test_req —— 逐单需求读取（REQ/<req_id>.md）：首行本体 + 白名单覆盖指令。

★ 全离线：只读本地临时目录，不联网、不碰真 REQ/、不碰 staging。
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.infrastructure.storage.req import (  # noqa: E402
    EXPLORE_ENTRY_SOP, SKIP_STAGES, Req, _scan_overrides)

# 与既有 REQ/react-loop.md 同形的样例（首行本体 + --- + 交底正文里含指令）
REACT_LIKE = """细化我的超大型 react 系统（81 号「巨型 react 自驱循环」）。

---

## 零、入口说明（入口 SOP 未走）

本单 **EXPLORE_ENTRY_SOP=off**（入口 SOP 跳过），原始诉求由本文件承载。
"""


class TestScanOverrides(unittest.TestCase):
    def test_只认白名单(self):
        text = ("EXPLORE_ENTRY_SOP=off  SKIP_STAGES=1,2\n"
                "HTTP_TIMEOUT=30  SOME_KEY=xyz\n")   # 白名单外一律忽略
        got = _scan_overrides(text)
        self.assertEqual(got.get(EXPLORE_ENTRY_SOP), "off")
        self.assertEqual(got.get(SKIP_STAGES), "1,2")
        self.assertNotIn("HTTP_TIMEOUT", got)
        self.assertNotIn("SOME_KEY", got)

    def test_后出现覆盖先出现(self):
        got = _scan_overrides("EXPLORE_ENTRY_SOP=on\nEXPLORE_ENTRY_SOP=off\n")
        self.assertEqual(got.get(EXPLORE_ENTRY_SOP), "off")


class TestReqLoad(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="orch-req-"))

    def tearDown(self) -> None:
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_缺文件_无覆盖(self):
        r = Req.load(ROOT, "no-such-req-xyz", req_dir=self.tmp)
        self.assertFalse(r.has_file)
        self.assertEqual(r.overrides, {})
        self.assertFalse(r.entry_sop_off)
        self.assertEqual(r.skip_stages, [])

    def test_react_like_首行与覆盖(self):
        (self.tmp / "react-loop.md").write_text(REACT_LIKE, encoding="utf-8")
        r = Req.load(ROOT, "react-loop", req_dir=self.tmp)
        self.assertTrue(r.has_file)
        self.assertEqual(r.requirement,
                         "细化我的超大型 react 系统（81 号「巨型 react 自驱循环」）。")
        self.assertIn(EXPLORE_ENTRY_SOP, r.overrides)
        self.assertTrue(r.entry_sop_off)

    def test_缺省视为开(self):
        (self.tmp / "r2.md").write_text("一句话需求\n", encoding="utf-8")
        r = Req.load(ROOT, "r2", req_dir=self.tmp)
        self.assertFalse(r.entry_sop_off)
        self.assertEqual(r.skip_stages, [])

    def test_skip_stages解析(self):
        (self.tmp / "r3.md").write_text("需求\n\nSKIP_STAGES=2,1\n", encoding="utf-8")
        r = Req.load(ROOT, "r3", req_dir=self.tmp)
        self.assertEqual(r.skip_stages, [1, 2])

    def test_大写键但非白名单_不当指令(self):
        (self.tmp / "r4.md").write_text("需求\n\nMAX_RETRY=3\n", encoding="utf-8")
        r = Req.load(ROOT, "r4", req_dir=self.tmp)
        self.assertEqual(r.overrides, {})


if __name__ == "__main__":
    unittest.main(verbosity=2)
