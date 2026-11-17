# 修掉：命令/路径不存在：react/queue/{done,blocked}/

## 需求

修掉：命令/路径不存在：react/queue/{done,blocked}/

## 上一轮为什么没修掉

在 ['/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0', '/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react', '/Users/wangjunjie'] 下都找不到 react/queue/{done,blocked}/

## 出处

- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-025952-react-lifecycle-v0`

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/skills-repo/issue-system/agent-loop-ops/SKILL.md › Agent Loop 执行层操作（Issue 5.7 建成 2026-08-03） > 对话指定入口 SOP（C1/C2，5.38 CE 段落地）（第 216–219 行）
   或留 `unknowns` 里带 `L3` 标记（引擎 queued 兜底转 blocked）；普通歧义 → 留 `unknowns`， 引擎注入 ASSUME_NOTE env + feedback 提示，worker 产出须标「假设与替代方案」。 **goal 冻结**：同 id 重跑 req.goal 必须一致，不一致引擎拒绝（走「改 <id>」子 issue）。 3. **投引擎**：`python3 loop/loop.py run loop/tasks/<id>.json`（中断续跑加 `--resume`）。