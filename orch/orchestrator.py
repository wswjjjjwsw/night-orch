"""orch.orchestrator —— 薄编排器：算当前环节 → 按形态分派 → 收口 → 推进 → 冻结/交付。

对应架构文档 §2.3（伪码）+ §2.9（错误处理与退出码）。

职责边界（写死，多一条都不要）：
  它做：读 YAML / 算当前环节 N / 按 spec.form 分派 / 读 ledger 算 N / 写 stage_submit 事件 /
        推进 N / 撞墙时按退出码分类 / 触发救火 hook。
  它不做：拼 prompt 正文（→ 执行器）/ 判内容好不好（→ 闸/LLAAT/leo-profile）/ 管排队（→ LLAAT）。
  ★ 不含任何阈值字面值 —— 阈值一律从 env 读（见 OrchConfig.from_env）。

进程退出码（§2.9）：
  0 全环节 verified + 冻结 + FINAL.md 落盘；1 关键环节内容失败⇒需人；2 用法/材料错；
  3 环境不可用；4 撞墙/未走完。
"""
from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from common.clock import now_iso
from orch.decl import Decl, StageSpec
from orch.executor import (
    EXIT_ENV, EXIT_JUDGE, EXIT_SHAPE, EXIT_TIMEOUT,
    ST_ABORT, ST_ENV, ST_OK, ST_REWORK, StageContext, StageResult, dispatch)
from orch.ledger import (
    EV_DELIVERY_SUBMIT, EV_DELIVERY_VERIFIED, EV_FREEZE, EV_STAGE_ABORT,
    EV_STAGE_ENV, EV_STAGE_REWORK, EV_STAGE_SUBMIT, EV_STAGE_VERIFIED,
    ST_VERIFIED, Ledger)

RC_OK = 0
RC_NEED_HUMAN = 1
RC_USAGE = 2
RC_ENV = 3
RC_WALL = 4


@dataclass
class OrchConfig:
    """阈值（一律从 env 读；编排器里不出现阈值字面值）。"""
    max_rework: int = 2
    max_env_retry: int = 2
    prompt_budget: int = 4000
    env_backoff_s: float = 1.0          # 环境类退避重试的基准（§2.9「退避重试」）
    env_backoff_max_s: float = 30.0     # 退避上限
    verbose: bool = False

    @classmethod
    def from_env(cls) -> "OrchConfig":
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

        verbose = str(os.environ.get("ORCH_VERBOSE", "")).lower() in ("1", "true", "yes", "on")
        return cls(
            max_rework=_int("ORCH_MAX_REWORK", 2),
            max_env_retry=_int("ORCH_MAX_ENV_RETRY", 2),
            prompt_budget=_int("ORCH_PROMPT_BUDGET", 4000),
            env_backoff_s=_float("ORCH_ENV_BACKOFF_S", 1.0),
            env_backoff_max_s=_float("ORCH_ENV_BACKOFF_MAX_S", 30.0),
            verbose=verbose,
        )


