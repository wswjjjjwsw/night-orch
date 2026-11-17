"""orch.local_patch —— 局部补丁（指定问题/范围修订，产出新产物版本）。

依据 docs/design-system-v1-final.md §7：

* 输入：目标产物版本、缺陷/前提变化、必要证据；
* 输出：新版本 + 未决项；复用仍有效的部分；
* 有界：消耗预留收束预算，不做树外无界仲裁循环；
* 审核裁决绑定新产物 digest（由调用方/交付层负责）。

本模块不含模型实现：``runner(prompt) -> text`` 由装配层注入（生产经 LLAAT）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, List, Optional

from orch.artifacts import ArtifactStore
from orch.budget import BudgetAccount, BudgetExhausted
from orch.contracts import ArtifactRef
from orch.journal import Journal

__all__ = ["PatchError", "PatchResult", "LocalPatcher"]


class PatchError(RuntimeError):
    """局部补丁无法安全执行（目标缺失 / 输出为空 / 预算触顶）。"""


@dataclass
class PatchResult:
    artifact: ArtifactRef
    unresolved: List[str] = field(default_factory=list)
    calls: int = 0


class LocalPatcher:
    def __init__(self, artifacts: ArtifactStore, journal: Journal,
                 budget: BudgetAccount,
                 runner: Callable[[str], str]) -> None:
        self.artifacts = artifacts
        self.journal = journal
        self.budget = budget
        self.runner = runner

    def patch(self, artifact_id: str, defects: List[str], *,
              evidence: str = "", max_calls: int = 1) -> PatchResult:
        target = self.artifacts.find(artifact_id)
        if target is None:
            raise PatchError("目标产物不存在：%s" % artifact_id)
        if max_calls < 1:
            raise PatchError("max_calls 必须 ≥ 1")
        current = Path(target.ref).read_text(encoding="utf-8")
        prompt = self._prompt(artifact_id, target.version, current, defects, evidence)
        calls = 0
        text = ""
        while calls < max_calls:
            if not self.budget.can_dispatch("convergence", 1):
                raise BudgetExhausted("收束预算不足，局部补丁不启动（不侵占预留）")
            self.budget.require("convergence", 1)
            calls += 1
            text = self.runner(prompt) or ""
            self.budget.charge("convergence", 1, usage_known=False)
            if text.strip():
                break
        if not text.strip():
            raise PatchError("局部补丁输出为空（不冒充成功）")
        ref = self.artifacts.seal(artifact_id, text)
        self.journal.append("Diagnostic", event="local_patch",
                            artifact=artifact_id, from_version=target.version,
                            to_version=ref.version, calls=calls)
        return PatchResult(artifact=ref, unresolved=[], calls=calls)

    @staticmethod
    def _prompt(artifact_id: str, version: int, current: str,
                defects: List[str], evidence: str) -> str:
        lines = [
            "# 局部补丁（不是整篇重写）",
            "目标产物：%s（当前版本 v%d）" % (artifact_id, version),
            "只修改下列缺陷/前提变化涉及的部分；其余仍有效的内容保持原样。",
            "不要新增无关章节，不要改变未涉及章节的口径。",
            "",
            "# 缺陷 / 前提变化",
            "\n".join("- %s" % d for d in defects) or "-（未给，按证据判断）",
        ]
        if evidence:
            lines += ["", "# 证据", evidence[:20000]]
        lines += ["", "# 当前产物正文", current[:60000],
                  "", "# 输出", "只输出修订后的完整产物正文（不要解释、不要围栏）。"]
        return "\n".join(lines)
