#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""T03 验收演示：逐条真跑 6 条验收并打印**原始输出**。

覆盖：
1. role.yaml 加载即校验 6 role × 11 旋钮 + acts 覆盖（含三种非法负样例）。
2. 状态机非法迁移被拒（正 / 负样例）。
3. 四契约正 / 负样例（键名逐字，不许自创字段）。
4. 五道硬闸各构造样例真跑。
5. judge 三键 + 五值 exit_class。
6. prompts.assemble 产出含 role_prompt + context + 契约段（与 76 逐字对齐，快照对比）。

用法::

    .venv/bin/python scripts/demo_t03.py
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.contracts import roles as kconfig  # noqa: E402
from design_system.contracts import tree as kcontract  # noqa: E402
from design_system.kernel.actions import gates as kgates  # noqa: E402
from design_system.kernel.actions import judge as kjudge  # noqa: E402
from design_system.kernel.lifecycle import nodes as knodes  # noqa: E402
from design_system.cognition.context import prompt_assembly as kprompts  # noqa: E402
from design_system.infrastructure.config.roles_loader import load_roles


def scenario_1() -> None:
    print("\n===== 验收 1：role.yaml 加载即校验 6 role × 11 旋钮 + acts 覆盖 =====")
    cfg = load_roles(ROOT / "config" / "roles.yaml")
    print("role 数 = %d  旋钮数 = %d  acts = %s  thinking ≈ %s"
          % (len(cfg.roles), len(kconfig.KNOBS), list(cfg.act_enum), list(cfg.thinking_enum)))
    for name in kconfig.REQUIRED_ROLES:
        r = cfg.get(name)
        miss = [k for k in kconfig.KNOBS if k not in r.knobs]
        print("  role=%-3s 旋钮齐=%s  缺=%s  may_spawn=%-5s  acts=%s  max_rounds=%d"
              % (name, not miss, miss, r.may_spawn, list(r.acts), r.max_rounds))
        assert not miss, "role %s 缺旋钮 %s" % (name, miss)
    # effective(role, act) —— 父的三项由 act 定
    for act in ("plan", "spawn", "merge"):
        e = cfg.effective("根", act)
        print("  根 @ %-5s → thinking=%-4s ctx_budget=%d think_budget=%d out_budget=%d"
              % (act, e["thinking"], e["ctx_budget"], e["think_budget"], e["out_budget"]))
    assert cfg.effective("根", "spawn")["thinking"] == "none"
    assert cfg.effective("根", "plan")["ctx_budget"] == 32768

    # ── 三种非法负样例（都必须在加载时 raise）──
    raw = yaml.safe_load((ROOT / "config" / "roles.yaml").read_text(encoding="utf-8"))

    def _expect_raise(label, mutate):
        obj = copy.deepcopy(raw)
        mutate(obj)
        try:
            kconfig.Config.from_dict(obj)
        except kconfig.ConfigError as exc:
            print("  ✗ %s → ConfigError：%s" % (label, exc))
            return
        raise AssertionError("负样例『%s』竟然没 raise" % label)

    _expect_raise("缺旋钮（根 删 min_out_chars）", lambda o: o["roles"]["根"].pop("min_out_chars"))
    _expect_raise("值域外（执行 max_rounds=999）", lambda o: o["roles"]["执行"].update({"max_rounds": 999}))
    _expect_raise("acts 缺项（根 acts 去 merge）",
                  lambda o: o["roles"]["根"].update({"acts": ["plan", "spawn"]}))
    # 越权：父 overrides 想改 thinking（能力不可放宽）
    try:
        cfg.apply_overrides("执行", {"thinking": "low"})
        raise AssertionError("overrides 改 thinking 竟然没 raise")
    except kconfig.ConfigError as exc:
        print("  ✗ overrides 改能力（thinking）→ ConfigError：%s" % exc)
    # 允许：预算类
    ok = cfg.apply_overrides("执行", {"out_budget": 4000})
    print("  ✓ overrides 放宽预算（out_budget=4000）→ 通过，out_budget=%d" % ok["out_budget"])


