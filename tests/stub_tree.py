"""T04 测试辅助：在临时 run_dir 上造一个离线（桩 runner）内核引擎。"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Tuple

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.entrypoints.cli.tree import offline_responder          # noqa: E402
from design_system.contracts.roles import Config                  # noqa: E402
from design_system.kernel.scheduler.engine import Engine                  # noqa: E402
from design_system.infrastructure.execution.model_gateway import ModelGateway, StubRunner   # noqa: E402
from design_system.infrastructure.storage.tree_store import Store                    # noqa: E402
from design_system.infrastructure.storage.facts import FactLedger
from design_system.infrastructure.storage.session import Session
from design_system.infrastructure.process.tree_rescue import TreeRescue
from design_system.cognition.review.audit import Audit
from design_system.cognition.policies.design_policy import DesignPolicy
from design_system.infrastructure.config.roles_loader import load_roles


def make_offline(run_dir: Any, *, verbose: bool = False,
                 responder=None, **kw: Any) -> Tuple[Engine, StubRunner, Store]:
    """造一个离线引擎：(engine, runner, store)。"""
    cfg = load_roles(ROOT / "config" / "roles.yaml")
    store = Store(run_dir)
    runner = StubRunner(responder or offline_responder)
    gw = ModelGateway(cfg, store, runner)
    import os as _os
    _mode = "root" if str(_os.environ.get("ORCH_PLAN_AUDIT_FORCE", "")).lower() in (
        "1", "true", "yes", "on") else "off"
    policy = kw.pop("policy", None) or DesignPolicy(cfg, plan_audit_mode=_mode)
    eng = Engine(
        run_dir, cfg, gw, store=store, policy=policy,
        audit=Audit(store), facts=FactLedger(store),
        session=Session(store.run_dir), rescue=TreeRescue(store),
        repo_root=ROOT, verbose=verbose, **kw)
    return eng, runner, store
