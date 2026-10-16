"""kernel.judge —— 机械判据 + exit_class 五值。

照 76 §3.1 / §3.3 / 架构文档 §六实现：

* **judge 三键**：``json_keys``（卡形状）/ ``chars_min`` / ``chars_max``（卡产出量级）。
  judge 只管**机械**可判的东西，语义留给父/审计/leo-profile。
* **exit_class 五值**：``完成 / 判据不过 / 形状不合 / 超时 / 环境``。

判定口径：

* 要求 JSON 但解析不出 / 不是对象 / 缺 ``json_keys`` ⇒ **形状不合**；
* ``chars_min``/``chars_max`` 不满足 ⇒ **判据不过**；
* 全过 ⇒ **完成**。

（本模块只做机械判定，不调模型、不读盘。）
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

__all__ = [
    "JudgeError",
    "EXIT_DONE",
    "EXIT_JUDGE",
    "EXIT_SHAPE",
    "EXIT_TIMEOUT",
    "EXIT_ENV",
    "EXIT_CLASSES",
    "JUDGE_KEYS",
    "JudgeResult",
    "judge",
    "mechanical",
    "exit_class_from_status",
    "strip_fence",
]

# ── exit_class 五值（架构文档 §六，逐字）────────────────────────────────
EXIT_DONE = "完成"
EXIT_JUDGE = "判据不过"
EXIT_SHAPE = "形状不合"
EXIT_TIMEOUT = "超时"
EXIT_ENV = "环境"
EXIT_CLASSES: Tuple[str, ...] = (EXIT_DONE, EXIT_JUDGE, EXIT_SHAPE, EXIT_TIMEOUT, EXIT_ENV)

# ── judge 三键（76 §3.1 的 judge 是 dict：json_keys / chars_min / chars_max）──
JUDGE_KEYS: Tuple[str, ...] = ("json_keys", "chars_min", "chars_max")

# executor 状态 → exit_class（外层 T02 的状态词表）
_STATUS_TO_EXIT = {
    "ok": EXIT_DONE,
    "rework": EXIT_JUDGE,
    "env": EXIT_ENV,
    "timeout": EXIT_TIMEOUT,
    "abort": EXIT_SHAPE,
}


class JudgeError(Exception):
    """judge 规格非法（含未知键）。"""


@dataclass
class JudgeResult:
    """机械判据结论。"""

    ok: bool
    exit_class: str
    why: str = ""


def strip_fence(text: str) -> str:
    """剥掉包裹整块正文的 ``` 围栏（含语言标签行）。

    模型常把 JSON 包在 ```json ... ``` 里；机械判据前先剥壳，避免误判形状不合。
    关键：**丢掉开栏那一行**（它常带语言标签）。
    """
    body = text.strip("\n")
    lines = body.split("\n")
    if not lines:
        return body
    if lines[0].strip().startswith("```"):
        inner = lines[1:]  # ★ 丢掉开栏行
        for i in range(len(inner) - 1, -1, -1):
            if inner[i].strip().startswith("```"):
                inner = inner[:i]
                break
        return "\n".join(inner).strip("\n")
    return body


def judge(text: str, spec: Optional[Dict[str, Any]] = None) -> JudgeResult:
    """按 ``spec`` 对 ``text`` 做机械判定。

    Args:
        text: 模型回吐的文本（可能是 JSON 或纯文）。
        spec: judge dict，只允许 :data:`JUDGE_KEYS` 三键（缺省 = 不做判断，直接完成）。

    Returns:
        :class:`JudgeResult`。

    Raises:
        JudgeError: spec 含未知键，或键值类型非法。
    """
    spec = spec or {}
    if not isinstance(spec, dict):
        raise JudgeError("judge spec 必须是对象（dict）")

    # judge 只有三键；自创键直接拒（喂 LLAAT 时未知键会被 400 拒，这里提前拦）
    unknown = [k for k in spec if k not in JUDGE_KEYS]
    if unknown:
        raise JudgeError("judge 含未知键：%s（只允许 %s）" % (unknown, list(JUDGE_KEYS)))

    text = text if isinstance(text, str) else ""

    # ① json_keys：卡形状
    json_keys = spec.get("json_keys")
    if json_keys is not None:
        if not isinstance(json_keys, list) or not all(isinstance(k, str) for k in json_keys):
            raise JudgeError("json_keys 必须是字符串数组")
        raw = strip_fence(text)
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError as exc:
            return JudgeResult(False, EXIT_SHAPE, "输出不是合法 JSON：%s" % exc)
        if not isinstance(obj, dict):
            return JudgeResult(False, EXIT_SHAPE, "输出 JSON 不是对象（dict）")
        missing = [k for k in json_keys if k not in obj]
        if missing:
            return JudgeResult(False, EXIT_SHAPE, "输出缺 json_keys：%s" % missing)

    # ② chars_min / chars_max：卡产出量级
    n = len(text)
    chars_min = spec.get("chars_min")
    if chars_min is not None:
        if not isinstance(chars_min, int) or isinstance(chars_min, bool):
            raise JudgeError("chars_min 必须是整数")
        if n < chars_min:
            return JudgeResult(False, EXIT_JUDGE, "产出 %d 字 < chars_min %d" % (n, chars_min))

    chars_max = spec.get("chars_max")
    if chars_max is not None:
        if not isinstance(chars_max, int) or isinstance(chars_max, bool):
            raise JudgeError("chars_max 必须是整数")
        if n > chars_max:
            return JudgeResult(False, EXIT_JUDGE, "产出 %d 字 > chars_max %d" % (n, chars_max))

    return JudgeResult(True, EXIT_DONE, "机械判据通过")


def mechanical(text: str, spec: Optional[Dict[str, Any]] = None) -> str:
    """便捷式：只回 exit_class（供引擎记录）。"""
    return judge(text, spec).exit_class


def exit_class_from_status(status: str) -> str:
    """executor 状态 → exit_class（未知状态归『环境』）。"""
    return _STATUS_TO_EXIT.get(str(status), EXIT_ENV)
