"""tests.test_orch_lock —— 进程互斥锁（fcntl.flock）：抢不到明确报错、正常释放。

★ 加锁在 Python（orch/cli.py），不在 shell：macOS 不自带 util-linux 的 flock 命令，
  「加锁」属代码功能，按 Leo 硬规则归 Python，用 stdlib fcntl.flock（macOS 原生）。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.entrypoints.cli.orch import (  # noqa: E402
    DEFAULT_LOCK_NAME, RC_LOCKED, LockBusy, RunLock, acquire_run_lock, lock_path)


class TestRunLock(unittest.TestCase):
    def setUp(self) -> None:
        self.d = Path(tempfile.mkdtemp())
        self.lp = self.d / "x.lock"

    def test_取_释放_再取(self):
        l1 = RunLock(self.lp).acquire()
        self.assertTrue(self.lp.exists())
        l1.release()
        l2 = RunLock(self.lp).acquire()          # 释放后可再取
        l2.release()

    def test_互斥_第二个抢不到(self):
        l1 = RunLock(self.lp).acquire()
        with self.assertRaises(LockBusy):        # 抢不到 ⇒ 明确抛（不静默）
            RunLock(self.lp).acquire()
        l1.release()
        RunLock(self.lp).acquire().release()     # 释放后第二个能抢到

    def test_上下文管理器(self):
        with RunLock(self.lp):
            with self.assertRaises(LockBusy):
                RunLock(self.lp).acquire()

    def test_锁路径_可配置(self):
        custom = self.d / "custom.lock"
        os.environ["ORCH_LOCKFILE"] = str(custom)
        try:
            self.assertEqual(lock_path(ROOT), custom)
        finally:
            os.environ.pop("ORCH_LOCKFILE", None)
        # 缺省落 root 下、名为 .nightly.lock（不硬编码进 shell）
        self.assertEqual(lock_path(self.d), self.d / DEFAULT_LOCK_NAME)

    def test_acquire_run_lock_助手(self):
        lk = acquire_run_lock(self.d)
        self.assertTrue((self.d / DEFAULT_LOCK_NAME).exists())
        lk.release()


class TestCliLockWiring(unittest.TestCase):
    """★ 真走 bin/orch（子进程）：持锁时第二个进程明确 rc=3；释放后正常。"""

    def setUp(self) -> None:
        self.req = "lock-" + uuid.uuid4().hex[:8]

    def tearDown(self) -> None:
        shutil.rmtree(ROOT / "staging" / self.req, ignore_errors=True)

    def _run_orch_dry(self):
        return subprocess.run(
            [str(ROOT / "bin" / "orch"), "run", "--req-id", self.req, "--dry-run"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=60)

    def test_正常_dry_run_成功_不报占用(self):
        r = self._run_orch_dry()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("正在运行", r.stderr)

    def test_持锁时第二个进程报错退出(self):
        holder = acquire_run_lock(ROOT)          # 本进程持锁（另一进程将抢不到）
        try:
            r = self._run_orch_dry()
            self.assertEqual(r.returncode, RC_LOCKED)   # 可识别退出码 3
            self.assertIn("正在运行", r.stderr)          # stderr 写清原因
        finally:
            holder.release()
        # 释放后再起一个 ⇒ 不报占用（锁确实释放了）
        r2 = self._run_orch_dry()
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertNotIn("正在运行", r2.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
