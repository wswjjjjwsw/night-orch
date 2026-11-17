"""kernel.cli —— 树入口：被外层 ``TreeExecutor`` 以 ``bin/tree`` 调起。

子命令（与 stages.yaml 的 ``tree.argv`` 模板对齐）：

* ``run    --input <dir> --run-id <id> [--run-dir <dir>] [--input-globs a,b] [--frame <f>]``
  —— 起一棵新树跑到底；
* ``resume --run-dir <dir>`` —— 从 ``state.json`` 恢复，只重跑未终态 / 失败节点。

★ ``--offline``：用**桩 runner**（不接真模型、不起任何进程）跑通全链 ——
  离线电池 / 端到端自测用；真 run 缺省经 **LLAAT** 取执行权（:class:`kernel.llm.LlaatRunner`）。

进程退出码（架构文档 §2.9）：
  0 树终态且 root=完成且有产物；1 树终态但 root=失败；2 用法/材料；3 未收敛；4 环境不可用。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from design_system.kernel.actions import gates as gates_mod
from design_system.contracts.roles import Config, ConfigError
from design_system import REPO_ROOT
from design_system.kernel.scheduler.engine import Engine
from design_system.infrastructure.execution.model_gateway import ClaudeRunner, LlaatRunner, ModelGateway, StubRunner
from design_system.infrastructure.storage.tree_store import Store
from design_system.infrastructure.config.roles_loader import load_roles

RC_OK = 0
RC_FAIL = 1
RC_USAGE = 2
RC_UNCONVERGED = 3
RC_ENV = 4

DEFAULT_PRODUCES = "out/迭代计划.md"
DEFAULT_PENDING = "out/未决清单.md"


# ── 离线桩：确定性「三层树」回吐（不接真模型）────────────────────────────
def offline_responder(prompt: str, params: Dict[str, Any]) -> str:
    """离线电池用：按 role/act 回吐**契约合规**的确定性 JSON。

    形状：``根 → 规划 ×2 →（每个规划 → 执行 ×3）``（三层）；父一律收束。
    """
    role = str(params.get("role") or "")
    act = params.get("act")
    if act == "plan":
        n = 2 if role == "根" else 3
        return json.dumps({"要点": ["%s-要点%d" % (role, i + 1) for i in range(n)]},
                          ensure_ascii=False)
    if act == "spawn":
        roles = ["规划", "规划"] if role == "根" else ["执行", "执行", "执行"]
        children = [{
            "role": r,
            "summary": "%s：离线桩子节点" % r,
            "context": "%s 的落点（离线桩）" % r,
            "judge": {"chars_min": 10},
            "验收标准": "有正文且非空",
            "auth": "all",
        } for r in roles]
        return json.dumps({"children": children}, ensure_ascii=False)
    if act == "merge":
        return json.dumps({"去向": "收束", "reply": "本批已收拢，未见阻塞项。",
                           "未决": [], "uncovered": []}, ensure_ascii=False)
    # leaf（执行/调研/审计）
    return json.dumps({
        "reply": "已按落点产出正文。",
        "未决": [{"type": "缺信息", "what": "示例未决", "why": "离线桩"}],
        "doc": "# 离线正文（%s）\n\n%s" % (role, "离线桩产出，用于验证收口闸与 WBS 覆盖。" * 160),
    }, ensure_ascii=False)


# ── 工具 ─────────────────────────────────────────────────────────────────
def _read_inputs(input_dir: Optional[str], globs: List[str]) -> str:
    """读上游产物（input_globs）拼成一段输入文本；无则返回空串。"""
    if not input_dir:
        return ""
    base = Path(input_dir)
    if not base.exists():
        return ""
    files: List[Path] = []
    if globs:
        for g in globs:
            files.extend(sorted(base.glob(g.strip())))
    else:
        files.extend(sorted(p for p in base.iterdir() if p.is_file()))
    seen = set()
    chunks: List[str] = []
    for p in files:
        if p in seen or not p.is_file():
            continue
        seen.add(p)
        try:
            chunks.append("# %s\n%s" % (p.name, p.read_text(encoding="utf-8")))
        except OSError:
            continue
    return "\n\n".join(chunks)


def _make_gateway(cfg: Config, store: Store, offline: bool, src: str) -> ModelGateway:
    claude_runner: Any = None
    if offline:
        runner: Any = StubRunner(offline_responder)
    else:
        from design_system.infrastructure.execution.llaat import LlaatClient
        runner = LlaatRunner(LlaatClient(), src=src)
        claude_runner = ClaudeRunner(src=src)
    return ModelGateway(cfg, store, runner, src=src, claude_runner=claude_runner)


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _env_flag(name: str, default: bool = False) -> bool:
    raw = str(os.environ.get(name, "1" if default else "0")).lower()
    return raw in ("1", "true", "yes", "on")


def _make_engine(repo: Path, run_dir: Path, cfg: Any, gw: Any,
                 a: argparse.Namespace) -> Engine:
    """L5 装配：把 L1 实现与 L3 策略注入 L2 内核。"""
    from design_system.cognition.policies.design_policy import DesignPolicy
    from design_system.cognition.review.audit import Audit
    from design_system.infrastructure.process.tree_rescue import TreeRescue
    from design_system.infrastructure.storage.facts import FactLedger
    from design_system.infrastructure.storage.session import Session
    from design_system.kernel.budget.leaf_budget import LeafLimits
    store = Store(run_dir)
    policy = DesignPolicy(
        cfg,
        plan_audit_mode=os.environ.get("ORCH_PLAN_AUDIT", "root"),
        plan_audit_ctx_chars=_env_int("ORCH_PLAN_AUDIT_CTX_CHARS", 20000),
        plan_audit_thinking=os.environ.get("ORCH_PLAN_AUDIT_THINKING", "off"),
        plan_audit_max_tokens=_env_int("ORCH_PLAN_AUDIT_MAX_TOKENS", 6000),
        min_out_chars_floor=_env_flag("ORCH_MIN_OUT_CHARS", False),
        max_prompt_chars=_env_int("ORCH_MAX_PROMPT_CHARS", 90000))
    return Engine(
        run_dir, cfg, gw, store=store, policy=policy,
        audit=Audit(store), rescue=TreeRescue(store),
        facts=FactLedger(store), session=Session(store.run_dir),
        nodes_max=a.nodes_max if a.nodes_max else _env_int(
            "ORCH_NODES_MAX", gates_mod.NODES_MAX_DEFAULT),
        max_beats=a.max_beats if a.max_beats else _env_int("ORCH_MAX_BEATS", 500),
        produces_rel=a.produces, pending_rel=a.pending,
        repo_root=repo, verbose=a.verbose,
        coverage_repair=_env_flag("ORCH_COVERAGE_REPAIR", False),
        fact_recheck_limit=_env_int("ORCH_FACT_RECHECK_LIMIT", 1),
        leaf_limits=LeafLimits(
            solve=_env_int("ORCH_MAX_SOLVE_LEAVES", 6),
            probe=_env_int("ORCH_MAX_PROBE_LEAVES", 2),
            review=_env_int("ORCH_MAX_REVIEW_ROUNDS", 1)))


# ── 子命令 ───────────────────────────────────────────────────────────────
def cmd_run(a: argparse.Namespace) -> int:
    repo = Path(a.repo)
    try:
        cfg = load_roles(repo / "config" / "roles.yaml")
    except ConfigError as exc:
        print("role 表加载失败：%s" % exc, file=sys.stderr)
        return RC_USAGE

    run_dir = Path(a.run_dir) if a.run_dir else (repo / "runs" / (a.run_id or "run"))
    if not a.run_id and not a.run_dir:
        print("run: 缺 --run-id 或 --run-dir", file=sys.stderr)
        return RC_USAGE
    store = Store(run_dir)
    store.ensure_dirs()

    globs = [g for g in (a.input_globs or "").split(",") if g.strip()]
    input_text = _read_inputs(a.input, globs)
    frame = ""
    if a.frame:
        fp = Path(a.frame)
        if fp.exists():
            frame = fp.read_text(encoding="utf-8")

    gw = _make_gateway(cfg, store, a.offline, src="tree/%s" % (a.run_id or run_dir.name))
    engine = _make_engine(repo, run_dir, cfg, gw, a)

    print("内核 run：run_id=%s run_dir=%s offline=%s" % (a.run_id or "(none)", run_dir, a.offline))
    print("  模型网关：%s" % json.dumps(gw.describe(), ensure_ascii=False))
    engine.start(run_id=a.run_id or run_dir.name, input_text=input_text, frame=frame)
    rc = engine.run()
    root = engine.tree.root()
    print("  树终态：root=%s nodes=%d rounds=%d → rc=%d"
          % (root.state if root else "?", len(engine.tree.nodes), engine.tree.beat, rc))
    print("  产物：doc/ 有 %d 篇；out/ 有 %s"
          % (len(list(store.doc_dir.glob('*.md'))) if store.doc_dir.exists() else 0,
             _out_listing(store)))
    return rc


def cmd_resume(a: argparse.Namespace) -> int:
    repo = Path(a.repo)
    try:
        cfg = load_roles(repo / "config" / "roles.yaml")
    except ConfigError as exc:
        print("role 表加载失败：%s" % exc, file=sys.stderr)
        return RC_USAGE
    if not a.run_dir:
        print("resume: 缺 --run-dir", file=sys.stderr)
        return RC_USAGE
    store = Store(a.run_dir)
    if not store.state_path.exists():
        print("resume: %s 里没有 state.json（材料错）" % a.run_dir, file=sys.stderr)
        return RC_USAGE
    gw = _make_gateway(cfg, store, a.offline, src="tree/resume")
    engine = _make_engine(repo, Path(a.run_dir), cfg, gw, a)
    print("内核 resume：run_dir=%s offline=%s" % (a.run_dir, a.offline))
    rc = engine.resume()
    root = engine.tree.root() if engine.tree else None
    print("  树终态：root=%s nodes=%d rounds=%d → rc=%d"
          % (root.state if root else "?", len(engine.tree.nodes) if engine.tree else 0,
             engine.tree.beat if engine.tree else 0, rc))
    return rc


def _out_listing(store: Store) -> str:
    if not store.out_dir.exists():
        return "（缺）"
    return ", ".join(sorted(p.name for p in store.out_dir.glob("*")))


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="bin/tree", description="逻辑树内核入口")
    p.add_argument("--repo", default=str(REPO_ROOT), help="仓库根（role_prompt 基准）")
    sub = p.add_subparsers(dest="cmd", metavar="<cmd>")

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--offline", action="store_true", help="用桩 runner（离线，不接模型）")
    common.add_argument("--nodes-max", type=int, default=None)
    common.add_argument("--max-beats", type=int, default=None)
    common.add_argument("--produces", default=DEFAULT_PRODUCES)
    common.add_argument("--pending", default=DEFAULT_PENDING)
    common.add_argument("--verbose", "-v", action="store_true")

    pr = sub.add_parser("run", parents=[common], help="起一棵新树")
    pr.add_argument("--input", default=None, help="上游产物目录（input_globs 的基准）")
    pr.add_argument("--input-globs", default="", help="逗号分隔的 glob")
    pr.add_argument("--run-id", default=None)
    pr.add_argument("--run-dir", default=None)
    pr.add_argument("--frame", default=None, help="大框架文件（可选）")

    ps = sub.add_parser("resume", parents=[common], help="从 state.json 恢复（只重跑未终态/失败）")
    ps.add_argument("--run-dir", required=True)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    ns = _build_parser().parse_args(args)
    if not ns.cmd:
        _build_parser().print_help()
        return RC_USAGE
    try:
        return {"run": cmd_run, "resume": cmd_resume}[ns.cmd](ns)
    except FileNotFoundError as exc:
        print("材料错：%s" % exc, file=sys.stderr)
        return RC_USAGE
    except OSError as exc:
        print("环境错：%s" % exc, file=sys.stderr)
        return RC_ENV


if __name__ == "__main__":
    raise SystemExit(main())
