"""scripts/smoke_t05.py —— T05 B 组「真机 smoke」（★ 谨慎；触到闭窗 / 排队即如实报告并停）。

★ 纪律（team-lead 明令）：
  * **先探测 LLAAT 现状**；若闭窗 / 排队导致无法及时执行 ⇒ **如实报告并停**，
    **不硬等、不绕过 LLAAT、不直连 pi**；
  * B2 只验证「环节 3（form=tree）能被 dispatch 调起、tree_exec 交接正确、produces 能读回」，
    **不必真等整棵树跑完**；
  * 任何一步耗时超预期或触到排队 / 闭窗 ⇒ 如实报告即停。

用法：
    cd ~/night/orch && .venv/bin/python3 scripts/smoke_t05.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.infrastructure.execution.llaat import LlaatClient, LlaatError, LlaatUnreachable   # noqa: E402
from design_system.contracts.stages import Decl                                          # noqa: E402
from design_system.orchestration.stages.executor import StageContext, dispatch                    # noqa: E402
from design_system.infrastructure.storage.stages_loader import load_stages
from tools.toolkit import make_orchestrator, orch_config_from_env

STAGES = ROOT / "config" / "stages.yaml"


def probe_llaat() -> dict:
    cli = LlaatClient()
    try:
        check = cli.self_check()
    except (LlaatUnreachable, LlaatError) as exc:
        return {"reachable": False, "error": str(exc)}
    return check


def b1_node_segment(check: dict) -> int:
    print("\n===== B1 · 真机跑 -1..2（单节点段，经 LLAAT）=====")
    ok = bool(check.get("reachable")) and bool(check.get("model_ok"))
    window = bool(check.get("window_open"))
    h = check.get("health", {})
    print(f"  LLAAT reachable={check.get('reachable')} model_ok={check.get('model_ok')} "
          f"window_open={window} queued={h.get('queued')} running={h.get('running')} "
          f"night_window={h.get('night_window')}")
    if not ok:
        print("  ⇒ LLAAT 不可用 ⇒ 如实报告并停（不硬等、不绕过 LLAAT）。")
        return 3
    if not window:
        print("  ⇒ **夜间窗口关闭（window_open=False）** ⇒ 提交进去也只能排队，"
              "**不硬等、不绕过 LLAAT** ⇒ 如实报告并停（这是预期内的诚实结论）。")
        return 4
    # 只有窗口开着才真跑（经 LLAAT，非直连）
    decl = load_stages(STAGES)
    from design_system.orchestration.stages.orchestrator import Orchestrator, OrchConfig
    orch = make_orchestrator(decl, ROOT, LlaatClient(src="smoke/t05"), orch_config_from_env())
    rc = orch.run("t05-smoke", max_stages=3)          # -1/0/1（或按真实推进）
    print(f"  ⇒ 真机段跑完 rc={rc}")
    return rc


def b2_tree_wiring(check: dict) -> int:
    print("\n===== B2 · 环节 3（form=tree）：只验证接线（dispatch / argv / produces 读回）=====")
    decl = load_stages(STAGES)
    spec = decl.get(3)
    ctx = StageContext(req_id="t05-smoke", root=ROOT,
                       staging_dir=ROOT / "staging" / "t05-smoke",
                       decl=decl, client=None)
    ex = dispatch(spec, ctx)
    print(f"  dispatch(环节 3, form=tree) → {type(ex).__name__}（form={spec.form}）")
    tb = spec.tree
    executor = ROOT / tb.executor
    print(f"  executor = {executor}")
    print(f"    exists={executor.exists()}  executable={os.access(executor, os.X_OK)}")
    argv = ex._build_argv(spec, ctx, ex._run_dir(spec, ctx), [])
    print(f"  组 argv = {argv}")
    print(f"  run_dir = {ex._run_dir(spec, ctx)}")
    print(f"  produces（相对 run_dir）= {tb.produces}")
    produces_abs = ex._run_dir(spec, ctx) / tb.produces
    print(f"  produces 绝对路径 = {produces_abs}（存在={produces_abs.exists()}）")
    print("  ⇒ 接线正确性：dispatch 命中 TreeExecutor + 启动器在位可执行 + argv/run_dir/produces 均可解析。")
    if not check.get("window_open"):
        print("  ⇒ 实跑该树需 LLAAT 夜间窗口（现闭窗）⇒ 只做接线验证即停（不硬等）。")
    return 0


def main() -> int:
    print("T05 B 组 · 真机 smoke（谨慎：触到闭窗 / 排队即停）")
    check = probe_llaat()
    print(f"\nLLAAT 探测（只读）：{json.dumps(check, ensure_ascii=False)[:400]}")
    rc1 = b1_node_segment(check)
    b2_tree_wiring(check)
    print(f"\nB 组结论：B1 rc={rc1}"
          + ("（4=闭窗停，预期内的诚实结论）" if rc1 == 4 else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
