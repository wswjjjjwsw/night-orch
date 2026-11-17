"""orch.ledger —— 外层事件溯源账本（ledger.jsonl 唯一真相，只增）。

设计（架构文档 §2.8 / §D-3）：
  * ledger.jsonl 是【只增事件流】：每次 append 追加一行 JSON，从不改写；
  * 读时「后出现覆盖先出现」—— 派生视图由事件重放算出，可随时重算；
  * 编排器只读 ledger.jsonl => 天然支持断点重跑（§2.12）。

环节【三态读】（status）：
  * "pending"   —— 该环节还没有任何事件（未开始 / 被回退清空）；
  * "submitted" —— 该环节已提交但尚未 verified（进行中 / 被打回）；
  * "verified"  —— 该环节已收口 verified（ok）。

本模块只做账：append / read / derive / current_stage / status。
不执行、不判内容、不管排队（§2.3 编排器职责边界）。
"""
from __future__ import annotations

import json
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from design_system.contracts.timeutil import now_iso

# ---- 环节三态 ----
ST_PENDING = "pending"
ST_SUBMITTED = "submitted"
ST_VERIFIED = "verified"
STAGE_STATES = (ST_PENDING, ST_SUBMITTED, ST_VERIFIED)

# ---- 事件词汇表（只增事件流）----
EV_STAGE_SUBMIT = "stage_submit"      # 一环节开始跑（进执行器）
EV_STAGE_VERIFIED = "stage_verified"  # 收口通过（product 落定）
EV_STAGE_REWORK = "stage_rework"      # 收口闸打回（rc=1，不推进 N）
EV_STAGE_ENV = "stage_env"            # 环境类失败（退避/降级）
EV_STAGE_ABORT = "stage_abort"        # 撞墙（墙钟/步数上限）
EV_QUEUE_DEGRADED = "queue_degraded"  # LLAAT 降级（欠账上冒）
EV_REDO = "redo"                      # 冲突裁决链的定向回环（arb）
EV_RESCUE = "rescue"                  # 救火/介入（停住 + 拉 claude + timer）
EV_OVERRIDE = "override"              # 逐单覆盖（per-req，读 REQ/<req_id>.md 的应用记录）
EV_FREEZE = "freeze"                  # 全环节 verified => 冻结
EV_DELIVERY_SUBMIT = "delivery_submit"
EV_DELIVERY_VERIFIED = "delivery_verified"

# 出现这些事件后，环节回到 submitted（未 verified）
_UNVERIFY_EVENTS = frozenset(
    {EV_STAGE_REWORK, EV_STAGE_ENV, EV_STAGE_ABORT, EV_REDO})
_SUBMIT_EVENTS = frozenset({EV_STAGE_SUBMIT, EV_DELIVERY_SUBMIT})
_VERIFY_EVENTS = frozenset({EV_STAGE_VERIFIED, EV_DELIVERY_VERIFIED})


class LedgerError(RuntimeError):
    """账本读写失败（坏行 / 路径不可用）。"""


@dataclass(frozen=True)
class Event:
    """一条事件。n 为 None 表示文件级事件（如 freeze）。"""
    event: str
    n: Optional[int]
    ts: str
    data: Dict[str, Any] = field(default_factory=dict)

    def to_line(self) -> str:
        obj: Dict[str, Any] = {"event": self.event, "ts": self.ts}
        if self.n is not None:
            obj["n"] = self.n
        obj.update(self.data)
        return json.dumps(obj, ensure_ascii=False)

    @classmethod
    def from_obj(cls, obj: Any) -> "Event":
        if not isinstance(obj, dict) or "event" not in obj:
            raise LedgerError(f"坏事件行（缺 event）：{obj!r}")
        d = dict(obj)
        ev = str(d.pop("event"))
        ts = str(d.pop("ts", ""))
        n = d.pop("n", None)
        if n is not None and (isinstance(n, bool) or not isinstance(n, int)):
            raise LedgerError(f"事件 n 不是整数：{obj!r}")
        return cls(event=ev, n=n, ts=ts, data=d)


