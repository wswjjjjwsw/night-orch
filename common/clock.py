"""common.clock —— 时钟与时间格式（唯一口径：ISO 8601）。

共享知识（架构文档 §六）：「时间一律 ISO 8601」。
本模块是唯一允许获取"当前时间"的地方，避免各处各行其是。
"""
from __future__ import annotations

import time
from datetime import datetime
from typing import List

# 本地时区（带偏移）的 ISO 8601，如 2026-10-16T23:30:00+0800
ISO_FMT = "%Y-%m-%dT%H:%M:%S%z"
_ACCEPT: List[str] = (ISO_FMT, "%Y-%m-%dT%H:%M:%S.%f%z",
                      "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d")


def now_dt() -> datetime:
    """当前时刻（本地时区，带偏移）。"""
    return datetime.now().astimezone()


def now_iso() -> str:
    """当前时刻的 ISO 8601（含本地时区偏移）。"""
    return now_dt().strftime(ISO_FMT)


def iso_from_epoch(ts: float) -> str:
    """epoch 秒 -> ISO 8601（本地时区）。"""
    return datetime.fromtimestamp(float(ts)).astimezone().strftime(ISO_FMT)


def epoch_from_iso(s: str) -> float:
    """ISO 8601 -> epoch 秒。"""
    return parse_iso(s).timestamp()


def parse_iso(s: str) -> datetime:
    """解析 ISO 8601（容忍 Z 后缀；容忍无偏移=按本地时区）。"""
    t = str(s).strip()
    if t.endswith("Z"):
        t = t[:-1] + "+0000"
    for fmt in _ACCEPT:
        try:
            return datetime.strptime(t, fmt).astimezone()
        except ValueError:
            continue
    return datetime.fromisoformat(t).astimezone()


def monotonic() -> float:
    """单调钟（量耗时；不受系统时间调整影响）。"""
    return time.monotonic()


class Timer:
    """with 块里量耗时（秒）。

    用法：
        with Timer() as t:
            ...
        print(t.seconds)
    """
    def __init__(self) -> None:
        self.start: float = 0.0
        self.end: float = 0.0
        self.seconds: float = 0.0

    def __enter__(self) -> "Timer":
        self.start = monotonic()
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.end = monotonic()
        self.seconds = self.end - self.start
        return False  # 不吞异常
