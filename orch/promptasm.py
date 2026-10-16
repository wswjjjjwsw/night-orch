"""orch.promptasm —— prompt 五层装配（L0..L4，默认预算 ≤4000 字）。

分层（架构文档 §5.2 P3；预算 4000 是预估、实测后调）：
  L0 系统框     —— 本流水线的系统级约束（内置常量，与环节无关）
  L1 环节骨架   —— spec.prompt（prompts/xx.md）
  L2 已有材料   —— prompts/l2-artifacts.md + 上游产物（调用方按需传入）
  L3 知识层     —— spec.l3（prompts/knowledge/*.md）
  L4 这一拍     —— prompts/l4-task.md 模板 + 本环节的「要证成的话」

预算策略（★ 说明「为什么这么判」）：
  L0 / L1 / L4 是「必须说清的」⇒ **永不截断**；L2 / L3 是可选材料 ⇒
  先按剩余预算填充，超了就截断（L2 先于 L3 截），并在报告里标 truncated。
  若连 L0+L1+L4 都超预算，仍然原样返回（不能为了凑数丢掉必说项），只记 over_budget。

本模块只拼文本：不判内容、不管排队、不调模型。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from orch.decl import StageSpec
from orch.executor import StageContext

DEFAULT_BUDGET = 4000

# L0 系统框（内置常量；stage 无关）
L0_SYSTEM = """【系统框 L0】
你是这条「十二环节设计流水线」里的一拍。你没有跨会话记忆，看不到别的会话；
你对本条需求的全部了解，只有下面这些材料里写的东西。
你只做一件事：把这一拍要证成的东西，用真命令的原样输出，证成它或者否掉它。
转述、概括、预期值一律不算输出。只读边界：绝不改动被审对象；写一律回吐正文。
"""

_LAYER_TITLES = {
    "L0": "系统框",
    "L1": "环节骨架",
    "L2": "已有材料",
    "L3": "知识层",
    "L4": "这一拍",
}


@dataclass
class AsmReport:
    """装配报告（给人看 / 给「中间物可见」用）。"""
    layers: Dict[str, int] = field(default_factory=dict)          # 层 → 字符数
    truncated: List[str] = field(default_factory=list)             # 被截断的层
    omitted: List[str] = field(default_factory=list)               # 完全没有的层
    budget: int = DEFAULT_BUDGET
    total: int = 0
    over_budget: bool = False

    def lines(self) -> List[str]:
        out = [f"prompt 装配：budget={self.budget} 字，实际 total={self.total} 字"
               + ("（超预算）" if self.over_budget else "")]
        for k in ("L0", "L1", "L2", "L3", "L4"):
            if k in self.layers:
                mark = "  ← 截断" if k in self.truncated else ""
                out.append(f"  {k} {_LAYER_TITLES[k]:<6} {self.layers[k]:>6} 字{mark}")
            elif k in self.omitted:
                out.append(f"  {k} {_LAYER_TITLES[k]:<6}   （无此层）")
        return out


class PromptAsm:
    """五层装配器。"""

    def __init__(self, root: Path, budget: int = DEFAULT_BUDGET):
        self.root = Path(root)
        self.budget = int(budget)

    @classmethod
    def from_env(cls, root: Path) -> "PromptAsm":
        budget = _env_int("ORCH_PROMPT_BUDGET", DEFAULT_BUDGET)
        return cls(root, budget)

    # ---- 单层取文 ----
    def _read(self, rel: str) -> str:
        if not rel:
            return ""
        p = (self.root / rel)
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def _l1(self, spec: StageSpec) -> str:
        return self._read(spec.prompt)

    def _l2(self, spec: StageSpec, upstream_text: str) -> str:
        head = self._read("prompts/l2-artifacts.md")
        parts = [head] if head else []
        if upstream_text:
            parts.append("## 上游产物\n" + upstream_text)
        return "\n\n".join(parts)

    def _l3(self, spec: StageSpec) -> str:
        parts = []
        for name in spec.l3:
            txt = self._read(f"prompts/knowledge/{name}")
            if txt:
                parts.append(txt)
        return "\n\n".join(parts)

    def _l4(self, spec: StageSpec) -> str:
        tpl = self._read("prompts/l4-task.md")
        goal = f"本环节 n={spec.n}｜{spec.name}｜产物 {spec.artifact}｜收口闸 {spec.gate or '无'}"
        if tpl:
            return (tpl.replace("{node.text}", goal)
                       .replace("{node.status}", "未证")
                       .replace("{node.flip_cmd}", str(spec.gate or "（无闸）")))
        return f"【这一拍】要证成的话：{goal}"

    # ---- 装配 ----
    def assemble(self, spec: StageSpec, ctx: Any = None,
                 upstream_text: str = "") -> str:
        text, _ = self._assemble(spec, upstream_text)
        return text

    def assemble_report(self, spec: StageSpec, ctx: Any = None,
                        upstream_text: str = "") -> Dict[str, Any]:
        text, report = self._assemble(spec, upstream_text)
        return {"text": text, "report": report}

    def _assemble(self, spec: StageSpec, upstream_text: str):
        essential: List[tuple] = [
            ("L0", L0_SYSTEM),
            ("L1", self._l1(spec)),
            ("L4", self._l4(spec)),
        ]
        optional: List[tuple] = [
            ("L2", self._l2(spec, upstream_text)),
            ("L3", self._l3(spec)),
        ]
        rep = AsmReport(budget=self.budget)
        rendered: List[str] = []
        used = 0

        def emit(key: str, body: str) -> None:
            nonlocal used
            block = f"\n===== {key} · {_LAYER_TITLES[key]} =====\n{body.rstrip()}\n"
            rendered.append(block)
            used += len(block)
            rep.layers[key] = len(block)

        # 先放必说项（不截断）
        for key, body in essential:
            if body and body.strip():
                emit(key, body)
            else:
                rep.omitted.append(key)
        rep.report_essential_used = used  # type: ignore[attr-defined]

        # 再按剩余预算填可选层（L2 先于 L3 截）
        remaining = self.budget - used
        for key, body in optional:
            if not body or not body.strip():
                rep.omitted.append(key)
                continue
            block_len = len(body) + len(f"\n===== {key} · {_LAYER_TITLES[key]} =====\n") + 2
            if block_len <= remaining:
                emit(key, body)
                remaining -= block_len
            else:
                keep = max(0, remaining)
                if keep > 0:
                    emit(key, body[:keep])
                    rep.truncated.append(key)
                    remaining = 0
                else:
                    rep.truncated.append(key)
                    rep.omitted.append(key)

        rep.total = used
        rep.over_budget = used > self.budget
        return "".join(rendered), rep


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default
