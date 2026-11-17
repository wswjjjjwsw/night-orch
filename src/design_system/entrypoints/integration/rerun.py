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
    to_run  = { n ∈ 重跑域 | n >= floor 且 status(n) != verified }
    skipped = { n ∈ 重跑域 | status(n) == verified }

  ★ 为什么 skipped 取「全部已 verified」而不是「仅 floor 之前的」：
    铁律针对的是「已完成的别重做」，而 verified 就是「已完成」的定义，与它相对
    floor 的位置无关。floor 之后却已 verified 的环节，本来也该跳过。

  ★ D1 修正（QA 抓到的缺陷）：**重跑域必须覆盖交付层**。
    「重跑域」= 主推进域 **∪** 交付层（``decl.domain``，即 stages.yaml 里全部环节号）。
    此前只取 ``decl.main_domain``（排除 8/9/10）——交付层失败时 to_run 恒为空 ⇒
    ``rerun`` 走到「无未 verified 环节」分支 ⇒ **静默误报 rc=0**，而 FINAL.md 根本没生成。
    这与「不强收、不装成功」和 Leo 的「必须支持手动重跑最后失败的地方」直接冲突。
    修正后：交付层（8/9/10）失败也能被 plan 覆盖、被 rerun 恢复。

  ★ D1 修正之二：**「无待跑项」不等于「已收口」**。
    即便 to_run 为空，也要分两种：
      (a) 确实已收口（已冻结 **且** 交付产物齐）⇒ rc=0 名正言顺（真 no-op）；
      (b) 主域已 verified 但**尚未冻结 / 交付产物缺** ⇒ 必须真正走到
          ``_finalize`` / ``_run_delivery`` 去补齐；补齐后仍缺 ⇒ **如实报失败（非零）**，
          绝不 rc=0。收口核验见 :func:`_is_complete`。
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from design_system.contracts.timeutil import iso_from_epoch
from design_system.contracts.stages import Decl
from design_system.infrastructure.journal.stage_ledger import Ledger, ST_VERIFIED, EV_REDO
from design_system.infrastructure.storage.paths import staging_dir
from design_system.orchestration.stages.orchestrator import (
    RC_OK, RC_USAGE, RC_WALL, Orchestrator, OrchConfig)

# rerun 的「收口不全」退出码：run 报成功但冻结标记 / 交付产物仍缺。
# 复用外层语义里最贴切的 4（撞墙/未走完）——「交付层没真的走完」。
RC_INCOMPLETE = RC_WALL


