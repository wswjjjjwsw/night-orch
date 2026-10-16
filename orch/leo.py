"""orch.leo —— ★ leo-profile 终审（外部判者）—— §2.14 / S6。

角色（§2.14）：

1. 交付层 ⑧⑩ 的**判者**（:meth:`Leo.final_review`）；
2. 凡涉及 prompt 的修改视同代码修改，leo-profile 必须介入（:meth:`Leo.review_prompt_change`）。

本模块负责**调用 / 收口 / 记账**（§2.14）：拼注入内容 → 交 runner 跑 → 收口 verdict → 落
``staging/<req>/leo.jsonl``。

★ 安全与边界：

* 默认 runner = :class:`DryLeoRunner`：只记录「该调 leo-profile 了」，**不起任何进程**；
  离线电池 / 单测一律用**桩 runner** 验证「确实被调起 + 注入内容正确」；
* **生产装配**（``orch.orchestrator`` 的 ``_ensure_helpers``）**默认注入** :class:`LlaatLeoRunner`
  （经 LLAAT，不直连 pi）—— 这是「生产默认真接」的落点；
* **真 profile 的搬运 / 真起 pi 走 deepseek 属运维**（由 team-lead 安排），本模块只把
  调用点与注入内容做对、可被打桩；
* 真路径 :class:`LlaatLeoRunner` **经 LLAAT 提交**（不直连 pi）。

★ D3 修正（QA 抓到的缺陷）：
  ① runner 已**可注入**；``orchestrator`` 装配 §2.14 时**默认注入** :class:`LlaatLeoRunner`
     （经 LLAAT）——生产不再恒为 dry；
  ② ``review_prompt_change`` 已**接到真实调用点**：:meth:`Leo.guard_prompt_changes` 比对
     「prompts/** 与装配输入」相对基线的 sha / 正文，凡有改动 ⇒ 真调 ``review_prompt_change``
     并落 ``leo.jsonl``（由 ``orchestrator.run`` 在起主链前调起）。

类图（§2.15）：``Leo.final_review(stage) -> Verdict`` / ``Leo.review_prompt_change(diff) -> Verdict``。
"""

from __future__ import annotations

import difflib
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol, runtime_checkable

from common.clock import now_iso

__all__ = ["LeoVerdict", "LeoRunner", "DryLeoRunner", "LlaatLeoRunner", "Leo",
           "collect_prompt_inputs", "PROMPT_MANIFEST_NAME",
           "DELIVER_REVIEW_STAGES", "INJECT_HEAD"]

# prompt 改动基线文件名（相对 staging/<req>/）；由 guard_prompt_changes 读写
PROMPT_MANIFEST_NAME = ".prompt-manifest.json"

# leo-profile 是交付层 ⑧⑩ 的判者（§2.14）
DELIVER_REVIEW_STAGES = (8, 10)

# 注入给 leo-profile 的角色头（不看「我写的时候就是这么想的」；只看工程事实）
INJECT_HEAD = (
    "你是 leo-profile：本条流水线的【外部终审判者】（独立于生产链）。\n"
    "你只依据【已落盘的原文与真命令输出】做判断，不看『我写的时候就是这么想的』。\n"
    "只回答：这份产物 / 这份 prompt 改动，是否合规、是否需修。\n"
)


@dataclass
class LeoVerdict:
    """leo-profile 的一次终审结论。"""
    verdict: str                       # "通过" | "需修改"
    kind: str                          # "final_review" | "prompt_change"
    stage: Optional[int] = None
    must_fix: List[Dict[str, Any]] = field(default_factory=list)
    raw: str = ""
    dry: bool = False

    def as_dict(self) -> Dict[str, Any]:
        return {"verdict": self.verdict, "kind": self.kind, "stage": self.stage,
                "must_fix": list(self.must_fix), "dry": self.dry,
                "raw_chars": len(self.raw)}


@runtime_checkable
class LeoRunner(Protocol):
    """把一段注入 prompt 交给 leo-profile，取回其回吐文本。"""
    def run(self, prompt: str, *, kind: str,
            stage: Optional[int] = None) -> str: ...


