"""orchestration.stages.executor —— 统一执行器接口 + 唯一分派点（L4，零 I/O）。"""

from __future__ import annotations

from typing import Any

from design_system.contracts.ports import (  # noqa: F401 — 再导出
    EXIT_DONE, EXIT_ENV, EXIT_JUDGE, EXIT_SHAPE, EXIT_TIMEOUT,
    ST_ABORT, ST_ENV, ST_OK, ST_REWORK,
    ExecutorError, StageContext, StageExecutor, StageResult)

__all__ = [
    "EXIT_DONE", "EXIT_ENV", "EXIT_JUDGE", "EXIT_SHAPE", "EXIT_TIMEOUT",
    "ST_ABORT", "ST_ENV", "ST_OK", "ST_REWORK",
    "ExecutorError", "StageContext", "StageExecutor", "StageResult",
    "dispatch",
]


def dispatch(spec: Any, ctx: StageContext) -> StageExecutor:
    """按 spec.form 从 L5 注入的执行器表里取实现（L4 不 import 具体实现）。"""
    executors = getattr(ctx, "executors", None) or {}
    ex = executors.get(spec.form)
    if ex is None:
        raise ExecutorError(
            "form=%r 的执行器未装配（L5 需注入 node/tree 执行器）" % spec.form)
    return ex
