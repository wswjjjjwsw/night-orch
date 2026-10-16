"""orch.tree_exec —— form=tree 的执行器。

★ 状态：**内核（kernel/bin/tree）在 T04 才建**（架构文档 §四 T04）。
T02 阶段本执行器**明确报错、绝不静默当成功** ——
判据是「只看 YAML + prompt 就该知道形态」，但内核不在时不能假装跑通。

T04 接线时：本类的 run() 将
  取 input_globs → 组 argv（spec.tree.argv，替换 {input}/{run_id}/{frame}）
  → 起内核子进程 → 读 produces/pending → 回 StageResult。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from orch.executor import (
    EXIT_ENV, ST_ABORT, StageContext, StageResult)

if TYPE_CHECKING:                                  # 仅类型检查期，避免运行期循环 import
    from orch.decl import StageSpec


class TreeExecutor:
    """form=tree 的执行器（T04 才接内核；现在返回明确错误）。"""

    def run(self, spec: "StageSpec", ctx: StageContext) -> StageResult:
        tb = spec.tree
        if tb is None:
            # decl 已校验：form=tree ⇒ tree 非空；这里只是防御性兜底
            return StageResult(status=ST_ABORT, artifact=None, exit_class=EXIT_ENV,
                               notes=f"环节 n={spec.n} form=tree 但无 tree 绑定（decl 异常）")
        exe = (ctx.root / tb.executor)
        notes = (f"form=tree 的内核执行器尚未接线（T04）：需要 {exe}；"
                 f"环节 n={spec.n}（{spec.name}）无法执行。绝不当成功。")
        # receipts 里带上「本来要跑的 argv」，便于 T04 接线时对齐
        return StageResult(status=ST_ABORT, artifact=None, exit_class=EXIT_ENV,
                           notes=notes, receipts=[{
                               "executor": str(exe),
                               "argv": list(tb.argv),
                               "run_dir": tb.run_dir,
                               "produces": tb.produces,
                               "pending": tb.pending,
                               "wired": False,
                           }])