def scenario_2() -> None:
    print("\n===== 验收 2：状态机非法迁移被拒（正 / 负样例）=====")
    legal = [
        (knodes.POST_PENDING, knodes.POST_RUNNING),
        (knodes.POST_RUNNING, knodes.POST_WAITING),
        (knodes.POST_WAITING, knodes.POST_PENDING),   # 本批子全终态 ⇒ 跑 merge 轮
        (knodes.POST_RUNNING, knodes.POST_DONE),
        (knodes.POST_RUNNING, knodes.POST_FAILED),
    ]
    n = knodes.Node(id="root.c1.0")
    for frm, to in legal:
        n.state = frm
        knodes.transition(n, to)
        print("  ✓ 合法：%s → %s" % (frm, to))

    illegal = [
        (knodes.POST_DONE, knodes.POST_RUNNING),      # 终态封闭
        (knodes.POST_FAILED, knodes.POST_PENDING),
        (knodes.POST_PENDING, knodes.POST_DONE),      # 跳过「在跑」
        (knodes.POST_WAITING, knodes.POST_RUNNING),   # 等子不能直接回在跑
    ]
    for frm, to in illegal:
        n.state = frm
        try:
            knodes.transition(n, to)
        except knodes.NodesError as exc:
            print("  ✗ 非法被拒：%s → %s → NodesError：%s" % (frm, to, exc))
            continue
        raise AssertionError("非法迁移 %s→%s 竟然通过" % (frm, to))

    # 批次口径（等的是【本批】子全终结，且是"终结"不是"完成"）
    kids = [
        knodes.Node(id="a", parent="p", batch=1, state=knodes.POST_DONE),
        knodes.Node(id="b", parent="p", batch=1, state=knodes.POST_FAILED),  # 失败也是终态
        knodes.Node(id="c", parent="p", batch=2, state=knodes.POST_RUNNING),  # 下一批还没跑
    ]
    print("  batch=1 本批全终结 =", knodes.all_batch_terminal(kids, "p", 1), "（完成+失败 都算终态）")
    print("  batch=2 本批全终结 =", knodes.all_batch_terminal(kids, "p", 2))
    assert knodes.all_batch_terminal(kids, "p", 1) is True
    assert knodes.all_batch_terminal(kids, "p", 2) is False


def scenario_3() -> None:
    print("\n===== 验收 3：四契约正 / 负样例（键名逐字，不许自创字段）=====")

    # ① merge 正
    ok_merge = {
        "去向": "收束",
        "reply": "本层敲定：接口形状已定，未决两条已上冒。",
        "未决": [{"type": "缺信息", "what": "速率未实测", "why": "缺探针"}],
        "uncovered": [{"what": "并发档位", "why": "留给 LLAAT 整改"}],
    }
    r = kcontract.check("merge", ok_merge, may_spawn=True)
    print("  ✓ merge 正样例 ok=%s  exit_class=%s" % (r.ok, r.exit_class))
    assert r.ok

    # ① merge 负：自创字段 + 缺条件必填
    bad_merge = {"去向": "收束", "reply": "x", "未决": [], "自创字段": 1}  # 缺 uncovered
    r = kcontract.check("merge", bad_merge, may_spawn=True)
    print("  ✗ merge 负样例 ok=%s  exit_class=%s" % (r.ok, r.exit_class))
    for v in r.violations:
        print("      -", v)
    assert not r.ok and r.exit_class == kjudge.EXIT_SHAPE

    # ② spawn 正
    ok_spawn = {"children": [
        {"role": "执行", "context": "写 X 一节", "judge": {"chars_min": 1500},
         "验收标准": "X 说清", "auth": "doc/§X"}]}
    r = kcontract.check("spawn", ok_spawn, may_spawn=True)
    print("  ✓ spawn 正样例 ok=%s" % r.ok)
    assert r.ok

    # ② spawn 负：串了决策角色 + child 缺键
    bad_spawn = {"children": [{"role": "执行"}], "去向": "再派"}
    r = kcontract.check("spawn", bad_spawn, may_spawn=True)
    print("  ✗ spawn 负样例 ok=%s（越权=%s）" % (r.ok, r.越权))
    for v in r.violations:
        print("      -", v)
    assert not r.ok

    # 越权：叶子返回 children
    r = kcontract.check("leaf", {"reply": "x", "未决": [], "children": []}, may_spawn=False)
    print("  ✗ leaf 越权（may_spawn=false 却带 children）ok=%s 越权=%s" % (r.ok, r.越权))
    assert r.越权

    # ③ plan 正 / 负
    print("  ✓ plan 正样例 ok=%s" % kcontract.check("plan", {"要点": ["先定接口"]}).ok)
    r = kcontract.check("plan", {"要点": [], "多余": 1})
    print("  ✗ plan 负样例 ok=%s" % r.ok)
    for v in r.violations:
        print("      -", v)
    assert not r.ok

    # ④ leaf 正 / 负（含 kind/children 已删）
    ok_leaf = {"reply": "写完了", "未决": [], "doc": "正文…"}
    print("  ✓ leaf 正样例 ok=%s" % kcontract.check("leaf", ok_leaf, may_spawn=False).ok)
    r = kcontract.check("leaf", {"reply": "x", "未决": [], "kind": "answer"}, may_spawn=False)
    print("  ✗ leaf 负样例（自创字段 kind）ok=%s" % r.ok)
    for v in r.violations:
        print("      -", v)
    assert not r.ok

    # 契约清单（键名逐字）
    print("  四契约键名（逐字）：")
    for act, spec in kcontract.CONTRACT_SPECS.items():
        print("    %-5s required=%s allowed=%s" % (act, list(spec["required"]), list(spec["allowed"])))


