"""tests.stub_llaat —— 桩 LLAAT（★ 不联网、不 submit 真 LLAAT、不起任何进程）。

接口形状与 common.llaat.LlaatClient 一致：submit_agent / submit_text / wait / get / health。
用它把「装配 → 经 LLAAT → 筛 → 判 → 落账」整趟在离线跑通，且**绝不碰真 LLAAT**
（真 LLAAT 现在 queued=183，团队规矩：别去添堵）。
"""
from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Optional


def default_body(tags: Dict[str, Any]) -> str:
    """按产物名造一段「非空」正文；JSON 产物给合法 JSON（含 verdict=通过）。

    ★ D3：leo-profile 的调用（tags 带 ``kind=final_review|prompt_change``）也回合法 JSON
    verdict，保证「生产默认注入 LlaatLeoRunner」的离线电池照样能收口（不误判「形状不合」）。
    """
    if str(tags.get("kind") or "") in ("final_review", "prompt_change"):
        return json.dumps({"verdict": "通过", "must_fix": []}, ensure_ascii=False)
    art = str(tags.get("artifact") or "artifact.md")
    if art.endswith(".json"):
        return '```json\n{"verdict": "通过", "must_fix": [], "ledger": []}\n```'
    return (f"```markdown\n# {art}\n\n（桩 LLAAT 正文）这是 {art} 的正文占位，非空以便过收口闸。\n"
            f"stage={tags.get('stage')} name={tags.get('name')}\n```")


class StubLlaat:
    """桩客户端。只记录调用、返回预置结果；不联网、不起进程。"""

    def __init__(self, responder: Optional[Callable[[Dict[str, Any]], str]] = None,
                 fail_stages: Any = ()):
        self.responder = responder or (lambda tags: default_body(tags))
        self.fail_stages = set(fail_stages or ())
        self.calls: List[Dict[str, Any]] = []
        self.tasks: Dict[str, Dict[str, Any]] = {}
        self._n = 0

    # ---- 与真客户端同形的接口 ----
    def submit_agent(self, prompt: str, workdir: str, **kw: Any) -> str:
        return self._submit(prompt, kw, kind="agent", workdir=workdir)

    def submit_text(self, prompt: str, judge: Dict[str, Any], **kw: Any) -> str:
        return self._submit(prompt, kw, kind="text")

    def wait(self, task_id: str, **kw: Any) -> Dict[str, Any]:
        return self.tasks[task_id]

    def get(self, task_id: str) -> Optional[Dict[str, Any]]:
        return self.tasks.get(task_id)

    def health(self) -> Dict[str, Any]:
        return {"ok": True, "window_open": False, "running": 0, "model_ok": True,
                "judge_kinds": [], "total_max": 1, "served_model": "stub"}

    # ---- 内部 ----
    def _submit(self, prompt: str, kw: Dict[str, Any], kind: str,
                workdir: str = "") -> str:
        self._n += 1
        tid = f"stub-{self._n:03d}"
        tags = dict(kw.get("tags") or {})
        self.calls.append({"task_id": tid, "kind": kind, "prompt": prompt,
                           "tags": tags, "workdir": workdir})
        if tags.get("stage") in self.fail_stages:
            self.tasks[tid] = {"task_id": tid, "state": "failed", "text": "",
                               "judge_ok": False, "error": "桩：故意失败"}
        else:
            self.tasks[tid] = {"task_id": tid, "state": "done",
                               "text": self.responder(tags), "judge_ok": True,
                               "tool_calls": 0, "error": ""}
        return tid