def _ensure(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    return p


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


def _rerun_domain(decl: Decl) -> List[int]:
    """★ D1：重跑域 = 主推进域 ∪ 交付层（= stages.yaml 全部环节号，升序）。

    交付层（delivery 8/9/10）不在主推进域，但**同样是会失败的环节**；
    只按 ``decl.main_domain`` 规划会漏掉「交付层失败」⇒ 无待跑项 ⇒ 静默 rc=0。
    """
    return list(decl.domain)


def plan_rerun(decl: Decl, ledger: Ledger, staging_dir: Any,
               from_n: Optional[int] = None) -> RerunPlan:
    """算「该跑哪些、跳哪些」——**只读**，不改任何状态。"""
    staging = Path(staging_dir)
    domain = _rerun_domain(decl)                 # ★ D1：含交付层，不再只取 main_domain
    verified = {n for n in domain if ledger.status(n) == ST_VERIFIED}

    if from_n is None:
        floor = ledger.current_stage(domain)
        if floor is None:                      # 全 verified：无失败点，地板取最小
            floor = domain[0] if domain else None
    else:
        floor = from_n

    # ★ 2026-10-19：显式 --from N 时，N 本身即使已 verified 也要重跑
    #   —— 仲裁定向回环到 3（树）时，3 早已 verified；旧逻辑跳过它，
    #   must_fix 永远进不了树。from_n=None 的普通断点续跑保持原语义。
    to_run = [n for n in domain
              if (floor is None or n >= floor)
              and (n == from_n or n not in verified)]

    skipped: List[Dict[str, Any]] = []
    for n in domain:
        if n in verified:
            spec = decl.get(n)
            ap = staging / spec.artifact
            skipped.append({"n": n, "artifact": str(ap),
                            "exists": ap.exists(),
                            "mtime": ap.stat().st_mtime if ap.exists() else None})
    return RerunPlan(req_id=str(staging.name), floor=floor, to_run=to_run, skipped=skipped)


def _is_complete(decl: Decl, ledger: Ledger, staging: Any) -> bool:
    """★ D1：收口完成判定 = 「已冻结」 **且** 「（无交付层 或 交付产物全部落盘且非空）」。

    这是 rerun 报 rc=0 的**唯一**依据 —— 缺冻结标记 / 缺交付产物一律不算完成。
    """
    if ledger.derive().get("frozen") is None:
        return False
    for n in decl.delivery:
        spec = decl.get(n)
        ap = Path(staging) / spec.artifact
        if not (ap.exists() and ap.stat().st_size > 0):
            return False
    return True


def rerun(decl: Decl, root: Any, client: Any, req_id: str,
          from_n: Optional[int] = None, max_stages: Optional[int] = None,
          dry_run: bool = False, config: Optional[OrchConfig] = None) -> int:
    """从「最后失败 / 指定环节」起重跑；已 verified 环节产物保留。"""
    staging = staging_dir(root, req_id)   # ★ 同 orchestrator.run：走 orch/paths 统一口径
    ledger_path = staging / "ledger.jsonl"
    if not ledger_path.exists():
        print(f"rerun：{ledger_path} 不存在（该 req 还没跑过？）", file=sys.stderr)
        return RC_USAGE
    ledger = Ledger.at(ledger_path)
    plan = plan_rerun(decl, ledger, staging, from_n)
    for ln in plan.summary_lines():
        print(ln)
    if dry_run:
        print("rerun：--dry-run，不执行。")
        return RC_OK

    # ★ D1：「无待跑项」必须再分「真收口」与「未收口」两态，绝不一律当成功。
    if not plan.to_run and _is_complete(decl, ledger, staging):
        print("rerun：无未 verified 环节，且已冻结 + 交付产物齐 → 无需重跑（rc=0）。")
        return RC_OK
    if plan.to_run:
        print(f"rerun：将重跑 {plan.to_run}；跳过已 verified "
              f"{[s['n'] for s in plan.skipped]}（产物保留、不覆盖）。")
    else:
        print("rerun：无未 verified 环节，但**尚未「冻结 + 交付产物齐」**"
              "→ 走到收口 / 交付尾段去补齐（绝不静默当成功）。")

    # ★ 显式 --from N：先把 N 标成「已提交/未 verified」，否则 Orchestrator 的
    #   current_stage 看到 N 仍 verified 会直接跳过，定向回环根本进不了树。
    if from_n is not None:
        ledger.append(EV_REDO, n=int(from_n),
                      why="rerun --from %d（显式定向回环）" % int(from_n))
    from design_system.entrypoints.assembly.wiring import orchestrator_kwargs
    from design_system.infrastructure.storage.paths import staging_dir as _staging_dir
    orch = Orchestrator(
        decl, root, client, config,
        **orchestrator_kwargs(Path(root), client,
                              lambda rid: _ensure(_staging_dir(root, rid))))
    rc = orch.run(req_id, floor=plan.floor, max_stages=max_stages)

    # ★ D1 收口核验：只有【真的收到了货】才认 rc=0，否则如实报失败（非零），绝不装成功。
    if rc == RC_OK and not _is_complete(decl, ledger, staging):
        print("rerun：run 报成功，但冻结标记 / 交付产物仍缺 → 判失败（非零），不装成功。",
              file=sys.stderr)
        return RC_INCOMPLETE
    return rc