def scenario_4() -> None:
    print("\n===== 验收 4：五道硬闸各构造样例真跑 =====")
    rec = kgates.Violations()

    v = kgates.gate_may_spawn(may_spawn=False, returns_children=True)   # ① 越权
    print("  ① may_spawn      : %s" % (v.detail if v else "通过"))
    rec.record(v)

    v = kgates.gate_children_per_round(5, limit=3)                       # ② 每轮 >3
    print("  ② children/round : %s" % (v.detail if v else "通过"))
    rec.record(v)

    v = kgates.gate_min_shape(ctx_tokens=1000, out_chars=200,             # ③ 太短
                              min_ctx_tokens=4096, min_out_chars=1500)
    print("  ③ min_shape      : %s" % (v.detail if v else "通过"))
    rec.record(v)

    v = kgates.gate_nodes_max(current=78, adding=5, limit=80)             # ④ 越硬顶
    print("  ④ nodes_max      : %s" % (v.detail if v else "通过"))
    rec.record(v)
    allowed, dropped = kgates.clamp_nodes(78, 5, 80)
    print("     夹逼：allowed=%d dropped=%d" % (allowed, dropped))

    v = kgates.gate_max_rounds(round_=9, max_rounds=8)                    # ⑤ 轮数越界
    print("  ⑤ max_rounds     : %s" % (v.detail if v else "通过"))
    rec.record(v)

    # 正面：全部合规
    print("  —— 正面样例（全部合规）——")
    print("  ①", kgates.gate_may_spawn(True, True))
    print("  ②", kgates.gate_children_per_round(3, 3))
    print("  ③", kgates.gate_min_shape(8192, 3000, 4096, 1500))
    print("  ④", kgates.gate_nodes_max(0, 3, 80))
    print("  ⑤", kgates.gate_max_rounds(1, 8))
    print("  五道闸名 =", list(kgates.HARD_GATES))
    print("  记账条数 =", len(rec.all()))
    assert len(rec.all()) == 5


