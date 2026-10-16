"""T04 测试辅助：在临时 run_dir 上造一个离线（桩 runner）内核引擎。"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Tuple

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kernel.cli import offline_responder          # noqa: E402
from kernel.config import Config                  # noqa: E402
from kernel.engine import Engine                  # noqa: E402
from kernel.llm import ModelGateway, StubRunner   # noqa: E402
from kernel.store import Store                    # noqa: E402


def make_offline(run_dir: Any, *, verbose: bool = False,
                 responder=None, **kw: Any) -> Tuple[Engine, StubRunner, Store]:
    """造一个离线引擎：(engine, runner, store)。"""
    cfg = Config.load(ROOT / "kernel" / "role.yaml")
    store = Store(run_dir)
    runner = StubRunner(responder or offline_responder)
    gw = ModelGateway(cfg, store, runner)
    eng = Engine(run_dir, cfg, gw, store=store, verbose=verbose, **kw)
    return eng, runner, store
