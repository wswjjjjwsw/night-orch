# 修掉 react/pending.py 的 5 个缺口（合并单）

## 需求

同一个目标文件上的 5 个缺口**一次性修掉**，不要拆成 5 轮。逐条都过一遍：

- **gap-c4-4**：修掉：引文无法在来源中定位：C4（卡点：无 path:line；全文命中=False）
- **gap-c5-3**：修掉：引文无法在来源中定位：C5（卡点：无 path:line；全文命中=False）
- **gap-c6-5**：修掉：引文无法在来源中定位：C6（卡点：无 path:line；全文命中=False）
- **gap-gap**：修掉：证据引用缺失具体文件路径和行号，无法定位原文（卡点：C6 核查结果指出‘引文校验未过：无 path:line；全文命中=False’，导致证据指不到原文，属于阻断性缺陷）
- **gap-waiting-due-promote-drop-react-20261023-**：修掉：待进入任务表：waiting/due/promote/drop + 到期裁决 没过：react-20261023-044（卡点：待进入任务表：waiting/due/promote/drop + 到期裁决 没过：react-20261023-044349-react-pending-table-v0）

## 为什么是合并单

这些缺口的目标文件集合完全相同（`react/pending.py`）。原先是每发现一次就排一张单，
同一个文件被改了 5 次、互相回归。合并后一轮改完、一次验收覆盖全部 5 点。

## 出处

- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-043414-react-pending-table-v0`
- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-044349-react-pending-table-v0`