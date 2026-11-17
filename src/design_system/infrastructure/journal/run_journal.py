"""orch.journal —— 设计 run 的权威事件日志（只增、带 seq、单写者、可恢复）。

依据 docs/design-system-v1-final.md §8.1：

* 每份 journal 独立持有稳定锁文件上的 ``flock``（整个写者生命周期，不只每次 append）；
* 事件至少含递增 ``seq``、``type`` 与必要 ``payload``；时间只用于诊断，不充当序号；
* 关键提交事件在后续依赖动作发出前落盘（flush + fsync）；
* 启动按锁内恢复：只允许识别/截除**未提交的残缺末行**并记诊断；
  完整中间行损坏、seq 不连续必须停止并报告，不静默跳过；
* ``state.json`` 只是派生缓存，带 ``applied_seq``；落后则重放，冲突以 journal 为准。

本模块只做账：不执行、不判内容、不管模型。
"""

from __future__ import annotations

import fcntl
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from design_system.contracts.timeutil import now_iso

__all__ = [
    "JournalError", "JournalLockBusy", "JournalEvent", "RecoveryReport",
    "Journal", "EVENTS",
]

# 事件词汇表（名称在此冻结；§8.1 最小事件语义）
EVENTS = frozenset({
    "RunStarted",        # 输入/配置登记（payload 含 request 摘要与配置 digest）
    "StepStarted",       # 父拉起一个子/环节开始
    "StepClosed",        # 子终态已回收（含终态引用与 digest）
    "ActionPlanned",     # 外部动作前：稳定 key + 实际输入 digest + 预算预留
    "Accepted",          # 动作结果已采纳（同一 key 只采纳一次）
    "Reject",            # 形状/判据/权限拒绝（可操作原因码）
    "Unknown",           # 外部效果未知（不自动重发 effectful）
    "BudgetCharged",     # 实际消耗（calls；token 缺失须显式 unknown）
    "ArtifactSealed",    # 产物封存（不可变 blob/digest）
    "FactChanged",       # 事实版本/epoch 变更（前提变化）
    "ReviewRecorded",    # 审核裁决（绑定具体产物版本/digest）
    "RunFrozen",         # 主流程冻结（交付层开始前后均可）
    "RunClosed",         # 可消费终态 + 完整产物清单
    "JournalRecovered",  # 启动恢复诊断（截除未提交末行等）
    "Diagnostic",        # 仅诊断，不参与 reducer
})


class JournalError(RuntimeError):
    """journal 损坏 / 读写失败（必须停机报告，不静默跳过）。"""


class JournalLockBusy(RuntimeError):
    """同一 run 已有写者持锁（同一状态域只允许一个写者）。"""


@dataclass(frozen=True)
class JournalEvent:
    seq: int
    type: str
    at: str
    run_id: str
    payload: Dict[str, Any] = field(default_factory=dict)

    def to_line(self) -> str:
        return json.dumps(
            {"seq": self.seq, "type": self.type, "at": self.at,
             "run_id": self.run_id, "payload": dict(self.payload)},
            ensure_ascii=False, separators=(",", ":"))

    @classmethod
    def from_obj(cls, obj: Any) -> "JournalEvent":
        if not isinstance(obj, dict):
            raise JournalError("事件必须是 JSON 对象：%r" % (obj,))
        seq = obj.get("seq")
        if isinstance(seq, bool) or not isinstance(seq, int):
            raise JournalError("事件 seq 不是整数：%r" % (seq,))
        typ = obj.get("type")
        if not isinstance(typ, str) or not typ:
            raise JournalError("事件 type 非法：%r" % (typ,))
        payload = obj.get("payload") or {}
        if not isinstance(payload, dict):
            raise JournalError("事件 payload 必须是对象：seq=%s" % seq)
        return cls(seq=seq, type=typ, at=str(obj.get("at") or ""),
                   run_id=str(obj.get("run_id") or ""), payload=dict(payload))


@dataclass
class RecoveryReport:
    """启动恢复结果（用于诊断事件与状态展示）。"""

    checked: bool = False
    truncated_bytes: int = 0
    truncated_line: str = ""
    n_events: int = 0
    last_seq: int = 0

    def as_dict(self) -> Dict[str, Any]:
        return {"checked": self.checked, "truncated_bytes": self.truncated_bytes,
                "truncated_line": self.truncated_line,
                "n_events": self.n_events, "last_seq": self.last_seq}


