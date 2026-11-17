"""orch/node_exec —— form=node 的执行器（一拍）。

一拍 = 装配 prompt（≤预算字）→ 经 LLAAT 调模型 → 筛（typebox）→ 驱动器落盘（D-B）
       → 判（收口闸）→ StageResult。

★ 模型调用**一律经 LLAAT**（§S1）；本模块**不直连 pi**（不起任何进程）。
★ 投递通道 D-B：模型**回吐正文**，**驱动器落盘**（模型不写文件）。
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from design_system.contracts.timeutil import monotonic
from design_system.infrastructure.execution.llaat import LlaatError, LlaatUnreachable
from design_system.infrastructure.process.pi_log import PiLog
from design_system.infrastructure.execution import rag
from design_system.contracts.ports import (
    EXIT_DONE, EXIT_ENV, EXIT_JUDGE, EXIT_SHAPE, EXIT_TIMEOUT,
    ST_ABORT, ST_ENV, ST_OK, ST_REWORK, StageContext, StageResult)
from design_system.infrastructure.execution.gate import RC_CLOSE, RC_MATERIAL, RC_REWORK, Gate
from design_system.infrastructure.execution.promptasm import PromptAsm

# ★ 2026-10-18：单拍的**输出** token 上限（请求级，交给 LLAAT 的 Task.max_tokens）。
#   不传 ⇒ LLAAT 按 2048 跑（queue.py:493 `max_tokens: int = 2048`）。
#   orch 此前从不传 ⇒ 一拍只有 2048 的输出预算，而 L4 要求 agent 落一份
#   「现象表 + 成功判据表 + 边界」的完整文档 —— 写不完就被掐断。
#   服务端是 `dflash serve --max-tokens 8192`（≤8192 才不被拒），故取 8192 为默认。
DEFAULT_MAX_TOKENS = 8192


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


class NodeExecutor:
    """form=node 的执行器。"""

    def run(self, spec: Any, ctx: StageContext) -> StageResult:
        t0 = monotonic()
        # ---- 1 装配 prompt ----
        asm = PromptAsm.from_env(ctx.root)
        upstream = self._collect_inputs(spec, ctx, asm)
        built = asm.assemble_report(spec, ctx, upstream_text=upstream)
        prompt, report = built["text"], built["report"]
        if ctx.verbose:
            for ln in report.lines():
                print("    " + ln)

        # ---- 2 经 LLAAT 调模型（拍）----
        #   node = 一次 pi 无状态会话（§2.6/§2.7）：提交 kind=agent，workdir=staging/<req>；
        #   判据分两层：LLAAT 机械判据（退出码 0，形状层）+ 收口闸（内容层，见第 5 步）。
        #   ★ §2.9 环境类：LLAAT 不可达/协议错一律**归类为 StageResult**，绝不抛裸异常
        #     （否则点火壳会以裸 traceback + rc=1 崩，而非设计的 rc=3）。
        # ★ 提交前记下产物的 (mtime, size)：agent 有 write/bash 工具，它会**自己写产物**；
        #   而 LLAAT 只把 stdout 尾部 6000 字回给调用方，「回吐正文」根本传不回来。
        self._write_deny_list(spec, ctx)      # ★ RAG 落地：禁读清单交给扩展
        seeded = self._seed_artifact(spec, ctx)  # ★ 先放骨架（去掉「空文件=结论为空」的陷阱）
        apath = ctx.artifact_path(spec)
        before = self._stamp(apath)
        # ★ 2026-10-18 13:20「每拍一个全新会话」：
        #   queue.py 只在 tags["node_id"] 存在时才给 pi 传 `--session-id`
        #   （否则走 pi 默认行为 = 复用同 cwd 下最近的会话）。
        #   ⇒ 每拍发一个**唯一** id，pi 每拍新建会话，上下文不滚雪球。
        node_id = "%s-n%d-%d" % (ctx.req_id, spec.n, int(time.time() * 1000))
        try:
            # ★★ 2026-10-18 18:00：node 环节默认改走 `kind=text`（不再起 pi agent）。
            #
            #   现场（不是推测）：同一拍用 agent 模式跑了 42 次提交，产物 0 份。
            #   会话账本：bash 738 / read 68 / recall 46 / **write 1**。
            #   把 bash 禁掉、把调用次数压到 8 次之后，模型仍然在「强制交付」回执之后
            #   继续发 recall（被拒 4 次），再发一条 2177 token 的**工具调用**而不是正文。
            #   这不是 prompt 能拧过来的 —— pi 的系统提示 + 13 个工具 schema 是 10K token
            #   的「编码助手」人格，2-bit 27B 在这个人格下几乎必然先探索。
            #
            #   而 LLAAT 的 kind=text 是**纯文本转换**：prompt 进、正文出，没有工具面。
            #   我们需要的正是这个 —— L2 已经给了材料摘录，模型只负责写产物，
            #   驱动器负责落盘（D-B 通道）。实测同一模型在 text 模式下 32 秒写出 1070 字文档。
            #   可用 ORCH_NODE_KIND=agent 回退到旧路径（离线 / 人工对照用）。
            kind = (os.environ.get("ORCH_NODE_KIND") or "text").strip().lower()
            tags = {"stage": spec.n, "name": spec.name, "artifact": spec.artifact,
                    "form": spec.form, "node_id": node_id}
            # ★ 2026-10-19：kind=claude —— 用 mini 上的 Claude Code（--print）当 agent，
            #   替代 pi；子代理工具已禁用，工具面只有 Read/Write/Edit（无 Bash）。
            tool_profile = None
            if kind == "claude":
                # ★ 材料守卫：声明了 @req 但文件不存在 ⇒ 一次模型调用都不发
                if os.environ.get("ORCH_REQUIRE_INPUTS") == "1":
                    if any(str(x) == "@req" for x in (getattr(spec, "inputs", None) or [])):
                        reqp = ctx.root / "REQ" / ("%s.md" % ctx.req_id)
                        if not reqp.exists():
                            return StageResult(ST_ABORT, None, EXIT_SHAPE,
                                               f"REQ 材料缺失：{reqp}", [
                                                   {"kind": "claude", "state": "skipped",
                                                    "reason": "req_missing"}])
                from design_system.infrastructure.execution.claude_cli import run_claude
                # ★ 工具面：显式 env 优先；审核/忠实性只读打开（要读全 07/FINAL）；
                #   其余 node 默认 none，避免工具回合把预算吃光。
                envp = (os.environ.get("ORCH_NODE_CLAUDE_TOOLS") or "").strip().lower()
                if envp:
                    tool_profile = envp
                elif str(getattr(spec, "gate", "")) in ("review-gate", "fidelity-gate"):
                    tool_profile = "read"
                else:
                    tool_profile = "none"
                # 按环节给「思考 / 输出上限」，别让机械环节也按 32K 思考：
                #   3–7 设计节点：思考 + 8192
                #   8–10 审核/交付：不思考 + 16384（要读全稿写审核）
                #   其余（-1/0/1/2）：不思考 + 4096
                _n = int(getattr(spec, "n", 0) or 0)
                _think = _n in (3, 4, 5, 6, 7)
                # ★ 2026-10-21 用户定：设计环节单独给超长单次输出（服务端上限 32768）。
                #   thinking + 正文都装得下，不再二选一；代价是慢，由超时兜住。
                if _think:
                    # 64K 是上下文（prompt+输出）；48K 输出给设计环节，
                    # 留 16K 给 prompt；再高就会顶穿 64K。
                    _max, _timeout = 49152, 10800
                elif _n == 9:
                    _max, _timeout = 12288, 3600
                elif _n in (8, 10):
                    # 2026-10-23：审核/交付回复经常 >4096，三次环境重试后整轮超时
                    _max, _timeout = 12288, 3600
                else:
                    # 2026-10-24：stage 2 等环节也超 4096，统一抬到 12288
                    _max, _timeout = 12288, 3600
                if _n in (8, 9, 10):
                    # 审核/交付所需的材料已在 prompt 里；关工具能少掉
                    # 「每读一次就重新 prefill 一遍」的多轮开销（实测 stage10 用了 3 轮）。
                    tool_profile = "none"
                res = run_claude(prompt, workdir=str(ctx.staging_dir),
                                 act=None, tool_profile=tool_profile,
                                 timeout_s=_timeout,
                                 thinking=_think, max_output_tokens=_max)
                # 用量落盘：下一拍就能看清 40 分钟到底花在思考、prefill 还是工具轮次
                try:
                    _u = res.get("usage") or {}
                    with open(Path(ctx.staging_dir) / "usage.jsonl", "a", encoding="utf-8") as _f:
                        _f.write(json.dumps({
                            "stage": _n, "thinking": _think, "max_output": _max,
                            "seconds": _u.get("seconds"), "usage": _u,
                            "tool_calls": res.get("tool_calls"),
                            "out_chars": len(str(res.get("text") or "")),
                            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                        }, ensure_ascii=False) + "\n")
                except (OSError, TypeError, ValueError):
                    pass
                tid = "claude-%d" % int(time.time() * 1000)
                if ctx.verbose:
                    print("    claude -p → %s（%s，%ss，tools=%s）"
                          % (tid, res.get("state"),
                             (res.get("usage") or {}).get("seconds"), tool_profile))
                task = {
                    "state": res.get("state") or "failed",
                    "text": res.get("text") or "",
                    "tool_calls": int(res.get("tool_calls") or 0),
                    "error": res.get("error"),
                    "stderr_tail": res.get("stderr_tail"),
                    "rc": res.get("rc"),
                    "max_turns_hit": bool(res.get("max_turns_hit")),
                    "empty_output": bool(res.get("empty_output")),
                    "raw_stdout": res.get("raw_stdout"),
                    "tool_profile": tool_profile,
                    "kind": "claude",
                }
            # 注入的客户端可能只实现了 submit_agent（离线测试的极简桩）⇒ 自动走 agent 路。
            elif kind == "agent" or not hasattr(ctx.client, "submit_text"):
                tid = ctx.client.submit_agent(
                    prompt, workdir=str(ctx.staging_dir), agent="pi",
                    tags=tags, expect_files=[],
                    max_tokens=self._max_tokens(),
                    extensions=self._extensions(ctx),
                    env=self._agent_env(spec),
                    timeout_s=self._timeout_s())
                if ctx.verbose:
                    print(f"    LLAAT submit(kind=agent) → task {tid}")
            else:
                tid = ctx.client.submit_text(
                    # LLAAT 的 text 判据必须是**非空对象**；{} 会被 400 拒收
                    # （"判据必须是对象，形如 {chars_max: 500}"）。给最小形状判据。
                    prompt, {"chars_min": 1},
                    tags=tags,
                    max_tokens=self._max_tokens(),
                    needs_thinking=False,
                    timeout_s=self._timeout_s())
                if ctx.verbose:
                    print(f"    LLAAT submit(kind=text) → task {tid}")
            if kind != "claude":
                task = ctx.client.wait(tid)
        except LlaatUnreachable as exc:               # 环境类 ⇒ 退避/救火 ⇒ rc=3
            self._log(ctx, spec, t0, 0, self._session_tool_calls(node_id), fails=1, note=f"LLAAT 不可达:{exc}")
            return StageResult(ST_ENV, None, EXIT_ENV, f"LLAAT 不可达：{exc}")
        except LlaatError as exc:                     # 拒收/协议错 ⇒ 该轮不算数 ⇒ rc 形状
            self._log(ctx, spec, t0, 0, self._session_tool_calls(node_id), fails=1, note=f"LLAAT 拒绝:{exc}")
            return StageResult(ST_REWORK, None, EXIT_SHAPE, f"LLAAT 拒收/协议错：{exc}")
        state = str(task.get("state"))
        receipt: Dict[str, Any] = {
            "task_id": tid, "state": state, "prompt_chars": len(prompt)}
        if tool_profile is not None:
            receipt.update({
                "kind": "claude", "tool_profile": tool_profile,
                "stderr_tail": str(task.get("stderr_tail") or ""),
                "rc": task.get("rc"),
                "max_turns_hit": bool(task.get("max_turns_hit")),
                "empty_output": bool(task.get("empty_output")),
                "raw_stdout": str(task.get("raw_stdout") or ""),
            })
        receipts: List[Dict[str, Any]] = [receipt]
        if state != "done":
            err = str(task.get("error") or "")
            stderr = str(task.get("stderr_tail") or "")
            raw_stdout = str(task.get("raw_stdout") or "")
            self._log(ctx, spec, t0, 0, self._session_tool_calls(node_id), fails=1, note=f"LLAAT state={state}")
            if "超时" in err:
                return StageResult(ST_ABORT, None, EXIT_TIMEOUT,
                                   f"LLAAT 任务 {tid} 超时（不重试）：{err}", receipts)
            if task.get("max_turns_hit"):
                return StageResult(ST_ABORT, None, EXIT_SHAPE,
                                   f"claude 达到最大回合数（未产出正文）：{err}", receipts)
            if task.get("empty_output") and not stderr.strip() and not raw_stdout.strip():
                return StageResult(ST_ABORT, None, EXIT_SHAPE,
                                   f"claude 空输出且无任何诊断：{err}", receipts)
            return StageResult(ST_ENV, None, EXIT_ENV,
                               f"LLAAT 任务 {tid} state={state} error={err!r}",
                               receipts)
        raw = str(task.get("text") or "")

        # ---- 3+4 定产物：agent 自己写了就用它，否则筛 stdout 并落盘（D-B 兜底）----
        apath.parent.mkdir(parents=True, exist_ok=True)
        after = self._stamp(apath)
        if after is not None and after != before and after[1] > 0:
            # ★ agent 自己把产物写进文件了（write/edit/bash 重定向）⇒ 采用，**绝不覆盖**。
            #   2026-10-17 实测：agent 写了 25362 字节的真产物，旧实现无条件用 stdout
            #   （21 行命令回显，193 字节）把它覆盖掉 —— 那一拍等于白跑。
            by = "agent"
            body = apath.read_text(encoding="utf-8", errors="replace")
            if ctx.verbose:
                print(f"    产物由 agent 自己写入（{len(body)} 字）⇒ 采用，不覆盖")
        else:
            by = "driver"
            body = self._sieve(raw)
            # ★ JSON 产物必须从「报告 + 围栏 JSON」里抠出纯 JSON。
            #   现场：fidelity-10.json 被写成了一篇 Markdown 审核报告（末尾才是 ```json），
            #   fidelity-gate 用 json.loads 整文件 ⇒ 判据不过 ⇒ 交付层停住。
            if str(spec.artifact).endswith(".json"):
                j = self._sieve_json(body)
                if j is not None:
                    body = j
            # ★ 空回吐 ⇒ 不覆盖骨架、直接判没交。
            #   太短/仍是骨架的情况交给收口闸（stage-filled）判 —— 那里有明确的长度线，
            #   也不会误伤离线测试里「stdout=短文本」的通道断言。
            if not body.strip():
                return StageResult(ST_REWORK, str(apath), EXIT_JUDGE,
                                   "agent 未落盘且回吐正文为空", receipts)
            apath.write_text(body + ("\n" if body and not body.endswith("\n") else ""),
                             encoding="utf-8")
            if ctx.verbose:
                print(f"    LLAAT 回吐 {len(raw)} 字 → 筛出正文 {len(body)} 字 → 落盘")
        # ★ ⑨ 的旁产物：text 模式下模型不能写第二个文件，驱动器从 FINAL.md 里
        #   拆出 ```jsonl 块 / CLAIM 锚点，落成 claims.jsonl（⑩ 要读它）。
        if str(spec.artifact) == "FINAL.md":
            self._derive_claims(apath, ctx.staging_dir)
        receipts.append({"artifact": str(apath), "body_chars": len(body),
                         "artifact_by": by})

        # ---- 5 判（收口闸）----
        rc = Gate.check(spec.gate, apath, ctx.files) if spec.gate else RC_CLOSE
        if ctx.verbose:
            print(f"    收口闸 {spec.gate} → rc={rc}（{Gate.rc_name(rc)}）")

        # ---- 6 pi 侧日志（每拍：耗时/产出/工具调用/失败数；§2.13）----
        tool_calls = max(int(task.get("tool_calls") or 0),
                         self._session_tool_calls(node_id))
        self._log(ctx, spec, t0, len(body), tool_calls,
                  fails=0, gate=spec.gate, rc=rc)

        if rc == RC_CLOSE:
            return StageResult(ST_OK, str(apath), EXIT_DONE, f"收口（正文 {len(body)} 字）", receipts)
        if rc == RC_REWORK:
            return StageResult(ST_REWORK, str(apath), EXIT_JUDGE, "收口闸打回（rc=1：判据不过）", receipts)
        # rc == RC_MATERIAL：材料错 ⇒ 形状不合（该轮不算数，交由编排器回退重试）
        return StageResult(ST_REWORK, str(apath), EXIT_SHAPE, "收口闸材料错（rc=2：形状不合）", receipts)

    # ---------------------------------------------------------------- 内部
    @staticmethod
    def _max_tokens() -> int:
        """这一拍允许模型吐的 token 上限（请求级，写进 LLAAT 的 Task.max_tokens）。

        ★ 2026-10-18 修（orch 之前**从不传**）：
          LLAAT 侧 ``queue.py`` Task 的 ``max_tokens`` 默认 **2048**，取不到就按它跑。
          实测坏象：一拍的 prompt 就有 5024 字（≈4k tokens），而 L4 要 agent 落一份
          「现象表 + 成功判据表 + 边界」的完整文档 —— **2048 tokens 写不完**，模型在半途
          被掐断，pi 报 ``Stream ended without finish_reason`` 并以退出码 1 结束，
          LLAAT 机械判据判 failed ⇒ 环节 0 从 00:17 到 03:10 失败了 8 次，整条流水线
          从未推进到环节 3 的逻辑树。

          服务端 ``dflash serve --max-tokens 8192`` ⇒ 上限必须 ≤ 8192，否则被服务端拒。
          可用环境变量 ``ORCH_MAX_TOKENS`` 覆盖（写样式/换模型时调这一个旋钮即可）。
        """
        return _env_int("ORCH_MAX_TOKENS", DEFAULT_MAX_TOKENS)

    @staticmethod
    def _extensions(ctx: StageContext) -> List[str]:
        """本环节要挂给 pi 的扩展（绝对路径；文件不存在就跳过）。

        ★ 目录 `pi-extensions/` 是「按 role 分派工具」的落点：
          node 环节挂「只读纪律类」扩展（拒读大文件）；
          tree 环节由 kernel 自己拉内核，不走这里。
          explore3 当年就是这么用 `-e` 按轮次挂扩展的，orch 之前 `extensions` 是空的。
        """
        out: List[str] = []
        # no-full-read：拦「单次」全量读；read-budget：拦「累计」读取超预算（★ 前者被分段读和
        #   `grep -n ""` 绕过了，实测 src-81 被整篇读了 1.7 遍、write 调用 0 次）；
        # no-loop：环路熔断（防重复回执空转）。
        # ★ no-loop 是 2026-10-18 00:17 补的：实测 23 次调用里同一条 ls 重复 8 次、
        #   产物一个字没写 —— 与 explore3 时代同一个坑，只挂拒读扩展挡不住这个。
        # ★ rag-recall（2026-10-18 13:30）：**给能力**而不是加门禁。
        #   它把检索内核搬到 agent 手边 —— 说人话就能取回逐字原文 + 出处，
        #   比 grep 好用 ⇒ agent 自愿不去整篇读（此前靠禁读清单拦，它照样绕，
        #   249 行的 src-81 被分段读完，41 次提交全停在 n=0）。
        # ★ 2026-10-18 17:40：no-loop 换成 force-answer。
        #   no-loop 只劝、且把 recall 列为「免费工具」—— 模型于是从 bash 换到 recall，
        #   14:32 那拍连发 13 次 recall、上下文顶到 22K、一个字没写。
        #   force-answer 的做法：禁 bash / 限总调用次数 / 到点关掉所有工具、直接要正文。
        for name in ("no-full-read.ts", "force-answer.ts", "rag-recall.ts"):
            p = ctx.root / "config" / "pi-extensions" / name
            if p.exists():
                out.append(str(p))
        return out

    @staticmethod
    def _seed_artifact(spec: Any, ctx: StageContext) -> None:
        """提交前把产物预置成骨架（只对 Markdown；JSON 不预置）。

        ★ 为什么必须预置：L4 的自检命令如果查一个不存在的文件，只会回空输出 + exit 1。
          模型读不出「还没写」和「结论就是空」的区别（doc 91 的根因，今晚 42 次提交又踩一遍）。
          预置骨架后，自检第一眼就是「文件在、但带 ORCH-SEED」——这是**未完成**，
          不是**结论为空**。骨架带 `ORCH-SEED` 标记，收口闸会拒绝未填的骨架。
        ★ 不覆盖已有真产物：文件存在、非空、且不带 ORCH-SEED ⇒ 保留。
        """
        if not spec.artifact or str(spec.artifact).endswith(".json"):
            return False
        # ★ n=9（FINAL.md）不预置：FINAL.md 是否存在是「交付是否真的完成」的判据之一，
        #   预置一个骨架会让「9 失败」的现场看起来像「交付已完成」（tests 已经抓到）。
        if int(getattr(spec, "n", 0)) == 9:
            return False
        apath = ctx.artifact_path(spec)
        try:
            if apath.exists() and apath.stat().st_size > 0:
                old = apath.read_text(encoding="utf-8", errors="replace")
                # 已有真产物（非骨架、且够长）⇒ 不覆盖
                if "ORCH-SEED" not in old and len(old.strip()) >= 120:
                    return False
            skel = ctx.root / "prompts" / "skeletons" / ("%s.md" % spec.n)
            if skel.exists():
                text = skel.read_text(encoding="utf-8")
            else:
                text = ("<!-- ORCH-SEED n=%s：这是骨架，不是产物；必须整篇覆盖 -->\n"
                        "# %s\n\n## 一、产物\n\n（待填）\n" % (spec.n, spec.name))
            apath.parent.mkdir(parents=True, exist_ok=True)
            apath.write_text(text, encoding="utf-8")
            return True
        except OSError:
            return False

    @staticmethod
    def _agent_env(spec: Any) -> Dict[str, str]:
        """传给 pi 的工具面环境变量（force-answer 扩展读）。

        ★ 禁 bash：本工作区实测 738 次 bash（ls/grep/find 满仓库翻），产物一个字没写。
          对「拿材料写产物」的 node 环节，bash 的唯一作用就是探索 —— 不给这条路。
          read 仍保留（按行数预算），recall 保留（说人话检索，带出处）。
        """
        return {
            # 2026-10-24：pi/claude 默认输出上限 4096，会掐断 stage 2；与任务 max_tokens 对齐
            "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(NodeExecutor._max_tokens()),
            "ORCH_ANSWER_AFTER": os.environ.get("ORCH_ANSWER_AFTER", "8"),
            "ORCH_ANSWER_REPEAT": os.environ.get("ORCH_ANSWER_REPEAT", "3"),
            "ORCH_TOOL_ALLOW": os.environ.get("ORCH_TOOL_ALLOW", "read,write,edit,recall"),
            "ORCH_ANSWER_INSTRUCTION": NodeExecutor._answer_instruction(spec),
            "ORCH_READ_BUDGET_LINES": os.environ.get("ORCH_READ_BUDGET_LINES", "150"),
        }

    @staticmethod
    def _answer_instruction(spec: Any) -> str:
        if str(spec.artifact).endswith(".json"):
            return "直接输出**一个 JSON 对象**（不要围栏、不要解释），键按 L1/L4 的要求。"
        return "直接输出**完整的 Markdown 正文**（从一级标题开始），不要解释、不要前缀。"

    @staticmethod
    def _timeout_s() -> int:
        try:
            return int(os.environ.get("ORCH_AGENT_TIMEOUT_S", "1500"))
        except (TypeError, ValueError):
            return 1500

    @staticmethod
    def _session_tool_calls(node_id: str) -> int:
        """从 pi 会话文件里数本拍的工具调用次数（失败时也能看到它到底干了什么）。

        LLAAT 的 Task 记录里没有 tool_calls 字段，旧日志恒为 0 —— 看不出现场。
        pi 的会话文件按 `<ts>_<node_id>.jsonl` 命名，逐行 JSON，assistant 的
        `toolCall` 就是一次调用。这里只读这一个文件，不扫全库。
        """
        if not node_id:
            return 0
        try:
            base = Path.home() / ".pi" / "agent" / "sessions"
            files = list(base.glob("**/*_%s.jsonl" % node_id))
            if not files:
                return 0
            f = max(files, key=lambda x: x.stat().st_mtime)
            n = 0
            with f.open(encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    try:
                        row = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if row.get("type") != "message":
                        continue
                    msg = row.get("message") or {}
                    if msg.get("role") != "assistant":
                        continue
                    for c in (msg.get("content") or []):
                        if isinstance(c, dict) and c.get("type") == "toolCall":
                            n += 1
            return n
        except (OSError, ValueError):
            return 0

    @staticmethod
    def _write_deny_list(spec: Any, ctx: StageContext) -> Any:
        """把本环节 materials 写成工作区下的 ``.read-deny.txt``（一行一个绝对路径）。

        ★★ 2026-10-18 11:40（by WorkBuddy）—— 从「黑名单」升级为「**白名单**」。
          现场证据（不是推测）：回看 `~/.pi/agent/sessions/.../2026-10-18T00-57-11-468Z_*.jsonl`，
          agent 的第一步 `ls -la` 之后，接着 cat 了 orch **自己写在本目录里的调试副产物**
          `.prompt-manifest.json`（18,388 字节 = 整份 prompt 的副本）——
          这一条 toolResult 就 9,439 字，上下文从 5,024 字瞬间顶到 **22,839 tokens**；
          三分钟后服务端开始报 `Stream ended without finish_reason`，
          pi 把错误消息从上下文删掉（`context_edit replacement:null`）后**原样重试**，
          直到 no-loop 判循环 abort ⇒ 环节 0 连败 **41 次 submit，一次都没活着走完**。

          原实现是黑名单：列「orch 仓库 + inputs 里的大文件」。
          但工作区里**不是材料的东西**（`.prompt-manifest.json` / `ledger.jsonl` /
          `pi-log.jsonl` / `rescue.jsonl` / `.read-deny.txt`）一个都不在名单里 ——
          它们恰恰是最大、最诱人、最不该读的那几个。

          ⇒ 新规矩：本目录里**只有本环节声明的材料**可读，其余一切文件进禁读清单。
            materials 之外的东西一个都不给它看见，就不用指望它「自觉地不去读」。
        """
        from design_system.infrastructure.execution.rag import MAX_CHUNK_CHARS  # 仅用于确认模块可用
        deny: List[str] = []
        # ★ 上游仓库本身也进清单（目录项，扩展按前缀匹配）。
        #   实测三轮下来它反复 `ls -la ~/night/orch/REQ/ ; ls ~/night/orch/`（单轮 6 次），
        #   在仓库里翻找「已有的东西」—— 因为 pi 的默认人格是 coding agent，训练它先探索代码库。
        #   而我们要它做的是**拿材料写产物**，不 exploration。
        #   工作区在 `~/night/orch-workspace/`（仓库之外），所以不会误伤自己的产物。
        try:
            deny.append(str(ctx.root.resolve()) + "/")
        except Exception:                                     # noqa: BLE001
            pass
        # ---- 本环节允许读的材料（白名单）----
        allow: List[str] = []
        try:
            for pat in (spec.inputs or []):
                if pat == "@req":
                    cands = [ctx.root / "REQ" / ("%s.md" % ctx.req_id)]
                else:
                    cands = sorted(ctx.staging_dir.glob(pat))
                for f in cands:
                    if f.is_file():
                        allow.append(str(f.resolve()))
        except Exception:                                     # noqa: BLE001
            pass
        # ★ 材料本身不进名单 —— 交给 no-full-read 的行数预算管（整读拒、区间补读放行）。
        #   过去把 inputs 里的大文件写进 deny，与 L2「要原文就用 read 自己取原文」的口径
        #   直接打架：agent 被允许去读、读了又被拒，于是反复换路径碰运气（正是 ring 痛点）。
        # ---- 其余一律禁：工作区里的调试副产物 / 点文件 / 账本 ----
        try:
            for f in sorted(ctx.staging_dir.iterdir()):
                try:
                    rp = str(f.resolve())
                except OSError:
                    continue
                if not f.is_file():
                    continue
                if rp in allow:
                    continue
                # ★ 产物自身必须可读可写：模型写完常常要 read 回来核对，
                #   把它禁掉等于让它在最后一步失明（上面桩测已经复现过一次）。
                if str(spec.artifact) and f.name == str(spec.artifact):
                    continue
                if f.name.startswith("."):
                    deny.append(rp)          # .prompt-manifest.json 等（元凶）
                    continue
                if f.suffix in (".jsonl", ".json", ".txt", ".log"):
                    deny.append(rp)          # ledger / pi-log / rescue / manifest
                    continue
                deny.append(rp)              # 白名单之外的 md 等：也一并禁（不是本环节材料）
        except Exception:                                     # noqa: BLE001
            pass
        # ---- REQ 目录：不再整目录禁（会前缀误伤本 req 的材料），只禁別的需求 ----
        try:
            reqd = (ctx.root / "REQ").resolve()
            if reqd.is_dir():
                for f in sorted(reqd.iterdir()):
                    if f.is_file() and str(f.resolve()) not in allow:
                        deny.append(str(f.resolve()))
        except Exception:                                     # noqa: BLE001
            pass
        out = ctx.staging_dir / ".read-deny.txt"
        try:
            body = "\n".join(["# 本环节禁读清单：这些文件的原文已在 L2 的「材料摘录」里",
                               "# 生成者：orch/node_exec._write_deny_list（别手改）", ""] + deny) + "\n"
            out.write_text(body, encoding="utf-8")
        except OSError:
            return None
        if ctx.verbose:
            print("    禁读清单 → %s（%d 个文件）" % (out, len(deny)))
        return out

    @staticmethod
    def _sieve_json(text: str) -> Optional[str]:
        """从「报告 + 围栏 JSON」里抠出一个可解析的 JSON 对象（纯 JSON 文本）。

        ★ 2026-10-19 现场：review-08 模型回吐 1104 字（外层 {verdict,must_fix,ledger}），
          旧实现从每个 `{` 都 raw_decode 并取**最后一个** ⇒ 抠到嵌套的 must_fix 项，
          外层 verdict 丢了 ⇒ 审核闸打回、仲裁拿不到 must_fix、整条交付停住。
        现在优先取**顶层**对象；顶层有多个时优先带 verdict/must_fix 的那个。
        """
        import re as _re
        raw = text or ""
        dec = json.JSONDecoder()

        def _prefer(objs):
            for obj in reversed(objs):
                if isinstance(obj, dict) and ("verdict" in obj or "must_fix" in obj):
                    return obj
            return objs[-1] if objs else None

        # ① 围栏块：优先带 verdict/must_fix 的；否则最后一个
        fenced = []
        for b in _re.findall(r"```json\s*\n(.*?)\n```", raw, _re.S):
            try:
                obj = json.loads(b)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                fenced.append(obj)
        if fenced:
            obj = _prefer(fenced)
            return json.dumps(obj, ensure_ascii=False, indent=2) if obj is not None else None

        # ② 顶层扫描：解析一个对象后跳过它的整个长度，嵌套对象不再单独计数
        objs = []
        i = 0
        while i < len(raw):
            m = raw.find("{", i)
            if m < 0:
                break
            try:
                obj, endpos = dec.raw_decode(raw[m:])
            except json.JSONDecodeError:
                i = m + 1
                continue
            if isinstance(obj, dict):
                objs.append(obj)
                i = m + max(1, endpos)
            else:
                i = m + 1
        obj = _prefer(objs)
        return json.dumps(obj, ensure_ascii=False, indent=2) if obj is not None else None

    @staticmethod
    def _derive_claims(final_path: Any, staging_dir: Any) -> None:
        """从 FINAL.md 拆出 claims.jsonl（已有则不动）。

        优先级：① 末尾的 ```jsonl 块；② `<!-- CLAIM:c-… kind=… src=… -->` 锚点；
        ③ 兜底：每个 `## ` 小节一条 claim（src 指 07-迭代计划.md）。
        """
        import re as _re
        final_path = Path(final_path)
        claims_path = Path(staging_dir) / "claims.jsonl"
        try:
            if claims_path.exists() and claims_path.stat().st_size > 0:
                return
            text = final_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        rows: List[Dict[str, Any]] = []
        m = _re.search(r"```jsonl\s*\n(.*?)\n```", text, _re.S)
        if m:
            for line in m.group(1).splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(obj, dict) and obj.get("claim_id"):
                    rows.append(obj)
        if not rows:
            for mm in _re.finditer(
                    r"<!--\s*CLAIM:(c-\d+)\s+kind=(\S+)\s+src=([^\s]+)\s*-->", text):
                cid, kind, src = mm.groups()
                before = text[:mm.start()].rstrip().splitlines()
                tline = before[-1].lstrip("-* ").strip() if before else cid
                rows.append({"claim_id": cid, "text": tline[:200], "kind": kind,
                             "src": {"file": "07-迭代计划.md", "lines": []},
                             "judge_cmd": "test -s FINAL.md",
                             "rollback_cmd": "cp FINAL.md.bak FINAL.md"})
        if not rows:
            kind_of = {"设计理念": "理念", "流程图": "流程图", "施工清单": "施工清单"}
            n = 0
            for line in text.splitlines():
                s = line.strip()
                if not s.startswith("## "):
                    continue
                title = s[3:].strip()
                kind = "施工清单"
                for key, val in kind_of.items():
                    if key in title:
                        kind = val
                        break
                n += 1
                rows.append({"claim_id": "c-%03d" % n,
                             "text": "FINAL 小节：%s" % title, "kind": kind,
                             "src": {"file": "07-迭代计划.md", "lines": []},
                             "judge_cmd": "test -s FINAL.md",
                             "rollback_cmd": "cp FINAL.md.bak FINAL.md"})
        if not rows:
            rows.append({"claim_id": "c-001", "text": "FINAL.md 压缩稿",
                         "kind": "施工清单",
                         "src": {"file": "07-迭代计划.md", "lines": []},
                         "judge_cmd": "test -s FINAL.md",
                         "rollback_cmd": "cp FINAL.md.bak FINAL.md"})
        try:
            claims_path.write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                encoding="utf-8")
        except OSError:
            pass

    @staticmethod
    def _stamp(p: Any) -> Optional[Tuple[int, int]]:
        """产物的 (mtime_ns, size)；不存在 ⇒ None。用于判「agent 有没有自己写产物」。"""
        try:
            st = Path(p).stat()
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    @staticmethod
    def _collect_inputs(spec: Any, ctx: StageContext, asm: Any = None) -> str:
        """按 ``spec.inputs`` 收集上游材料，生成一份**清单**（不灌全文）。

        ★ 2026-10-17 新增：修的是「node 环节之间没有材料传递」——
          此前只有 form=tree 有 input_globs，0/1/2/8/9/10 的 L2「已有材料」永远是空壳
          （实测 201 字，全是模板里那段说明文字），agent 只能自己 ls/cat 满目录找上下文。

        为什么给清单而不是全文：源材料 src-81 一类有 12KB，全塞进 L2 会把 4000 字预算
        顶爆、被截断成没用的碎片。清单（路径 + 字数 + 首行）+「要原文用 read 自己取」
        既省预算，也让 agent 的每一步读取都留得下痕迹。

        ``@req`` 是特殊值：指向 ``REQ/<req_id>.md``（在 root 下，不在 staging 下）。
        """
        lines: List[str] = []
        items: List[Tuple[str, str]] = []
        seen = set()
        for pat in (getattr(spec, "inputs", None) or []):
            if pat == "@req":
                cands = [ctx.root / "REQ" / ("%s.md" % ctx.req_id)]
            else:
                cands = sorted(ctx.staging_dir.glob(pat))
            for f in cands:
                if not f.is_file() or f.name in seen:
                    continue
                seen.add(f.name)
                try:
                    text = f.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                head = next((ln.strip() for ln in text.splitlines() if ln.strip()), "（空文件）")
                line = ("- `%s`（%d 字 / %d 行）首行：%s"
                        % (f, len(text), text.count("\n") + 1, head[:70]))
                lines.append(line)
                items.append((str(f), text))

        if not lines:
            return ""

        # ★ 2026-10-18 18:10：写重环节（1/2）的上游产物只有几千字，直接给全文，别只给摘录。
        #   摘录 1800 字对「需求结构化 / 选驱动」不够：它要逐条承接 00 表的每一行。
        if getattr(spec, "io", "") == "write-heavy":
            def _wprio(item):
                name = Path(item[0]).name
                if name.startswith("00-") or name.startswith("01-"):
                    return 0
                if name.startswith("REQ"):
                    return 1
                return 2
            ordered = sorted(items, key=lambda it: (_wprio(it), Path(it[0]).name))
            out = ["## 上游材料（本环节要承接的原文）", ""]
            used = 0
            limit = 9000
            for path, text in ordered:
                name = Path(path).name
                if used >= limit:
                    break
                take = text[: max(0, limit - used)]
                out.append("### %s\n%s" % (name, take))
                used += len(take)
                if len(take) < len(text):
                    out.append("…（因总量上限截断）")
            return "\n\n".join(out)

        # ★ 2026-10-18 18:00：text 模式下模型**没有 read 工具**，读重环节必须把上游原文
        #   直接放进 prompt。优先放 07-*.md / FINAL.md（本环节要通读的对象），其次 REQ，
        #   其余文件只给节选。总量 20K 字（budget 在 promptasm 里同步放宽到 22K）。
        if getattr(spec, "io", "") == "read-heavy":
            def _prio(item):
                path, _ = item
                name = Path(path).name
                if ("07-" in name) or name.startswith("FINAL"):
                    return 0
                if name.startswith("REQ") or name.endswith("/REQ"):
                    return 1
                return 2

            ordered = sorted(items, key=lambda it: (_prio(it), Path(it[0]).name))
            out = ["## 上游材料（本环节要通读的东西；驱动器已按优先级取原文）", ""]
            used = 0
            limit = 38000
            for path, text in ordered:
                name = Path(path).name
                if used >= limit:
                    break
                if _prio((path, text)) <= 1:
                    take = text[: max(0, limit - used)]
                    out.append("### %s（全文）\n%s" % (name, take))
                    used += len(take)
                    if len(take) < len(text):
                        out.append("…（因总量上限截断）")
                else:
                    take = text[:1200]
                    out.append("### %s（节选，前 1200 字）\n%s" % (name, take))
                    used += len(take)
            return "\n\n".join(out)

        # ★★ 2026-10-18 02:20：这里从「给清单让 agent 自己去读」换成「**检索好摘录直接给它**」。
        #   换成它的原因（实测）：agent 会把 src-81（248 行）整篇读 1 次 + 分段读 4 次覆盖整篇，
        #   src-89 同理 —— read 覆盖 690 行而材料只有 396 行，预算全花在读上、write 调用 0 次。
        #   现在按「本拍要什么 = REQ 首行 + L1 骨架」检索出 top-K 块，直接喂原文片段。
        #   下面那行「清单」保留：它告诉模型**还有哪些文件存在**，需要时按行号区间精确 read。
        query = rag.build_query(
            req_head=NodeExecutor._req_head(ctx),
            l1_text=(asm._read(spec.prompt) if asm is not None else "") or "",
        )
        chunks = rag.chunks_from_files(items)
        # ★ 2026-10-18 13:30：把同一份切块落进工作区，交给 pi 的 recall 扩展在线检索。
        #   与 L2 摘录同源 ⇒ agent 用 recall 取回的原文和摘录逐字一致，它一比对就信得过。
        #   （替代思路：靠禁读清单挡住它读原文 —— 门禁越严它越要绕，实测无效。）
        try:
            n_idx = rag.dump_index(chunks, str(ctx.staging_dir / rag.INDEX_FILE))
            if ctx.verbose and n_idx:
                print(f"    RAG 索引 → {rag.INDEX_FILE}（{n_idx} 块）")
        except Exception:                                     # noqa: BLE001
            pass
        excerpt = rag.render(chunks, query)
        head_out = ["## 上游材料清单（本环节**该读**的东西；下方摘录已替你取好）", ""] + lines
        if not excerpt:
            return ("\n".join(head_out)
                    + "\n\n★ 要原文就用 `recall(\"你想找什么\")`，它返回逐字原文 + 出处。"
                    + "\n★ 清单之外的文件不是这一拍的材料；引用的每一处都要指到「文件:行」。")
        tail = ("\n\n## 本拍**未**选入摘录、但存在的材料\n"
                + "\n".join(lines)
                + "\n★ 需要它们就用 `recall(\"你想找什么\")` 取回来（逐字原文 + 出处，不占预算）。")
        return excerpt + tail

    @staticmethod
    def _req_head(ctx: StageContext, limit: int = 200) -> str:
        """REQ/<req_id>.md 的第一行 = 用户原话，是检索 query 里最有信息量的部分。"""
        try:
            req = ctx.root / "REQ" / ("%s.md" % ctx.req_id)
            first = next((ln.strip() for ln in
                          req.read_text(encoding="utf-8", errors="replace").splitlines()
                          if ln.strip()), "")
            return first[:limit]
        except OSError:
            return ""

    @staticmethod
    def _headings(text: str, limit: int = 5) -> List[str]:
        """抽 markdown 标题做章节导航：``L12 起因`` / ``L48 二、它由什么组成``。"""
        out: List[str] = []
        for i, raw in enumerate(text.splitlines(), 1):
            s = raw.strip()
            if not s.startswith("#"):
                continue
            title = s.lstrip("#").strip()
            if not title:
                continue
            out.append("L%d %s" % (i, title[:24]))
            if len(out) >= limit:
                break
        return out

    @staticmethod
    def _sieve(text: str) -> str:
        """筛（typebox 最简实现）：有 ``` 围栏 ⇒ 取最后一个围栏内的正文；否则整体当正文。

        理由：agent 会话的 stdout 常带一层说明 + 一段围栏正文，
        驱动器要落的是**围栏里的正文**，不是 stdout 的噪声。
        """
        raw = (text or "").strip()
        t = raw
        # ★ 只有「整段就是一个围栏块」才剥壳。旧实现取最后一个围栏块 ——
        #   交付稿里有多个 ``` 图时，它会把正文全丢掉，只留最后一张流程图
        #   （现场：stage 9 的 FINAL.md 只剩 466 字的流程图）。
        if raw.startswith("```") and raw.rstrip().endswith("```") and raw.count("```") == 2:
            block = raw.split("```")[1]
            lines = block.split("\n")
            if lines:
                lines = lines[1:]          # 丢掉 "```lang"
            t = "\n".join(lines).strip()
        # ★ text 模式常见：模型先寒暄两句再给正文。从第一个一级标题起截取。
        if not t.lstrip().startswith("#") and "\n# " in t:
            t = t[t.index("\n# ") + 1:].strip()
        return t

    @staticmethod
    def _log(ctx: StageContext, spec: Any, t0: float, out_chars: int,
             tool_calls: int, fails: int, **extra: Any) -> None:
        try:
            PiLog(ctx.staging_dir / "pi-log.jsonl").record(
                beat=f"stage-{spec.n}", seconds=monotonic() - t0,
                out_chars=out_chars, tool_calls=tool_calls, fails=fails,
                stage=spec.n, **extra)
        except Exception:  # noqa: BLE001 — 日志失败不该拖垮主链
            pass
