"""orch.cli —— 外层编排器入口（骨架）。

T01 范围（本文件只做【参数解析 + 分派骨架】）：
  * decl   —— 已实现：打印环节域与每环节 form/covers（转 orch.decl）；
  * run    —— 编排主循环（算 N / 分派 / 收口 / 推进 / 冻结）：T02 接线；
  * rerun  —— 断点重跑 `rerun --from <n>`：T02 接线。

本文件把分派位留好：真实现落进 orch.orchestrator（T02），本文件只做入口。
未接线的子命令在 T01 阶段如实报「未接线」，绝不静默装成功（退出码 2 = 用法/材料）。
"""
from __future__ import annotations

import argparse
import sys
from typing import List, Optional

from orch import __version__, decl as decl_mod

# 退出码（§2.9，编排器口径）
RC_OK = 0          # 全环节 verified + 冻结 + FINAL.md 落盘
RC_NEED_HUMAN = 1  # 关键环节内容失败 => 判定「需人」
RC_USAGE = 2       # 用法 / 材料错（YAML 读不了 / req 目录缺 / prompt 缺）
RC_ENV = 3         # 环境不可用（LLAAT 不通 / 8091 不通 / pi 起不来）
RC_WALL = 4        # 撞墙（墙钟 / 步数上限）=> 如实报「未走完」

_NOT_YET = "该子命令在后续任务（T02）接线；T01 仅交付骨架。"


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="orch",
        description="十二环节外层编排器（唯一真源 stages.yaml）。")
    p.add_argument("--version", action="version", version=f"orch {__version__}")
    sub = p.add_subparsers(dest="cmd", metavar="<cmd>")

    # decl：已实现
    pd = sub.add_parser("decl", help="打印环节域与每环节 form/covers")
    pd.add_argument("path", nargs="?", default="stages.yaml",
                    help="stages.yaml 路径（默认 stages.yaml）")

    # run：骨架
    pr = sub.add_parser("run", help="跑完整编排循环（T02 接线）")
    pr.add_argument("--req-id", required=False, help="需求 id（staging/<req_id>/）")
    pr.add_argument("--max-stages", type=int, default=None, help="最多推进几个环节")
    pr.add_argument("--dry-run", action="store_true", help="只算不跑")

    # rerun：骨架
    pn = sub.add_parser("rerun", help="断点重跑（T02 接线）")
    pn.add_argument("--req-id", required=False, help="需求 id")
    pn.add_argument("--from", dest="from_n", type=int, default=None,
                    help="从指定环节号起重跑（省略=从最后失败环节）")

    return p


def cmd_decl(args: argparse.Namespace) -> int:
    return decl_mod.main([args.path])


def cmd_run(args: argparse.Namespace) -> int:
    # T01：骨架，如实报未接线（编排主循环在 T02 的 orch.orchestrator）。
    print(f"run: {_NOT_YET}", file=sys.stderr)
    return RC_USAGE


def cmd_rerun(args: argparse.Namespace) -> int:
    # T01：骨架，如实报未接线（断点重跑在 T02 的 orch.rerun）。
    print(f"rerun: {_NOT_YET}", file=sys.stderr)
    return RC_USAGE


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    parser = _build_parser()
    ns = parser.parse_args(args)
    if not ns.cmd:
        parser.print_help()
        return RC_USAGE
    handler = {
        "decl": cmd_decl,
        "run": cmd_run,
        "rerun": cmd_rerun,
    }[ns.cmd]
    return handler(ns)


if __name__ == "__main__":
    raise SystemExit(main())
