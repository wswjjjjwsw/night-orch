# 修掉：Queue 任务移动至 done 目录的行为缺乏来源原文引用支撑

## 需求

修掉：Queue 任务移动至 done 目录的行为缺乏来源原文引用支撑

## 上一轮为什么没修掉

C4 引文校验未过，无 path:line，全文命中=False

## 出处

- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-025952-react-lifecycle-v0`

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/deepseek-loop/skills/owner/agent-loop-ops/references/v4-stateless-rewrite-20260806.md › v4 无状态化阶段1 落地记录（2026-08-06） > 实现坑（实测踩过，未来改 loop.py 必看）（第 24–30 行）
   下次运行 blocked 判定被污染）。用 `_mk_load(globals(), td)` 返回 `restore()` 闭包，finally 里 `restore()` 统一还原这仨常量 + notify_weixin。跑完确认真实 `loop/approvals/` 目录未生成。 3. **issue- 前缀的测试 task 会撞 E 需求门**：`validate_req` 对 `issue-` 前缀强制 req 五字段， 测试起 `issue-done`/`issue-fail` 等 id 必须补 `req`（goal/acceptance/unknowns/subtasks/lo
2. /Users/wangjunjie/Desktop/claude/deepseek-loop/skills/owner/issue-system/agent-loop-ops/references/v4-stateless-rewrite-20260806.md › v4 无状态化阶段1 落地记录（2026-08-06） > 实现坑（实测踩过，未来改 loop.py 必看）（第 24–30 行）
   下次运行 blocked 判定被污染）。用 `_mk_load(globals(), td)` 返回 `restore()` 闭包，finally 里 `restore()` 统一还原这仨常量 + notify_weixin。跑完确认真实 `loop/approvals/` 目录未生成。 3. **issue- 前缀的测试 task 会撞 E 需求门**：`validate_req` 对 `issue-` 前缀强制 req 五字段， 测试起 `issue-done`/`issue-fail` 等 id 必须补 `req`（goal/acceptance/unknowns/subtasks/lo