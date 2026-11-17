"""orch.contracts —— 公开能力合同 v1（DesignRequest / DesignResult / 状态枚举）。

设计依据：docs/design-system-v1-final.md §4（对外合同、状态和结果）。

本模块**只有数据形状与机械校验**：不读文件、不发网络、不 import 具体实现。
字段名按 v1 冻结；旧版本不匹配直接报错，不做协商（§4）。

两维状态：
  * 执行：READY / RUNNING / WAITING / FINISHED
  * 交付：VERIFIED / DEGRADED / FAILED（只在正式闭合后有值）

退出码（transport）只表示调用/传输状况，不代替交付状态；交付状态只在本合同的
``delivery`` 字段表达（§4）。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

CONTRACT_VERSION = "design.v1"

# ── 执行状态 ──────────────────────────────────────────────────────────────
EXEC_READY = "READY"
EXEC_RUNNING = "RUNNING"
EXEC_WAITING = "WAITING"
EXEC_FINISHED = "FINISHED"
EXEC_STATES = (EXEC_READY, EXEC_RUNNING, EXEC_WAITING, EXEC_FINISHED)

# ── 交付状态（只在 RunClosed 后出现）────────────────────────────────────
DELIVERY_VERIFIED = "VERIFIED"
DELIVERY_DEGRADED = "DEGRADED"
DELIVERY_FAILED = "FAILED"
DELIVERY_STATES = (DELIVERY_VERIFIED, DELIVERY_DEGRADED, DELIVERY_FAILED)

# DesignRequest.params 白名单（请求层只能选这些；其余由部署配置决定）
ALLOWED_PARAMS = frozenset({
    "budget_exploration_calls",
    "budget_convergence_calls",
    "nodes_max",
    "max_beats",
    "max_solve_leaves",
    "max_probe_leaves",
    "max_review_rounds",
    "max_rework",
})


class ContractError(ValueError):
    """合同用法错误（版本不匹配 / 字段缺失 / 取值非法）。"""


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _canonical(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True)
class DesignRequest:
    """一次设计请求（不可变）。

    * ``request_id`` 是调用方稳定 ID：同 ID 同内容必须返回原 run；
      同 ID 不同内容明确冲突（§4）。
    * ``materials`` 是材料引用列表（路径或公开 URL），不是材料正文。
    * ``params`` 只能使用 :data:`ALLOWED_PARAMS` 白名单；实际生效值由 deploy
      配置 + 请求参数合并后冻结进 run，不在运行中重新读取漂移配置（§10）。
    """

    request_id: str
    goal: str
    contract_version: str = CONTRACT_VERSION
    materials: List[str] = field(default_factory=list)
    delivery_requirements: List[str] = field(default_factory=list)
    params: Dict[str, Any] = field(default_factory=dict)
    supersedes: str = ""

    def validate(self) -> None:
        if self.contract_version != CONTRACT_VERSION:
            raise ContractError(
                "合同版本不匹配：请求 %r，服务 %r（v1 不协商）"
                % (self.contract_version, CONTRACT_VERSION))
        if not isinstance(self.request_id, str) or not self.request_id.strip():
            raise ContractError("request_id 必须是非空字符串")
        if not isinstance(self.goal, str) or not self.goal.strip():
            raise ContractError("goal 必须是非空字符串")
        if not isinstance(self.materials, list) or not all(
                isinstance(x, str) and x.strip() for x in self.materials):
            raise ContractError("materials 必须是字符串数组")
        if not isinstance(self.delivery_requirements, list) or not all(
                isinstance(x, str) for x in self.delivery_requirements):
            raise ContractError("delivery_requirements 必须是字符串数组")
        if not isinstance(self.params, dict):
            raise ContractError("params 必须是对象")
        bad = sorted(set(self.params) - ALLOWED_PARAMS)
        if bad:
            raise ContractError("params 含白名单外键：%s（允许：%s）"
                                % (bad, sorted(ALLOWED_PARAMS)))
        if not isinstance(self.supersedes, str):
            raise ContractError("supersedes 必须是字符串")

    def to_obj(self) -> Dict[str, Any]:
        return {
            "contract_version": self.contract_version,
            "request_id": self.request_id,
            "goal": self.goal,
            "materials": list(self.materials),
            "delivery_requirements": list(self.delivery_requirements),
            "params": dict(self.params),
            "supersedes": self.supersedes,
        }

    @classmethod
    def from_obj(cls, obj: Any) -> "DesignRequest":
        if not isinstance(obj, dict):
            raise ContractError("DesignRequest 必须是 JSON 对象")
        try:
            req = cls(
                request_id=str(obj.get("request_id") or ""),
                goal=str(obj.get("goal") or ""),
                contract_version=str(obj.get("contract_version") or ""),
                materials=list(obj.get("materials") or []),
                delivery_requirements=list(obj.get("delivery_requirements") or []),
                params=dict(obj.get("params") or {}),
                supersedes=str(obj.get("supersedes") or ""),
            )
        except (TypeError, ValueError) as exc:
            raise ContractError("DesignRequest 字段类型错误：%s" % exc) from exc
        req.validate()
        return req

    def digest(self) -> str:
        """请求内容 digest（request_id 参与；用于同 ID 冲突判定）。"""
        return _sha256_text(_canonical(self.to_obj()))


@dataclass(frozen=True)
class ArtifactRef:
    """一个已封存产物（不可变 blob）。"""

    id: str
    digest: str
    ref: str
    version: int = 1
    bytes: int = 0

    def to_obj(self) -> Dict[str, Any]:
        return {"id": self.id, "digest": self.digest, "ref": self.ref,
                "version": self.version, "bytes": self.bytes}

    @classmethod
    def from_obj(cls, obj: Any) -> "ArtifactRef":
        if not isinstance(obj, dict):
            raise ContractError("ArtifactRef 必须是对象")
        return cls(id=str(obj.get("id") or ""),
                   digest=str(obj.get("digest") or ""),
                   ref=str(obj.get("ref") or ""),
                   version=int(obj.get("version") or 1),
                   bytes=int(obj.get("bytes") or 0))


@dataclass(frozen=True)
class Manifest:
    """产物清单（状态只引用已封存版本）。"""

    version: int = 0
    artifacts: List[ArtifactRef] = field(default_factory=list)

    def to_obj(self) -> Dict[str, Any]:
        return {"version": int(self.version),
                "artifacts": [a.to_obj() for a in self.artifacts]}

    @classmethod
    def from_obj(cls, obj: Any) -> "Manifest":
        if not isinstance(obj, dict):
            raise ContractError("Manifest 必须是对象")
        arts = [ArtifactRef.from_obj(x) for x in (obj.get("artifacts") or [])]
        return cls(version=int(obj.get("version") or 0), artifacts=arts)


@dataclass(frozen=True)
class OpenItem:
    """未决事项（阻塞与否必须显式）。"""

    claim_or_question: str
    blocking: bool = False
    reason: str = ""
    state: str = "open"

    def to_obj(self) -> Dict[str, Any]:
        return {"claim_or_question": self.claim_or_question,
                "blocking": bool(self.blocking), "reason": self.reason,
                "state": self.state}

    @classmethod
    def from_obj(cls, obj: Any) -> "OpenItem":
        if not isinstance(obj, dict):
            raise ContractError("OpenItem 必须是对象")
        return cls(claim_or_question=str(obj.get("claim_or_question") or ""),
                   blocking=bool(obj.get("blocking")),
                   reason=str(obj.get("reason") or ""),
                   state=str(obj.get("state") or "open"))


@dataclass(frozen=True)
class ReviewRef:
    """审核裁决（绑定具体产物版本）。"""

    artifact_version: int
    digest: str
    verdict: str
    reference: str = ""

    def to_obj(self) -> Dict[str, Any]:
        return {"artifact_version": self.artifact_version,
                "digest": self.digest, "verdict": self.verdict,
                "reference": self.reference}

    @classmethod
    def from_obj(cls, obj: Any) -> "ReviewRef":
        if not isinstance(obj, dict):
            raise ContractError("ReviewRef 必须是对象")
        return cls(artifact_version=int(obj.get("artifact_version") or 0),
                   digest=str(obj.get("digest") or ""),
                   verdict=str(obj.get("verdict") or ""),
                   reference=str(obj.get("reference") or ""))


@dataclass
class DesignResult:
    """status(run_id) 的公开结果；字段名按 v1 冻结。"""

    run_id: str
    contract_version: str = CONTRACT_VERSION
    execution: str = EXEC_READY
    delivery: Optional[str] = None
    outcome: str = ""
    cause: str = ""
    waiting_on: Optional[Dict[str, Any]] = None
    manifest: Optional[Manifest] = None
    open_items: List[OpenItem] = field(default_factory=list)
    review: Optional[ReviewRef] = None
    budget: Dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        if self.execution not in EXEC_STATES:
            raise ContractError("execution 非法：%r" % self.execution)
        if self.delivery is not None and self.delivery not in DELIVERY_STATES:
            raise ContractError("delivery 非法：%r" % self.delivery)
        if self.execution == EXEC_WAITING and not self.waiting_on:
            raise ContractError("WAITING 必须说明等待谁或什么")
        if self.delivery is not None and self.execution != EXEC_FINISHED:
            raise ContractError("交付状态只在 FINISHED 后给出")

    def to_obj(self) -> Dict[str, Any]:
        self.validate()
        obj: Dict[str, Any] = {
            "run_id": self.run_id,
            "contract_version": self.contract_version,
            "execution": self.execution,
            "delivery": self.delivery,
            "outcome": self.outcome,
            "cause": self.cause,
            "open_items": [x.to_obj() for x in self.open_items],
            "budget": dict(self.budget),
        }
        if self.waiting_on is not None:
            obj["waiting_on"] = dict(self.waiting_on)
        if self.manifest is not None:
            obj["manifest"] = self.manifest.to_obj()
        if self.review is not None:
            obj["review"] = self.review.to_obj()
        return obj

    @classmethod
    def from_obj(cls, obj: Any) -> "DesignResult":
        if not isinstance(obj, dict):
            raise ContractError("DesignResult 必须是对象")
        res = cls(
            run_id=str(obj.get("run_id") or ""),
            contract_version=str(obj.get("contract_version") or CONTRACT_VERSION),
            execution=str(obj.get("execution") or EXEC_READY),
            delivery=(str(obj["delivery"]) if obj.get("delivery") else None),
            outcome=str(obj.get("outcome") or ""),
            cause=str(obj.get("cause") or ""),
            waiting_on=(dict(obj["waiting_on"]) if isinstance(obj.get("waiting_on"), dict) else None),
            manifest=(Manifest.from_obj(obj["manifest"]) if isinstance(obj.get("manifest"), dict) else None),
            open_items=[OpenItem.from_obj(x) for x in (obj.get("open_items") or [])],
            review=(ReviewRef.from_obj(obj["review"]) if isinstance(obj.get("review"), dict) else None),
            budget=dict(obj.get("budget") or {}),
        )
        res.validate()
        return res
