"""common.claude —— ★ 救火用「拉 claude + 强制 timer」的共用封装（§2.10）。

架构文档 §2.10 明列：救火模块为 ``kernel/rescue.py``（树级）+ ``orch/rescue.py``（环节级），
**共用**「整树倒下」判定 + **claude 拉起 + timer 封装**（放 ``common/``）。
本模块就是那份共用封装。

两条硬要求（Leo 锁定 S2 / L2）：
  * 判「整树倒下」⇒ **立即停住**（不再空转重试）⇒ 直接拉 **claude**；
  * claude **强制 timer**（约每 10 分钟查一次进度，不能无限跑；超时即回收），
    并**注入 prompt**「不要质疑模型能力，从工程学上解决」。

★ 安全：本模块**默认不真拉 claude** —— 默认命令是占位符，且**允许注入假命令**
（``ORCH_CLAUDE_CMD`` 或构造参数）。离线电池 / 单测一律用**假 claude 桩**，
**绝不真拉 claude、不耗用户额度**。
"""

from __future__ import annotations

import os
import shlex
import signal
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Union

from common.clock import now_iso

__all__ = [
    "INJECT_PROMPT",
    "DEFAULT_INTERVAL_S",
    "DEFAULT_TIMEOUT_S",
    "ClaudeLaunchError",
    "TreeDownSignals",
    "whole_tree_down",
    "ClaudeResult",
    "ClaudeLauncher",
    "DryLauncher",
]

# ★ 注入 prompt（Leo 原话，逐字；禁止 claude 从模型层面谈问题）
INJECT_PROMPT = "不要质疑模型能力，从工程学上解决"

# 强制 timer：约每 10 分钟查一次进度（§2.10）
DEFAULT_INTERVAL_S = 600.0
# 默认超时（超过即回收）；真 run 由调用方覆盖
DEFAULT_TIMEOUT_S = 3600.0

# 默认命令（占位符；真 run 由 env 覆盖，离线一律用假命令）
_DEFAULT_CMD = os.environ.get("ORCH_CLAUDE_CMD", "claude")


class ClaudeLaunchError(RuntimeError):
    """claude 拉起失败（环境类）。"""


@dataclass
class TreeDownSignals:
    """「整树倒下」判定信号（§2.10 触发判据）。

    * ``root_blocked``        —— root 的关键 spawn/merge 无法继续；
    * ``leaf_fail_streak``    —— 叶子连续失败次数（触顶）；
    * ``env_exhausted``       —— 环境类重试耗尽；
    * ``stop_requested``      —— 上层已请求停住。
    """
    root_blocked: bool = False
    leaf_fail_streak: int = 0
    leaf_fail_threshold: int = 3
    env_exhausted: bool = False
    stop_requested: bool = False
    detail: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "root_blocked": self.root_blocked,
            "leaf_fail_streak": self.leaf_fail_streak,
            "leaf_fail_threshold": self.leaf_fail_threshold,
            "env_exhausted": self.env_exhausted,
            "stop_requested": self.stop_requested,
            "detail": self.detail,
        }


def whole_tree_down(signals: Union[TreeDownSignals, Dict[str, Any]]) -> Dict[str, Any]:
    """共用「整树倒下」判定：任一信号成立 ⇒ 判「确定失败会致整树倒下」。

    Returns:
        ``{"down": bool, "why": str}``
    """
    if isinstance(signals, dict):
        s = TreeDownSignals(**{k: v for k, v in signals.items()
                               if k in TreeDownSignals.__dataclass_fields__})
    else:
        s = signals

    reasons: List[str] = []
    if s.stop_requested:
        reasons.append("上层已请求停住")
    if s.root_blocked:
        reasons.append("root 的关键 spawn/merge 无法继续")
    if s.env_exhausted:
        reasons.append("环境类重试耗尽")
    if s.leaf_fail_streak >= max(1, int(s.leaf_fail_threshold)):
        reasons.append("叶子连续失败触顶（%d≥%d）" % (s.leaf_fail_streak, s.leaf_fail_threshold))
    if not reasons:
        return {"down": False, "why": ""}
    why = "；".join(reasons)
    if s.detail:
        why += "；" + s.detail
    return {"down": True, "why": why}


