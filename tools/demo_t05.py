"""scripts/demo_t05.py —— T05 A 组（离线）验收的复跑演示（★ 全离线，桩 LLAAT + 桩 tree）。

★ 本脚本不联网、不 submit 真 LLAAT、不起任何真模型 / 真 claude / 真 leo-profile。
用法：
    cd ~/night/orch && .venv/bin/python3 scripts/demo_t05.py
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.infrastructure.execution.claude import INJECT_PROMPT, ClaudeLauncher, TreeDownSignals  # noqa: E402
from design_system.infrastructure.storage.arbitration import Arb                                                  # noqa: E402
from design_system.contracts.stages import Decl, StageSpec                                     # noqa: E402
from design_system.orchestration.stages.executor import StageContext, dispatch                         # noqa: E402
from design_system.infrastructure.journal.stage_ledger import EV_STAGE_SUBMIT, Ledger, ST_VERIFIED             # noqa: E402
from design_system.infrastructure.execution.leo import DryLeoRunner, Leo                                    # noqa: E402
from design_system.orchestration.stages.orchestrator import RC_OK, Orchestrator, OrchConfig            # noqa: E402
from design_system.infrastructure.process.stage_rescue import StageRescue                                       # noqa: E402
from design_system.infrastructure.storage.stages_loader import load_stages
from tests.stub_llaat import StubLlaat                                    # noqa: E402
from tools.toolkit import make_orchestrator, orch_config_from_env

STAGES = ROOT / "config" / "stages.yaml"
PASS = [0]
FAIL = [0]


def _banner(t: str) -> None:
    print("\n" + "=" * 76 + f"\n{t}\n" + "=" * 76)


def _check(name: str, ok: bool, detail: str = "") -> None:
    (PASS if ok else FAIL)[0] += 1
    print(f"  {'✓' if ok else '✗'} {name}" + (f"  —— {detail}" if detail else ""))


def _read_jsonl(p: Path):
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


# ─────────────────────────────────────────────────────────────────────────────
def a1_离线电池() -> None:
    _banner("A1 离线电池 · 桩 LLAAT + 桩 tree 跑 -1..3 全链（含交付层）")
    req = "t05-a1"
    shutil.rmtree(ROOT / "staging" / req, ignore_errors=True)
    os.environ["ORCH_TREE_OFFLINE"] = "1"
    try:
        decl = load_stages(STAGES)
        stub = StubLlaat()
        rc = make_orchestrator(decl, ROOT, stub, OrchConfig()).run(req)
    finally:
        os.environ.pop("ORCH_TREE_OFFLINE", None)
    staging = ROOT / "staging" / req
    print(f"\n一条命令：Orchestrator.run('{req}') ⇒ rc={rc}")
    print("各环节产物：")
    for a in ("ENTRY.md", "00-问题界定.md", "01-需求结构化.md", "02-驱动清单.md",
              "07-迭代计划.md", "review-08.json", "FINAL.md", "fidelity-10.json"):
        p = staging / a
        print(f"  {'✔' if p.exists() and p.stat().st_size > 0 else '✗'} {a}"
              f"（{p.stat().st_size if p.exists() else 0} 字节）")
    led = Ledger.at(staging / "ledger.jsonl")
    events = [e.event for e in led.read()]
    print(f"ledger.jsonl 事件 {len(events)} 条，含 stage_submit={EV_STAGE_SUBMIT in events}")
    print("三态读：" + "  ".join(f"{n}={led.status(n)}" for n in (-1, 0, 1, 2, 3, 8, 9, 10)))
    vp = staging / "tree-s3" / "verdict.json"
    vobj = json.loads(vp.read_text(encoding="utf-8")) if vp.exists() else {}
    print(f"内核 verdict.json：{json.dumps(vobj, ensure_ascii=False)}")
    print(f"内核 out/迭代计划.md：{len((staging/'tree-s3'/'out'/'迭代计划.md').read_text(encoding='utf-8'))} 字"
          f"（={out_chars(staging/'07-迭代计划.md')} 字收口而来）")
    beats = _read_jsonl(staging / "pi-log.jsonl")
    print(f"外层 pi-log.jsonl：{len(beats)} 拍；样例：{json.dumps(beats[0], ensure_ascii=False) if beats else '（无）'}")
    kbeats = _read_jsonl(staging / "tree-s3" / "pi-log.jsonl")
    print(f"内核 pi-log.jsonl：{len(kbeats)} 拍；样例：{json.dumps(kbeats[0], ensure_ascii=False) if kbeats else '（无）'}")
    print()
    _check("A1.1 一条命令跑 -1..3 全链 rc=0", rc == RC_OK, f"rc={rc}")
    _check("A1.2 各环节产物齐全",
           all((staging / a).exists() and (staging / a).stat().st_size > 0
               for a in ("ENTRY.md", "07-迭代计划.md", "review-08.json", "FINAL.md", "fidelity-10.json")))
    _check("A1.3 ledger.jsonl 含 stage_submit", EV_STAGE_SUBMIT in events)
    _check("A1.4 全环节 verified",
           all(led.status(n) == ST_VERIFIED for n in (-1, 0, 1, 2, 3, 8, 9, 10)))
    _check("A1.5 内核 verdict.json 键齐全（ok=true）",
           vobj.get("ok") is True and {"root_state", "verdict", "exit_class", "nodes", "rounds"} <= set(vobj))
    _check("A1.6 外层 pi-log 四字段齐全",
           bool(beats) and all({"seconds", "out_chars", "tool_calls", "fails"} <= set(b) for b in beats))
    print(f"  （A5 pi-log 齐全即此条，见上）")


def out_chars(p: Path) -> int:
    return len(p.read_text(encoding="utf-8").strip()) if p.exists() else 0


def a2_环节级救火() -> None:
    _banner("A2 环节级救火（orch/rescue.py）· 判整树倒下 ⇒ 停住 ⇒ 拉 claude ⇒ timer ⇒ 超时 killpg")
    d = Path(tempfile.mkdtemp(prefix="t05-rescue-"))
    fake = d / "fake_claude.sh"
    fake.write_text("#!/bin/sh\nprintf '%s' \"$ORCH_RESCUE_PROMPT\" > \"$ORCH_RESCUE_LOG\"\nsleep 30\n")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    marker = d / "injected.txt"
    launcher = ClaudeLauncher(cmd=[str(fake)], interval_s=0.1, timeout_s=2.0,
                              env={"ORCH_RESCUE_LOG": str(marker)})
    rs = StageRescue(d, launcher=launcher)
    print(f"\nlauncher.describe()：{json.dumps(launcher.describe(), ensure_ascii=False)}")
    spec = StageSpec(n=3, name="设计推敲", form="tree", covers=[3],
                     prompt="prompts/orchestration/03-design-tree.md", artifact="07-迭代计划.md",
                     gate="stage-close", l3=[])
    out = rs.on_tree_down(spec, err="内核 rc=4（环境）",
                          signals=TreeDownSignals(env_exhausted=True, root_blocked=True))
    print(f"outcome：{json.dumps(out.as_dict(), ensure_ascii=False)}")
    print(f"★ 停住：stopped={out.stopped}")
    print(f"★ 注入 prompt 落盘自证：{marker.exists()} 内容={marker.read_text() if marker.exists() else '（无）'!r}")
    events = [e["event"] for e in rs.read_log()]
    print(f"rescue.jsonl 事件序列：{events}")
    print(f"timer 心跳条数：{events.count('timer')}")
    print()
    _check("A2.1 判「整树倒下」成立", out.down, out.why)
    _check("A2.2 立即停住（stop 事件在前）",
           out.stopped and events and events[0] == "stop")
    _check("A2.3 拉起 claude（launched）", out.launched)
    _check("A2.4 注入 prompt 逐字正确", out.inject_ok and marker.read_text() == INJECT_PROMPT,
           INJECT_PROMPT)
    _check("A2.5 timer 起了（有心跳）", out.checks >= 1, f"checks={out.checks}")
    _check("A2.6 超时 killpg 回收", out.timed_out and "timeout_killpg" in events)
    _check("A2.7 时序：stop → launched → …→ timeout_killpg",
           events.index("stop") < events.index("launched") < events.index("timeout_killpg"))


def a3_仲裁() -> None:
    _banner("A3 仲裁（orch/arb.py）· 冲突裁决链 + 定向回环")
    d = Path(tempfile.mkdtemp(prefix="t05-arb-"))
    conflicts = [
        {"id": "R1", "title": "迭代计划与驱动矛盾", "stage": 3, "where": "07-迭代计划.md:L12"},
        {"id": "F1", "title": "断言缺原文支撑", "stage": 9, "where": "claims.jsonl:c-014"},
    ]
    print(f"\n冲突样例：{json.dumps(conflicts, ensure_ascii=False)}")
    dec = Arb(d).resolve(conflicts)
    print(f"裁决：target={dec.target}  chain={dec.chain}")
    print(f"reason：{dec.reason}")
    for a in dec.actions:
        print(f"  - [{a['role']}] {a['id']}（source={a['source']}）→ 环节 {a['target']}：{a['title']}")
    log = Arb(d).read_log()
    print(f"arbitration.jsonl：{json.dumps(log[-1], ensure_ascii=False) if log else '（无）'}")
    print()
    _check("A3.1 仲裁链生成（升序）", dec.chain == [3, 9], str(dec.chain))
    _check("A3.2 定向回环到最上游", dec.target == 3, f"target={dec.target}")
    _check("A3.3 冲突动作分派（回环点 / 被覆盖）",
           {a["role"] for a in dec.actions} >= {"回环点（本轮重做）", "由回环点 3 的重跑覆盖"})
    _check("A3.4 账落 arbitration.jsonl", bool(log) and log[-1]["target"] == 3)


def a4_leo终审() -> None:
    _banner("A4 leo-profile 终审（orch/leo.py）· 接到调用点 + 注入内容正确（★ 桩 runner）")
    import uuid
    req = "t05-a4-" + uuid.uuid4().hex[:6]
    staging = ROOT / "staging" / req
    shutil.rmtree(staging, ignore_errors=True)

    # (a) 单元：桩 runner 验证「被调起 + 注入正确」
    class StubLeo:
        def __init__(self):
            self.calls = []
        def run(self, prompt, *, kind, stage=None):
            self.calls.append({"kind": kind, "stage": stage, "prompt": prompt})
            return '{"verdict": "通过", "must_fix": []}'
    d = Path(tempfile.mkdtemp(prefix="t05-leo-"))
    (d / "review-08.json").write_text('{"verdict": "通过"}', encoding="utf-8")
    stub = StubLeo()
    leo = Leo(d, runner=stub)
    v = leo.final_review(8, artifact_path=d / "review-08.json")
    call = stub.calls[-1]
    print(f"\nfinal_review(8) → verdict={v.verdict}；注入 {len(call['prompt'])} 字")
    print("  注入内容（截断 240 字）：")
    print("    " + call["prompt"][:240].replace("\n", "\n    "))
    print(f"  含环节号 n=8：{'n=8' in call['prompt']}；含产物正文：{'review-08.json' in call['prompt']}；"
          f"含外部判者身份：{'外部终审判者' in call['prompt']}")
    v2 = leo.review_prompt_change("diff --git a/prompts/orchestration/00-scope.md ...",
                                  paths=["prompts/orchestration/00-scope.md"])
    print(f"review_prompt_change → kind={v2.kind}；含「视同代码改动」："
          f"{'视同代码改动' in stub.calls[-1]['prompt']}")

    # (b) 接线：离线全链里 ⑧/⑩ 被调起
    os.environ["ORCH_TREE_OFFLINE"] = "1"
    try:
        decl = load_stages(STAGES)
        stub2 = StubLeo()
        orch = make_orchestrator(decl, ROOT, StubLlaat(), OrchConfig(),
                            leo=Leo(staging, runner=stub2))
        rc = orch.run(req)
    finally:
        os.environ.pop("ORCH_TREE_OFFLINE", None)
    stages_called = [c["stage"] for c in stub2.calls if c["kind"] == "final_review"]
    print(f"\n离线全链 rc={rc}；交付层 leo-profile 被调起的环节：{stages_called}")
    log = _read_jsonl(staging / "leo.jsonl")
    print(f"leo.jsonl 记账 {len(log)} 条；样例：{json.dumps(log[0], ensure_ascii=False) if log else '（无）'}")
    print()
    _check("A4.1 桩 runner 确被调起（final_review kind）", call["kind"] == "final_review")
    _check("A4.2 注入含环节号 + 产物正文 + 外部判者身份",
           ("n=8" in call["prompt"]) and ("review-08.json" in call["prompt"])
           and ("外部终审判者" in call["prompt"]))
    _check("A4.3 prompt 改动审核（视同代码改动）",
           v2.kind == "prompt_change" and "视同代码改动" in stub.calls[-1]["prompt"])
    _check("A4.4 交付层 ⑧⑩ 接入调用点（离线全链中被调起）",
           8 in stages_called and 10 in stages_called, str(stages_called))
    _check("A4.5 默认 runner 是 Dry（绝不真起外部 agent）",
           isinstance(Leo(d).runner, DryLeoRunner))
    shutil.rmtree(staging, ignore_errors=True)


def a5_pilog() -> None:
    _banner("A5 pi-log.jsonl · 外层 node 拍与外层交付拍、内核 act 拍同规则（四字段）")
    req = "t05-a1"                                     # 复用 A1 的 run 目录
    staging = ROOT / "staging" / req
    for label, p in (("外层", staging / "pi-log.jsonl"),
                     ("内核", staging / "tree-s3" / "pi-log.jsonl")):
        beats = _read_jsonl(p)
        print(f"\n{label} {p.relative_to(ROOT)}：{len(beats)} 拍")
        for b in beats[:3]:
            print("  " + json.dumps(b, ensure_ascii=False))
    ob = _read_jsonl(staging / "pi-log.jsonl")
    kb = _read_jsonl(staging / "tree-s3" / "pi-log.jsonl")
    _check("A5.1 外层 pi-log 每拍四字段",
           bool(ob) and all({"seconds", "out_chars", "tool_calls", "fails"} <= set(b) for b in ob))
    _check("A5.2 内核 pi-log 每拍四字段",
           bool(kb) and all({"seconds", "out_chars", "tool_calls", "fails"} <= set(b) for b in kb))


def main() -> int:
    a1_离线电池()
    a2_环节级救火()
    a3_仲裁()
    a4_leo终审()
    a5_pilog()
    print("\n" + "=" * 76)
    print(f"—— 汇总 ——  通过 {PASS[0]} 项；失败 {FAIL[0]} 项")
    print("全部 A 组（离线）验收" + ("通过 ✅" if FAIL[0] == 0 else "有失败 ✗"))
    return 0 if FAIL[0] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
