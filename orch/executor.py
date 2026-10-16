"""orch.executor —— 统一接口「跑一个环节」（架构文档 §2.4）。

两种形态（node / tree）通过**同一个抽象**接入 —— 编排器只认接口，不认形态。
加一种形态 = 加一个实现类（+ dispatch 一个分支），**编排器一行不改**。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol, runtime_checkable

from orch.decl import Decl, StageSpec, FORM_NODE, FORM_TREE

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
    decl: Decl
    client: Any                       # LLAAT 客户端（真：common.llaat.LlaatClient；或桩）
    env: Dict[str, str] = field(default_factory=dict)
    verbose: bool = False

    def artifact_path(self, spec: StageSpec) -> Path:
        return self.staging_dir / spec.artifact

    def ledger_path(self) -> Path:
        return self.staging_dir / "ledger.jsonl"


@runtime_checkable
class StageExecutor(Protocol):
    """★ 统一接口：跑一个环节，回一个结论。"""
    def run(self, spec: StageSpec, ctx: StageContext) -> StageResult: ...


def dispatch(spec: StageSpec, ctx: StageContext) -> StageExecutor:
    """★ 唯一分派点：按 spec.form 选执行器（§2.4）。

    Leo 的判据「只看 YAML + prompt 就该知道用哪种形态」——
    落成代码就是这一个 dispatch + 一个 StageExecutor 协议。
    """
    if spec.form == FORM_NODE:
        from orch.node_exec import NodeExecutor
        return NodeExecutor()
    if spec.form == FORM_TREE:
        from orch.tree_exec import TreeExecutor
        return TreeExecutor()
    raise ExecutorError(f"认不出 form={spec.form!r}（环节 n={spec.n}）")
