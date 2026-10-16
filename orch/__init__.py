"""orch —— 十二环节外层编排包（唯一真源 = stages.yaml）。

分层铁律（架构文档 §六 共享知识）：
  * 外层不 import 内核内部模块（只经 bin/tree 子进程）；
  * 内核不 import 外层；
  * 二者共用叶子包 common/。

本包职责（薄编排器，§2.3）：
  读 YAML -> 算当前环节 N -> 按 form 分派执行器 -> 收口 -> 推进 -> 冻结/交付。
它【不做】：不拼 prompt 正文、不判内容、不管排队。
"""
from __future__ import annotations

__all__ = ["__version__"]

__version__ = "0.1.0"
