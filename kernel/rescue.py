"""kernel.rescue —— ★ 树级救火（常开、主链内、无开关）—— 77 §2.10 / S2 / L2。

判「整树倒下」⇒ **立即停住**（不再空转重试）⇒ **直接拉 claude**（强制 timer + 注入
prompt「不要质疑模型能力，从工程学上解决」）⇒ 介入产出回主链继续。

* 判定「整树倒下」与 claude 拉起 + timer 的**共用封装**在 :mod:`common.claude`（§2.10 明列）；
* 本模块是**树级**那一份（环节级在 T05 的 ``orch/rescue.py``，共用同一 common 封装）；
* 落盘 ``staging/<req>/tree-*/rescue.jsonl``：何时停住 / 拉了谁 / timer 心跳。

★ 安全：默认用 **DryLauncher**（只记录、不起任何进程）；除非显式给了假命令桩，
**绝不真拉 claude、不耗用户额度**（离线电池 / 单测一律用假 claude）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

from common.claude import (
    INJECT_PROMPT, ClaudeLauncher, ClaudeResult, ClaudeLaunchError,
    TreeDownSignals, whole_tree_down)
from common.clock import now_iso
from kernel.acts import Tree

__all__ = ["DryLauncher", "RescueOutcome", "TreeRescue"]


class DryLauncher:
    """★ 默认启动器：只记录「要拉 claude」这一事实，**不起任何进程**。

    保证「自动拉人」这段在未被显式打桩时也不会真的拉起 claude、不耗额度。
    """

    def describe(self) -> Dict[str, Any]:
        return {"cmd": [], "dry": True, "interval_s": None, "timeout_s": None,
                "inject_prompt": INJECT_PROMPT}

    def launch(self, prompt: str = INJECT_PROMPT, **kw: Any) -> ClaudeResult:
        return ClaudeResult(started=False, timed_out=False, exit_code=None,
                            output="", injected_prompt=prompt, checks=0,
                            cmd=[], started_at=now_iso(), ended_at=now_iso())


@dataclass
class RescueOutcome:
    """一次树级救火的结论。"""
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


class TreeRescue:
    """树级救火（常开、主链内、无开关）。"""

    def __init__(self, store: Any = None, launcher: Any = None, *,
                 inject: str = INJECT_PROMPT) -> None:
        self.store = store
        self.inject = inject
        # ★ 未显式打桩 ⇒ DryLauncher（绝不真拉 claude）
        self.launcher = launcher if launcher is not None else DryLauncher()

    # ── 共用判定（委托 common.claude）────────────────────────────────────
    def judge(self, signals: Any) -> Dict[str, Any]:
        return whole_tree_down(signals)

    def describe(self) -> Dict[str, Any]:
        d = {"module": type(self).__name__, "inject_prompt": self.inject}
        try:
            d["launcher"] = self.launcher.describe()
        except Exception:  # noqa: BLE001
            d["launcher"] = {"cmd": None}
        return d

    # ── 主入口：停住 → timer 起 → 注入 prompt → （超时 killpg）───────────
    def on_tree_down(self, tree: Tree, err: Any,
                     signals: Optional[Any] = None, *,
                     extra_args: Any = None, cwd: Any = None) -> RescueOutcome:
        """判「整树倒下」并执行救火时序。"""
        if signals is None:
            signals = TreeDownSignals(detail=str(err))
        verdict = self.judge(signals)
        if not verdict["down"]:
            return RescueOutcome(down=False, why=verdict["why"], stopped=False,
                                 launched=False, timed_out=False, inject_ok=False,
                                 checks=0)

        # ① 立即停住（不再空转重试）
        tree.record_stop(verdict["why"])
        self._log({"event": "stop", "why": verdict["why"], "err": str(err)[:200],
                   "signals": _sig_dict(signals)})

        # ② 拉 claude（强制 timer + 注入 prompt）
        try:
            result = self.launcher.launch(self.inject, extra_args=extra_args, cwd=cwd)
        except ClaudeLaunchError as exc:
            self._log({"event": "launch_failed", "error": str(exc)})
            return RescueOutcome(down=True, why=verdict["why"], stopped=True,
                                 launched=False, timed_out=False, inject_ok=False,
                                 checks=0)

        # ③ timer 心跳落盘（每 interval 一次；§2.10）
        self._log({"event": "launched", "why": verdict["why"], "pid": result.pid,
                   "cmd": list(result.cmd)})
        for i in range(int(result.checks)):
            self._log({"event": "timer", "beat": i + 1,
                       "interval_s": _interval_of(self.launcher)})
        if result.timed_out:
            self._log({"event": "timeout_killpg", "pid": result.pid})
        else:
            self._log({"event": "claude_done", "pid": result.pid,
                       "exit_code": result.exit_code})

        return RescueOutcome(
            down=True, why=verdict["why"], stopped=True, launched=result.started,
            timed_out=result.timed_out, inject_ok=(result.injected_prompt == self.inject),
            checks=int(result.checks), result=result)

    # ── 内部 ─────────────────────────────────────────────────────────────
    def _log(self, rec: Dict[str, Any]) -> None:
        if self.store is None:
            return
        try:
            self.store.append_jsonl("rescue.jsonl", rec)
        except Exception:  # noqa: BLE001 — 落账失败不拖垮主链
            pass


def _sig_dict(signals: Any) -> Dict[str, Any]:
    if isinstance(signals, TreeDownSignals):
        return signals.as_dict()
    if isinstance(signals, dict):
        return dict(signals)
    return {"detail": str(signals)}


def _interval_of(launcher: Any) -> Any:
    return getattr(launcher, "interval_s", None)
