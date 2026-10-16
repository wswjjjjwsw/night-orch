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

exec /usr/bin/env PATH="/Users/wswjjjjwsw/node/bin:/usr/bin:/bin:/usr/sbin:/sbin" \
    /Users/wswjjjjwsw/night/orch/bin/orch run --req-id "$1"
