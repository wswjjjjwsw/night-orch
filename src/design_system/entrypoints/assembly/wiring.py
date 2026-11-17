"""entrypoints.assembly.wiring —— L5 装配：把 L1 实现注入 L4 编排器。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict

from design_system.infrastructure.storage.files import LocalFiles
from design_system.infrastructure.process.runner import LocalProcessRunner
from design_system.infrastructure.execution.gate import Gate
from design_system.infrastructure.execution.node_exec import NodeExecutor
from design_system.infrastructure.execution.tree_exec import TreeExecutor
from design_system.infrastructure.journal.stage_ledger import Ledger
from design_system.infrastructure.storage.req import Req
from design_system.infrastructure.storage.arbitration import Arb
from design_system.infrastructure.execution.claude import ClaudeLauncher
from design_system.infrastructure.execution.leo import (
    DirectPiLeoRunner, Leo, LlaatLeoRunner)
from design_system.infrastructure.process.stage_rescue import StageRescue


def orchestrator_kwargs(root: Path, client: Any,
                        staging_resolver: Callable[[str], Any]) -> Dict[str, Any]:
    return {
        "files": LocalFiles(),
        "process": LocalProcessRunner(),
        "gate": Gate,
        "executors": {"node": NodeExecutor(), "tree": TreeExecutor()},
        "ledger_factory": lambda p: Ledger.at(p),
        "req_loader": lambda rid, req_dir: Req.load(Path(root), rid, req_dir=req_dir or (Path(root) / 'data' / 'req')),
        "staging_resolver": staging_resolver,
        "leo_factory": lambda st: Leo(
            st, runner=LlaatLeoRunner(client, fallback=DirectPiLeoRunner())),
        "arb_factory": lambda st: Arb(st),
        "rescue_factory": lambda st: StageRescue(st, launcher=ClaudeLauncher()),
    }
