# 修掉 tools/harvest_interactions.py 的 2 个缺口（合并单）

## 需求

同一个目标文件上的 2 个缺口**一次性修掉**，不要拆成 2 轮。逐条都过一遍：

- **gap-c7-4**：修掉：引文无法在来源中定位：C7（卡点：无 path:line；全文命中=False）
- **gap-docstring-task-spec-md-97-learning-syste**：修掉：docstring 引文文件名错误：task-spec.md 应为 97-learning-system-final.m（卡点：来源摘录 97-learning-system-final.md:339 逐字为「交互原始料（Claude Desktop audit.jsonl / Claude CLI / hermes / workbuddy）没有统一打捞目录，也没有）

## 为什么是合并单

这些缺口的目标文件集合完全相同（`tools/harvest_interactions.py`）。原先是每发现一次就排一张单，
同一个文件被改了 2 次、互相回归。合并后一轮改完、一次验收覆盖全部 2 点。

## 出处

- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-044744-learning-harvest-v0`
- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-050128-learning-harvest-v0`