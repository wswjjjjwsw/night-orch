"""tests.conftest —— 测试进程的默认环境（仅 Python 侧，不改生产启动器）。

★ ORCH_REQUIRE_INPUTS=0（2026-10-19）
  生产口径：环节声明了 ``@req`` 但 ``REQ/<req_id>.md`` 不在 ⇒ **不调模型**，
  直接判「形状不合 / 需人」（node_exec._missing_required_inputs）。

  但单元测试大量**直接构造** NodeExecutor / Orchestrator，用的是 ``req-<uuid>``
  这类合成 id，仓库里当然没有对应的 REQ 文件 —— 那是测试夹具的简化，不是
  被守的现场。故测试进程默认关掉这个前置检查；需要验守卫的用例自行
  patch ``ORCH_REQUIRE_INPUTS=1``（见 tests/test_node_exec_claude.py）。
"""
from __future__ import annotations

import os

os.environ.setdefault("ORCH_REQUIRE_INPUTS", "0")
