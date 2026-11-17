"""orch.tree_exec —— form=tree 的执行器（★ T04 接线）。

职责（架构文档 §2.4 / 类图 TreeExecutor）：

* 取 ``input_globs`` 的上游产物 → 组 ``argv``（替换 ``{input}`` / ``{run_id}`` / ``{frame}``）
  → 起**内核子进程** ``bin/tree`` → 读回 ``produces`` / ``pending`` → 组 ``StageResult``。

铁律：

* 外层**不 import 内核内部模块** —— 只经 ``bin/tree`` 子进程（分层铁律，§六）；
* 内核 ``rc`` 映射进 :class:`StageResult`：``produces`` 存在且非空 ⇒ ``ok``；
* **内核未就绪 / 失败时返回明确错误，绝不静默当成功**。

测试钩子：环境变量 ``ORCH_TREE_OFFLINE=1`` ⇒ 给内核追加 ``--offline``（用桩 runner，不接模型）。
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from design_system.infrastructure.storage.paths import resolve_run_dir
from design_system.contracts.ports import (
    EXIT_DONE, EXIT_ENV, EXIT_JUDGE, EXIT_SHAPE, EXIT_TIMEOUT,
    ST_ABORT, ST_ENV, ST_OK, ST_REWORK, StageContext, StageResult)

if TYPE_CHECKING:                                  # 仅类型检查期，避免运行期循环 import
    from design_system.contracts.stages import StageSpec


class TreeExecutor:
    """form=tree 的执行器：起内核子进程，收拢为一个结论。"""

    def run(self, spec: "StageSpec", ctx: StageContext) -> StageResult:
        tb = spec.tree
        if tb is None:
            # decl 已校验：form=tree ⇒ tree 非空；这里只是防御性兜底
            return StageResult(status=ST_ABORT, artifact=None, exit_class=EXIT_ENV,
                               notes=f"环节 n={spec.n} form=tree 但无 tree 绑定（decl 异常）")

        executor = (ctx.root / tb.executor)
        if not executor.exists():
            return StageResult(
                status=ST_ABORT, artifact=None, exit_class=EXIT_ENV,
                notes=(f"内核启动器不存在：{executor}（form=tree 未就绪）"
                       f"—— 环节 n={spec.n}（{spec.name}）无法执行。绝不当成功。"),
                receipts=[{"executor": str(executor), "wired": False}])

        run_dir = self._run_dir(spec, ctx)
        inputs = self._gather_inputs(spec, ctx)
        argv = self._build_argv(spec, ctx, run_dir, inputs)

        env = dict(os.environ)
        env.setdefault("PYTHONPATH", str(ctx.root))
        # ★ 测试/离线钩子：给内核追加 --offline（用桩 runner）
        if str(env.get("ORCH_TREE_OFFLINE", "")).lower() in ("1", "true", "yes", "on"):
            if "--offline" not in argv:
                argv.append("--offline")

        try:
            proc = subprocess.run(                       # noqa: S603 — 启动器来自 stages.yaml
                [str(executor)] + argv, cwd=str(ctx.root), env=env,
                capture_output=True, text=True, timeout=self._timeout())
        except FileNotFoundError as exc:
            return StageResult(ST_ABORT, None, EXIT_ENV,
                               f"起内核失败（找不到启动器）：{executor} 与 {exc}",
                               [{"executor": str(executor), "argv": argv}])
        except OSError as exc:
            return StageResult(ST_ABORT, None, EXIT_ENV,
                               f"起内核失败（不可执行/权限）：{executor} —— {exc}",
                               [{"executor": str(executor), "argv": argv}])
        except subprocess.TimeoutExpired:
            return StageResult(ST_ENV, None, EXIT_TIMEOUT,
                               f"内核子进程超时（{self._timeout()}s）：{executor}",
                               [{"executor": str(executor), "argv": argv}])

        rc = proc.returncode
        receipts = [{
            "executor": str(executor), "argv": argv, "rc": rc,
            "run_dir": str(run_dir),
            "stdout_tail": (proc.stdout or "")[-1500:],
            "stderr_tail": (proc.stderr or "")[-800:],
            "produces": tb.produces, "pending": tb.pending,
        }]

        produces_path = run_dir / tb.produces
        body = ""
        if produces_path.exists():
            try:
                body = produces_path.read_text(encoding="utf-8")
            except OSError:
                body = ""

        # ★ rc + 产物双判：produces 存在且非空 ⇒ ok（§2.9）
        if rc == 0 and body.strip():
            # ★ T05 收口（§2.8）：把内核 produces 落到外层声明的产物路径 staging/<req>/<artifact>
            #   —— 内核只管出 out/迭代计划.md，外层声明的 07-迭代计划.md 由这里收口而来。
            outer = ctx.staging_dir / spec.artifact
            outer.parent.mkdir(parents=True, exist_ok=True)
            outer.write_text(body if body.endswith("\n") else body + "\n",
                             encoding="utf-8")
            receipts[-1]["produces_path"] = str(produces_path)
            receipts[-1]["outer_artifact"] = str(outer)
            return StageResult(ST_OK, str(outer), EXIT_DONE,
                               f"内核收拢成功（produces {len(body)} 字，rc=0；"
                               f"收口 → {spec.artifact}）", receipts)
        if rc in (0, 1) and not body.strip():
            return StageResult(ST_REWORK, None, EXIT_SHAPE,
                               f"内核 rc={rc} 但 produces 缺失/为空（{produces_path}）"
                               f"—— 不当成功", receipts)
        if rc == 3:
            return StageResult(ST_ENV, None, EXIT_ENV,
                               "内核未收敛（rc=3）：已停下并保留现场", receipts)
        if rc == 4:
            return StageResult(ST_ENV, None, EXIT_TIMEOUT,
                               "内核撞墙（rc=4）：如实报未走完", receipts)
        if rc == 2:
            return StageResult(ST_REWORK, None, EXIT_SHAPE,
                               "内核用法/材料错（rc=2）", receipts)
        return StageResult(ST_ABORT, None, EXIT_JUDGE,
                           f"内核 rc={rc}（root=失败）", receipts)

    # ── 内部 ─────────────────────────────────────────────────────────────
    def _run_dir(self, spec: "StageSpec", ctx: StageContext) -> Path:
        # ★ 走 orch.paths.resolve_run_dir：模板里的 staging/ 前缀按「工作区根」解释，
        #   ORCH_STAGING_ROOT 一改，tree 的运行目录跟着搬，不会留在仓库里。
        tmpl = spec.tree.run_dir or f"staging/{ctx.req_id}/tree-{spec.n}"
        base = resolve_run_dir(ctx.root, tmpl, ctx.req_id, spec.n)
        # ★ 定向回环：审核/仲裁已落盘、而旧 tree-s3/state.json 还在时，内核会
        #   「载入旧树并直接收工」，根本不会重做 must_fix。回环必须换一个全新 run_dir，
        #   让内核从 root 重新长树；旧目录保留（不删，可回溯）。
        try:
            has_feedback = bool(list(ctx.staging_dir.glob("review-*.json"))) or                 (ctx.staging_dir / "arbitration.jsonl").exists()
            if has_feedback and (base / "state.json").exists():
                import time as _time
                return base.with_name(base.name + "-rework-" + str(int(_time.time())))
        except OSError:
            pass
        return base

    def _gather_inputs(self, spec: "StageSpec", ctx: StageContext) -> List[Path]:
        files: List[Path] = []
        for g in spec.tree.input_globs:
            files.extend(sorted(ctx.staging_dir.glob(g)))
        return [p for p in files if p.is_file()]

    def _build_argv(self, spec: "StageSpec", ctx: StageContext,
                    run_dir: Path, inputs: List[Path]) -> List[str]:
        tb = spec.tree
        frame = self._frame_path(spec, ctx)
        subst: Dict[str, str] = {
            "input": str(ctx.staging_dir),
            "run_id": ctx.req_id,
            "frame": frame,
        }
        argv: List[str] = [str(tok).format(**subst) for tok in tb.argv]
        # 有 frame 时追加 argv_if_frame（模板已声明）
        if frame and tb.argv_if_frame:
            argv.extend(str(tok).format(**subst) for tok in tb.argv_if_frame)
        # 内核需要知道落盘位置与要读的上游 glob（树绑定里分开声明，非 argv 模板的一部分）
        argv += ["--run-dir", str(run_dir)]
        if tb.input_globs:
            argv += ["--input-globs", ",".join(tb.input_globs)]
        return argv

    def _frame_path(self, spec: "StageSpec", ctx: StageContext) -> str:
        for g in spec.tree.frame_globs:
            hits = sorted(ctx.staging_dir.glob(g))
            if hits:
                return str(hits[0])
        return ""

    @staticmethod
    def _timeout() -> int:
        try:
            return int(os.environ.get("ORCH_TREE_TIMEOUT", "7200"))
        except (TypeError, ValueError):
            return 7200
