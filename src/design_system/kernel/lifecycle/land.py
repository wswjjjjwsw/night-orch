"""kernel.land —— 正文落盘 ``doc/<node_id>.md`` + 交付物收集（D-B 通道）。

照 76 §3.4（D-B 结论）：**模型出内容、驱动器落盘**。

* 每个节点的正文写到 ``<run_dir>/doc/<node_id>.md``（可寻址、幂等、模型无需文件系统权限）；
* 交付物（``out/``）由 :mod:`kernel.report` 依 :mod:`kernel.land` 收齐的正文组装。

本模块只管「把哪段文本写到哪个路径」，不做任何判断。
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Tuple

from design_system.kernel.actions.acts import Tree
from design_system.kernel.lifecycle.nodes import Node

__all__ = ["Land"]


class Land:
    """正文落盘门面（驱动器侧）。"""

    def __init__(self, store: Any) -> None:
        self.store = store

    # ── 单节点正文 ───────────────────────────────────────────────────────
    def node_text(self, node: Node) -> str:
        """决定该节点落盘的正文（leaf 优先用 payload.doc；父用 result/reply）。"""
        res = node.result
        if isinstance(res, dict):
            doc = res.get("doc")
            if isinstance(doc, str) and doc.strip():
                return doc
        if node.reply:
            return node.reply
        if isinstance(res, dict):
            return json.dumps(res, ensure_ascii=False, indent=2)
        if isinstance(res, list):
            return "\n".join(str(x) for x in res)
        if res is not None:
            return str(res)
        return ""

    def write_node_doc(self, node: Node, text: str = "") -> Any:
        """把节点正文落到 ``doc/<id>.md``（text 为空则用 :meth:`node_text`）。"""
        body = text if text else self.node_text(node)
        return self.store.write_doc(node.id, body)

    # ── 收齐（供 report 组装交付物）─────────────────────────────────────
    def collect(self, tree: Tree) -> List[Tuple[Node, str]]:
        """按树顺序收齐 (节点, 正文)（正文取已落盘的 doc，缺失回退内存）。"""
        out: List[Tuple[Node, str]] = []
        for node in tree.all():
            text = self.store.read_doc(node.id)
            if not text:
                text = self.node_text(node)
            out.append((node, text))
        return out

    def doc_paths(self, tree: Tree) -> Dict[str, str]:
        """节点 id -> doc 绝对路径（人读/断言用）。"""
        return {n.id: str(self.store.doc_path(n.id)) for n in tree.all()}
