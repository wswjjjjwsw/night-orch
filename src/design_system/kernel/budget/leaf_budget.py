"""kernel.budget.leaf_budget —— 叶预算（求解/探索/审查）的机械执行（L2）。

上限值由策略层（L3/L5）注入；本模块只做计数与夹逼，不读环境、不做语义判断。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Tuple

__all__ = ["LeafLimits", "LeafBudget"]

ROLE_KIND = {"执行": "solve", "调研": "probe", "审计": "review"}


@dataclass(frozen=True)
class LeafLimits:
    solve: int = 6
    probe: int = 2
    review: int = 1

    def get(self, kind: str) -> int:
        return int(getattr(self, kind, 0))


class LeafBudget:
    def __init__(self, limits: LeafLimits = LeafLimits()) -> None:
        self.limits = limits

    def counts(self, tree: Any) -> Dict[str, int]:
        out = {"solve": 0, "probe": 0, "review": 0}
        for n in tree.all():
            kind = ROLE_KIND.get(getattr(n, "role", ""))
            if kind:
                out[kind] += 1
        return out

    def available(self, tree: Any) -> bool:
        counts = self.counts(tree)
        return any(counts[k] < self.limits.get(k) for k in self.limits.__dict__)

    def enforce(self, tree: Any,
                children: List[Any]) -> Tuple[List[Any], List[Dict[str, Any]]]:
        """按角色夹逼本轮 children；返回 (保留项, 触顶记录)。"""
        counts = self.counts(tree)
        kept: List[Any] = []
        dropped: List[Dict[str, Any]] = []
        for ch in children:
            role = str(ch.get("role") or "执行") if isinstance(ch, dict) else "执行"
            kind = ROLE_KIND.get(role)
            if kind is None:
                kept.append(ch)
                continue
            limit = self.limits.get(kind)
            if counts[kind] >= limit:
                dropped.append({"role": role, "kind": kind,
                                "count": counts[kind], "limit": limit})
                continue
            counts[kind] += 1
            kept.append(ch)
        return kept, dropped
