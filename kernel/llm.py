"""kernel.llm —— ★ 模型网关：**经 LLAAT 取执行权** → 取回 ``(text, usage)``。

铁律（架构文档 §S1 / §2.7 / §六）：

* **一切模型调用经 LLAAT 转线性**（排队 + 并发闸；同一时刻至多一个 pi）；
* ★ **不直连 pi**：本模块只跟 LLAAT 客户端说话，**绝不自己起进程**；
  ``kernel/`` 与 ``common/llaat.py`` 里**没有任何起进程、直调 pi 的路径**。
* ``thinking`` 映射：``none → off``；``low/medium → low``（本地模板无 medium 分支）。
* ``max_tokens`` = ``think_budget + out_budget``（请求级，76 §七）；
  ``ctx_budget`` **不**在这里用（它是 prompt 拼装时卡的 prefill 上限，见 kernel.prompts）。
* 每拍落 ``pi-log.jsonl``（耗时 / 产出字数 / 工具调用次数 / 失败次数；§2.13 / S9）。

离线电池 / 单测：注入 **桩 runner**（:class:`StubRunner`），绝不联网、不起进程。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Protocol, Tuple, runtime_checkable

from common.clock import monotonic
from common.pi_log import PiLog, SPLIT_HINT_SECONDS
from kernel import judge as judge_mod

__all__ = [
    "LLMError",
    "THINKING_MAP",
    "LLMResult",
    "Runner",
    "LlaatRunner",
    "StubRunner",
    "ModelGateway",
]

# thinking 分档（76 §七）：none → off；low/medium → low（本地模板无 medium 分支）
THINKING_MAP: Dict[str, str] = {"none": "off", "low": "low", "medium": "low"}

# 叶子 role（只读工具，kind=agent）；父 role 走 kind=text
LEAF_ROLES: Tuple[str, ...] = ("执行", "调研", "审计")
# 可写 role（执行）：kind=agent 且带写能力
WRITE_ROLES: Tuple[str, ...] = ("执行",)


class LLMError(RuntimeError):
    """模型网关错误（参数非法 / 取回失败）。"""


@dataclass
class LLMResult:
    """一次 act 的模型回吐（驱动器据此落树）。"""
    text: str
    usage: Dict[str, Any] = field(default_factory=dict)
    task_id: str = ""
    state: str = "done"
    exit_class: str = judge_mod.EXIT_DONE
    judge_ok: bool = True
    judge_why: str = ""
    params: Dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.exit_class == judge_mod.EXIT_DONE


@runtime_checkable
class Runner(Protocol):
    """执行体协议：把一次 ``prompt+params`` 变成一次模型调用。

    真实现 = :class:`LlaatRunner`（经 LLAAT）；离线 = :class:`StubRunner`。
    """
    def describe(self) -> Dict[str, Any]: ...
    def run(self, prompt: str, params: Dict[str, Any]) -> Dict[str, Any]: ...


class LlaatRunner:
    """★ 真 runner：**一切经 LLAAT 取执行权**（不直连 pi）。"""

    def __init__(self, client: Any, src: str = "tree") -> None:
        self.client = client
        self.src = src

    def describe(self) -> Dict[str, Any]:
        """人读：实际调用的客户端与其端点（自证「经 LLAAT」）。"""
        base = getattr(self.client, "base_url", None) or getattr(self.client, "base", "(桩)")
        return {
            "kind": "llaat",
            "client": type(self.client).__name__,
            "endpoint": str(base),
            "src": self.src,
            "direct_pi": False,
        }

    def run(self, prompt: str, params: Dict[str, Any]) -> Dict[str, Any]:
        """提交一个任务给 LLAAT 并等回终态。"""
        kind = params.get("kind", "text")
        judge = params.get("judge") or {}
        tags = dict(params.get("tags") or {})
        tags.setdefault("src", self.src)
        extra: Dict[str, Any] = {
            "tags": tags,
            "needs_thinking": params.get("needs_thinking"),
            "max_tokens": params.get("max_tokens"),
            "retry_max": params.get("retry_max", 0),
        }
        if params.get("session_id"):
            extra["session_id"] = params["session_id"]
        if kind == "agent":
            tid = self.client.submit_agent(
                prompt, workdir=str(params.get("workdir") or ""),
                agent=params.get("agent", "pi"), **extra)
        else:
            tid = self.client.submit_text(prompt, judge, **extra)
        task = self.client.wait(tid)
        return {
            "task_id": tid,
            "state": str(task.get("state") or ""),
            "text": str(task.get("text") or ""),
            "tool_calls": int(task.get("tool_calls") or 0),
            "error": task.get("error"),
            "judge_ok": task.get("judge_ok"),
            "judge_why": task.get("judge_why"),
            "exit_class": task.get("exit_class"),
        }


class StubRunner:
    """★ 桩 runner：离线电池用（不联网、不起进程）。

    ``responder(prompt, params) -> text`` 决定回吐；同时记录每次调用，便于断言。
    """

    def __init__(self, responder: Callable[[str, Dict[str, Any]], str],
                 fail: bool = False) -> None:
        self.responder = responder
        self.fail = bool(fail)
        self.calls: List[Dict[str, Any]] = []
        self._n = 0

    def describe(self) -> Dict[str, Any]:
        return {"kind": "stub", "client": "StubRunner", "endpoint": "(offline)",
                "src": "(stub)", "direct_pi": False}

    def run(self, prompt: str, params: Dict[str, Any]) -> Dict[str, Any]:
        self._n += 1
        tid = "stub-%04d" % self._n
        text = self.responder(prompt, params)
        self.calls.append({"task_id": tid, "params": dict(params), "prompt": prompt,
                           "text": text})
        if self.fail:
            return {"task_id": tid, "state": "failed", "text": "", "tool_calls": 0,
                    "error": "桩：故意失败"}
        return {"task_id": tid, "state": "done", "text": text, "tool_calls": 0,
                "error": None}


class ModelGateway:
    """内核模型网关：``role/act → 参数`` → 经 runner 取模型 → 落 pi-log。

    ★ 它是内核里唯一的「会经 LLAAT 取执行权」的地方；**不含任何起 pi 的代码**。
    """

    def __init__(self, config: Any, store: Any, runner: Runner,
                 *, src: str = "tree") -> None:
        self.config = config
        self.store = store
        self.runner = runner
        self.src = src

    # ── 自证：实际调用谁、端点在哪 ───────────────────────────────────────
    def describe(self) -> Dict[str, Any]:
        d = dict(self.runner.describe())
        d["gateway"] = type(self).__name__
        d["note"] = "内核一切模型调用经 LLAAT；不直连 pi"
        return d

    # ── role/act → LLAAT 提交参数（76 §七）───────────────────────────────
    def params_for(self, role: str, act: Optional[str], *,
                   judge: Optional[Dict[str, Any]] = None,
                   session_id: Optional[str] = None,
                   workdir: Optional[str] = None,
                   tags: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """把 role 的**有效 11 旋钮**映射成一次调用的参数。"""
        eff = self.config.effective(role, act if act in ("plan", "spawn", "merge") else None)
        thinking = THINKING_MAP.get(str(eff.get("thinking")), "off")
        think_budget = int(eff.get("think_budget") or 0)
        out_budget = int(eff.get("out_budget") or 0)
        max_tokens = max(1, think_budget + out_budget)
        is_leaf = role in LEAF_ROLES
        kind = "agent" if is_leaf else "text"
        params: Dict[str, Any] = {
            "role": role,
            "act": act,
            "kind": kind,
            "agent": "pi" if is_leaf else None,
            "thinking": thinking,
            "needs_thinking": thinking != "off",
            "think_budget": think_budget,
            "out_budget": out_budget,
            "max_tokens": max_tokens,
            # ctx_budget 只用于 prompt 拼装（prompts.assemble），不在这里当 max_tokens
            "ctx_budget": int(eff.get("ctx_budget") or 0),
            "may_write": bool(eff.get("may_write")),
            "min_out_chars": eff.get("min_out_chars"),
            "min_ctx_tokens": eff.get("min_ctx_tokens"),
            "judge": dict(judge or {}),
            "retry_max": 0,
            "session_id": session_id,
            "workdir": workdir,
            "tags": dict(tags or {}),
        }
        return params

    # ── 主入口 ───────────────────────────────────────────────────────────
    def call(self, role: str, act: Optional[str], prompt: str, *,
             judge: Optional[Dict[str, Any]] = None,
             node_id: str = "", run_id: str = "", beat: Any = None,
             session_id: Optional[str] = None,
             workdir: Optional[str] = None,
             tags: Optional[Dict[str, Any]] = None) -> LLMResult:
        """走一次模型：经 LLAAT 取执行权 → 取回 (text, usage) → 机械判定 → 落 pi-log。"""
        tag = dict(tags or {})
        tag.update({"role": role, "act": act, "node": node_id, "run": run_id, "src": self.src})
        params = self.params_for(role, act, judge=judge, session_id=session_id,
                                 workdir=workdir, tags=tag)

        t0 = monotonic()
        try:
            raw = self.runner.run(prompt, params)
        except Exception as exc:  # noqa: BLE001 — 环境类：取回失败
            self._log(beat, monotonic() - t0, 0, 0, fails=1, role=role, act=act,
                      node=node_id, exit_class=judge_mod.EXIT_ENV, error=str(exc)[:200])
            return LLMResult(text="", usage={}, task_id="", state="env",
                             exit_class=judge_mod.EXIT_ENV, judge_ok=False,
                             judge_why="LLM 取回失败：%s" % exc, params=params)

        seconds = monotonic() - t0
        text = str(raw.get("text") or "")
        state = str(raw.get("state") or "")
        tool_calls = int(raw.get("tool_calls") or 0)
        usage = {"seconds": round(seconds, 3), "out_chars": len(text),
                 "tool_calls": tool_calls}

        # 机械判定：优先用 LLAAT 回的结论，缺失则本地补判（离线桩即走本地）
        exit_class = raw.get("exit_class")
        judge_ok = raw.get("judge_ok")
        judge_why = raw.get("judge_why")
        if state and state != "done":
            exit_class = judge_mod.EXIT_ENV if state in ("failed", "error") else judge_mod.EXIT_TIMEOUT
            judge_ok = False
            judge_why = judge_why or ("LLAAT state=%s" % state)
        if exit_class is None:
            jr = judge_mod.judge(text, judge or {})
            exit_class, judge_ok, judge_why = jr.exit_class, jr.ok, jr.why

        fails = 0 if judge_ok else 1
        self._log(beat, seconds, len(text), tool_calls, fails=fails,
                  role=role, act=act, node=node_id, exit_class=exit_class,
                  state=state, task_id=raw.get("task_id", ""))

        return LLMResult(text=text, usage=usage, task_id=str(raw.get("task_id") or ""),
                         state=state or "done", exit_class=str(exit_class),
                         judge_ok=bool(judge_ok), judge_why=str(judge_why or ""),
                         params=params)

    # ── pi-log（每拍四字段；§2.13 / S9）──────────────────────────────────
    def _log(self, beat: Any, seconds: float, out_chars: int, tool_calls: int,
             fails: int, **extra: Any) -> None:
        if self.store is None:
            return
        try:
            PiLog(self.store.run_dir / "pi-log.jsonl",
                  split_hint_seconds=SPLIT_HINT_SECONDS).record(
                beat=beat, seconds=seconds, out_chars=out_chars,
                tool_calls=tool_calls, fails=fails, **extra)
        except Exception:  # noqa: BLE001 — 日志失败不拖垮主链
            pass
