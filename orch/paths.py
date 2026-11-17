"""orch.paths —— 工作区（staging）根目录的**唯一**解析口径。

★ 为什么单独一个模块（owner 2026-10-18 的判断，来源是实测）：

  pi 会**叠加**载入 cwd 向上找到的**所有**指令文件，不是就近取一个。
  实测：在 `staging/<req>/` 放一个 60 字的 AGENTS.md，`project_context` 从
  7,499 字涨到 **7,667 字** —— 上层的 `orch/AGENTS.md` 与近处这个**两份都在**。

  而 `orch/AGENTS.md`（7.3KB）整份都是「在这个仓库里写代码」的地图与纪律：
  目录树地图、分层铁律、唯一真源、退出码表、常用命令……对跑在工作区里的
  **节点 agent**（它的活是取证/写产物，不是改仓库）全是噪音，
  其中「只在 `~/night/orch/` 里动手」那条甚至**有害** —— 它可能真去改仓库代码。

  ⇒ 靠「放个近处的 AGENTS.md 顶掉」行不通（叠加）；
    真正的隔离只有一条：**把工作区放到仓库外**，pi 自然不再向上命中它。

  口径：
    * 缺省 `<root>/staging`（**向后兼容**：单测与既有调用方零改动）；
    * 设 ``ORCH_STAGING_ROOT`` 则改用它（生产走这条，指向仓库外）。
"""
from __future__ import annotations

import os
from pathlib import Path

ENV_KEY = "ORCH_STAGING_ROOT"


def staging_root(root: Any = None) -> Path:  # noqa: ANN001 - Any 兼容 Path/str
    """工作区根目录：``ORCH_STAGING_ROOT`` 优先，缺省 ``<root>/staging``。"""
    override = (os.environ.get(ENV_KEY) or "").strip()
    if override:
        return Path(override).expanduser()
    if root is None:
        raise ValueError("staging_root() 需要 root（除非设置了 %s）" % ENV_KEY)
    return Path(root) / "staging"


def staging_dir(root: Any, req_id: str) -> Path:  # noqa: ANN001
    """本条需求的工作区：``<staging_root>/<req_id>``。"""
    return staging_root(root) / req_id


def resolve_run_dir(root: Any, rel: str, req_id: str, n: int) -> Path:  # noqa: ANN001
    """把 ``stages.yaml`` 的 ``run_dir`` 模板解析成绝对路径。

    模板里的 ``staging/`` 前缀是「相对仓库根」的老写法；这里把它当成
    **工作区根**的同义词，这样 ``ORCH_STAGING_ROOT`` 一改，tree 的运行目录
    会跟着走，不会留在仓库里。
    """
    txt = rel.format(req_id=req_id, n=n)
    for prefix in ("staging/", "./staging/"):
        if txt.startswith(prefix):
            txt = txt[len(prefix):]
            break
    p = Path(txt)
    return p if p.is_absolute() else (staging_root(root) / txt)