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

from design_system.contracts.timeutil import now_iso
from design_system.kernel.actions.acts import Tree, summary_of, wbs_of, wp_of
from design_system.kernel.lifecycle.land import Land
from design_system.kernel.lifecycle.nodes import POST_DONE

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
        """按 WBS 组装收拢文档：树状索引 + 覆盖表 + 按 WP 的叶子正文。

        每个 WP 只取**最新一批**（batch 最大且完成）的子树，旧批次不重复进正文；
        每节带父节点 spawn 时写的 summary，读者先看索引就能知道每块干什么。
        """
        items = {n.id: text for (n, text) in self.land.collect(tree)}
        root = tree.root()
        wps = wbs_of(root) if root is not None else []
        wbs_ids = {str(w.get("id")) for w in wps if w.get("id")}

        def doc_of(n: Any) -> str:
            if getattr(n, "state", "") == "失败":
                return ""
            if n.role in ("执行", "调研"):
                return (items.get(n.id, "") or "").strip()
            # ★ 零叶完整交付（§6.1）：根直接产出的正文也要能进 produces。
            if root is not None and n.id == root.id:
                return (items.get(n.id, "") or "").strip()
            return ""

        def root_child_of(n: Any) -> Any:
            cur = n
            guard = 0
            while cur is not None and guard < 30:
                if cur.parent == root.id if root is not None else False:
                    return cur
                cur = tree.get(cur.parent) if cur.parent else None
                guard += 1
            return None

        def root_wp_of(n: Any) -> str:
            rc = root_child_of(n)
            return wp_of(rc) if rc is not None else ""

        # 每个 WP 选最新一批的直系子（优先完成的；审核点名重做时就是 c4 那批）
        direct: Dict[str, List[Any]] = {wid: [] for wid in wbs_ids}
        if root is not None:
            for ch in tree.children(root.id):
                wid = wp_of(ch)
                if wid in direct:
                    direct[wid].append(ch)
        chosen: Dict[str, Any] = {}
        for wid, chs in direct.items():
            done = [c for c in chs if getattr(c, "state", "") == "完成"]
            pool = done or chs
            if pool:
                chosen[wid] = max(pool, key=lambda c: (c.batch, c.id))

        by_wp: Dict[str, List[Any]] = {wid: [] for wid in wbs_ids}
        others: List[Any] = []
        for node in tree.all():
            if not doc_of(node):
                continue
            wid = root_wp_of(node)
            if not wid:
                others.append(node)
                continue
            rc = root_child_of(node)
            pick = chosen.get(wid)
            if pick is not None and rc is not None and rc.id != pick.id:
                continue          # 旧批次，忽略
            by_wp.setdefault(wid, []).append(node)

        lines: List[str] = [PLAN_TITLE, "",
                            "> 本文件只收拢 **执行/调研叶子** 的正文；父节点的 plan/spawn/merge",
                            "> 过程账在 `rounds.jsonl` / `doc/`，未决清单在 `out/未决清单.md`。", ""]
        if wps:
            lines += ["## 树状索引", ""]
            for wp in wps:
                wid = str(wp.get("id") or "")
                if not wid:
                    continue
                pick = chosen.get(wid)
                sm = summary_of(pick) if pick is not None else ""
                lines.append("- **%s · %s** — %s" % (
                    wid, wp.get("title") or "", sm or "（无 summary）"))
                for node in by_wp.get(wid, []):
                    lines.append("  - %s %s — %s" % (
                        node.role, node.id, summary_of(node) or "（无 summary）"))
            if others:
                lines.append("- 其他未挂 WBS 的叶子：")
                for node in others:
                    lines.append("  - %s %s — %s" % (
                        node.role, node.id, summary_of(node) or "（无 summary）"))
            lines.append("")
            lines += ["## 工作分解（WBS）", "",
                      "| WP | 一句话 | 覆盖阶段 | 必交小节 | 验收 | 叶子正文 |",
                      "|---|---|---|---|---|---:|"]
            for wp in wps:
                wid = str(wp.get("id") or "")
                if not wid:
                    continue
                pick = chosen.get(wid)
                n_docs = len(by_wp.get(wid, []))
                lines.append("| %s | %s | %s | %s | %s | %d |" % (
                    wid, (summary_of(pick) if pick is not None else "").replace("|", "/"),
                    ", ".join(str(x) for x in (wp.get("covers") or [])),
                    "<br>".join(str(x) for x in (wp.get("required_sections") or [])).replace("|", "/"),
                    str(wp.get("acceptance") or "").replace("|", "/"), n_docs))
            missing = [str(w.get("id")) for w in wps
                       if w.get("id") and not by_wp.get(str(w.get("id")))]
            if missing:
                lines += ["", "**未覆盖的工作包：** " + ", ".join(missing)]
            # ★ 2026-10-20 两段式规划：审计结论 + 每包契约/决策/细节问题都进 07，
            #   读者不用翻 state.json 才知道第二段补了什么。
            audit = (root.result.get("plan_audit") if root is not None
                     and isinstance(root.result, dict) else None)
            if isinstance(audit, dict):
                cov = audit.get("coverage") if isinstance(audit.get("coverage"), dict) else {}
                misses = cov.get("missing") if isinstance(cov.get("missing"), list) else []
                overlaps = cov.get("overlaps") if isinstance(cov.get("overlaps"), list) else []
                lines += ["", "## 覆盖与职责审计（第二段规划）", ""]
                lines.append("- 覆盖缺口：" + ("无" if not misses else ""))
                for m in misses:
                    if isinstance(m, dict):
                        lines.append("  - [%s] %s" % (m.get("what", ""), m.get("why", "")))
                    else:
                        lines.append("  - %s" % m)
                lines.append("- 职责重叠：" + ("无" if not overlaps else ""))
                for o in overlaps:
                    if isinstance(o, dict):
                        lines.append("  - %s：%s；建议：%s" % (
                            ", ".join(str(x) for x in (o.get("wps") or [])),
                            o.get("why", ""), o.get("建议", "")))
                    else:
                        lines.append("  - %s" % o)
                for q in (audit.get("open_questions") or []):
                    lines.append("- 待拍板：%s" % q)
            lines += ["", "## 工作包契约（第一段规划 + 第二段补丁）", ""]
            for wp in wps:
                wid = str(wp.get("id") or "")
                if not wid:
                    continue
                lines.append("### %s · %s" % (wid, wp.get("title") or ""))
                wrote = False
                for key, label in (("contracts", "共享契约"), ("depends_on", "依赖"),
                                   ("integration_check", "集成校验"),
                                   ("failure_modes", "失败模式"), ("decisions", "已拍定的取舍")):
                    val = wp.get(key)
                    if not val:
                        continue
                    wrote = True
                    if isinstance(val, list):
                        lines.append("- %s：" % label)
                        lines += ["  - %s" % x for x in val]
                    else:
                        lines.append("- %s：%s" % (label, val))
                sq = wp.get("section_questions")
                if isinstance(sq, dict) and sq:
                    wrote = True
                    lines.append("- 每节必答：")
                    for k, v in sq.items():
                        lines.append("  - %s：%s" % (k, v))
                if not wrote:
                    lines.append("-（第一段未给契约字段，第二段审计也未补）")
                lines.append("")
            lines.append("")
            for wp in wps:
                wid = str(wp.get("id") or "")
                if not wid:
                    continue
                pick = chosen.get(wid)
                sm = summary_of(pick) if pick is not None else ""
                lines += ["## %s · %s%s" % (
                    wid, wp.get("title") or "",
                    (" — " + sm) if sm else ""), ""]
                docs = by_wp.get(wid, [])
                if not docs:
                    lines += ["（本包没有执行/调研叶子正文；见 `out/未决清单.md`）", ""]
                    continue
                for node in docs:
                    sm = summary_of(node)
                    lines += ["### %s · %s%s" % (
                        node.role, node.id, (" — " + sm) if sm else ""), "",
                        doc_of(node), ""]
            if others:
                lines += ["## 其他（未挂到 WBS 的叶子）", ""]
                for node in others:
                    sm = summary_of(node)
                    lines += ["### %s · %s%s" % (
                        node.role, node.id, (" — " + sm) if sm else ""), "",
                        doc_of(node), ""]
        else:
            picked = 0
            for _depth, node in self._by_depth(tree):
                if node.role not in ("执行", "调研") and not (
                        root is not None and node.id == root.id):
                    continue
                body = doc_of(node)
                if not body:
                    continue
                sm = summary_of(node)
                lines += ["## %s · %s%s" % (
                    node.role, node.id, (" — " + sm) if sm else ""), "", body, ""]
                picked += 1
            if picked == 0:
                lines.append("（无正文产出）")

        if root is not None and isinstance(root.result, dict):
            reply = str(root.result.get("reply") or "").strip()
            unc = root.result.get("uncovered")
            if reply or unc:
                lines += ["## 根收束结论", "", reply or "（无 reply）", ""]
                if isinstance(unc, list) and unc:
                    lines += ["**未决（根）：**", ""]
                    for it in unc:
                        if isinstance(it, dict):
                            lines.append("- [%s] %s" % (it.get("type", ""), it.get("what", "")))
                        else:
                            lines.append("- %s" % it)
                    lines.append("")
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
        wps = wbs_of(root) if root is not None else []
        wbs_ids = {str(w.get("id")) for w in wps if w.get("id")}
        items = {n.id: t for (n, t) in self.land.collect(tree)}
        covered = set()
        for n in tree.all():
            if n.role not in ("执行", "调研"):
                continue
            # ★ 2026-10-19：只认「完成」的叶子正文。失败节点的 result 是
            #   机械模板（{"失败":...}），land.node_text 会回退成非空字符串，
            #   旧逻辑因此把它算成覆盖 —— verdict 说 5/5，报告却说 WP4 未覆盖。
            if getattr(n, "state", "") != POST_DONE:
                continue
            if len((items.get(n.id, "") or "").strip()) < 200:
                continue
            cur = n
            guard = 0
            while cur is not None and guard < 20:
                wp = wp_of(cur)
                if wp in wbs_ids:
                    covered.add(wp)
                    break
                cur = tree.get(cur.parent) if cur.parent else None
                guard += 1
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
            "wbs_total": len(wbs_ids),
            "wbs_covered": len(covered),
            "uncovered_wps": sorted(wbs_ids - covered),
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
