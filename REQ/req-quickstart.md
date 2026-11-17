# 为 localqwen-sandbox 写一份 QUICKSTART.md

EXPLORE_ENTRY_SOP=off

目标：写 `QUICKSTART.md`，讲清「如何用本地 qwen3.8 跑 loop」。

必须三个小节，每节至少 3 行：
1. 前置：mini 上 8091 服务、本机 18091 隧道、loop 入口；
2. 跑一单：任务 JSON 的字段、执行命令；
3. 看产物：`runs/<id>/` 里看什么、怎么判成功。

验收：
- 文件存在且非空；
- 三个小节都在；
- 每节至少 3 行；
- 不编造不存在的命令。

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/loop/localqwen-sandbox/TASK-SPEC.md › 01 · 需求结构化 > 一、功能需求（要做到什么）（第 9–12 行）
   | ID | 需求 | 怎么验 | |---|---|---| | FR-1 | 在 localqwen-sandbox 仓库中**新建** `QUICKSTART.md`，文件存在且非空，内容为「如何用本地 qwen3.8 跑 loop」的操作指南。 | 在仓库对应路径执行 `test -s QUICKSTART.md && echo PASS`（路径待确认，见未决 U-1）；文件存在且 `wc -l` 输出 > 0。 | | FR-2 | 文档包含 **「前置」** 小节，覆盖三项：① mini 上 8091 服务；② 本机 18091 隧道；③ loop 入口。该小节 **≥ 3 行**


## 来源材料（queue 声明的本机文件，已截断）

### 来源：loop/localqwen-sandbox/README.md
# localqwen-sandbox

loop 的本地 qwen3.8 演练沙箱。产物只写本目录，不碰主仓库。


### 来源：loop/local_qwen_exec.py
#!/usr/bin/env python3
"""loop 的本地 qwen3.8 执行适配器（execute 分支用）。

读 LOCAL_QWEN_TASK 指向的任务说明 → 调 mini 的 qwen3.8（经 18091 隧道）→
把正文写到 LOCAL_QWEN_OUT。空输出/非 200 → exit 1（loop 自动 REWORK）。
"""
from __future__ import annotations
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request

BASE = (os.environ.get("LOCAL_QWEN_BASE") or "http://127.0.0.1:18091/v1").rstrip("/")
MODEL = os.environ.get("LOCAL_QWEN_MODEL") or "qwen3.8-27b-4bit-mlx"
TASK = os.environ.get("LOCAL_QWEN_TASK") or "TASK-SPEC.md"
OUT = os.environ.get("LOCAL_QWEN_OUT") or "QUICKSTART.md"
MAX_TOKENS = int(os.environ.get("LOCAL_QWEN_MAX_TOKENS", "4000"))


def strip_fence(text: str) -> str:
    body = (text or "").strip()
    if body.startswith("```"):
        lines = body.splitlines()
        inner = lines[1:]
        for i in range(len(inner) - 1, -1, -1):
            if inner[i].strip().startswith("```"):
                inner = inner[:i]
                break
        body = "\n".join(inner).strip()
    return body


def call(prompt: str) -> tuple[str, dict]:
    body = json.dumps({
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": MAX_TOKENS,
        "temperature": 0.0,
        "chat_template_kwargs": {"enable_thinking": False},
    }, ensure_ascii=False).encode()
    req = urllib.request.Request(BASE + "/chat/completions", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=900) as resp:
        data = json.loads(resp.read().decode())
    msg = data["choices"][0]["message"]
    return strip_fence(msg.get("content") or ""), data.get("usage") or {}


