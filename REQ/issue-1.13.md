# 测试 daily_stock_analysis 并借鉴（LLM自动分析编排）

daily_stock_analysis：LLM多市场分析+决策看板+自动推送，GitHub Actions零成本定时。与Leo cron pipeline同构，可抄编排。下一步：clone+读源码+提炼可抄结构 ✅2026-08-04评估完成（报告3c19817已合main）：值得借鉴3项=交易日历/策略YAML化/信号事后校准；DSA宽而浅vs分析機関窄而深，按补扫描层取用 | daily_stock_analysis评估完成但"值得借鉴3项"未实施。8/4关账过早，重开补实施

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/skills-repo/stock-daily-scan/SKILL.md › Stock Daily Scan — 分析機関 每日扫描 > DSH 执行版（2026-08-18 上线）（第 29–33 行）
   - 结构规范 SSOT（8/18 定稿）：个股终态 = `个股分析/{名称}({代码})/`（每次分析一个日期子目录），当日中间产物 = `工作底稿/daily-scan/{YYYY-MM-DD}/{代码}/`，日报 = `reports/日报/`，经验库 = `reports/经验库/`（8/18 从 分析機関/reports/ 提升），归档 = `_archive/`；日期统一 YYYY-MM-DD；完整规范见 hermes-stock/README.md - 排障顺序：`dsh --profile headless` CLI 可用性 → 任务书路径 → cron 输出目录 → 任务书时间
2. /Users/wangjunjie/Desktop/claude/skills-repo/stock-daily-scan/SKILL.md › Stock Daily Scan — 分析機関 每日扫描 > Execution Steps > 2. 兜底检查（第 151–154 行）
   Read each stock's `个股分析/{name}({code})/current.md` for "上次更新" date. - Days since update > 7 -> skip inspector, directly mark as "建议刷新" - No existing report -> "首次建档" -> mark as "建议刷新" - Otherwise -> proceed to inspector
3. /Users/wangjunjie/Desktop/claude/外部发现/_保留/readmes/daily_stock_analysis-README.md › 📈 股票智能分析系统（第 5–7 行）
   [![GitHub stars](https://img.shields.io/github/stars/ZhuLinsen/daily_stock_analysis?style=social)](https://github.com/ZhuLinsen/daily_stock_analysis/stargazers) [![CI](https://github.com/ZhuLinsen/daily_stock_analysis/actions/workflows/ci.yml/badge.svg)](https://github.com/ZhuLinsen/daily_stock_anal