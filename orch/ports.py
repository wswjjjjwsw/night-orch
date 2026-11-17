"""orch.ports —— 应用层端口/值对象（无具体实现、无 I/O）。

依据 docs/design-system-v1-final.md §3.1：

* 公开 contracts 与 ports 先明确，再消除反向依赖与循环；
* 领域/应用规则不 import 具体执行器；dispatch/实现选择由组装层承担；
* 本模块可脱离 I/O 测试。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol, runtime_checkable

# ---- StageResult.status（§2.3 case 分支）----
ST_OK = "ok"          # 收口通过（推进 N）
ST_REWORK = "rework"  # 收口闸打回 / 形状不合 ⇒ 该轮不算数（不推进 N）
ST_ENV = "env"        # 环境类失败（退避重试；耗尽 ⇒ 救火 hook）
ST_ABORT = "abort"    # 硬停（不可重试：撞墙 / 环境不可用）

# ---- exit_class 五值（§2.9，外层与内核同口径）----
EXIT_DONE = "完成"
EXIT_JUDGE = "判据不过"
EXIT_SHAPE = "形状不合"
EXIT_TIMEOUT = "超时"
EXIT_ENV = "环境"


class ExecutorError(RuntimeError):
    """执行器装配 / 分派错误（用法层）。"""


@dataclass
class StageResult:
    """统一返回（§2.4）。"""
    status: str
    artifact: Optional[str] = None
    exit_class: str = EXIT_DONE
    notes: str = ""
    receipts: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status == ST_OK


@dataclass
class StageContext:
    """跑一个环节所需的全部上下文。"""
    req_id: str
    root: Path
    staging_dir: Path
    decl: Any                       # Decl（避免 ports 反向依赖 decl 的类型）
    client: Any                     # LLAAT 客户端（真：common.llaat.LlaatClient；或桩）
    env: Dict[str, str] = field(default_factory=dict)
    verbose: bool = False

    def artifact_path(self, spec: Any) -> Path:
        return self.staging_dir / spec.artifact

    def ledger_path(self) -> Path:
        return self.staging_dir / "ledger.jsonl"


@runtime_checkable
class StageExecutor(Protocol):
    """★ 统一接口：跑一个环节，回一个结论。"""
    def run(self, spec: Any, ctx: StageContext) -> StageResult: ...