def main() -> int:
    spec_path = pathlib.Path(TASK)
    if not spec_path.exists():
        print("ERROR: task spec not found: %s" % spec_path, file=sys.stderr)
        return 2
    spec = spec_path.read_text(encoding="utf-8")
    prompt = (
        "# 任务说明\n" + spec
        + "\n\n# 输出要求\n只输出目标文件的正文；不要解释、不要 Markdown 围栏、不要重复任务说明。\n"
        + "目标文件：" + OUT + "\n"
        + "\n# 事实纪律（输出前逐条自检）\n"
        + "1. 文件名、命令、字段必须逐字来自任务说明或来源材料；不要用“通常/大概”补。\n"
        + "2. 区分三种东西：写进文件的内容 / 终端输出 / 函数返回值；"
          "不要把返回值或终端提示当成文件内容。\n"
        + "3. 来源里没有的事实，写进“未决”，不要猜。\n"
        + "4. 自检：本文提到的每个文件名、命令、字段，能在来源里逐字找到吗？\n"
        + "5. 验收标准的每一条都要在正文里落实（尤其“跑一单”的任务 JSON 字段和执行命令）；"
          "能写的事实不要用“待复核”代替。\n"
    )
    last = None
    for attempt in range(1, 3):
        t0 = time.time()
        try:
            text, usage = call(prompt)
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as exc:
            last = exc
            print("attempt %d endpoint=%s error=%r" % (attempt, BASE, exc), flush=True)
            time.sleep(2)
            continue
        secs = round(time.time() - t0, 1)
        if len(text.strip()) < 80:
            last = "too short (%d chars)" % len(text.strip())
            print("attempt %d endpoint=%s out=%d chars → retry" % (attempt, BASE, len(text)), flush=True)
            continue
        out_path = pathlib.Path(OUT)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text.rstrip() + "\n", encoding="utf-8")
        print("OK endpoint=%s model=%s secs=%s chars=%d usage=%s"
              % (BASE, MODEL, secs, len(text), json.dumps(usage, ensure_ascii=False)),
              flush=True)
        return 0
    print("FAILED after retries: %r" % (last,), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())


### 来源：loop/loop.py
#!/usr/bin/env python3
"""
Agent loop 主循环 — v4 极简无状态版（Leo 2026-08-06 定稿）
=============================================================
v4 定论：Leo「不需要状态」——不造状态机，不存 state.json。
状态从三处推导，无任何存储的状态：
  1. 队列文件：issues/issues.csv 的 status 列（queued=待执行区，running=正在运行区；
     8/6 架构重构起不再用 queue.md，见下方 QUEUE_FILE 定义）
  2. git：done=分支已 merge 回 main 且已删；failed=分支残留+失败标记commit；rejected=驳回commit
  3. 进程探活：pgrep loop.py（正在运行的实时信号，不落盘）

只留薄运行时层（机器专用瞬态，不 commit，不复制 phase）：
  heartbeat  — watchdog 活性探活
  last_error — 失败原因，随 feedback.md 落盘

设计原则（Leo 8/3）：关键路径全走 CLI/脚本，不依赖 skill 自觉加载。
后检查（v2 起断言体系废除，仅 expect_files 独立复核）由本脚本强制执行；详见 loop/README.md「验收」一节。
审核门禁（v2 合入前）：requires_review:true 时 merge 前查 loop/approvals/<id>.md（leo-profile 终审放行信号）。
中断（v4 §4）：停=当前 task 完整跑完(work→后检查→git commit)再停，下个 task 不开始；
             意外中断兜底=git 回退该 task 最近完整 commit 重做。

v3 起 task.json 双轨：
  execute 字段存在        → 历史兼容分支（老任务，不再新增）
  owner_prompt+worker_prompt → 结构化分支（新任务一律用这个；engine 编排 owner PTY 驻留 + worker 执行）
  ⚠️ check 字段已于 v2 废除，写了也不执行，不要写。

用法：
  loop.py run <task.json>          # 跑一个任务：work→guard→后检查（loop_budget 预算内 REWORK 重跑）→merge
  loop.py reject <id> --reason ... # done → rejected（在 main 打驳回 commit，git 即状态）
  loop.py status                   # 从 queue 结构+git+进程 推导状态（不读 state.json）
  loop.py route                    # 消费 loop/command.md 信号文件并路由（命令层）
"""
import argparse, fcntl, json, os, pty, re, select, shlex, shutil, signal, subprocess, sys, termios, time
from datetime import datetime
from pathlib import Path

