"""orch.leo —— ★ leo-profile 终审（外部判者）—— §2.14 / S6。

角色（§2.14）：

1. 交付层 ⑧⑩ 的**判者**（:meth:`Leo.final_review`）；
2. 凡涉及 prompt 的修改视同代码修改，leo-profile 必须介入（:meth:`Leo.review_prompt_change`）。

本模块负责**调用 / 收口 / 记账**（§2.14）：拼注入内容 → 交 runner 跑 → 收口 verdict → 落
``staging/<req>/leo.jsonl``。

★ 安全与边界：

* 默认 runner = :class:`DryLeoRunner`：只记录「该调 leo-profile 了」，**不起任何进程**；
  离线电池 / 单测一律用**桩 runner** 验证「确实被调起 + 注入内容正确」；
* **真 profile 的搬运 / 真起 pi 走 deepseek 属运维**（由 team-lead 安排），本模块只把
  调用点与注入内容做对、可被打桩；
* 真路径 :class:`LlaatLeoRunner` **经 LLAAT 提交**（不直连 pi）。

类图（§2.15）：``Leo.final_review(stage) -> Verdict`` / ``Leo.review_prompt_change(diff) -> Verdict``。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol, runtime_checkable

from common.clock import now_iso

__all__ = ["LeoVerdict", "LeoRunner", "DryLeoRunner", "LlaatLeoRunner", "Leo",
           "DELIVER_REVIEW_STAGES", "INJECT_HEAD"]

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


class Leo:
    """leo-profile 终审门面（调用 / 收口 / 记账）。"""

    def __init__(self, staging_dir: Any = None, runner: Any = None, *,
                 log_name: str = "leo.jsonl") -> None:
        self.staging_dir = None if staging_dir is None else Path(staging_dir)
        self.log_name = log_name
        self.runner = runner if runner is not None else DryLeoRunner()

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
