"""kernel.nodes —— 节点字段表 + 状态机 + 批次口径（纯数据，零 IO）。

照 76 §3.1 / §3.2 的多轮回路实现，**设计不动**：

* **20 字段表**：74 §4.1 的 16 项 + 本轮新增 4 项（role / overrides / round / act），
  并含多轮批次口径所需的 ``batch``（架构文档 §3.2 K7 登记项）⇒ 20 字段。
* **状态机**：``待跑 → 在跑 → {完成 | 失败 | 等子节点}``；``等子节点 →（本批子全终态）
  → 待跑``（跑 merge 轮）；``merge 再派/切分 ⇒ round += 1 回到 等子节点``；
  ``merge 收束 或 round ≥ max_rounds ⇒ 完成``；``完成 / 失败 = 终态，封闭``。
* **批次口径**（76 §3.2 关键修正）：等的是【本批次】的子全**终结**（不是"完成"，
  也不是"历史上所有子"）。本模块用 ``batch`` 字段（= 该子被派出的轮次）实现。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

__all__ = [
    "NodesError",
    "NODE_FIELDS",
    "POST_PENDING",
    "POST_RUNNING",
    "POST_WAITING",
    "POST_DONE",
    "POST_FAILED",
    "STATES",
    "TERMINALS",
    "LEGAL_TRANSITIONS",
    "Node",
    "is_terminal",
    "can_transition",
    "transition",
    "new_node",
    "batch_children",
    "all_batch_terminal",
    "check_invariants",
]

# ── 五状态（76 §3.2）────────────────────────────────────────────────────
POST_PENDING = "待跑"
POST_RUNNING = "在跑"
POST_WAITING = "等子节点"
POST_DONE = "完成"
POST_FAILED = "失败"

STATES: Tuple[str, ...] = (POST_PENDING, POST_RUNNING, POST_WAITING, POST_DONE, POST_FAILED)
TERMINALS = frozenset({POST_DONE, POST_FAILED})   # assert ①：终态集 = {完成, 失败}

# 合法迁移（76 §3.2）：待跑→在跑→{完成|失败|等子节点}；等子节点→待跑；终态封闭
LEGAL_TRANSITIONS: Dict[str, frozenset] = {
    POST_PENDING: frozenset({POST_RUNNING}),
    POST_RUNNING: frozenset({POST_DONE, POST_FAILED, POST_WAITING}),
    POST_WAITING: frozenset({POST_PENDING}),
    POST_DONE: frozenset(),
    POST_FAILED: frozenset(),
}

# ── 20 字段表（76 §3.1 + batch）────────────────────────────────────────
NODE_FIELDS: Tuple[str, ...] = (
    "id",            # 代码写：节点 id（n-<stage>-…；根 root.c<round>.<n>）
    "parent",        # 代码写：父节点 id（根为 None）
    "state",         # 代码写：五状态之一
    "result",        # 代码写：终态结论/摘要
    "llaat_id",      # 代码写：LLAAT 任务 id
    "context",       # 父写：父写子的落点（要它做哪一段）
    "judge",         # 父写：机械判据 dict（喂 LLAAT）
    "验收标准",       # 父写：人话判据（给父收拢时核语义）
    "merge",         # 父写：拆过时"回来干什么"
    "role",          # 父写：从内置表选（决定全部旋钮默认值）
    "overrides",     # 父写（可选）：只能放宽约束、不能放宽能力
    "round",         # 代码写：本节点已跑几轮（≥ max_rounds ⇒ 强制收束）
    "act",           # 代码写：本轮动作 plan / spawn / merge
    "role_prompt",   # role 表写：方法文件路径（父不写）
    "auth",          # 父写：授权区间（文档=章节 / 代码=行区间）
    "reply",         # 模型写：给父的两行回话 20~200 字
    "未决",           # 模型写：未决清单 []
    "judge_ok",      # LLAAT 写：机械结论
    "judge_why",     # LLAAT 写：机械结论说明
    "batch",         # 代码写：该子被派出的轮次（多轮批次口径，§3.2）
)


class NodesError(Exception):
    """状态机非法迁移 / 字段非法。"""


@dataclass
class Node:
    """一个逻辑树节点（20 字段，键名逐字照 76 §3.1）。

    中文键 ``验收标准`` / ``未决`` 直接作为字段名（Python 标识符允许中文）。
    """

    id: str = ""
    parent: Optional[str] = None
    state: str = POST_PENDING
    result: Any = None
    llaat_id: Optional[str] = None
    context: str = ""
    judge: Dict[str, Any] = field(default_factory=dict)
    验收标准: str = ""
    merge: Any = None
    role: str = ""
    overrides: Optional[Dict[str, Any]] = None
    round: int = 0
    act: Optional[str] = None
    role_prompt: str = ""
    auth: str = ""
    reply: str = ""
    未决: List[Dict[str, Any]] = field(default_factory=list)
    judge_ok: Optional[bool] = None
    judge_why: str = ""
    batch: int = 0

    def to_dict(self) -> Dict[str, Any]:
        """序列化为 20 字段 dict（键名逐字照 76 §3.1）。"""
        return {
            "id": self.id,
            "parent": self.parent,
            "state": self.state,
            "result": self.result,
            "llaat_id": self.llaat_id,
            "context": self.context,
            "judge": dict(self.judge),
            "验收标准": self.验收标准,
            "merge": self.merge,
            "role": self.role,
            "overrides": self.overrides,
            "round": self.round,
            "act": self.act,
            "role_prompt": self.role_prompt,
            "auth": self.auth,
            "reply": self.reply,
            "未决": list(self.未决),
            "judge_ok": self.judge_ok,
            "judge_why": self.judge_why,
            "batch": self.batch,
        }

    @staticmethod
    def from_dict(obj: Dict[str, Any]) -> "Node":
        """从 dict 还原（缺字段取默认）。"""
        if not isinstance(obj, dict):
            raise NodesError("Node.from_dict: 需要映射")
        parent = obj.get("parent")
        llaat_id = obj.get("llaat_id")
        act = obj.get("act")
        n = Node(
            id=str(obj.get("id", "")),
            parent=(None if parent is None else str(parent)),
            state=str(obj.get("state", POST_PENDING)),
            result=obj.get("result"),
            llaat_id=(None if llaat_id is None else str(llaat_id)),
            context=str(obj.get("context", "")),
            judge=dict(obj.get("judge") or {}),
            验收标准=str(obj.get("验收标准", "")),
            merge=obj.get("merge"),
            role=str(obj.get("role", "")),
            overrides=obj.get("overrides"),
            round=int(obj.get("round", 0)),
            act=(None if act is None else str(act)),
            role_prompt=str(obj.get("role_prompt", "")),
            auth=str(obj.get("auth", "")),
            reply=str(obj.get("reply", "")),
            未决=list(obj.get("未决") or []),
            judge_ok=obj.get("judge_ok"),
            judge_why=str(obj.get("judge_why", "")),
            batch=int(obj.get("batch", 0)),
        )
        return n


# ── 状态机 ───────────────────────────────────────────────────────────────
def is_terminal(state: str) -> bool:
    """是否终态（完成 / 失败）。"""
    return state in TERMINALS


def can_transition(frm: str, to: str) -> bool:
    """``frm → to`` 是否合法迁移。未知状态返回 False。"""
    return to in LEGAL_TRANSITIONS.get(frm, frozenset())


def transition(node: Node, to: str) -> Node:
    """执行状态迁移；非法迁移抛 :class:`NodesError`（不静默）。

    合法路径（76 §3.2）：
        待跑 → 在跑 → {完成 | 失败 | 等子节点}；等子节点 → 待跑；
        完成 / 失败 为终态，任何迁出都非法。
    """
    frm = node.state
    if to not in STATES:
        raise NodesError("未知状态：%r（应为 %s）" % (to, list(STATES)))
    if frm not in STATES:
        raise NodesError("节点 %s 当前状态非法：%r" % (node.id, frm))
    if not can_transition(frm, to):
        raise NodesError("非法迁移：%s → %s（节点 %s）" % (frm, to, node.id))
    node.state = to
    return node


# ── 构造 ─────────────────────────────────────────────────────────────────
def new_node(
    node_id: str,
    *,
    parent: Optional[str] = None,
    role: str = "",
    context: str = "",
    judge: Optional[Dict[str, Any]] = None,
    验收标准: str = "",
    auth: str = "",
    role_prompt: str = "",
    batch: int = 0,
    state: str = POST_PENDING,
) -> Node:
    """新建一个节点（父写子时用）。"""
    return Node(
        id=node_id,
        parent=parent,
        state=state,
        role=role,
        context=context,
        judge=dict(judge or {}),
        验收标准=验收标准,
        auth=auth,
        role_prompt=role_prompt,
        batch=batch,
    )


# ── 批次口径（76 §3.2）──────────────────────────────────────────────────
def batch_children(nodes: List[Node], parent_id: str, batch: int) -> List[Node]:
    """取某父在【第 batch 轮】派出的那批子（不是历史上所有子）。"""
    return [n for n in nodes if n.parent == parent_id and n.batch == batch]


def all_batch_terminal(nodes: List[Node], parent_id: str, batch: int) -> bool:
    """该父第 batch 轮的【本批】子是否全部终结。

    注意：等的是"**终结**"，不是"完成"（LLAAT 有三终态，等"完成"会挂死，76 §3.2）。
    """
    batch_nodes = batch_children(nodes, parent_id, batch)
    if not batch_nodes:
        return False
    return all(is_terminal(n.state) for n in batch_nodes)


def check_invariants(node: Node, *, max_rounds: int, has_children_in_wait: bool) -> List[str]:
    """三条不变量（76 §3.2）检查，返回违规说明列表（空 = 通过）。

    ① 终态集 = {完成, 失败}；
    ② 进「等子节点」⇒ 该层写权限冻结（此处以"不应边等子边写"表达）；
    ③ 父未达终态前，``round`` 单调递增且 ≤ max_rounds。
    """
    problems: List[str] = []

    if node.state not in STATES:
        problems.append("① 状态非法：%r" % node.state)

    if node.state == POST_WAITING and not has_children_in_wait:
        problems.append("② 在『等子节点』但不存在待等子（写权限应收紧）")

    if node.round < 0:
        problems.append("③ round 为负：%d" % node.round)
    if max_rounds >= 1 and node.round > max_rounds:
        problems.append("③ round(%d) > max_rounds(%d)" % (node.round, max_rounds))

    return problems
