"""kernel.gates —— 五道硬闸 + violations 记账。

照 76 §2.3 实现，**五道闸逐条落地**：

| # | 闸 | 谁定 | 性质 | 约束 |
|---|---|---|---|---|
| ① | ``may_spawn`` | role | 硬（形状） | 谁能拉子 ⇒ 只有 根/规划/决策 |
| ② | ``max_children_per_round`` | role | 硬（数量） | 每轮最多拉几个 ⇒ 3（总量靠多轮累积） |
| ③ | ``min_ctx_tokens`` + ``min_out_chars`` | role | 硬（形状） | 任务不能太短 ⇒ 切不碎 |
| ④ | ``nodes_max`` | 驱动器 | 硬（总量） | 总数上限 ⇒ 80（越顶硬截 + 记日志，不静默） |
| ⑤ | ``max_rounds`` | role | 硬（循环） | 一个父最多被调几轮 ⇒ 根 8 / 其他 6 |

违规一律落到 :class:`Violations`（可挂 :class:`kernel.store.Store` 写 ``violations.jsonl``）。
**软约束（每层 ≤9 / 深度 3）不在此模块**——那是 §5.6 的扩容审查（D10），只给建议、不截断。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

__all__ = [
    "Violation",
    "Violations",
    "NODES_MAX_DEFAULT",
    "MAX_CHILDREN_PER_ROUND_DEFAULT",
    "gate_may_spawn",
    "gate_children_per_round",
    "gate_min_shape",
    "gate_nodes_max",
    "gate_max_rounds",
    "HARD_GATES",
    "clamp_nodes",
]

# 硬顶默认（76 §2.3 / §6.4）
NODES_MAX_DEFAULT = 80
MAX_CHILDREN_PER_ROUND_DEFAULT = 3


@dataclass(frozen=True)
class Violation:
    """一条硬闸违规。"""

    gate: str
    detail: str

    def to_dict(self) -> Dict[str, Any]:
        return {"gate": self.gate, "detail": self.detail}


# ── 五道闸（每道返回 Violation 或 None）─────────────────────────────────
def gate_may_spawn(may_spawn: bool, returns_children: bool) -> Optional[Violation]:
    """① 形状闸：只有 may_spawn=true 的 role 能返回 children。

    越权 ⇒ 返回违规（调用方据此**丢弃**并记一笔，76 §3.3 收紧二）。
    """
    if returns_children and not may_spawn:
        return Violation("may_spawn", "越权：may_spawn=false 却想拉子 ⇒ 丢弃 children")
    return None


def gate_children_per_round(
    n_children: int, limit: int = MAX_CHILDREN_PER_ROUND_DEFAULT
) -> Optional[Violation]:
    """② 数量闸：本轮 children 数不得超过 ``max_children_per_round``（轮内硬截）。"""
    if n_children < 0:
        return Violation("children_per_round", "children 数为负：%d" % n_children)
    if n_children > limit:
        return Violation(
            "children_per_round",
            "越硬顶：本轮 %d 个 > max_children_per_round=%d ⇒ 轮内硬截" % (n_children, limit),
        )
    return None


def gate_min_shape(
    ctx_tokens: Optional[int],
    out_chars: Optional[int],
    min_ctx_tokens: Optional[int],
    min_out_chars: Optional[int],
) -> Optional[Violation]:
    """③ 形状闸：任务不能太短（下界由 role 定死，切不碎）。

    ``min_ctx_tokens``/``min_out_chars`` 为 None 表示该 role 不设此下限（"—"）。
    """
    if min_ctx_tokens is not None and ctx_tokens is not None and ctx_tokens < min_ctx_tokens:
        return Violation(
            "min_shape",
            "否：ctx %d < min_ctx_tokens=%d ⇒ 这个节点不该存在" % (ctx_tokens, min_ctx_tokens),
        )
    if min_out_chars is not None and out_chars is not None and out_chars < min_out_chars:
        return Violation(
            "min_shape",
            "否：产出 %d 字 < min_out_chars=%d ⇒ 太碎，不接受为一个节点" % (out_chars, min_out_chars),
        )
    return None


def gate_nodes_max(
    current: int, adding: int, limit: int = NODES_MAX_DEFAULT
) -> Optional[Violation]:
    """④ 总量闸：总节点数不得超过 ``nodes_max``（越顶硬截 + 记日志，不静默）。

    与 ③ 互补：④ 卡"总量别超"，③ 卡"单个别太小"。
    """
    allowed = max(0, limit - current)
    if adding > allowed:
        dropped = adding - allowed
        return Violation(
            "nodes_max",
            "越硬顶：加 %d 会超 nodes_max=%d（当前 %d）⇒ 硬截，丢弃 %d 个（记日志）"
            % (adding, limit, current, dropped),
        )
    return None


def gate_max_rounds(round_: int, max_rounds: int) -> Optional[Violation]:
    """⑤ 循环闸：一个父最多被调 ``max_rounds`` 轮（到数强制收束，不静默）。"""
    if round_ < 0:
        return Violation("max_rounds", "round 为负：%d" % round_)
    if max_rounds >= 1 and round_ > max_rounds:
        return Violation(
            "max_rounds",
            "否：round %d > max_rounds=%d ⇒ 驱动器强制以收束结束（打日志）" % (round_, max_rounds),
        )
    return None


# 闸名 → 函数（顺序即文档顺序）
HARD_GATES: Dict[str, Callable[..., Optional[Violation]]] = {
    "may_spawn": gate_may_spawn,
    "children_per_round": gate_children_per_round,
    "min_shape": gate_min_shape,
    "nodes_max": gate_nodes_max,
    "max_rounds": gate_max_rounds,
}


def clamp_nodes(current: int, adding: int, limit: int = NODES_MAX_DEFAULT) -> Tuple[int, int]:
    """按 nodes_max 夹逼：返回 ``(allowed, dropped)``。"""
    allowed = max(0, limit - current)
    dropped = max(0, adding - allowed)
    return allowed, dropped


class Violations:
    """违规记账器（内存 + 可选落 ``violations.jsonl``）。"""

    def __init__(self, store: Any = None) -> None:
        self.store = store
        self._mem: List[Violation] = []

    def record(self, v: Violation) -> Violation:
        """记一条违规。"""
        self._mem.append(v)
        if self.store is not None:
            self.store.append_jsonl("violations.jsonl", v.to_dict())
        return v

    def record_all(self, vs: List[Violation]) -> int:
        """批量记账，返回条数。"""
        for v in vs:
            self.record(v)
        return len(vs)

    def all(self) -> List[Violation]:
        """内存里的全部违规。"""
        return list(self._mem)

    def read(self) -> List[Dict[str, Any]]:
        """读回记账（有 store 读盘，否则读内存）。"""
        if self.store is not None:
            return self.store.read_jsonl("violations.jsonl")
        return [v.to_dict() for v in self._mem]

    def clear(self) -> None:
        """清空内存（不影响已落盘）。"""
        self._mem.clear()
