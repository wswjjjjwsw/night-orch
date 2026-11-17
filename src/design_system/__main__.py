"""orch.__main__ —— `python3 -m orch` 的入口：转 orch.cli.main。

零逻辑：本文件不含任何业务判断，只是把 argv 交给 cli。
"""
from __future__ import annotations

import sys

from design_system.entrypoints.cli.orch import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
