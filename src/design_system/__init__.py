"""design_system —— 逻辑树与探索系统（六层纵向架构）。

L5 entrypoints / L4 orchestration / L3 cognition / L2 kernel /
L1 infrastructure / L0 contracts。
"""
from __future__ import annotations

from pathlib import Path

__all__ = ["__version__", "PACKAGE_ROOT", "REPO_ROOT"]

__version__ = "0.2.0"

PACKAGE_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_ROOT.parents[1]
