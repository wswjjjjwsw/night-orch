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

import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from common.clock import now_iso
from common.claude import ClaudeLauncher, TreeDownSignals
from orch.arb import Arb
from orch.decl import Decl, StageSpec
from orch.executor import (
    EXIT_ENV, EXIT_JUDGE, EXIT_SHAPE, EXIT_TIMEOUT,
    ST_ABORT, ST_ENV, ST_OK, ST_REWORK, StageContext, StageResult, dispatch)
from orch.ledger import (
    EV_DELIVERY_SUBMIT, EV_DELIVERY_VERIFIED, EV_FREEZE, EV_OVERRIDE, EV_REDO,
    EV_RESCUE, EV_STAGE_ABORT, EV_STAGE_ENV, EV_STAGE_REWORK, EV_STAGE_SUBMIT,
    EV_STAGE_VERIFIED, ST_VERIFIED, Ledger)
from orch.leo import (DELIVER_REVIEW_STAGES, DirectPiLeoRunner, Leo,
                      LlaatLeoRunner, collect_prompt_inputs)
from orch.paths import staging_dir
from orch.req import Req
from orch.rescue import StageRescue

RC_OK = 0
RC_NEED_HUMAN = 1
RC_USAGE = 2
RC_ENV = 3
RC_WALL = 4