LOOP_DIR = Path(__file__).resolve().parent
RUNS = LOOP_DIR / "runs"
HEARTBEAT = RUNS / "heartbeat"
APPROVALS = LOOP_DIR / "approvals"          # v2 合入前门禁：<id>.md 在工作树的存在性 = leo-profile 终审放行
QUEUE_FILE = LOOP_DIR.parent / "issues" / "issues.csv"  # 8/6 架构重构：队列状态并入 issues.csv（status=queued/running），不再用 queue.md
MAX_EXEC_TIMEOUT = 1800  # 单步30分钟硬上限
DEADHANG_LIMIT = 900     # 5.38 A2 死挂口径：进程活着但 exec log 超15分钟无新输出 → 判挂
DEADHANG_EXIT = 125      # 死挂专用退出码（与 124 超时区分），调用方见之直接转 failed
STOP_EXIT = 130          # 128+SIGTERM：run_cmd 收到 SIGTERM 后返回（v4 中断兜底=git 回退重做）
STOP_REQUESTED = {"sigterm": False}

def _on_sigterm(signum, frame):
    # v4 §4：SIGTERM 置标志，run_cmd 消费返回 STOP_EXIT → 当前 task 中断，下轮 git reset 到 base 重做。
    # 不是「stopped 状态」，是一次性信号，不落盘。
    STOP_REQUESTED["sigterm"] = True

signal.signal(signal.SIGTERM, _on_sigterm)

# ---- 状态推导（v4：无状态机，无 load_state/save_state/transition）----
# 状态一律从 queue 结构 + git + 进程推导。禁止「复制 phase 的 flag 文件」。

def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def beat():
    RUNS.mkdir(parents=True, exist_ok=True)
    HEARTBEAT.write_text(now())  # watchdog 读这个（薄运行时：心跳活性）

def expand(p):
    return os.path.expanduser(p)

def _kill_tree(p):
    """杀整个进程组（start_new_session 保证 worker 子树独立成组）。
    pitfall 30 教训：只杀 worker 会留 bash 父链/孙子进程活着继续烧 token。"""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(p.pid, sig)
        except (ProcessLookupError, PermissionError):
            return
        try:
            p.wait(timeout=5)
            return
        except subprocess.TimeoutExpired:
            continue

def run_cmd(cmd, cwd, env=None, log_path=None, timeout=None, deadhang_limit=None):
    """跑命令，exec log 实时流式落盘（mtime = worker 活动信号）。
    5.38 A2（1.14 挂死教训）：旧实现 capture_output + 结束才写日志，worker 挂死期间
    零证据、heartbeat 全冻结、无任何亚超时信号。现改为 select 轮询 +
    死挂检测：进程活着但 deadhang_limit（缺省 900s=15min）无新输出 → 杀进程组，
    返回 DEADHANG_EXIT，调用方直接转 failed（不重试——同类挂死重试只是再烧预算）。
    超时/死挂/杀树全走进程组，不留孤儿。v4：SIGTERM 到达 → 返回 STOP_EXIT（中断兜底）。"""
    timeout = timeout or MAX_EXEC_TIMEOUT
    limit = DEADHANG_LIMIT if deadhang_limit is None else deadhang_limit
    e = dict(os.environ)
    e.update(env or {})
    start = last_out = time.time()
    last_beat = 0.0
    buf = []
    code = None
    f = open(log_path, "w", encoding="utf-8") if log_path else None
    def log(s):
        buf.append(s)
        if f:
            f.write(s)
            f.flush()  # 实时刷盘：1.14 教训——一次性写日志则挂死期间 mtime 永不推进
    try:
        # stdin=DEVNULL（2026-09-19 修）：父进程 stdin 可能指向已关闭的会话 PTY（loop 常在
        # 某个 AI 会话里被后台拉起，会话一关 fd 0 即失效）。不显式指定则子进程继承这个坏 fd，
        # 新起的 Python 解释器在 init_sys_streams 阶段直接崩：
        #   Fatal Python error: init_sys_streams / OSError: [Errno 9] Bad file descriptor
        # 实证：9/18 hermes-DIRFIX-001 三次 attempt 全崩、连 notify_feishu 的独立
        # sys.executable 子进程也崩，而走 PTY 的 owner 会话