# 修掉：react 多交付物支持：expect_files 收全部 outputs，审核仍走主交付物 没过：react-2026

## 需求

修掉：react 多交付物支持：expect_files 收全部 outputs，审核仍走主交付物 没过：react-2026

## 上一轮为什么没修掉

react 多交付物支持：expect_files 收全部 outputs，审核仍走主交付物 没过：react-20261023-013823-react-multi-output-v0

## 出处

- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-013823-react-multi-output-v0`

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/本地LLM体系设计/80-逻辑树实施/100-react多交付物支持.md › 100 · react 多交付物支持（结构性缺口） > 改动（第 14–20 行）
   `react/adapter.py`： - `expect_files` / `files` = 全部 `outputs`（不再只取第一个）。 - `output`（给审核）仍取 `outputs[0]`，或由 queue/idea 的 `primary_output` 指定。 - 兼容旧的单文件任务：行为不变。 `react/react.py`： - 如果 `outputs` 有多个，`entry["deliverable"]` = 主交付物；账本记录 `artifacts` 全部。
2. /Users/wangjunjie/Desktop/claude/本地LLM体系设计/80-逻辑树实施/100-react多交付物支持.md › 100 · react 多交付物支持（结构性缺口）（第 3–5 行）
   > 2026-10-23。实证：`react-wiring-fixes-v0` 的 4 个文件全部写对、自检 31/31 / 8/8 / 18/18， > 但 `adapter` 只把 `outputs[0]` 放进 `expect_files`，其余被判越界 → FAILED。 > 这是工具缺口，不是代码错。
3. /Users/wangjunjie/Desktop/claude/decision-log.md › Decision Log — 决策日志 > 2026-10-23 · 维护交付判断：react-supervisor-v0（持续转+超时回滚）→ **条件通过**（机械验收 9/9，审核 must_fix 7 条里 1 条误判 + 6 条格式项）（第 688–688 行）
   - 背景：按 `handoff/2026-10-23-learning-system` README 执行 C 步第一单。react run `react-20261023-003441-react-supervisor-v0` 由 wish 执行器（deepseek-flash）交付 `react/supervisor.py`（43,409 B / 1,095 行，wish 303.5s，rc=0，`missing=[]`、`out_of_scope=[]`）；审核系统 729.1s 判「需修改」7 条 must_fix；随后 react 内部返工走 `dispatch.dispatch`（