class DryLeoRunner:
    """安全默认：不真起 leo-profile，直接回「通过（dry-run）」。"""

    def __init__(self, verdict: str = "通过") -> None:
        self.verdict = verdict
        self.calls: List[Dict[str, Any]] = []

    def run(self, prompt: str, *, kind: str, stage: Optional[int] = None) -> str:
        self.calls.append({"kind": kind, "stage": stage, "prompt": prompt})
        return json.dumps({"verdict": self.verdict, "dry_run": True, "must_fix": []},
                          ensure_ascii=False)

    def describe(self) -> Dict[str, Any]:
        """人读：本 runner 是否真起外部 agent（供自证生产默认非 dry）。"""
        return {"runner": "dry", "dry": True, "verdict": self.verdict}


class LlaatLeoRunner:
    """真路径（经 LLAAT 提交，不直连 pi）：leo-profile 以外部 agent 身份跑。"""

    def __init__(self, client: Any, *, src: str = "orch/leo",
                 agent: str = "leo-profile") -> None:
        self.client = client
        self.src = src
        self.agent = agent

    def run(self, prompt: str, *, kind: str, stage: Optional[int] = None) -> str:
        tid = self.client.submit_agent(prompt, workdir=".", agent=self.agent,
                                       tags={"src": self.src, "kind": kind, "stage": stage})
        task = self.client.wait(tid)
        return str(task.get("text") or "")

    def describe(self) -> Dict[str, Any]:
        """人读：本 runner 走 LLAAT（真提交、非 dry）。"""
        return {"runner": "llaat", "dry": False, "src": self.src,
                "agent": self.agent, "client": type(self.client).__name__}


