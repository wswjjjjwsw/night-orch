"""orch.promptasm —— prompt 五层装配（L0..L4，默认预算 ≤4000 字）。

分层（架构文档 §5.2 P3；预算 4000 是预估、实测后调）：
  L0 系统框     —— 本流水线的系统级约束（内置常量，与环节无关）
  L1 环节骨架   —— spec.prompt（prompts/xx.md）
  L2 已有材料   —— prompts/l2-artifacts.md + 上游产物（调用方按需传入）
  L3 知识层     —— spec.l3（prompts/orchestration/knowledge/*.md）
  L4 这一拍     —— prompts/l4-task.md 模板 + 本环节的「要证成的话」

预算策略（★ 说明「为什么这么判」）：
  L0 / L1 / L4 是「必须说清的」⇒ **永不截断**；L2 / L3 是可选材料 ⇒
  先按剩余预算填充，超了就截断（L2 先于 L3 截），并在报告里标 truncated。
  若连 L0+L1+L4 都超预算，仍然原样返回（不能为了凑数丢掉必说项），只记 over_budget。

本模块只拼文本：不判内容、不管排队、不调模型。
"""
from __future__ import annotations

import os
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from design_system.contracts.stages import IO_BALANCED, IO_READ, IO_WRITE, StageSpec
from design_system.contracts.ports import StageContext

DEFAULT_BUDGET = 6000

# L0 系统框（内置常量；stage 无关）
L0_SYSTEM = """【系统框 L0】
你是这条「十二环节设计流水线」里的一拍。你没有跨会话记忆，看不到别的会话；
你对本条需求的全部了解，只有下面这些材料里写的东西。
你只做一件事：按 L1 规定的**证据形式**（A 真命令原样输出 / B 材料原文引文）
把这一拍要证成的东西证成或否掉，并交出 L4 指定的产物。
转述、概括、预期值不算证据；只读边界：绝不改动被审对象。
交付方式：把**完整产物正文**作为**最后一条回复**直接输出（驱动器会落盘到 L4 指定的文件）。
本拍可能**没有任何工具**；没有工具时只回复正文，不要尝试调用工具（调用不存在的工具只会耗掉回合）。
若你有 write 工具，也可以直接写文件；但**直接回复正文是首选**。
只做分析、不交产物 = 这一拍白跑。
"""

# ---- 输入/输出形态 → 给 agent 的取读策略提示（owner 2026-10-17 定）----
# 这不是「提醒它快点」，是**读法纪律**：读重的环节最容易一次性把上游大文件全量读进来，
# 而本机 8091 的总上下文只有 26K（--dflash-max-ctx），一次全量读就撞顶、整拍重来。
IO_HINTS = {
    IO_READ: ("这一拍是 **读重写轻**：你要读的东西远多于要写的。"
              "先用 `grep -n` 找到相关行，再 `read --offset N --limit M` 取那一段；"
              "**不要把大文件整篇拉进来** —— 撞上 26K 上下文这一拍就白跑。"),
    IO_WRITE: ("这一拍是 **写重读少**：证据读够就动手写，别反复读同一段、别读到饱和为止。"
               "这一拍的价值在产出，不在阅读量。"),
    IO_BALANCED: ("这一拍 **读写都重**：取证要别人能复核、产物要写全，两头都不能省。"
                  "读仍然按段读，不要通读全文。"),
}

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
            txt = self._read(f"prompts/orchestration/knowledge/{name}")
            if txt:
                parts.append(txt)
        return "\n\n".join(parts)

    def _l4(self, spec: StageSpec) -> str:
        tpl = self._read("prompts/l4-task.md")
        goal = f"本环节 n={spec.n}｜{spec.name}｜产物 {spec.artifact}｜收口闸 {spec.gate or '无'}"
        # ★ 输入/输出形态（stages.yaml 的 io:）：声明了才渲染，没声明不多花一个字
        hint = IO_HINTS.get(spec.io or "")
        if hint:
            goal = f"{goal}｜形态 {spec.io}"
        if tpl:
            text = (tpl.replace("{node.text}", goal)
                       .replace("{node.artifact}", spec.artifact)
                       .replace("{node.status}", "文件可能已预置 ORCH-SEED 骨架")
                       .replace("{node.flip_cmd}", self._flip_cmd(spec)))
        else:
            text = f"【这一拍】要交的产物：{goal}"
        if hint:
            text = text.rstrip() + f"\n\n## 这一拍的形态（{spec.io}）\n\n{hint}\n"
        return text

    @staticmethod
    def _flip_cmd(spec: StageSpec) -> str:
        """L4 里的自检命令：**输出必须自解释**。

        ★ 2026-10-18 修（doc 91 的老坑，今晚又踩了一次）：
          旧实现是 `test -s <产物>` —— 文件不存在时只回一个空输出 + exit 1，
          模型读不出「命令跑不动」和「我要证明的东西不存在」的区别，
          于是把「还没写」当成「结论是空」，继续满世界取证，42 次提交全卡在 n=0。
          现在命令自己把三种状态说出来：还没落盘 / 仍是骨架 / 已落盘 N 行。
        """
        if not spec.artifact:
            return "ls -l ."
        a = shlex.quote(str(spec.artifact))
        return (
            "if [ -s %s ]; then "
            "if grep -q 'ORCH-SEED' %s 2>/dev/null; then "
            "echo '仍是骨架（未完成，必须整篇覆盖）'; "
            "else echo \"已落盘：$(wc -c < %s) 字节 / $(wc -l < %s) 行\"; fi; "
            "else echo '还没落盘（这是未完成，不是结论）'; fi"
        ) % (a, a, a, a)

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
        # ★ 读重环节（text 模式要装上游全文）放宽到 22K 字；其余仍按 env 预算。
        budget = self.budget
        # 只对**生产默认预算**按 io 放宽；tests / 调用方显式给了小预算时不动它
        # （test_promptasm 用 4000/8000/600/10 验证截断行为）。
        if self.budget == DEFAULT_BUDGET:
            if getattr(spec, "io", "") == "read-heavy":
                budget = max(budget, 40000)
            elif getattr(spec, "io", "") == "write-heavy":
                budget = max(budget, 10500)
        rep = AsmReport(budget=budget)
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
        remaining = budget - used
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
        rep.over_budget = used > budget
        return "".join(rendered), rep


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default
