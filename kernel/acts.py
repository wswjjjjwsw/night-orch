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

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from kernel import gates as gates_mod
from kernel import nodes as nodes_mod
from kernel.config import (BUDGET_OVERRIDABLE, KNOBS, Config, ConfigError)
from kernel.nodes import Node

__all__ = ["Tree", "ActsError", "SpawnOutcome", "Acts", "wbs_of", "wp_of", "covered_wps", "summary_of"]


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
    reused: List[str] = field(default_factory=list)
    dropped: int = 0
    clamped: int = 0

    def as_dict(self) -> Dict[str, Any]:
        return {"created": list(self.created), "reused": list(self.reused),
                "dropped": self.dropped, "clamped": self.clamped}


def wbs_of(node: Node) -> List[Dict[str, Any]]:
    """节点 result 里的工作分解（work_packages）；没有就返回空表。"""
    res = getattr(node, "result", None)
    if isinstance(res, dict):
        wps = res.get("work_packages")
        if isinstance(wps, list):
            return [w for w in wps if isinstance(w, dict) and w.get("id")]
    return []


def wp_of(node: Node) -> str:
    """节点属于哪个工作包：优先 merge.wp，其次 context 里的 ``[WP...]`` 标记。"""
    merge = getattr(node, "merge", None)
    if isinstance(merge, dict):
        wp = merge.get("wp")
        if wp:
            return str(wp)
    ctx = str(getattr(node, "context", "") or "")
    m = re.search(r"\[\s*(WP[0-9A-Za-z_.-]+)\s*\]", ctx)
    return m.group(1) if m else ""


def summary_of(node: Node) -> str:
    """子节点的一句话综述：父在 spawn 时写的 summary（merge 字段里）。

    兼容旧节点：没有 summary 时退回验收标准/context 的第一行。
    """
    merge = getattr(node, "merge", None)
    if isinstance(merge, dict):
        s = str(merge.get("summary") or "").strip()
        if s:
            return s
    for raw in (getattr(node, "验收标准", ""), getattr(node, "context", "")):
        for line in str(raw or "").splitlines():
            line = line.strip().lstrip("#-* ").strip()
            if line:
                return line[:80]
    return ""


def covered_wps(tree: "Tree", parent: Node) -> Dict[str, List[Node]]:
    """父的直接子按工作包分组（只认 done 子；用于覆盖闸）。"""
    out: Dict[str, List[Node]] = {}
    for ch in tree.children(parent.id):
        wp = wp_of(ch)
        if not wp:
            continue
        out.setdefault(wp, []).append(ch)
    return out


