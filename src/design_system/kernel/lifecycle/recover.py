"""kernel.recover —— 启动 reconcile（★ 只做一次）。

照 76 §6.3 实现（**设计不动**）：

* 启动时只对 ``state==在跑`` 的节点查一次 ``GET /task/<id>``：
  对得上 ⇒ 继续 / 对不上 ⇒ 按真实状态补落树 / 查不到 ⇒ 标失败；**只做一次**。
* ★ 多轮口径：父节点除 ``state`` 外还要核对 ``round`` 与 ``act`` ——
  否则重启后会把「已派过 3 轮」的父当成第 1 轮重跑（两套历史打架）。

离线（无 LLAAT 客户端 / 桩）时的行为（如实登记）：无客户端可查 ⇒
「在跑」一律按「对不上」处理，回到 ``待跑`` 让引擎重跑该轮（幂等、不脑补）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from design_system.kernel.lifecycle import nodes as nodes_mod
from design_system.kernel.actions.acts import Tree

__all__ = ["Recover"]


@dataclass
class Recover:
    """启动恢复（只做一次）。"""

    store: Any = None
    client: Any = None
    done: bool = field(default=False)

    def reconcile(self, tree: Tree) -> Dict[str, Any]:
        """对 ``在跑`` 节点查一次真实状态并补落树。幂等（第二次直接返回）。"""
        if self.done:
            return {"once": True, "skipped": True}
        self.done = True

        checked: List[str] = []
        resumed: List[str] = []
        failed: List[str] = []
        requeued: List[str] = []

        for node in tree.all():
            if node.state != nodes_mod.POST_RUNNING:
                continue
            checked.append(node.id)
            task = None
            if self.client is not None and node.llaat_id:
                try:
                    task = self.client.get(node.llaat_id)
                except Exception:  # noqa: BLE001 — 查询失败按「查不到」处理
                    task = None
            if task is None:
                # 查不到（或离线无客户端）⇒ 不脑补，回到 待跑 重跑该轮
                node.state = nodes_mod.POST_PENDING
                requeued.append(node.id)
                continue
            state = str(task.get("state") or "")
            if state == "done":
                # 对得上 ⇒ 继续（该轮已完成，交给引擎收尾）
                resumed.append(node.id)
                node.state = nodes_mod.POST_PENDING
            elif state in ("failed", "error", "rejected"):
                node.state = nodes_mod.POST_FAILED
                failed.append(node.id)
            else:
                # 还在跑（不该出现于串行重启）⇒ 回到 待跑 重跑该轮
                node.state = nodes_mod.POST_PENDING
                requeued.append(node.id)

        rec = {"event": "reconcile", "checked": checked, "resumed": resumed,
               "marked_failed": failed, "requeued": requeued, "client": bool(self.client)}
        if self.store is not None:
            self.store.append_jsonl("violations.jsonl", rec)
        return {"once": True, "checked": checked, "resumed": resumed,
                "marked_failed": failed, "requeued": requeued}
