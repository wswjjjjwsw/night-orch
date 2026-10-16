"""orch.rerun —— 断点重跑（外层侧；架构文档 §2.12 / §S8）。

★ 语义（复杂处，写清「为什么这么判」）：

  铁律是「**不接受全部重跑**」（Leo：「我能接受最后一个出问题的节点或者几个节点重跑」）。
  因此本模块只有一条主线判定：**已 verified 的环节一律跳过 —— 永不重跑、永不覆盖其产物**。
  这不是"优化"，是硬约束：保证已通过的工作不会因为一次局部失败被推翻。

  `--from n`（floor）：把「地板」抬到 n。作用有二 ——
    · n 之前的环节即便未 verified 也不再动（用于「我确信前面没问题，从 n 开始修」）；
    · 不给 --from 时，floor = **第一个未 verified 的环节**（=「最后失败 / 未跑的那个」，
      这正是默认的断点位置，由 ledger.current_stage 给出）。

  判定：
    to_run  = { n ∈ 主推进域 | n >= floor 且 status(n) != verified }
    skipped = { n ∈ 主推进域 | status(n) == verified }

  ★ 为什么 skipped 取「全部已 verified」而不是「仅 floor 之前的」：
    铁律针对的是「已完成的别重做」，而 verified 就是「已完成」的定义，与它相对
    floor 的位置无关。floor 之后却已 verified 的环节，本来也该跳过。
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from common.clock import iso_from_epoch
from orch.decl import Decl
from orch.ledger import Ledger, ST_VERIFIED
from orch.orchestrator import RC_OK, RC_USAGE, Orchestrator, OrchConfig


@dataclass
class RerunPlan:
    """重跑计划（可打印 / 可举证「没有全量重跑」）。"""
    req_id: str
    floor: Optional[int]
    to_run: List[int] = field(default_factory=list)
    skipped: List[Dict[str, Any]] = field(default_factory=list)

    def summary_lines(self) -> List[str]:
        out = [f"重跑计划：req_id={self.req_id}｜floor={self.floor}"]
        out.append(f"  将重跑（未 verified）：{self.to_run or '（无）'}")
        if self.skipped:
            out.append(f"  跳过（已 verified，产物保留、mtime 不变）：")
            for s in self.skipped:
                mt = iso_from_epoch(s["mtime"]) if s.get("mtime") else "（无产物）"
                out.append(f"    n={s['n']:>3}  {s['artifact']}  mtime={mt}")
        else:
            out.append("  跳过（已 verified）：（无）")
        return out


def plan_rerun(decl: Decl, ledger: Ledger, staging_dir: Any,
               from_n: Optional[int] = None) -> RerunPlan:
    """算「该跑哪些、跳哪些」——**只读**，不改任何状态。"""
    staging = Path(staging_dir)
    domain = decl.main_domain
    verified = {n for n in domain if ledger.status(n) == ST_VERIFIED}

    if from_n is None:
        floor = ledger.current_stage(domain)
        if floor is None:                      # 全 verified：无失败点，地板取最小
            floor = domain[0] if domain else None
    else:
        floor = from_n

    to_run = [n for n in domain
              if (floor is None or n >= floor) and n not in verified]

    skipped: List[Dict[str, Any]] = []
    for n in domain:
        if n in verified:
            spec = decl.get(n)
            ap = staging / spec.artifact
            skipped.append({"n": n, "artifact": str(ap),
                            "exists": ap.exists(),
                            "mtime": ap.stat().st_mtime if ap.exists() else None})
    return RerunPlan(req_id=str(staging.name), floor=floor, to_run=to_run, skipped=skipped)


def rerun(decl: Decl, root: Any, client: Any, req_id: str,
          from_n: Optional[int] = None, max_stages: Optional[int] = None,
          dry_run: bool = False, config: Optional[OrchConfig] = None) -> int:
    """从「最后失败 / 指定环节」起重跑；已 verified 环节产物保留。"""
    staging = Path(root) / "staging" / req_id
    ledger_path = staging / "ledger.jsonl"
    if not ledger_path.exists():
        print(f"rerun：{ledger_path} 不存在（该 req 还没跑过？）", file=sys.stderr)
        return RC_USAGE
    ledger = Ledger.at(ledger_path)
    plan = plan_rerun(decl, ledger, staging, from_n)
    for ln in plan.summary_lines():
        print(ln)
    if not plan.to_run:
        print("rerun：无未 verified 环节 → 无需重跑（已 verified 的全部原样保留）。")
        return RC_OK
    print(f"rerun：将重跑 {plan.to_run}；跳过已 verified "
          f"{[s['n'] for s in plan.skipped]}（产物保留、不覆盖）。")
    if dry_run:
        print("rerun：--dry-run，不执行。")
        return RC_OK
    orch = Orchestrator(decl, root, client, config)
    return orch.run(req_id, floor=plan.floor, max_stages=max_stages)
