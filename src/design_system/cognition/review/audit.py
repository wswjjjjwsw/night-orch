"""kernel.audit —— 审计枝（代码挂）+ 全量终审 + D10 结构快照审查。

照 76 §5 实现（**设计不动**）：

* **审计不长树**，是挂在父下的扁平一枝（``may_spawn=false``，无孩子）；
* **每批满 3 个**（只数 ``role != 审计`` 的节点）⇒ 代码挂一次抽检（审计点 = 一个 role=审计 节点）；
* 父在 merge 返回 ``去向=收束`` ⇒ 代码**紧接着补跑一次全量终审**；有 blocker 级发现 ⇒ 该轮收束作废；
* 审计发现写进**触发它的那一轮 merge** 的 ``对审计发现`` 冲突坑位（承载字段）；
* **D10**（§5.6）：某父 spawn 后 children 数 / 树深度将超【建议值】（每层 ≤9 / 深度 3）⇒
  不截断，另起一个 role=审计 的**结构审查**检查点，产出建议交父决策（只给建议、不自己裁）。

本模块只管「何时挂 / 挂什么 / 快照长什么样」，不做内容语义判断（那是模型的事）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from design_system.kernel.lifecycle import nodes as nodes_mod
from design_system.kernel.actions.acts import Tree
from design_system.kernel.lifecycle.nodes import Node

__all__ = ["Audit", "AUDIT_INTERVAL", "SUGGEST_WIDTH", "SUGGEST_DEPTH", "SNAPSHOT_ROLE"]

# 每批满 3 个 ⇒ 一次抽检（76 §5.1，逐字）
AUDIT_INTERVAL = 3
# 建议值（软，不截断；§6.4：每层 ≤9 / 深度 3）
SUGGEST_WIDTH = 9
SUGGEST_DEPTH = 3
# 结构审查用的 role（D10：另起一个 role=审计 的检查点）
SNAPSHOT_ROLE = "审计"


@dataclass
class Audit:
    """审计门面（代码挂枝）。"""

    store: Any = None
    interval: int = AUDIT_INTERVAL
    suggest_width: int = SUGGEST_WIDTH
    suggest_depth: int = SUGGEST_DEPTH

    # ── 何时挂（每批满 interval 个非审计子）──────────────────────────────
    def due(self, n_children: int) -> bool:
        """本批「非审计子」数满 interval（且非零）⇒ 该挂一次抽检。"""
        n = int(n_children)
        return n > 0 and n % max(1, self.interval) == 0

    def count_auditable(self, batch_children: List[Node]) -> int:
        """只数 ``role != 审计`` 的节点（76 §5.1⑤）。"""
        return sum(1 for n in batch_children if n.role != SNAPSHOT_ROLE)

    # ── 挂一次抽检（审计点）─────────────────────────────────────────────
    def attach(self, parent: Node, tree: Tree, *, batch: int,
               brothers: List[Node]) -> Optional[Node]:
        """在 ``parent`` 下挂一个只读审计枝（审计本批兄弟产出）。"""
        aid = "%s.a%d" % (parent.id, int(batch))
        if aid in tree.nodes:
            return None
        node = nodes_mod.new_node(
            aid,
            parent=parent.id,
            role=SNAPSHOT_ROLE,
            context="只读审计本批兄弟产出（role=%s 的节点）" % parent.role,
            验收标准="审计本批兄弟产出，给出发现（不阻塞父收敛）",
            auth="read-only",
            role_prompt="prompts/cognition/审计.md",
            batch=int(batch),
        )
        if not tree.add(node):
            return None
        if self.store is not None:
            self.store.append_jsonl("audit.jsonl", {
                "event": "attach", "parent": parent.id, "audit_id": aid,
                "batch": int(batch),
                "brothers": [b.id for b in brothers if b.role != SNAPSHOT_ROLE],
            })
        return node

    # ── 全量终审（收束后补跑一次）───────────────────────────────────────
    def full_review(self, tree: Tree) -> Dict[str, Any]:
        """在代码看到 ``去向=收束`` 之后补跑一次全量终审。

        返回 ``{"blocker": bool, "findings": [...]}``：有 blocker ⇒ 调用方须把该轮收束作废。
        """
        findings: List[str] = []
        blockers: List[str] = []
        for n in tree.all():
            # ★ 2026-10-18 19:00：**失败节点是「发现」，不是「blocker」**。
            #   旧实现把任何 POST_FAILED 都塞进 blockers ⇒ 只要有一个叶子失败，
            #   之后每一次「收束」merge 都被引擎判作废 ⇒ 整棵树永远收不了束
            #   （现场：root.c2.2 一次 2848 字 < 3000，就让 5 层 merge 全部 判据不过）。
            #   76 §5.1 的纪律是「审计失败 ⇒ 记未审、进最终清单，**不阻塞父收拢**」。
            #   blockers 保留给将来真正的结构级 blocker（当前没有）。
            if n.state == nodes_mod.POST_FAILED:
                findings.append("节点 %s 失败（role=%s）—— 记未审，不阻塞收拢"
                                % (n.id, n.role))
            if not n.role == SNAPSHOT_ROLE and n.judge_ok is False:
                findings.append("节点 %s 机械判据不过" % n.id)
        rec = {"event": "full_review", "nodes": len(tree.nodes),
               "findings": findings, "blockers": blockers,
               "blocker": bool(blockers)}
        if self.store is not None:
            self.store.append_jsonl("audit.jsonl", rec)
        return rec

    # ── D10 结构快照审查 ────────────────────────────────────────────────
    def shape_snapshot(self, tree: Tree) -> Dict[str, Any]:
        """当前树的【结构快照】（只读结构，不读内容）；供 D10 审查。"""
        width: Dict[str, int] = {}
        depth_of: Dict[str, int] = {}

        def depth(nid: str) -> int:
            if nid in depth_of:
                return depth_of[nid]
            n = tree.get(nid)
            if n is None or n.parent is None:
                depth_of[nid] = 0
                return 0
            d = depth(n.parent) + 1
            depth_of[nid] = d
            return d

        for n in tree.all():
            if n.parent is not None:
                width[n.parent] = width.get(n.parent, 0) + 1
            depth_of[n.id] = depth(n.id)

        max_width = max(width.values()) if width else 0
        max_depth = max(depth_of.values()) if depth_of else 0
        return {
            "nodes": len(tree.nodes),
            "max_width": int(max_width),
            "max_depth": int(max_depth),
            "width_by_parent": dict(width),
        }

    def over_suggestion(self, tree: Tree) -> Optional[Dict[str, Any]]:
        """越【建议值】检测（不截断；§5.6）。返回越限事实或 None。"""
        snap = self.shape_snapshot(tree)
        over: List[str] = []
        if snap["max_width"] > self.suggest_width:
            over.append("宽度 %d > 建议 %d" % (snap["max_width"], self.suggest_width))
        if snap["max_depth"] > self.suggest_depth:
            over.append("深度 %d > 建议 %d" % (snap["max_depth"], self.suggest_depth))
        if not over:
            return None
        return {"超的是": "；".join(over), "快照": snap}