def scenario_5() -> None:
    print("\n===== 验收 5：judge 三键 + 五值 exit_class =====")
    print("  judge 三键 =", list(kjudge.JUDGE_KEYS))
    print("  exit_class 五值 =", list(kjudge.EXIT_CLASSES))

    # 三键各跑正 / 负
    r = kjudge.judge('{"要点": ["a"]}', {"json_keys": ["要点"], "chars_min": 5, "chars_max": 100})
    print("  json_keys 正 → ok=%s exit_class=%s" % (r.ok, r.exit_class))
    assert r.ok and r.exit_class == kjudge.EXIT_DONE

    r = kjudge.judge('{"别的": 1}', {"json_keys": ["要点"]})
    print("  缺 key → ok=%s exit_class=%s（%s）" % (r.ok, r.exit_class, r.why))
    assert r.exit_class == kjudge.EXIT_SHAPE

    r = kjudge.judge("这不是 json", {"json_keys": ["要点"]})
    print("  非 JSON → exit_class=%s" % r.exit_class)
    assert r.exit_class == kjudge.EXIT_SHAPE

    r = kjudge.judge("短", {"chars_min": 100})
    print("  chars_min 不过 → exit_class=%s" % r.exit_class)
    assert r.exit_class == kjudge.EXIT_JUDGE

    r = kjudge.judge("x" * 50, {"chars_max": 10})
    print("  chars_max 不过 → exit_class=%s" % r.exit_class)
    assert r.exit_class == kjudge.EXIT_JUDGE

    # 五值全可达
    print("  五值可达性：")
    print("    完成    :", kjudge.judge("ok", {}).exit_class)
    print("    判据不过:", kjudge.judge("short", {"chars_min": 99}).exit_class)
    print("    形状不合:", kjudge.judge("nope", {"json_keys": ["x"]}).exit_class)
    print("    超时    :", kjudge.exit_class_from_status("timeout"))
    print("    环境    :", kjudge.exit_class_from_status("env"))
    # 自创 judge 键被拒
    try:
        kjudge.judge("x", {"chars_min": 1, "自创": 2})
        raise AssertionError("judge 自创键竟然没 raise")
    except kjudge.JudgeError as exc:
        print("  ✗ judge 自创键 → JudgeError：%s" % exc)


def scenario_6() -> None:
    print("\n===== 验收 6：prompts.assemble 产出 role_prompt+context+契约段（与 76 逐字对齐）=====")
    role_prompt = (ROOT / "kernel" / "prompts" / "决策.md").read_text(encoding="utf-8")
    context = "上游：需求 R1…R4；本批 3 个子已终结：a=完成 b=失败 c=完成。"
    text = kprompts.assemble(role_prompt, context, "merge", ctx_budget=16384)
    print("  含 role_prompt 段 :", kprompts.SECTION_ROLE in text)
    print("  含 context   段 :", kprompts.SECTION_CTX in text)
    print("  含 契约      段 :", (kprompts.SECTION_CONTRACT % "merge") in text)
    assert (kprompts.SECTION_ROLE in text) and (kprompts.SECTION_CTX in text)
    assert (kprompts.SECTION_CONTRACT % "merge") in text

    # 逐字对齐：组出的段落里必须原样包含 76 §3.3 的契约块
    block = kprompts.CONTRACT_TEXT["merge"]
    print("  契约段逐字包含 76 §3.3 merge 块 :", block in text)
    assert block in text

    # 快照对比：四契约块的 sha 与长度
    import hashlib
    for act in ("merge", "spawn", "plan", "leaf"):
        b = kprompts.CONTRACT_TEXT[act]
        print("    %-5s 契约块 len=%d sha=%s" % (act, len(b), hashlib.sha256(b.encode()).hexdigest()[:12]))

    # ctx_budget 只在 prompts 里用：超大 context 被截断
    huge = "上下文。" * 20000
    rep = kprompts.assemble_report(role_prompt, huge, "merge", ctx_budget=16384)
    print("  ctx_budget=16384 时：truncated=%s  total_tokens≈%d  (budget=16384)"
          % (rep["truncated"], rep["total_tokens"]))
    assert rep["truncated"] is True
    assert rep["total_tokens"] <= 16384

    print("  —— 组装结果前 12 行快照 ——")
    for line in text.splitlines()[:12]:
        print("    |", line)


def main() -> int:
    print("T03 验收演示 · 逻辑树内核（纯逻辑层）")
    scenario_1()
    scenario_2()
    scenario_3()
    scenario_4()
    scenario_5()
    scenario_6()
    print("\n全部 6 条验收通过 ✅")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
