# 为 localqwen-sandbox 写 SANDBOX-README.md

目标：在 loop/localqwen-sandbox 下写一份 `SANDBOX-README.md`，讲清这个沙箱是干什么的、怎么用、有什么约束。
必须三个小节：`## 是什么`、`## 怎么用`、`## 约束`，每节至少 3 行。不编造不存在的命令。

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/loop/localqwen-sandbox/TASK-SPEC.md › 01 · 需求结构化 > 三、约束（不许越的线）（第 29–33 行）
   | ID | 约束 | 现场证据 | |---|---|---| | C-1 | **不编造不存在的命令。** 文档中出现的每条命令、每个端口号、每个文件路径，均须在 localqwen-sandbox 源码 / 配置 / 脚本中有对应原文，不得凭空杜撰。 | B：`REQ/cycle-20261020.md:L16`「- 不编造不存在的命令。」 | | C-2 | **不修改 localqwen-sandbox 的代码、配置、服务端口、部署方式。** 本单产出仅为文档，不涉及任何代码或配置变更。 | B：`REQ/cycle-20261020.md:L5`「目标：写 `QUICKSTART.


## 来源材料（queue 声明的本机文件，已截断）

### 来源：loop/localqwen-sandbox/README.md
# localqwen-sandbox

loop 的本地 qwen3.8 演练沙箱。产物只写本目录，不碰主仓库。
