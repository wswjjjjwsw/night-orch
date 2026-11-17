"""orchestration.stages.events —— 阶段账本事件词汇（L4 纯常量）。"""

from __future__ import annotations

EV_STAGE_SUBMIT = "stage_submit"
EV_STAGE_VERIFIED = "stage_verified"
EV_STAGE_REWORK = "stage_rework"
EV_STAGE_ENV = "stage_env"
EV_STAGE_ABORT = "stage_abort"
EV_QUEUE_DEGRADED = "queue_degraded"
EV_REDO = "redo"
EV_RESCUE = "rescue"
EV_OVERRIDE = "override"
EV_FREEZE = "freeze"
EV_DELIVERY_SUBMIT = "delivery_submit"
EV_DELIVERY_VERIFIED = "delivery_verified"