class Journal:
    """一份 run 的事件日志门面。

    写者用法::

        with Journal.writer(run_dir, run_id) as j:
            j.append("RunStarted", request=...)

    读着用法::

        events = Journal.read(run_dir)
    """

    FILENAME = "journal.jsonl"
    LOCKNAME = "journal.lock"
    SNAPSHOT = "state.json"

    def __init__(self, run_dir: Any, run_id: str, *, fd: Optional[int] = None,
                 lock_fd: Optional[int] = None, events: Optional[List[JournalEvent]] = None,
                 recovery: Optional[RecoveryReport] = None) -> None:
        self.run_dir = Path(run_dir)
        self.path = self.run_dir / self.FILENAME
        self.lock_path = self.run_dir / self.LOCKNAME
        self.snapshot_path = self.run_dir / self.SNAPSHOT
        self.run_id = run_id
        self._fd = fd
        self._lock_fd = lock_fd
        self._events = list(events or [])
        self.recovery = recovery or RecoveryReport()

    # ── 写者 ─────────────────────────────────────────────────────────────
    @classmethod
    def writer(cls, run_dir: Any, run_id: str) -> "Journal":
        """打开一个写者：取生命周期锁 + 恢复 + 读回全部事件。"""
        run_dir = Path(run_dir)
        run_dir.mkdir(parents=True, exist_ok=True)
        lock_path = run_dir / cls.LOCKNAME
        lock_fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            os.close(lock_fd)
            raise JournalLockBusy(
                "同一 run 已有写者持锁：%s（拒绝并发写）" % lock_path) from exc
        j = cls(run_dir, run_id, lock_fd=lock_fd)
        report = j.recover()
        j._events = j.read()
        j.recovery = report
        fd = os.open(str(j.path), os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
        j._fd = fd
        # 若发生截除，恢复事件必须在写者持有锁后立即落盘。
        if report.truncated_bytes:
            j.append("JournalRecovered", truncated_bytes=report.truncated_bytes,
                     truncated_line=report.truncated_line[:200],
                     why="未提交的残缺末行已隔离/截除")
        return j

    def close(self) -> None:
        if self._fd is not None:
            try:
                os.fsync(self._fd)
            except OSError:
                pass
            os.close(self._fd)
            self._fd = None
        if self._lock_fd is not None:
            try:
                fcntl.flock(self._lock_fd, fcntl.LOCK_UN)
            except OSError:
                pass
            os.close(self._lock_fd)
            self._lock_fd = None

    def __enter__(self) -> "Journal":
        return self

    def __exit__(self, *exc: object) -> bool:
        self.close()
        return False

    # ── 恢复 ─────────────────────────────────────────────────────────────
    def recover(self) -> RecoveryReport:
        """锁内恢复：截除未提交的残缺末行；完整行损坏/seq 断裂则报错。"""
        report = RecoveryReport(checked=True)
        if not self.path.exists():
            return report
        data = self.path.read_bytes()
        if not data:
            return report
        if not data.endswith(b"\n"):
            cut = data.rfind(b"\n")
            tail = data[cut + 1:]
            report.truncated_bytes = len(tail)
            report.truncated_line = tail.decode("utf-8", errors="replace")[:500]
            with self.path.open("r+b") as fh:
                fh.truncate(cut + 1 if cut >= 0 else 0)
                fh.flush()
                os.fsync(fh.fileno())
            data = data[:cut + 1] if cut >= 0 else b""
        events = self._parse(data.decode("utf-8", errors="strict"), strict=True)
        report.n_events = len(events)
        report.last_seq = events[-1].seq if events else 0
        return report

    @staticmethod
    def _parse(text: str, *, strict: bool) -> List[JournalEvent]:
        out: List[JournalEvent] = []
        expected = 1
        for ln, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                raise JournalError("journal 第 %d 行不是合法 JSON：%s" % (ln, exc)) from exc
            ev = JournalEvent.from_obj(obj)
            if ev.seq != expected:
                raise JournalError(
                    "journal seq 不连续：第 %d 行 seq=%s，期望 %d" % (ln, ev.seq, expected))
            expected += 1
            out.append(ev)
        return out

    # ── 追加 ─────────────────────────────────────────────────────────────
    @property
    def last_seq(self) -> int:
        return self._events[-1].seq if self._events else 0

    def append(self, type_: str, **payload: Any) -> JournalEvent:
        """追加一条事件（只增）。关键提交点由调用方紧接着写依赖动作。"""
        if self._fd is None:
            raise JournalError("journal 未以写者打开：%s" % self.path)
        if type_ not in EVENTS:
            raise JournalError("未知事件类型：%r" % type_)
        seq = self.last_seq + 1
        ev = JournalEvent(seq=seq, type=type_, at=now_iso(),
                          run_id=self.run_id, payload=dict(payload))
        line = ev.to_line() + "\n"
        raw = line.encode("utf-8")
        written = 0
        while written < len(raw):
            n = os.write(self._fd, raw[written:])
            if n <= 0:
                raise JournalError("journal 写入失败：%s" % self.path)
            written += n
        os.fsync(self._fd)
        self._events.append(ev)
        return ev

    # ── 读 ───────────────────────────────────────────────────────────────
    def read(self, *, until_seq: Optional[int] = None) -> List[JournalEvent]:
        """读回全部完整事件；未提交的残缺末行（无换行）忽略。"""
        if not self.path.exists():
            return []
        data = self.path.read_bytes()
        text = data.decode("utf-8", errors="strict")
        if text and not text.endswith("\n"):
            text = text[:text.rfind("\n") + 1]
        events = self._parse(text, strict=False)
        if until_seq is not None:
            events = [e for e in events if e.seq <= until_seq]
        return events

    # ── 快照（派生缓存）──────────────────────────────────────────────────
    def write_snapshot(self, view: Dict[str, Any]) -> Path:
        """原子写派生快照，``applied_seq`` 必须等于当前 last_seq。"""
        self.run_dir.mkdir(parents=True, exist_ok=True)
        obj = dict(view)
        obj["applied_seq"] = self.last_seq
        tmp = self.snapshot_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str) + "\n",
                       encoding="utf-8")
        with tmp.open("rb") as fh:
            os.fsync(fh.fileno())
        os.replace(str(tmp), str(self.snapshot_path))
        self._fsync_dir()
        return self.snapshot_path

    def load_snapshot(self) -> Optional[Dict[str, Any]]:
        if not self.snapshot_path.exists():
            return None
        try:
            obj = json.loads(self.snapshot_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return obj if isinstance(obj, dict) else None

    def snapshot_is_current(self) -> bool:
        snap = self.load_snapshot()
        return bool(snap and int(snap.get("applied_seq") or -1) == self.last_seq)

    def _fsync_dir(self) -> None:
        try:
            dfd = os.open(str(self.run_dir), os.O_RDONLY)
        except OSError:
            return
        try:
            os.fsync(dfd)
        except OSError:
            pass
        finally:
            os.close(dfd)


def read_events(run_dir: Any) -> List[JournalEvent]:
    """只读打开（无锁）：供 status/诊断使用。"""
    j = Journal(run_dir, "")
    return j.read()


def fold_state(events: Iterable[JournalEvent]) -> Dict[str, Any]:
    """确定性 reducer：事件 -> 公开状态视图（不依赖模型重新推断）。

    只处理会影响未来动作/公开状态的事实：阶段状态、采纳动作、产物、
    预算消耗、终态。诊断事件不参与。
    """
    stages: Dict[str, Dict[str, Any]] = {}
    accepted: Dict[str, Dict[str, Any]] = {}
    artifacts: Dict[str, Dict[str, Any]] = {}
    budget = {"exploration": {"used": 0, "reserved": 0},
              "convergence": {"used": 0, "reserved": 0}}
    close: Optional[Dict[str, Any]] = None
    frozen = False
    started = False
    cause = ""
    open_items: List[Dict[str, Any]] = []

    for ev in events:
        p = ev.payload or {}
        t = ev.type
        if t == "RunStarted":
            started = True
        elif t == "StepStarted":
            key = str(p.get("step") or p.get("node") or p.get("n") or "")
            stages.setdefault(key, {"status": "running", "tries": 0, "artifact": None})
            stages[key]["status"] = "running"
        elif t == "StepClosed":
            key = str(p.get("step") or p.get("node") or p.get("n") or "")
            stages.setdefault(key, {"status": "closed", "tries": 0, "artifact": None})
            stages[key]["status"] = "closed"
            stages[key]["artifact"] = p.get("artifact")
        elif t == "ActionPlanned":
            key = str(p.get("key") or "")
            if key:
                accepted.setdefault(key, {"planned": True, "accepted": False})
                kind = str(p.get("budget_kind") or "exploration")
                budget.setdefault(kind, {"used": 0, "reserved": 0})
                budget[kind]["reserved"] += int(p.get("reserved_calls") or 1)
        elif t == "Accepted":
            key = str(p.get("key") or "")
            if key:
                accepted.setdefault(key, {"planned": True})
                accepted[key]["accepted"] = True
                accepted[key]["digest"] = p.get("digest")
                accepted[key]["ref"] = p.get("ref")
            # 预留释放；实际消耗只由 BudgetCharged 记账（避免双重计数）。
            kind = str(p.get("budget_kind") or "exploration")
            budget.setdefault(kind, {"used": 0, "reserved": 0})
            budget[kind]["reserved"] = max(
                0, budget[kind]["reserved"] - int(p.get("reserved_calls") or 1))
        elif t == "Reject":
            why = str(p.get("why") or p.get("code") or "")
            if why:
                cause = why
        elif t == "Unknown":
            cause = str(p.get("why") or "外部效果未知")
            open_items.append({"claim_or_question": cause, "blocking": True,
                               "reason": "effect_unknown", "state": "open"})
        elif t == "BudgetCharged":
            kind = str(p.get("kind") or "exploration")
            budget.setdefault(kind, {"used": 0, "reserved": 0})
            budget[kind]["used"] += int(p.get("calls") or 0)
        elif t == "ArtifactSealed":
            aid = str(p.get("id") or "")
            if aid:
                artifacts[aid] = {"id": aid, "digest": p.get("digest"),
                                  "ref": p.get("ref"),
                                  "version": int(p.get("version") or 1),
                                  "bytes": int(p.get("bytes") or 0)}
        elif t == "RunFrozen":
            frozen = True
        elif t == "RunClosed":
            close = dict(p)
            frozen = True
    return {
        "started": started,
        "stages": stages,
        "accepted": accepted,
        "artifacts": artifacts,
        "budget": budget,
        "frozen": frozen,
        "close": close,
        "cause": cause,
        "open_items": open_items,
    }