class Orchestrator:
    """薄编排器。一个前台进程，不后台常驻、不 daemon。"""

    def __init__(self, decl: Decl, root: Any, client: Any,
                 config: Optional[OrchConfig] = None):
        self.decl = decl
        self.root = Path(root)
        self.client = client
        self.config = config or OrchConfig.from_env()

    # ---------------------------------------------------------------- 上下文
    def stage_context(self, req_id: str, staging_dir: Path, **kw: Any) -> StageContext:
        return StageContext(req_id=req_id, root=self.root, staging_dir=Path(staging_dir),
                            decl=self.decl, client=self.client,
                            verbose=self.config.verbose, **kw)

    # ---------------------------------------------------------------- 主循环
    def run(self, req_id: str, floor: Optional[int] = None,
            max_stages: Optional[int] = None, dry_run: bool = False) -> int:
        """跑编排。

        @param floor   只处理 n >= floor 的环节（rerun 抬高地板用；None=全主推进域）
        @param max_stages  本次最多执行几拍（None=不限）
        @param dry_run 只打印下一环节，不执行
        """
        if not req_id:
            print("run: 缺 --req-id", file=sys.stderr)
            return RC_USAGE
        staging = self.root / "staging" / req_id
        staging.mkdir(parents=True, exist_ok=True)
        ledger = Ledger.at(staging / "ledger.jsonl")
        ctx = self.stage_context(req_id, staging)

        full = self.decl.main_domain
        domain = [n for n in full if (floor is None or n >= floor)]
        print(f"编排 run：req_id={req_id}｜主推进域={domain}｜floor={floor}｜"
              f"max_stages={max_stages}{'｜dry-run' if dry_run else ''}")

        executed = 0
        while True:
            N = ledger.current_stage(domain)
            if N is None:
                break                                  # 本域全 verified
            spec = self.decl.get(N)

            if dry_run:
                print(f"  [dry-run] 下一环节 N={N} form={spec.form} {spec.name} → 不执行")
                return RC_OK
            if max_stages is not None and executed >= max_stages:
                print(f"  ⏸ 停于 --max-stages={max_stages}（已 {executed} 拍 verified）；"
                      f"本域仍未走完，可续跑。")
                return RC_WALL
            print(f"  ▶ 环节 N={N}｜form={spec.form}｜{spec.name}"
                  f"（产物 {spec.artifact}，收口闸 {spec.gate}）")
            res = self._execute_stage(spec, ctx, ledger)
            if res.ok:
                executed += 1
                continue
            return self._map_failure(spec, res)

        # 退出主循环 = 本域全 verified；但冻结要求【全主推进域】都 verified
        if all(ledger.status(n) == ST_VERIFIED for n in full):
            return self._finalize(ctx, ledger)
        print(f"  ⏸ 本域 {domain} 已走完，但全流程未走完（前面仍有未 verified）"
              f"→ 不冻结，rc={RC_WALL}")
        return RC_WALL

    # ------------------------------------------------------- 跑一个环节（带重试）
    def _execute_stage(self, spec: StageSpec, ctx: StageContext, ledger: Ledger,
                       submit_ev: str = EV_STAGE_SUBMIT,
                       verify_ev: str = EV_STAGE_VERIFIED) -> StageResult:
        """跑一个环节，内含「该轮不算数 ⇒ 回退重跑」的有界重试。

        重试上限来自 config（内容类 max_rework / 环境类 max_env_retry），
        **不是**魔数；超限即返回带对应 exit_class 的硬结果，交由 run() 分类。
        """
        ex = dispatch(spec, ctx)
        reworks = 0
        envs = 0
        while True:
            attempt = reworks + envs
            ledger.append(submit_ev, n=spec.n, name=spec.name, form=spec.form,
                          retry=(attempt > 0))
            res = ex.run(spec, ctx)

            if res.status == ST_OK:
                ledger.append(verify_ev, n=spec.n, artifact=res.artifact)
                return res
            if res.status == ST_REWORK:
                reworks += 1
                ledger.append(EV_STAGE_REWORK, n=spec.n, why=res.notes,
                              exit_class=res.exit_class, try_no=reworks)
                if reworks > self.config.max_rework:
                    return StageResult(ST_ABORT, res.artifact, res.exit_class,
                                       f"内容类重试超上限(max_rework={self.config.max_rework})：{res.notes}",
                                       res.receipts)
                print(f"    ↻ 该轮不算数，回退重跑 N={spec.n}"
                      f"（第 {reworks}/{self.config.max_rework} 次）：{res.notes}")
                continue
            if res.status == ST_ENV:
                envs += 1
                ledger.append(EV_STAGE_ENV, n=spec.n, why=res.notes, try_no=envs)
                if envs > self.config.max_env_retry:
                    return StageResult(ST_ABORT, None, EXIT_ENV,
                                       f"环境类重试超上限(max_env_retry={self.config.max_env_retry})：{res.notes}",
                                       res.receipts)
                # §2.9「环境类：退避重试」—— 指数退避（base * 2^(n-1)，封顶）
                delay = min(self.config.env_backoff_max_s,
                            self.config.env_backoff_s * (2 ** (envs - 1)))
                print(f"    ↻ 退避重试 N={spec.n}（第 {envs}/{self.config.max_env_retry} 次，"
                      f"退避 {delay:g}s）：{res.notes}")
                if delay > 0:
                    time.sleep(delay)
                continue
            # ST_ABORT：硬停，不重试
            ledger.append(EV_STAGE_ABORT, n=spec.n, why=res.notes, exit_class=res.exit_class)
            return res

    # ---------------------------------------------------------------- 失败分类
    def _map_failure(self, spec: StageSpec, res: StageResult) -> int:
        if res.exit_class == EXIT_ENV:
            print(f"  ✗ 环节 N={spec.n} 环境类失败耗尽：{res.notes}")
            self._rescue_hook(spec, res)
            return RC_ENV
        if res.exit_class in (EXIT_JUDGE, EXIT_SHAPE):
            print(f"  ✗ 环节 N={spec.n} 内容类失败（{res.exit_class}）：{res.notes}"
                  f" → 判定「需人」，保留现场")
            return RC_NEED_HUMAN
        if res.exit_class == EXIT_TIMEOUT:
            print(f"  ✗ 环节 N={spec.n} 撞墙（超时）：{res.notes}")
            return RC_WALL
        return RC_ENV

    def _rescue_hook(self, spec: StageSpec, res: StageResult) -> None:
        """环节级救火 hook（常开、主链内、无开关；§2.10）。

        T05 将接 orch/rescue.py：判「整树倒下」→ 停住 → 拉 claude（强制 timer
        + 注入 prompt「不要质疑模型能力，从工程学上解决」）→ 介入产出回主链。
        """
        print("    [救火 hook] 环节级救火常开、主链内、无开关 —— T05 接 orch/rescue.py"
              "（拉 claude + 强制 timer + 注入 prompt）")

    # ---------------------------------------------------------------- 冻结/交付
    def _finalize(self, ctx: StageContext, ledger: Ledger) -> int:
        print("  ✔ 全主推进域 verified → 冻结")
        ledger.append(EV_FREEZE, frozen_at=now_iso())
        ledger.write_view()
        rc = self._run_delivery(ctx, ledger)
        if rc == RC_OK:
            if self.decl.delivery:
                final = ctx.staging_dir / "FINAL.md"
                print(f"  ✔ 冻结 + 交付完成；FINAL.md = {final}"
                      f"（{'在' if final.exists() else '缺'}）")
            else:
                print("  ✔ 冻结 + 交付完成（本 decl 未声明交付层）")
        return rc

    def _run_delivery(self, ctx: StageContext, ledger: Ledger) -> int:
        """尾段：交付层（8/9/10）串行起（不进主推进循环；接 leo-profile 终审在 T05）。"""
        if not self.decl.delivery:
            return RC_OK
        print(f"  尾段：串行起交付层 {self.decl.delivery}（leo-profile 终审在 T05 接）")
        for n in self.decl.delivery:
            spec = self.decl.get(n)
            print(f"  ▶ 交付 N={n}｜{spec.name}（产物 {spec.artifact}，收口闸 {spec.gate}）")
            res = self._execute_stage(spec, ctx, ledger,
                                      submit_ev=EV_DELIVERY_SUBMIT,
                                      verify_ev=EV_DELIVERY_VERIFIED)
            if not res.ok:
                return self._map_failure(spec, res)
        return RC_OK
