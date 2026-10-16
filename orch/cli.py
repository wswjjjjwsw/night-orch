"""orch.cli —— 外层编排器入口（T02 起 run/rerun 已接线）。

子命令：
  decl   打印环节域与每环节 form/covers（orch.decl）
  run    跑编排主循环（orch.orchestrator.Orchestrator）
  rerun  断点重跑（orch.rerun.rerun）

进程互斥（★ 加锁在这里，不在 shell）：
  run / rerun 启动时对 ``<root>/.nightly.lock`` 取 ``fcntl.flock(LOCK_EX|LOCK_NB)``；
  抢不到 ⇒ 明确报错退出（rc=3），绝不静默、绝不当成功。
  ★ 为什么在 Python：macOS（macmini）**不自带 util-linux 的 flock 命令**；
    「加锁」属**代码功能**，按 Leo 硬规则（shell 只允许零逻辑启动器）归 Python。
    用 stdlib ``fcntl.flock``（macOS 原生，无需任何外部命令）。
  锁路径走 Python 侧配置（env ``ORCH_LOCKFILE``，缺省 ``<root>/.nightly.lock``），
  **不硬编码进 shell**。

退出码（§2.9）：0 成功 / 1 需人 / 2 用法材料 / 3 环境（含「另一个 orch 在跑」）/ 4 未走完。
"""
from __future__ import annotations

import argparse
import fcntl
import os
import sys
from pathlib import Path
from typing import List, Optional, TextIO

from orch import __version__
from orch import decl as decl_mod
from orch.decl import Decl, DeclError

# 与 orchestrator 同码（避免循环 import，这里重复常量）
RC_OK = 0
RC_USAGE = 2
RC_LOCKED = 3          # 环境/资源不可用：另一个 orch 正持锁（§2.9 的 3）

ROOT = Path(__file__).resolve().parent.parent       # ~/night/orch
DEFAULT_STAGES = str(ROOT / "stages.yaml")

# 互斥锁文件（走 Python 侧配置；不硬编码进 shell）
LOCK_ENV = "ORCH_LOCKFILE"
DEFAULT_LOCK_NAME = ".nightly.lock"


class LockBusy(RuntimeError):
    """另一个 orch 实例正持锁（互斥失败）。"""


class RunLock:
    """基于 stdlib ``fcntl.flock`` 的进程互斥锁（macOS 原生，无需外部 flock 命令）。

    ★ 理由登记：macOS 不自带 util-linux 的 ``flock`` 命令；「加锁」是**代码功能**，
      按 Leo 硬规则（shell 只允许零逻辑启动器）落在 Python。``fcntl`` 是 stdlib、macOS 原生。

    语义：取 ``LOCK_EX | LOCK_NB``；抢不到 ⇒ :class:`LockBusy`（调用方明确报错退出）。
    持锁的 fd 在进程存活期间保持打开；:meth:`release`（或进程退出）自动释放。
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._fh: Optional[TextIO] = None

    def acquire(self) -> "RunLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, "a+", encoding="utf-8")
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:                     # 已被别的进程/描述符持有
            fh.close()
            raise LockBusy(
                f"另一个 orch 正在运行，本次不启动（锁 {self.path} 被占用）") from exc
        self._fh = fh
        return self

    def release(self) -> None:
        if self._fh is None:
            return
        try:
            fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            self._fh.close()
        except OSError:
            pass
        self._fh = None

    def __enter__(self) -> "RunLock":
        return self.acquire()

    def __exit__(self, *exc: object) -> bool:
        self.release()
        return False


def lock_path(root: Path = ROOT) -> Path:
    """锁文件路径：env ``ORCH_LOCKFILE``（绝对路径直接用；相对名落在 root 下）。"""
    name = os.environ.get(LOCK_ENV, DEFAULT_LOCK_NAME)
    p = Path(name)
    return p if p.is_absolute() else (Path(root) / p)


def acquire_run_lock(root: Path = ROOT) -> RunLock:
    """取本机 orch 互斥锁；抢不到抛 :class:`LockBusy`。"""
    return RunLock(lock_path(root)).acquire()



def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="orch",
        description="十二环节外层编排器（唯一真源 stages.yaml）。")
    p.add_argument("--version", action="version", version=f"orch {__version__}")
    sub = p.add_subparsers(dest="cmd", metavar="<cmd>")

    pd = sub.add_parser("decl", help="打印环节域与每环节 form/covers")
    pd.add_argument("path", nargs="?", default=DEFAULT_STAGES,
                    help="stages.yaml 路径（默认 stages.yaml）")

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--stages", default=DEFAULT_STAGES, help="stages.yaml 路径")
    common.add_argument("--verbose", "-v", action="store_true", help="打印每拍中间物")

    pr = sub.add_parser("run", parents=[common], help="跑编排主循环")
    pr.add_argument("--req-id", required=True, help="需求 id（staging/<req_id>/）")
    pr.add_argument("--max-stages", type=int, default=None, help="本次最多执行几拍")
    pr.add_argument("--dry-run", action="store_true", help="只打印下一环节，不执行")

    pn = sub.add_parser("rerun", parents=[common], help="断点重跑（只重跑未 verified）")
    pn.add_argument("--req-id", required=True, help="需求 id")
    pn.add_argument("--from", dest="from_n", type=int, default=None,
                    help="从指定环节号起重跑（省略=从最后失败环节）")
    pn.add_argument("--max-stages", type=int, default=None, help="本次最多执行几拍")
    pn.add_argument("--dry-run", action="store_true", help="只打印重跑计划，不执行")

    return p


def _load_decl(path: str) -> Optional[Decl]:
    try:
        return Decl.load(path)
    except DeclError as exc:
        print(f"decl 校验失败：{exc}", file=sys.stderr)
        return None


def _make_client():
    from common.llaat import LlaatClient
    return LlaatClient()


def _make_config(verbose: bool):
    from orch.orchestrator import OrchConfig
    cfg = OrchConfig.from_env()
    if verbose:
        cfg.verbose = True
    return cfg


def cmd_decl(args: argparse.Namespace) -> int:
    return decl_mod.main([args.path])


def cmd_run(args: argparse.Namespace) -> int:
    decl = _load_decl(args.stages)
    if decl is None:
        return RC_USAGE
    try:
        lock = acquire_run_lock(ROOT)
    except LockBusy as exc:
        print(f"orch run：{exc}", file=sys.stderr)
        return RC_LOCKED
    try:
        from orch.orchestrator import Orchestrator
        orch = Orchestrator(decl, ROOT, _make_client(), _make_config(args.verbose))
        return orch.run(args.req_id, max_stages=args.max_stages, dry_run=args.dry_run)
    finally:
        lock.release()


def cmd_rerun(args: argparse.Namespace) -> int:
    decl = _load_decl(args.stages)
    if decl is None:
        return RC_USAGE
    try:
        lock = acquire_run_lock(ROOT)
    except LockBusy as exc:
        print(f"orch rerun：{exc}", file=sys.stderr)
        return RC_LOCKED
    try:
        from orch.rerun import rerun as do_rerun
        return do_rerun(decl, ROOT, _make_client(), args.req_id, from_n=args.from_n,
                        max_stages=args.max_stages, dry_run=args.dry_run,
                        config=_make_config(args.verbose))
    finally:
        lock.release()


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    parser = _build_parser()
    ns = parser.parse_args(args)
    if not ns.cmd:
        parser.print_help()
        return RC_USAGE
    return {"decl": cmd_decl, "run": cmd_run, "rerun": cmd_rerun}[ns.cmd](ns)


if __name__ == "__main__":
    raise SystemExit(main())
