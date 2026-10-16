"""scripts.migrate_legacy —— 旧件迁移脚本（★ 只写不跑；默认 --dry-run）。

规则（架构文档 §1.3 / §S3，Leo 锁定）：
  * 旧件（~/night/explore3、~/night/tree）【只挪不删、必须可恢复】；
  * 目标：~/night/orch/_legacy/<name>/；
  * ★ 本脚本默认只打印计划（--dry-run 隐式生效）；真正搬运用 --apply；
  * 绝不 rm，绝不用 shutil.rmtree；搬运用 shutil.move（同盘=改名，可逆）。

用法：
    python3 scripts/migrate_legacy.py                 # 只打印计划
    python3 scripts/migrate_legacy.py --dry-run       # 同上（显式）
    python3 scripts/migrate_legacy.py --apply         # 真搬（须显式声明）
    python3 scripts/migrate_legacy.py --restore       # 打印恢复办法

★ 交付方（T01）【不执行】本脚本；实际搬迁留待端到端通过后由主理人决定。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import List


@dataclass
class MovePlan:
    src: str
    dst: str
    exists: bool
    dst_exists: bool
    kind: str          # dir / file / missing


def build_plan(orch_root: Path, night_root: Path) -> List[MovePlan]:
    legacy = orch_root / "_legacy"
    pairs = [
        (night_root / "explore3", legacy / "explore3"),
        (night_root / "tree", legacy / "tree"),
    ]
    plan: List[MovePlan] = []
    for src, dst in pairs:
        if not src.exists():
            kind = "missing"
        elif src.is_dir():
            kind = "dir"
        else:
            kind = "file"
        plan.append(MovePlan(src=str(src), dst=str(dst), exists=src.exists(),
                             dst_exists=dst.exists(), kind=kind))
    return plan


def print_plan(plan: List[MovePlan], apply: bool) -> None:
    mode = "APPLY（真搬）" if apply else "DRY-RUN（只打印，不动）"
    print(f"迁移模式：{mode}")
    print("原则：只挪不删、必须可恢复；绝不 rm。")
    print("")
    for p in plan:
        mark = "->" if p.exists else "  "
        print(f"  {mark} {p.src}")
        print(f"      => {p.dst}   [{p.kind}"
              + (", 目标已存在!" if p.dst_exists else "") + "]")
    print("")
    print("执行后恢复办法（逐条原样贴回终端即可逆）：")
    for p in plan:
        print(f"  mv '{p.dst}' '{p.src}'")


def do_apply(plan: List[MovePlan]) -> int:
    for p in plan:
        src, dst = Path(p.src), Path(p.dst)
        if not p.exists:
            print(f"  跳过（源不存在）：{src}")
            continue
        if p.dst_exists:
            print(f"  ✗ 目标已存在，拒绝覆盖：{dst}", file=sys.stderr)
            return 2
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        print(f"  已挪：{src} -> {dst}")
    return 0


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="旧件迁移（只挪不删，可恢复）")
    ap.add_argument("--orch-root", default="~/night/orch")
    ap.add_argument("--night-root", default="~/night")
    ap.add_argument("--apply", action="store_true", help="真搬（默认只打印计划）")
    ap.add_argument("--dry-run", action="store_true", help="只打印计划（默认）")
    ap.add_argument("--restore", action="store_true", help="只打印恢复办法")
    ap.add_argument("--json", action="store_true", help="以 JSON 打印计划")
    a = ap.parse_args(list(sys.argv[1:] if argv is None else argv))

    orch_root = Path(a.orch_root).expanduser().resolve()
    night_root = Path(a.night_root).expanduser().resolve()
    plan = build_plan(orch_root, night_root)

    if a.json:
        print(json.dumps([asdict(p) for p in plan], ensure_ascii=False, indent=2))
        return 0

    if a.restore:
        print("恢复办法（把 _legacy/ 下的旧件挪回原位）：")
        for p in plan:
            print(f"  mv '{p.dst}' '{p.src}'")
        return 0

    apply = bool(a.apply) and not bool(a.dry_run)
    print_plan(plan, apply)
    if not apply:
        print("（未做任何改动。真搬请显式加 --apply。）")
        return 0
    return do_apply(plan)


if __name__ == "__main__":
    raise SystemExit(main())
