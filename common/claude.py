"""common.claude —— ★ 救火用「拉 claude + 强制 timer」的共用封装（§2.10）。

架构文档 §2.10 明列：救火模块为 ``kernel/rescue.py``（树级）+ ``orch/rescue.py``（环节级），
**共用**「整树倒下」判定 + **claude 拉起 + timer 封装**（放 ``common/``）。
本模块就是那份共用封装。

两条硬要求（Leo 锁定 S2 / L2）：
  * 判「整树倒下」⇒ **立即停住**（不再空转重试）⇒ 直接拉 **claude**；
  * claude **强制 timer**（约每 10 分钟查一次进度，不能无限跑；超时即回收），
    并**注入 prompt**「不要质疑模型能力，从工程学上解决」。

★ 安全：:class:`ClaudeLauncher` 的**缺省命令是真 claude**（生产要「真接」，D2）；
  但**测试进程里缺省命令一律拒拉**（保险丝，见 :func:`under_test_runner`），除非显式
  ``ORCH_ALLOW_REAL_CLAUDE=1``。离线电池 / 单测请注入 :class:`DryLauncher` 或**假
  claude 桩**（显式 cmd 不受保险丝限制）—— **绝不真拉 claude、不耗用户额度**。
"""

from __future__ import annotations

import os
import shlex
import signal
import subprocess
import sys
import threading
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
DEFAULT_TIMEOUT_S = float(os.environ.get("ORCH_CLAUDE_TIMEOUT_S", "3600.0"))

# 默认命令：优先 env；否则找 macmini 上实际安装的 claude（~/.local/bin/claude）。
# ★ 2026-10-18 现场：rescue 一直 launched=False，错误是
#   `[Errno 2] No such file or directory: 'claude'` —— 二进制在 ~/.local/bin/claude，
#   但 launchd/ssh 的 PATH 里没有它。缺省值必须落到真实路径。
# ★ 必须带 `-p`：不带就是交互式 REPL，stdin 注入的 prompt 不会当成任务执行。
#   `--dangerously-skip-permissions` 只用于这个**本地、由救火机制自动拉起**的子进程；
#   否则它会在无人值守时卡在权限确认上。
def _default_cmd() -> str:
    """只认 env；**不在代码里自动找真 claude**。

    ★ 2026-10-18 17:50 修正：上一版缺省自动解析到 ~/.local/bin/claude -p ...
      结果离线电池里所有「生产默认装配」的单测**真拉起了 claude**（跑 5 秒还在等）。
      安全口径必须是：**代码缺省永不真拉**；生产入口（bin/orch、nightly-stages.sh）
      显式 export ORCH_CLAUDE_CMD。这样单测直接构造 ClaudeLauncher() 时只会命令不存在、
      立即失败（和旧行为一致），不会耗用户额度。
    """
    env = os.environ.get("ORCH_CLAUDE_CMD")
    if env:
        return env
    p = Path.home() / ".local" / "bin" / "claude"
    if p.exists() and (os.environ.get("ORCH_RESCUE_ALLOW_REAL") == "1"
                          or os.environ.get("ORCH_ALLOW_REAL_CLAUDE") == "1"):
        return "%s -p --dangerously-skip-permissions" % p
    return "claude"


_DEFAULT_CMD = _default_cmd()

# ★ 测试保险丝（2026-10-18 现场）：
#   跑 `python -m unittest discover -s tests` 时，test_node_exec_env 用桩 LLAAT 模拟
#   「LLAAT 不可达」，却走的是**生产装配**的 Orchestrator._ensure_helpers ⇒ 默认注入真
#   ClaudeLauncher ⇒ 单测里真的拉起了 claude（PID 挂 1800s、耗额度），整趟测试卡死，
#   staging 现场还留在仓库里（env-<uuid8>）。
#   ⇒ 默认命令在**测试进程**里一律拒拉；确需真拉（生产/人工演练）显式设
#   ORCH_ALLOW_REAL_CLAUDE=1。注意：**显式注入的 cmd（假 claude 桩）不受此限**，
#   救火时序单测照常可跑。
ALLOW_REAL_ENV = "ORCH_ALLOW_REAL_CLAUDE"


def _env_truthy(name: str) -> bool:
    return str(os.environ.get(name, "")).strip().lower() in ("1", "true", "yes", "on")


