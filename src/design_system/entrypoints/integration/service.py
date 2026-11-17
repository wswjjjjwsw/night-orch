"""orch.service —— Design Capability 公开入口（submit / status / advance）。

依据 docs/design-system-v1-final.md §4 / §8 / §10：

* 最小公开面：``submit(DesignRequest)`` 与 ``status(run_id)``；
  ``advance`` 只供设计 worker（内部推进/恢复）；
* 同 request_id 同请求幂等（并发也只有一个 run）；内容不同明确冲突；
* 运行固定 release/配置/策略 digest；配置漂移时**拒绝恢复**而不是静默用新配置；
* 大文件通过 status 给出的公开 artifact 引用读取，不需要探测目录；
* 交付状态只在正式闭合（RunClosed）后给出，退出码不代替交付状态。

本模块是应用层：组合 journal / artifacts / budget / orchestrator，不实现领域规则。
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from design_system.infrastructure.storage.artifacts import ArtifactStore
from design_system.infrastructure.journal.budget_account import BudgetAccount, BudgetLimits
from design_system.contracts.design import (
    CONTRACT_VERSION, DELIVERY_DEGRADED, DELIVERY_FAILED, DELIVERY_VERIFIED,
    EXEC_FINISHED, EXEC_READY, EXEC_RUNNING, EXEC_WAITING, DesignRequest,
    DesignResult, Manifest, OpenItem, ReviewRef, ArtifactRef)
from design_system.contracts.stages import Decl
from design_system.infrastructure.journal.run_journal import Journal, JournalError, JournalLockBusy, fold_state
from design_system.infrastructure.journal.stage_ledger import EV_STAGE_VERIFIED, Ledger, ST_VERIFIED
from design_system.orchestration.stages.orchestrator import RC_ENV, RC_NEED_HUMAN, RC_OK, RC_USAGE, RC_WALL, Orchestrator, OrchConfig
from design_system.infrastructure.storage.paths import ENV_KEY as STAGING_ENV

__all__ = ["ServiceError", "RunNotFound", "DesignService"]

from design_system import REPO_ROOT as ROOT
from design_system.infrastructure.storage.stages_loader import load_stages


class ServiceError(RuntimeError):
    """公开入口用法/环境错误（不是交付状态）。"""


class RunNotFound(KeyError):
    """run_id 不存在。"""


@dataclass
class ServiceConfig:
    workspace: Path
    repo_root: Path = ROOT
    stages_path: Optional[Path] = None
    verbose: bool = False


class DesignService:
    """设计能力服务（单机、同步推进；无可消费终态不宣告完成）。"""

    def __init__(self, config: ServiceConfig, client: Any, *,
                 orch_config: Optional[OrchConfig] = None,
                 leo: Any = None, rescue: Any = None, arb: Any = None,
                 client_factory: Optional[Callable[[], Any]] = None) -> None:
        self.config = config
        self.workspace = Path(config.workspace)
        self.runs_root = self.workspace / "design-runs"
        self.requests_root = self.workspace / "requests"
        self.repo_root = Path(config.repo_root)
        self.stages_path = Path(config.stages_path or (self.repo_root / "config" / "stages.yaml"))
        self.client = client
        self.client_factory = client_factory
        self.orch_config = orch_config or OrchConfig()
        self.orch_config.verbose = self.orch_config.verbose or config.verbose
        self.orch_options: Dict[str, Any] = {}
        from design_system.infrastructure.execution.gate import Gate
        Gate.strict_deliver = str(os.environ.get("ORCH_STRICT_DELIVER", "0")).lower() in (
            "1", "true", "yes", "on")
        self.leo = leo
        self.rescue = rescue
        self.arb = arb
        # 延迟 import，避免 contracts/journal 与 registry 的循环依赖
        from design_system.infrastructure.storage.registry import RequestRegistry
        self.registry = RequestRegistry(self.requests_root)

    # ── 公开入口 ─────────────────────────────────────────────────────────
    def submit(self, request: DesignRequest, *, advance: bool = True) -> DesignResult:
        """登记并（默认）推进一次设计请求；返回公开状态。"""
        request.validate()
        run_id = self._run_id_for(request)
        effective_id, created = self.registry.register(request, run_id)
        run_dir = self.runs_root / effective_id
        if created or not run_dir.exists():
            self._ensure_run_dir(request, effective_id)
        if advance and created:
            return self.advance(effective_id)
        return self.status(effective_id)

    def status(self, run_id: str) -> DesignResult:
        """读公开状态；不嗅探私有文件、不解析 stdout。"""
        run_dir = self.runs_root / run_id
        if not run_dir.exists():
            raise RunNotFound("run 不存在：%s" % run_id)
        journal = Journal(run_dir, run_id)
        try:
            events = journal.read()
        except JournalError as exc:
            return DesignResult(
                run_id=run_id, execution=EXEC_WAITING,
                waiting_on={"kind": "operator",
                            "detail": "journal 损坏，需人工处理：%s" % str(exc)[:200]},
                cause=str(exc)[:300],
                open_items=[OpenItem("journal 损坏：" + str(exc)[:200],
                                     blocking=True, reason="journal_corrupt")])
        st = fold_state(events)
        req = self._load_request(run_dir)
        limits = BudgetLimits.from_params(req.params if req else None)
        budget = BudgetAccount(journal, limits).view() if req else {}
        close = st.get("close")
        if close:
            return self._result_from_close(run_id, close, st, budget)
        # 未闭合：判断是否有活跃写者（flock 可判定）
        if self._writer_alive(journal):
            execution = EXEC_RUNNING
            waiting = None
        elif not events:
            execution = EXEC_READY
            waiting = None
        else:
            execution = EXEC_WAITING
            waiting = {"kind": "worker",
                       "detail": "run 未闭合（进程退出/中断）；可 advance 恢复"}
        return DesignResult(
            run_id=run_id, execution=execution, waiting_on=waiting,
            cause=str(st.get("cause") or ""),
            open_items=[OpenItem.from_obj(x) for x in (st.get("open_items") or [])],
            budget=budget)

    def advance(self, run_id: str, *, max_stages: Optional[int] = None) -> DesignResult:
        """内部推进/恢复（只供设计 worker）。"""
        run_dir = self.runs_root / run_id
        if not run_dir.exists():
            raise RunNotFound("run 不存在：%s" % run_id)
        request = self._load_request(run_dir)
        if request is None:
            raise ServiceError("run %s 缺 request.json（无法恢复）" % run_id)
        self._verify_config(run_dir, request)
        with Journal.writer(run_dir, run_id) as journal:
            st = fold_state(journal.read())
            if st.get("close"):
                return self.status(run_id)
            if not st.get("started"):
                journal.append("RunStarted", request=request.to_obj(),
                               request_digest=request.digest(),
                               contract_version=CONTRACT_VERSION,
                               release_sha=self._release_sha(),
                               config_digest=self._config_digest(run_dir))
            artifacts = ArtifactStore(run_dir, journal)
            limits = BudgetLimits.from_params(request.params)
            budget = BudgetAccount(journal, limits)
            ledger = Ledger.at(run_dir / "ledger.jsonl")
            self._reconcile(journal, ledger, artifacts, run_dir)
            orch = self._build_orchestrator(run_dir, request, journal, artifacts, budget)
            rc = self._run(orch, run_id, max_stages=max_stages)
            return self._close_or_wait(run_dir, request, journal, artifacts,
                                       budget, rc, orch)

    # ── 内部：run 目录 / 配置冻结 ────────────────────────────────────────
    @staticmethod
    def _run_id_for(request: DesignRequest) -> str:
        digest = request.digest()
        return "run-%s-%s" % (time.strftime("%Y%m%d%H%M%S"), digest[:8])

    def _ensure_run_dir(self, request: DesignRequest, run_id: str) -> Path:
        run_dir = self.runs_root / run_id
        (run_dir / "REQ").mkdir(parents=True, exist_ok=True)
        (run_dir / "config").mkdir(parents=True, exist_ok=True)
        req_path = run_dir / "request.json"
        payload = json.dumps(request.to_obj(), ensure_ascii=False, indent=2) + "\n"
        if req_path.exists():
            existing = req_path.read_text(encoding="utf-8")
            if hashlib.sha256(existing.encode()).hexdigest() != hashlib.sha256(
                    payload.encode()).hexdigest():
                raise ServiceError("run %s 的 request.json 与请求不一致（拒绝覆盖）" % run_id)
        else:
            self._atomic_write(req_path, payload)
        # 逐单需求：首行 = 目标本体（REQ 约定的白名单覆盖指令之外全部忽略）
        self._atomic_write(run_dir / "REQ" / ("%s.md" % run_id), self._req_text(request))
        # 配置冻结：stages/role 复制 + 全部 prompt digest
        self._freeze_config(run_dir)
        return run_dir

    @staticmethod
    def _req_text(request: DesignRequest) -> str:
        lines = [request.goal, ""]
        if request.materials:
            lines.append("## materials")
            lines += ["- %s" % m for m in request.materials]
            lines.append("")
        if request.delivery_requirements:
            lines.append("## delivery_requirements")
            lines += ["- %s" % d for d in request.delivery_requirements]
            lines.append("")
        return "\n".join(lines)

    def _config_sources(self) -> List[Path]:
        files: List[Path] = [self.stages_path,
                             self.repo_root / "config" / "roles.yaml"]
        for base in (self.repo_root / "prompts", self.repo_root / "kernel" / "prompts"):
            if base.exists():
                files += sorted([p for p in base.rglob("*.md") if p.is_file()])
        return [p for p in files if p.exists()]

    def _freeze_config(self, run_dir: Path) -> None:
        snap: Dict[str, Any] = {"contract_version": CONTRACT_VERSION,
                                "stages": str(self.stages_path),
                                "files": {}}
        for p in self._config_sources():
            if p == self.stages_path:
                key = "@stages"
            else:
                try:
                    key = str(p.relative_to(self.repo_root))
                except ValueError:
                    key = str(p)
            snap["files"][key] = self._sha_file(p)
        self._atomic_write(run_dir / "config" / "snapshot.json",
                           json.dumps(snap, ensure_ascii=False, indent=2) + "\n")
        # 冻结流程与角色两个真源的实际副本
        for src, name in ((self.stages_path, "stages.yaml"),
                          (self.repo_root / "config" / "roles.yaml", "role.yaml")):
            if src.exists():
                (run_dir / "config" / name).write_text(
                    src.read_text(encoding="utf-8"), encoding="utf-8")
        self._atomic_write(run_dir / "config" / "release.json",
                           json.dumps({"release_sha": self._release_sha(),
                                       "python": "%s.%s.%s" % tuple(
                                           list(__import__("sys").version_info)[:3])},
                                      ensure_ascii=False, indent=2) + "\n")

    def _verify_config(self, run_dir: Path, request: DesignRequest) -> None:
        snap_path = run_dir / "config" / "snapshot.json"
        if not snap_path.exists():
            return
        try:
            snap = json.loads(snap_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ServiceError("配置快照损坏：%s" % exc) from exc
        drift = []
        for key, digest in (snap.get("files") or {}).items():
            if key == "@stages":
                p = self.stages_path
            elif key.startswith("/"):
                p = Path(key)
            else:
                p = self.repo_root / key
            if not p.exists() or self._sha_file(p) != digest:
                drift.append(key)
        if drift:
            raise ServiceError(
                "全局配置已漂移，拒绝在不一致配置下恢复 run（§10）：%s" % drift[:8])

    def _config_digest(self, run_dir: Path) -> str:
        p = run_dir / "config" / "snapshot.json"
        return self._sha_file(p) if p.exists() else ""

    @staticmethod
    def _release_sha() -> str:
        """当前 release 标识（git HEAD；取不到时用空串，不假装有版本）。"""
        try:
            import subprocess
            out = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True,
                                 text=True, timeout=5)
            return out.stdout.strip() if out.returncode == 0 else ""
        except (OSError, ValueError):
            return ""

    # ── 内部：编排 ───────────────────────────────────────────────────────
    def _build_orchestrator(self, run_dir: Path, request: DesignRequest,
                            journal: Journal, artifacts: ArtifactStore,
                            budget: BudgetAccount) -> Orchestrator:
        from design_system.infrastructure.storage.files import LocalFiles
        from design_system.infrastructure.process.runner import LocalProcessRunner
        from design_system.infrastructure.storage.req import Req
        from design_system.infrastructure.journal.stage_ledger import Ledger
        from design_system.infrastructure.execution.claude import ClaudeLauncher
        from design_system.infrastructure.execution.leo import (
            DirectPiLeoRunner, Leo, LlaatLeoRunner, collect_prompt_inputs)
        from design_system.infrastructure.storage.arbitration import Arb
        from design_system.infrastructure.process.stage_rescue import StageRescue
        from design_system.infrastructure.execution.gate import Gate
        from design_system.infrastructure.execution.node_exec import NodeExecutor
        from design_system.infrastructure.execution.tree_exec import TreeExecutor

        frozen_stages = run_dir / "config" / "stages.yaml"
        decl_path = frozen_stages if frozen_stages.exists() else self.stages_path
        decl = load_stages(str(decl_path))
        client = self.client_factory() if self.client_factory else self.client
        leo_factory = None if self.leo is not None else (
            lambda st: Leo(st, runner=LlaatLeoRunner(
                client, fallback=DirectPiLeoRunner())))
        arb_factory = None if self.arb is not None else (lambda st: Arb(st))
        rescue_factory = None if self.rescue is not None else (
            lambda st: StageRescue(st, launcher=ClaudeLauncher()))
        return Orchestrator(
            decl, self.repo_root, client, self.orch_config,
            leo=self.leo, rescue=self.rescue, arb=self.arb,
            leo_factory=leo_factory, arb_factory=arb_factory,
            rescue_factory=rescue_factory,
            req_dir=run_dir / "REQ", journal=journal, artifacts=artifacts,
            budget=budget, run_id=run_dir.name,
            prompt_inputs_provider=collect_prompt_inputs,
            files=LocalFiles(), process=LocalProcessRunner(), gate=Gate,
            ledger_factory=lambda p: Ledger.at(p),
            req_loader=lambda rid, req_dir: Req.load(
                self.repo_root, rid, req_dir=req_dir),
            staging_resolver=lambda rid: self._ensure_staging(rid),
            executors={"node": NodeExecutor(), "tree": TreeExecutor()},
            options=dict(self.orch_options))

    def _ensure_staging(self, req_id: str) -> Path:
        p = self.runs_root / req_id
        p.mkdir(parents=True, exist_ok=True)
        return p

    def _run(self, orch: Orchestrator, run_id: str,
             *, max_stages: Optional[int] = None) -> int:
        with self._staging_env():
            return orch.run(run_id, max_stages=max_stages)

    @contextmanager
    def _staging_env(self):
        """把 ORCH_STAGING_ROOT 指向 design-runs，使 staging == run_dir。"""
        old = os.environ.get(STAGING_ENV)
        os.environ[STAGING_ENV] = str(self.runs_root)
        try:
            yield
        finally:
            if old is None:
                os.environ.pop(STAGING_ENV, None)
            else:
                os.environ[STAGING_ENV] = old

    def _reconcile(self, journal: Journal, ledger: Ledger,
                   artifacts: ArtifactStore, run_dir: Path) -> None:
        """journal（权威）与 ledger（内部缓存）对账；不双写、不重复采纳。"""
        closed_steps = {}
        for ev in journal.read():
            if ev.type == "StepClosed":
                try:
                    closed_steps[int(ev.payload.get("step"))] = ev.payload
                except (TypeError, ValueError):
                    continue
        # journal 有、ledger 缺 ⇒ 补 verified（用封存引用）
        for n, p in closed_steps.items():
            if ledger.status(n) != ST_VERIFIED:
                ledger.append(EV_STAGE_VERIFIED, n=n, artifact=p.get("ref"))
        # ledger 有、journal 缺 ⇒ 从磁盘产物补封存 + StepClosed
        for ev in ledger.read():
            if ev.event != EV_STAGE_VERIFIED or ev.n is None:
                continue
            if ev.n in closed_steps:
                continue
            art = ev.data.get("artifact")
            if art and Path(str(art)).exists():
                try:
                    text = Path(str(art)).read_text(encoding="utf-8")
                    ref = artifacts.seal(Path(str(art)).name, text)
                    journal.append("StepClosed", step=ev.n, artifact=ref.id,
                                   digest=ref.digest, ref=ref.ref, version=ref.version)
                except (OSError, Exception) as exc:  # noqa: BLE001
                    journal.append("Diagnostic", event="reconcile_seal_failed",
                                   step=ev.n, why=str(exc)[:200])

    # ── 内部：闭合 / 等待 ────────────────────────────────────────────────
    def _close_or_wait(self, run_dir: Path, request: DesignRequest,
                       journal: Journal, artifacts: ArtifactStore,
                       budget: BudgetAccount, rc: int,
                       orch: Orchestrator) -> DesignResult:
        st = fold_state(journal.read())
        manifest = artifacts.manifest()
        delivery_declared = bool(getattr(getattr(orch, "decl", None), "delivery", None))
        if delivery_declared:
            final_ref = artifacts.find("FINAL.md")
        else:
            # 未声明交付层：最后一个已封存的主链产物即可消费结果
            final_ref = manifest.artifacts[-1] if manifest.artifacts else None
        has_consumable = bool(final_ref or manifest.artifacts)
        cause = str(st.get("cause") or "")
        open_items = [OpenItem.from_obj(x) for x in (st.get("open_items") or [])]

        if rc in (RC_ENV,) and not final_ref:
            # 环境未恢复：如实 WAITING（可 advance），不假装终态。
            journal.write_snapshot(self._snapshot_view(journal, st, budget))
            return self.status(run_dir.name)
        if rc == RC_WALL and not getattr(orch, "budget_exhausted", False) and not final_ref:
            journal.write_snapshot(self._snapshot_view(journal, st, budget))
            return self.status(run_dir.name)

        if final_ref is not None:
            delivery = DELIVERY_VERIFIED if rc == RC_OK else DELIVERY_DEGRADED
            if getattr(orch, "budget_exhausted", False):
                open_items.append(OpenItem(
                    "预算触顶：已停止新派发，仅交付部分结果",
                    blocking=False, reason="partial"))
            review = self._review_from_artifacts(journal, artifacts)
            if review is not None:
                journal.append("ReviewRecorded", artifact=review.reference,
                               artifact_version=review.artifact_version,
                               digest=review.digest, verdict=review.verdict)
                if review.verdict not in ("通过", "pass", "VERIFIED"):
                    delivery = DELIVERY_DEGRADED
                    open_items.append(OpenItem(
                        "审核未通过（%s），交付按降级处理" % review.verdict,
                        blocking=False, reason="review_not_passed"))
            if delivery == DELIVERY_DEGRADED and cause:
                open_items.append(OpenItem("交付降级原因：" + cause,
                                           blocking=False, reason="degraded"))
            return self._close(run_dir, journal, request, budget, delivery,
                               manifest, open_items, review, rc, cause)
        if has_consumable:
            open_items.append(OpenItem("未产出最终交付物，仅有部分产物",
                                       blocking=True, reason="final_missing"))
            return self._close(run_dir, journal, request, budget,
                               DELIVERY_DEGRADED, manifest, open_items, None, rc, cause)
        open_items.append(OpenItem("没有达到最低交付要求的产物",
                                   blocking=True, reason="no_consumable_artifact"))
        return self._close(run_dir, journal, request, budget, DELIVERY_FAILED,
                           manifest, open_items, None, rc, cause)

    def _close(self, run_dir: Path, journal: Journal, request: DesignRequest,
               budget: BudgetAccount, delivery: str, manifest: Manifest,
               open_items: List[OpenItem], review: Optional[ReviewRef],
               rc: int, cause: str) -> DesignResult:
        payload: Dict[str, Any] = {
            "delivery": delivery,
            "manifest": manifest.to_obj(),
            "open_items": [x.to_obj() for x in open_items],
            "rc": int(rc), "cause": cause[:500],
            "budget": budget.view(),
        }
        if review is not None:
            payload["review"] = review.to_obj()
        journal.append("RunClosed", **payload)
        journal.write_snapshot(self._snapshot_view(journal, fold_state(journal.read()), budget))
        return self.status(run_dir.name)

    def _review_from_artifacts(self, journal: Journal,
                               artifacts: ArtifactStore) -> Optional[ReviewRef]:
        ref = artifacts.find("fidelity-10.json")
        if ref is None:
            return None
        try:
            obj = json.loads(Path(ref.ref).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return ReviewRef(artifact_version=ref.version, digest=ref.digest,
                             verdict="unknown", reference=ref.ref)
        return ReviewRef(artifact_version=ref.version, digest=ref.digest,
                         verdict=str(obj.get("verdict") or "unknown"),
                         reference=ref.ref)

    @staticmethod
    def _snapshot_view(journal: Journal, st: Dict[str, Any],
                       budget: BudgetAccount) -> Dict[str, Any]:
        return {"run_id": journal.run_id, "stages": st.get("stages") or {},
                "artifacts": st.get("artifacts") or {},
                "close": st.get("close"), "budget": budget.view()}

    def _result_from_close(self, run_id: str, close: Dict[str, Any],
                           st: Dict[str, Any], budget: Dict[str, Any]) -> DesignResult:
        manifest = Manifest.from_obj(close.get("manifest") or {})
        review = None
        if isinstance(close.get("review"), dict):
            review = ReviewRef.from_obj(close["review"])
        return DesignResult(
            run_id=run_id, execution=EXEC_FINISHED,
            delivery=str(close.get("delivery") or ""),
            outcome=str(close.get("delivery") or ""),
            cause=str(close.get("cause") or ""),
            manifest=manifest,
            open_items=[OpenItem.from_obj(x) for x in (close.get("open_items") or [])],
            review=review, budget=dict(close.get("budget") or budget))

    # ── 内部：工具 ───────────────────────────────────────────────────────
    def _load_request(self, run_dir: Path) -> Optional[DesignRequest]:
        p = run_dir / "request.json"
        if not p.exists():
            return None
        try:
            return DesignRequest.from_obj(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError, ValueError):
            return None

    @staticmethod
    def _writer_alive(journal: Journal) -> bool:
        import fcntl
        p = journal.lock_path
        if not p.exists():
            return False
        try:
            fd = os.open(str(p), os.O_RDWR)
        except OSError:
            return False
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return True
            fcntl.flock(fd, fcntl.LOCK_UN)
            return False
        finally:
            os.close(fd)

    @staticmethod
    def _atomic_write(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(str(tmp), str(path))

    @staticmethod
    def _sha_file(path: Path) -> str:
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
