# 修掉 react/lifecycle.py 的 22 个缺口（合并单）

## 需求

同一个目标文件上的 22 个缺口**一次性修掉**，不要拆成 22 轮。逐条都过一遍：

- **gap-c3-2**：修掉：引文无法在来源中定位：C3（卡点：无 path:line；全文命中=False）
- **gap-c4-2**：修掉：引文无法在来源中定位：C4（卡点：无 path:line；全文命中=False）
- **gap-c5**：修掉：引文无法在来源中定位：C5（卡点：无 path:line；全文命中=False）
- **gap-c6-2**：修掉：引文无法在来源中定位：C6（卡点：无 path:line；全文命中=False）
- **gap-c7**：修掉：引文无法在来源中定位：C7（卡点：无 path:line；全文命中=False）
- **gap-c8-2**：修掉：引文无法在来源中定位：C8（卡点：无 path:line；全文命中=False）
- **gap-failures-json**：修掉：命令/路径不存在：failures.json（卡点：在 ['/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0', '/Users/wangjunjie/Desktop/claude/.claude/）
- **gap-leo-config-json**：修掉：命令/路径不存在：leo-config.json（卡点：在 ['/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0', '/Users/wangjunjie/Desktop/claude/.claude/）
- **gap-pass-2**：修掉：PASS 状态更新逻辑缺乏来源原文引用支撑（卡点：C3: 引文校验未过，无 path:line，全文命中=False）
- **gap-pass**：修掉：PASS 状态变更逻辑缺乏来源原文引用支撑（卡点：C3 引文校验未过，无 path:line，全文命中=False）
- **gap-queue-blocked**：修掉：命令/路径不存在：queue/blocked/（卡点：在 ['/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0', '/Users/wangjunjie/Desktop/claude/.claude/）
- **gap-queue-done-2**：修掉：命令/路径不存在：queue/done/（卡点：在 ['/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0', '/Users/wangjunjie/Desktop/claude/.claude/）
- **gap-queue-done-3**：修掉：Queue 移动至 done 目录逻辑缺乏来源原文引用支撑（卡点：C4: 引文校验未过，无 path:line，全文命中=False）
- **gap-queue-done**：修掉：Queue 任务移动至 done 目录的行为缺乏来源原文引用支撑（卡点：C4 引文校验未过，无 path:line，全文命中=False）
- **gap-queue**：修掉：Queue 任务移动行为（重复项）缺乏来源原文引用支撑（卡点：C8 引文校验未过，无 path:line，全文命中=False）
- **gap-react-queue-done-blocked**：修掉：命令/路径不存在：react/queue/{done,blocked}/（卡点：在 ['/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0', '/Users/wangjunjie/Desktop/claude/.claude/）
- **gap-react-queue-gap-contract-md**：修掉：命令/路径不存在：react/queue/gap-contract-*.md（卡点：在 ['/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0', '/Users/wangjunjie/Desktop/claude/.claude/）
- **gap-react-queue-md**：修掉：命令/路径不存在：react/queue/*.md（卡点：在 ['/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0', '/Users/wangjunjie/Desktop/claude/.claude/）
- **gap-react-state-ideas-off**：修掉：命令/路径不存在：react/state/IDEAS_OFF（卡点：在 ['/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0', '/Users/wangjunjie/Desktop/claude/.claude/）
- **gap-replenish**：修掉：Replenish 非空保证逻辑缺乏来源原文引用支撑（卡点：C6 引文校验未过，无 path:line，全文命中=False）
- **gap-state-lifecycle-json**：修掉：命令/路径不存在：state/lifecycle.json（卡点：在 ['/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0', '/Users/wangjunjie/Desktop/claude/.claude/）
- **gap-state-need-leo-json**：修掉：命令/路径不存在：state/NEED_LEO.json（卡点：在 ['/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0', '/Users/wangjunjie/Desktop/claude/.claude/）

## 为什么是合并单

这些缺口的目标文件集合完全相同（`react/lifecycle.py`）。原先是每发现一次就排一张单，
同一个文件被改了 22 次、互相回归。合并后一轮改完、一次验收覆盖全部 22 点。

## 出处

- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-025952-react-lifecycle-v0`
- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-032912-react-lifecycle-v0`