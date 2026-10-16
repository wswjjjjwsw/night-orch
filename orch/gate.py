"""orch.gate —— 收口闸（§2.3 / 类图 Gate.check）。

收口闸三种返回码（★ 与 stages.yaml 的 spec.gate 对应）：
  0  收口（产物在、且基本形状合规）
  1  打回（判据不过：产物在但内容不合；或 JSON 的形状不合/verdict 不为「通过」）
  2  材料错（产物缺失、目录不可读 —— 没材料可判）

本模块只做**形状 / 存在**级机械判据。语义对不对由下游
（leo-profile 终审 / 人工）判，不在这里判 —— 这是「代码判形状、另主体判语义」的分工。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable, Dict, Any

RC_CLOSE = 0      # 收口
RC_REWORK = 1     # 打回（判据不过）
RC_MATERIAL = 2   # 材料错


class GateError(RuntimeError):
    """收口闸名不认识（声明错，属用法材料错，应显式暴露而非静默）。"""


def _rc_nonempty(path: Path) -> int:
    """产物存在且非空 ⇒ 0；缺 ⇒ 2；空 ⇒ 1。"""
    if not path.exists():
        return RC_MATERIAL
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return RC_MATERIAL
    return RC_CLOSE if text.strip() else RC_REWORK


def _rc_json_verdict(path: Path) -> int:
    """JSON 产物：存在 + 可解析 + 含 verdict 且 verdict == 通过 ⇒ 0。

    缺 ⇒ 2；不可解析 / 缺 verdict 键 ⇒ 1（形状不合）；verdict 非通过 ⇒ 1（判据不过）。
    """
    if not path.exists():
        return RC_MATERIAL
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return RC_REWORK
    if not isinstance(obj, dict) or "verdict" not in obj:
        return RC_REWORK
    return RC_CLOSE if str(obj["verdict"]) == "通过" else RC_REWORK


# ---- 闸注册表：闸名（stages.yaml spec.gate）→ 机械判据 ----
GATES: Dict[str, Callable[[Path], int]] = {
    "entry-check": _rc_nonempty,       # -1 入口 SOP 收口
    "stage-close": _rc_nonempty,       # 通用环节收口
    "deliver-gate": _rc_nonempty,      # ⑨ 压缩交付（FINAL.md）
    "review-gate": _rc_json_verdict,   # ⑧ 通篇审核（review-08.json verdict）
    "fidelity-gate": _rc_json_verdict,  # ⑩ 忠实性审核（fidelity-10.json verdict）
}

_RC_NAME = {RC_CLOSE: "收口", RC_REWORK: "打回", RC_MATERIAL: "材料错"}


class Gate:
    """收口闸门面（类图：Gate.check）。"""

    @staticmethod
    def check(name: str, artifact: Any) -> int:
        fn = GATES.get(name)
        if fn is None:
            raise GateError(f"认不出的收口闸 {name!r}；已注册：{sorted(GATES)}")
        return fn(Path(artifact))

    @staticmethod
    def rc_name(rc: int) -> str:
        return _RC_NAME.get(rc, f"未知({rc})")

    @staticmethod
    def registered() -> Dict[str, str]:
        return {k: getattr(v, "__name__", "lambda") for k, v in GATES.items()}
