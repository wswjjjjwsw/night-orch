"""kernel.report —— 交付物：未决清单 / run 日志汇总 / verdict / 单价表。

照 76 §九 / 架构文档 §2.8 的内层交付物实现：

* ``out/<produces>``（收拢后文档，按章节组织）—— 回给外层的唯一结论；
* ``out/未决清单.md``（比输入**更短**的未决清单）—— ★ 闭环形状：未决进 → 更短未决出；
* ``verdict.json``（内核收工签证）；
* 运行日志 = ``rounds.jsonl``（节点级：role/act/round/耗时/exit_class/未决数，已由 engine 落）；
* 单价表 ``out/单价表.md``（各 role/act 累计耗时与产出，供事后定位）。

本模块只组装与落盘，不做判据（判据在 LLAAT / 父 / 审计 / leo-profile）。
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

from common.clock import now_iso
from kernel.acts import Tree
from kernel.land import Land
from kernel.nodes import POST_DONE

__all__ = ["Report", "PLAN_TITLE", "PENDING_TITLE"]


PLAN_TITLE = "# 迭代计划（3–7 合并树 · 收拢产物）"
PENDING_TITLE = "# 未决清单"


class Report:
    """交付物组装门面。"""

    def __init__(self, store: Any) -> None:
        self.store = store
        self.land = Land(store)

    # ── ① 收拢文档（produces）────────────────────────────────────────────
    def assemble_plan(self, tree: Tree) -> str:
        """把各节点正文按章节组装成收拢文档（按深度缩进，含根结论）。"""
        lines: List[str] = [PLAN_TITLE, ""]
        items = {n.id: text for (n, text) in self.land.collect(tree)}
        for depth, node in self._by_depth(tree):
            indent = "  " * depth
            body = items.get(node.id, "").strip()
            if not body:
                continue
            lines.append(f"{indent}## {node.role} · {node.id}")
            lines.append("")
            lines.append(body)
            lines.append("")
        if len(lines) <= 2:
            lines.append("（无正文产出）")
        return "\n".join(lines).rstrip() + "\n"

    # ── ③ 未决清单（最终，更短）─────────────────────────────────────────
    def pending_list(self, tree: Tree) -> str:
        """汇总全树未决，产出最终未决清单（按节点分组，逐条带 type + 一句话）。"""
        lines: List[str] = [PENDING_TITLE, ""]
        total = 0
        for node in tree.all():
            pending = list(node.未决 or [])
            if not pending:
                continue
            lines.append(f"## {node.id}（role={node.role}）")
            for it in pending:
                total += 1
                if isinstance(it, dict):
                    t = it.get("type", "")
                    what = it.get("what", "")
                    why = it.get("why", "")
                    lines.append(f"- [{t}] {what}" + (f" —— {why}" if why else ""))
                else:
                    lines.append(f"- {it}")
            lines.append("")
        lines.insert(1, f"（共 {total} 条）")
        return "\n".join(lines).rstrip() + "\n"

    # ── 单价表 ───────────────────────────────────────────────────────────
    def price_table(self, tree: Tree) -> str:
        """据 rounds.jsonl 汇总各 role/act 的累计耗时与产出（事后定位用）。"""
        rows = self.store.read_jsonl("rounds.jsonl")
        agg: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            key = "%s/%s" % (r.get("role"), r.get("act"))
            a = agg.setdefault(key, {"n": 0, "seconds": 0.0, "chars": 0,
                                     "exit": {}, "_pending": 0})
            a["n"] += 1
            a["seconds"] += float(r.get("seconds") or 0.0)
            a["chars"] += int(r.get("chars") or 0)
            ex = str(r.get("exit_class") or "")
            a["exit"][ex] = a["exit"].get(ex, 0) + 1
        lines = ["# 单价表（各 role/act 累计）", "",
                 "| role/act | 次数 | 累计秒 | 累计字 | exit_class 分布 |",
                 "|---|---:|---:|---:|---|"]
        for key in sorted(agg):
            a = agg[key]
            lines.append("| %s | %d | %.1f | %d | %s |"
                         % (key, a["n"], a["seconds"], a["chars"],
                            json.dumps(a["exit"], ensure_ascii=False)))
        if not agg:
            lines.append("| （无） | 0 | 0 | 0 | {} |")
        return "\n".join(lines) + "\n"

    # ── verdict ──────────────────────────────────────────────────────────
    def verdict(self, tree: Tree, *, exit_class: str,
                produces_rel: str, pending_rel: str) -> Dict[str, Any]:
        """内核收工签证（键齐全；供外层映射 rc）。"""
        root = tree.root()
        root_state = root.state if root is not None else ""
        ok = bool(root is not None and root.state == POST_DONE)
        pending_count = sum(len(n.未决 or []) for n in tree.all())
        return {
            "run_id": tree.run_id,
            "root_state": root_state,
            "ok": ok,
            "verdict": ("通过" if ok else "未通过"),
            "exit_class": exit_class,
            "nodes": len(tree.nodes),
            "rounds": tree.beat,
            "stop": tree.stop,
            "stop_reason": tree.stop_reason,
            "produces": produces_rel,
            "pending": pending_rel,
            "pending_count": pending_count,
            "generated_at": now_iso(),
        }

    # ── 落盘全部 ─────────────────────────────────────────────────────────
    def write_all(self, tree: Tree, *, produces_rel: str, pending_rel: str,
                  exit_class: str) -> Dict[str, Any]:
        """写 ``<run_dir>/out/<produces>``、``out/<pending>``、``out/单价表.md``、``verdict.json``。

        注意：``produces_rel`` / ``pending_rel`` 是**相对 run_dir 的路径**（如 ``out/迭代计划.md``），
        与 stages.yaml 的 tree.produces / tree.pending 口径一致。
        """
        self._write_rel(produces_rel, self.assemble_plan(tree))
        self._write_rel(pending_rel, self.pending_list(tree))
        self._write_rel("out/单价表.md", self.price_table(tree))
        v = self.verdict(tree, exit_class=exit_class, produces_rel=produces_rel,
                         pending_rel=pending_rel)
        vpath = self.store.run_dir / "verdict.json"
        vpath.write_text(json.dumps(v, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
        return v

    def _write_rel(self, rel: str, text: str) -> Path:
        """写 ``<run_dir>/<rel>``（自动建父目录；rel 可含 ``out/`` 前缀）。"""
        p = self.store.run_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
        return p

    # ── 内部 ─────────────────────────────────────────────────────────────
    @staticmethod
    def _by_depth(tree: Tree) -> List[Any]:
        """(深度, 节点) 列表（按树顺序；深度由 parent 链算出）。"""
        depth_map: Dict[str, int] = {}

        def depth(node_id: str) -> int:
            if node_id in depth_map:
                return depth_map[node_id]
            n = tree.get(node_id)
            if n is None or n.parent is None:
                depth_map[node_id] = 0
                return 0
            d = depth(n.parent) + 1
            depth_map[node_id] = d
            return d

        out = []
        for n in tree.all():
            out.append((depth(n.id), n))
        return out
