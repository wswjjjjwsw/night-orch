"""orch.req —— 单条需求的「原始诉求 + 逐单覆盖」读取（``REQ/<req_id>.md``）。

真源分工（★ 两者互不写，不越界）：
  * ``stages.yaml`` 是**全局流程**的唯一真源（改形态 / 增删环节改它）；
  * ``REQ/<req_id>.md`` 是**单条需求**的真源：首行 = 模糊需求本体（逐字，无模板），
    其后可写「逐单覆盖」指令 —— **只覆盖本条需求**，绝不回写 ``stages.yaml``。

逐单覆盖指令格式（与既有 ``REQ/react-loop.md`` 对齐）：
  形如 ``KEY=VALUE`` 的 token，``KEY`` 取白名单键（见 :data:`OVERRIDE_KEYS`）。示例：

      EXPLORE_ENTRY_SOP=off     # 关掉 -1 入口 SOP 环节（跳过，但【不许静默】）
      SKIP_STAGES=1,2           # 逐单跳过指定环节号（逗号分隔；值内空格亦容错）

  白名单之外的 ``KEY=VALUE`` **一律忽略** —— 避免把交底正文里的 ``A=B`` 误当指令。
  同一键出现多次：**后出现的覆盖先出现的**（与 ledger「后覆盖先」同philosophy）。

只读：本模块不改 ``REQ`` 文件、不碰 ``staging``、不判内容、不调模型。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

# 逐单覆盖白名单键（只认这些；其余 `KEY=VALUE` 忽略，防误伤正文）
EXPLORE_ENTRY_SOP = "EXPLORE_ENTRY_SOP"   # on|off —— 关掉 ⇒ 跳过 -1 入口 SOP
SKIP_STAGES = "SKIP_STAGES"               # "1,2" —— 逐单跳过指定环节号
OVERRIDE_KEYS = frozenset({EXPLORE_ENTRY_SOP, SKIP_STAGES})

# 视为「关」的取值（其它含缺省一律「开」）
_OFF_VALUES = frozenset({"off", "false", "0", "no", "none", "disable", "disabled"})

# 指令扫描：KEY 大写开头、长度 ≥3；值允许 数字 / 字母 / 下划线 / 点 / 短横 / 逗号
_DIRECTIVE_RE = re.compile(
    r"(?<![A-Za-z0-9_])([A-Z][A-Z0-9_]{2,})\s*=\s*([A-Za-z0-9_.\-,]*)")

# 首行本体：取第一段非空、非「---」分隔线的行（逐字，不裁剪内部空白）
_SEP_RE = re.compile(r"^\s*-{3,}\s*$")


def _is_off(value: Optional[str]) -> bool:
    """``EXPLORE_ENTRY_SOP`` 的取值是否表示「关」。缺省 / 未知 ⇒ 视为「开」。"""
    if value is None:
        return False
    return value.strip().lower() in _OFF_VALUES


def _parse_int_list(value: Optional[str]) -> List[int]:
    """把 ``"1, 2 3"`` 这类串解析成去重排序的整数列表。空 / 非法项一律跳过。"""
    if not value:
        return []
    out: List[int] = []
    for tok in re.split(r"[,\s]+", value.strip()):
        tok = tok.strip()
        if not tok:
            continue
        try:
            out.append(int(tok))
        except ValueError:
            continue
    return sorted(set(out))


def _scan_overrides(text: str) -> Dict[str, str]:
    """从 REQ 正文里扫出白名单内的 ``KEY=VALUE`` 指令（后出现覆盖先出现）。"""
    found: Dict[str, str] = {}
    for m in _DIRECTIVE_RE.finditer(text or ""):
        key, val = m.group(1), m.group(2)
        if key in OVERRIDE_KEYS:
            found[key] = val
    return found


def _first_requirement_line(text: str) -> str:
    """首行 = 模糊需求本体：取第一段非空、非分隔线（``---``）的行（逐字）。"""
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        if _SEP_RE.match(line):
            continue
        return line.rstrip("\n")
    return ""


@dataclass(frozen=True)
class Req:
    """单条需求：原始诉求（首行）+ 逐单覆盖指令。

    ``path`` 为 ``None`` 表示没读到 ``REQ/<req_id>.md``（此时无覆盖，一切走全局真源）。
    """
    req_id: str
    path: Optional[Path] = None
    requirement: str = ""
    overrides: Dict[str, str] = field(default_factory=dict)
    raw: str = ""

    # ---- 逐单覆盖的语义读法 ----
    @property
    def entry_sop_off(self) -> bool:
        """``EXPLORE_ENTRY_SOP=off`` ⇒ True（跳过 -1 入口 SOP 环节）。"""
        return _is_off(self.overrides.get(EXPLORE_ENTRY_SOP))

    @property
    def skip_stages(self) -> List[int]:
        """``SKIP_STAGES`` 声明的、要逐单跳过的环节号（去重排序）。"""
        return _parse_int_list(self.overrides.get(SKIP_STAGES))

    @property
    def has_file(self) -> bool:
        return self.path is not None

    # ---- 加载 ----
    @classmethod
    def load(cls, root: Any, req_id: str,
             req_dir: Optional[Any] = None) -> "Req":
        """读 ``<req_dir or root/REQ>/<req_id>.md``。

        @param req_dir  覆盖默认 REQ 目录（测试注入用；None ⇒ ``<root>/REQ``）
        文件不存在 **不报错**：返回「无覆盖」的 :class:`Req`（缺省全走全局真源）。
        """
        base = Path(req_dir) if req_dir is not None else (Path(root) / "REQ")
        path = base / f"{req_id}.md"
        if not path.exists():
            return cls(req_id=req_id, path=None, requirement="", overrides={}, raw="")
        text = path.read_text(encoding="utf-8")
        return cls(
            req_id=req_id,
            path=path,
            requirement=_first_requirement_line(text),
            overrides=_scan_overrides(text),
            raw=text,
        )


__all__ = ["Req", "OVERRIDE_KEYS", "EXPLORE_ENTRY_SOP", "SKIP_STAGES"]
