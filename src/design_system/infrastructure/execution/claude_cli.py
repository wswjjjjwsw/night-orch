"""design_system.infrastructure.execution.claude_cli —— 把 mini 上的 Claude Code（--print）当成一次 agent 调用。

设计约束（owner 2026-10-19）：
  * **不许拉子代理**：Task / Agent / Workflow / SendMessage / Cron / Team 全部进
    --disallowedTools；环境变量再把并发/深度/每会话数量压到 0（双保险）。
  * **不走小模型任务**：CLAUDE_CODE_SUBAGENT_MODEL / HAIKU 都映射到本地 bonsai
    （settings 里已改），并用 DISABLE_NONESSENTIAL_TRAFFIC 等关掉非必要调用。
  * **模型仍走 ccswitch**：Claude CLI 的 ANTHROPIC_BASE_URL 指向 127.0.0.1:15721；
    ccswitch 的主供应商仍是本地 bonsai，失败时按 fallback 链走远端。
  * **工具面按用途收窄**：树叶子只给 Read（正文由驱动器落盘）；
    外层 node 环节给 Read/Write/Edit（产物可由它自己写，驱动器兜底）。
  * **JSON 契约**：树 act 传 --json-schema，尽量让本地模型一次吐对形状。

本模块只负责“起一次 claude -p → 拿回最终文本/usage”，不碰树的业务。
"""
from __future__ import annotations

import copy
import json
import os
import signal
import subprocess
import time
import urllib.request
from urllib.parse import urlsplit
from pathlib import Path
from typing import Any, Dict, List, Optional

__all__ = [
    "CLAUDE_BIN_DEFAULT",
    "run_claude",
    "schema_for_act",
    "DISALLOWED_TOOLS",
]

CLAUDE_BIN_DEFAULT = str(Path.home() / ".local" / "bin" / "claude")

# ★ 2026-10-19：回合上限从写死的 6 改成可配。
#   现场（驱动器账本可核）：n=-1 三次尝试都恰好发了 6 次上游请求（ccswitch
#   proxy_request_logs 里三个 session 各 6 行，输出 46-50 token/轮），第 6 次后
#   撞 --max-turns 6，claude 以 rc=1、stdout 为空退出 —— 工具回合把预算吃光。
#   默认值提到 12：给 --json-schema 的 StructuredOutput 留出「工具调用 + 收尾」两拍，
#   同时仍是一个有界值。工具面为 none 时正常 1 拍内就结束。
DEFAULT_MAX_TURNS = 20


def _max_turns() -> int:
    try:
        v = int(os.environ.get("ORCH_CLAUDE_MAX_TURNS", DEFAULT_MAX_TURNS))
    except (TypeError, ValueError):
        return DEFAULT_MAX_TURNS
    return max(1, v)

# 子代理/后台/编排类工具一律禁掉；Bash 也不给（树叶子拿材料写正文，不需要探索）。
DISALLOWED_TOOLS = (
    "Task", "Agent", "Workflow", "SendMessage", "CronCreate", "CronDelete",
    "CronList", "ScheduleWakeup", "TeamCreate", "TeamDelete", "Bash", "Glob",
    "Grep", "WebFetch", "WebSearch", "NotebookEdit", "TodoWrite",
)

_LEAF_SCHEMA = {
    "type": "object",
    "properties": {
        "reply": {"type": "string"},
        "未决": {"type": "array", "items": {"type": "object"}},
        "doc": {"type": "string"},
        "edits": {"type": "array", "items": {"type": "object"}},
    },
    "required": ["reply", "未决"],
    "additionalProperties": False,
}

_PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "要点": {"type": "array", "items": {"type": "string"}},
        "work_packages": {
            "type": "array",
            "minItems": 2,
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "title": {"type": "string"},
                    "covers": {"type": "array", "items": {"type": "string"}},
                    "required_sections": {"type": "array", "items": {"type": "string"}},
                    "acceptance": {"type": "string"},
                    "source_refs": {"type": "array", "items": {"type": "string"}},
                    "merge_point": {"type": "string"},
                    "contracts": {"type": "array", "items": {"type": "string"}},
                    "depends_on": {"type": "array", "items": {"type": "string"}},
                    "integration_check": {"type": "string"},
                    "failure_modes": {"type": "array", "items": {"type": "string"}},
                    "decisions": {"type": "array", "items": {"type": "string"}},
                    "section_questions": {"type": "object",
                                          "additionalProperties": {"type": "string"}},
                },
                "required": ["id", "title", "required_sections", "acceptance"],
                "additionalProperties": False,
            },
        },
        "merge_points": {"type": "array", "items": {"type": "string"}},
        "test_plan": {"type": "array", "items": {"type": "string"}},
        "open_questions": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["要点", "work_packages"],
    "additionalProperties": False,
}

