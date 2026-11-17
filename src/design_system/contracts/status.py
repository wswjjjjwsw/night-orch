"""contracts.status —— 跨层共享的状态/退出分类常量（L0）。

exit_class 五值（§2.9，外层与内核同口径）；不依赖任何其他层。
"""

from __future__ import annotations

EXIT_DONE = "完成"
EXIT_JUDGE = "判据不过"
EXIT_SHAPE = "形状不合"
EXIT_TIMEOUT = "超时"
EXIT_ENV = "环境"

EXIT_CLASSES = (EXIT_DONE, EXIT_JUDGE, EXIT_SHAPE, EXIT_TIMEOUT, EXIT_ENV)

# StageResult.status（§2.3）
ST_OK = "ok"
ST_REWORK = "rework"
ST_ENV = "env"
ST_ABORT = "abort"

# 交付层的审核环节（leo-profile 判点）
DELIVER_REVIEW_STAGES = (8, 10)

# 阶段三态（L1 账本与 L4 编排共享）
ST_PENDING = "pending"
ST_SUBMITTED = "submitted"
ST_VERIFIED = "verified"
STAGE_STATES = (ST_PENDING, ST_SUBMITTED, ST_VERIFIED)
