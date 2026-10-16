"""kernel.acts —— 四种 act 的「产出 → 落树」处理器 + 树容器 ``Tree``。

照 76 §3 / §4 实现（**设计不动**）：

* ``plan``  —— 父首轮：产出「要点」⇒ 落到 ``node.result``（下一轮 spawn 照它写子定义）；
* ``spawn`` —— 父据要点写 N 个**完整子定义** ⇒ 建子节点（状态 待跑，``batch`` = 本轮）；
* ``merge`` —— 父收拢本批子 ⇒ 三选一（再派 / 切分 / 收束），返回「去向」；
* ``leaf``  —— 执行 / 调研 / 审计：产出 ``reply / 未决 / doc / edits``。

落树规则（与 76 §2.3 五道闸协同）：

* 子节点数受 ``max_children_per_round`` 轮内硬截（②），总数受 ``nodes_max`` 硬截（④）；
* 子 role 必须在 role 表里；父给的 ``overrides`` 只能放宽预算（:meth:`Config.apply_overrides` 卡）；
* 违规一律落 :class:`kernel.gates.Violations`（不静默）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from kernel import gates as gates_mod
from kernel import nodes as nodes_mod
from kernel.config import Config, ConfigError
from kernel.nodes import Node

__all__ = ["Tree", "ActsError", "SpawnOutcome", "Acts"]


class ActsError(RuntimeError):
    """落树错误（子定义非法 / 状态迁移非法）。"""


@dataclass
class Tree:
    """逻辑树的容器（纯数据 + 状态迁移门面；不落盘）。"""

    run_id: str = ""
    root_id: str = "root"
    nodes: Dict[str, Node] = field(default_factory=dict)
    order: List[str] = field(default_factory=list)
    beat: int = 0
    nodes_max: int = gates_mod.NODES_MAX_DEFAULT
    stop: bool = False
    stop_reason: str = ""

    # ── 结构 ─────────────────────────────────────────────────────────────
    def add(self, node: Node) -> bool:
        """加一个节点；超 ``nodes_max`` 硬截（返回 False，不静默）。"""
        if len(self.nodes) >= self.nodes_max:
            return False
        if node.id in self.nodes:
            raise ActsError("节点 id 重复：%s" % node.id)
        self.nodes[node.id] = node
        self.order.append(node.id)
        return True

    def get(self, node_id: str) -> Optional[Node]:
        return self.nodes.get(node_id)

    def root(self) -> Optional[Node]:
        return self.nodes.get(self.root_id)

    def all(self) -> List[Node]:
        return [self.nodes[i] for i in self.order if i in self.nodes]

    def children(self, parent_id: str) -> List[Node]:
        return [self.nodes[i] for i in self.order
                if i in self.nodes and self.nodes[i].parent == parent_id]

    def batch_children(self, parent_id: str, batch: int) -> List[Node]:
        return nodes_mod.batch_children(self.children(parent_id), parent_id, batch)

    def node_ids(self) -> List[str]:
        return list(self.order)

    def record_stop(self, reason: str) -> None:
        """记「停住」（救火时序的第一步）。"""
        self.stop = True
        self.stop_reason = str(reason)

    # ── state.json 序列化 ────────────────────────────────────────────────
    def to_state(self) -> Dict[str, Any]:
        return {
            "run_id": self.run_id,
            "root_id": self.root_id,
            "beat": self.beat,
            "nodes_max": self.nodes_max,
            "stop": self.stop,
            "stop_reason": self.stop_reason,
            "order": list(self.order),
            "nodes": {nid: self.nodes[nid].to_dict() for nid in self.order
                      if nid in self.nodes},
        }

    @classmethod
    def from_state(cls, obj: Dict[str, Any]) -> "Tree":
        if not isinstance(obj, dict):
            raise ActsError("Tree.from_state: 需要映射")
        raw_nodes = obj.get("nodes") or {}
        nodes: Dict[str, Node] = {}
        for nid, nd in raw_nodes.items():
            nodes[str(nid)] = Node.from_dict(nd)
        order = [str(i) for i in (obj.get("order") or list(nodes.keys()))]
        t = cls(
            run_id=str(obj.get("run_id") or ""),
            root_id=str(obj.get("root_id") or "root"),
            nodes=nodes,
            order=order,
            beat=int(obj.get("beat") or 0),
            nodes_max=int(obj.get("nodes_max") or gates_mod.NODES_MAX_DEFAULT),
            stop=bool(obj.get("stop")),
            stop_reason=str(obj.get("stop_reason") or ""),
        )
        return t


@dataclass
class SpawnOutcome:
    """一次 spawn 的落树结果。"""
    created: List[str] = field(default_factory=list)
    dropped: int = 0
    clamped: int = 0

    def as_dict(self) -> Dict[str, Any]:
        return {"created": list(self.created), "dropped": self.dropped,
                "clamped": self.clamped}


class Acts:
    """四种 act 的落树处理器。"""

    def __init__(self, config: Config, store: Any = None,
                 violations: Optional[gates_mod.Violations] = None) -> None:
        self.config = config
        self.store = store
        self.violations = violations or gates_mod.Violations(store)

    # ── plan ─────────────────────────────────────────────────────────────
    def plan(self, node: Node, payload: Dict[str, Any]) -> None:
        """plan：把「要点」落到 node.result（下一轮 spawn 照它写子定义）。"""
        node.result = {"要点": list(payload.get("要点") or [])}

    # ── spawn ────────────────────────────────────────────────────────────
    def spawn(self, node: Node, payload: Dict[str, Any], tree: Tree, *, batch: int) -> SpawnOutcome:
        """spawn：据 children[] 建子节点（受 ② 轮内、④ 总量两道硬闸约束）。"""
        children = list(payload.get("children") or [])
        outcome = SpawnOutcome()

        # ② 轮内数量硬截
        limit = int(self.config.get(node.role).knobs.get("max_children_per_round") or 0)
        if limit <= 0:
            limit = gates_mod.MAX_CHILDREN_PER_ROUND_DEFAULT
        v = gates_mod.gate_children_per_round(len(children), limit)
        if v is not None:
            self.violations.record(v)
            outcome.clamped = len(children) - limit
            children = children[:limit]

        # ④ 总量硬截
        allowed, dropped = gates_mod.clamp_nodes(len(tree.nodes), len(children), tree.nodes_max)
        if dropped:
            self.violations.record(gates_mod.gate_nodes_max(
                len(tree.nodes), len(children), tree.nodes_max))
            outcome.dropped = dropped
            children = children[:allowed]

        for i, ch in enumerate(children):
            child = self._build_child(node, ch, batch=batch, idx=i)
            if not tree.add(child):
                # 极端竞态兜底（正常已被 ④ 拦住）
                self.violations.record(gates_mod.gate_nodes_max(
                    len(tree.nodes), 1, tree.nodes_max))
                outcome.dropped += 1
                continue
            outcome.created.append(child.id)
        return outcome

    def _build_child(self, parent: Node, ch: Dict[str, Any], *, batch: int, idx: int) -> Node:
        role = str(ch.get("role") or "")
        if role not in self.config.roles:
            raise ActsError("子定义 role 未声明：%r（父 %s）" % (role, parent.id))
        overrides = ch.get("overrides")
        if overrides is not None:
            # overrides 只能放宽预算（能力不可授予）—— 非法直接抛
            try:
                self.config.apply_overrides(role, overrides)
            except ConfigError as exc:
                raise ActsError("子定义 overrides 非法（父 %s）：%s" % (parent.id, exc)) from exc
        child_id = "%s.c%d.%d" % (parent.id, int(batch), int(idx))
        child = nodes_mod.new_node(
            child_id,
            parent=parent.id,
            role=role,
            context=str(ch.get("context") or ""),
            judge=dict(ch.get("judge") or {}),
            验收标准=str(ch.get("验收标准") or ""),
            auth=str(ch.get("auth") or ""),
            role_prompt=self.config.get(role).role_prompt,
            batch=int(batch),
        )
        child.overrides = overrides
        return child

    # ── merge ────────────────────────────────────────────────────────────
    def merge(self, node: Node, payload: Dict[str, Any]) -> str:
        """merge：存下决策 JSON，返回「去向」（再派 / 切分 / 收束）。"""
        node.result = dict(payload)
        return str(payload.get("去向") or "")

    # ── leaf ─────────────────────────────────────────────────────────────
    def leaf(self, node: Node, payload: Dict[str, Any]) -> None:
        """leaf：存 reply / 未决（doc/edits 由 land 落盘）。"""
        node.reply = str(payload.get("reply") or "")
        pending = payload.get("未决")
        node.未决 = list(pending) if isinstance(pending, list) else []
        node.result = dict(payload)
