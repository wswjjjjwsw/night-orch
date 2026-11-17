"""tools.toolkit —— 开发/演练脚本的 L5 装配助手（不依赖 tests 包）。"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from design_system.entrypoints.assembly.wiring import orchestrator_kwargs
from design_system.orchestration.stages.orchestrator import OrchConfig, Orchestrator


def orch_config_from_env(verbose: bool = False) -> OrchConfig:
    def _int(name: str, default: int) -> int:
        try:
            return int(os.environ.get(name, default))
        except (TypeError, ValueError):
            return default

    def _float(name: str, default: float) -> float:
        try:
            return float(os.environ.get(name, default))
        except (TypeError, ValueError):
            return default

    return OrchConfig(
        max_rework=_int("ORCH_MAX_REWORK", 2),
        max_env_retry=_int("ORCH_MAX_ENV_RETRY", 2),
        prompt_budget=_int("ORCH_PROMPT_BUDGET", 4000),
        env_backoff_s=_float("ORCH_ENV_BACKOFF_S", 1.0),
        env_backoff_max_s=_float("ORCH_ENV_BACKOFF_MAX_S", 30.0),
        verbose=verbose)


def make_orchestrator(decl: Any, root: Any, client: Any,
                      config: OrchConfig = None, **kw: Any) -> Orchestrator:
    root = Path(root)

    def _resolve(rid: str) -> Path:
        p = Path(os.environ.get("ORCH_STAGING_ROOT") or (root / "staging")) / rid
        p.mkdir(parents=True, exist_ok=True)
        return p

    kwargs = orchestrator_kwargs(root, client, _resolve)
    kwargs.update(kw)
    return Orchestrator(decl, root, client, config, **kwargs)
