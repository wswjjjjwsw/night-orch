"""common.pi_log —— pi 侧日志（每拍：耗时 / 产出字符 / 工具调用 / 失败数）。

依据（架构文档 §2.13 / §S9）：
  * 每拍落一行 pi-log.jsonl：seconds / out_chars / tool_calls / fails；
  * 用途：事后定位；
  * ★ 40min~1h 的单拍 = 「该切分」信号（记入日志与审计观察项，不改内核设计）。

外层 node 拍与内核 act 拍同规则，各落自己 run 目录下的 pi-log.jsonl。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from design_system.contracts.timeutil import now_iso

# 「该切分」信号阈值（秒）：40 分钟起
SPLIT_HINT_SECONDS = 40 * 60


class PiLog:
    """pi-log.jsonl 的只增写入器。"""

    def __init__(self, path: Any, split_hint_seconds: float = SPLIT_HINT_SECONDS):
        self.path = Path(path).expanduser()
        self.split_hint_seconds = float(split_hint_seconds)

    def record(self, beat: Any, seconds: float, out_chars: int,
               tool_calls: int, fails: int, **extra: Any) -> Dict[str, Any]:
        """追加一拍。四字段固定：seconds / out_chars / tool_calls / fails。

        超过阈值（默认 40min）会置 should_split=True —— 那是「该切分」的信号。
        """
        rec: Dict[str, Any] = {
            "event": "pi_beat",
            "beat": str(beat),
            "ts": now_iso(),
            "seconds": round(float(seconds), 3),
            "out_chars": int(out_chars),
            "tool_calls": int(tool_calls),
            "fails": int(fails),
            "should_split": float(seconds) >= self.split_hint_seconds,
        }
        rec.update(extra)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
        return rec

    def read(self) -> List[Dict[str, Any]]:
        if not self.path.exists():
            return []
        out: List[Dict[str, Any]] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            out.append(json.loads(line))
        return out

    def summary(self) -> Dict[str, Any]:
        beats = self.read()
        secs = [float(b.get("seconds") or 0.0) for b in beats]
        return {
            "path": str(self.path),
            "beats": len(beats),
            "total_seconds": round(sum(secs), 3),
            "max_seconds": round(max(secs), 3) if secs else 0.0,
            "split_hint_count": sum(1 for b in beats if b.get("should_split")),
            "total_out_chars": sum(int(b.get("out_chars") or 0) for b in beats),
            "total_tool_calls": sum(int(b.get("tool_calls") or 0) for b in beats),
            "total_fails": sum(int(b.get("fails") or 0) for b in beats),
        }
