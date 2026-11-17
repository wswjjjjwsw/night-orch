# 修掉：Queue 任务移动行为（重复项）缺乏来源原文引用支撑

## 需求

修掉：Queue 任务移动行为（重复项）缺乏来源原文引用支撑

## 上一轮为什么没修掉

C8 引文校验未过，无 path:line，全文命中=False

## 出处

- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-025952-react-lifecycle-v0`

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/loop/使用方案-手动拉起.md › Loop 使用方案 — 手动拉起手册 > 3. 现场拉起「单一任务」 > 3.2 任务未转写（只有 queue 条目，没有 task.json）（第 112–117 行）
   > **v3 起新任务不再写任何脚本**：没有 `execute.sh`、也没有 `check.sh`（`check` 字段 v2 已废除，写了也不执行）。`execute.sh` 仅供老任务历史兼容。 | 步 | 写什么 | 要点 | |----|--------|------| | 1 | `tasks/<id>.json`（结构化，一个文件就够） | 必填 `id/title/repo/owner_prompt/worker_prompt/expect_files/files` + `req` 五字段（goal/acceptance/unknowns/subtasks/loop_budg
2. /Users/wangjunjie/Desktop/claude/deepseek-loop/README.md › Loop 系统 — 使用说明 > 故障排查（第 101–107 行）
   | 症状 | 查什么 | |---|---| | 任务卡在某个 phase | `runs/<id>/state.json` 看 history；`--resume` 续跑 | | 反复 failed | `runs/<id>/feedback.md` 是每轮失败原因；看是否产出文件路径与 expect_files 不一致 | | merge 冲突 | 引擎自动 abort 并 failed；检查是否有两个任务改同一文件（串行设计下不该发生，出现即报 Leo） | | 微信没推送 | iLink 限流 30s，引擎自动退避重试 3 次；仍失败见 stdout `[loop] 微信推送失败` |