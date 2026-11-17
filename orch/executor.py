"""orch.executor —— 统一执行器接口 + 唯一分派点（向后兼容再导出）。

分层的实际归属：
  * 端口/值对象在 :mod:`orch.ports`（无具体实现、无 I/O）；
  * 本模块只保留 ``dispatch``（组装层）并再导出端口，供既有调用方零改动；
  * 具体执行器（node_exec / tree_exec）只 import ports，不 import 本模块，
    因此不再形成 ``executor ↔ node_exec`` 的模块级环（§3.1）。
"""

from __future__ import annotations

from typing import Any

from orch.ports import (  # noqa: F401 — 再导出，保持既有 import 面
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
    """★ 唯一分派点：按 spec.form 选执行器（§2.4）。

    Leo 的判据「只看 YAML + prompt 就该知道用哪种形态」——
    落成代码就是这一个 dispatch + 一个 StageExecutor 协议。
    """
    from orch.decl import FORM_NODE, FORM_TREE
    if spec.form == FORM_NODE:
        from orch.node_exec import NodeExecutor
        return NodeExecutor()
    if spec.form == FORM_TREE:
        from orch.tree_exec import TreeExecutor
        return TreeExecutor()
    raise ExecutorError("认不出 form=%r（环节 n=%s）" % (spec.form, spec.n))