_SPAWN_SCHEMA = {
    "type": "object",
    "properties": {
        "children": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "role": {"type": "string", "enum": ["规划", "决策", "执行", "调研", "审计"]},
                    "wp": {"type": "string"},
                    "summary": {"type": "string"},
                    "overrides": {"type": "object"},
                    "context": {"type": "string"},
                    "judge": {"type": "object"},
                    "验收标准": {"type": "string"},
                    "auth": {"type": "string"},
                },
                "required": ["role", "summary", "context", "judge", "验收标准", "auth"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["children"],
    "additionalProperties": False,
}

_MERGE_SCHEMA = {
    "type": "object",
    "properties": {
        "去向": {"type": "string", "enum": ["再派", "切分", "收束"]},
        "reply": {"type": "string"},
        "未决": {"type": "array", "items": {"type": "object"}},
        "下一批要点": {"type": "array", "items": {"type": "string"}},
        "切分目标": {"type": "array", "items": {"type": "string"}},
        "uncovered": {"type": "array", "items": {"type": "object"}},
        "对审计发现": {"type": "array", "items": {"type": "object"}},
    },
    "required": ["去向", "reply", "未决"],
    "additionalProperties": False,
}


def schema_for_act(act: Optional[str], role: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """按 act/role 返回 Claude 的 --json-schema；未知 act（外层 node）返回 None。

    ★ 执行叶必须带 doc：正文由引擎落盘；只给 reply/未决 会让 chars_min 判不过，
      再重试一次同 prompt。调研/审计不强制 doc。
    """
    if act == "plan":
        return _PLAN_SCHEMA
    if act == "spawn":
        return _SPAWN_SCHEMA
    if act == "merge":
        return _MERGE_SCHEMA
    if act == "leaf":
        sch = copy.deepcopy(_LEAF_SCHEMA)
        if role == "执行":
            sch["required"] = ["reply", "未决", "doc"]
        return sch
    return None


def _local_backend():
    try:
        with urllib.request.urlopen('http://127.0.0.1:8903/health',timeout=8) as resp:
            row=json.load(resp).get('tree_backend') or {}
        model=str(row.get('model') or '')
        base=str(row.get('base_url') or '').rstrip('/')
        url=urlsplit(base)
        if (not row.get('ok') or not model or 'deepseek' in model.lower() or
                url.scheme!='http' or url.hostname not in ('127.0.0.1','localhost') or
                not url.port or url.path!='/v1' or url.query or url.fragment):
            raise ValueError('local backend unavailable or unsafe')
        return base[:-3],model
    except (OSError,ValueError,TypeError,KeyError) as exc:
        raise ValueError('cannot verify local model via LLAAT: %s' % exc) from exc


def _env(thinking: bool = True, max_output_tokens: int = 8192, local_base: str = '') -> Dict[str, str]:
    env = dict(os.environ)
    env["ANTHROPIC_BASE_URL"] = local_base
    # --bare 模式只认 ANTHROPIC_API_KEY；ccswitch 本地代理不校验内容。
    env["ANTHROPIC_API_KEY"] = "local"
    env["ANTHROPIC_AUTH_TOKEN"] = "local"
    # 双保险：即使工具白名单漏了，也不许起子代理。
    env["CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS"] = "0"
    env["CLAUDE_CODE_MAX_SUBAGENTS_PER_SESSION"] = "0"
    env["CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH"] = "0"
    env["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] = "1"
    env["CLAUDE_CODE_DISABLE_EXPLORE_PLAN_AGENTS"] = "1"
    env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"
    env["CLAUDE_CODE_DISABLE_TERMINAL_TITLE"] = "1"
    env["CLAUDE_CODE_DISABLE_ADVISOR_TOOL"] = "1"
    env["DISABLE_BACKGROUND_TASKS"] = "1"
    env["DISABLE_EXPLORE_PLAN_AGENTS"] = "1"
    env["DISABLE_NONESSENTIAL_TRAFFIC"] = "1"
    env.setdefault("CLAUDE_CODE_MAX_CONTEXT_TOKENS", "65536")
    # ★ 2026-10-21：Claude Code 的 HTTP 请求默认 10 分钟超时。本地 27B 在长
    #   探索拍里经常跑 10 分钟以上，超时后 CLI 主动断开 ⇒ 服务端看到
    #   "client disconnected" ⇒ 下一拍 ECONNRESET / 零输出。
    #   把客户端超时抬到 40 分钟，与 pi 的 settings.json 对齐。
    # ★ 2026-10-21：不设上限时 Claude CLI 会按服务端 32768 生成；本地 27B 在
    #   15–20 tok/s 下要跑半小时，既慢又容易被误判。节点产物 8192 足够。
    env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = str(int(max_output_tokens))
    if not thinking:
        # 机械环节关思考：否则一个「选驱动」也能烧掉 8K 思考 token、跑十分钟
        env["MAX_THINKING_TOKENS"] = "0"
        env["CLAUDE_CODE_DISABLE_THINKING"] = "1"
    env.setdefault("API_TIMEOUT_MS", "10800000")
    env.setdefault("CLAUDE_CODE_API_TIMEOUT_MS", "10800000")
    env.setdefault("ANTHROPIC_API_TIMEOUT_MS", "10800000")
    return env


def run_claude(prompt: str, *, workdir: str, act: Optional[str] = None,
               role: Optional[str] = None,
               tool_profile: str = "read", timeout_s: int = 1800,
               model: Optional[str] = None, bare: bool = True,
               thinking: bool = True, max_output_tokens: int = 8192) -> Dict[str, Any]:
    """起一次 ``claude -p``，返回 ``{ok,text,usage,tool_calls,state,error,cmd}``。

    tool_profile:
      * ``none``  —— 不给任何工具（外层 node：材料都在 prompt 里，正文走最终回复）
      * ``read``  —— 只给 Read（树叶子：正文走 JSON 回吐，驱动器落盘）
      * ``write`` —— Read/Write/Edit（需要 agent 自己落盘时）
    """
    try:
        local_base, actual_model = _local_backend()
        requested = model or os.environ.get("ORCH_CLAUDE_MODEL") or ""
        if "deepseek" in str(requested).lower():
            raise ValueError("DeepSeek 仅供 leo-profile 使用")
        if requested and requested != actual_model:
            raise ValueError("requested model differs from active local model")
    except ValueError as exc:
        return {"ok": False, "text": "", "usage": {}, "tool_calls": 0,
                "state": "failed", "error": str(exc), "cmd": []}
    max_turns = _max_turns()
    bin_path = os.environ.get("ORCH_CLAUDE_BIN") or CLAUDE_BIN_DEFAULT
    if not Path(bin_path).exists():
        return {"ok": False, "text": "", "usage": {}, "tool_calls": 0,
                "state": "failed", "error": "claude 不存在：%s" % bin_path, "cmd": []}
    if tool_profile == "none":
        allowed = None
    elif tool_profile == "read":
        allowed = "Read"
    else:
        allowed = "Read,Write,Edit"
    disallowed = list(DISALLOWED_TOOLS)
    if tool_profile in ("read", "none"):
        # --allowedTools 只是预授权，不是白名单；必须显式禁写工具。
        disallowed += ["Edit", "Write", "MultiEdit", "NotebookEdit"]
    if tool_profile == "none":
        # 树节点不需要工具：上下文已在 prompt 里，正文走 JSON 回吐。
        # 只留 --json-schema 注入的 StructuredOutput。
        disallowed += ["Read", "Glob", "Grep", "Bash", "WebFetch", "WebSearch"]
    argv: List[str] = [
        bin_path, "-p",
        "--output-format", "json",
        "--dangerously-skip-permissions",
        "--no-session-persistence",
        "--disable-slash-commands",
        "--disallowedTools", ",".join(disallowed),
        "--max-turns", str(max_turns),
        "--model", actual_model,
    ]
    if allowed is not None:
        argv += ["--allowedTools", allowed]
    if act in ("plan", "spawn", "merge", "leaf"):
        argv += ["--append-system-prompt",
                 "只输出用户要求的 JSON 对象；不要解释、不要 Markdown 围栏。"]
    if bare:
        argv.append("--bare")
    schema = schema_for_act(act, role)
    # 叶子默认仍用 --json-schema：实测无 schema 时本地/远端模型会把「未决」写成字符串，
    # 形状闸直接打回。StructuredOutput 多跑 1~2 回合是值得的；除非显式关闭。
    if act == "leaf" and os.environ.get("ORCH_CLAUDE_SCHEMA_LEAF", "1") == "0":
        schema = None
    if schema is not None and os.environ.get("ORCH_CLAUDE_SCHEMA", "1") != "0":
        argv += ["--json-schema", json.dumps(schema, ensure_ascii=False)]
    env = _env(thinking=thinking, max_output_tokens=max_output_tokens, local_base=local_base)
    t0 = time.monotonic()
    try:
        proc = subprocess.Popen(
            argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, cwd=workdir, env=env, text=True,
            start_new_session=True)
    except (OSError, ValueError) as exc:
        return {"ok": False, "text": "", "usage": {}, "tool_calls": 0,
                "state": "failed", "error": "拉起 claude 失败：%s" % exc, "cmd": argv}
    try:
        out, err = proc.communicate(prompt, timeout=max(10, int(timeout_s)))
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        try:
            out, err = proc.communicate(timeout=5)
        except Exception:
            out, err = "", ""
        return {"ok": False, "text": "", "usage": {"seconds": round(time.monotonic() - t0, 3)},
                "tool_calls": 0, "state": "timeout",
                "error": "claude 超时（%ss）" % timeout_s, "cmd": argv}
    seconds = round(time.monotonic() - t0, 3)
    text = ""
    usage: Dict[str, Any] = {"seconds": seconds}
    tool_calls = 0
    is_error = False
    error = ""
    subtype = ""
    raw = (out or "").strip()
    obj: Any = None
    # --output-format json 通常是一行完整 JSON；容忍前面有日志行。
    for line in reversed(raw.splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            cand = json.loads(line)
        except Exception:
            continue
        if isinstance(cand, dict) and ("result" in cand or "structured_output" in cand
                                       or "type" in cand):
            obj = cand
            break
    if isinstance(obj, dict):
        is_error = bool(obj.get("is_error") or obj.get("error"))
        error = str(obj.get("result") if is_error else "")[:500]
        subtype = str(obj.get("subtype") or "")
        structured = obj.get("structured_output")
        if isinstance(structured, (dict, list)):
            text = json.dumps(structured, ensure_ascii=False)
        else:
            text = str(obj.get("result") or "")
        usage.update({k: obj.get(k) for k in ("input_tokens", "output_tokens",
                                              "cache_read_input_tokens",
                                              "cache_creation_input_tokens",
                                              "total_cost_usd", "num_turns", "session_id",
                                              "subtype", "stop_reason", "terminal_reason")
                      if k in obj})
        tool_calls = int(obj.get("num_turns") or 0)
    else:
        text = raw

    # ★ 2026-10-19：失败必须**自带现场**。旧实现只在 stderr 非空时把它写进 error，
    #   而 max-turns 退出恰好是 stdout/stderr 双空、rc=1 ⇒ 上层只能看到
    #   「claude rc=1」，三次环境重试烧完也不知道是回合耗尽。
    #   现在把 rc / 回合数 / subtype / stderr / stdout 头一起拼进 error，并存原始尾巴。
    stdout_head = raw[:400]
    stderr_tail = (err or "")[-800:]
    max_turns_hit = (subtype == "error_max_turns"
                     or (tool_calls >= max_turns and not text.strip()))
    if not text.strip():
        is_error = True
        bits: List[str] = ["claude 无输出"]
        if max_turns_hit:
            bits.append("达到最大回合数（max_turns=%d），未产出正文" % max_turns)
        if error:
            bits.append(error)
        if subtype:
            bits.append("subtype=%s" % subtype)
        if proc.returncode not in (0, None):
            bits.append("rc=%s" % proc.returncode)
        if tool_calls:
            bits.append("num_turns=%d" % tool_calls)
        if not max_turns_hit:
            bits.append("max_turns=%d（未达上限）" % max_turns)
        if stderr_tail.strip():
            bits.append("stderr: " + stderr_tail.strip()[-500:])
        if stdout_head.strip():
            bits.append("stdout: " + stdout_head.strip()[-300:])
        if not stderr_tail.strip() and not stdout_head.strip():
            bits.append("stdout/stderr 均为空")
        error = "；".join(bits)[:1000]
    elif proc.returncode not in (0, None) and is_error is False:
        # 有正文但退出码非 0：正文可用，但把现场留下，便于事后核。
        error = ((stderr_tail or "").strip()[-300:] or
                 "rc=%s（有正文）" % proc.returncode)
    return {
        "ok": not is_error and bool(text.strip()),
        "text": text,
        "usage": usage,
        "tool_calls": tool_calls,
        "state": "done" if (not is_error and text.strip()) else "failed",
        "error": error,
        "cmd": argv,
        "rc": proc.returncode,
        "max_turns": max_turns,
        "max_turns_hit": max_turns_hit,
        "empty_output": not text.strip(),
        "raw_stdout": raw[:2000],
        "stderr_tail": stderr_tail,
    }
