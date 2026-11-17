#!/bin/sh
# nightly-stages.sh —— 夜间点火壳（★ 零逻辑：仅补 PATH + exec）。
#
# Leo 硬规则（架构文档 §六）：shell 只允许零逻辑启动器。本文件【没有】任何条件判断 /
# 循环 / 函数 / 字符串处理 / 错误处理 / 退出码逻辑；业务逻辑一律在 orch/ 的 Python 里。
#
# 用法（由 launchd / cron / 手工调起）：
#     nightly-stages.sh <req_id>
# 迁移根目录时同步改下面一处硬路径。
#
# ★ 登记（2026-10-17）：互斥「加锁」**不在本 shell**——
#   macOS（macmini）不自带 util-linux 的 flock 命令；「加锁」属代码功能，
#   按规则归 Python：orch/cli.py 用 stdlib fcntl.flock（macOS 原生、无需外部命令）对
#   <root>/.nightly.lock 取 LOCK_EX|LOCK_NB。本 shell 因此更纯：只补 PATH + exec。

#
# ★ ORCH_STAGING_ROOT（2026-10-18，owner 定的「把 pi 的工作区和仓库隔离」）：
#   工作区放在**仓库外**的 ~/night/orch-workspace/。原因：pi 会**叠加**载入 cwd 向上
#   找到的所有指令文件（实测：在 staging 里放一个 60 字的 AGENTS.md，project_context
#   从 7499 字涨到 7667，两份都在）。而本仓的 AGENTS.md 是给「写仓库代码的人」的地图
#   与纪律，对跑在工作区里的节点 agent 纯属噪音，其中「只在 ~/night/orch/ 里动手」
#   那条甚至有害（它可能真去改仓库）。隔离实测：project_context 7499 → 2751 字。
#   口径见 orch/paths.py；这里是启动期把环境变量带上（仍属「仅补 PATH/env + exec」）。

# ★ ORCH_ALLOW_REAL_CLAUDE=1（2026-10-18）：common/claude.py 的测试保险丝在
#   unittest/pytest 进程里默认拒拉 claude；生产点火**显式放行** —— 救火要「真接」，
#   且不依赖「这个进程长得像不像测试」。
exec /usr/bin/env PATH="/Users/wswjjjjwsw/node/bin:/usr/bin:/bin:/usr/sbin:/sbin" \
    ORCH_STAGING_ROOT="/Users/wswjjjjwsw/night/orch-workspace" \
    ORCH_CLAUDE_CMD="/Users/wswjjjjwsw/.local/bin/claude -p --dangerously-skip-permissions" \
    ORCH_ALLOW_REAL_CLAUDE="1" \
    ORCH_CLAUDE_TIMEOUT_S="1800" \
    ORCH_AGENT_TIMEOUT_S="1500" \
    ORCH_NODES_MAX="32" \
    ORCH_MAX_BEATS="80" \
    ORCH_STRICT_DELIVER="1" \
    ORCH_NODE_KIND="claude" \
    ORCH_TREE_LEAF_KIND="claude" \
    ORCH_TREE_PARENT_KIND="claude" \
    ORCH_CLAUDE_SCHEMA="1" \
    ORCH_MAX_PROMPT_CHARS="90000" \
    /Users/wswjjjjwsw/night/orch/bin/orch run --req-id "$1"
