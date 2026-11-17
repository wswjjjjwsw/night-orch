"""orchestration.stages.gate —— 收口闸（L4 规则，文件访问走 L0 FileOpsPort）。

三种返回码：
  0 收口 / 1 打回 / 2 材料错。
本模块只做形状/存在级机械判据；文件读取通过注入的 ``files``。
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Dict, Optional

RC_CLOSE = 0
RC_REWORK = 1
RC_MATERIAL = 2


class GateError(RuntimeError):
    """收口闸名不认识。"""


def _read(files: Any, path: Any) -> Optional[str]:
    if files is None or not files.exists(path):
        return None
    try:
        return files.read_text(path)
    except OSError:
        return None


def _rc_nonempty(files: Any, path: Any) -> int:
    text = _read(files, path)
    if text is None:
        return RC_MATERIAL
    return RC_CLOSE if text.strip() else RC_REWORK


def _rc_filled(files: Any, path: Any) -> int:
    text = _read(files, path)
    if text is None:
        return RC_MATERIAL
    body = text.strip()
    if not body:
        return RC_REWORK
    if len(body) < 120 and not re.search(r"(?m)^#{1,6}\s+\S", body):
        return RC_REWORK
    if "ORCH-SEED" in body and len(body) < 800:
        return RC_REWORK
    return RC_CLOSE


def _rc_deliver(files: Any, path: Any, *, strict: bool = False) -> int:
    text = _read(files, path)
    if text is None:
        return RC_MATERIAL
    body = text.strip()
    if not strict:
        return RC_CLOSE if body else RC_REWORK
    if not body or len(body) < 1200:
        return RC_REWORK
    if "ORCH-SEED" in body and len(body) < 2000:
        return RC_REWORK
    heads = ("设计理念", "流程图", "施工清单", "你说过的都去哪了", "替你拍过的板")
    if sum(1 for h in heads if h in body) < 3:
        return RC_REWORK
    return RC_CLOSE


def _rc_json_verdict(files: Any, path: Any) -> int:
    text = _read(files, path)
    if text is None:
        return RC_MATERIAL
    try:
        obj = json.loads(text)
    except Exception:  # noqa: BLE001
        return RC_REWORK
    if not isinstance(obj, dict) or "verdict" not in obj:
        return RC_REWORK
    return RC_CLOSE if str(obj["verdict"]) == "通过" else RC_REWORK


_RC_NAME = {RC_CLOSE: "收口", RC_REWORK: "打回", RC_MATERIAL: "材料错"}


class Gate:
    """收口闸门面：规则在 L4，文件访问通过 ``files`` 端口。"""

    strict_deliver = False

    @staticmethod
    def check(name: str, artifact: Any, files: Any = None) -> int:
        if files is None:
            from design_system.infrastructure.storage.files import LocalFiles
            files = LocalFiles()
        if name == "entry-check" or name == "stage-close":
            return _rc_nonempty(files, artifact)
        if name == "stage-filled":
            return _rc_filled(files, artifact)
        if name == "deliver-gate":
            return _rc_deliver(files, artifact, strict=Gate.strict_deliver)
        if name in ("review-gate", "fidelity-gate"):
            return _rc_json_verdict(files, artifact)
        raise GateError("认不出的收口闸 %r；已注册：%s"
                        % (name, sorted(["entry-check", "stage-close", "stage-filled",
                                         "deliver-gate", "review-gate", "fidelity-gate"])))

    @staticmethod
    def rc_name(rc: int) -> str:
        return _RC_NAME.get(rc, "未知(%s)" % rc)

    @staticmethod
    def registered() -> Dict[str, str]:
        return {"entry-check": "nonempty", "stage-close": "nonempty",
                "stage-filled": "filled", "deliver-gate": "deliver",
                "review-gate": "json_verdict", "fidelity-gate": "json_verdict"}