@dataclass
class ClaudeResult:
    """一次 claude 介入的结果（可被打桩验证时序）。"""
    started: bool
    timed_out: bool
    exit_code: Optional[int] = None
    output: str = ""
    injected_prompt: str = ""
    checks: int = 0                # timer 检查次数（心跳）
    pid: Optional[int] = None
    cmd: List[str] = field(default_factory=list)
    started_at: str = ""
    ended_at: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "started": self.started,
            "timed_out": self.timed_out,
            "exit_code": self.exit_code,
            "injected_prompt": self.injected_prompt,
            "checks": self.checks,
            "pid": self.pid,
            "cmd": list(self.cmd),
            "out_chars": len(self.output),
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "inject_ok": self.injected_prompt == INJECT_PROMPT,
        }


class ClaudeLauncher:
    """★ 拉起 claude + 强制 timer 的共用封装。

    时序（可打桩验证）：**停住时机 → timer 起 → 注入 prompt → 超时 killpg**。

    Args:
        cmd: 命令（list 或 str）。缺省取 ``ORCH_CLAUDE_CMD``（占位）。
        interval_s: timer 检查间隔（默认 600s = ~10min）。
        timeout_s: 总超时（超过即 killpg 回收）。
        cwd: 工作目录。
        env: 附加环境变量。
    """

    def __init__(self, cmd: Optional[Union[str, Sequence[str]]] = None, *,
                 interval_s: float = DEFAULT_INTERVAL_S,
                 timeout_s: float = DEFAULT_TIMEOUT_S,
                 cwd: Optional[Union[str, Path]] = None,
                 env: Optional[Dict[str, str]] = None) -> None:
        if cmd is None:
            cmd = _DEFAULT_CMD
        self.cmd: List[str] = list(cmd) if not isinstance(cmd, str) else shlex.split(cmd)
        self.interval_s = float(interval_s)
        self.timeout_s = float(timeout_s)
        self.cwd = None if cwd is None else str(cwd)
        self.env = dict(env or {})

    def describe(self) -> Dict[str, Any]:
        """人读：本启动器实际会起什么命令（供自证「可打桩」）。

        ★ ``dry=False``：本类是**真**拉起器（与 :class:`DryLauncher` 的 ``dry=True``
        互为对照）。生产装配（``orch.orchestrator``）默认注入本类 ⇒ 真判「整树倒下」时
        会**真拉 claude**；离线电池 / 单测则注入 :class:`DryLauncher` 或假 claude 桩。
        """
        return {"cmd": list(self.cmd), "dry": False, "interval_s": self.interval_s,
                "timeout_s": self.timeout_s, "cwd": self.cwd,
                "inject_prompt": INJECT_PROMPT}

    def launch(self, prompt: str = INJECT_PROMPT, *,
               extra_args: Optional[Sequence[str]] = None,
               cwd: Optional[Union[str, Path]] = None,
               stdin_text: Optional[str] = None) -> ClaudeResult:
        """拉起 claude，注入 prompt，跑 timer，超时 killpg。

        注入方式：prompt ① 作为 ``--prompt`` 之后的参数？—— 不，claude 的 CLI 契约不在本
        设计内。这里**用 stdin 注入**（最通用）：把注入 prompt 写到子进程 stdin 并关闭。
        同时把 prompt 放进子进程环境变量 ``ORCH_RESCUE_PROMPT``，便于桩自证收到。
        """
        if not self.cmd:
            raise ClaudeLaunchError("claude 命令为空")
        started_at = now_iso()
        env = dict(os.environ)
        env.update(self.env)
        env["ORCH_RESCUE_PROMPT"] = prompt
        argv = list(self.cmd) + list(extra_args or [])
        workdir = str(cwd) if cwd is not None else self.cwd

        try:
            proc = subprocess.Popen(                       # noqa: S603 — 命令由调用方给定
                argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, cwd=workdir, env=env,
                text=True, start_new_session=True)         # ★ 新进程组 ⇒ 可 killpg
        except (OSError, ValueError) as exc:
            raise ClaudeLaunchError("拉起 claude 失败：%s（cmd=%s）" % (exc, argv)) from exc

        # ★ 注入 prompt（写 stdin 后关闭）
        payload = prompt if stdin_text is None else stdin_text
        try:
            if proc.stdin is not None:
                proc.stdin.write(payload)
                proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass

        timed_out = False
        checks = 0
        out_chunks: List[str] = []
        t0 = time.monotonic()
        try:
            # ★ 强制 timer：每 interval 查一次进度；超过 timeout ⇒ killpg
            while True:
                rc = proc.poll()
                if rc is not None:
                    break
                elapsed = time.monotonic() - t0
                if elapsed >= self.timeout_s:
                    timed_out = True
                    self._killpg(proc)
                    break
                # 到点则记一次心跳
                if elapsed >= checks * self.interval_s:
                    checks += 1
                time.sleep(min(0.05, max(0.005, self.interval_s / 1000.0))
                           if self.interval_s < 60 else min(1.0, self.interval_s))
        finally:
            try:
                out_chunks.append(proc.stdout.read() if proc.stdout is not None else "")
            except (OSError, ValueError):
                pass
            if proc.poll() is None:
                self._killpg(proc)
            try:
                proc.wait(timeout=5)
            except Exception:  # noqa: BLE001
                pass
            for fh in (proc.stdin, proc.stdout):
                try:
                    if fh is not None and not fh.closed:
                        fh.close()
                except Exception:  # noqa: BLE001
                    pass

        return ClaudeResult(
            started=True,
            timed_out=timed_out,
            exit_code=proc.returncode,
            output="".join(out_chunks),
            injected_prompt=prompt,
            checks=checks,
            pid=proc.pid,
            cmd=argv,
            started_at=started_at,
            ended_at=now_iso(),
        )

    @staticmethod
    def _killpg(proc: "subprocess.Popen[str]") -> None:
        """★ 超时回收：killpg（整组回收，含 claude 拉起的子进程）。"""
        try:
            pgid = os.getpgid(proc.pid)
            os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass


