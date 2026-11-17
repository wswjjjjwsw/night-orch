"""infrastructure.process.runner —— ProcessRunnerPort 的 L1 实现（子进程唯一入口）。"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from typing import Any, Dict, List

__all__ = ["ProcResult", "LocalProcessRunner"]


@dataclass
class ProcResult:
    returncode: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False


class LocalProcessRunner:
    def run(self, argv: List[str], *, cwd: Any, env: Dict[str, str],
            timeout: int) -> ProcResult:
        full_env = dict(os.environ)
        full_env.update(env or {})
        try:
            proc = subprocess.run(argv, cwd=str(cwd), env=full_env,
                                  capture_output=True, text=True, timeout=timeout)
            return ProcResult(proc.returncode, proc.stdout or "", proc.stderr or "")
        except subprocess.TimeoutExpired as exc:
            return ProcResult(-1, (exc.stdout or "") if isinstance(exc.stdout, str) else "",
                              (exc.stderr or "") if isinstance(exc.stderr, str) else "",
                              timed_out=True)
        except FileNotFoundError as exc:
            return ProcResult(127, "", str(exc))
        except OSError as exc:
            return ProcResult(126, "", str(exc))
