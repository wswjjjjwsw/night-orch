"""kernel.store —— 树真源读写：``state.json`` + 各类只增 ``*.jsonl`` + ``doc/`` + ``out/``。

照 76 §九 / 架构文档 §2.8 的内层落盘结构实现：

```
<run_dir>/
├── state.json          树真源快照（nodes: {id: {20 字段}}），每轮刷新（原子写）
├── rounds.jsonl        调用流水（只增）
├── violations.jsonl    越权/截断/记账（只增）
├── audit.jsonl         审计点账（只增）
├── pi-log.jsonl        ★ 每拍四字段：seconds / out_chars / tool_calls / fails（只增）
├── rescue.jsonl        树级救火账（只增）
├── heartbeat/round-<n>.json   每轮一笔，可回放
├── doc/<node_id>.md    每个节点正文（驱动器落盘）
└── out/                produces / pending 等交付物
```

**只增事件流**：jsonl 一律只追加、从不改写（读时"后出现覆盖先出现"）；
``state.json`` 是可重算的可变快照。时间一律走 ``common.clock``（ISO 8601）。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Union


from design_system.contracts import timeutil as clock

__all__ = ["StoreError", "Store", "JSONL_NAMES"]

# 内核的「只增」事件流（名字固定）
JSONL_NAMES = ("rounds.jsonl", "violations.jsonl", "audit.jsonl", "pi-log.jsonl",
               "rescue.jsonl", "plan-audit.jsonl", "facts.jsonl", "exposures.jsonl")


class StoreError(Exception):
    """store 读写错误（路径非法 / IO 失败）。"""


class Store:
    """树的落盘门面（叶子级 IO，不含任何业务判断）。"""

    def __init__(self, run_dir: Union[str, Path]) -> None:
        self.run_dir = Path(run_dir)

    # ── 目录 ─────────────────────────────────────────────────────────────
    @property
    def state_path(self) -> Path:
        return self.run_dir / "state.json"

    @property
    def doc_dir(self) -> Path:
        return self.run_dir / "doc"

    @property
    def out_dir(self) -> Path:
        return self.run_dir / "out"

    @property
    def heartbeat_dir(self) -> Path:
        return self.run_dir / "heartbeat"

    def ensure_dirs(self) -> None:
        """建齐所有子目录（幂等）。"""
        for d in (self.run_dir, self.doc_dir, self.out_dir, self.heartbeat_dir):
            d.mkdir(parents=True, exist_ok=True)

    # ── state.json（树真源，原子写）─────────────────────────────────────
    def load_state(self) -> Dict[str, Any]:
        """读 state.json；不存在返回空骨架。"""
        if not self.state_path.exists():
            return {"nodes": {}, "round": 0, "run_id": ""}
        try:
            obj = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise StoreError("state.json 不可读/坏：%s" % exc) from exc
        if not isinstance(obj, dict):
            raise StoreError("state.json 根必须是映射")
        obj.setdefault("nodes", {})
        obj.setdefault("round", 0)
        return obj

    def save_state(self, state: Dict[str, Any]) -> None:
        """原子写 state.json（先写临时文件再 replace，防半截文件）。"""
        if not isinstance(state, dict):
            raise StoreError("save_state: 需要映射")
        self.ensure_dirs()
        tmp = self.state_path.with_suffix(".json.tmp")
        data = json.dumps(state, ensure_ascii=False, indent=2, default=str)
        tmp.write_text(data + "\n", encoding="utf-8")
        os.replace(str(tmp), str(self.state_path))

    # ── jsonl（只增）────────────────────────────────────────────────────
    def append_jsonl(self, name: str, rec: Dict[str, Any]) -> None:
        """向 ``<name>`` 追加一条记录（自动打 ISO 时间戳）。"""
        if name not in JSONL_NAMES:
            raise StoreError("未知 jsonl：%r（应为 %s 之一）" % (name, list(JSONL_NAMES)))
        if not isinstance(rec, dict):
            raise StoreError("append_jsonl: rec 必须是映射")
        self.ensure_dirs()
        row = {"at": clock.now_iso()}
        row.update(rec)
        with (self.run_dir / name).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")

    def read_jsonl(self, name: str) -> List[Dict[str, Any]]:
        """读某 jsonl 的全部记录（坏行跳过）。"""
        p = self.run_dir / name
        if not p.exists():
            return []
        out: List[Dict[str, Any]] = []
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                out.append(obj)
        return out

    # ── doc/ ─────────────────────────────────────────────────────────────
    def doc_path(self, node_id: str) -> Path:
        """节点正文路径 ``doc/<node_id>.md``。"""
        safe = str(node_id).replace("/", "_")
        return self.doc_dir / ("%s.md" % safe)

    def write_doc(self, node_id: str, text: str) -> Path:
        """驱动器落盘：把模型回吐的正文写到 ``doc/<node_id>.md``（D-B 通道）。"""
        self.ensure_dirs()
        p = self.doc_path(node_id)
        p.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
        return p

    def read_doc(self, node_id: str) -> str:
        """读回节点正文；不存在返回空串。"""
        p = self.doc_path(node_id)
        if not p.exists():
            return ""
        return p.read_text(encoding="utf-8", errors="replace")

    # ── out/ ─────────────────────────────────────────────────────────────
    def write_out(self, rel_name: str, text: str) -> Path:
        """写交付物到 ``out/<rel_name>``（如 ``out/迭代计划.md``）。"""
        self.ensure_dirs()
        p = self.out_dir / rel_name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
        return p

    def read_out(self, rel_name: str) -> str:
        """读交付物；不存在返回空串。"""
        p = self.out_dir / rel_name
        if not p.exists():
            return ""
        return p.read_text(encoding="utf-8", errors="replace")

    # ── heartbeat/ ───────────────────────────────────────────────────────
    def heartbeat(self, round_n: int, snapshot: Dict[str, Any]) -> Path:
        """每轮刷新一笔心跳（可回放任意时刻的树状态）。"""
        self.ensure_dirs()
        p = self.heartbeat_dir / ("round-%d.json" % int(round_n))
        rec = {"round": int(round_n), "at": clock.now_iso(), "snapshot": snapshot}
        p.write_text(json.dumps(rec, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
        return p

    def read_heartbeat(self, round_n: int) -> Optional[Dict[str, Any]]:
        """读某轮心跳；不存在返回 None。"""
        p = self.heartbeat_dir / ("round-%d.json" % int(round_n))
        if not p.exists():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
