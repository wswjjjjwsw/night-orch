#!/bin/sh
# nightly-stages.sh —— 夜间点火壳（★ 零逻辑：只补 PATH + flock + exec）。
#
# Leo 硬规则（架构文档 §六）：shell 只允许零逻辑启动器。本文件【没有】任何条件判断 /
# 循环 / 函数 / 字符串处理 / 错误处理 / 退出码逻辑；业务逻辑一律在 orch/ 的 Python 里。
#
# 用法（由 launchd / cron / 手工调起）：
#     nightly-stages.sh <req_id>
# 迁移根目录时同步改下面几处硬路径。
#
# ★ 真机事实（2026-10-17 实测）：macmini 上【没有 flock 命令】（macOS 不自带 util-linux 的
#   flock）。本行按设计（63 §2：点火者加 flock）写 flock；机器若缺 flock，此壳会直接失败
#   ——**不静默装作点火成功**。装 flock 属运维，非本脚本职责，故不在此加判断改设计。

exec /usr/bin/env PATH="/Users/wswjjjjwsw/node/bin:/usr/bin:/bin:/usr/sbin:/sbin" \
    flock -n /Users/wswjjjjwsw/night/orch/.nightly.lock \
    /Users/wswjjjjwsw/night/orch/bin/orch run --req-id "$1"
