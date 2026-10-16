"""orch.cli —— 外层编排器入口（T02 起 run/rerun 已接线）。

子命令：
  decl   打印环节域与每环节 form/covers（orch.decl）
  run    跑编排主循环（orch.orchestrator.Orchestrator）
  rerun  断点重跑（orch.rerun.rerun）

退出码（§2.9）：0 成功 / 1 需人 / 2 用法材料 / 3 环境 / 4 未走完。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List, Optional

from orch import __version__
from orch import decl as decl_mod
from orch.decl import Decl, DeclError

# 与 orchestrator 同码（避免循环 import，这里重复常量）
RC_OK = 0
RC_USAGE = 2

ROOT = Path(__file__).resolve().parent.parent       # ~/night/orch
DEFAULT_STAGES = str(ROOT / "stages.yaml")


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
    from orch.orchestrator import Orchestrator
    orch = Orchestrator(decl, ROOT, _make_client(), _make_config(args.verbose))
    return orch.run(args.req_id, max_stages=args.max_stages, dry_run=args.dry_run)


def cmd_rerun(args: argparse.Namespace) -> int:
    decl = _load_decl(args.stages)
    if decl is None:
        return RC_USAGE
    from orch.rerun import rerun as do_rerun
    return do_rerun(decl, ROOT, _make_client(), args.req_id, from_n=args.from_n,
                    max_stages=args.max_stages, dry_run=args.dry_run,
                    config=_make_config(args.verbose))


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
