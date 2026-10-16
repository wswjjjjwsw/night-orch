"""kernel.session —— pi 会话：``--session-id`` 规则、``pi-agent/`` 铺设、历史读数。

照 76 §4.6（多轮的实现载体 = pi ``--session-id``）实现：

* **一个节点一个 session id，跨轮不变**（该节点从 r1 到收束共用同一 id），
  由 ``pi`` 自己把历史原文落到磁盘 jsonl；进程死了 / 跨轮 / 重启都能接着判。
* **绝不落** ``~/.pi/agent``（那是 pi 自身的生产目录）—— 每 run 在
  ``<run_dir>/pi-agent/`` 里铺隔离配置（``models.json`` + ``settings.json``）。
* 两条硬约束（76 §4.6，实测得出）：
  ① 历史必须外置 + 保真（不靠模型记忆）；
  ② 外置历史要区分「我说过什么」与「实际发生了什么」（保留原文，不用摘要账本）。
  本模块只负责**读写存放位置**与**id 规则**，不制造摘要。

（本模块只做路径与 id 规则 + 幂等铺设，不调模型、不起进程。）
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional, Union

__all__ = [
    "SessionError",
    "SESSION_SEP",
    "session_id",
    "MODELS_JSON",
    "SETTINGS_JSON",
    "Session",
]

# id 分隔符（run_id 与 node_id 之间），保证「一个节点一个稳定 id」
SESSION_SEP = "::"

# pi 配置面文件名（§2.7）
MODELS_JSON = "models.json"
SETTINGS_JSON = "settings.json"

# 唯一的模型（bonsai；无备选，S5）
DEFAULT_MODEL = "bonsai2-27b-mlx-2bit"
DEFAULT_BASE_URL = "http://127.0.0.1:8091/v1"
DEFAULT_PROVIDER = "bonsai"


class SessionError(RuntimeError):
    """会话铺设 / 读取失败。"""


def session_id(run_id: str, node_id: str) -> str:
    """``--session-id`` 规则：``<run_id>::<node_id>``（跨轮不变）。"""
    rid = str(run_id or "").strip()
    nid = str(node_id or "").strip()
    if not rid or not nid:
        raise SessionError("session_id 需要非空的 run_id 与 node_id")
    return f"{rid}{SESSION_SEP}{nid}"


class Session:
    """一个 run 的 pi 会话配置面（``<run_dir>/pi-agent/``）。"""

    def __init__(self, run_dir: Union[str, Path]) -> None:
        self.run_dir = Path(run_dir)
        self.agent_dir = self.run_dir / "pi-agent"

    # ── 配置面铺设（幂等；绝不碰 ~/.pi/agent）──────────────────────────
    def models_json(self, *, provider: str = DEFAULT_PROVIDER,
                    base_url: str = DEFAULT_BASE_URL,
                    model: str = DEFAULT_MODEL) -> Dict[str, Any]:
        """构造 models.json 内容（provider=bonsai；thinkingFormat=qwen-chat-template）。

        ``compat.thinkingFormat`` 是让 ``--thinking`` 真生效的那一行（76 §7.2 R4）。
        """
        return {
            "providers": {
                provider: {
                    "baseUrl": base_url,
                    "models": [
                        {
                            "id": model,
                            "name": model,
                            "compat": {"thinkingFormat": "qwen-chat-template"},
                        }
                    ],
                }
            }
        }

    def settings_json(self) -> Dict[str, Any]:
        """settings.json：关掉 pi 自己的历史压缩（保住保真历史，76 §4.6）。"""
        return {"compaction": {"enabled": False}}

    def setup_agent_dir(self, **kw: Any) -> Path:
        """幂等铺设 ``<run_dir>/pi-agent/``（models.json + settings.json）。

        ★ 只写本 run 的隔离目录，**绝不落** ``~/.pi/agent``。
        """
        self.agent_dir.mkdir(parents=True, exist_ok=True)
        (self.agent_dir / MODELS_JSON).write_text(
            json.dumps(self.models_json(**kw), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
        (self.agent_dir / SETTINGS_JSON).write_text(
            json.dumps(self.settings_json(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
        return self.agent_dir

    # ── 历史读数（外置保真历史；离线时为尽力而为）───────────────────────
    def history_hint(self, rid: str, node_id: str) -> Dict[str, Any]:
        """返回该节点的会话标识（供 LLAAT 传 ``--session-id``）。"""
        sid = session_id(rid, node_id)
        return {"session_id": sid, "agent_dir": str(self.agent_dir)}

    def read_history(self, sid: str) -> str:
        """尽力读回某会话的历史原文（pi 未落盘时返回空串）。

        pi 把会话落在自身 sessions 目录；本模块不猜死路径，只在
        ``<run_dir>/pi-agent/sessions/`` 里找（离线桩可自行落此目录）。
        """
        base = self.agent_dir / "sessions"
        if not base.exists():
            return ""
        safe = str(sid).replace("/", "_")
        for cand in (base / f"{safe}.jsonl", base / f"{safe}.json"):
            if cand.exists():
                try:
                    return cand.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    return ""
        return ""

    def write_history(self, sid: str, text: str) -> Path:
        """把一段历史原文落到 ``<run_dir>/pi-agent/sessions/<sid>.jsonl``。

        仅用于**离线桩**模拟 pi 的外置历史；真 run 由 pi 自己写。
        """
        base = self.agent_dir / "sessions"
        base.mkdir(parents=True, exist_ok=True)
        safe = str(sid).replace("/", "_")
        p = base / f"{safe}.jsonl"
        with p.open("a", encoding="utf-8") as fh:
            fh.write(text if text.endswith("\n") else text + "\n")
        return p