class Acts:
    """四种 act 的落树处理器。"""

    def __init__(self, config: Config, store: Any = None,
                 violations: Optional[gates_mod.Violations] = None) -> None:
        self.config = config
        self.store = store
        self.violations = violations or gates_mod.Violations(store)

    # ── plan ─────────────────────────────────────────────────────────────
    def plan(self, node: Node, payload: Dict[str, Any]) -> None:
        """plan：把「要点 + WBS」落到 node.result（下一轮 spawn 照它写子定义）。"""
        res: Dict[str, Any] = {"要点": list(payload.get("要点") or [])}
        for k in ("work_packages", "merge_points", "test_plan", "open_questions",
                  "plan_audit", "直接交付", "single_node"):
            if payload.get(k) is not None:
                res[k] = payload[k]
        node.result = res

    # ── spawn ────────────────────────────────────────────────────────────
    def spawn(self, node: Node, payload: Dict[str, Any], tree: Tree, *, batch: int) -> SpawnOutcome:
        """spawn：据 children[] 建子节点（受 ② 轮内、④ 总量两道硬闸约束）。"""
        children = list(payload.get("children") or [])
        outcome = SpawnOutcome()
        # ★ 认知预算（design-system-v1 §6.2）：求解叶 / 探索探针 / 审查各有上限。
        children, quota_dropped = self._enforce_leaf_quotas(tree, children)
        outcome.dropped += quota_dropped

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

        # ★ WBS 兜底：父没写 wp 时，按「第一个还没被覆盖的工作包」补齐。
        #   这是形状兜底，不改变父的语义；记账里看得到。
        known = [str(w.get("id")) for w in wbs_of(node) if w.get("id")]
        used = set(covered_wps(tree, node).keys())
        # ★ 重复派发复用（design-system-v1 §7）：同一逻辑派发返回已有结果引用，
        #   不再把已完成的 WP 直接丢弃空转。真正要求返工用 rework_wps / 新目标。
        done_by_wp: Dict[str, Node] = {}
        failed_wps: Dict[str, int] = {}
        for old in tree.children(node.id):
            ow = wp_of(old)
            if not ow:
                continue
            if getattr(old, "state", "") == "完成":
                done_by_wp[ow] = old
            elif getattr(old, "state", "") == "失败":
                failed_wps[ow] = failed_wps.get(ow, 0) + 1
        rework_wps = set(getattr(self, "rework_wps", set()) or set())
        seen_dispatch: Dict[str, str] = {}
        for i, raw in enumerate(children):
            ch = dict(raw) if isinstance(raw, dict) else raw
            if isinstance(ch, dict):
                role = str(ch.get("role") or "执行")
                wp = str(ch.get("wp") or "").strip()
                if wp and wp not in known and "." in wp:
                    pref = wp.rsplit(".", 1)[0]
                    if pref in known:
                        wp = pref
                        ch["wp"] = wp
                if not wp and role in ("规划", "执行", "调研"):
                    for cand in known:
                        if cand not in used:
                            ch["wp"] = cand
                            used.add(cand)
                            break
                elif wp:
                    used.add(wp)
                # 同轮内相同逻辑派发：只建一个，其余复用（无稳定身份时不合并）
                disp_key = self._dispatch_key(ch, wp, role)
                if disp_key and disp_key in seen_dispatch:
                    self.violations.record(gates_mod.Violation(
                        "duplicate_dispatch_reused",
                        "父 %s 本轮重复派发同一逻辑任务 ⇒ 复用 %s"
                        % (node.id, seen_dispatch[disp_key])))
                    outcome.reused.append(seen_dispatch[disp_key])
                    continue
                if wp and wp in done_by_wp and wp not in rework_wps:
                    existing = done_by_wp[wp]
                    if self._same_dispatch(existing, ch):
                        self.violations.record(gates_mod.Violation(
                            "duplicate_wp_reused",
                            "父 %s 重复派已完成的 %s ⇒ 复用 %s（不空转）"
                            % (node.id, wp, existing.id)))
                        outcome.reused.append(existing.id)
                        continue
                if (wp and failed_wps.get(wp, 0) >= 2
                        and wp not in rework_wps):
                    # ★ 2026-10-19：失败节点每次都已内部重试过；再派新节点
                    #   只会继续吃 nodes_max（smoke3 同一 WP4.1 派了 3 次）。
                    #   停派，留给收工前的覆盖闸补一篇执行叶子。
                    self.violations.record(gates_mod.Violation(
                        "wp_fail_cap",
                        "父 %s 的 %s 已失败 %d 次 ⇒ 本次不再重派，留覆盖闸补跑"
                        % (node.id, wp, failed_wps[wp])))
                    outcome.dropped += 1
                    continue
                if known and wp and wp not in known:
                    # 父的 WBS 里没有这个包，模型自己造了一个（如 c2.3 只规划 WP4.1/4.2，
                    # 却派了 WP4.3）⇒ 丢弃，否则它会成为报告里的孤儿/失败项。
                    self.violations.record(gates_mod.Violation(
                        "wp_domain",
                        "父 %s 的 WBS 没有 %s ⇒ 丢弃子定义（防止自创包）"
                        % (node.id, wp)))
                    outcome.dropped += 1
                    continue
            child = self._build_child(node, ch, batch=batch, idx=i)
            if not tree.add(child):
                # 极端竞态兜底（正常已被 ④ 拦住）
                self.violations.record(gates_mod.gate_nodes_max(
                    len(tree.nodes), 1, tree.nodes_max))
                outcome.dropped += 1
                continue
            outcome.created.append(child.id)
            if isinstance(ch, dict):
                seen_dispatch[self._dispatch_key(
                    ch, wp_of(child), child.role)] = child.id
        return outcome

    # ── 认知预算：求解叶 / 探索探针 / 审查 ────────────────────────────────
    _LEAF_LIMIT_ENV = {
        "solve": ("ORCH_MAX_SOLVE_LEAVES", 6),
        "probe": ("ORCH_MAX_PROBE_LEAVES", 2),
        "review": ("ORCH_MAX_REVIEW_ROUNDS", 1),
    }
    _ROLE_KIND = {"执行": "solve", "调研": "probe", "审计": "review"}

    @classmethod
    def leaf_limits(cls) -> Dict[str, int]:
        import os
        out = {}
        for kind, (name, default) in cls._LEAF_LIMIT_ENV.items():
            try:
                out[kind] = max(0, int(os.environ.get(name, default)))
            except (TypeError, ValueError):
                out[kind] = default
        return out

    @classmethod
    def leaf_counts(cls, tree: Tree) -> Dict[str, int]:
        counts = {"solve": 0, "probe": 0, "review": 0}
        for n in tree.all():
            kind = cls._ROLE_KIND.get(getattr(n, "role", ""))
            if kind:
                counts[kind] += 1
        return counts

    @classmethod
    def leaf_budget_available(cls, tree: Tree) -> bool:
        limits = cls.leaf_limits()
        counts = cls.leaf_counts(tree)
        return any(counts[k] < limits[k] for k in limits)

    def _enforce_leaf_quotas(self, tree: Tree, children: List[Any]) -> tuple:
        limits = self.leaf_limits()
        counts = self.leaf_counts(tree)
        kept: List[Any] = []
        dropped = 0
        for ch in children:
            role = str(ch.get("role") or "执行") if isinstance(ch, dict) else "执行"
            kind = self._ROLE_KIND.get(role)
            if kind is None:
                kept.append(ch)
                continue
            if counts[kind] >= limits[kind]:
                self.violations.record(gates_mod.Violation(
                    "leaf_budget",
                    "认知预算触顶：%s 已 %d / 上限 %d ⇒ 不再派发（%s）"
                    % (kind, counts[kind], limits[kind], role)))
                dropped += 1
                continue
            counts[kind] += 1
            kept.append(ch)
        return kept, dropped

    # ── 重复派发：稳定身份 ────────────────────────────────────────────────
    @staticmethod
    def _dispatch_key(ch: Dict[str, Any], wp: str, role: str) -> str:
        goal = str(ch.get("目标") or ch.get("goal") or "").strip()
        gap = str(ch.get("gap") or ch.get("关联Gap") or "").strip()
        if not goal and not gap:
            # 没有稳定语义身份（旧完整子定义/纯 summary）⇒ 不做合并，避免误并不同任务。
            return ""
        return "|".join([role, wp, goal[:120], gap[:120]])

    @staticmethod
    def _same_dispatch(existing: Node, ch: Dict[str, Any]) -> bool:
        """已有子与本轮子定义是否同一逻辑派发（语义不同的任务不误合并）。

        旧完整子定义没有 goal/gap 稳定身份时，以 WP 相同为同一派发（兼容旧行为）；
        有 goal 时要求 goal（以及双方都给了 gap 时的 gap）一致。
        """
        old = existing.merge if isinstance(existing.merge, dict) else {}
        old_goal = str(old.get("goal") or "").strip()
        new_goal = str(ch.get("目标") or ch.get("goal") or "").strip()
        if not old_goal or not new_goal:
            return True
        if old_goal[:120] != new_goal[:120]:
            return False
        old_gap = str(old.get("gap") or "").strip()
        new_gap = str(ch.get("gap") or ch.get("关联Gap") or "").strip()
        if old_gap and new_gap and old_gap[:120] != new_gap[:120]:
            return False
        return True

    # ★ 2026-10-18 18:25：「合法取值域从来没进过 prompt」（79 号文档根因 C 的同一形状）。
    #   现场：根 spawn 给出 `"overrides": {"act": "write", "target": "...", "max_tokens": 4096}`，
    #   `Config.apply_overrides` 只认 ctx_budget / think_budget / out_budget ⇒ 抛错
    #   ⇒ 整轮 spawn 判「形状不合」⇒ 同一 prompt 重试必然复现。
    #   取值域必须同时出现在两处：① 这里做**过滤**（未知键丢弃并记账，不整轮作废）；
    #   ② kernel/prompts.py 的 spawn 契约里写**可取的值**（让模型第一次就写对）。
    _OVERRIDE_KEYS = ("ctx_budget", "think_budget", "out_budget")
    _JUDGE_KEYS = ("json_keys", "chars_min", "chars_max")
    # 叶子契约的键（76 §3.3 leaf）—— 父写的 json_keys 只能从这里取。
    # 现场：根给执行子写了 module_map/interface_contract/... 这些**正文小标题**，
    # 而叶子回吐的是 {reply,未决,doc}；judge 一判就「缺 json_keys」，重试三次必败。
    _LEAF_CONTRACT_KEYS = ("reply", "未决", "doc", "edits")

    def _sanitize_child(self, parent: Node, ch: Dict[str, Any]) -> tuple:
        overrides = ch.get("overrides")
        if isinstance(overrides, dict):
            # ① 想授予**能力**（thinking / may_spawn / max_rounds …）⇒ 仍然硬拒：
            #    这是设计红线，不能被「容错」顺手放开。
            ability = [k for k in overrides
                       if k in KNOBS and k not in BUDGET_OVERRIDABLE]
            if ability:
                raise ActsError(
                    "子定义 overrides 想授予能力 %s（父 %s）—— 只允许放宽 %s"
                    % (ability, parent.id, list(BUDGET_OVERRIDABLE)))
            # ② 模型自创的**域外键**（act / target / max_tokens …）⇒ 丢弃并记账，
            #    不整轮作废（现场：根 spawn 就是这么把整棵树打断的）。
            weird = [k for k in overrides if k not in KNOBS]
            if weird:
                self.violations.record(gates_mod.Violation(
                    "overrides_domain",
                    "父 %s 给的 overrides 含域外键 %s ⇒ 已丢弃" % (parent.id, weird)))
            overrides = {k: v for k, v in overrides.items()
                         if k in BUDGET_OVERRIDABLE} or None
        elif overrides is not None:
            overrides = None
        judge = ch.get("judge")
        if isinstance(judge, dict):
            bad = [k for k in judge if k not in self._JUDGE_KEYS]
            if bad:
                self.violations.record(gates_mod.Violation(
                    "judge_domain",
                    "父 %s 给的 judge 含非法键 %s ⇒ 已丢弃（只允许 %s）"
                    % (parent.id, bad, list(self._JUDGE_KEYS))))
            judge = {k: v for k, v in judge.items() if k in self._JUDGE_KEYS}
            # chars_max 是「正文长度」的意图；判据实际量的是**整段 JSON 回吐**
            # （reply/未决/doc 外壳 + 转义），比 doc 本身多 1~2K 字。加 2000 字余量，
            # 避免合法长文被外壳撑爆。chars_min 不调（外壳只会让它更容易过，不会误杀）。
            cmax = judge.get("chars_max")
            if isinstance(cmax, int) and not isinstance(cmax, bool):
                judge["chars_max"] = cmax + 2000
            # 叶子契约键域：非写角色没有 doc/edits。
            allowed = set(self._LEAF_CONTRACT_KEYS)
            role = str(ch.get("role") or "")
            try:
                if not bool(self.config.get(role).knobs.get("may_write")):
                    allowed -= {"doc", "edits"}
            except Exception:                                   # noqa: BLE001
                pass
            jk = judge.get("json_keys")
            if isinstance(jk, list):
                bad = [k for k in jk if k not in allowed]
                if bad:
                    self.violations.record(gates_mod.Violation(
                        "judge_contract_domain",
                        "父 %s 的 judge.json_keys 含叶子契约之外的键 %s ⇒ 已丢弃"
                        "（只允许 %s；要卡正文长度用 chars_min/chars_max）"
                        % (parent.id, bad, list(allowed))))
                jk = [k for k in jk if k in allowed]
                if jk:
                    judge["json_keys"] = jk
                else:
                    judge.pop("json_keys", None)
        else:
            judge = {}
        return overrides, judge

    def _build_child(self, parent: Node, ch: Dict[str, Any], *, batch: int, idx: int) -> Node:
        # ★ v2 最小子定义（design-system-v1 §7）：模型只给目标/Gap/期望（+可选角色），
        #   其余机械字段由 Harness 生成；旧完整子定义继续兼容。
        goal = str(ch.get("目标") or ch.get("goal") or "").strip()
        gap = str(ch.get("gap") or ch.get("关联Gap") or "").strip()
        expect = str(ch.get("期望") or ch.get("expect")
                     or ch.get("验收标准") or "").strip()
        role = str(ch.get("role") or "执行").strip()
        if role not in self.config.roles:
            raise ActsError("子定义 role 未声明：%r（父 %s）" % (role, parent.id))
        # ★ 2026-10-18 18:50：禁止「决策 → 决策/规划」的父型链。
        #   现场：规划 → 决策 → 决策 → 决策 …，每层 6~16 秒、只 spawn 不产出，
        #   9 个节点里没有一篇正文，再跑就会撞 nodes_max / max_beats。
        #   决策的职责是「往回收」；它的子只能是能产出的叶子（执行/调研/审计）。
        # ★ 2026-10-18 18:55：非根父**只能拉叶子**（执行/调研/审计）。
        #   现场：规划 → 决策 → 决策 → 决策 … 连了 5 层，每层只 spawn 不产出，
        #   12 个节点里没有一篇新正文。76 设计里「树深 3 层」是软建议，
        #   但本地 27B 在「父拉父」的自由度下必然递归；先收紧到 3 层（根→规划→执行）。
        if parent.role != "根" and role in ("决策", "规划"):
            raise ActsError(
                "非根父（%s, role=%s）不得再拉父型子 %r —— 只能拉执行/调研/审计"
                % (parent.id, parent.role, role))
        overrides, judge = self._sanitize_child(parent, ch)
        if overrides is not None:
            # overrides 只能放宽预算（能力不可授予）—— 非法直接抛
            try:
                self.config.apply_overrides(role, overrides)
            except ConfigError as exc:
                raise ActsError("子定义 overrides 非法（父 %s）：%s" % (parent.id, exc)) from exc
        wp = str(ch.get("wp") or "").strip()
        summary = str(ch.get("summary") or "").strip() or goal[:60]
        context = str(ch.get("context") or "").strip()
        if not context:
            parts: List[str] = []
            if goal:
                parts.append("# 任务目标\n" + goal)
            if gap:
                parts.append("# 关联 Gap\n" + gap)
            if expect:
                parts.append("# 期望结果/验收\n" + expect)
            context = "\n\n".join(parts)
        elif goal and goal not in context:
            context = "# 任务目标\n%s\n\n%s" % (goal, context)
        if wp:
            context = "# 工作包 [%s]\n%s" % (wp, context)
            # ★ 2026-10-20 两段式规划：把该包的 decisions / section_questions / contracts
            #   确定性地带进子 context —— 不依赖父模型在 spawn 时“记得抄”。
            try:
                for _w in wbs_of(parent):
                    if str(_w.get("id")) != wp:
                        continue
                    _bits = []
                    _dec = _w.get("decisions")
                    if isinstance(_dec, list) and _dec:
                        _bits.append("# 已拍定的设计取舍（decisions）\n"
                                     + "\n".join("- %s" % x for x in _dec))
                    _sq = _w.get("section_questions")
                    if isinstance(_sq, dict) and _sq:
                        _bits.append("# 每节必须先回答的细节问题\n"
                                     + "\n".join("- %s：%s" % (k, v) for k, v in _sq.items()))
                    _ct = _w.get("contracts")
                    if isinstance(_ct, list) and _ct:
                        _bits.append("# 共享契约（contracts）\n"
                                     + "\n".join("- %s" % x for x in _ct))
                    if _bits:
                        context = "\n\n".join(_bits) + "\n\n" + context
                    break
            except Exception:  # noqa: BLE001 — 只做增量，不许影响建子
                pass
        child_id = "%s.c%d.%d" % (parent.id, int(batch), int(idx))
        child = nodes_mod.new_node(
            child_id,
            parent=parent.id,
            role=role,
            context=context,
            judge=judge,
            验收标准=str(ch.get("验收标准") or expect or ""),
            auth=str(ch.get("auth") or parent.auth or ""),
            role_prompt=self.config.get(role).role_prompt,
            batch=int(batch),
        )
        child.overrides = overrides
        meta: Dict[str, Any] = {}
        if wp:
            meta["wp"] = wp
        if summary:
            meta["summary"] = summary
        if goal:
            meta["goal"] = goal[:240]
        if gap:
            meta["gap"] = gap[:240]
        if expect:
            meta["expect"] = expect[:240]
        child.merge = meta or None
        return child

    # ── merge ────────────────────────────────────────────────────────────
    def merge(self, node: Node, payload: Dict[str, Any]) -> str:
        """merge：存下决策 JSON，返回「去向」（再派 / 切分 / 收束）。

        ★ WBS 是这一层唯一的分包真源，merge 不能把它冲掉 —— 否则下一轮
        spawn/覆盖闸就看不到工作包了。
        """
        keep = {}
        res = node.result
        if isinstance(res, dict):
            for k in ("work_packages", "merge_points", "test_plan", "open_questions",
                      "plan_audit", "_reused", "_fact_changes"):
                if k in res:
                    keep[k] = res[k]
        node.result = dict(payload)
        node.result.update(keep)
        return str(payload.get("去向") or "")

    # ── leaf ─────────────────────────────────────────────────────────────
    def leaf(self, node: Node, payload: Dict[str, Any]) -> None:
        """leaf：存 reply / 未决（doc/edits 由 land 落盘）。"""
        node.reply = str(payload.get("reply") or "")
        pending = payload.get("未决")
        node.未决 = list(pending) if isinstance(pending, list) else []
        node.result = dict(payload)
