# 修掉 react/rollback.py, react/wish.py, tools/react_observer.py 的 16 个缺口（合并单）

## 需求

同一个目标文件上的 16 个缺口**一次性修掉**，不要拆成 16 轮。逐条都过一遍：

- **gap-6-observer-self-test-supervisor-self-t**：修掉：验收标准6要求 observer --self-test 跑通，但核查证据仅显示 supervisor --self-t（卡点：C9, C10）
- **gap-after-diff-patch**：修掉：命令/路径不存在：after/diff.patch（卡点：在 ['/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0', '/Users/wangjunjie/Desktop/claude/.claude/）
- **gap-c10-2**：修掉：引文无法在来源中定位：C10（卡点：无 path:line；全文命中=False）
- **gap-c10**：修掉：断言 C10 没有被核查（卡点：verified.json 缺该 id）
- **gap-c11**：修掉：断言 C11 没有被核查（卡点：verified.json 缺该 id）
- **gap-c2-2**：修掉：断言 C2 没有被核查（卡点：verified.json 缺该 id）
- **gap-c3-3**：修掉：断言 C3 没有被核查（卡点：verified.json 缺该 id）
- **gap-c4-3**：修掉：断言 C4 没有被核查（卡点：verified.json 缺该 id）
- **gap-c5-2**：修掉：断言 C5 没有被核查（卡点：verified.json 缺该 id）
- **gap-c6-3**：修掉：断言 C6 没有被核查（卡点：verified.json 缺该 id）
- **gap-c6-4**：修掉：引文无法在来源中定位：C6（卡点：无 path:line；全文命中=False）
- **gap-c7-2**：修掉：断言 C7 没有被核查（卡点：verified.json 缺该 id）
- **gap-c7-3**：修掉：引文无法在来源中定位：C7（卡点：无 path:line；全文命中=False）
- **gap-c8-3**：修掉：断言 C8 没有被核查（卡点：verified.json 缺该 id）
- **gap-c9-2**：修掉：引文无法在来源中定位：C9（卡点：无 path:line；全文命中=False）
- **gap-c9**：修掉：断言 C9 没有被核查（卡点：verified.json 缺该 id）

## 为什么是合并单

这些缺口的目标文件集合完全相同（`react/rollback.py, react/wish.py, tools/react_observer.py`）。原先是每发现一次就排一张单，
同一个文件被改了 16 次、互相回归。合并后一轮改完、一次验收覆盖全部 16 点。

## 出处

- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-040800-wish-timeout-rollback-v0`
- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-035313-wish-timeout-rollback-v0`