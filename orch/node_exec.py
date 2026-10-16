"""orch/node_exec —— form=node 的执行器（一拍）。

一拍 = 装配 prompt（≤预算字）→ 经 LLAAT 调模型 → 筛（typebox）→ 驱动器落盘（D-B）
       → 判（收口闸）→ StageResult。

★ 模型调用**一律经 LLAAT**（§S1）；本模块**不直连 pi**（不起任何进程）。
★ 投递通道 D-B：模型**回吐正文**，**驱动器落盘**（模型不写文件）。
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from common.clock import monotonic
from common.llaat import LlaatError, LlaatUnreachable
from common.pi_log import PiLog
from orch.executor import (
    EXIT_DONE, EXIT_ENV, EXIT_JUDGE, EXIT_SHAPE,
    ST_ENV, ST_OK, ST_REWORK, StageContext, StageResult)
from orch.gate import RC_CLOSE, RC_MATERIAL, RC_REWORK, Gate
from orch.promptasm import PromptAsm


class NodeExecutor:
    """form=node 的执行器。"""

    def run(self, spec: Any, ctx: StageContext) -> StageResult:
        t0 = monotonic()
        # ---- 1 装配 prompt ----
        asm = PromptAsm.from_env(ctx.root)
        built = asm.assemble_report(spec, ctx)
        prompt, report = built["text"], built["report"]
        if ctx.verbose:
            for ln in report.lines():
                print("    " + ln)

        # ---- 2 经 LLAAT 调模型（拍）----
        #   node = 一次 pi 无状态会话（§2.6/§2.7）：提交 kind=agent，workdir=staging/<req>；
        #   判据分两层：LLAAT 机械判据（退出码 0，形状层）+ 收口闸（内容层，见第 5 步）。
        #   ★ §2.9 环境类：LLAAT 不可达/协议错一律**归类为 StageResult**，绝不抛裸异常
        #     （否则点火壳会以裸 traceback + rc=1 崩，而非设计的 rc=3）。
        try:
            tid = ctx.client.submit_agent(
                prompt, workdir=str(ctx.staging_dir), agent="pi",
                tags={"stage": spec.n, "name": spec.name, "artifact": spec.artifact,
                      "form": spec.form},
                expect_files=[])
            if ctx.verbose:
                print(f"    LLAAT submit(kind=agent) → task {tid}")
            task = ctx.client.wait(tid)
        except LlaatUnreachable as exc:               # 环境类 ⇒ 退避/救火 ⇒ rc=3
            self._log(ctx, spec, t0, 0, 0, fails=1, note=f"LLAAT 不可达:{exc}")
            return StageResult(ST_ENV, None, EXIT_ENV, f"LLAAT 不可达：{exc}")
        except LlaatError as exc:                     # 拒收/协议错 ⇒ 该轮不算数 ⇒ rc 形状
            self._log(ctx, spec, t0, 0, 0, fails=1, note=f"LLAAT 拒绝:{exc}")
            return StageResult(ST_REWORK, None, EXIT_SHAPE, f"LLAAT 拒收/协议错：{exc}")
        state = str(task.get("state"))
        receipts: List[Dict[str, Any]] = [
            {"task_id": tid, "state": state, "prompt_chars": len(prompt)}]
        if state != "done":
            self._log(ctx, spec, t0, 0, 0, fails=1, note=f"LLAAT state={state}")
            return StageResult(ST_ENV, None, EXIT_ENV,
                               f"LLAAT 任务 {tid} state={state} error={task.get('error')!r}",
                               receipts)
        raw = str(task.get("text") or "")

        # ---- 3 筛（typebox 最简实现）----
        body = self._sieve(raw)
        if ctx.verbose:
            print(f"    LLAAT 回吐 {len(raw)} 字 → 筛出正文 {len(body)} 字")

        # ---- 4 驱动器落盘（D-B）----
        apath = ctx.artifact_path(spec)
        apath.parent.mkdir(parents=True, exist_ok=True)
        apath.write_text(body + ("\n" if body and not body.endswith("\n") else ""),
                         encoding="utf-8")
        receipts.append({"artifact": str(apath), "body_chars": len(body)})
        if ctx.verbose:
            print(f"    落盘 → {apath}")

        # ---- 5 判（收口闸）----
        rc = Gate.check(spec.gate, apath) if spec.gate else RC_CLOSE
        if ctx.verbose:
            print(f"    收口闸 {spec.gate} → rc={rc}（{Gate.rc_name(rc)}）")

        # ---- 6 pi 侧日志（每拍：耗时/产出/工具调用/失败数；§2.13）----
        self._log(ctx, spec, t0, len(body), int(task.get("tool_calls") or 0),
                  fails=0, gate=spec.gate, rc=rc)

        if rc == RC_CLOSE:
            return StageResult(ST_OK, str(apath), EXIT_DONE, f"收口（正文 {len(body)} 字）", receipts)
        if rc == RC_REWORK:
            return StageResult(ST_REWORK, str(apath), EXIT_JUDGE, "收口闸打回（rc=1：判据不过）", receipts)
        # rc == RC_MATERIAL：材料错 ⇒ 形状不合（该轮不算数，交由编排器回退重试）
        return StageResult(ST_REWORK, str(apath), EXIT_SHAPE, "收口闸材料错（rc=2：形状不合）", receipts)

    # ---------------------------------------------------------------- 内部
    @staticmethod
    def _sieve(text: str) -> str:
        """筛（typebox 最简实现）：有 ``` 围栏 ⇒ 取最后一个围栏内的正文；否则整体当正文。

        理由：agent 会话的 stdout 常带一层说明 + 一段围栏正文，
        驱动器要落的是**围栏里的正文**，不是 stdout 的噪声。
        """
        t = (text or "").strip()
        if "```" in t:
            parts = t.split("```")
            if len(parts) >= 3:
                block = parts[-2]
                lines = block.split("\n")
                # 围栏开口行 "```lang" 的 lang 会落在 block 首行 ⇒ 一律丢掉首行
                if lines:
                    lines = lines[1:]
                t = "\n".join(lines).strip()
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