def under_test_runner() -> bool:
    """当前进程是否运行在 unittest / pytest 里（只用于「测试不真拉 claude」保险丝）。"""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return True
    main = sys.modules.get("__main__")
    spec_name = str(getattr(getattr(main, "__spec__", None), "name", "") or "")
    if spec_name in ("unittest.__main__", "pytest.__main__", "py.test.__main__"):
        return True
    argv0 = os.path.basename(sys.argv[0] or "").lower()
    if argv0 in ("pytest", "py.test") or "unittest" in argv0:
        return True
    # 直接 `python tests/test_xxx.py` 跑（__main__ 无 spec）：
    if argv0.startswith("test_") and "unittest" in sys.modules:
        return True
    return False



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
        # ★ 是否走「缺省命令」——测试保险丝只拦缺省命令；显式注入的假 claude 桩放行。
        self._uses_default_cmd = cmd is _DEFAULT_CMD or cmd == _DEFAULT_CMD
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

        注入方式：prompt 写 stdin 后关闭；同时放进子进程环境变量
        ``ORCH_RESCUE_PROMPT``，便于桩自证收到。
        """
        if not self.cmd:
            raise ClaudeLaunchError("claude 命令为空")
        # ★ 测试保险丝：单测里绝不真拉 claude（显式注入的假命令放行）。
        if (self._uses_default_cmd and not _env_truthy(ALLOW_REAL_ENV)
                and under_test_runner()):
            raise ClaudeLaunchError(
                "测试进程里拒绝真拉 claude（cmd=%s）；单测请注入 DryLauncher / 假 claude 桩；"
                "确需真拉请设 %s=1" % (" ".join(self.cmd), ALLOW_REAL_ENV))
        started_at = now_iso()
        env = dict(os.environ)
        env.update(self.env)
        env["ORCH_RESCUE_PROMPT"] = prompt
        argv = list(self.cmd) + list(extra_args or [])
        if os.path.basename(argv[0]) == "claude":
            from common.claude_cli import _local_backend
            try:
                base, model = _local_backend()
                if any("deepseek" in str(arg).lower() for arg in argv):
                    raise ValueError("DeepSeek 仅供 leo-profile 使用")
                if "--model" in argv:
                    index = argv.index("--model")
                    if index + 1 >= len(argv) or argv[index + 1] != model:
                        raise ValueError("rescue model does not match active local model")
                else:
                    argv += ["--model", model]
                env.update(ANTHROPIC_BASE_URL=base, ANTHROPIC_API_KEY="local",
                           ANTHROPIC_AUTH_TOKEN="local", ANTHROPIC_MODEL=model)
            except ValueError as exc:
                raise ClaudeLaunchError("无法核验救火模型: %s" % exc) from exc
        elif not under_test_runner():
            raise ClaudeLaunchError("救火命令无法核验模型路由，拒绝执行")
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

        # ★ DFX（照 LLAAT 的教训）：stdout 用**读线程**持续排空。
        #   旧实现只在 finally 里 read() 一次；claude 输出超过管道缓冲（64KB）就会
        #   卡在 write 上，谁也等不到谁，直到超时。
        out_chunks: List[str] = []

        def _drain() -> None:
            try:
                if proc.stdout is not None:
                    for line in proc.stdout:
                        out_chunks.append(line)
            except (OSError, ValueError):
                pass

        th = threading.Thread(target=_drain, daemon=True)
        th.start()

        timed_out = False
        checks = 0
        t0 = time.monotonic()
        try:
            # ★ 强制 timer：每 interval 记一次心跳；超过 timeout ⇒ killpg
            while True:
                rc = proc.poll()
                if rc is not None:
                    break
                elapsed = time.monotonic() - t0
                if elapsed >= self.timeout_s:
                    timed_out = True
                    self._killpg(proc)
                    break
                beat = int(elapsed // max(0.001, self.interval_s))
                if beat > checks:
                    checks = beat
                time.sleep(0.2 if self.interval_s >= 60 else max(0.005, self.interval_s / 1000.0))
        finally:
            if proc.poll() is None:
                self._killpg(proc)
            try:
                proc.wait(timeout=5)
            except Exception:  # noqa: BLE001
                pass
            try:
                th.join(timeout=5)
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
