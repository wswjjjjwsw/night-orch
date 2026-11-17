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
import json
import os
import sys
from pathlib import Path
from typing import List, Optional, TextIO

from design_system import __version__
from design_system.contracts import stages as decl_mod
from design_system.contracts.stages import Decl, DeclError

# 与 orchestrator 同码（避免循环 import，这里重复常量）
RC_OK = 0
RC_USAGE = 2
RC_LOCKED = 3          # 环境/资源不可用：另一个 orch 正持锁（§2.9 的 3）

from design_system import REPO_ROOT as ROOT
from design_system.infrastructure.storage.stages_loader import load_stages
DEFAULT_STAGES = str(ROOT / "config" / "stages.yaml")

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

    # ★ 公开能力合同 v1：submit / status / advance（JSON 输出，stderr 只放诊断）
    def _add_workspace(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--workspace", default=os.environ.get("ORCH_STAGING_ROOT") or "",
                        help="工作区根（缺省 ORCH_STAGING_ROOT 或 <root>/staging）")

    ps = sub.add_parser("submit", parents=[common], help="提交设计请求（JSON 输出）")
    _add_workspace(ps)
    ps.add_argument("--request-file", required=True,
                    help="DesignRequest JSON 文件（或 - 从 stdin 读）")
    ps.add_argument("--no-advance", action="store_true",
                    help="只登记，不推进（供 worker 后续 advance）")

    pst = sub.add_parser("status", parents=[common], help="查询 run 公开状态（JSON）")
    _add_workspace(pst)
    pst.add_argument("--run-id", required=True)

    pa = sub.add_parser("advance", parents=[common], help="内部推进/恢复（worker）")
    _add_workspace(pa)
    pa.add_argument("--run-id", required=True)
    pa.add_argument("--max-stages", type=int, default=None)

    return p


def _load_decl(path: str) -> Optional[Decl]:
    try:
        return load_stages(path)
    except DeclError as exc:
        print(f"decl 校验失败：{exc}", file=sys.stderr)
        return None


def _make_client():
    from design_system.infrastructure.execution.llaat import LlaatClient
    return LlaatClient()


def _make_config(verbose: bool):
    from design_system.orchestration.stages.orchestrator import OrchConfig

    def _int(name: str, default: int) -> int:
        try:
            return int(os.environ.get(name, default))
        except (TypeError, ValueError):
            return default

    def _float(name: str, default: float) -> float:
        try:
            return float(os.environ.get(name, default))
        except (TypeError, ValueError):
            return default

    cfg = OrchConfig(
        max_rework=_int("ORCH_MAX_REWORK", 2),
        max_env_retry=_int("ORCH_MAX_ENV_RETRY", 2),
        prompt_budget=_int("ORCH_PROMPT_BUDGET", 4000),
        env_backoff_s=_float("ORCH_ENV_BACKOFF_S", 1.0),
        env_backoff_max_s=_float("ORCH_ENV_BACKOFF_MAX_S", 30.0),
        verbose=verbose)
    return cfg


def _staging_resolver(rid: str):
    from design_system.infrastructure.storage.paths import staging_dir
    p = staging_dir(ROOT, rid)
    p.mkdir(parents=True, exist_ok=True)
    return p


def cmd_decl(args: argparse.Namespace) -> int:
    from design_system.infrastructure.storage import stages_loader
    return stages_loader.main([args.path])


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
        from design_system.orchestration.stages.orchestrator import Orchestrator
        from design_system.entrypoints.assembly.wiring import orchestrator_kwargs
        client = _make_client()
        orch = Orchestrator(decl, ROOT, client, _make_config(args.verbose),
                            **orchestrator_kwargs(ROOT, client, _staging_resolver))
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
        from design_system.entrypoints.integration.rerun import rerun as do_rerun
        return do_rerun(decl, ROOT, _make_client(), args.req_id, from_n=args.from_n,
                        max_stages=args.max_stages, dry_run=args.dry_run,
                        config=_make_config(args.verbose))
    finally:
        lock.release()


# ── 公开能力合同 v1（JSON 输出）──────────────────────────────────────────
def _workspace(args: argparse.Namespace) -> Path:
    raw = getattr(args, "workspace", "") or os.environ.get("ORCH_STAGING_ROOT") or ""
    return Path(raw).expanduser() if raw else (ROOT / "staging")


def _service(args: argparse.Namespace):
    from design_system.entrypoints.integration.service import DesignService, ServiceConfig
    ws = _workspace(args)
    cfg = ServiceConfig(workspace=ws, repo_root=ROOT,
                        stages_path=Path(args.stages), verbose=bool(args.verbose))
    return DesignService(cfg, _make_client(), orch_config=_make_config(args.verbose))


def _json_out(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False))


def cmd_submit(args: argparse.Namespace) -> int:
    from design_system.contracts.design import ContractError, DesignRequest
    try:
        raw = sys.stdin.read() if args.request_file == "-" else Path(
            args.request_file).read_text(encoding="utf-8")
        req = DesignRequest.from_obj(json.loads(raw))
    except (OSError, json.JSONDecodeError, ContractError) as exc:
        _json_out({"error": str(exc), "kind": "invalid_request"})
        print(f"submit 请求非法：{exc}", file=sys.stderr)
        return 1
    try:
        res = _service(args).submit(req, advance=not args.no_advance)
    except Exception as exc:  # noqa: BLE001 — 传输/冲突/环境
        from design_system.infrastructure.storage.registry import RequestConflict
        kind = "conflict" if isinstance(exc, RequestConflict) else "error"
        _json_out({"error": str(exc), "kind": kind})
        print(f"submit 失败：{exc}", file=sys.stderr)
        return 1 if kind == "conflict" else 3
    _json_out(res.to_obj())
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    from design_system.entrypoints.integration.service import RunNotFound
    try:
        res = _service(args).status(args.run_id)
    except RunNotFound as exc:
        _json_out({"error": str(exc), "kind": "not_found"})
        print(f"status：{exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001
        _json_out({"error": str(exc), "kind": "error"})
        print(f"status 失败：{exc}", file=sys.stderr)
        return 3
    _json_out(res.to_obj())
    return 0


def cmd_advance(args: argparse.Namespace) -> int:
    from design_system.entrypoints.integration.service import RunNotFound
    try:
        res = _service(args).advance(args.run_id, max_stages=args.max_stages)
    except RunNotFound as exc:
        _json_out({"error": str(exc), "kind": "not_found"})
        return 1
    except Exception as exc:  # noqa: BLE001
        _json_out({"error": str(exc), "kind": "error"})
        print(f"advance 失败：{exc}", file=sys.stderr)
        return 3
    _json_out(res.to_obj())
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    parser = _build_parser()
    ns = parser.parse_args(args)
    if not ns.cmd:
        parser.print_help()
        return RC_USAGE
    return {"decl": cmd_decl, "run": cmd_run, "rerun": cmd_rerun,
            "submit": cmd_submit, "status": cmd_status,
            "advance": cmd_advance}[ns.cmd](ns)


if __name__ == "__main__":
    raise SystemExit(main())
