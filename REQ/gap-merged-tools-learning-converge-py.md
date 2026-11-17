# 修掉 tools/learning_converge.py 的 2 个缺口（合并单）

## 需求

同一个目标文件上的 2 个缺口**一次性修掉**，不要拆成 2 轮。逐条都过一遍：

- **gap-v0-react-20261023-052407-le**：修掉：每三天收敛 v0：打分 + 同化/顺应 + 人工审批门 + 考题 没过：react-20261023-052407-le（卡点：每三天收敛 v0：打分 + 同化/顺应 + 人工审批门 + 考题 没过：react-20261023-052407-learning-convergence-v0）
- **gap-v0-react-20261023-052935-le**：修掉：每三天收敛 v0：打分 + 同化/顺应 + 人工审批门 + 考题 没过：react-20261023-052935-le（卡点：每三天收敛 v0：打分 + 同化/顺应 + 人工审批门 + 考题 没过：react-20261023-052935-learning-convergence-v0）

## 为什么是合并单

这些缺口的目标文件集合完全相同（`tools/learning_converge.py`）。原先是每发现一次就排一张单，
同一个文件被改了 2 次、互相回归。合并后一轮改完、一次验收覆盖全部 2 点。

## 出处

- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-052407-learning-convergence-v0`
- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-052935-learning-convergence-v0`