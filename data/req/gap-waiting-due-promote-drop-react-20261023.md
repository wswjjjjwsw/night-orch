# 修掉：待进入任务表：waiting/due/promote/drop + 到期裁决 没过：react-20261023-044

## 需求

修掉：待进入任务表：waiting/due/promote/drop + 到期裁决 没过：react-20261023-044

## 上一轮为什么没修掉

待进入任务表：waiting/due/promote/drop + 到期裁决 没过：react-20261023-044349-react-pending-table-v0

## 出处

- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-044349-react-pending-table-v0`

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/本地LLM体系设计/80-逻辑树实施/101-待进入任务表.md › 101 · 待进入任务表（react/pending.jsonl） > 三 到期裁决（只能四选一）（第 31–34 行）
   - `extend`：延期，改 `not_before`（例如再等一周）。 - `wait`：继续等结果，保持 waiting，写清等什么。 - `promote`：进入执行列表（生成为 `react/ideas.jsonl` 条目或 queue 任务）。 - `drop`：删除/归档；**标记 `dropped` 并保留记录，不物理删文件**。
2. /Users/wangjunjie/Desktop/claude/decision-log.md › Decision Log — 决策日志 > 2026-10-23 · 维护交付判断：react-supervisor-v0（持续转+超时回滚）→ **条件通过**（机械验收 9/9，审核 must_fix 7 条里 1 条误判 + 6 条格式项）（第 688–688 行）
   - 背景：按 `handoff/2026-10-23-learning-system` README 执行 C 步第一单。react run `react-20261023-003441-react-supervisor-v0` 由 wish 执行器（deepseek-flash）交付 `react/supervisor.py`（43,409 B / 1,095 行，wish 303.5s，rc=0，`missing=[]`、`out_of_scope=[]`）；审核系统 729.1s 判「需修改」7 条 must_fix；随后 react 内部返工走 `dispatch.dispatch`（
3. /Users/wangjunjie/Desktop/claude/skills-repo/issue-system/agent-loop-ops/SKILL.md › Agent Loop 执行层操作（Issue 5.7 建成 2026-08-03） > Pitfalls（实测踩过的）（第 484–485 行）
   35. **引擎校验门合入会立即拒绝旧格式任务（8/5 impD 实证）**：impCE 落地 E 需求门（issue- 前缀 req 五字段必填）后，所有既有 issue-* 旧转写（impD/F/G/K/p1 等，无 req 段）加载期 SystemExit 被拒——**这是设计预期不是 bug**（impCE 报告遗留 #1 已预告：「下次转写/运行前必须补 req，否则加载期拒绝」）。修法 = 给 task.json 补 `req` 段（goal/acceptance/unknowns/subtasks/loop_budget，模板照 `loop/tasks/5.38-stage0.j