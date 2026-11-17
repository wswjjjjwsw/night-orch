# 修掉：事件计数器：事件发生就 +1，计数器压过模型估计 没过：react-20261023-042659-event-coun

## 需求

修掉：事件计数器：事件发生就 +1，计数器压过模型估计 没过：react-20261023-042659-event-coun

## 上一轮为什么没修掉

事件计数器：事件发生就 +1，计数器压过模型估计 没过：react-20261023-042659-event-counters-v0

## 出处

- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-042659-event-counters-v0`

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/hermes-调教/leo-profile/handoff/2026-10-23-learning-system/leo-answers-3.md › Leo 2026-10-23 答复（补三/四/五 + 待进入任务表） > 追加：事件计数器（2026-10-23）（第 20–23 行）
   8. **事件发生就 +1**：任何被定义的事件（判断点出现、与已有案例冲突、任务失败/通过、纠错、 到期裁决等）发生一次，就给对应 key 的计数器 +1。 9. 计数器是**机械事实**：优先级/排序用它；模型说「偶发」但计数器已经很多次，以计数器为准。 10. 计数器与「待进入任务表」联动：到期条目、观察窗口的计数都从事件流来，不靠模型回忆。
2. /Users/wangjunjie/Desktop/claude/本地LLM体系设计/80-逻辑树实施/102-事件计数器.md › 102 · 事件计数器：事件发生就 +1 > 二 存储（第 15–22 行）
   `react/counters/events.jsonl`，一行一个事件： ```json {"ts":"2026-10-23T02:50:00+0800","event":"judgment_point","key":"principle:主控项不过不放行", "ref":"point:5cbde01a652f5175","delta":1,"source":"learning_funnel"} ``` 聚合读法：`count(key) = sum(delta where key)`；`first_seen/last_seen` 从事件流算。
3. /Users/wangjunjie/Desktop/claude/本地LLM体系设计/80-逻辑树实施/102-事件计数器.md › 102 · 事件计数器：事件发生就 +1 > 四 事件类型（v0）（第 35–42 行）
   | event | 何时 +1 | key | |---|---|---| | `judgment_point` | 抽出一条判断点 | 原则/场景 id | | `conflict` | 与已有案例/精华冲突 | 原则 id | | `review_verdict` | 审阅一条判断点 | verdict（like/unlike/unsure） | | `task_passed` / `task_failed` | react 一轮收工 | task id | | `correction` | 纠错案例入库 | 原则 id | | `pending_due` | 待进入任务到期 | pend