@dataclass
class Ledger:
    """ledger.jsonl 的读写门面。"""
    path: Path

    @classmethod
    def at(cls, path: Any) -> "Ledger":
        return cls(Path(path).expanduser())

    # ------------------------------------------------------------------ 写
    def append(self, event: str, n: Optional[int] = None, **data: Any) -> Event:
        """追加一条事件（只增，从不改写）。ts 一律 ISO 8601。"""
        if not isinstance(event, str) or not event.strip():
            raise LedgerError("event 必须是非空字符串")
        if n is not None and (isinstance(n, bool) or not isinstance(n, int)):
            raise LedgerError(f"n 必须是整数或 None，当前 {n!r}")
        ev = Event(event=event, n=n, ts=now_iso(), data=dict(data))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(ev.to_line() + "\n")
            fh.flush()
        return ev

    # ------------------------------------------------------------------ 读
    def read(self) -> List[Event]:
        """顺序读回全部事件（只增事件流的重放入口）。"""
        if not self.path.exists():
            return []
        out: List[Event] = []
        for ln, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                raise LedgerError(f"{self.path}:{ln} 不是合法 JSON：{exc}") from exc
            out.append(Event.from_obj(obj))
        return out

    # ------------------------------------------------------- 三态读（单环节）
    def status(self, n: int) -> str:
        """单环节三态读：pending / submitted / verified（后出现覆盖先出现）。

        若给的是 delivery 环节号，用 delivery_* 事件口径；其余用 stage_* 口径。
        """
        state = ST_PENDING
        for ev in self.read():
            if ev.n != n:
                continue
            if ev.event in _VERIFY_EVENTS:
                state = ST_VERIFIED
            elif ev.event in _SUBMIT_EVENTS or ev.event in _UNVERIFY_EVENTS:
                state = ST_SUBMITTED
        return state

    def statuses(self, domain: List[int]) -> Dict[int, str]:
        """批量三态读。"""
        return {n: self.status(n) for n in domain}

    # ------------------------------------------------------------ 派生视图
    def derive(self) -> Dict[str, Any]:
        """事件流 -> 派生视图（人读；可随时重算）。"""
        events = self.read()
        stages: Dict[int, Dict[str, Any]] = {}
        order: List[int] = []
        freezes: List[Dict[str, Any]] = []
        file_events: List[Dict[str, Any]] = []
        for ev in events:
            if ev.n is None:
                rec = {"event": ev.event, "ts": ev.ts}
                rec.update(ev.data)
                if ev.event == EV_FREEZE:
                    freezes.append(rec)
                else:
                    file_events.append(rec)
                continue
            n = ev.n
            if n not in stages:
                stages[n] = {"n": n, "status": ST_PENDING, "artifact": None,
                             "events": [], "last_ts": ev.ts, "tries": 0,
                             "last_why": ""}
                order.append(n)
            st = stages[n]
            st["events"].append(ev.event)
            st["last_ts"] = ev.ts
            if ev.event in _VERIFY_EVENTS:
                st["status"] = ST_VERIFIED
                st["artifact"] = ev.data.get("artifact")
            elif ev.event in _UNVERIFY_EVENTS:
                st["status"] = ST_SUBMITTED
                st["last_why"] = str(ev.data.get("why") or ev.data.get("notes") or "")
            elif ev.event in _SUBMIT_EVENTS:
                st["status"] = ST_SUBMITTED
                if ev.data.get("retry"):
                    st["tries"] += 1
        ordered = [stages[n] for n in sorted(order)]
        verified = [s["n"] for s in ordered if s["status"] == ST_VERIFIED]
        return {
            "path": str(self.path),
            "n_events": len(events),
            "stages": ordered,
            "verified": verified,
            "frozen": freezes[-1] if freezes else None,
            "file_events": file_events,
        }

    def write_view(self) -> Path:
        """把派生视图落到同级 ledger.json（人读副本）。"""
        view_path = self.path.with_suffix(".json")
        view_path.parent.mkdir(parents=True, exist_ok=True)
        view_path.write_text(
            json.dumps(self.derive(), ensure_ascii=False, indent=2), encoding="utf-8")
        return view_path

    # ------------------------------------------------------- 当前环节（顶层）
    def current_stage(self, domain: List[int]) -> Optional[int]:
        """并推进域里最小的「尚未 verified」环节号；全部 verified => None。

        与编排器伪码一致：N = min{ n ∈ 环节域 | status != verified }。
        """
        for n in sorted(domain):
            if self.status(n) != ST_VERIFIED:
                return n
        return None


def _selftest(path: Optional[str] = None) -> int:
    """append / 读回 round-trip 自检（开发自测用，不参与生产链）。"""
    if path:
        lp = Path(path)
    else:
        lp = Path(tempfile.mkdtemp(prefix="orch-ledger-")) / "ledger.jsonl"
    led = Ledger.at(lp)
    led.append(EV_STAGE_SUBMIT, n=-1, name="入口SOP", form="node")
    led.append(EV_STAGE_VERIFIED, n=-1, artifact="ENTRY.md")
    led.append(EV_STAGE_SUBMIT, n=0, name="问题界定", form="node")
    led.append(EV_STAGE_REWORK, n=0, why="缺现象表")
    led.append(EV_STAGE_SUBMIT, n=0, name="问题界定", form="node", retry=True)
    led.append(EV_STAGE_VERIFIED, n=0, artifact="00-问题界定.md")
    back = led.read()
    print(f"ledger    = {led.path}")
    print(f"事件条数   = {len(back)}")
    for ev in back:
        print(f"  - {ev.to_line()}")
    print(f"三态读: -1={led.status(-1)}  0={led.status(0)}  1={led.status(1)}")
    print(f"current_stage([-1,0,1,2]) = {led.current_stage([-1, 0, 1, 2])}")
    print("派生视图：")
    print(json.dumps(led.derive(), ensure_ascii=False, indent=2))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "selftest":
        return _selftest(args[1] if len(args) > 1 else None)
    print("用法：python3 -m orch.ledger selftest [ledger.jsonl]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
