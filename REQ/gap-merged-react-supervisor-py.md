# 修掉 react/supervisor.py 的 7 个缺口（合并单）

## 需求

同一个目标文件上的 7 个缺口**一次性修掉**，不要拆成 7 轮。逐条都过一遍：

- **gap-c1**：修掉：引文无法在来源中定位：C1（卡点：无 path:line；全文命中=False）
- **gap-c2**：修掉：引文无法在来源中定位：C2（卡点：无 path:line；全文命中=False）
- **gap-c3**：修掉：引文无法在来源中定位：C3（卡点：无 path:line；全文命中=False）
- **gap-c4**：修掉：引文无法在来源中定位：C4（卡点：无 path:line；全文命中=False）
- **gap-c6**：修掉：引文无法在来源中定位：C6（卡点：无 path:line；全文命中=False）
- **gap-c8**：修掉：引文无法在来源中定位：C8（卡点：无 path:line；全文命中=False）
- **gap-react-state-stop**：修掉：命令/路径不存在：react/state/STOP（卡点：在 ['/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0', '/Users/wangjunjie/Desktop/claude/.claude/）

## 为什么是合并单

这些缺口的目标文件集合完全相同（`react/supervisor.py`）。原先是每发现一次就排一张单，
同一个文件被改了 7 次、互相回归。合并后一轮改完、一次验收覆盖全部 7 点。

## 出处

- `react/runs/react-20261023-003441-react-supervisor-v0`

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/decision-log.md › Decision Log — 决策日志 > 2026-10-23 · 维护交付判断：react-supervisor-v0（持续转+超时回滚）→ **条件通过**（机械验收 9/9，审核 must_fix 7 条里 1 条误判 + 6 条格式项）（第 692–692 行）
   - 检查点 / 翻转条件：① 若 Leo 判「引文必须带 path:line」是硬要求 ⇒ 结论翻为需修改，补一轮只改文档引文；② 若「supervisor 能真的托住 react.react」必须实测 ⇒ 补一次真跑（会烧模型额度，须 Leo 点头）；③ 返工通路在本机**结构性失效**——`rework.py` 走 `dispatch.dispatch`（loop + 本地模型），loop 侧不可用就 0.2s 内 rc=1；这也是「缺口必须走机械路径进下一轮」的实证，不是脚本 bug；④ 若 STOP 文件被常态化 touch ⇒ CMD1 从误判升为真缺陷。