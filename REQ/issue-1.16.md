# challenger 盘中调用机制（极端偏离剧本→通知→自动拉起→调整→全量分析验收门）

challenger不负责买卖决策（与缠论周卖点不同生态位）；触发＝T2极端偏离剧本→先通知Leo→自动拉起做盘中分析/调整；调整须版本化＋可回滚＋先过全量分析验收门；有效性用模拟盘A/B验证；⏳2026-08-26待决策子项（WorkBuddy捕获）：拉起后分级执行档位+高峰token约束，待Leo拍板；事实核查=当前challenger=赛后T+1校准引擎不读盘中行情、盘中路径quick_judge未拉challenger{challenger_gate.py僵尸引用}、1.16机制未实现

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/skills-repo/autonomous-ai-agents/stock-analysis-system/SKILL.md › 股票辩论引擎架构 v2 (PTY 版) > 常见陷阱 > challenger 进化链（进化/challenger 子系统 — 赛后审计 + 参数校准）（第 526–528 行）
   2. **输入 700 字上限溢出 → ✅ 已修复（8/27 chg2 合入）**：`INPUT_CHAR_LIMIT=700` 已删除（实测 1013 字新卡 exit 0）。8 月卡片加「该因子实际命中率」「按我方主张执行的实际盈亏」两列后超限曾致 exit 3；正解是删除上限（消费端纯代码解析零 token 成本，设限本身就是错的，Leo 拍板），不是提高它。若未来有人再往 run_challenger.py 加字数限制，指出这是被否决过的方向。 3. **僵尸 audit**：`challenger/bin/audit.py` 是旧实现（字段名无"（Top1）"后缀），与 run_ch
2. /Users/wangjunjie/Desktop/claude/skills-repo/autonomous-ai-agents/stock-analysis-system/SKILL.md › 股票辩论引擎架构 v2 (PTY 版) > 常见陷阱 > challenger 进化链（进化/challenger 子系统 — 赛后审计 + 参数校准）（第 521–522 行）
   **已实证的坑（2026-08-27 设计文档审核 + 改造合入后复核；细节与排障路径见 references/challenger-evolution-chain.md）：** 0. **「challenger 失败/没生效」先分段定责再动手**：① 引擎层手动复跑 run_challenger 证实/证伪（30秒）；② 触发链查 sentinel.log——quick_judge 的 LLM 后端挂（Connection refused/GLM 熔断）= divergence 出不来 = challenger 根本不被调用，这不是引擎失败是没人叫它；③ 生效层 agent_credits.