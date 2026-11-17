"""orch.arb —— ★ 仲裁（arb）：环节间「冲突裁决链 + 定向回环」—— §2.11 / S7。

设计（§2.11，重写自现状 ``arb.sh`` + ``arb-apply``）：

* **冲突**：审核环节（⑧ 通篇审核 / ⑩ 忠实性审核 等）判出的 ``must_fix[]``，每条都指向一个
  **该回炉的环节号**（``stage``）；多条 may_fix 指向不同环节 ⇒ 存在「先回哪个」的冲突；
* **裁决链**：把所有目标环节号排序，得到一条从上游到下游的回环链；
* **定向回环**：回环点 = 链上**最上游**（最小环节号）的目标 —— 因为从它起重跑，会重新经过其
  下游环节，把指向下游的那些 must_fix 一并覆盖；指向更上游（不可能，已是最上游）的另作说明；
* 账落 ``staging/<req>/arbitration.jsonl``（只增）。

本模块是**纯逻辑 + 落账**：不拼 prompt、不调模型、不管排队（§2.3 编排器职责边界）。
**绝不自己裁决回边**：它只产出「定向回环点」，实际回环由 ``rerun --from <target>`` 执行
（**非全量重跑**，§2.12）。

类图（§2.15）：``Arb.resolve(conflicts) -> Decision``。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from design_system.contracts.timeutil import now_iso

__all__ = ["Conflict", "ArbDecision", "Arb"]


@dataclass
class Conflict:
    """一条冲突（通常来自某审核环节的一条 ``must_fix``）。"""
    id: str
    title: str
    target: int                     # 该回炉的环节号（must_fix.stage）
    source: Optional[int] = None    # 提这条的审核环节号（如 8 / 10）
    where: str = ""

    @classmethod
    def from_obj(cls, obj: Any, source: Optional[int] = None) -> "Conflict":
        if isinstance(obj, Conflict):
            return obj
        if not isinstance(obj, dict):
            raise ValueError(
                f"conflict 必须是对象或 Conflict，当前 {type(obj).__name__}")
        def _int_of(v: Any) -> Optional[int]:
            """把 3 / "3" / "交付层 n=10" / "stage 9" 统一成整数。

            ★ 2026-10-18 19:20 现场：leo-profile 的 must_fix 写
              `"stage": "交付层 n=10"`，`int()` 直接抛 ValueError，
              `_arbitrate` 未捕获 ⇒ 整个 orch 进程 traceback 退出（连账都没记）。
              仲裁层必须能读懂判者写的人话。
            """
            if v is None or isinstance(v, bool):
                return None
            if isinstance(v, int):
                return v
            m = re.search(r"-?\d+", str(v))
            return int(m.group()) if m else None

        tgt = obj.get("stage", obj.get("target"))
        tgt_i = _int_of(tgt)
        if tgt_i is None:
            raise ValueError(f"conflict 缺可解析的 stage/target：{obj!r}")
        src = obj.get("source", source)
        src_i: Optional[int] = _int_of(src)
        return cls(id=str(obj.get("id") or ""), title=str(obj.get("title") or ""),
                   target=tgt_i, source=src_i, where=str(obj.get("where") or ""))

    def as_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "title": self.title, "target": self.target,
                "source": self.source, "where": self.where}


@dataclass
class ArbDecision:
    """一次仲裁的结论（可打印 / 可落账）。"""
    target: Optional[int]                                   # 定向回环点；None = 无冲突
    chain: List[int] = field(default_factory=list)          # 裁决链（目标环节号，升序）
    actions: List[Dict[str, Any]] = field(default_factory=list)
    reason: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {"target": self.target, "chain": list(self.chain),
                "actions": list(self.actions), "reason": self.reason}


class Arb:
    """冲突裁决链 + 定向回环。"""

    def __init__(self, staging_dir: Any = None,
                 log_name: str = "arbitration.jsonl") -> None:
        self.staging_dir = None if staging_dir is None else Path(staging_dir)
        self.log_name = log_name

    # ── 从审核产物造 conflict 列表（⑧/⑩ 的 must_fix[]）──────────────────
    @staticmethod
    def conflicts_from_review(review_obj: Any,
                              source_stage: Optional[int] = None) -> List[Conflict]:
        """把一份审核产物（dict）里的 ``must_fix[]`` 展开成 conflict 列表。"""
        out: List[Conflict] = []
        if not isinstance(review_obj, dict):
            return out
        for item in (review_obj.get("must_fix") or []):
            try:
                out.append(Conflict.from_obj(item, source=source_stage))
            except ValueError:
                continue
        return out

    # ── 主入口 ───────────────────────────────────────────────────────────
    def resolve(self, conflicts: Iterable[Any]) -> ArbDecision:
        """裁决：排序成链 → 选最上游为目标（定向回环）→ 落账。

        ★ 为什么回环点取「最上游」：从最小环节号起重跑，会重新经过其下游环节，
          因此指向下游的那些 must_fix 会被「重跑覆盖」；反之取下游则覆盖不到上游。
        """
        norm: List[Conflict] = []
        for c in (conflicts or []):
            if isinstance(c, dict) and "stage" not in c and "target" not in c:
                continue
            try:
                norm.append(Conflict.from_obj(c))
            except ValueError:
                continue
        if not norm:
            dec = ArbDecision(target=None, chain=[], actions=[],
                              reason="无冲突（无需回环）")
            self._log(dec)
            return dec

        chain = sorted({c.target for c in norm})
        loop = chain[0]                          # ★ 定向回环点 = 最上游目标
        actions: List[Dict[str, Any]] = []
        for c in sorted(norm, key=lambda x: (x.target, x.id)):
            if c.target == loop:
                role = "回环点（本轮重做）"
            elif c.target > loop:
                role = f"由回环点 {loop} 的重跑覆盖"
            else:                                # 理论上不会发生（loop 已是 min）
                role = f"在回环点 {loop} 之前，暂不动"
            actions.append({"id": c.id, "title": c.title, "target": c.target,
                            "source": c.source, "where": c.where, "role": role})
        reason = (f"冲突 {len(norm)} 条，目标环节 {chain}；"
                  f"定向回环到最上游 {loop}（其重跑覆盖下游目标）")
        dec = ArbDecision(target=loop, chain=chain, actions=actions, reason=reason)
        self._log(dec)
        return dec

    # ── 落账 ─────────────────────────────────────────────────────────────
    def _log(self, dec: ArbDecision) -> None:
        if self.staging_dir is None:
            return
        try:
            self.staging_dir.mkdir(parents=True, exist_ok=True)
            row: Dict[str, Any] = {"event": "arb", "at": now_iso()}
            row.update(dec.as_dict())
            with (self.staging_dir / self.log_name).open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
                fh.flush()
        except Exception:  # noqa: BLE001
            pass

    def read_log(self) -> List[Dict[str, Any]]:
        """读回仲裁账（自证用）。"""
        if self.staging_dir is None:
            return []
        p = self.staging_dir / self.log_name
        if not p.exists():
            return []
        out: List[Dict[str, Any]] = []
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out
