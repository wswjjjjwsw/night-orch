"""kernel.engine —— 调度主循环（挑节点 → 跑 act → 落树 → 心跳）。

照 76 §4.5（多轮父）+ §3.2（状态机）+ §2.3（五道闸）实现，**设计不动**。

一个父的一生（每一轮 = 一次独立的 LLAAT 调用，单轮结束、无状态延续）：

```
r1 plan ──► r2 spawn ──► [子执行] ──► r3 merge ──┬─► r4 spawn ──► [子执行] ──► r5 merge ──┬─► …
                                                 │                                        │
                                        产出"下一批要点"                          产出"下一批要点"
… ──► r_k merge ──►【收束】uncovered 清单
```

**episode 语义**（与 T03 状态机严格对齐）：

* 节点从「待跑」进「在跑」后，首轮跑 ``plan`` + ``spawn`` ⇒ 进「等子节点」；
* 从「等子节点」回来（引擎把「本批子全终态」的父转回「待跑」）= 跑 ``merge`` ⇒
  收束则「完成」，否则再 ``spawn`` ⇒ 回「等子节点」；
* 叶子（执行/调研/审计）= 单次 ``leaf`` ⇒ 「完成」；
* **一次 act 的重试在「在跑」内部进行**（该轮不算数 = 不推进 round），
  重试耗尽才 在跑 → 失败 —— 因此**不产生** 在跑→待跑 这类非法迁移。

驱动器强制：``max_rounds`` 到数 ⇒ 强制以 merge 收束（打日志）；``nodes_max`` 越顶 ⇒ 硬截。

★ 本模块**不含任何起 pi 的代码** —— 模型调用一律经 :class:`kernel.llm.ModelGateway`（经 LLAAT）。
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from common.clock import monotonic
from kernel import contract as contract_mod
from kernel import gates as gates_mod
from kernel import judge as judge_mod
from kernel import nodes as nodes_mod
from kernel import prompts as prompts_mod
from kernel.acts import Acts, Tree, summary_of, wbs_of, wp_of
from kernel.audit import Audit
from kernel.config import Config
from kernel.facts import FactLedger
from kernel.judge import EXIT_DONE, EXIT_ENV, EXIT_JUDGE, EXIT_SHAPE, EXIT_TIMEOUT
from kernel.land import Land
from kernel.nodes import (
    POST_DONE, POST_FAILED, POST_PENDING, POST_RUNNING, POST_WAITING, Node)
from kernel.recover import Recover
from kernel.report import Report
from kernel.rescue import TreeRescue
from kernel.session import Session, session_id
from kernel.store import Store

__all__ = ["EngineError", "Engine", "REPO_ROOT", "MAX_BEATS_DEFAULT",
           "MAX_REWORK_DEFAULT", "MAX_ENV_DEFAULT"]

# 仓库根（role_prompt 相对路径的基准）
REPO_ROOT = Path(__file__).resolve().parent.parent

# 撞墙（步数上限）：阈值集中于此，可由 cli/env 覆盖
MAX_BEATS_DEFAULT = 500
# 单节点内容类 / 环境类重试上限
MAX_REWORK_DEFAULT = 2
MAX_ENV_DEFAULT = 2


class EngineError(RuntimeError):
    """引擎错误（用法 / 结构）。"""


class Engine:
    """逻辑树内核的调度主循环。"""

    def __init__(self, run_dir: Any, config: Config, gateway: Any, *,
                 store: Optional[Store] = None,
                 nodes_max: int = gates_mod.NODES_MAX_DEFAULT,
                 max_beats: int = MAX_BEATS_DEFAULT,
                 max_rework: int = MAX_REWORK_DEFAULT,
                 max_env: int = MAX_ENV_DEFAULT,
                 audit: Optional[Audit] = None,
                 rescue: Optional[TreeRescue] = None,
                 recover: Optional[Recover] = None,
                 produces_rel: str = "out/迭代计划.md",
                 pending_rel: str = "out/未决清单.md",
                 repo_root: Any = None,
                 verbose: bool = False) -> None:
        self.store = store or Store(run_dir)
        self.config = config
        self.gateway = gateway
        self.nodes_max = int(nodes_max)
        self.max_beats = int(max_beats)
        self.max_rework = int(max_rework)
        self.max_env = int(max_env)
        self.repo_root = Path(repo_root) if repo_root is not None else REPO_ROOT
        self.verbose = bool(verbose)
        self.audit = audit or Audit(self.store)
        self.rescue = rescue or TreeRescue(self.store)
        self.recover = recover or Recover(self.store)
        self.acts = Acts(config, self.store)
        self.acts.rework_wps = set()
        self.review_constraints: List[str] = []
        self.review_scopes: List[tuple] = []
        self.rework_wps: set = set()
        self.land = Land(self.store)
        self.report = Report(self.store)
        self.facts = FactLedger(self.store)
        self.produces_rel = produces_rel
        self.pending_rel = pending_rel
        self.session = Session(self.store.run_dir)

        self.tree: Optional[Tree] = None
        self._leaf_fail_streak = 0

    # ── 起树 / 载树 ──────────────────────────────────────────────────────
    def start(self, *, run_id: str, input_text: str = "", frame: str = "") -> Tree:
        """起一棵新树（root=根，待跑）。已有 state.json 时载入。"""
        self.store.ensure_dirs()
        self.session.setup_agent_dir()
        if self.store.state_path.exists():
            loaded = Tree.from_state(self.store.load_state())
            if loaded.nodes:
                self.tree = loaded
                r = loaded.root()
                self._set_review(r.context if r is not None else "")
                return loaded
        tree = Tree(run_id=run_id or "run", root_id="root", nodes_max=self.nodes_max)
        ctx = input_text or ""
        if frame:
            ctx = (ctx + "\n\n# 大框架（frame）\n" + frame).strip()
        root = nodes_mod.new_node(
            "root", parent=None, role="根", context=ctx, auth="all",
            role_prompt=self.config.get("根").role_prompt, batch=0)
        tree.add(root)
        self.tree = tree
        self._set_review(ctx)
        self.store.save_state(tree.to_state())
        return tree

    def load(self) -> Tree:
        """从 ``state.json`` 载入树。"""
        st = self.store.load_state()
        self.tree = Tree.from_state(st)
        if not self.tree.nodes:
            raise EngineError("state.json 里没有节点，无法 resume")
        root = self.tree.root()
        self._set_review(root.context if root is not None else "")
        return self.tree

    # ── 上一轮审核/仲裁的 must_fix → 全局约束 + 允许重做的 WP ----------
    def _set_review(self, text: str) -> None:
        self.review_constraints = self._extract_review_constraints(text)
        wps = set()
        self.review_scopes = []
        for c in self.review_constraints:
            title = c.split("｜", 2)[-1] if "｜" in c else c
            refs = re.findall(r"WP\d+(?:\.\d+)*", title)
            # 约定：条目里**第一个** WP 引用是负责方
            #（如「WP1.2 的 TTL 必须与 WP1.1 共用字段」⇒ 负责方 WP1.2，
            #  WP1.1 只是被引用，不需要为这条修正新增工作包）。
            owner = refs[0] if refs else ""
            self.review_scopes.append((c, owner))
            for m in refs:
                wps.add(m.split(".")[0])
        self.rework_wps = wps
        self.acts.rework_wps = wps

    @staticmethod
    def _extract_review_constraints(text: str) -> List[str]:
        """从树输入里抠出 review-*.json 的 must_fix（顶层 JSON；不碰 Markdown）。"""
        raw = text or ""
        dec = json.JSONDecoder()
        out: List[str] = []
        i = 0
        while i < len(raw):
            m = raw.find("{", i)
            if m < 0:
                break
            try:
                obj, end = dec.raw_decode(raw[m:])
            except json.JSONDecodeError:
                i = m + 1
                continue
            if isinstance(obj, dict):
                mf = obj.get("must_fix")
                if isinstance(mf, list):
                    for it in mf:
                        if isinstance(it, dict):
                            out.append("%s｜%s｜%s" % (
                                it.get("id") or "?", it.get("where") or "-",
                                str(it.get("title") or "")[:240]))
                acts = obj.get("actions")
                if isinstance(acts, list) and not mf:
                    for it in acts:
                        if isinstance(it, dict):
                            out.append("%s｜%s｜%s" % (
                                it.get("id") or "?", it.get("where") or "-",
                                str(it.get("title") or "")[:240]))
            i = m + max(1, end)
        # 去重、限量（叶子 prompt 别被它顶爆）
        seen = set(); uniq = []
        for x in out:
            if x not in seen:
                seen.add(x); uniq.append(x)
        return uniq[:20]

    # ── 主循环 ───────────────────────────────────────────────────────────
    def run(self) -> int:
        """跑主循环；返回内核退出码语义的整数（0/1/3/4）。"""
        if self.tree is None:
            raise EngineError("未 start/load，无法 run")
        tree = self.tree

        rec = self.recover.reconcile(tree)          # ★ 启动 reconcile（只做一次）
        if self.verbose and rec.get("checked"):
            print("    reconcile: 在跑节点 %s → resumed=%s requeued=%s failed=%s"
                  % (rec.get("checked"), rec.get("resumed"),
                     rec.get("requeued"), rec.get("marked_failed")))
        self.store.save_state(tree.to_state())

        wall_hit = False
        while True:
            self._advance_waiting(tree)
            node = self._pick(tree)
            if node is None:
                break
            self._run_node(tree, node)
            self.store.save_state(tree.to_state())
            stop, reason = self._should_stop(tree)
            if stop:
                wall_hit = (reason == "wall")
                if wall_hit:
                    print("    ⏸ 撞墙（步数上限 %d），如实报未走完" % self.max_beats)
                break
        # ★ 覆盖闸：root 收束后，WBS 里仍然没有叶子正文的工作包，
        #   由驱动器补一个 role=执行 的 repair 叶子并跑完（不替模型写正文）。
        #   这一步只补「没人写」的包，不改任何已有产物。
        self._repair_coverage(tree)
        return self._finalize(tree, wall_hit=wall_hit)

    # ── resume：只重跑未终态 / 失败节点 ──────────────────────────────────
    def resume(self) -> int:
        """从 ``state.json`` 恢复：只重跑未终态 / 失败节点，**不整树重跑**。"""
        tree = self.load()
        skipped: List[str] = []
        rerun: List[str] = []
        for node in tree.all():
            if node.state == POST_DONE:
                skipped.append(node.id)
            elif node.state == POST_FAILED:
                node.state = POST_PENDING          # 失败节点复位重跑
                rerun.append(node.id)
            else:
                if node.state == POST_RUNNING:
                    node.state = POST_PENDING
                rerun.append(node.id)
        self.store.append_jsonl("violations.jsonl",
                                {"event": "resume", "skipped": skipped, "rerun": rerun})
        if self.verbose:
            print("    resume: 跳过（已终态）%d 个：%s" % (len(skipped), skipped))
            print("    resume: 将重跑 %d 个：%s" % (len(rerun), rerun))
        return self.run()

    # ── 调度 ─────────────────────────────────────────────────────────────
    def _advance_waiting(self, tree: Tree) -> None:
        """等子节点 →（本批子全终态）→ 待跑。"""
        for node in tree.all():
            if node.state != POST_WAITING:
                continue
            children = tree.children(node.id)
            batch = self._current_batch(children)
            if batch is None:
                continue
            if nodes_mod.all_batch_terminal(children, node.id, batch):
                nodes_mod.transition(node, POST_PENDING)

    def _pick(self, tree: Tree) -> Optional[Node]:
        """挑第一个「待跑」节点（树顺序 = 先父后子）。"""
        for node in tree.all():
            if node.state == POST_PENDING:
                return node
        return None

    @staticmethod
    def _current_batch(children: List[Node]) -> Optional[int]:
        """父当前批次 = 其子中最大的 batch（最近一次 spawn 的批次）。"""
        if not children:
            return None
        return max(c.batch for c in children)

    @staticmethod
    def _direct_delivery(node: Node) -> bool:
        """plan 是否声明「无需分治，直接交付」（零叶完整交付，§6.1）。"""
        if not isinstance(node.result, dict):
            return False
        for k in ("直接交付", "single_node", "single"):
            if node.result.get(k):
                return True
        return False

    # ── 一个节点的 episode ───────────────────────────────────────────────
    def _run_node(self, tree: Tree, node: Node) -> None:
        role = self.config.get(node.role)
        if not role.may_spawn:
            self._run_leaf(tree, node)
            return
        nodes_mod.transition(node, POST_RUNNING)
        if node.act is None:
            # 首轮：plan + spawn
            if not self._run_act(tree, node, "plan"):
                return
            # ★ 零叶完整交付（§6.1）：小任务可以不分治，由根直接产出正文。
            if self._direct_delivery(node):
                if not self._run_act(tree, node, "leaf"):
                    return
                nodes_mod.transition(node, POST_DONE)
                return
            if not self._run_act(tree, node, "spawn"):
                return
            # ★ spawn 产出 0 个子（nodes_max 截断 / 契约过滤）时不能进「等子节点」——
            #   那会永远等下去。驱动器直接强制收束（79 号：驱动器可以强制 merge）。
            if self._current_batch(tree.children(node.id)) is None:
                self._force_close(tree, node, "spawn 未产出子节点（nodes_max 或契约过滤）")
                return
            nodes_mod.transition(node, POST_WAITING)
            self._maybe_attach_audit(tree, node)
            return
        # 从等子节点回来：merge（± spawn）
        if not self._run_act(tree, node, "merge"):
            return
        direction = str((node.result or {}).get("去向") or "")
        if direction in ("再派", "切分"):
            if node.round >= role.max_rounds:
                self._force_close(tree, node, "max_rounds 到数，强制收束")
                return
            # ★ 认知预算触顶（求解叶/探针/审查）⇒ 停止扩树，仍允许收束交付。
            if not self.acts.leaf_budget_available(tree):
                self._force_close(tree, node, "认知预算触顶，强制收束（不再扩树）")
                return
            if not self._run_act(tree, node, "spawn"):
                return
            if self._current_batch(tree.children(node.id)) is None:
                self._force_close(tree, node, "再派 spawn 未产出子节点（nodes_max 或契约过滤）")
                return
            nodes_mod.transition(node, POST_WAITING)
            self._maybe_attach_audit(tree, node)
        else:
            nodes_mod.transition(node, POST_DONE)

    def _run_leaf(self, tree: Tree, node: Node) -> None:
        """叶子（执行/调研/审计）：待跑 → 在跑 → 完成。"""
        nodes_mod.transition(node, POST_RUNNING)
        if not self._run_act(tree, node, "leaf"):
            return
        nodes_mod.transition(node, POST_DONE)

    # ── 跑一次 act（含「在跑」内部的有界重试）──────────────────────────
    def _run_act(self, tree: Tree, node: Node, act: str) -> bool:
        """跑一次 act；重试在「在跑」内部进行。成功 True；耗尽则节点失败并返回 False。"""
        reworks = 0
        envs = 0
        last_why = ""
        while True:
            # ★ 2026-10-18：重试必须带**上一轮为什么不算数**。79 号文档的根因 A：
            #   同 prompt 同 temperature 重试 = 同一个问题问三遍，输出逐字相同。
            #   现场：root.c2.2 连续两次 2848 字 < chars_min 3000。
            res = self._attempt(tree, node, act,
                                retry_why=(last_why if (reworks + envs) else ""))
            if res["ok"]:
                return True
            last_why = res["why"]
            if res["kind"] == EXIT_ENV:
                envs += 1
                if envs > self.max_env:
                    break
            else:
                reworks += 1
                if reworks > self.max_rework:
                    break
        self._fail_node(tree, node, "%s 重试超上限：%s" % (act, last_why))
        return False

    def _attempt(self, tree: Tree, node: Node, act: str,
                 retry_why: str = "") -> Dict[str, Any]:
        """一次模型调用 + parse + 契约 + 机械判据 + 落树（不推进状态）。"""
        role = self.config.get(node.role)
        if role.may_spawn and act in ("plan", "spawn", "merge"):
            eff = self.config.effective(node.role, act)
        else:
            eff = self.config.effective(node.role)
        ctx_budget = int(eff.get("ctx_budget") or 0)

        role_prompt = self._read_role_prompt(node)
        context = self._context(tree, node, act)
        # ★ 暴露集（§5.1）：记录本次动作实际暴露的事实版本/epoch。
        self.facts.expose(node.id, act, self.facts.epoch())
        if retry_why:
            # 把机械判据的拒因放在最前面：模型必须先看到「上一轮差在哪」。
            context = ("# 上一轮为什么不算数（必须针对性修正）\n"
                       + str(retry_why)[:800] + "\n\n" + context)
        prompt = prompts_mod.assemble(role_prompt, context, act, ctx_budget=ctx_budget)

        judge_spec = self._judge_for(node, act)
        sess = session_id(tree.run_id, node.id)

        tree.beat += 1
        t0 = monotonic()
        result = self.gateway.call(
            node.role, act, prompt, judge=judge_spec, node_id=node.id,
            run_id=tree.run_id, beat=tree.beat, session_id=sess,
            workdir=str(self.store.run_dir),
            tags={"run_id": tree.run_id, "node_id": node.id, "act": act,
                  "role": node.role, "round": node.round + 1})
        node.llaat_id = result.task_id
        node.judge_ok = result.judge_ok
        node.judge_why = result.judge_why
        seconds = float(result.usage.get("seconds", monotonic() - t0))
        self._heartbeat(tree)

        # ① 取回失败（环境 / 超时）
        if result.exit_class in (EXIT_ENV, EXIT_TIMEOUT):
            self._record_round(node, act, seconds, 0, result.exit_class)
            return {"ok": False, "kind": EXIT_ENV, "why": result.judge_why}

        # ② 形状：parse + 契约
        payload = self._parse(result.text)
        payload = self._normalize_payload(tree, node, act, payload)
        cr = contract_mod.check(act, payload, may_spawn=role.may_spawn)
        if not cr.ok:
            self._record_round(node, act, seconds, len(result.text), EXIT_SHAPE)
            return {"ok": False, "kind": EXIT_SHAPE,
                    "why": "；".join(cr.violations)[:300]}

        # ③ 内容：机械判据
        #   ★ 2026-10-18：旧实现只在 exit_class == EXIT_JUDGE 时才拦；本地判据返回
        #     「形状不合」（例如 json_keys 缺失）时被**静默放行**，叶子照样落盘。
        #     现在任何 judge_ok=False 都算这一轮不算数。
        if not result.judge_ok:
            kind = result.exit_class or EXIT_JUDGE
            self._record_round(node, act, seconds, len(result.text), kind)
            return {"ok": False, "kind": kind, "why": result.judge_why}

        # ④ 落树
        try:
            self._land_act(tree, node, act, payload)
        except Exception as exc:  # noqa: BLE001 — 落树失败按形状不合
            self._record_round(node, act, seconds, len(result.text), EXIT_SHAPE)
            return {"ok": False, "kind": EXIT_SHAPE, "why": str(exc)[:300]}

        # ④a 暴露集复核（§5.1）：merge/leaf 前检查动作输入 epoch 之后的事实变更。
        if act in ("merge", "leaf"):
            self._check_fact_changes(tree, node)

        # ④b 两段式规划：根 plan 落树后再跑一次「覆盖/职责审计 + 决策/细节问题」补丁。
        #     它是增量：审计失败只记账，stage-1 的 WBS 仍然有效。
        if act == "plan":
            try:
                self._plan_audit(tree, node)
            except Exception as exc:  # noqa: BLE001 — 审计不许拖垮 plan
                self.store.append_jsonl("violations.jsonl", {
                    "event": "plan_audit_crash", "node": node.id,
                    "why": str(exc)[:300]})

        # ⑤ 收束终审（merge 收束 ⇒ 补跑全量终审；有 blocker ⇒ 该轮作废）
        if act == "merge" and str((node.result or {}).get("去向") or "") == "收束":
            fr = self.audit.full_review(tree)
            if fr.get("blocker"):
                node.result = dict(payload)
                node.result["_full_review_blocker"] = fr["blockers"]
                self._record_round(node, act, seconds, len(result.text), EXIT_JUDGE)
                return {"ok": False, "kind": EXIT_JUDGE,
                        "why": "全量终审有 blocker：%s" % fr["blockers"]}

        # D-B：驱动器落盘（模型回吐正文）
        try:
            self.land.write_node_doc(node)
        except Exception:  # noqa: BLE001
            self.store.append_jsonl("violations.jsonl",
                                    {"event": "doc_write_failed", "node": node.id})

        # 推进 round（只有成功时才推进 —— 该轮不算数 = round 不前进）
        node.act = act
        node.round += 1
        self._record_round(node, act, seconds, len(result.text), EXIT_DONE,
                           pending=len(node.未决 or []))
        if act == "leaf" and node.judge_ok:
            self._leaf_fail_streak = 0
        return {"ok": True, "kind": EXIT_DONE, "why": ""}

    def _land_act(self, tree: Tree, node: Node, act: str, payload: Any) -> None:
        if not isinstance(payload, dict):
            raise ValueError("payload 不是对象")
        if act == "plan":
            self.acts.plan(node, payload)
        elif act == "spawn":
            outcome = self.acts.spawn(node, payload, tree, batch=node.round + 1)
            if isinstance(node.result, dict) and outcome.reused:
                node.result["_reused"] = list(outcome.reused)
            if self.verbose:
                print("      spawn 落树：created=%s reused=%s dropped=%d clamped=%d"
                      % (outcome.created, outcome.reused,
                         outcome.dropped, outcome.clamped))
        elif act == "merge":
            self.acts.merge(node, payload)
        else:
            self.acts.leaf(node, payload)

    # ── 两段式规划 · 第二段：覆盖/职责审计（只出补丁）────────────────────
    def _plan_audit_enabled(self, node: Node) -> bool:
        """第二段是否开跑：默认只给根；ORCH_PLAN_AUDIT=all 给所有父；off 关。"""
        mode = str(os.environ.get("ORCH_PLAN_AUDIT", "1")).strip().lower()
        if mode in ("0", "off", "false", "no", "none"):
            return False
        if mode != "all" and node.role != "根":
            return False
        # 离线桩的 responder 只会四种固定形状，跑不通审计；单独测审计时显式 FORCE=1。
        if (type(getattr(self.gateway, "runner", None)).__name__ == "StubRunner"
                and str(os.environ.get("ORCH_PLAN_AUDIT_FORCE", "")).strip().lower()
                not in ("1", "true", "yes", "on")):
            return False
        return True

    def _plan_audit(self, tree: Tree, node: Node) -> None:
        """plan 落树后的第二次调用：覆盖/重叠审计 + 每包 decisions + 每节 detail_question。

        只接受**补丁**（patches[]），不重写整份 plan；审计失败只记账，不改变 plan 的成败。
        """
        if not self._plan_audit_enabled(node):
            return
        res = node.result if isinstance(node.result, dict) else {}
        wps = [w for w in (res.get("work_packages") or []) if isinstance(w, dict)]
        if len(wps) < 2 or res.get("plan_audit"):
            return
        brief = []
        for w in wps:
            brief.append({k: w.get(k) for k in (
                "id", "title", "covers", "required_sections", "acceptance",
                "contracts", "depends_on", "integration_check", "failure_modes")
                if w.get(k) is not None})
        ctx_chars = int(os.environ.get("ORCH_PLAN_AUDIT_CTX_CHARS", "20000"))
        upstream = (node.context or "")[:ctx_chars]
        prompt = (
            "# 你要做的（覆盖与职责审计；一次完成，不要调用任何工具）\n"
            "下面是已经产出的 WBS 与上游材料。只做审计并输出**补丁**，不要重写整份 plan。\n\n"
            "1. 覆盖审计：阶段 3/4/5/6/7 是否都有人负责？上游的每个子问题是否至少落在一个包里？\n"
            "2. 职责审计：是否有两包在写同一件事（重叠）？是否有包在凑数（删掉不影响覆盖）？\n"
            "3. 每个包给 2 条 decisions：已经拍定的设计取舍（一句话一条，具体、可执行）。\n"
            "4. 每节给 1 个 detail_question：执行叶子写这一节前必须先回答的具体问题。\n"
            "5. 只更新受影响的包；没变化的包不要出现在 patches 里。\n\n"
            "# 输出（只输出这个 JSON，不要围栏、不要解释）\n"
            '{"coverage": {"missing": [{"what": "…", "why": "…"}], '
            '"overlaps": [{"wps": ["WP1", "WP3"], "why": "…", "建议": "…"}]},\n'
            ' "patches": [{"id": "WP1", "decisions": ["…", "…"], '
            '"section_questions": {"小节名": "问题"}, "add_sections": ["…"], '
            '"contracts_add": ["…"], "integration_check": "…", "failure_modes_add": ["…"]}],\n'
            ' "open_questions": ["…"]}\n\n'
            "# 已产出的 WBS\n"
            + json.dumps(brief, ensure_ascii=False, indent=1)
            + "\n\n# 上游材料（节选）\n" + upstream
        )
        tree.beat += 1
        t0 = monotonic()
        try:
            result = self.gateway.call(
                node.role, "plan", prompt,
                judge={"json_keys": ["patches"]}, node_id=node.id + "#audit",
                run_id=tree.run_id, beat=tree.beat,
                session_id=session_id(tree.run_id, node.id + "#audit"),
                workdir=str(self.store.run_dir),
                tags={"run_id": tree.run_id, "node_id": node.id,
                      "act": "plan_audit", "role": node.role},
                # ★ 2026-10-20：第二段只出补丁，关思考 + 6000 输出。
                #   实测 thinking medium + 16K 输出会撞 LLAAT 900s 上限（plan-probe 第一次）。
                thinking_override=os.environ.get("ORCH_PLAN_AUDIT_THINKING") or "off",
                max_tokens_override=int(os.environ.get("ORCH_PLAN_AUDIT_MAX_TOKENS") or "6000"))
        except Exception as exc:  # noqa: BLE001
            self._record_round(node, "plan_audit", monotonic() - t0, 0, EXIT_ENV)
            self.store.append_jsonl("violations.jsonl", {
                "event": "plan_audit_call_failed", "node": node.id,
                "why": str(exc)[:300]})
            return
        seconds = float((result.usage or {}).get("seconds") or (monotonic() - t0))
        if not result.judge_ok:
            self._record_round(node, "plan_audit", seconds, len(result.text or ""),
                               result.exit_class or EXIT_JUDGE)
            self.store.append_jsonl("violations.jsonl", {
                "event": "plan_audit_failed", "node": node.id,
                "why": (result.judge_why or "")[:300]})
            return
        obj = self._parse(result.text)
        if not isinstance(obj, dict) or not isinstance(obj.get("patches"), list):
            self._record_round(node, "plan_audit", seconds, len(result.text or ""), EXIT_SHAPE)
            self.store.append_jsonl("violations.jsonl", {
                "event": "plan_audit_shape", "node": node.id,
                "why": "audit 回吐不是带 patches[] 的对象"})
            return
        by_id = {str(w.get("id")): w for w in wps if w.get("id")}
        applied: List[str] = []
        for p in obj.get("patches") or []:
            if not isinstance(p, dict):
                continue
            wid = str(p.get("id") or "")
            w = by_id.get(wid)
            if w is None:
                self.store.append_jsonl("violations.jsonl", {
                    "event": "plan_audit_unknown_wp", "node": node.id, "wp": wid})
                continue
            dec = p.get("decisions")
            if isinstance(dec, list) and dec:
                w["decisions"] = [str(x) for x in dec][:2]
            sq = p.get("section_questions")
            if isinstance(sq, dict) and sq:
                w["section_questions"] = {str(k): str(v) for k, v in sq.items()}
            for src_key, dst_key in (("add_sections", "required_sections"),
                                     ("contracts_add", "contracts"),
                                     ("failure_modes_add", "failure_modes")):
                vals = p.get(src_key)
                if not isinstance(vals, list) or not vals:
                    continue
                cur = w.get(dst_key)
                if not isinstance(cur, list):
                    cur = []
                for v in vals:
                    sv = str(v)
                    if sv and sv not in cur:
                        cur.append(sv)
                w[dst_key] = cur
            ic = p.get("integration_check")
            if isinstance(ic, str) and ic.strip():
                w["integration_check"] = ic.strip()
            applied.append(wid)
        cov = obj.get("coverage") if isinstance(obj.get("coverage"), dict) else {}
        oq = obj.get("open_questions") if isinstance(obj.get("open_questions"), list) else []
        res["work_packages"] = wps
        res["plan_audit"] = {"coverage": cov, "open_questions": oq,
                             "applied": applied, "seconds": round(seconds, 3)}
        self._record_round(node, "plan_audit", seconds, len(result.text or ""), EXIT_DONE)
        self.store.append_jsonl("plan-audit.jsonl", {
            "node": node.id, "applied": applied, "coverage": cov,
            "open_questions": oq, "seconds": round(seconds, 3)})
        self._heartbeat(tree)

    def _check_fact_changes(self, tree: Tree, node: Node) -> None:
        """检查事实变更与本次暴露集的交集；有交集则标注需复核（有界）。"""
        exp = self.facts.last_exposure(node.id)
        if not exp:
            return
        changes = self.facts.changed_since(int(exp.get("epoch") or 0))
        if not changes:
            return
        exposed = exp.get("facts") or {}
        affected = [r for r in changes if str(r.get("id")) in exposed]
        if not affected:
            return
        items = [{"id": r.get("id"), "version": r.get("version"),
                  "digest": r.get("digest"), "source": r.get("source")}
                 for r in affected]
        if not isinstance(node.result, dict):
            node.result = {"result": node.result}
        try:
            limit = max(0, int(os.environ.get("ORCH_FACT_RECHECK_LIMIT", "1")))
        except (TypeError, ValueError):
            limit = 1
        count = int(node.result.get("_fact_recheck_count") or 0) + 1
        node.result["_fact_changes"] = items
        node.result["_fact_recheck_count"] = count
        self.store.append_jsonl("violations.jsonl", {
            "event": "fact_changed", "node": node.id,
            "exposed_epoch": exp.get("epoch"), "changes": items,
            "status": ("recheck_required" if count <= limit else "unresolved")})

    def _fail_node(self, tree: Tree, node: Node, why: str) -> None:
        """把一个节点标失败（失败 = 终态，不消失；父收拢时以机械模板出现）。"""
        if node.state == POST_RUNNING:
            nodes_mod.transition(node, POST_FAILED)
        else:
            node.state = POST_FAILED
        node.judge_ok = False
        node.judge_why = str(why)[:300]
        node.result = {"失败": why, "机械模板": True}
        if not self.config.get(node.role).may_spawn:
            self._leaf_fail_streak += 1
        self.store.append_jsonl("violations.jsonl",
                                {"event": "node_failed", "node": node.id, "why": str(why)[:200]})

    def _force_close(self, tree: Tree, node: Node, why: str) -> None:
        """驱动器强制收束（打日志，不静默）。"""
        keep = {}
        if isinstance(node.result, dict):
            for k in ("work_packages", "merge_points", "test_plan", "open_questions",
                      "plan_audit", "_reused", "_fact_changes"):
                if k in node.result:
                    keep[k] = node.result[k]
        node.result = dict(node.result or {})
        node.result.update(keep)
        node.result["_forced"] = why
        node.result.setdefault("去向", "收束")
        node.result.setdefault("uncovered", [])
        self.store.append_jsonl("violations.jsonl",
                                {"event": "force_close", "node": node.id, "why": why})
        print("    ⚠ %s（节点 %s）" % (why, node.id))
        if node.state == POST_RUNNING:
            nodes_mod.transition(node, POST_DONE)
        else:
            node.state = POST_DONE

    def _collect_unresolved_facts(self, tree: Tree) -> None:
        """把超限未复核的事实变更写进根未决清单（不静默）。"""
        try:
            limit = max(0, int(os.environ.get("ORCH_FACT_RECHECK_LIMIT", "1")))
        except (TypeError, ValueError):
            limit = 1
        unresolved: List[Dict[str, Any]] = []
        for n in tree.all():
            if not isinstance(n.result, dict):
                continue
            fc = n.result.get("_fact_changes")
            if fc and int(n.result.get("_fact_recheck_count") or 0) > limit:
                unresolved.extend(fc)
        if not unresolved:
            return
        root = tree.root()
        if root is not None:
            if not isinstance(root.result, dict):
                root.result = {}
            unc = root.result.get("uncovered")
            unc = unc if isinstance(unc, list) else []
            for it in unresolved:
                unc.append({"what": "事实变更未复核：%s" % it.get("id"),
                            "why": "动作暴露 epoch 之后事实已修订"})
            root.result["uncovered"] = unc
        self.store.append_jsonl("violations.jsonl",
                                {"event": "fact_unresolved", "items": unresolved})

    # ── 审计枝 ───────────────────────────────────────────────────────────
    def _maybe_attach_audit(self, tree: Tree, node: Node) -> None:
        """每批满 interval（默认 3）个非审计子 ⇒ 挂一只只读审计枝。"""
        children = tree.children(node.id)
        batch = self._current_batch(children)
        if batch is None:
            return
        batch_nodes = nodes_mod.batch_children(children, node.id, batch)
        n_non_audit = self.audit.count_auditable(batch_nodes)
        if self.audit.due(n_non_audit):
            a = self.audit.attach(node, tree, batch=batch, brothers=batch_nodes)
            if a is not None and self.verbose:
                print("      审计枝挂载：%s（审本批 %d 个子）" % (a.id, n_non_audit))

    # ── 停止 / 收尾 ──────────────────────────────────────────────────────
    def _should_stop(self, tree: Tree) -> Tuple[bool, str]:
        root = tree.root()
        if root is not None and nodes_mod.is_terminal(root.state):
            return True, "root_terminal"
        if tree.stop:
            return True, "rescue"
        if tree.beat >= self.max_beats:
            return True, "wall"
        return False, ""

    def _finalize(self, tree: Tree, *, wall_hit: bool) -> int:
        root = tree.root()
        done = bool(root is not None and root.state == POST_DONE)
        if done:
            exit_class, rc = EXIT_DONE, 0
        elif wall_hit:
            exit_class, rc = EXIT_TIMEOUT, 4
        elif tree.stop:
            exit_class, rc = EXIT_ENV, 3
        else:
            exit_class, rc = EXIT_SHAPE, 1
        self._collect_unresolved_facts(tree)
        v = self.report.write_all(tree, produces_rel=self.produces_rel,
                                  pending_rel=self.pending_rel, exit_class=exit_class)
        self.store.save_state(tree.to_state())
        if self.verbose:
            print("    收工：root=%s verdict=%s nodes=%d rounds=%d"
                  % (v.get("root_state"), v.get("verdict"), v.get("nodes"), v.get("rounds")))
        return rc

    # ── 上下文 / 判据 / 辅助 ─────────────────────────────────────────────
    def _read_role_prompt(self, node: Node) -> str:
        rel = node.role_prompt or self.config.get(node.role).role_prompt
        p = self.repo_root / rel
        if p.exists():
            try:
                return p.read_text(encoding="utf-8")
            except OSError:
                return ""
        return ""

    def _context(self, tree: Tree, node: Node, act: str) -> str:
        """按 act 造该轮的 context（上游 / 已想好的要点 / 本批子回话 / WBS 覆盖）。"""
        lines: List[str] = []
        if self.review_constraints:
            own = wp_of(node) if node is not None else ""
            items: List[str] = []
            for c, owner in getattr(self, "review_scopes", []) or []:
                if not owner:
                    items.append("- " + c)
                elif not own:
                    items.append("- [负责方 %s] %s" % (owner, c))
                elif own == owner or own.startswith(owner + "."):
                    items.append("- [你负责] " + c)
                else:
                    items.append("- [负责方 %s；不属于你的 WP] %s" % (owner, c))
            if len(items) != len(self.review_constraints):
                items = ["- " + x for x in self.review_constraints]
            lines.append(
                "# 全局必须修正（上一轮审核/仲裁）\n"
                + "\n".join(items)
                + "\n落实纪律：修正只改你负责范围内的写法与口径，**不新增工作包**；"
                  "标了「不属于你的 WP」的条目不要代劳、不要为它新建子包，"
                  "只在自己的引用处保持同一口径。")
        facts_text = self.facts.render()
        if facts_text:
            lines.append(
                "# 当前有效事实（版本化；引用时必须带来源与版本，不得把推论写成事实）\n"
                + facts_text)
        if act == "plan":
            lines.append("# 上游输入\n" + (node.context or "（无）"))
            if node.role == "根":
                lines.append(
                    "# 你要做的（一次完成，不要调用任何工具）\n"
                    "1. 先判断任务是否需要分治。**不需要**时输出 "
                    '{"要点": ["…"], "直接交付": true} 并停止——驱动器会让你直接产出正文。\n'
                    "2. 需要分治时，按问题组织 work_packages；数量由问题决定，"
                    "不要求固定 8~10 个，也不要求覆盖阶段编号。\n"
                    "3. 每个包给 required_sections（这一包必须回答的小节）与 acceptance；"
                    "有共享契约/依赖/失败模式时写 contracts / depends_on / failure_modes。\n"
                    "4. 自检：有没有职责重叠？有没有为凑数拆包？修正后再输出。\n"
                    "5. 只输出 plan JSON；不要在这里写正文。")
            else:
                own_wp = wp_of(node)
                own_sections: List[str] = []
                parent = tree.get(node.parent) if node.parent else None
                if parent is not None and own_wp:
                    for w in wbs_of(parent):
                        if str(w.get("id")) == own_wp:
                            own_sections = [str(x) for x in (w.get("required_sections") or [])]
                            break
                if own_sections:
                    lines.append(
                        "# 本 WP 的 required_sections（你的子包只能覆盖这些小节）\n"
                        + "\n".join("- " + x for x in own_sections))
                lines.append(
                    "# 你要做的\n"
                    "你的落点是一个工作包；把它拆成 2~3 个可独立写的子节。\n"
                    "★ 子包必须逐条落在上面的 required_sections 内；**不得**把别的 WP 的职责"
                    "收进来（自检：某个子节如果是别的包的 required_sections，就不要建它），"
                    "也不得为落实全局修正另立子包——修正只改写法与口径，不产生新工作包。\n"
                    "给 work_packages（子包 id 用 WPx.y，仍要 required_sections / acceptance）"
                    "和 要点[]；不要写正文。")
        elif act == "spawn":
            plan_res = node.result or {}
            points = plan_res.get("要点") if isinstance(plan_res, dict) else None
            lines.append("# 已想好的要点\n" + json.dumps(points or [], ensure_ascii=False))
            wps = wbs_of(node)
            if wps:
                lines.append("# 本层 WBS（必须逐包派人）\n"
                             + json.dumps(wps, ensure_ascii=False, indent=2))
                cov = self._coverage_summary(tree, node)
                lines.append("# 当前覆盖\n" + json.dumps(cov, ensure_ascii=False, indent=2))
                lines.append(
                    "# 你要做的\n"
                    "为每个**未覆盖**的工作包派一个子；子定义必须带 `wp` = 该包 id。\n"
                    "复杂包（required_sections ≥ 3 或要拆子节）用 role=规划；"
                    "单节包用 role=执行；只取证用 role=调研。\n"
                    "每轮最多 %d 个；不要派 role=决策，不要派「根」。\n"
                    "子 context 里写清：该包标题、required_sections、acceptance、source_refs；\n"
                    "还要带上该包的 decisions / section_questions / contracts（第二段规划已给，没有就省略）。\n"
                    "★ 每个子定义必须写 summary（20~60 字）：读者只看这一句就知道它具体干什么；"
                    "不许写“完成设计/补全细节”这类空话。"
                    % self.config.get(node.role).knobs.get("max_children_per_round", 3))
            else:
                lines.append("# 你要做的\n照要点写成 1~%d 个完整子定义。"
                             % self.config.get(node.role).knobs.get("max_children_per_round", 3))
        elif act == "merge":
            children = tree.children(node.id)
            batch = self._current_batch(children)
            batch_nodes = (nodes_mod.batch_children(children, node.id, batch)
                           if batch is not None else [])
            lines.append("# 本批子回话（reply / 未决 / 机械结论）")
            for ch in batch_nodes:
                lines.append("- %s[role=%s, wp=%s, summary=%s, state=%s, judge_ok=%s]\n   reply: %s\n   未决: %s"
                             % (ch.id, ch.role, wp_of(ch) or "-",
                                summary_of(ch) or "-", ch.state, ch.judge_ok,
                                ch.reply or "（无）",
                                json.dumps(ch.未决 or [], ensure_ascii=False)))
                fc = (ch.result or {}).get("_fact_changes") if isinstance(ch.result, dict) else None
                if fc:
                    lines.append("   ⚠ 事实已变更：%s（复核后再复用其结论）"
                                 % ", ".join(str(x.get("id")) for x in fc))
            # ★ 重复派发复用（§7）：父本轮重复派发的已完成子，把已有结果一起回给它，
            #   避免「重复派发 ⇒ 空转」。
            reused_ids = (node.result or {}).get("_reused") if isinstance(node.result, dict) else None
            for cid in (reused_ids or []):
                ch = tree.get(str(cid))
                if ch is None:
                    continue
                lines.append("- %s[复用已完成, role=%s, wp=%s, summary=%s]\n   reply: %s\n   未决: %s"
                             % (ch.id, ch.role, wp_of(ch) or "-",
                                summary_of(ch) or "-", ch.reply or "（无）",
                                json.dumps(ch.未决 or [], ensure_ascii=False)))
            if wbs_of(node):
                cov = self._coverage_summary(tree, node)
                lines.append("# WBS 覆盖（代码算的，不是猜的）\n"
                             + json.dumps(cov, ensure_ascii=False, indent=2))
                lines.append(
                    "# 你要做的\n"
                    "三选一（再派 / 切分 / 收束）。收束不被 WBS 覆盖机械禁止："
                    "只要有足够有效结论就可以随时收束；"
                    "uncovered 必须如实列出仍未解的项（没有就 []）。"
                    "需要更多子结论时 去向=再派；某个子没做透就 去向=切分 + 切分目标。")
            if node.round + 1 >= self.config.get(node.role).max_rounds:
                lines.append("# ★ 已到轮数上限，驱动器要求你【收束】。")
            if not wbs_of(node):
                lines.append("# 你要做的\n读本批每个子 ⇒ 三选一（再派 / 切分 / 收束）。")
        else:  # leaf
            wp = wp_of(node)
            if wp:
                lines.append("# 你的工作包\n" + wp)
            lines.append("# 落点（context）\n" + (node.context or "（无）"))
            lines.append("# 授权区间（auth）\n" + (node.auth or "（无）"))
            lines.append("# 你要做的\n按上述产出 reply / 未决（may_write 时可带 doc）。"
                         "正文要覆盖工作包 required_sections 的每一节。")
        return "\n\n".join(lines)

    def _descendants(self, tree: Tree, node_id: str) -> List[Node]:
        out: List[Node] = []
        stack = [node_id]
        while stack:
            cur = stack.pop()
            for ch in tree.children(cur):
                out.append(ch)
                stack.append(ch.id)
        return out

    def _coverage_summary(self, tree: Tree, parent: Node) -> Dict[str, Any]:
        """按代码算 WBS 覆盖：每个包有没有子、有没有叶子正文、阶段是否齐。"""
        wps = wbs_of(parent)
        rows: List[Dict[str, Any]] = []
        missing: List[str] = []
        stages: List[str] = []
        for wp in wps:
            wid = str(wp.get("id") or "")
            if not wid:
                continue
            direct = [ch for ch in tree.children(parent.id) if wp_of(ch) == wid]
            nodes = list(direct)
            for ch in direct:
                nodes.extend(self._descendants(tree, ch.id))
            docs = 0
            for n in nodes:
                if n.role not in ("执行", "调研"):
                    continue
                # 失败节点的 result 是机械模板（{"失败":...}），不是正文；
                # 不能拿它冒充叶子正文，否则覆盖闸会漏补。
                if getattr(n, "state", "") == "失败":
                    continue
                txt = ""
                try:
                    txt = self.store.read_doc(n.id) or ""
                except Exception:
                    txt = ""
                if not txt:
                    txt = self.land.node_text(n)
                if txt and len(txt.strip()) >= 200:
                    docs += 1
            covered = bool(direct) and docs > 0
            if not covered:
                missing.append(wid)
            for s in (wp.get("covers") or []):
                stages.append(str(s))
            rows.append({"id": wid, "title": wp.get("title", ""),
                         "children": [ch.id for ch in direct],
                         "leaf_docs": docs, "covered": covered})
        # 阶段覆盖只对根有意义；非根父的 covers 是父包 id / 子节，不是 3..7。
        if parent.role == "根":
            need = ["3", "4", "5", "6", "7"]
            missing_stages = [s for s in need if s not in set(stages)]
        else:
            missing_stages = []
        return {"work_packages": rows, "missing": missing,
                "stages": sorted(set(stages)), "missing_stages": missing_stages}

    def _repair_coverage(self, tree: Tree) -> None:
        """WBS 覆盖闸：对根和每个规划/决策父都补「没有叶子正文」的工作包。

        ★ design-system-v1 §6.1：固定 WBS 退出默认策略 —— 覆盖不再是派发义务。
          默认**关闭**；仅在显式 ORCH_COVERAGE_REPAIR=1 时保留旧行为（过渡用）。
        """
        if str(os.environ.get("ORCH_COVERAGE_REPAIR", "0")).lower() not in (
                "1", "true", "yes", "on"):
            return
        root = tree.root()
        if root is None:
            return
        for _ in range(4):                    # 根 → 规划 → 补出来的规划 → …
            added = 0
            parents = [root] + [n for n in tree.all() if n.role in ("规划", "决策")]
            for parent in parents:
                if parent is not None and parent.state == POST_DONE:
                    added += self._repair_one(tree, parent)
            if added == 0:
                break
            while tree.beat < self.max_beats:
                n = self._pick(tree)
                if n is None:
                    break
                self._run_node(tree, n)
                self.store.save_state(tree.to_state())
                self._heartbeat(tree)
        # 最后把可能残留的 pending 清空
        while tree.beat < self.max_beats:
            n = self._pick(tree)
            if n is None:
                break
            self._run_node(tree, n)
            self.store.save_state(tree.to_state())
            self._heartbeat(tree)

    def _repair_one(self, tree: Tree, parent: Node) -> int:
        """给一个父补它 WBS 里缺叶子正文的包；返回新增节点数。"""
        wps = wbs_of(parent)
        if not wps:
            return 0
        cov = self._coverage_summary(tree, parent)
        missing = list(cov.get("missing") or [])
        stage_missing = list(cov.get("missing_stages") or []) if parent.role == "根" else []
        if not missing and not stage_missing:
            return 0
        extra: List[Dict[str, Any]] = []
        for s in stage_missing:
            extra.append({
                "id": "STAGE-%s" % s,
                "title": "阶段 %s 的收口正文" % s,
                "covers": [s],
                "required_sections": ["该阶段要交付的设计内容", "与其它阶段的接口/依赖", "验收判据"],
                "acceptance": "有一篇覆盖阶段 %s 的正文" % s,
                "source_refs": [],
            })
        existing_ids = {w.get("id") for w in wps}
        todo = ([w for w in wps if str(w.get("id")) in missing]
                + [w for w in extra if w.get("id") not in existing_ids])
        if not todo:
            return 0
        base_batch = max([n.batch for n in tree.children(parent.id)] or [0]) + 1
        made = 0
        # ★ 2026-10-20：同一父可能被 _repair_coverage 连查多轮，而补跑子还没执行。
        #   旧实现每轮都从 repair0 重新编号 ⇒ 第二轮撞 id 直接抛 ActsError
        #   （tests/test_plan_audit 的 WBS 覆盖不全场景复现）。
        #   现在：① 该 WP 已有未失败的补跑子 ⇒ 跳过；② id 用未占用的最小序号。
        used_ids = set(tree.nodes)
        for i, wp in enumerate(todo):
            wid = str(wp.get("id") or ("REPAIR-%d" % i))
            if any(((c.merge or {}).get("repair") and (c.merge or {}).get("wp") == wid
                    and getattr(c, "state", "") != "失败")
                   for c in tree.children(parent.id)):
                continue
            ctx = (
                "# 工作包 [%s] %s\n\n"
                "## required_sections\n%s\n\n## acceptance\n%s\n\n## source_refs\n%s\n\n"
                "请写一篇完整正文，逐节覆盖 required_sections；缺材料就写进未决，不要编造。"
                % (wid, wp.get("title", ""),
                   "\n".join("- " + str(x) for x in (wp.get("required_sections") or [])),
                   wp.get("acceptance", ""),
                   "\n".join("- " + str(x) for x in (wp.get("source_refs") or []))))
            sections = wp.get("required_sections") or []
            # ★ 2026-10-19：补跑只补「一篇没人写的正文」，一律用执行叶子。
            #   旧逻辑 sections>=3 就派规划，规划还要再占节点派子；nodes_max 一到，
            #   规划节点自己完成却一个字没写（smoke3 的 WP4 就是这样丢的）。
            role = "执行"
            k = 0
            cid = "%s.repair%d" % (parent.id, k)
            while cid in used_ids:
                k += 1
                cid = "%s.repair%d" % (parent.id, k)
            used_ids.add(cid)
            child = nodes_mod.new_node(
                cid,
                parent=parent.id, role=role, context=ctx,
                judge=({} if role == "规划" else {"chars_min": 800}),
                验收标准=str(wp.get("acceptance") or ""), auth="all",
                role_prompt=self.config.get(role).role_prompt,
                batch=base_batch)
            child.merge = {"wp": wid, "repair": True,
                           "summary": "覆盖闸补跑：%s" % str(wp.get("title") or wid)[:50]}
            if not tree.add(child):
                break
            self.store.append_jsonl("violations.jsonl", {
                "event": "coverage_repair", "parent": parent.id, "wp": wid,
                "node": child.id, "why": "工作包没有叶子正文"})
            if self.verbose:
                print("    coverage repair: %s/%s → %s" % (parent.id, wid, child.id))
            made += 1
        return made

    def _judge_for(self, node: Node, act: str) -> Dict[str, Any]:
        """机械判据（喂 LLAAT）：按 act 定基础形状键；叶子用父给的 judge。"""
        if act == "plan":
            return {"json_keys": ["要点"]}
        if act == "spawn":
            return {"json_keys": ["children"]}
        if act == "merge":
            return {"json_keys": ["去向", "reply", "未决"]}
        j = dict(node.judge or {})
        # ★ design-system-v1 §6.3：不默认把输出长度当质量证据。
        #   父显式给的 chars_min 保留；role 的 min_out_chars 只在显式开启时兜底。
        if str(os.environ.get("ORCH_MIN_OUT_CHARS", "0")).lower() in ("1", "true", "yes", "on"):
            try:
                floor = self.config.get(node.role).knobs.get("min_out_chars")
                if floor:
                    j["chars_min"] = max(int(j.get("chars_min") or 0), int(floor))
            except Exception:  # noqa: BLE001
                pass
        return j

    def _normalize_payload(self, tree: "Tree", node: Node, act: str, payload: Any) -> Any:
        """把模型常用的**同义键**收敛到契约键（确定性别名，不做语义猜测）。

        ★ 2026-10-18 现场：规划节点的 plan 回吐 `{"plan_blocks":[{"title","description"}…]}`，
          而契约要 `{"要点":[…]}` ⇒ json_keys 判不过、同 prompt 重试三次逐字复现。
          这不是「模型不听话」能修好的；给一层**只认已知别名**的收敛，并记账。
        """
        if not isinstance(payload, dict):
            return payload
        # ★ WBS：只认已知别名；缺 要点 时从 work_packages 派生（形状兜底）。
        if act == "plan":
            for name in ("workpackages", "wbs", "工作包"):
                if name in payload and "work_packages" not in payload:
                    payload["work_packages"] = payload.pop(name)
                    self.store.append_jsonl("violations.jsonl", {
                        "event": "contract_alias", "node": node.id, "act": act,
                        "from": name, "to": "work_packages"})
            wps = payload.get("work_packages")
            if isinstance(wps, list):
                for i, wp in enumerate(wps):
                    if not isinstance(wp, dict):
                        continue
                    wp.setdefault("id", "WP%d" % (i + 1))
                    wp.setdefault("title", str(wp.get("id") or "工作包"))
                    wp.setdefault("required_sections", ["该包的正文"])
                    wp.setdefault("acceptance", "有覆盖 required_sections 的正文")
                if not payload.get("要点"):
                    payload["要点"] = [str(w.get("title") or w.get("id")) for w in wps if isinstance(w, dict)]
        if act == "spawn":
            for ch in (payload.get("children") or []):
                if not isinstance(ch, dict):
                    continue
                for name in ("work_package", "wp_id", "package"):
                    if name in ch and "wp" not in ch:
                        ch["wp"] = ch.pop(name)
        aliases = {
            "plan": ("要点", ("plan_blocks", "blocks", "points", "计划", "要点列表")),
            "spawn": ("children", ("子节点", "children_list", "tasks", "子定义")),
            "merge": ("去向", ("direction", "decision", "next")),
            "leaf": ("doc", ("content", "正文", "document", "body")),
        }
        key, names = aliases.get(act, (None, ()))
        if key and key not in payload:
            for name in names:
                if name in payload:
                    payload[key] = payload.pop(name)
                    self.store.append_jsonl("violations.jsonl", {
                        "event": "contract_alias", "node": node.id, "act": act,
                        "from": name, "to": key})
                    break
        # merge / leaf 的必备键给安全默认（只在缺失时补，不覆盖）
        if act == "merge":
            payload.setdefault("reply", "")
            payload.setdefault("未决", [])
        elif act == "leaf":
            payload.setdefault("reply", "")
            payload.setdefault("未决", [])
        return payload

    @staticmethod
    def _parse(text: str) -> Any:
        """剥围栏 + 解析 JSON；失败返回 None（形状不合）。"""
        raw = judge_mod.strip_fence(text or "")
        try:
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return None

    def _record_round(self, node: Node, act: str, seconds: float, chars: int,
                      exit_class: str, pending: int = 0) -> None:
        try:
            self.store.append_jsonl("rounds.jsonl", {
                "node": node.id, "role": node.role, "act": act, "round": node.round,
                "seconds": round(float(seconds), 3), "chars": int(chars),
                "exit_class": exit_class, "未决数": int(pending),
                "llaat_id": node.llaat_id,
            })
        except Exception:  # noqa: BLE001
            pass

    def _heartbeat(self, tree: Tree) -> None:
        try:
            self.store.heartbeat(tree.beat, tree.to_state())
        except Exception:  # noqa: BLE001
            pass