# 入口 SOP 被跳过时，写进 FINAL.md 的机械锚点（非静默；见 prompts/-1-entry.md 硬规矩）
SOP_SKIPPED_MARK = "<!-- ORCH:ENTRY_SOP_SKIPPED -->"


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
                 config: Optional[OrchConfig] = None, *,
                 leo: Any = None, rescue: Any = None, arb: Any = None,
                 req_dir: Any = None, journal: Any = None,
                 artifacts: Any = None, budget: Any = None,
                 run_id: str = ""):
        self.decl = decl
        self.root = Path(root)
        self.client = client
        self.config = config or OrchConfig.from_env()
        # 逐单覆盖真源目录（REQ/<req_id>.md）；缺省 <root>/REQ。测试可注入临时目录。
        self.req_dir = Path(req_dir) if req_dir is not None else (self.root / "REQ")
        # 本条需求（run() 里加载；供交付层「入口 SOP 未走」的非静默标注用）。
        self.req: Optional[Req] = None
        # 环节级救火 / 仲裁 / leo-profile 终审（§2.10 / §2.11 / §2.14）。
        # 可在构造时注入（测试用桩）；缺省在 run() 里按 staging 目录惰性建（见 _ensure_helpers）。
        self.leo = leo
        self.rescue = rescue
        self.arb = arb
        # ★ 公开合同层注入：journal / artifacts / budget 都是可选钩子。
        #   缺省 None ⇒ 旧行为完全不变（离线电池与既有调用方零改动）。
        self.journal = journal
        self.artifacts = artifacts
        self.budget = budget
        self.run_id = run_id or ""
        self.budget_exhausted = False

    def _ensure_helpers(self, staging_dir: Path) -> None:
        """按 staging 目录惰性建三个协作件。

        ★ D2 / D3：**生产默认装配走真路径**（Leo 要的「真接」）：
          * rescue 默认注入真 :class:`~common.claude.ClaudeLauncher`（读 ``ORCH_CLAUDE_CMD``，
            缺省 ``claude``）—— 判「整树倒下」时真拉 claude；
          * leo 默认注入 :class:`~orch.leo.LlaatLeoRunner`（**经 LLAAT**，不直连 pi）；
          * arb 无外部依赖，直接构造。
        离线电池 / 单测须**显式注入桩**（DryLauncher / 假 claude / 桩 runner）覆盖默认，
        以保证「绝不真拉 claude / 绝不真起 leo-profile」。
        """
        if self.rescue is None:
            self.rescue = StageRescue(staging_dir, launcher=ClaudeLauncher())
        if self.arb is None:
            self.arb = Arb(staging_dir)
        if self.leo is None:
            # ★ Leo 2026-10-17：LLAAT 的 kind=agent 只认 pi / qwen，装不下 "leo-profile"
            #   ⇒ 主路仍先走 LLAAT（离线桩/单测走这条），装不下时**降级直连 deepseek**。
            #   直连是唯一一处「不经 LLAAT」的模型调用，例外登记在 orch/leo.py 的
            #   DirectPiLeoRunner docstring 里。
            self.leo = Leo(staging_dir, runner=LlaatLeoRunner(
                self.client, fallback=DirectPiLeoRunner()))

    def _guard_prompt_changes(self, staging_dir: Path) -> None:
        """★ D3 真实调用点：prompt / 装配输入有改动 ⇒ 真调 leo-profile 审并记账。

        比对「本条 decl 会用到的 prompts/** 与装配输入」相对上一轮基线；有改动即调
        :meth:`orch.leo.Leo.review_prompt_change`（记账落 ``leo.jsonl``）。旁路失败不拖垮主链。
        """
        if self.leo is None:
            return
        try:
            inputs = collect_prompt_inputs(self.decl, self.root)
            v = self.leo.guard_prompt_changes(inputs)
        except Exception as exc:  # noqa: BLE001 — 终审旁路不拖垮主链
            print(f"  ⚠ prompt 改动审核失败（不阻断主链）：{exc}")
            return
        if v is not None:
            print(f"  ⚖ prompt 改动 → leo-profile 终审：verdict={v.verdict}"
                  f"（kind=prompt_change，runner={type(self.leo.runner).__name__}）")

    # ------------------------------------------------------- 逐单覆盖（per-req）
    def _apply_req_overrides(self, req: Req, ledger: Ledger) -> Decl:
        """把 ``REQ/<req_id>.md`` 的**逐单覆盖**应用到 decl，返回**生效 decl**。

        覆盖只对本条需求生效，**绝不回写** ``stages.yaml``（两者互不写，见 ``orch.req``）。
        目前支持：
          * ``EXPLORE_ENTRY_SOP=off`` ⇒ 去掉 ``-1`` 入口 SOP 环节（跳过，**但不静默**）；
          * ``SKIP_STAGES=1,2``       ⇒ 逐单跳过指定环节号。

        ★ 非静默：凡读到 ``REQ`` 文件（或有实际跳过）即在 ledger 记一条 ``override`` 事件，
          「入口 SOP 未走」另在交付层由 :meth:`_annotate_entry_sop` 写进 FINAL.md。
        """
        skip: List[int] = list(req.skip_stages)
        if req.entry_sop_off and (-1) in self.decl.domain:
            skip.append(-1)
        skip = sorted({n for n in skip if n in self.decl.domain})
        effective = self.decl.without(skip) if skip else self.decl
        if req.has_file or skip:
            ledger.append(EV_OVERRIDE, req_id=req.req_id,
                          entry_sop=("off" if req.entry_sop_off else "on"),
                          skipped=skip,
                          source=(str(req.path) if req.path is not None else None))
            if skip:
                print(f"  逐单覆盖：REQ/{req.req_id}.md ⇒ 跳过环节 {skip}"
                      f"（入口 SOP {'关' if req.entry_sop_off else '开'}）")
        return effective

    def _annotate_entry_sop(self, ctx: StageContext, ledger: Ledger) -> None:
        """★ 非静默：若入口 SOP 被跳过 ⇒ 在 FINAL.md 写明「SOP 未走」。

        依据 ``prompts/-1-entry.md`` 的硬规矩（``EXPLORE_ENTRY_SOP=off`` 时可跳过，
        但**不许静默**：FINAL.md 必须写明「SOP 未走」）。
        本步是**驱动器**行为（代码渲染，非模型自由发挥）；幂等：已标注则不重复写。
        """
        req = self.req
        if req is None or not req.entry_sop_off or not self.decl.delivery:
            return
        final = ctx.staging_dir / "FINAL.md"
        if not final.exists():
            print("  ⚠ 入口 SOP 未走，但 FINAL.md 不存在 ⇒ 无法标注（如实报告）")
            return
        text = final.read_text(encoding="utf-8")
        if SOP_SKIPPED_MARK in text:
            return
        note = (
            "\n\n---\n" + SOP_SKIPPED_MARK + "\n"
            "> ⚠ **入口 SOP 未走**（`EXPLORE_ENTRY_SOP=off`）：本单未经 `-1` 入口 agent，"
            f"原始诉求由 `REQ/{req.req_id}.md` 承载（首行为模糊需求本体）。\n")
        final.write_text(text.rstrip() + note, encoding="utf-8")
        ledger.append(EV_OVERRIDE, req_id=req.req_id, entry_sop="off",
                      annotated_final=str(final))
        print(f"  ✔ 入口 SOP 未走 ⇒ 已在 FINAL.md 写明（{SOP_SKIPPED_MARK}）")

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
        # ★ 工作区根走统一口径（orch/paths）：生产用 ORCH_STAGING_ROOT 指到仓库外，
        #   这样 pi 向上找指令文件时不会再命中 orch/AGENTS.md（详见 paths 模块头）。
        staging = staging_dir(self.root, req_id)
        staging.mkdir(parents=True, exist_ok=True)
        ledger = Ledger.at(staging / "ledger.jsonl")
        # ★ 逐单覆盖（per-req）：先读 REQ/<req_id>.md（若有）→ 应用到 decl；
        #   本条 run 全程用「生效 decl」（domain / delivery / get 均据它）。
        self.req = Req.load(self.root, req_id, req_dir=self.req_dir)
        self.decl = self._apply_req_overrides(self.req, ledger)
        ctx = self.stage_context(req_id, staging)
        self._ensure_helpers(staging)
        if not dry_run:
            # ★ D3 真实调用点：凡 prompts/** 或提示装配输入被改动 ⇒ 真调 leo-profile 审并记账。
            self._guard_prompt_changes(staging)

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
            if self.budget_exhausted:
                print("  ⏸ 探索/求解预算触顶：停止新派发，转入预留收束预算")
                break
            return self._map_failure(spec, res, ctx, ledger)

        # ★ 预算触顶：不再扩树，但必须使用预留收束预算完成整合/交付（§6.2）。
        if self.budget_exhausted:
            if self.journal is not None:
                self.journal.append("RunFrozen", partial=True,
                                    why="exploration_budget_exhausted")
            rc = self._run_delivery(ctx, ledger)
            return rc if rc != RC_OK else RC_WALL

        # 退出主循环 = 本域全 verified；但冻结要求【全主推进域】都 verified
        if all(ledger.status(n) == ST_VERIFIED for n in full):
            return self._finalize(ctx, ledger)
        print(f"  ⏸ 本域 {domain} 已走完，但全流程未走完（前面仍有未 verified）"
              f"→ 不冻结，rc={RC_WALL}")
        return RC_WALL

    # ------------------------------------------------- 公开合同层钩子（可选）
    # ★ 这些钩子只在 journal/artifacts/budget 注入时生效；缺省 None 时旧行为不变。
    def _stage_key(self, spec: StageSpec, generation: int) -> str:
        import hashlib
        raw = "%s|stage:%s|%s|gen:%d" % (
            self.run_id or "run", spec.n, spec.artifact, int(generation))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _stage_generation(self, spec: StageSpec) -> int:
        if self.journal is None:
            return 0
        n = 0
        for ev in self.journal.read():
            if ev.type == "Reject" and ev.payload.get("step") == spec.n:
                n += 1
        return n

    def _accepted_for(self, spec: StageSpec, key: str) -> Optional[Dict[str, Any]]:
        if self.journal is None:
            return None
        for ev in reversed(self.journal.read()):
            if ev.type == "Accepted" and ev.payload.get("key") == key:
                return dict(ev.payload)
        return None

    def _journal_planned(self, spec: StageSpec, attempt: int, key: str,
                         kind: str, input_digest: str) -> None:
        if self.journal is None:
            return
        self.journal.append("ActionPlanned", key=key, step=spec.n, act="stage",
                            attempt=int(attempt), budget_kind=kind,
                            reserved_calls=1, input_digest=input_digest,
                            policy_version=str(getattr(self.decl, "version", "")))

    def _journal_attempt(self, spec: StageSpec, res: StageResult, key: str,
                         kind: str) -> None:
        if self.journal is None:
            return
        if res.status == ST_OK:
            self.journal.append("Accepted", key=key, step=spec.n, act="stage",
                                budget_kind=kind, reserved_calls=1,
                                artifact=res.artifact, cost={"calls": 1},
                                usage_known=False)
        else:
            code = res.exit_class if res.status == ST_REWORK else (
                "env" if res.status == ST_ENV else "abort")
            self.journal.append("Reject", key=key, step=spec.n, act="stage",
                                code=code, why=str(res.notes)[:300],
                                retryable=(res.status in (ST_REWORK, ST_ENV)))
        if self.budget is not None:
            self.budget.charge(kind, 1, usage_known=False)

    def _seal_stage_artifact(self, spec: StageSpec, artifact: Optional[str]) -> Any:
        if self.artifacts is None or self.journal is None or not artifact:
            return None
        p = Path(artifact)
        if not p.exists():
            return None
        try:
            text = p.read_text(encoding="utf-8")
            ref = self.artifacts.seal(spec.artifact, text)
        except Exception as exc:  # noqa: BLE001 — 封存失败不冒充成功
            self.journal.append("Diagnostic", event="seal_failed",
                                step=spec.n, why=str(exc)[:200])
            return None
        self.journal.append("StepClosed", step=spec.n, artifact=ref.id,
                            digest=ref.digest, ref=ref.ref, version=ref.version)
        return ref

    @staticmethod
    def _stage_input_digest(ctx: StageContext, spec: StageSpec) -> str:
        import hashlib
        h = hashlib.sha256()
        try:
            for g in (getattr(spec, "inputs", None) or []):
                if str(g).startswith("@"):
                    continue
                for p in sorted(ctx.staging_dir.glob(g)):
                    if p.is_file():
                        h.update(p.name.encode("utf-8"))
                        h.update(p.read_bytes())
        except OSError:
            pass
        return h.hexdigest()

    # ------------------------------------------------------- 跑一个环节（带重试）
    def _execute_stage(self, spec: StageSpec, ctx: StageContext, ledger: Ledger,
                       submit_ev: str = EV_STAGE_SUBMIT,
                       verify_ev: str = EV_STAGE_VERIFIED,
                       max_rework: Optional[int] = None) -> StageResult:
        """跑一个环节，内含「该轮不算数 ⇒ 回退重跑」的有界重试。

        重试上限来自 config（内容类 max_rework / 环境类 max_env_retry），
        **不是**魔数；超限即返回带对应 exit_class 的硬结果，交由 run() 分类。
        """
        ex = dispatch(spec, ctx)
        reworks = 0
        envs = 0
        kind = "convergence" if spec.n in self.decl.delivery else "exploration"
        generation = self._stage_generation(spec)
        key = self._stage_key(spec, generation)

        # ★ 采纳幂等：同 key 已有 Accepted ⇒ 复用结果，不重复调用模型。
        accepted = self._accepted_for(spec, key)
        if accepted is not None:
            artifact = accepted.get("artifact")
            if artifact and Path(str(artifact)).exists():
                ledger.append(submit_ev, n=spec.n, name=spec.name, form=spec.form,
                              retry=False)
                self._seal_stage_artifact(spec, str(artifact))
                ledger.append(verify_ev, n=spec.n, artifact=artifact)
                return StageResult(ST_OK, str(artifact), EXIT_DONE,
                                   "已采纳动作复用（不重复调用模型）")

        # ★ 交付层的审核环节（8/10）用 max_rework=0：它们的「需修改」不是环节失败，
        #   而是一条**冲突**（must_fix[]）—— 由 orch.arb 裁决回环点，不是同 prompt 重跑。
        #   旧实现把 8 重试 3 次再抛「需人」，仲裁永远拿不到 must_fix。
        rework_limit = self.config.max_rework if max_rework is None else int(max_rework)
        while True:
            attempt = reworks + envs
            ledger.append(submit_ev, n=spec.n, name=spec.name, form=spec.form,
                          retry=(attempt > 0))
            # ★ 预算闸：探索/收束分离；触顶只停派发，已预留收束预算不被侵占。
            if self.budget is not None and not self.budget.can_dispatch(kind, 1):
                self.budget_exhausted = True
                if self.journal is not None:
                    self.journal.append("Diagnostic", event="budget_exhausted",
                                        step=spec.n, kind=kind)
                return StageResult(ST_ABORT, None, EXIT_TIMEOUT,
                                   "%s 预算触顶：停止新派发" % kind)
            if self.journal is not None:
                self._journal_planned(spec, attempt, key, kind,
                                      self._stage_input_digest(ctx, spec))
            res = ex.run(spec, ctx)
            if self.journal is not None:
                self._journal_attempt(spec, res, key, kind)

            if res.status == ST_OK:
                ledger.append(verify_ev, n=spec.n, artifact=res.artifact)
                # 数据（产物文件）已在执行器落盘；这里封存并记 StepClosed。
                self._seal_stage_artifact(spec, res.artifact)
                return res
            if res.status == ST_REWORK:
                reworks += 1
                ledger.append(EV_STAGE_REWORK, n=spec.n, why=res.notes,
                              exit_class=res.exit_class, try_no=reworks)
                if reworks > rework_limit:
                    return StageResult(ST_ABORT, res.artifact, res.exit_class,
                                       f"内容类重试超上限(max_rework={rework_limit})：{res.notes}",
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
    def _map_failure(self, spec: StageSpec, res: StageResult,
                     ctx: StageContext, ledger: Ledger) -> int:
        if res.exit_class == EXIT_ENV:
            print(f"  ✗ 环节 N={spec.n} 环境类失败耗尽：{res.notes}")
            self._rescue_hook(spec, res, ctx, ledger)
            return RC_ENV
        if res.exit_class in (EXIT_JUDGE, EXIT_SHAPE):
            print(f"  ✗ 环节 N={spec.n} 内容类失败（{res.exit_class}）：{res.notes}"
                  f" → 判定「需人」，保留现场")
            return RC_NEED_HUMAN
        if res.exit_class == EXIT_TIMEOUT:
            print(f"  ✗ 环节 N={spec.n} 撞墙（超时）：{res.notes}")
            return RC_WALL
        return RC_ENV

    def _rescue_hook(self, spec: StageSpec, res: StageResult,
                     ctx: StageContext, ledger: Ledger) -> None:
        """环节级救火（常开、主链内、无开关；§2.10）。

        判「整树倒下」⇒ **停住** ⇒ 拉 claude（强制 timer + 注入 prompt
        「不要质疑模型能力，从工程学上解决」）。判定与拉起共用 ``common.claude``；
        ★ D2：生产装配由 :meth:`_ensure_helpers` 默认注入真 :class:`ClaudeLauncher`（真拉 claude）；
        离线电池 / 单测须注入 DryLauncher / 假 claude 桩（绝不真拉）。
        """
        signals = TreeDownSignals(env_exhausted=True, root_blocked=True,
                                  detail=str(res.notes)[:200])
        rs = (self.rescue if self.rescue is not None
              else StageRescue(ctx.staging_dir, launcher=ClaudeLauncher()))
        outcome = rs.on_tree_down(spec, res, signals=signals, cwd=str(ctx.staging_dir))
        ledger.append(EV_RESCUE, n=spec.n, why=outcome.why, stopped=outcome.stopped,
                      launched=outcome.launched, timed_out=outcome.timed_out,
                      inject_ok=outcome.inject_ok, checks=outcome.checks)
        print(f"    [救火] 环节 N={spec.n} 判「整树倒下」⇒ 停住 ⇒ 拉 claude"
              f"（常开、主链内）｜stopped={outcome.stopped} launched={outcome.launched} "
              f"timed_out={outcome.timed_out} checks={outcome.checks} "
              f"inject_ok={outcome.inject_ok}")

    # ---------------------------------------------------------------- 冻结/交付
    def _finalize(self, ctx: StageContext, ledger: Ledger) -> int:
        print("  ✔ 全主推进域 verified → 冻结")
        ledger.append(EV_FREEZE, frozen_at=now_iso())
        ledger.write_view()
        if self.journal is not None:
            self.journal.append("RunFrozen", partial=False)
        rc = self._run_delivery(ctx, ledger)
        if rc == RC_OK:
            # ★ 非静默：入口 SOP 若被逐单跳过 ⇒ 在 FINAL.md 写明「SOP 未走」。
            self._annotate_entry_sop(ctx, ledger)
            if self.decl.delivery:
                final = ctx.staging_dir / "FINAL.md"
                print(f"  ✔ 冻结 + 交付完成；FINAL.md = {final}"
                      f"（{'在' if final.exists() else '缺'}）")
            else:
                print("  ✔ 冻结 + 交付完成（本 decl 未声明交付层）")
        return rc

    def _run_delivery(self, ctx: StageContext, ledger: Ledger) -> int:
        """尾段：交付层（8/9/10）串行起 + ⑧⑩ 接 leo-profile 终审 + 仲裁定向回环。

        交付层不进主推进循环，由编排器尾段串行起（§2.3 / §2.6）。
        ★ ⑧（通篇审核）与 ⑩（忠实性审核）是 leo-profile 的判点（§2.14）；
          交付层审核产出的 ``must_fix[]`` 与 leo-profile 的 ``must_fix`` 一并交
        :meth:`orch.arb.Arb.resolve` 裁决，得「定向回环点」并落 ``arbitration.jsonl``
          —— 回环由后续 ``rerun --from <target>`` 执行（**非全量重跑**，§2.12）。
        """
        if not self.decl.delivery:
            return RC_OK
        print(f"  尾段：串行起交付层 {self.decl.delivery}"
              f"（⑧/⑩ 接 leo-profile 终审；§2.14）")
        conflicts: List[Any] = []
        for n in self.decl.delivery:
            spec = self.decl.get(n)
            if self.budget is not None and not self.budget.can_dispatch("convergence", 1):
                self.budget_exhausted = True
                if self.journal is not None:
                    self.journal.append("Diagnostic", event="budget_exhausted",
                                        step=n, kind="convergence")
                print(f"  ⏸ 收束预算触顶：交付层 N={n} 未启动（如实报未走完）")
                return RC_WALL
            # ★ D1：铁律「已 verified 的决不重跑、决不覆盖产物」对交付层同样成立。
            #   交付层失败后 rerun 时，前面已 verified 的交付环节必须跳过（否则会覆盖其产物）。
            if ledger.status(n) == ST_VERIFIED:
                print(f"  ⏭ 交付 N={n}｜{spec.name} 已 verified → 跳过（产物保留、不覆盖）")
                continue
            print(f"  ▶ 交付 N={n}｜{spec.name}（产物 {spec.artifact}，收口闸 {spec.gate}）")
            res = self._execute_stage(
                spec, ctx, ledger,
                submit_ev=EV_DELIVERY_SUBMIT,
                verify_ev=EV_DELIVERY_VERIFIED,
                max_rework=(0 if spec.n in DELIVER_REVIEW_STAGES else None))
            if not res.ok:
                # ★ 审核环节判「需修改」不是没产出：产物里有 must_fix[]，那是**冲突**。
                #   把它交给 orch.arb 选定向回环点（§2.11），而不是当环节失败直接停。
                if spec.n in DELIVER_REVIEW_STAGES:
                    conflicts.extend(self._conflicts_from_artifact(spec, res))
                    if conflicts:
                        return self._arbitrate(conflicts, ctx, ledger)
                return self._map_failure(spec, res, ctx, ledger)
            # ★ leo-profile 终审（交付层 ⑧⑩ 的判者）
            if spec.n in DELIVER_REVIEW_STAGES:
                lv = self._leo_review(spec, res, ctx)
                conflicts.extend(list(lv.must_fix or []))
                # ★ 审核产物自身的 must_fix（⑧/⑩ 的定向回环指令）
                conflicts.extend(self._conflicts_from_artifact(spec, res))
        # ★ 仲裁：有冲突 ⇒ 裁决链 + 定向回环（§2.11）
        if conflicts:
            return self._arbitrate(conflicts, ctx, ledger)
        return RC_OK

    # ---------------------------------------------------- 交付层：leo / arb
    def _leo_review(self, spec: StageSpec, res: StageResult, ctx: StageContext) -> Any:
        """⑧/⑩ 交 leo-profile 终审（缺省 DryLeoRunner —— 绝不真起外部 agent）。"""
        leo = self.leo if self.leo is not None else Leo(ctx.staging_dir)
        lv = leo.final_review(spec.n, artifact_path=res.artifact)
        print(f"    ▶ leo-profile 终审 环节 n={spec.n} → verdict={lv.verdict}"
              f"（runner={type(leo.runner).__name__}，dry={lv.dry}）")
        return lv

    @staticmethod
    def _conflicts_from_artifact(spec: StageSpec, res: StageResult) -> List[Any]:
        """读审核产物 JSON 的 ``must_fix[]`` → conflict 列表（source=本环节号）。"""
        if not res.artifact:
            return []
        p = Path(res.artifact)
        if not p.exists():
            return []
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        return Arb.conflicts_from_review(obj, source_stage=spec.n)

    def _arbitrate(self, conflicts: List[Any], ctx: StageContext,
                   ledger: Ledger) -> int:
        """裁决冲突 → 记 ``EV_REDO`` → 返回「需人」（回环由 rerun 执行，非全量重跑）。"""
        arb = self.arb if self.arb is not None else Arb(ctx.staging_dir)
        dec = arb.resolve(conflicts)
        ledger.append(EV_REDO, n=dec.target, why=dec.reason, chain=dec.chain)
        print(f"  ⚖ 仲裁（冲突裁决链 + 定向回环）：{dec.reason}")
        for a in dec.actions:
            print(f"      - [{a['role']}] {a['id']} → 环节 {a['target']}  （{a['title']}）")
        print(f"  ⇒ 定向回环到 n={dec.target}"
              f"（用 rerun --from {dec.target} 执行，非全量重跑；§2.12）")
        return RC_NEED_HUMAN
