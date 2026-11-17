#!/usr/bin/env python3
"""scripts/smoke_beat.py —— 单拍最小复现器（诊断用，零逻辑 shell 之外的一切都在 Python）。

用途：orch 的一拍报「agent 退出码 1」时，用可控的最小变量组合向 LLAAT 提交一个
kind=agent 任务，判到底是哪一层坏了（pi 起不来 / 扩展挂不上 / 模型流中断 / 产出没写）。

★ 它是**诊断器**，不是流水线的一环：不写 ledger，不改 stages.yaml，只打真实现象。

用法：
    .venv/bin/python3 scripts/smoke_beat.py [--prompt "..."] [--max-tokens N]
                                            [--no-ext] [--expect FILE] [--timeout S]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

_DEFAULT_ROOT = "/Users/wswjjjjwsw/night/orch"
_EXT_ORDER = ("no-full-read.ts", "read-budget.ts", "no-loop.ts")


def _base() -> str:
    return (os.environ.get("LLAAT_URL") or os.environ.get("LLAAT_BASE_URL")
            or "http://127.0.0.1:8903").rstrip("/")


def _http(method: str, path: str, body=None, timeout: float = 20.0):
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        _base() + path, data=data, method=method,
        headers={"Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8") or "{}")


def available_extensions(root: Path) -> list:
    """只返回真实存在的扩展文件（orch/node_exec._extensions 同口径）。"""
    out = []
    for name in _EXT_ORDER:
        p = root / "pi-extensions" / name
        if p.exists():
            out.append(str(p))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prompt", default="Reply with exactly: OK")
    ap.add_argument("--prompt-file", default="",
                    help="从文件内容取 prompt（用于拿**真实那一拍**的完整装配文本做对照）")
    ap.add_argument("--max-tokens", type=int, default=1024)
    ap.add_argument("--workdir", default="/Users/wswjjjjwsw/night/orch-workspace/react-loop-v3")
    ap.add_argument("--no-ext", action="store_true", help="不挂任何 pi 扩展")
    ap.add_argument("--expect", action="append", default=[],
                    help="期望产物文件名（相对 workdir），可重复")
    ap.add_argument("--root", default=_DEFAULT_ROOT)
    ap.add_argument("--timeout", type=float, default=900.0)
    args = ap.parse_args(argv)

    root = Path(args.root)
    exts = [] if args.no_ext else available_extensions(root)
    print("[smoke] base=%s workdir=%s max_tokens=%d extensions=%s"
          % (_base(), args.workdir, args.max_tokens, [Path(x).name for x in exts]))

    prompt = args.prompt
    if args.prompt_file:
        prompt = Path(args.prompt_file).read_text(encoding="utf-8")
    body = {
        "prompt": prompt,
        "kind": "agent",
        "agent": "pi",
        "workdir": args.workdir,
        "tier": "instant",
        "max_tokens": args.max_tokens,
        "expect_files": list(args.expect),
        "extensions": exts,
        "tags": {"src": "smoke", "stage": -99, "name": "smoke_beat"},
    }
    try:
        sub = _http("POST", "/submit", body)
    except Exception as exc:                                   # noqa: BLE001
        print("[smoke] 提交失败：%s: %s" % (type(exc).__name__, exc))
        return 3
    tid = str(sub.get("id") or "")
    if not tid:
        print("[smoke] 提交被拒/无 id：%s" % json.dumps(sub, ensure_ascii=False))
        return 2
    print("[smoke] task=%s" % tid)

    deadline = time.time() + args.timeout
    last = None
    while True:
        task = _http("GET", "/task/" + tid)
        last = task
        state = str(task.get("state"))
        if state in ("done", "failed", "rejected"):
            break
        if time.time() >= deadline:
            print("[smoke] 等待超时（%.0fs），当前 state=%s" % (args.timeout, state))
            return 3
        time.sleep(2.0)

    elapsed = last.get("elapsed_s")
    print("[smoke] state=%s elapsed_s=%s judge_why=%r error=%r"
          % (state, elapsed, last.get("judge_why"), last.get("error")))
    text = str(last.get("text") or "")
    print("[smoke] text(%d 字)尾部：%s" % (len(text), text[-400:]))
    log = Path(os.path.expanduser("~")) / ".llaat" / "agent-runs" / ("agent-%s.log" % tid)
    if log.exists():
        raw = log.read_text(encoding="utf-8", errors="replace")
        print("[smoke] agent stdout(%d 字)尾部：%s" % (len(raw), raw[-600:]))
    else:
        print("[smoke] agent stdout 不存在：%s" % log)
    return 0 if state == "done" else 1


if __name__ == "__main__":
    sys.exit(main())
