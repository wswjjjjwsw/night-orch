# 修掉 react/adapter.py 的 1 个缺口（合并单）

## 需求

同一个目标文件上的 1 个缺口**一次性修掉**，不要拆成 1 轮。逐条都过一遍：

- **gap-react-expect-files-outputs-react-2026**：修掉：react 多交付物支持：expect_files 收全部 outputs，审核仍走主交付物 没过：react-2026（卡点：react 多交付物支持：expect_files 收全部 outputs，审核仍走主交付物 没过：react-20261023-013823-react-multi-output-v0）

## 为什么是合并单

这些缺口的目标文件集合完全相同（`react/adapter.py`）。原先是每发现一次就排一张单，
同一个文件被改了 1 次、互相回归。合并后一轮改完、一次验收覆盖全部 1 点。

## 出处

- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-013823-react-multi-output-v0`

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/本地LLM体系设计/80-逻辑树实施/100-react多交付物支持.md › 100 · react 多交付物支持（结构性缺口） > 改动（第 14–20 行）
   `react/adapter.py`： - `expect_files` / `files` = 全部 `outputs`（不再只取第一个）。 - `output`（给审核）仍取 `outputs[0]`，或由 queue/idea 的 `primary_output` 指定。 - 兼容旧的单文件任务：行为不变。 `react/react.py`： - 如果 `outputs` 有多个，`entry["deliverable"]` = 主交付物；账本记录 `artifacts` 全部。
2. /Users/wangjunjie/Desktop/claude/本地LLM体系设计/80-逻辑树实施/100-react多交付物支持.md › 100 · react 多交付物支持（结构性缺口） > 边界（第 33–34 行）
   - 多文件只解决「同一单的多个交付物」，不解决「一个文件里多个块」——后者是任务书/文档的写法。 - 代码任务如果超过 5 个文件，仍建议拆单；一次改太多违反小步迭代。
3. /Users/wangjunjie/Desktop/claude/decision-log.md › Decision Log — 决策日志 > 2026-10-23 · 维护交付判断：react-wiring-fixes-v0（四个接线缺口）→ **交付成立、守卫判 FAILED（结构性缺口第 5 条）**（第 698–699 行）
   - 判定：**交付成立**（三套自检 31/8/18 全过、四文件都在），**不重跑**。不重跑的两个硬理由：① 同一 id 再跑会让 `state/failures.json` 记到 2 次，`config.MAX_SAME_ERROR` 直接把它判 blocked，"同错两次停"这条刹车会替我们把路堵死；② 重跑前得先把"多文件交付"本身变单文件任务（改 adapter），那又是另一单。 - 质量评级：**好**（旋钮真的接上了、缺口路径通了、自检覆盖到用例级）／**中**（一次交四个文件撞上单文件限制，本可以先自查 `--help`/adapter 契约；`react/README.md