class Leo:
    """leo-profile 终审门面（调用 / 收口 / 记账）。"""

    def __init__(self, staging_dir: Any = None, runner: Any = None, *,
                 log_name: str = "leo.jsonl") -> None:
        self.staging_dir = None if staging_dir is None else Path(staging_dir)
        self.log_name = log_name
        self.runner = runner if runner is not None else DryLeoRunner()

    def describe(self) -> Dict[str, Any]:
        """人读：本终审门面装配了什么 runner（供自证「生产默认 llaat、非 dry」）。"""
        d: Dict[str, Any] = {
            "module": type(self).__name__,
            "staging_dir": None if self.staging_dir is None else str(self.staging_dir)}
        try:
            d["runner"] = self.runner.describe()
        except Exception:  # noqa: BLE001
            d["runner"] = {"runner": type(self.runner).__name__, "dry": None}
        return d

    # ── ① 交付层 ⑧⑩ 的判者 ─────────────────────────────────────────────
    def final_review(self, stage: Any, *, artifact_path: Any = None,
                     artifact_text: str = "") -> LeoVerdict:
        line = self._build_inject(stage, artifact_path, artifact_text)
        raw = self.runner.run(line, kind="final_review", stage=_stage_of(stage))
        v = self._collect(raw, kind="final_review", stage=_stage_of(stage))
        self._log(v, extra={"inject_chars": len(line)})
        return v

    # ── ② prompt 改动审核者 ─────────────────────────────────────────────
    def review_prompt_change(self, diff: str, *, paths: Any = None) -> LeoVerdict:
        head = (INJECT_HEAD
                + "\n【任务】审核这次 **prompt 改动**（prompt 改动视同代码改动）：\n")
        body = "【改动 diff】\n" + str(diff) + "\n"
        if paths:
            body += "\n【涉及文件】" + ", ".join(map(str, paths)) + "\n"
        body += ('\n【回吐格式】{"verdict": "通过"|"需修改", '
                 '"must_fix": [{"id","title","where","stage"}]}')
        line = head + body
        raw = self.runner.run(line, kind="prompt_change", stage=None)
        v = self._collect(raw, kind="prompt_change", stage=None)
        self._log(v, extra={"inject_chars": len(line)})
        return v

    # ── ②′ prompt 改动的「真实调用点」──────────────────────────────────
    def guard_prompt_changes(self, inputs: Any, *,
                             manifest_path: Any = None,
                             root: Any = None) -> Optional[LeoVerdict]:
        """★ D3：把「prompts/** 与装配输入被改动」这条路径**真的接到** leo-profile。

        做法：拿本次 :class:`~orch.decl.Decl` 会用到的全部 prompt / 装配输入文件
        （L1 骨架、L3 知识层、L2/L4 模板）算 sha + 存正文，与本 req 上一轮留的
        **基线**（``staging/<req>/.prompt-manifest.json``）比对：

          * 无既有基线（首轮）⇒ 只记基线，不审（没有「改动」可言）；
          * 有改动（改动 / 新增 / 删除）⇒ 真调 :meth:`review_prompt_change` 并记账；
          * 无改动 ⇒ 返回 ``None``。

        Args:
            inputs: 待审的输入文件路径序列（绝对路径；由
                :func:`collect_prompt_inputs` 从 Decl 生成）。
            manifest_path: 基线文件路径；缺省 ``staging_dir/.prompt-manifest.json``。
            root: 仅用于记账标注（可选）。

        Returns:
            有改动 ⇒ :class:`LeoVerdict`（``kind="prompt_change"``）；无改动 ⇒ ``None``。
        """
        paths = [Path(p) for p in (inputs or [])]
        if manifest_path is not None:
            mp: Optional[Path] = Path(manifest_path)
        elif self.staging_dir is not None:
            mp = self.staging_dir / PROMPT_MANIFEST_NAME
        else:
            mp = None

        prev: Dict[str, Dict[str, str]] = {}
        if mp is not None and mp.exists():
            try:
                prev = dict(json.loads(mp.read_text(encoding="utf-8")).get("files") or {})
            except (OSError, json.JSONDecodeError):
                prev = {}
        first_time = not prev

        cur: Dict[str, Dict[str, str]] = {}
        changed: List[str] = []
        for p in paths:
            try:
                text = p.read_text(encoding="utf-8")
            except OSError:
                text = ""
            key = str(p)
            h = _sha(text)
            cur[key] = {"sha": h, "text": text}
            if first_time:
                continue
            old = prev.get(key)
            if old is None:
                changed.append(key)                      # 新增输入 ⇒ 也是改动
            elif old.get("sha") != h:
                changed.append(key)                      # 修改
        for key in prev:                                 # 删除的输入 ⇒ 也是改动
            if key not in cur:
                changed.append(key)

        # 先把新基线落盘，再决定审不审（基线更新与是否审无关）
        if mp is not None:
            try:
                mp.parent.mkdir(parents=True, exist_ok=True)
                mp.write_text(json.dumps({"files": cur, "root": str(root) if root else None},
                                         ensure_ascii=False, indent=2), encoding="utf-8")
            except OSError:
                pass

        if not changed:
            return None
        diff = _prompt_diff(changed, prev, cur)
        v = self.review_prompt_change(diff, paths=changed)   # ← 真调 leo-profile（记账在其内）
        self._log(v, extra={"event": "prompt_change_detected", "inject_chars": len(diff),
                            "changed": changed})
        return v

    # ── 注入内容拼装（可被打桩逐字验证）────────────────────────────────
    def _build_inject(self, stage: Any, artifact_path: Any,
                      artifact_text: str) -> str:
        n = _stage_of(stage)
        parts = [INJECT_HEAD + f"\n【任务】对交付层环节 n={n} 的产物做**终审**。\n"]
        if artifact_path is not None:
            parts.append(f"【产物路径】{artifact_path}")
        if not artifact_text and artifact_path is not None:
            try:
                artifact_text = Path(artifact_path).read_text(encoding="utf-8")
            except OSError:
                artifact_text = ""
        if artifact_text:
            parts.append("【产物正文】\n" + artifact_text)
        parts.append('【回吐格式】{"verdict": "通过"|"需修改", '
                     '"must_fix": [{"id","title","where","stage"}]}')
        return "\n".join(parts)

    # ── 收口 ─────────────────────────────────────────────────────────────
    @staticmethod
    def _collect(raw: str, *, kind: str, stage: Optional[int]) -> LeoVerdict:
        obj = _parse_json(raw)
        if isinstance(obj, dict) and "verdict" in obj:
            return LeoVerdict(verdict=str(obj.get("verdict")), kind=kind,
                              stage=stage, must_fix=list(obj.get("must_fix") or []),
                              raw=str(raw), dry=bool(obj.get("dry_run")))
        # 回吐不是 JSON ⇒ 形状不合，按「需修改」收口（不静默当通过）
        return LeoVerdict(verdict="需修改", kind=kind, stage=stage,
                          must_fix=[{"id": "L-shape", "title": "leo-profile 回吐非 JSON",
                                     "where": kind, "stage": stage}],
                          raw=str(raw), dry=False)

    # ── 记账 ─────────────────────────────────────────────────────────────
    def _log(self, v: LeoVerdict, *, extra: Optional[Dict[str, Any]] = None) -> None:
        if self.staging_dir is None:
            return
        try:
            self.staging_dir.mkdir(parents=True, exist_ok=True)
            row: Dict[str, Any] = {"event": "leo", "at": now_iso(),
                                   "runner": type(self.runner).__name__}
            row.update(v.as_dict())
            if extra:
                row.update(extra)
            with (self.staging_dir / self.log_name).open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
                fh.flush()
        except Exception:  # noqa: BLE001
            pass

    def read_log(self) -> List[Dict[str, Any]]:
        """读回 leo 账（自证用）。"""
        if self.staging_dir is None:
            return []
        p = self.staging_dir / self.log_name
        if not p.exists():
            return []
        out: List[Dict[str, Any]] = []
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out


