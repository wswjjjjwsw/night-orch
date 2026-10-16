"""kernel.config —— role 表加载 / 校验 + ``effective(role, act)`` + ``apply_overrides``。

照 76 §2（role 制）实现，**设计不动**：

* role = 「这个节点该怎么用模型」的配置模板；节点只声明 role，不直接配参数。
* **11 个旋钮**（12 − 废止的 `kind`）：thinking / may_spawn / ctx_budget /
  think_budget / out_budget / min_ctx_tokens / min_out_chars /
  max_children_per_round / may_write / role_prompt / max_rounds。
* 父（根/规划/决策）的 thinking / ctx_budget / think_budget / out_budget 由 **act**
  决定（76 §4.5.3）⇒ :meth:`Config.effective` 在此之上叠加 act 覆盖。
* 覆盖边界（76 §2.4）：父拉子时的 ``overrides`` **只能放宽约束（预算），不能放宽能力**
  （thinking / may_spawn 等）⇒ :meth:`Config.apply_overrides` 据此卡。

加载即**校验（fail-fast）**：缺旋钮 / 值域外 / acts 缺项 / 未知 role / 结构非法，
一律 :class:`ConfigError`。
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

try:
    import yaml
except ImportError as exc:  # pragma: no cover
    raise ImportError("缺少 PyYAML：请在 venv 内 `pip install -r requirements.txt`") from exc

__all__ = [
    "ConfigError",
    "KNOBS",
    "THINKING_ENUM",
    "ACT_ENUM",
    "REQUIRED_ROLES",
    "BUDGET_OVERRIDABLE",
    "Role",
    "Config",
    "load_default",
]

# ── 常量（照 76；role.yaml 里也声明，二者必须一致）──────────────────────
KNOBS: Tuple[str, ...] = (
    "thinking",
    "may_spawn",
    "ctx_budget",
    "think_budget",
    "out_budget",
    "min_ctx_tokens",
    "min_out_chars",
    "max_children_per_round",
    "may_write",
    "role_prompt",
    "max_rounds",
)
THINKING_ENUM: Tuple[str, ...] = ("none", "low", "medium")
ACT_ENUM: Tuple[str, ...] = ("plan", "spawn", "merge")
REQUIRED_ROLES: Tuple[str, ...] = ("根", "规划", "决策", "执行", "调研", "审计")

# 可被父 overrides 放宽的旋钮（预算类）；其余属「能力」，父不得授予（76 §2.4）
BUDGET_OVERRIDABLE: Tuple[str, ...] = ("ctx_budget", "think_budget", "out_budget")

# 数值型旋钮（用于值域校验）
_NUMERIC_KNOBS: Tuple[str, ...] = (
    "ctx_budget",
    "think_budget",
    "out_budget",
    "min_ctx_tokens",
    "min_out_chars",
    "max_children_per_round",
    "max_rounds",
)
# 可空数值旋钮（"—" 用 null 表达）
_NULLABLE_NUMERIC: Tuple[str, ...] = ("min_ctx_tokens", "min_out_chars")
_BOOL_KNOBS: Tuple[str, ...] = ("may_spawn", "may_write")


class ConfigError(Exception):
    """role.yaml 结构不合法 / 校验不过。"""


@dataclass(frozen=True)
class Role:
    """一个内置 role（11 旋钮 + 支持的 acts）。"""

    name: str
    knobs: Dict[str, Any]
    acts: Tuple[str, ...]

    def get(self, knob: str) -> Any:
        """取单个旋钮值；未知名抛 :class:`ConfigError`。"""
        if knob not in self.knobs:
            raise ConfigError("role %s 无旋钮 %s" % (self.name, knob))
        return self.knobs[knob]

    @property
    def may_spawn(self) -> bool:
        """能不能拉子（形状性质，不可覆盖）。"""
        return bool(self.knobs["may_spawn"])

    @property
    def role_prompt(self) -> str:
        """方法文件相对路径。"""
        return str(self.knobs["role_prompt"])

    @property
    def max_rounds(self) -> int:
        """本 role 最多被调几轮。"""
        return int(self.knobs["max_rounds"])


@dataclass
class Config:
    """role 表的解析结果。"""

    version: int
    roles: Dict[str, Role]
    act_overrides: Dict[str, Dict[str, Any]]
    ranges: Dict[str, Dict[str, int]]
    thinking_enum: Tuple[str, ...] = THINKING_ENUM
    act_enum: Tuple[str, ...] = ACT_ENUM
    source: str = ""

    # ── 构造 ─────────────────────────────────────────────────────────────
    @classmethod
    def load(cls, path: Union[str, Path]) -> "Config":
        """从 YAML 文件读取并校验（fail-fast）。"""
        p = Path(path)
        if not p.exists():
            raise ConfigError("role 表不存在：%s" % p)
        try:
            text = p.read_text(encoding="utf-8")
        except OSError as exc:
            raise ConfigError("role 表不可读：%s（%s）" % (p, exc)) from exc
        try:
            obj = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise ConfigError("role.yaml 解析失败：%s（%s）" % (p, exc)) from exc
        if not isinstance(obj, dict):
            raise ConfigError("role.yaml 根必须是映射（mapping）")
        return cls.from_dict(obj, source=str(p))

    @classmethod
    def from_dict(cls, obj: Dict[str, Any], source: str = "") -> "Config":
        """从已解析 dict 构造并校验。"""
        if not isinstance(obj, dict):
            raise ConfigError("role.yaml 根必须是映射（mapping）")

        version = obj.get("version", 1)
        if not isinstance(version, int) or isinstance(version, bool):
            raise ConfigError("version 必须是整数")

        thinking_enum = _as_str_tuple(obj.get("thinking_enum", THINKING_ENUM), "thinking_enum")
        act_enum = _as_str_tuple(obj.get("act_enum", ACT_ENUM), "act_enum")
        declared_knobs = _as_str_tuple(obj.get("knobs", KNOBS), "knobs")

        # 声明的旋钮集合必须与代码常量一致（防两边漂移）
        if tuple(declared_knobs) != tuple(KNOBS):
            raise ConfigError(
                "knobs 声明与代码常量不一致：声明=%s 代码=%s" % (list(declared_knobs), list(KNOBS))
            )

        ranges_raw = obj.get("ranges", {})
        if not isinstance(ranges_raw, dict):
            raise ConfigError("ranges 必须是映射")
        ranges: Dict[str, Dict[str, int]] = {}
        for k, v in ranges_raw.items():
            if not isinstance(v, dict) or "min" not in v or "max" not in v:
                raise ConfigError("ranges.%s 必须是 {min, max}" % k)
            ranges[str(k)] = {"min": int(v["min"]), "max": int(v["max"])}

        # act 覆盖
        act_ov_raw = obj.get("act_overrides", {})
        if not isinstance(act_ov_raw, dict):
            raise ConfigError("act_overrides 必须是映射")
        act_overrides: Dict[str, Dict[str, Any]] = {}
        for act, ov in act_ov_raw.items():
            if act not in act_enum:
                raise ConfigError("act_overrides 含未知 act：%r（应为 %s）" % (act, list(act_enum)))
            if not isinstance(ov, dict):
                raise ConfigError("act_overrides.%s 必须是映射" % act)
            for k in ov:
                if k not in KNOBS:
                    raise ConfigError("act_overrides.%s 含未知旋钮：%r" % (act, k))
            act_overrides[str(act)] = dict(ov)

        # roles
        roles_raw = obj.get("roles", {})
        if not isinstance(roles_raw, dict):
            raise ConfigError("roles 必须是映射")
        for name in REQUIRED_ROLES:
            if name not in roles_raw:
                raise ConfigError("缺内置 role：%s" % name)

        roles: Dict[str, Role] = {}
        for name, spec in roles_raw.items():
            roles[str(name)] = _parse_role(str(name), spec, ranges, thinking_enum, act_enum)

        return cls(
            version=version,
            roles=roles,
            act_overrides=act_overrides,
            ranges=ranges,
            thinking_enum=tuple(thinking_enum),
            act_enum=tuple(act_enum),
            source=source,
        )

    # ── 查询 ─────────────────────────────────────────────────────────────
    def get(self, role: str) -> Role:
        """按名取 role；未知名抛错。"""
        if role not in self.roles:
            raise ConfigError("未声明的 role：%r（已声明：%s）" % (role, sorted(self.roles)))
        return self.roles[role]

    def effective(self, role: str, act: Optional[str] = None) -> Dict[str, Any]:
        """返回该 role 在指定 act 下的**有效 11 旋钮**。

        父（may_spawn=true）叠加 ``act_overrides[act]``；叶子 role 无 act（传 None）。
        """
        r = self.get(role)
        knobs = copy.deepcopy(r.knobs)
        if act is None:
            return knobs
        if act not in self.act_enum:
            raise ConfigError("未知 act：%r（应为 %s）" % (act, list(self.act_enum)))
        if not r.may_spawn:
            raise ConfigError("叶子 role %s 无 act（不参与 plan/spawn/merge）" % role)
        ov = self.act_overrides.get(act, {})
        for k, v in ov.items():
            if k in knobs:
                knobs[k] = v
        return knobs

    def apply_overrides(self, role: str, overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """把父给的 ``overrides`` 应用到 role 上（**只能放宽约束，不能放宽能力**）。

        Raises:
            ConfigError: overrides 含非预算类旋钮（如 thinking / may_spawn），或值域外。
        """
        r = self.get(role)
        knobs = copy.deepcopy(r.knobs)
        for k, v in (overrides or {}).items():
            if k not in BUDGET_OVERRIDABLE:
                raise ConfigError(
                    "overrides 只能放宽约束（%s），不能放宽能力：收到 %r"
                    % (",".join(BUDGET_OVERRIDABLE), k)
                )
            knobs[k] = v
        # 值域复检
        for k in KNOBS:
            if k in knobs:
                _check_knob(k, knobs[k], self.ranges, self.thinking_enum)
        return knobs

    def role_names(self) -> List[str]:
        """全部 role 名（排序）。"""
        return sorted(self.roles)


# ── 内部校验 ─────────────────────────────────────────────────────────────────
def _as_str_tuple(raw: Any, label: str) -> Tuple[str, ...]:
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise ConfigError("%s 必须是字符串序列" % label)
    out: List[str] = []
    for item in raw:
        if not isinstance(item, str):
            raise ConfigError("%s 元素必须是字符串，得到 %r" % (label, item))
        out.append(item)
    return tuple(out)


def _parse_role(
    name: str,
    spec: Any,
    ranges: Dict[str, Dict[str, int]],
    thinking_enum: Tuple[str, ...],
    act_enum: Tuple[str, ...],
) -> Role:
    if not isinstance(spec, dict):
        raise ConfigError("role %s 必须是映射" % name)

    # ① 缺旋钮（负样例之一）
    missing = [k for k in KNOBS if k not in spec]
    if missing:
        raise ConfigError("role %s 缺旋钮：%s" % (name, missing))

    # ② 逐个旋钮的取值校验（含「值域外」负样例）
    knobs: Dict[str, Any] = {}
    for k in KNOBS:
        _check_knob(k, spec[k], ranges, thinking_enum)
        knobs[k] = spec[k]

    # 语义约束：min_ctx_tokens ≤ ctx_budget
    mct, ctxb = knobs["min_ctx_tokens"], knobs["ctx_budget"]
    if mct is not None and isinstance(ctxb, int) and mct > ctxb:
        raise ConfigError("role %s：min_ctx_tokens(%s) > ctx_budget(%s)" % (name, mct, ctxb))

    # ③ acts 覆盖（负样例之三）
    acts_raw = spec.get("acts", [])
    acts = _as_str_tuple(acts_raw, "role %s 的 acts" % name)
    for a in acts:
        if a not in act_enum:
            raise ConfigError("role %s 的 acts 含未知 act：%r" % (name, a))

    if bool(knobs["may_spawn"]):
        # 父：必须覆盖全部 act（缺项 ⇒ raise）
        lack = [a for a in act_enum if a not in acts]
        if lack:
            raise ConfigError("role %s（may_spawn=true）的 acts 缺项：%s" % (name, lack))
    else:
        # 叶子：不应声明 acts
        if acts:
            raise ConfigError("role %s（may_spawn=false）不应有 acts：%s" % (name, list(acts)))

    return Role(name=name, knobs=knobs, acts=acts)


def _check_knob(
    knob: str,
    value: Any,
    ranges: Dict[str, Dict[str, int]],
    thinking_enum: Tuple[str, ...],
) -> None:
    """单旋钮类型 + 值域校验。"""
    if knob == "thinking":
        if value not in thinking_enum:
            raise ConfigError("thinking 取值非法：%r（应为 %s）" % (value, list(thinking_enum)))
        return
    if knob == "role_prompt":
        if not isinstance(value, str) or not value.strip():
            raise ConfigError("role_prompt 必须是非空字符串，得到 %r" % (value,))
        return
    if knob in _BOOL_KNOBS:
        if not isinstance(value, bool):
            raise ConfigError("%s 必须是布尔，得到 %r" % (knob, value))
        return
    if knob in _NUMERIC_KNOBS:
        if value is None:
            if knob in _NULLABLE_NUMERIC:
                return
            raise ConfigError("%s 不可为空（仅 %s 可空）" % (knob, list(_NULLABLE_NUMERIC)))
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError("%s 必须是整数，得到 %r" % (knob, value))
        rg = ranges.get(knob)
        if rg is not None and not (rg["min"] <= value <= rg["max"]):
            # 「值域外」负样例
            raise ConfigError(
                "%s 值域外：%r（应在 [%d, %d]）" % (knob, value, rg["min"], rg["max"])
            )
        return
    raise ConfigError("未知旋钮：%r" % (knob,))


def load_default(root: Union[str, Path]) -> Config:
    """便捷函数：读取 ``<root>/kernel/role.yaml``。"""
    return Config.load(Path(root) / "kernel" / "role.yaml")
