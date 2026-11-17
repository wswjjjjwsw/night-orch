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
import os
import re
from pathlib import Path
from typing import Callable, Dict, Any

RC_CLOSE = 0      # 收口
RC_REWORK = 1     # 打回（判据不过）
RC_MATERIAL = 2   # 材料错


class GateError(RuntimeError):
    """收口闸名不认识（声明错，属用法材料错，应显式暴露而非静默）。"""


def _rc_nonempty(path: Path) -> int:
    """产物存在且非空 ⇒ 0；缺 ⇒ 2；空 ⇒ 1（通用形状闸，保持原语义）。"""
    if not path.exists():
        return RC_MATERIAL
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return RC_MATERIAL
    return RC_CLOSE if text.strip() else RC_REWORK


def _rc_filled(path: Path) -> int:
    """带骨架的 Markdown 产物：存在 + 非空 + 不再是 ORCH-SEED 骨架 ⇒ 0。

    ★ 2026-10-18：编排器提交前会预置 `<!-- ORCH-SEED -->` 模板。预置的目的有两个：
      ① 模型的自检命令一开始就能看到文件存在，不会把「还没写」误读成「结论是空」；
      ② 骨架本身**不能收口** —— 还带标记且总长 < 800 字 ⇒ 判「没干完」。
    长稿里保留这行标记也放行（只看长度，避免误伤真产物）。
    """
    if not path.exists():
        return RC_MATERIAL
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return RC_MATERIAL
    body = text.strip()
    if not body:
        return RC_REWORK
    # 短可以，但至少要像一份文档（有 Markdown 标题）；一句「好的」不算交活。
    # 离线电池里的桩产物本身就是短文本 + 标题，这条不会误伤。
    if len(body) < 120 and not re.search(r"(?m)^#{1,6}\s+\S", body):
        return RC_REWORK
    if "ORCH-SEED" in body and len(body) < 800:
        return RC_REWORK
    return RC_CLOSE


def _rc_deliver(path: Path) -> int:
    """⑨ 交付闸（生产）：五段骨架至少出现 3 个 + 正文 >= 1200 字 + 不是骨架。

    ★ 2026-10-18 19:25 现场：stage 9 只交了 466 字的「流程图」一张图，
      旧闸只查非空 ⇒ 空洞 FINAL 直接放行，⑩ 没 claims 可核也判通过。
      这里把「五段交付」变成机械判据；离线电池不设 ORCH_STRICT_DELIVER，保持旧语义。
    """
    if not path.exists():
        return RC_MATERIAL
    try:
        body = path.read_text(encoding="utf-8").strip()
    except OSError:
        return RC_MATERIAL
    if not body or len(body) < 1200:
        return RC_REWORK
    if "ORCH-SEED" in body and len(body) < 2000:
        return RC_REWORK
    heads = ("设计理念", "流程图", "施工清单", "你说过的都去哪了", "替你拍过的板")
    if sum(1 for h in heads if h in body) < 3:
        return RC_REWORK
    return RC_CLOSE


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
    "stage-close": _rc_nonempty,       # 通用环节收口（原语义：存在且非空）
    "stage-filled": _rc_filled,        # 带骨架的 Markdown 环节（骨架必须被填掉）
    "deliver-gate": (_rc_deliver if os.environ.get("ORCH_STRICT_DELIVER") == "1"
                     else _rc_nonempty),   # ⑨ 压缩交付（生产严格版 / 离线兼容版）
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
