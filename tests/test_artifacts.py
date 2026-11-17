"""tests.test_artifacts —— 内容寻址封存 / 幂等 / manifest / 校验。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.infrastructure.storage.artifacts import ArtifactStore  # noqa: E402
from design_system.infrastructure.journal.run_journal import Journal  # noqa: E402


class TestArtifacts(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "run"
        self.j = Journal.writer(self.dir, "r")
        self.store = ArtifactStore(self.dir, self.j)

    def tearDown(self) -> None:
        self.j.close()
        self.tmp.cleanup()

    def test_封存didi与投影(self):
        ref = self.store.seal("a.md", "正文")
        self.assertEqual(len(ref.digest), 64)
        self.assertTrue(Path(ref.ref).exists())
        self.assertEqual(Path(ref.ref).read_text(encoding="utf-8"), "正文")
        self.assertTrue((self.dir / "out" / "a.md").exists())
        self.assertTrue(self.store.verify(ref))

    def test_同内容重封存幂等(self):
        a = self.store.seal("a.md", "正文")
        n = len(self.j.read())
        b = self.store.seal("a.md", "正文")
        self.assertEqual(a.version, b.version)
        self.assertEqual(len(self.j.read()), n)          # 不重复追加

    def test_变更内容产生新版本(self):
        a = self.store.seal("a.md", "v1")
        b = self.store.seal("a.md", "v2")
        self.assertEqual(a.version, 1)
        self.assertEqual(b.version, 2)
        self.assertNotEqual(a.digest, b.digest)
        m = self.store.manifest()
        self.assertEqual(len(m.artifacts), 1)
        self.assertEqual(m.artifacts[0].version, 2)
        self.assertEqual(m.version, 2)

    def test_digest不匹配时verify为假(self):
        ref = self.store.seal("a.md", "正文")
        Path(ref.ref).write_text("被篡改", encoding="utf-8")
        self.assertFalse(self.store.verify(ref))


if __name__ == "__main__":
    unittest.main(verbosity=2)
