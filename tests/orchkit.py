"""tests.orchkit —— 测试用 L5 装配助手（给 L4 Orchestrator 注入 L1 实现）。"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from design_system.orchestration.stages.orchestrator import OrchConfig, Orchestrator
from design_system.infrastructure.storage.files import LocalFiles
from design_system.infrastructure.process.runner import LocalProcessRunner
from design_system.infrastructure.execution.gate import Gate
from design_system.infrastructure.execution.node_exec import NodeExecutor
from design_system.infrastructure.execution.tree_exec import TreeExecutor
from design_system.infrastructure.journal.stage_ledger import Ledger
from design_system.infrastructure.storage.req import Req
from design_system.infrastructure.storage.paths import staging_dir
from design_system.infrastructure.storage.arbitration import Arb
from design_system.infrastructure.execution.claude import DryLauncher
from design_system.infrastructure.execution.leo import Leo, LlaatLeoRunner
from design_system.infrastructure.process.stage_rescue import StageRescue


def make_orchestrator(decl: Any, root: Any, client: Any,
                      config: OrchConfig = None, **kw: Any) -> Orchestrator:
    root_path = Path(root)
    default_staging_root = Path(os.environ.get("ORCH_STAGING_ROOT") or (root_path / "staging"))

    def _resolve(rid: str) -> Path:
        p = staging_dir(root_path, rid)
        p.mkdir(parents=True, exist_ok=True)
        return p

    kw.setdefault("files", LocalFiles())
    kw.setdefault("process", LocalProcessRunner())
    kw.setdefault("gate", Gate)
    kw.setdefault("executors", {"node": NodeExecutor(), "tree": TreeExecutor()})
    kw.setdefault("ledger_factory", lambda p: Ledger.at(p))
    kw.setdefault("req_loader", lambda rid, req_dir: Req.load(
        root_path, rid, req_dir=req_dir or (root_path / 'data' / 'req')))
    kw.setdefault("staging_resolver", _resolve)
    kw.setdefault("leo_factory", lambda st: Leo(
        st, runner=LlaatLeoRunner(client, fallback=None)))
    kw.setdefault("prompt_inputs_provider", None)
    from design_system.infrastructure.execution.leo import collect_prompt_inputs
    if kw.get("prompt_inputs_provider") is None:
        kw["prompt_inputs_provider"] = collect_prompt_inputs
    kw.setdefault("arb_factory", lambda st: Arb(st))
    kw.setdefault("rescue_factory", lambda st: StageRescue(st, launcher=DryLauncher()))
    return Orchestrator(decl, root, client, config, **kw)
