# 修掉 tools/learning_funnel.py 的 1 个缺口（合并单）

## 需求

同一个目标文件上的 1 个缺口**一次性修掉**，不要拆成 1 轮。逐条都过一遍：

- **gap-v0-leo-react-20261023-010537**：修掉：学习漏斗 v0：粗筛 → 抽判断点（先跑通一个会话，Leo 判像不像） 没过：react-20261023-010537（卡点：学习漏斗 v0：粗筛 → 抽判断点（先跑通一个会话，Leo 判像不像） 没过：react-20261023-010537-learning-funnel-v0）

## 为什么是合并单

这些缺口的目标文件集合完全相同（`tools/learning_funnel.py`）。原先是每发现一次就排一张单，
同一个文件被改了 1 次、互相回归。合并后一轮改完、一次验收覆盖全部 1 点。

## 出处

- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-010537-learning-funnel-v0`

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/decision-log.md › Decision Log — 决策日志 > 2026-10-23 · 维护交付判断：learning-funnel-v0（学习漏斗）→ **交付成立；执行器 1800s 超时，回滚缺口现形**（第 705–705 行）
   - 依据（全部现跑）：① `py_compile` rc=0；`--help` 九个参数齐（含 `--stage coarse|extract|all`、`--dry-run`）。② `--dry-run` 默认吃 `original-conversation.md`（**真实交互件**，不是 decision-log），产出 **15 条判断点**，`situation/options/choice/reason/source/id` 全齐、id 唯一。③ **15/15 条 `source.quote` 在原文逐字命中**（带行号）。④ 幂等：连跑两次都是 15 行、id 不变。⑤ `--