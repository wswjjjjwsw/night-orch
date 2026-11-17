"""scripts/demo_t02.py —— T02 五条验收的可复跑演示（★ 全离线，桩 LLAAT）。

★ 本脚本不联网、不 submit 真 LLAAT、不起任何进程（团队规矩：真 LLAAT 现在 queued=183，别去添堵）。
用法：
    cd ~/night/orch && .venv/bin/python3 scripts/demo_t02.py
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.infrastructure.execution.claude import DryLauncher                        # noqa: E402
from design_system.contracts.stages import Decl                                    # noqa: E402
from design_system.orchestration.stages.executor import StageContext, dispatch               # noqa: E402
from design_system.infrastructure.storage.files import LocalFiles as _LocalFiles
from design_system.infrastructure.execution.gate import Gate                                    # noqa: E402
from design_system.infrastructure.journal.stage_ledger import Ledger, ST_VERIFIED                   # noqa: E402
from design_system.orchestration.stages.orchestrator import OrchConfig, Orchestrator        # noqa: E402
from design_system.infrastructure.process.stage_rescue import StageRescue                           # noqa: E402
from design_system.orchestration.repair import rerun                                  # noqa: E402
from design_system.infrastructure.storage.stages_loader import load_stages
from tests.stub_llaat import StubLlaat                        # noqa: E402
from tools.toolkit import make_orchestrator, orch_config_from_env

STAGES = ROOT / "config" / "stages.yaml"
RAW = {"version": 1, "delivery": [], "stages": [
    {"n": n, "name": nm, "form": "node", "covers": [n], "prompt": p,
     "artifact": a, "gate": g, "l3": []}
    for (n, nm, p, a, g) in [
        (-1, "入口SOP", "prompts/-1-entry.md", "ENTRY.md", "entry-check"),
        (0, "问题界定", "prompts/orchestration/00-scope.md", "00-问题界定.md", "stage-close"),
        (1, "需求结构化", "prompts/orchestration/01-requirements.md", "01-需求结构化.md", "stage-close"),
        (2, "选驱动", "prompts/orchestration/02-drivers.md", "02-驱动清单.md", "stage-close"),
    ]]}


def _banner(t: str) -> None:
    print("\n" + "=" * 74 + f"\n{t}\n" + "=" * 74)


def a1_推_1到2() -> None:
    _banner("验收1 · 桩 LLAAT 下把 -1..2 推完到 verified")
    req = "demo-a1"
    shutil.rmtree(ROOT / "staging" / req, ignore_errors=True)
    decl = load_stages(STAGES)
    stub = StubLlaat()
    rc = make_orchestrator(decl, ROOT, stub, OrchConfig()).run(req, max_stages=4)
    led = Ledger.at(ROOT / "staging" / req / "ledger.jsonl")
    print(f"\n退出码 rc={rc}（4=停在 --max-stages 限值，本域仍未走完，可续跑）")
    print("账本三态读（-1..2 应 verified；3 未 verified）：")
    for n in (-1, 0, 1, 2, 3):
        print(f"  n={n:>3} → {led.status(n)}")
    print(f"桩 LLAAT 调用次数 = {len(stub.calls)}（正好 4 拍）")
    print("产物：")
    for a in ("ENTRY.md", "00-问题界定.md", "01-需求结构化.md", "02-驱动清单.md"):
        p = ROOT / "staging" / req / a
        print(f"  {'✔' if p.exists() else '✗'} {a}（{p.stat().st_size} 字节）")
    print("pi-log.jsonl（每拍四字段）：")
    for ln in (ROOT / "staging" / req / "pi-log.jsonl").read_text(encoding="utf-8").splitlines():
        print("  " + ln)


def a2_node_中间物() -> None:
    _banner("验收2 · node 一整趟：装配→经LLAAT→筛→判→落账（中间物可见）")
    req = "demo-a2"
    shutil.rmtree(ROOT / "staging" / req, ignore_errors=True)
    decl = load_stages(STAGES)
    cfg = OrchConfig(verbose=True)
    rc = make_orchestrator(decl, ROOT, StubLlaat(), cfg).run(req, max_stages=1)
    p = ROOT / "staging" / req / "ENTRY.md"
    print(f"\n退出码 rc={rc}；落盘产物 ENTRY.md：")
    print("  ---- 正文 ----")
    for ln in p.read_text(encoding="utf-8").splitlines():
        print("  " + ln)
    led = Ledger.at(ROOT / "staging" / req / "ledger.jsonl")
    print(f"  落账：n=-1 → {led.status(-1)}")


def a3_闸三码() -> None:
    _banner("验收3 · 收口闸三种返回码（0 过 / 1 判据不过 / 2 材料错）")
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix="demo-gate-"))
    cases = []
    p0 = tmp / "ENTRY.md"; p0.write_text("ok", encoding="utf-8")
    cases.append(("rc0 非空产物", "entry-check", p0))
    p1 = tmp / "review-08.json"; p1.write_text('{"verdict":"需修改"}', encoding="utf-8")
    cases.append(("rc1 verdict 不通过", "review-gate", p1))
    cases.append(("rc2 产物缺失", "stage-close", tmp / "nope.md"))
    for title, name, path in cases:
        rc = Gate.check(name, path, _LocalFiles())
        print(f"  {title:<20} Gate.check({name!r}, {path.name}) → rc={rc}（{Gate.rc_name(rc)}）")


def a4_rerun() -> None:
    _banner("验收4 · rerun --from：只重跑失败环节，已 verified 产物 mtime 不变")
    req = "demo-a4"
    shutil.rmtree(ROOT / "staging" / req, ignore_errors=True)
    decl = Decl.from_dict(RAW)
    # 第一趟：stage 1 故意失败
    stub1 = StubLlaat(fail_stages={1})
    # ★ D2：env 失败会触发救火 hook ⇒ 注入 DryLauncher（离线演示绝不真拉 claude）。
    rescue = StageRescue(ROOT / "staging" / req, launcher=DryLauncher())
    rc1 = make_orchestrator(decl, ROOT, stub1, OrchConfig(max_env_retry=0),
                       rescue=rescue).run(req)
    led = Ledger.at(ROOT / "staging" / req / "ledger.jsonl")
    print(f"第一趟（stage 1 故意失败）rc={rc1}（3=环境不可用）")
    for n in (-1, 0, 1, 2):
        print(f"  n={n:>3} → {led.status(n)}")
    m_before = {a: (ROOT / "staging" / req / a).stat().st_mtime_ns
                for a in ("ENTRY.md", "00-问题界定.md")}
    print("跳过环节产物 mtime（重跑前，纳秒）：" + str(m_before))
    # 第二趟：rerun
    stub2 = StubLlaat()
    rc2 = rerun(decl, ROOT, stub2, req, config=OrchConfig())
    led2 = Ledger.at(ROOT / "staging" / req / "ledger.jsonl")
    print(f"\nrerun rc={rc2}（补齐后全 verified ⇒ 冻结）")
    for n in (-1, 0, 1, 2):
        print(f"  n={n:>3} → {led2.status(n)}")
    m_after = {a: (ROOT / "staging" / req / a).stat().st_mtime_ns
               for a in ("ENTRY.md", "00-问题界定.md")}
    print("跳过环节产物 mtime（重跑后，纳秒）：" + str(m_after))
    print(f"★★ mtime 未变（没被全量重跑）：{m_before == m_after}")
    print(f"★★ 第二趟只执行了环节：{sorted(c['tags']['stage'] for c in stub2.calls)}"
          f"（-1、0 被跳过）")


def a5_tree_未就绪() -> None:
    # ★ T04 已接线 tree 执行器（真实内核 = bin/tree）；此处仍验证【内核未就绪时
    #   明确报错、绝不当成功】—— 用一个不存在的执行体路径构造「未就绪」。
    _banner("验收5 · dispatch('tree') 在内核未就绪（启动器缺失）时返回明确错误")
    from dataclasses import replace
    decl = load_stages(STAGES)
    ctx = StageContext(req_id="demo-a5", root=ROOT,
                       staging_dir=ROOT / "staging" / "demo-a5",
                       decl=decl, client=StubLlaat())
    ex = dispatch(decl.get(3), ctx)
    print(f"dispatch(环节 3, form=tree) → {type(ex).__name__}")
    spec = decl.get(3)
    bad = replace(spec, tree=replace(spec.tree, executor="kernel/bin/__missing__"))
    res = ex.run(bad, ctx)
    print(f"  run()（内核未就绪）→ status={res.status!r} exit_class={res.exit_class!r}")
    print(f"  ok（是否当成功）= {res.ok}")
    print(f"  notes = {res.notes}")
    print("注：T04 已接线 tree 执行器；内核未就绪时仍【明确报错、绝不当成功】。")


def main() -> int:
    a1_推_1到2(); a2_node_中间物(); a3_闸三码(); a4_rerun(); a5_tree_未就绪()
    print("\n全部演示结束（离线，未触碰真 LLAAT / 未起任何进程）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
