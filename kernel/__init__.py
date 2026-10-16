"""kernel —— 逻辑树内核（= 76《逻辑树推敲系统·总体设计（role 制）》的 Python 落地）。

★ 本包是「内层」，**设计一个字不改**：role 制 11 旋钮 / 节点 20 字段与状态机 /
四契约（merge、spawn、plan、leaf）/ act=plan|spawn|merge 多轮 / 审计 / 预算，
一律照 76 号搬；本包只负责「用 Python 把它实现出来」。

分层铁律（架构文档 §六）：

* 内核**不** import 外层 ``orch.*``；
* 外层**不** import 内核内部（只经 ``kernel/bin/tree`` 子进程）；
* 二者共用叶子包 ``common/``（clock / pi_log / llaat / claude）。

模块划分：

* :mod:`kernel.config`  —— role.yaml 加载/校验 + ``effective(role, act)`` + ``apply_overrides``
* :mod:`kernel.nodes`   —— 节点 20 字段表 + 状态机 + 批次口径（纯数据）
* :mod:`kernel.store`   —— 树真源 state.json 读写 + 各类 jsonl 追加
* :mod:`kernel.contract`—— 四种输出契约形状 + 越权判定
* :mod:`kernel.gates`   —— 五道硬闸 + violations 记账
* :mod:`kernel.judge`   —— 机械判据（json_keys/chars_min/chars_max）+ exit_class 五值
* :mod:`kernel.prompts` —— 组装 role_prompt + context + 契约段（ctx_budget 只在此用）

T04 加入的 IO / 模型 / 落盘模块：

* :mod:`kernel.llm`     —— ★ 唯一经 LLAAT 取执行权的地方（**不起 pi 进程**；不直连 pi）
* :mod:`kernel.session` —— pi ``--session-id`` 规则 + ``<run>/pi-agent/`` 铺设（绝不落 ~/.pi/agent）
* :mod:`kernel.acts`    —— 四种 act 的落树处理器 + 树容器 ``Tree``
* :mod:`kernel.engine`  —— 调度主循环（多轮 episode + 心跳 + resume）
* :mod:`kernel.audit`   —— 审计枝（代码挂）+ 全量终审 + D10 结构快照
* :mod:`kernel.land`    —— 正文落盘 ``doc/<id>.md``（D-B 通道）
* :mod:`kernel.report`  —— 交付物：未决清单 / 单价表 / verdict
* :mod:`kernel.recover` —— 启动 reconcile（只做一次）
* :mod:`kernel.rescue`  —— ★ 树级救火（常开）：停住 → 拉 claude（强制 timer + 注入 prompt）
* :mod:`kernel.cli`     —— 树入口（被 ``kernel/bin/tree`` 调起）
"""

from __future__ import annotations

__all__ = ["__version__"]

__version__ = "0.2.0"
