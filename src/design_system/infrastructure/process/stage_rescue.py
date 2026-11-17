"""orch.rescue —— ★ 环节级救火（常开、主链内、无开关）—— §2.10 / S2 / L2。

判「整树倒下」⇒ **立即停住**（不再空转重试）⇒ **直接拉 claude**（强制 timer + 注入
prompt「不要质疑模型能力，从工程学上解决」）⇒ 介入产出回主链继续。

* 「整树倒下」判定 + claude 拉起 + timer 的**共用封装**在 :mod:`common.claude`（§2.10 明列）；
* 本模块是**环节级**那一份（树级在 :mod:`kernel.rescue`），两层共用同一 common 封装；
* 落盘 ``staging/<req>/rescue.jsonl``：何时停住 / 拉了谁 / timer 心跳。

★ 安全（★ D2 修正）：
  launcher **可注入**。分两层：

  * **直接构造** :class:`StageRescue` 时缺省 :class:`~common.claude.DryLauncher`（只记录、
    不起任何进程）—— 这是「安全默认」，也是单测直接构造时的行为；
  * **生产装配**（``orch.orchestrator._ensure_helpers``）**默认注入真**
    :class:`~common.claude.ClaudeLauncher`（读 ``ORCH_CLAUDE_CMD``，缺省 ``claude``）
    —— 这才是 Leo 要的「判「整树倒下」⇒ 真拉 claude」；
  * 离线电池 / 单测一律用**假 claude 桩 / DryLauncher**，
    **绝不真拉 claude、不耗用户额度**。

类图（§2.15）：``RescueO.on_tree_down(spec, err)`` —— 环节级救火常开、主链、无开关。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

from design_system.infrastructure.execution.claude import (
    INJECT_PROMPT, ClaudeLaunchError, ClaudeResult, DryLauncher,
    TreeDownSignals, whole_tree_down)
from design_system.contracts.timeutil import now_iso

__all__ = ["StageRescueOutcome", "StageRescue"]


@dataclass
class StageRescueOutcome:
    """一次环节级救火的结论（可被打桩验证时序）。"""
    down: bool
    why: str
    stopped: bool
    launched: bool
    timed_out: bool
    inject_ok: bool
    checks: int
    result: Optional[ClaudeResult] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "down": self.down, "why": self.why, "stopped": self.stopped,
            "launched": self.launched, "timed_out": self.timed_out,
            "inject_ok": self.inject_ok, "checks": self.checks,
        }


class StageRescue:
    """环节级救火（常开、主链内、无开关）。

    Args:
        staging_dir: 落账目录（``staging/<req>/``）；None 则不落盘（纯判定）。
        launcher: 拉起器；**直接构造时**缺省 **DryLauncher**（绝不真拉 claude）。
            生产装配由 ``orch.orchestrator`` 注入真 :class:`~common.claude.ClaudeLauncher`。
        inject: 注入 prompt（默认逐字照 §2.10）。
        log_name: 落账文件名（默认 ``rescue.jsonl``）。
    """

    def __init__(self, staging_dir: Any = None, launcher: Any = None, *,
                 inject: str = INJECT_PROMPT,
                 log_name: str = "rescue.jsonl") -> None:
        self.staging_dir = None if staging_dir is None else Path(staging_dir)
        self.inject = inject
        self.log_name = log_name
        # ★ D2：launcher 可注入。直接构造缺省 Dry（安全）；生产由 orchestrator 注入真 launcher。
        self.launcher = launcher if launcher is not None else DryLauncher()

    # ── 共用判定（委托 common.claude）────────────────────────────────────
    def judge(self, signals: Any) -> Dict[str, Any]:
        return whole_tree_down(signals)

    def describe(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "module": type(self).__name__, "inject_prompt": self.inject,
            "staging_dir": None if self.staging_dir is None else str(self.staging_dir)}
        try:
            d["launcher"] = self.launcher.describe()
        except Exception:  # noqa: BLE001
            d["launcher"] = {"cmd": None}
        return d

    # ── 主入口：停住 → timer 起 → 注入 prompt →（超时 killpg）───────────
    def on_tree_down(self, spec: Any, err: Any, signals: Any = None, *,
                     cwd: Any = None, extra_args: Any = None) -> StageRescueOutcome:
        """判「整树倒下」并执行救火时序（环节级）。

        Args:
            spec: 出事的环节（StageSpec；只取 ``n`` / ``name`` 记账）。
            err: 触发的错误（StageResult / 字符串）。
            signals: :class:`TreeDownSignals`；缺省按 err 造一个。
        """
        if signals is None:
            signals = TreeDownSignals(detail=str(err))
        verdict = self.judge(signals)
        stage_n = getattr(spec, "n", None)
        stage_name = getattr(spec, "name", "")
        if not verdict["down"]:
            return StageRescueOutcome(down=False, why=verdict["why"], stopped=False,
                                      launched=False, timed_out=False,
                                      inject_ok=False, checks=0)

        # ① 立即停住（不再空转重试）
        self._log({"event": "stop", "stage": stage_n, "name": stage_name,
                   "why": verdict["why"], "err": str(err)[:200],
                   "signals": _sig_dict(signals)})

        # ② 拉 claude（强制 timer + 注入 prompt + 故障现场）
        #   ★ 2026-10-18：只注入「不要质疑模型能力，从工程学上解决」这一句，claude 拿不到
        #     哪一步坏了、工作区在哪、该读哪几个账本 —— 只能从头猜。这里把机械现场一并给它：
        #     环节、判定、错误、工作区、先读哪三个文件。注入短语**逐字保留在首行**。
        workdir = str(cwd) if cwd is not None else (
            str(self.staging_dir) if self.staging_dir is not None else "")
        prompt = (
            "%s\n\n"
            "【故障现场】（驱动器写入，不是模型推测）\n"
            "- 环节：n=%s（%s）\n"
            "- 判定：%s\n"
            "- 错误：%s\n"
            "- 工作区：%s\n\n"
            "【你要做什么】\n"
            "1) 先读工作区里的 ledger.jsonl / pi-log.jsonl / rescue.jsonl，"
            "定位「哪一步、哪个输入、哪个回执」出的错；\n"
            "2) 从工程上修（prompt / 工具面 / 配置 / 代码），不要从模型能力上找原因；\n"
            "3) 修完给出结论：改了什么、怎么验证、还要不要人做。\n"
        ) % (self.inject, stage_n, stage_name, verdict["why"], str(err)[:800], workdir)
        try:
            result = self.launcher.launch(prompt, extra_args=extra_args, cwd=cwd)
        except ClaudeLaunchError as exc:
            self._log({"event": "launch_failed", "stage": stage_n, "error": str(exc)})
            return StageRescueOutcome(down=True, why=verdict["why"], stopped=True,
                                      launched=False, timed_out=False,
                                      inject_ok=False, checks=0)

        # ③ dry / 未真起进程 ⇒ 不记 launched（账本必须诚实：没拉就是没拉）
        if not getattr(result, "started", False):
            self._log({"event": "launch_skipped", "stage": stage_n,
                       "why": verdict["why"], "launcher": type(self.launcher).__name__})
            return StageRescueOutcome(
                down=True, why=verdict["why"], stopped=True, launched=False,
                timed_out=False, inject_ok=(self.inject in result.injected_prompt),
                checks=0, result=result)

        # ③ timer 心跳落盘（每 interval 一次；§2.10）
        self._log({"event": "launched", "stage": stage_n, "why": verdict["why"],
                   "pid": result.pid, "cmd": list(result.cmd)})
        for i in range(int(result.checks)):
            self._log({"event": "timer", "stage": stage_n, "beat": i + 1,
                       "interval_s": getattr(self.launcher, "interval_s", None)})
        if result.timed_out:
            self._log({"event": "timeout_killpg", "stage": stage_n, "pid": result.pid})
        else:
            self._log({"event": "claude_done", "stage": stage_n, "pid": result.pid,
                       "exit_code": result.exit_code})

        return StageRescueOutcome(
            down=True, why=verdict["why"], stopped=True, launched=result.started,
            timed_out=result.timed_out,
            inject_ok=(self.inject in result.injected_prompt),
            checks=int(result.checks), result=result)

    # ── 内部 ─────────────────────────────────────────────────────────────
    def _log(self, rec: Dict[str, Any]) -> None:
        if self.staging_dir is None:
            return
        try:
            self.staging_dir.mkdir(parents=True, exist_ok=True)
            row: Dict[str, Any] = {"at": now_iso()}
            row.update(rec)
            with (self.staging_dir / self.log_name).open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
                fh.flush()
        except Exception:  # noqa: BLE001 — 落账失败不拖垮主链
            pass

    def read_log(self) -> list:
        """读回救火账（自证用）。"""
        if self.staging_dir is None:
            return []
        p = self.staging_dir / self.log_name
        if not p.exists():
            return []
        out = []
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out


def _sig_dict(signals: Any) -> Dict[str, Any]:
    if isinstance(signals, TreeDownSignals):
        return signals.as_dict()
    if isinstance(signals, dict):
        return dict(signals)
    return {"detail": str(signals)}
