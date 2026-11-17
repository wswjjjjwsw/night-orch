# 修掉：PASS 状态更新逻辑缺乏来源原文引用支撑

## 需求

修掉：PASS 状态更新逻辑缺乏来源原文引用支撑

## 上一轮为什么没修掉

C3: 引文校验未过，无 path:line，全文命中=False

## 出处

- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-032912-react-lifecycle-v0`

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/deepseek-loop/DESIGN.md › Loop 系统设计文档 v2（推倒重建版） > 附：v1 → v2 变更说明（第 173–180 行）
   | v1 | v2 | 原因 | |---|---|---| | 只有任务执行层 | +实体层（三件套） | 补"长期记忆/契约"缺口 | | 无进化 | 每5轮进化任务（自举） | 补"越跑越聪明"缺口 | | 设计文档后置 | 设计文档先行，Leo 审核后才动代码 | Leo 8/4 约束 | | 引擎全部 | **引擎保留**（已实测验证） | 推倒重建≠扔掉已验证资产 | ---
2. /Users/wangjunjie/Desktop/claude/本地LLM体系设计/下一轮迭代-2026-10-12-探索系统.md › 下一轮迭代 · 探索系统（2026-10-12 拆出） > 附：拆出时动了什么（第 140–144 行）
   | 动作 | 内容 | |---|---| | 从主文档搬来 | 原 T4（抽号成名）、原 T5（逻辑树/队列）、原 T7（开源准备）**正文一字未改**，只是加了「为什么必须单独一轮」 | | 从附录提升上来 | 原附录① 里埋在括号中的一句「用户已定下一轮整体换语言」⇒ 升为正式条目 N3 | | 主文档留了什么 | 每个条目在主文档 §四 只留一行指针 + 一句摘要，避免两处描述打架 |
3. /Users/wangjunjie/Desktop/claude/deepseek-loop/README.md › Loop 系统 — 使用说明 > 故障排查（第 101–107 行）
   | 症状 | 查什么 | |---|---| | 任务卡在某个 phase | `runs/<id>/state.json` 看 history；`--resume` 续跑 | | 反复 failed | `runs/<id>/feedback.md` 是每轮失败原因；看是否产出文件路径与 expect_files 不一致 | | merge 冲突 | 引擎自动 abort 并 failed；检查是否有两个任务改同一文件（串行设计下不该发生，出现即报 Leo） | | 微信没推送 | iLink 限流 30s，引擎自动退避重试 3 次；仍失败见 stdout `[loop] 微信推送失败` |