# 修掉：测试 daily_stock_analysis 并借鉴（LLM自动分析编排） 没过：react-20261026-125

## 需求

修掉：测试 daily_stock_analysis 并借鉴（LLM自动分析编排） 没过：react-20261026-125

## 上一轮为什么没修掉

测试 daily_stock_analysis 并借鉴（LLM自动分析编排） 没过：react-20261026-125825-issue-1-13

## 出处

- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261026-125825-issue-1-13`

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/skills-repo/stock-daily-scan/SKILL.md › Stock Daily Scan — 分析機関 每日扫描 > Pitfalls（第 241–241 行）
   - **Pitfall: inspector/full-analysis 批量失败 = stock-worker profile 模型配置问题，不是数据问题（8/6 实测，8/7 复现）。** 若所有 inspector/full-analysis 日志尾部都是 `HTTP 400: Unsupported model: '...'` 或 `HTTP 429: Allocated quota exceeded`，且体检/数据层正常，先查 `~/.hermes/profiles/stock-worker/config.yaml` 而非数据。两个已知根因：① `api_mode` 错配——toke