# 修掉：验收标准6要求 observer --self-test 跑通，但核查证据仅显示 supervisor --self-t

## 需求

修掉：验收标准6要求 observer --self-test 跑通，但核查证据仅显示 supervisor --self-t

## 上一轮为什么没修掉

C9, C10

## 出处

- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-040800-wish-timeout-rollback-v0`

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/deepseek-loop/skills/owner/issue-system/agent-loop-ops/SKILL.md › Agent Loop 执行层操作（Issue 5.7 建成 2026-08-03） > Reviewer 验证法（夜间 issue 审查，8/4 实测成型）（第 288–293 行）
   Worker 回执不可全信——审查者独立补全验证，最少四步： 1. **脚本真跑，且跑超 worker 范围**：worker 跑过 `--selftest` 也要自己再跑一次；再补 worker 没覆盖的用例（别的真实输入端到端跑、合成边界用例），防 selftest 只测顺路径。 2. **声称"不动"的文件用 mtime 验证**：`ls -lT` 对比修改日期，比读内容快且抓得住越界改动。 3. **worker 自述未完成的自检（如"达到迭代上限未逐条走完"）由审查者补完**，逐个声称文件 read_file。 4. **规格偏差精确到行**：对照设计文档逐条核对阈值/分支映射，偏差