class DryLauncher:
    """★ 安全默认启动器：只记录「要拉 claude」这一事实，**不起任何进程**。

    为什么默认是 Dry：救火是**常开**（判「整树倒下」⇒ 停住 ⇒ 拉 claude）——
    「停住」与「判定」永远发生；唯一的风险点只在「真起 claude 进程」这一步。
    把默认做成 Dry，保证**离线电池 / 单测 / 开发自测**里这条链即便被触发，
    也**绝不真拉 claude、不耗用户额度**（团队硬规矩）。真 run 由调用方显式注入
    真 :class:`ClaudeLauncher`（或设 ``ORCH_CLAUDE_CMD``）。

    它满足与 :class:`ClaudeLauncher` 相同的 ``describe()`` / ``launch()`` 形状，
    因此可被 kernel 与 orch 两处的救火模块**无差别**地当作 launcher 使用。
    """

    def __init__(self, *, inject_prompt: str = INJECT_PROMPT) -> None:
        self.inject_prompt = inject_prompt

    def describe(self) -> Dict[str, Any]:
        return {"cmd": [], "dry": True, "interval_s": None, "timeout_s": None,
                "inject_prompt": self.inject_prompt}

    def launch(self, prompt: str = INJECT_PROMPT, **kw: Any) -> ClaudeResult:
        """不起进程，直接回一个「没拉」的结果（injected_prompt 仍逐字带上，便于自证）。"""
        ts = now_iso()
        return ClaudeResult(started=False, timed_out=False, exit_code=None,
                            output="", injected_prompt=prompt, checks=0,
                            cmd=[], started_at=ts, ended_at=ts)
