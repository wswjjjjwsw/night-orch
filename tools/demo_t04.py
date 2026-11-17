"""scripts/demo_t04.py —— T04 验收演示（★ 全离线：桩 runner / 假 claude，不接真模型）。

六条验收（逐条真跑、打印原始输出）：

1. 离线电池：桩 runner 跑一棵**三层树**（root plan→spawn→(子 plan/spawn→叶)→merge→收束），
   审计枝每 3 个挂一次；结束后 doc/ 有产物、out/<produces>、未决清单、verdict.json 都在。
2. llm **明确经 LLAAT** 取执行权（打印客户端与端点）；**无直连 pi 的路径**（grep 自证）。
3. 树级救火常开：判「整树倒下」⇒ 停住 ⇒ 拉 claude；**假 claude** 验证
   「停住时机 → timer 起 → 注入 prompt → 超时 killpg」（绝不真拉 claude）。
4. ``bin/tree resume`` 只重跑失败节点（打印跳过清单 + 产物 mtime 未变）。
5. ``pi-log.jsonl`` 每拍四字段落盘（耗时 / 产出字数 / 工具调用 / 失败数）。
6. ``orch/tree_exec.py`` 起内核子进程并读回 produces → StageResult；内核未就绪返回明确错误。

运行：  .venv/bin/python scripts/demo_t04.py
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.infrastructure.execution.claude import ClaudeLauncher, INJECT_PROMPT          # noqa: E402
from design_system.entrypoints.cli.tree import offline_responder                        # noqa: E402
from design_system.contracts.roles import Config                                # noqa: E402
from design_system.kernel.scheduler.engine import Engine                                # noqa: E402
from design_system.infrastructure.execution.model_gateway import LlaatRunner, ModelGateway, StubRunner    # noqa: E402
from design_system.infrastructure.process.tree_rescue import TreeRescue                            # noqa: E402
from design_system.infrastructure.storage.tree_store import Store                                  # noqa: E402
from design_system.infrastructure.config.roles_loader import load_roles

PASS: list = []
FAIL: list = []


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    print("  %s %s%s" % ("✓" if cond else "✗", name, ("  —— " + detail) if detail else ""))


def make_engine(run_dir: Path, *, verbose: bool = False, **kw):
    cfg = load_roles(ROOT / "config" / "roles.yaml")
    store = Store(run_dir)
    runner = StubRunner(offline_responder)
    gw = ModelGateway(cfg, store, runner)
    eng = Engine(run_dir, cfg, gw, store=store, verbose=verbose, **kw)
    return eng, runner, store


# ══════════════════════════════════════════════════════════════════════════
def acc1_offline_battery() -> None:
    print("\n===== 验收 1：离线电池 · 桩 runner 跑三层树 =====")
    run_dir = Path(tempfile.mkdtemp(prefix="t04-tree-"))
    eng, runner, store = make_engine(run_dir, verbose=True)
    eng.start(run_id="run1", input_text="# 上游\n问题界定(桩)；未决：Q1/Q2/Q3")
    rc = eng.run()
    tree = eng.tree
    print("  rc=%d nodes=%d rounds=%d" % (rc, len(tree.nodes), tree.beat))
    print("  节点清单：")
    for n in tree.all():
        print("    %-18s role=%-3s state=%-4s parent=%s round=%d batch=%d act=%s"
              % (n.id, n.role, n.state, n.parent, n.round, n.batch, n.act))
    docs = sorted(p.name for p in store.doc_dir.glob("*.md"))
    produced = run_dir / "out" / "迭代计划.md"
    pending = run_dir / "out" / "未决清单.md"
    verdict = run_dir / "verdict.json"
    print("  doc/ 产物：%d 篇 %s" % (len(docs), docs))
    print("  out/迭代计划.md：%s（%d 字）"
          % (produced.exists(), produced.stat().st_size if produced.exists() else 0))
    print("  out/未决清单.md：%s" % pending.exists())
    print("  verdict.json：%s" % json.dumps(
        json.loads(verdict.read_text()) if verdict.exists() else {}, ensure_ascii=False))
    audits = [n.id for n in tree.all() if n.role == "审计"]
    print("  审计枝：%s" % audits)

    check("1.1 三层树（root→规划→执行）",
          any(n.role == "规划" for n in tree.all())
          and any(n.role == "执行" for n in tree.all()))
    check("1.2 root=完成", tree.root().state == "完成", tree.root().state)
    check("1.3 doc/ 有产物", len(docs) > 0, "%d 篇" % len(docs))
    check("1.4 out/<produces> 生成且非空",
          produced.exists() and produced.stat().st_size > 0)
    check("1.5 未决清单生成", pending.exists())
    check("1.6 verdict.json 生成（键齐全）",
          verdict.exists() and {"root_state", "ok", "exit_class", "nodes",
                                "rounds", "verdict"} <= set(json.loads(verdict.read_text())))
    check("1.7 审计枝每 3 个挂一次（有审计节点）", len(audits) >= 1, str(audits))
    check("1.8 rc=0", rc == 0, "rc=%d" % rc)


def acc2_via_llaat() -> None:
    print("\n===== 验收 2：llm 明确经 LLAAT 取执行权（无直连 pi）=====")
    from design_system.infrastructure.execution.llaat import LlaatClient
    runner = LlaatRunner(LlaatClient(), src="tree/run1")
    print("  describe()：%s" % json.dumps(runner.describe(), ensure_ascii=False))
    # grep 自证：kernel/ 内无 subprocess / 无 node/bin/pi 直调
    pat = r"subprocess|node/bin/pi|Popen|import pi\b"
    hit = subprocess.run(["grep", "-rnE", pat, str(ROOT / "kernel"),
                          str(ROOT / "common" / "llaat.py")],
                         capture_output=True, text=True)
    print("  grep -rnE '%s' kernel/ common/llaat.py → rc=%d" % (pat, hit.returncode))
    print("    命中：%s" % (hit.stdout.strip() or "（无）"))
    check("2.1 runner 描述=经 LLAAT", runner.describe().get("kind") == "llaat"
          and runner.describe().get("direct_pi") is False)
    check("2.2 端点非空（指向 LLAAT）", bool(runner.describe().get("endpoint")))
    check("2.3 kernel/ 与 common/llaat.py 无 subprocess/无 pi 直调",
          hit.returncode == 1 and not hit.stdout.strip(), hit.stdout.strip())


def acc3_rescue_timing() -> None:
    print("\n===== 验收 3：树级救火（假 claude 验证时序）=====")
    run_dir = Path(tempfile.mkdtemp(prefix="t04-rescue-"))
    store = Store(run_dir)
    store.ensure_dirs()
    marker = run_dir / "fake_claude_marker.txt"
    fake = run_dir / "fake_claude.sh"
    fake.write_text(
        "#!/bin/sh\n"
        "# 假 claude：把注入的 prompt 落盘自证收到，然后睡（等被超时 killpg）\n"
        "printf '%s' \"$ORCH_RESCUE_PROMPT\" > \"$ORCH_RESCUE_LOG\"\n"
        "echo 'fake-claude: started'\n"
        "sleep 30\n", encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)

    launcher = ClaudeLauncher(cmd=[str(fake)], interval_s=0.1, timeout_s=0.6,
                              env={"ORCH_RESCUE_LOG": str(marker)})
    rescue = TreeRescue(store, launcher=launcher)
    print("  launcher.describe()：%s" % json.dumps(launcher.describe(), ensure_ascii=False))

    # 造一棵树 + 一个「整树倒下」信号
    eng, runner, _ = make_engine(run_dir)
    tree = eng.start(run_id="run-rescue")
    from design_system.infrastructure.execution.claude import TreeDownSignals
    sig = TreeDownSignals(root_blocked=True, env_exhausted=True,
                          detail="root 的关键 spawn 无法继续")
    outcome = rescue.on_tree_down(tree, err="env 重试耗尽", signals=sig)
    print("  outcome：%s" % json.dumps(outcome.as_dict(), ensure_ascii=False))
    print("  ★ 停住：tree.stop=%s reason=%s" % (tree.stop, tree.stop_reason))
    print("  ★ 注入 prompt 落盘自证：%s 内容=%r"
          % (marker.exists(), marker.read_text() if marker.exists() else ""))
    events = store.read_jsonl("rescue.jsonl")
    print("  rescue.jsonl 事件序列：%s" % [e.get("event") for e in events])
    print("  timer 心跳条数：%s" % sum(1 for e in events if e.get("event") == "timer"))

    check("3.1 判「整树倒下」成立", outcome.down is True, outcome.why)
    check("3.2 立即停住（tree.stop）", tree.stop is True, tree.stop_reason)
    check("3.3 拉起 claude（started）", outcome.launched is True)
    check("3.4 注入 prompt 逐字正确", marker.exists()
          and marker.read_text() == INJECT_PROMPT, INJECT_PROMPT)
    check("3.5 timer 起了（有心跳）", outcome.checks >= 1, "checks=%d" % outcome.checks)
    check("3.6 超时 killpg 回收", outcome.timed_out is True)
    check("3.7 rescue.jsonl 时序事件齐全",
          {"stop", "launched", "timer", "timeout_killpg"} <= {e.get("event") for e in events})


def acc4_resume() -> None:
    print("\n===== 验收 4：bin/tree resume 只重跑失败节点 =====")
    run_dir = Path(tempfile.mkdtemp(prefix="t04-resume-"))
    eng, runner, store = make_engine(run_dir)
    eng.start(run_id="run4", input_text="# 上游（桩）")
    eng.run()

    # 记全部 doc mtime
    before = {p.stem: p.stat().st_mtime_ns for p in sorted(store.doc_dir.glob("*.md"))}
    leaf = next(n for n in eng.tree.all() if n.role == "执行")
    print("  挑一个叶子标失败：%s" % leaf.id)
    leaf.state = "失败"
    store.save_state(eng.tree.to_state())

    # resume（新的桩 runner，统计调用）
    eng2, runner2, _ = make_engine(run_dir, verbose=True)
    rc = eng2.resume()
    after = {p.stem: p.stat().st_mtime_ns for p in sorted(store.doc_dir.glob("*.md"))}
    changed = [k for k in after if before.get(k) != after[k]]
    called = [c["params"]["tags"].get("node_id") for c in runner2.calls]
    print("  resume rc=%d；LLM 调用节点=%s（共 %d 次）" % (rc, called, len(called)))
    print("  doc mtime 变化节点：%s" % changed)
    skipped = [n.id for n in eng2.tree.all() if n.state == "完成"]
    print("  跳过的已终态节点：%d 个 %s" % (len(skipped), skipped))

    check("4.1 只重跑失败节点（仅 1 次 LLM 调用）", len(called) == 1 and called[0] == leaf.id,
          str(called))
    check("4.2 失败节点产物被重写（mtime 变）", leaf.id in changed, str(changed))
    other = [k for k in before if k != leaf.id]
    check("4.3 其余节点产物 mtime 未变（不全量重跑）",
          all(before[k] == after.get(k) for k in other), "变更=%s" % changed)
    check("4.4 未整树重跑（调用数 << 节点数）", len(called) < len(eng2.tree.nodes))


def acc5_pi_log() -> None:
    print("\n===== 验收 5：pi-log.jsonl 每拍四字段 =====")
    run_dir = Path(tempfile.mkdtemp(prefix="t04-pilog-"))
    eng, runner, store = make_engine(run_dir)
    eng.start(run_id="run5", input_text="# 上游（桩）")
    eng.run()
    recs = store.read_jsonl("pi-log.jsonl")
    print("  pi-log.jsonl 条数=%d" % len(recs))
    for r in recs[:4]:
        print("    %s" % json.dumps({k: r.get(k) for k in
              ("beat", "seconds", "out_chars", "tool_calls", "fails", "role", "act")},
              ensure_ascii=False))
    fields = {"seconds", "out_chars", "tool_calls", "fails"}
    check("5.1 pi-log 有记录", len(recs) >= 1, "%d 条" % len(recs))
    check("5.2 每条四字段齐全", all(fields <= set(r) for r in recs), str(fields))


def acc6_tree_exec() -> None:
    print("\n===== 验收 6：orch/tree_exec.py 起内核子进程 → StageResult =====")
    from design_system.contracts.stages import Decl, StageSpec, TreeBinding
    from design_system.orchestration.stages.executor import StageContext
    from design_system.infrastructure.execution.tree_exec import TreeExecutor

    base = Path(tempfile.mkdtemp(prefix="t04-te-"))
    staging = base / "staging" / "reqX"
    staging.mkdir(parents=True)
    (staging / "00-问题界定.md").write_text("# 问题界定（桩）\n", encoding="utf-8")
    (staging / "01-需求结构化.md").write_text("# 需求结构化（桩）\n", encoding="utf-8")

    tb = TreeBinding(
        executor="bin/tree",
        argv=["run", "--input", "{input}", "--run-id", "{run_id}"],
        input_globs=["00-*.md", "01-*.md"],
        run_dir="staging/{req_id}/tree-s3",
        produces="out/迭代计划.md",
        pending="out/未决清单.md")
    spec = StageSpec(n=3, name="设计推敲", form="tree", covers=[3, 4, 5, 6, 7],
                     prompt="prompts/orchestration/03-design-tree.md", artifact="07-迭代计划.md",
                     gate="stage-close", l3=[], tree=tb)
    decl = Decl(version=1, stages=[spec], delivery=[], meta={}, source=None)
    ctx = StageContext(req_id="reqX", root=ROOT, staging_dir=staging, decl=decl, client=None)

    os.environ["ORCH_TREE_OFFLINE"] = "1"
    res = TreeExecutor().run(spec, ctx)
    print("  [正面] status=%s exit_class=%s artifact=%s" % (res.status, res.exit_class, res.artifact))
    print("    notes=%s" % res.notes)

    # 负样例：内核未就绪（启动器不存在）
    tb_bad = TreeBinding(executor="kernel/bin/nope", argv=["run"], run_dir="x",
                         produces="out/p.md")
    spec_bad = StageSpec(n=3, name="坏", form="tree", covers=[3], prompt="p",
                         artifact="a", tree=tb_bad)
    res_bad = TreeExecutor().run(spec_bad, ctx)
    print("  [反面] status=%s exit_class=%s notes=%s"
          % (res_bad.status, res_bad.exit_class, res_bad.notes))

    check("6.1 起内核子进程并读回 produces → ok",
          res.status == "ok" and res.artifact and Path(res.artifact).exists()
          and Path(res.artifact).stat().st_size > 0, res.notes)
    check("6.2 内核未就绪返回明确错误（不静默成功）",
          res_bad.status != "ok" and "不存在" in res_bad.notes, res_bad.notes)


def main() -> int:
    print("T04 验收演示 · 内核引擎 + 模型网关(经 LLAAT) + 审计 + 落盘 + tree 执行器 + 树级救火 + pi 日志")
    acc1_offline_battery()
    acc2_via_llaat()
    acc3_rescue_timing()
    acc4_resume()
    acc5_pi_log()
    acc6_tree_exec()
    print("\n—— 汇总 ——")
    print("  通过 %d 项；失败 %d 项" % (len(PASS), len(FAIL)))
    if FAIL:
        print("  ✗ 失败项：%s" % FAIL)
    print("全部 6 条验收通过 ✅" if not FAIL else "有验收未过 ❌")
    return 0 if not FAIL else 1


if __name__ == "__main__":
    raise SystemExit(main())
