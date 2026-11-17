"""kernel.contract —— 四种输出契约（merge / spawn / plan / leaf）形状 + 越权判定。

照 76 §3.3 实现，**键名逐字、不许自创字段**：

* ``merge``  —— 决策 JSON（短产出）：去向 / reply / 未决（+ 按去向条件必填的
  下一批要点 / 切分目标 / uncovered / 对审计发现）；
* ``spawn``  —— 只写子定义：children[]（每个带 role / overrides / context / judge / 验收标准 / auth）；
* ``plan``   —— 只出现在根/首轮：要点[]；
* ``leaf``   —— 执行/调研：reply / 未决 / doc / edits。

越权判定（76 §3.3 收紧二/三）：

* ``may_spawn=false`` 的 role 返回 ``children`` ⇒ **越权**（丢弃 + 记一笔）；
* ``act=spawn`` 的轮次返回"去向/未决/uncovered" ⇒ **越权**（角色串了）。

形状类违规一律归 :data:`kernel.judge.EXIT_SHAPE`（形状不合）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from design_system.contracts.status import EXIT_DONE, EXIT_SHAPE

__all__ = [
    "ContractError",
    "CONTRACT_ACTS",
    "MERGE_DIRECTIONS",
    "AUDIT_DISPOSITIONS",
    "AUDIT_ADVICE",
    "CONTRACT_SPECS",
    "ContractResult",
    "check",
    "violations_of",
]

CONTRACT_ACTS: Tuple[str, ...] = ("merge", "spawn", "plan", "leaf")

# ── merge 键（逐字照 76 §3.3①）──────────────────────────────────────────
MERGE_REQUIRED: Tuple[str, ...] = ("去向", "reply", "未决")
MERGE_ALLOWED: Tuple[str, ...] = (
    "去向", "reply", "未决", "下一批要点", "切分目标", "uncovered", "对审计发现",
)
MERGE_DIRECTIONS: Tuple[str, ...] = ("再派", "切分", "收束")

# ── spawn 键（逐字照 76 §3.3②；v2 最小合同见下）────────────────────────
SPAWN_REQUIRED: Tuple[str, ...] = ("children",)
SPAWN_ALLOWED: Tuple[str, ...] = ("children",)
CHILD_REQUIRED: Tuple[str, ...] = ("role", "summary", "context", "judge", "验收标准", "auth")
CHILD_ALLOWED: Tuple[str, ...] = ("role", "wp", "summary", "overrides", "context", "judge", "验收标准", "auth")

# ── v2 最小子定义（design-system-v1 §7）─────────────────────────────────
# 模型只给「它独有的信息」：目标、关联 Gap、期望结果/验收含义、可选角色建议。
# 节点 id / parent / depth / 计数 / 权限 / 预算 / 契约版本 / 路径 一律由 Harness 生成。
CHILD_MIN_REQUIRED: Tuple[str, ...] = ("目标", "期望")
CHILD_MIN_ALLOWED: Tuple[str, ...] = (
    "目标", "goal", "gap", "关联Gap", "期望", "expect", "验收标准",
    "role", "wp", "context", "summary", "overrides", "judge", "auth",
)
CHILD_ALLOWED_ALL: Tuple[str, ...] = tuple(sorted(set(CHILD_ALLOWED) | set(CHILD_MIN_ALLOWED)))

# ── plan 键（逐字照 76 §3.3③）───────────────────────────────────────────
PLAN_REQUIRED: Tuple[str, ...] = ("要点",)
PLAN_ALLOWED: Tuple[str, ...] = ("要点", "work_packages", "merge_points", "test_plan",
                                 "open_questions", "直接交付", "single_node")

# ── leaf 键（逐字照 76 §3.3④，已删 kind/children）────────────────────────
LEAF_REQUIRED: Tuple[str, ...] = ("reply", "未决")
LEAF_ALLOWED: Tuple[str, ...] = ("reply", "未决", "doc", "edits")

# ── 对审计发现 条目（76 §3.3 收紧四/五）─────────────────────────────────
AUDIT_ITEM_REQUIRED: Tuple[str, ...] = ("item", "处置", "说明")
AUDIT_ITEM_ALLOWED: Tuple[str, ...] = ("item", "处置", "说明", "建议")
AUDIT_DISPOSITIONS: Tuple[str, ...] = ("解掉", "上冒", "记未决")
AUDIT_ADVICE: Tuple[str, ...] = ("继续派", "切分", "收束")

# 决策键集合（用于 spawn 轮串角色的越权判定）
_DECISION_KEYS = ("去向", "未决", "uncovered")

# 契约规格表（供阅读/自省）
CONTRACT_SPECS: Dict[str, Dict[str, Tuple[str, ...]]] = {
    "merge": {"required": MERGE_REQUIRED, "allowed": MERGE_ALLOWED},
    "spawn": {"required": SPAWN_REQUIRED, "allowed": SPAWN_ALLOWED},
    "plan": {"required": PLAN_REQUIRED, "allowed": PLAN_ALLOWED},
    "leaf": {"required": LEAF_REQUIRED, "allowed": LEAF_ALLOWED},
}


class ContractError(Exception):
    """契约用法错误（未知 act / payload 非映射）。"""


@dataclass
class ContractResult:
    """一次契约检查的结果。"""

    act: str
    ok: bool
    violations: List[str] = field(default_factory=list)
    exit_class: str = EXIT_DONE

    @property
    def 越权(self) -> bool:
        """是否存在越权类违规。"""
        return any(v.startswith("越权") for v in self.violations)


# ── 主入口 ───────────────────────────────────────────────────────────────
def check(
    act: str,
    payload: Any,
    *,
    may_spawn: bool = True,
) -> ContractResult:
    """检查 ``payload`` 是否符合 ``act`` 契约。

    Args:
        act: merge / spawn / plan / leaf。
        payload: 模型回吐的 JSON 对象（dict）。
        may_spawn: 该节点 role 的 may_spawn（用于越权判定）。

    Returns:
        :class:`ContractResult`（``ok`` + 违规清单 + ``exit_class``）。
    """
    vs = violations_of(act, payload, may_spawn=may_spawn)
    return ContractResult(act=act, ok=(len(vs) == 0), violations=vs,
                          exit_class=(EXIT_DONE if not vs else EXIT_SHAPE))


def violations_of(act: str, payload: Any, *, may_spawn: bool = True) -> List[str]:
    """返回契约违规清单（空 = 合规）。"""
    if act not in CONTRACT_ACTS:
        raise ContractError("未知契约 act：%r（应为 %s）" % (act, list(CONTRACT_ACTS)))
    if not isinstance(payload, dict):
        return ["形状不合：payload 必须是 JSON 对象（dict），得到 %s" % type(payload).__name__]

    if act == "merge":
        return _check_merge(payload, may_spawn=may_spawn)
    if act == "spawn":
        return _check_spawn(payload, may_spawn=may_spawn)
    if act == "plan":
        return _check_plan(payload)
    return _check_leaf(payload, may_spawn=may_spawn)


# ── 各契约 ───────────────────────────────────────────────────────────────
def _check_merge(p: Dict[str, Any], *, may_spawn: bool) -> List[str]:
    vs: List[str] = []

    # 自创字段
    vs += _unknown_keys(p, MERGE_ALLOWED, "merge")

    # 必填
    for k in MERGE_REQUIRED:
        if k not in p:
            vs.append("形状不合：merge 缺必填键 %r" % k)

    # 去向枚举 + 条件必填
    direction = p.get("去向")
    if direction is not None and direction not in MERGE_DIRECTIONS:
        vs.append("形状不合：merge.去向 非法：%r（应为 %s）" % (direction, list(MERGE_DIRECTIONS)))
    if direction in ("再派", "切分") and "下一批要点" not in p:
        vs.append("形状不合：去向=%s 时必填「下一批要点」" % direction)
    if direction == "切分" and "切分目标" not in p:
        vs.append("形状不合：去向=切分 时必填「切分目标」")
    if direction == "收束" and "uncovered" not in p:
        vs.append("形状不合：去向=收束 时必填 uncovered（如实列出未解项，可为 []）")

    # 类型
    if "reply" in p and not isinstance(p["reply"], str):
        vs.append("形状不合：merge.reply 必须是字符串")
    if "未决" in p and not isinstance(p["未决"], list):
        vs.append("形状不合：merge.未决 必须是数组")

    # 对审计发现（若给）
    if "对审计发现" in p:
        vs += _check_audit_items(p["对审计发现"])

    return vs


def _check_spawn(p: Dict[str, Any], *, may_spawn: bool) -> List[str]:
    vs: List[str] = []

    # 越权：叶子不能拉子
    if not may_spawn and "children" in p:
        vs.append("越权：may_spawn=false 的 role 返回了 children（能力由 role 定死，父不能授予）")
        return vs

    # 越权：spawn 轮串了决策角色
    for k in _DECISION_KEYS:
        if k in p:
            vs.append("越权：act=spawn 轮返回了决策键 %r（角色串了，§3.3 收紧三）" % k)

    vs += _unknown_keys(p, SPAWN_ALLOWED, "spawn")

    if "children" not in p:
        vs.append("形状不合：spawn 缺必填键 'children'")
        return vs
    children = p["children"]
    if not isinstance(children, list):
        vs.append("形状不合：spawn.children 必须是数组")
        return vs
    if not children:
        vs.append("形状不合：spawn.children 不能为空")
    for i, ch in enumerate(children):
        if not isinstance(ch, dict):
            vs.append("形状不合：children[%d] 必须是对象" % i)
            continue
        if all(k in ch for k in CHILD_REQUIRED):
            # 旧完整子定义（过渡期兼容）
            for k in CHILD_REQUIRED:
                if k not in ch:
                    vs.append("形状不合：children[%d] 缺键 %r" % (i, k))
            vs += _unknown_keys(ch, CHILD_ALLOWED_ALL, "children[%d]" % i)
        else:
            # v2 最小子定义：只要求 目标 + 期望；其余由 Harness 生成
            for k in CHILD_MIN_REQUIRED:
                if k not in ch:
                    vs.append("形状不合：children[%d] 缺键 %r（最小合同：目标 + 期望）"
                              % (i, k))
            vs += _unknown_keys(ch, CHILD_MIN_ALLOWED, "children[%d]" % i)
            if "role" in ch and not isinstance(ch["role"], str):
                vs.append("形状不合：children[%d].role 必须是字符串" % i)
        if "judge" in ch and not isinstance(ch["judge"], dict):
            vs.append("形状不合：children[%d].judge 必须是对象" % i)
    return vs


def _check_plan(p: Dict[str, Any]) -> List[str]:
    vs: List[str] = []
    vs += _unknown_keys(p, PLAN_ALLOWED, "plan")
    if "要点" not in p:
        if not p.get("work_packages"):
            vs.append("形状不合：plan 缺必填键 '要点'（或至少给 work_packages）")
    elif not isinstance(p["要点"], list):
        vs.append("形状不合：plan.要点 必须是数组")
    elif not p["要点"]:
        vs.append("形状不合：plan.要点 不能为空")
    wps = p.get("work_packages")
    if wps is not None:
        if not isinstance(wps, list):
            vs.append("形状不合：plan.work_packages 必须是数组")
        else:
            if not wps:
                vs.append("形状不合：plan.work_packages 不能为空")
            elif len(wps) < 2:
                vs.append("形状不合：plan.work_packages 至少 2 个（把这一层拆细）")
            for i, wp in enumerate(wps):
                if not isinstance(wp, dict):
                    vs.append("形状不合：work_packages[%d] 必须是对象" % i)
                    continue
                for k in ("id", "title", "required_sections", "acceptance"):
                    if k not in wp:
                        vs.append("形状不合：work_packages[%d] 缺键 %r" % (i, k))
                if "required_sections" in wp and not isinstance(wp["required_sections"], list):
                    vs.append("形状不合：work_packages[%d].required_sections 必须是数组" % i)
                for k in ("covers", "source_refs", "contracts", "depends_on",
                          "failure_modes", "decisions"):
                    if k in wp and not isinstance(wp[k], list):
                        vs.append("形状不合：work_packages[%d].%s 必须是数组" % (i, k))
                for k in ("integration_check",):
                    if k in wp and not isinstance(wp[k], str):
                        vs.append("形状不合：work_packages[%d].%s 必须是字符串" % (i, k))
                if "section_questions" in wp and not isinstance(wp["section_questions"], dict):
                    vs.append("形状不合：work_packages[%d].section_questions 必须是对象" % i)
    return vs


def _check_leaf(p: Dict[str, Any], *, may_spawn: bool) -> List[str]:
    vs: List[str] = []

    # 越权：叶子返回 children（76 §3.3：叶子只有一个形状 —— 写、然后交）
    if "children" in p:
        vs.append("越权：leaf 契约不含 children（叶子 may_spawn=false，只有一个形状）")

    vs += _unknown_keys(p, LEAF_ALLOWED, "leaf")

    for k in LEAF_REQUIRED:
        if k not in p:
            vs.append("形状不合：leaf 缺必填键 %r" % k)

    if "reply" in p and not isinstance(p["reply"], str):
        vs.append("形状不合：leaf.reply 必须是字符串")
    if "未决" in p and not isinstance(p["未决"], list):
        vs.append("形状不合：leaf.未决 必须是数组")
    if "doc" in p and not isinstance(p["doc"], str):
        vs.append("形状不合：leaf.doc 必须是字符串")
    if "edits" in p and not isinstance(p["edits"], list):
        vs.append("形状不合：leaf.edits 必须是数组")
    return vs


# ── 辅助 ─────────────────────────────────────────────────────────────────
def _unknown_keys(p: Dict[str, Any], allowed: Tuple[str, ...], label: str) -> List[str]:
    """检出「自创字段」（不在 allowed 里的键）。"""
    return [
        "形状不合：%s 出现自创字段 %r（允许：%s）" % (label, k, list(allowed))
        for k in p.keys()
        if k not in allowed
    ]


def _check_audit_items(items: Any) -> List[str]:
    vs: List[str] = []
    if not isinstance(items, list):
        return ["形状不合：merge.对审计发现 必须是数组"]
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            vs.append("形状不合：对审计发现[%d] 必须是对象" % i)
            continue
        for k in AUDIT_ITEM_REQUIRED:
            if k not in it:
                vs.append("形状不合：对审计发现[%d] 缺键 %r" % (i, k))
        vs += _unknown_keys(it, AUDIT_ITEM_ALLOWED, "对审计发现[%d]" % i)
        if "处置" in it and it["处置"] not in AUDIT_DISPOSITIONS:
            vs.append("形状不合：对审计发现[%d].处置 非法：%r（应为 %s）"
                      % (i, it["处置"], list(AUDIT_DISPOSITIONS)))
        if "建议" in it and it["建议"] not in AUDIT_ADVICE:
            vs.append("形状不合：对审计发现[%d].建议 非法：%r（应为 %s）"
                      % (i, it["建议"], list(AUDIT_ADVICE)))
    return vs
