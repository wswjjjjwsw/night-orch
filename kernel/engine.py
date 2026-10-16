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
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from common.clock import monotonic
from kernel import contract as contract_mod
from kernel import gates as gates_mod
from kernel import judge as judge_mod
from kernel import nodes as nodes_mod
from kernel import prompts as prompts_mod
from kernel.acts import Acts, Tree
from kernel.audit import Audit
from kernel.config import Config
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
        self.land = Land(self.store)
        self.report = Report(self.store)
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
        self.store.save_state(tree.to_state())
        return tree

    def load(self) -> Tree:
        """从 ``state.json`` 载入树。"""
        st = self.store.load_state()
        self.tree = Tree.from_state(st)
        if not self.tree.nodes:
            raise EngineError("state.json 里没有节点，无法 resume")
        return self.tree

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
            if not self._run_act(tree, node, "spawn"):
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
            if not self._run_act(tree, node, "spawn"):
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
            res = self._attempt(tree, node, act)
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

    def _attempt(self, tree: Tree, node: Node, act: str) -> Dict[str, Any]:
        """一次模型调用 + parse + 契约 + 机械判据 + 落树（不推进状态）。"""
        role = self.config.get(node.role)
        eff = self.config.effective(node.role, act) if role.may_spawn \
            else self.config.effective(node.role)
        ctx_budget = int(eff.get("ctx_budget") or 0)

        role_prompt = self._read_role_prompt(node)
        context = self._context(tree, node, act)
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
        cr = contract_mod.check(act, payload, may_spawn=role.may_spawn)
        if not cr.ok:
            self._record_round(node, act, seconds, len(result.text), EXIT_SHAPE)
            return {"ok": False, "kind": EXIT_SHAPE,
                    "why": "；".join(cr.violations)[:300]}

        # ③ 内容：机械判据
        if not result.judge_ok and result.exit_class == EXIT_JUDGE:
            self._record_round(node, act, seconds, len(result.text), EXIT_JUDGE)
            return {"ok": False, "kind": EXIT_JUDGE, "why": result.judge_why}

        # ④ 落树
        try:
            self._land_act(tree, node, act, payload)
        except Exception as exc:  # noqa: BLE001 — 落树失败按形状不合
            self._record_round(node, act, seconds, len(result.text), EXIT_SHAPE)
            return {"ok": False, "kind": EXIT_SHAPE, "why": str(exc)[:300]}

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
            if self.verbose:
                print("      spawn 落树：created=%s dropped=%d clamped=%d"
                      % (outcome.created, outcome.dropped, outcome.clamped))
        elif act == "merge":
            self.acts.merge(node, payload)
        else:
            self.acts.leaf(node, payload)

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
        node.result = dict(node.result or {})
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
        """按 act 造该轮的 context（上游 / 已想好的要点 / 本批子回话）。"""
        lines: List[str] = []
        if act == "plan":
            lines.append("# 上游输入\n" + (node.context or "（无）"))
            lines.append("# 你要做的\n读上游全量 ⇒ 出「这一层要哪几块 + 每块一句话」。")
        elif act == "spawn":
            plan_res = node.result or {}
            points = plan_res.get("要点") if isinstance(plan_res, dict) else None
            lines.append("# 已想好的要点\n" + json.dumps(points or [], ensure_ascii=False))
            lines.append("# 你要做的\n照要点写成 1~%d 个完整子定义。"
                         % self.config.get(node.role).knobs.get("max_children_per_round", 3))
        elif act == "merge":
            children = tree.children(node.id)
            batch = self._current_batch(children)
            batch_nodes = (nodes_mod.batch_children(children, node.id, batch)
                           if batch is not None else [])
            lines.append("# 本批子回话（reply / 未决 / 机械结论）")
            for ch in batch_nodes:
                lines.append("- %s[role=%s, state=%s, judge_ok=%s]\n   reply: %s\n   未决: %s"
                             % (ch.id, ch.role, ch.state, ch.judge_ok,
                                ch.reply or "（无）",
                                json.dumps(ch.未决 or [], ensure_ascii=False)))
            if node.round + 1 >= self.config.get(node.role).max_rounds:
                lines.append("# ★ 已到轮数上限，驱动器要求你【收束】。")
            lines.append("# 你要做的\n读本批每个子 ⇒ 三选一（再派 / 切分 / 收束）。")
        else:  # leaf
            lines.append("# 落点（context）\n" + (node.context or "（无）"))
            lines.append("# 授权区间（auth）\n" + (node.auth or "（无）"))
            lines.append("# 你要做的\n按上述产出 reply / 未决（may_write 时可带 doc）。")
        return "\n\n".join(lines)

    def _judge_for(self, node: Node, act: str) -> Dict[str, Any]:
        """机械判据（喂 LLAAT）：按 act 定基础形状键；叶子用父给的 judge。"""
        if act == "plan":
            return {"json_keys": ["要点"]}
        if act == "spawn":
            return {"json_keys": ["children"]}
        if act == "merge":
            return {"json_keys": ["去向", "reply", "未决"]}
        return dict(node.judge or {})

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