def _stage_of(stage: Any) -> Optional[int]:
    if stage is None:
        return None
    n = getattr(stage, "n", stage)
    try:
        return int(n)
    except (TypeError, ValueError):
        return None


def _parse_json(raw: str) -> Any:
    """从（可能带围栏 / 前后噪声的）回吐里抠出 JSON 对象；抠不出返回 None。"""
    t = (raw or "").strip()
    if "```" in t:                        # 容错围栏
        parts = t.split("```")
        if len(parts) >= 3:
            block = parts[-2]
            if "\n" in block:
                block = block.split("\n", 1)[1]
            t = block.strip()
    candidates = [t]
    if "{" in t and "}" in t:
        candidates.append(t[t.find("{"): t.rfind("}") + 1])
    for cand in candidates:
        if not cand:
            continue
        try:
            return json.loads(cand)
        except json.JSONDecodeError:
            continue
    return None


def collect_prompt_inputs(decl: Any, root: Any) -> List[Path]:
    """★ D3：本条 decl 会用到的全部 prompt / 装配输入文件（绝对路径、升序、去重）。

    覆盖「prompts/** 与提示装配输入」：
      * 每个环节的 L1 骨架（``spec.prompt``）；
      * L3 知识层（``spec.l3`` → ``prompts/knowledge/*``）；
      * 全局 L2 / L4 模板（``prompts/l2-artifacts.md``、``prompts/l4-task.md``）。
    """
    base = Path(root)
    rels = set()
    for s in getattr(decl, "stages", []) or []:
        if getattr(s, "prompt", ""):
            rels.add(str(s.prompt))
        for k in (getattr(s, "l3", None) or []):
            rels.add(f"prompts/knowledge/{k}")
    rels.add("prompts/l2-artifacts.md")
    rels.add("prompts/l4-task.md")
    return [base / rel for rel in sorted(rels)]


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _prompt_diff(changed: List[str], prev: Dict[str, Dict[str, str]],
                 cur: Dict[str, Dict[str, str]]) -> str:
    """把「改动的 prompt 输入」拼成可交 leo-profile 审的统一 diff 文本。"""
    out: List[str] = []
    for key in sorted(changed):
        old = (prev.get(key) or {}).get("text", "")
        new = (cur.get(key) or {}).get("text", "")
        if key not in prev:
            out.append(f"=== 新增 prompt 输入：{key} ===")
        elif key not in cur:
            out.append(f"=== 删除 prompt 输入：{key} ===")
        else:
            out.append(f"=== 修改 prompt 输入：{key} ===")
        out.extend(difflib.unified_diff(old.splitlines(), new.splitlines(),
                                        fromfile=key + "（旧）", tofile=key + "（新）",
                                        lineterm=""))
    return "\n".join(out) or "（无文本差异）"
