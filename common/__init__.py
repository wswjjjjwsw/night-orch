"""common —— 共享叶子包：LLAAT 客户端 / pi 日志 / 时钟。

被外层 orch/ 与内层 kernel/ 共同使用；本包是【叶子】：
不 import 外层、也不 import 内核任何模块（分层铁律，架构文档 §六）。
"""
from __future__ import annotations

__all__ = ["__version__"]

__version__ = "0.1.0"
