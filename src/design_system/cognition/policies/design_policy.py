"""cognition.policies.design_policy —— 设计流程的默认认知策略（L3）。

L2 内核只通过 ``TreePolicy`` 端口调用本策略；替换策略不需要修改内核。
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from design_system.contracts.roles import Config
from design_system.cognition.context import prompt_assembly
from design_system.kernel.actions.acts import summary_of, wbs_of, wp_of
from design_system.kernel.lifecycle import nodes as nodes_mod


class DesignPolicy:
    """默认设计策略：计划/派发/收束/叶子上下文 + 机械判据 + 提示组装。"""

    def __init__(self, config: Config, *,
                 plan_audit_mode: str = "root",
                 plan_audit_ctx_chars: int = 20000,
                 plan_audit_thinking: str = "off",
                 plan_audit_max_tokens: int = 6000,
                 min_out_chars_floor: bool = False,
                 max_prompt_chars: int = 90000) -> None:
        self.config = config
        self.plan_audit_mode = str(plan_audit_mode or "root").lower()
        self.plan_audit_ctx_chars = int(plan_audit_ctx_chars)
        self.plan_audit_thinking = str(plan_audit_thinking or "off")
        self.plan_audit_max_tokens = int(plan_audit_max_tokens)
        self.min_out_chars_floor = bool(min_out_chars_floor)
        self.max_prompt_chars = int(max_prompt_chars)

    # ── 上下文 ───────────────────────────────────────────────────────────
    def context(self, tree: Any, node: Any, act: str,
                state: Dict[str, Any]) -> str:
        lines: List[str] = []
        constraints = state.get("review_constraints") or []
        scopes = state.get("review_scopes") or []
        if constraints:
            own = wp_of(node)
            items: List[str] = []
            for c, owner in scopes:
                if not owner:
                    items.append("- " + c)
                elif not own:
                    items.append("- [负责方 %s] %s" % (owner, c))
                elif own == owner or own.startswith(owner + "."):
                    items.append("- [你负责] " + c)
                else:
                    items.append("- [负责方 %s；不属于你的 WP] %s" % (owner, c))
            if len(items) != len(constraints):
                items = ["- " + x for x in constraints]
            lines.append(
                "# 全局必须修正（上一轮审核/仲裁）\n"
                + "\n".join(items)
                + "\n落实纪律：修正只改你负责范围内的写法与口径，**不新增工作包**；"
                  "标了「不属于你的 WP」的条目不要代劳、不要为它新建子包，"
                  "只在自己的引用处保持同一口径。")
        facts_text = state.get("facts") or ""
        if facts_text:
            lines.append(
                "# 当前有效事实（版本化；引用时必须带来源与版本，不得把推论写成事实）\n"
                + facts_text)
        coverage = state.get("coverage")
        if act == "plan":
            lines.append("# 上游输入\n" + (node.context or "（无）"))
            if node.role == "根":
                lines.append(
                    "# 你要做的（一次完成，不要调用任何工具）\n"
                    "1. 先判断任务是否需要分治。**不需要**时输出 "
                    '{"要点": ["…"], "直接交付": true} 并停止——驱动器会让你直接产出正文。\n'
                    "2. 需要分治时，按问题组织 work_packages；数量由问题决定，"
                    "不要求固定 8~10 个，也不要求覆盖阶段编号。\n"
                    "3. 每个包给 required_sections（这一包必须回答的小节）与 acceptance；"
                    "有共享契约/依赖/失败模式时写 contracts / depends_on / failure_modes。\n"
                    "4. 自检：有没有职责重叠？有没有为凑数拆包？修正后再输出。\n"
                    "5. 只输出 plan JSON；不要在这里写正文。")
            else:
                own_wp = wp_of(node)
                own_sections: List[str] = []
                parent = tree.get(node.parent) if node.parent else None
                if parent is not None and own_wp:
                    for w in wbs_of(parent):
                        if str(w.get("id")) == own_wp:
                            own_sections = [str(x) for x in (w.get("required_sections") or [])]
                            break
                if own_sections:
                    lines.append(
                        "# 本 WP 的 required_sections（你的子包只能覆盖这些小节）\n"
                        + "\n".join("- " + x for x in own_sections))
                lines.append(
                    "# 你要做的\n"
                    "你的落点是一个工作包；把它拆成 2~3 个可独立写的子节。\n"
                    "★ 子包必须逐条落在上面的 required_sections 内；**不得**把别的 WP 的职责"
                    "收进来（自检：某个子节如果是别的包的 required_sections，就不要建它），"
                    "也不得为落实全局修正另立子包——修正只改写法与口径，不产生新工作包。\n"
                    "给 work_packages（子包 id 用 WPx.y，仍要 required_sections / acceptance）"
                    "和 要点[]；不要写正文。")
        elif act == "spawn":
            plan_res = node.result or {}
            points = plan_res.get("要点") if isinstance(plan_res, dict) else None
            lines.append("# 已想好的要点\n" + json.dumps(points or [], ensure_ascii=False))
            wps = wbs_of(node)
            limit = self.config.get(node.role).knobs.get("max_children_per_round", 3)
            if wps:
                lines.append("# 本层 WBS（必须逐包派人）\n"
                             + json.dumps(wps, ensure_ascii=False, indent=2))
                lines.append("# 当前覆盖\n"
                             + json.dumps(coverage or {}, ensure_ascii=False, indent=2))
                lines.append(
                    "# 你要做的\n"
                    "为每个**未覆盖**的工作包派一个子；子定义必须带 `wp` = 该包 id。\n"
                    "复杂包（required_sections ≥ 3 或要拆子节）用 role=规划；"
                    "单节包用 role=执行；只取证用 role=调研。\n"
                    "每轮最多 %d 个；不要派 role=决策，不要派「根」。\n"
                    "子 context 里写清：该包标题、required_sections、acceptance、source_refs；\n"
                    "还要带上该包的 decisions / section_questions / contracts（第二段规划已给，没有就省略）。\n"
                    "★ 每个子定义必须写 summary（20~60 字）：读者只看这一句就知道它具体干什么；"
                    "不许写“完成设计/补全细节”这类空话。" % limit)
            else:
                lines.append("# 你要做的\n照要点写成 1~%d 个完整子定义。" % limit)
        elif act == "merge":
            children = tree.children(node.id)
            batch = self._current_batch(children)
            batch_nodes = (nodes_mod.batch_children(children, node.id, batch)
                           if batch is not None else [])
            lines.append("# 本批子回话（reply / 未决 / 机械结论）")
            for ch in batch_nodes:
                lines.append("- %s[role=%s, wp=%s, summary=%s, state=%s, judge_ok=%s]\n   reply: %s\n   未决: %s"
                             % (ch.id, ch.role, wp_of(ch) or "-",
                                summary_of(ch) or "-", ch.state, ch.judge_ok,
                                ch.reply or "（无）",
                                json.dumps(ch.未决 or [], ensure_ascii=False)))
                fc = (ch.result or {}).get("_fact_changes") if isinstance(ch.result, dict) else None
                if fc:
                    lines.append("   ⚠ 事实已变更：%s（复核后再复用其结论）"
                                 % ", ".join(str(x.get("id")) for x in fc))
            reused_ids = (node.result or {}).get("_reused") if isinstance(node.result, dict) else None
            for cid in (reused_ids or []):
                ch = tree.get(str(cid))
                if ch is None:
                    continue
                lines.append("- %s[复用已完成, role=%s, wp=%s, summary=%s]\n   reply: %s\n   未决: %s"
                             % (ch.id, ch.role, wp_of(ch) or "-",
                                summary_of(ch) or "-", ch.reply or "（无）",
                                json.dumps(ch.未决 or [], ensure_ascii=False)))
            if wbs_of(node):
                lines.append("# WBS 覆盖（代码算的，不是猜的）\n"
                             + json.dumps(coverage or {}, ensure_ascii=False, indent=2))
                lines.append(
                    "# 你要做的\n"
                    "三选一（再派 / 切分 / 收束）。收束不被 WBS 覆盖机械禁止："
                    "只要有足够有效结论就可以随时收束；"
                    "uncovered 必须如实列出仍未解的项（没有就 []）。"
                    "需要更多子结论时 去向=再派；某个子没做透就 去向=切分 + 切分目标。")
            if node.round + 1 >= self.config.get(node.role).max_rounds:
                lines.append("# ★ 已到轮数上限，驱动器要求你【收束】。")
            if not wbs_of(node):
                lines.append("# 你要做的\n读本批每个子 ⇒ 三选一（再派 / 切分 / 收束）。")
        else:  # leaf
            wp = wp_of(node)
            if wp:
                lines.append("# 你的工作包\n" + wp)
            lines.append("# 落点（context）\n" + (node.context or "（无）"))
            lines.append("# 授权区间（auth）\n" + (node.auth or "（无）"))
            lines.append("# 你要做的\n按上述产出 reply / 未决（may_write 时可带 doc）。"
                         "正文要覆盖工作包 required_sections 的每一节。")
        return "\n\n".join(lines)

    @staticmethod
    def _current_batch(children: List[Any]) -> Optional[int]:
        if not children:
            return None
        return max(c.batch for c in children)

    # ── 单节点交付 / 预算 / 判据 ─────────────────────────────────────────
    def direct_delivery(self, node: Any) -> bool:
        if not isinstance(node.result, dict):
            return False
        return any(node.result.get(k) for k in ("直接交付", "single_node", "single"))

    def plan_audit_enabled(self, node: Any) -> bool:
        if self.plan_audit_mode in ("0", "off", "false", "no", "none"):
            return False
        if self.plan_audit_mode != "all" and node.role != "根":
            return False
        res = node.result if isinstance(node.result, dict) else {}
        wps = [w for w in (res.get("work_packages") or []) if isinstance(w, dict)]
        return len(wps) >= 2 and not res.get("plan_audit")

    def plan_audit_prompt(self, node: Any, wps: List[Any],
                          upstream: str, ctx_chars: int) -> str:
        brief = []
        for w in wps:
            brief.append({k: w.get(k) for k in (
                "id", "title", "covers", "required_sections", "acceptance",
                "contracts", "depends_on", "integration_check", "failure_modes")
                if w.get(k) is not None})
        return (
            "# 你要做的（覆盖与职责审计；一次完成，不要调用任何工具）\n"
            "下面是已经产出的 WBS 与上游材料。只做审计并输出**补丁**，不要重写整份 plan。\n\n"
            "1. 覆盖审计：上游的每个子问题是否至少落在一个包里？\n"
            "2. 职责审计：是否有两包在写同一件事（重叠）？是否有包在凑数（删掉不影响覆盖）？\n"
            "3. 每个包给 2 条 decisions：已经拍定的设计取舍（一句话一条，具体、可执行）。\n"
            "4. 每节给 1 个 detail_question：执行叶子写这一节前必须先回答的具体问题。\n"
            "5. 只更新受影响的包；没变化的包不要出现在 patches 里。\n\n"
            "# 输出（只输出这个 JSON，不要围栏、不要解释）\n"
            '{"coverage": {"missing": [{"what": "…", "why": "…"}], '
            '"overlaps": [{"wps": ["WP1", "WP3"], "why": "…", "建议": "…"}]},\n'
            ' "patches": [{"id": "WP1", "decisions": ["…", "…"], '
            '"section_questions": {"小节名": "问题"}, "add_sections": ["…"], '
            '"contracts_add": ["…"], "integration_check": "…", "failure_modes_add": ["…"]}],\n'
            ' "open_questions": ["…"]}\n\n'
            "# 已产出的 WBS\n"
            + json.dumps(brief, ensure_ascii=False, indent=1)
            + "\n\n# 上游材料（节选）\n" + upstream[:ctx_chars]
        )

    def judge_for(self, node: Any, act: str) -> Dict[str, Any]:
        if act == "plan":
            return {"json_keys": ["要点"]}
        if act == "spawn":
            return {"json_keys": ["children"]}
        if act == "merge":
            return {"json_keys": ["去向", "reply", "未决"]}
        j = dict(node.judge or {})
        if self.min_out_chars_floor:
            floor = self.config.get(node.role).knobs.get("min_out_chars")
            if floor:
                j["chars_min"] = max(int(j.get("chars_min") or 0), int(floor))
        return j

    def assemble_prompt(self, role_prompt: str, context: str, act: Any,
                        ctx_budget: Any) -> str:
        return prompt_assembly.assemble(
            role_prompt, context, act, ctx_budget=ctx_budget,
            max_chars=self.max_prompt_chars)
