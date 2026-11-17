"""orch.budget —— 预算计量（探索/收束分离，预留收束不可被探索侵占）。

依据 docs/design-system-v1-final.md §6.2：

* 探索/求解预算与根节点收束预算分开；计量包含实际模型调用、重试、探针、
  审查、局部修复和必要的对账；
* 可配置调用数作为可执行硬预算；Token 估算不能冒充实测，缺失须显式标记
  ``usage_known=false``；
* 触顶只停止新的探索/求解派发，已预留的收束预算必须保留。

初始值是可覆盖的初始策略，不是永久产品约束（§6.2 末段）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

from design_system.infrastructure.journal.run_journal import Journal, fold_state

__all__ = ["BudgetLimits", "BudgetExhausted", "BudgetAccount",
           "DEFAULT_EXPLORATION_CALLS", "DEFAULT_CONVERGENCE_CALLS"]

# 初始策略（可被请求参数/部署配置覆盖；不是质量最优值）
DEFAULT_EXPLORATION_CALLS = 24
DEFAULT_CONVERGENCE_CALLS = 8


from design_system.contracts.ports import BudgetExhausted  # noqa: E402 — 跨层共享异常


@dataclass(frozen=True)
class BudgetLimits:
    exploration_calls: int = DEFAULT_EXPLORATION_CALLS
    convergence_calls: int = DEFAULT_CONVERGENCE_CALLS

    @classmethod
    def from_params(cls, params: Optional[Dict[str, Any]]) -> "BudgetLimits":
        p = params or {}

        def _int(name: str, default: int) -> int:
            try:
                v = int(p.get(name, default))
            except (TypeError, ValueError):
                return default
            return max(0, v)

        return cls(
            exploration_calls=_int("budget_exploration_calls", DEFAULT_EXPLORATION_CALLS),
            convergence_calls=_int("budget_convergence_calls", DEFAULT_CONVERGENCE_CALLS),
        )


class BudgetAccount:
    """预算账（由 journal 事实重算；写者追加 BudgetCharged）。"""

    def __init__(self, journal: Journal, limits: BudgetLimits) -> None:
        self.journal = journal
        self.limits = limits

    # ── 查询 ─────────────────────────────────────────────────────────────
    def _view(self) -> Dict[str, Dict[str, int]]:
        st = fold_state(self.journal.read())
        b = st.get("budget") or {}
        return {
            "exploration": {"used": int((b.get("exploration") or {}).get("used") or 0),
                            "reserved": int((b.get("exploration") or {}).get("reserved") or 0)},
            "convergence": {"used": int((b.get("convergence") or {}).get("used") or 0),
                            "reserved": int((b.get("convergence") or {}).get("reserved") or 0)},
        }

    def limit(self, kind: str) -> int:
        return (self.limits.exploration_calls if kind == "exploration"
                else self.limits.convergence_calls)

    def remaining(self, kind: str) -> int:
        v = self._view()[kind]
        return max(0, self.limit(kind) - v["used"] - v["reserved"])

    def can_dispatch(self, kind: str, calls: int = 1) -> bool:
        return calls > 0 and self.remaining(kind) >= calls

    def require(self, kind: str, calls: int = 1) -> None:
        if not self.can_dispatch(kind, calls):
            raise BudgetExhausted(
                "%s 预算触顶：used=%d reserved=%d limit=%d（需 %d）"
                % (kind, self._view()[kind]["used"], self._view()[kind]["reserved"],
                   self.limit(kind), calls))

    def view(self) -> Dict[str, Any]:
        v = self._view()
        return {
            "exploration": {"limit": self.limits.exploration_calls,
                            "used": v["exploration"]["used"],
                            "reserved": v["exploration"]["reserved"],
                            "remaining": self.remaining("exploration")},
            "convergence": {"limit": self.limits.convergence_calls,
                            "used": v["convergence"]["used"],
                            "reserved": v["convergence"]["reserved"],
                            "remaining": self.remaining("convergence")},
        }

    # ── 记账 ─────────────────────────────────────────────────────────────
    def charge(self, kind: str, calls: int = 1, *,
               usage_known: bool = False, task_id: str = "",
               tokens: Optional[int] = None) -> None:
        """记录实际消耗；Token 缺失必须显式 unknown（不写 0 冒充）。"""
        if calls < 0:
            raise ValueError("calls 不能为负")
        payload: Dict[str, Any] = {"kind": kind, "calls": int(calls),
                                   "usage_known": bool(usage_known),
                                   "task_id": task_id}
        payload["tokens"] = int(tokens) if (usage_known and tokens is not None) else None
        self.journal.append("BudgetCharged", **payload)
