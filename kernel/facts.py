"""kernel.facts —— 事实账本（版本化、可追溯、与假设分离）。

依据 docs/design-system-v1-final.md §5 / §5.1：

* 事实条目最小为 id / 版本 / 来源及内容 digest / 状态；
* 子节点提出新事实或 challenge，父节点在自己的权限域内裁决；子节点不得直接改全局事实；
* 变更增加 epoch；历史可追溯；
* 暴露集记录「动作输入实际暴露的事实版本」，merge / 封存前检查变更交集。

本模块只读写事实事件（只增），不做语义判断。
"""

from __future__ import annotations

import hashlib
from typing import Any, Dict, List, Optional

__all__ = ["FactLedger", "digest_of"]

FACTS_JSONL = "facts.jsonl"


def digest_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class FactLedger:
    """``facts.jsonl`` 的读门面 + 只增写。"""

    def __init__(self, store: Any) -> None:
        self.store = store

    # ── 写（只增）────────────────────────────────────────────────────────
    def add(self, fact_id: str, content: str, *, source: str = "",
            status: str = "fact", by: str = "") -> Dict[str, Any]:
        """新增/修订一条事实；版本自动递增，历史不覆盖。"""
        if not fact_id or not str(fact_id).strip():
            raise ValueError("fact_id 必须是非空字符串")
        prev = self.current().get(str(fact_id))
        version = int(prev["version"]) + 1 if prev else 1
        rec = {"id": str(fact_id), "version": version,
               "digest": digest_of(content), "source": str(source),
               "content": str(content), "status": str(status), "by": str(by),
               "epoch": self.epoch() + 1}
        self.store.append_jsonl(FACTS_JSONL, rec)
        return rec

    # ── 读 ───────────────────────────────────────────────────────────────
    def events(self) -> List[Dict[str, Any]]:
        return self.store.read_jsonl(FACTS_JSONL)

    def current(self) -> Dict[str, Dict[str, Any]]:
        """当前有效事实（同 id 取最后一次）。"""
        out: Dict[str, Dict[str, Any]] = {}
        for rec in self.events():
            fid = str(rec.get("id") or "")
            if fid:
                out[fid] = rec
        return out

    def epoch(self) -> int:
        """当前 epoch = 已发生的事实变更条数（单调）。"""
        return len(self.events())

    def changed_since(self, epoch: int) -> List[Dict[str, Any]]:
        """epoch 之后发生的变更（只看变更事件，不推断语义）。"""
        return [r for r in self.events() if int(r.get("epoch") or 0) > int(epoch)]

    def render(self, limit: int = 40) -> str:
        """把当前事实渲染成 prompt 段（版本与来源必须可见）。"""
        cur = self.current()
        if not cur:
            return ""
        lines = []
        for fid in sorted(cur)[:limit]:
            r = cur[fid]
            content = str(r.get("content") or "").replace("\n", " ")
            lines.append("- [%s v%s · %s] %s" % (
                fid, r.get("version"), r.get("source") or "-", content[:400]))
        return "\n".join(lines)

    def expose(self, node_id: str, act: str, epoch: int,
               facts: Optional[Dict[str, Dict[str, Any]]] = None) -> Dict[str, Any]:
        """记录一次动作的实际暴露集（版本快照）。"""
        cur = facts if facts is not None else self.current()
        rec = {"node": str(node_id), "act": str(act), "epoch": int(epoch),
               "facts": {k: int(v.get("version") or 1) for k, v in cur.items()}}
        self.store.append_jsonl("exposures.jsonl", rec)
        return rec

    def last_exposure(self, node_id: str) -> Optional[Dict[str, Any]]:
        hit = None
        for rec in self.store.read_jsonl("exposures.jsonl"):
            if str(rec.get("node")) == str(node_id):
                hit = rec
        return hit
