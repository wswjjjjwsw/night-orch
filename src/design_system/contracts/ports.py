"""orch.ports —— 应用层端口/值对象（无具体实现、无 I/O）。

依据 docs/design-system-v1-final.md §3.1：

* 公开 contracts 与 ports 先明确，再消除反向依赖与循环；
* 领域/应用规则不 import 具体执行器；dispatch/实现选择由组装层承担；
* 本模块可脱离 I/O 测试。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol, runtime_checkable

from design_system.contracts.status import (  # noqa: F401 — 再导出
    EXIT_DONE, EXIT_ENV, EXIT_JUDGE, EXIT_SHAPE, EXIT_TIMEOUT,
    ST_ABORT, ST_ENV, ST_OK, ST_REWORK)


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
    root: Any
    staging_dir: Any
    decl: Any
    client: Any
    env: Dict[str, str] = field(default_factory=dict)
    verbose: bool = False
    files: Any = None
    process: Any = None
    gate: Any = None
    executors: Dict[str, Any] = field(default_factory=dict)
    options: Dict[str, Any] = field(default_factory=dict)

    def artifact_path(self, spec: Any) -> Any:
        return self.staging_dir / spec.artifact

    def ledger_path(self) -> Any:
        return self.staging_dir / "ledger.jsonl"


@runtime_checkable
class FileOpsPort(Protocol):
    def exists(self, path: Any) -> bool: ...
    def read_text(self, path: Any) -> str: ...
    def write_text(self, path: Any, text: str) -> Any: ...
    def glob(self, base: Any, pattern: str) -> List[Any]: ...


@runtime_checkable
class ProcessRunnerPort(Protocol):
    def run(self, argv: List[str], *, cwd: Any, env: Dict[str, str],
            timeout: int) -> Any: ...


@runtime_checkable
class StageExecutor(Protocol):
    """★ 统一接口：跑一个环节，回一个结论。"""
    def run(self, spec: Any, ctx: StageContext) -> StageResult: ...


# ── L2/L3/L4 通过端口访问 I/O 与认知策略（L0 只定义形状）───────────────
@runtime_checkable
class TreePolicy(Protocol):
    """认知策略端口：L2 只调用这些方法，不知道具体策略实现。"""
    def context(self, tree: Any, node: Any, act: str, state: Dict[str, Any]) -> str: ...
    def direct_delivery(self, node: Any) -> bool: ...
    def plan_audit_enabled(self, node: Any) -> bool: ...
    def plan_audit_prompt(self, node: Any, wps: List[Any],
                          upstream: str, ctx_chars: int) -> str: ...
    def judge_for(self, node: Any, act: str) -> Dict[str, Any]: ...
    def assemble_prompt(self, role_prompt: str, context: str, act: Any,
                        ctx_budget: Any) -> str: ...


@runtime_checkable
class FactsPort(Protocol):
    def render(self) -> str: ...
    def epoch(self) -> int: ...
    def expose(self, node_id: str, act: str, epoch: int,
               facts: Any = None) -> Dict[str, Any]: ...
    def last_exposure(self, node_id: str) -> Optional[Dict[str, Any]]: ...
    def changed_since(self, epoch: int) -> List[Dict[str, Any]]: ...


@runtime_checkable
class SessionPort(Protocol):
    def setup_agent_dir(self) -> Any: ...


@runtime_checkable
class AuditPort(Protocol):
    def due(self, n: int) -> bool: ...
    def attach(self, node: Any, tree: Any, *, batch: int, brothers: Any) -> Any: ...
    def count_auditable(self, nodes: Any) -> int: ...
    def full_review(self, tree: Any) -> Dict[str, Any]: ...


@runtime_checkable
class RescuePort(Protocol):
    def on_tree_down(self, **kwargs: Any) -> Any: ...


@runtime_checkable
class LeoPort(Protocol):
    def final_review(self, stage: int, artifact_path: Any = None) -> Any: ...
    def guard_prompt_changes(self, inputs: Any) -> Any: ...


class NullFacts:
    """无事实账本时的安全空实现（只读空集，不写盘）。"""

    def render(self) -> str:
        return ""

    def epoch(self) -> int:
        return 0

    def expose(self, node_id: str, act: str, epoch: int,
               facts: Any = None) -> Dict[str, Any]:
        return {"node": node_id, "act": act, "epoch": epoch, "facts": {}}

    def last_exposure(self, node_id: str) -> Optional[Dict[str, Any]]:
        return None

    def changed_since(self, epoch: int) -> List[Dict[str, Any]]:
        return []


class NullSession:
    def setup_agent_dir(self) -> Any:
        return None


class NullAudit:
    def due(self, n: int) -> bool:
        return False

    def attach(self, node: Any, tree: Any, *, batch: int, brothers: Any) -> Any:
        return None

    def count_auditable(self, nodes: Any) -> int:
        return len(list(nodes or []))

    def full_review(self, tree: Any) -> Dict[str, Any]:
        return {"blocker": False, "blockers": []}


class BudgetExhausted(RuntimeError):
    """预算域已触顶（跨层共享异常）。"""


class NullRescue:
    def on_tree_down(self, **kwargs: Any) -> Any:
        return None


@dataclass
class TreeDownSignals:
    """「整树倒下」判定信号（§2.10 触发判据）。"""
    root_blocked: bool = False
    leaf_fail_streak: int = 0
    leaf_fail_threshold: int = 3
    env_exhausted: bool = False
    stop_requested: bool = False
    detail: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "root_blocked": self.root_blocked,
            "leaf_fail_streak": self.leaf_fail_streak,
            "leaf_fail_threshold": self.leaf_fail_threshold,
            "env_exhausted": self.env_exhausted,
            "stop_requested": self.stop_requested,
            "detail": self.detail,
        }


def whole_tree_down(signals: Any) -> Dict[str, Any]:
    """共用「整树倒下」判定：任一信号成立 ⇒ 判「确定失败会致整树倒下」。"""
    if isinstance(signals, dict):
        s = TreeDownSignals(**{k: v for k, v in signals.items()
                               if k in TreeDownSignals.__dataclass_fields__})
    else:
        s = signals
    reasons: List[str] = []
    if s.stop_requested:
        reasons.append("上层已请求停住")
    if s.root_blocked:
        reasons.append("root 的关键 spawn/merge 无法继续")
    if s.env_exhausted:
        reasons.append("环境类重试耗尽")
    if s.leaf_fail_streak >= max(1, int(s.leaf_fail_threshold)):
        reasons.append("叶子连续失败触顶（%d≥%d）"
                       % (s.leaf_fail_streak, s.leaf_fail_threshold))
    if not reasons:
        return {"down": False, "why": ""}
    why = "；".join(reasons)
    if s.detail:
        why += "；" + s.detail
    return {"down": True, "why": why}


SESSION_SEP = "::"


def session_id(run_id: str, node_id: str) -> str:
    """``<run_id>::<node_id>``（跨轮不变；纯函数，无 I/O）。"""
    rid = str(run_id or "").strip()
    nid = str(node_id or "").strip()
    if not rid or not nid:
        raise ValueError("session_id 需要非空的 run_id 与 node_id")
    return "%s%s%s" % (rid, SESSION_SEP, nid)
