# 修掉：Bull/Bear 回合结构 v3（执行草案参数卡+参数核验+参数分歧表） 没过：react-20261026-1601

## 需求

修掉：Bull/Bear 回合结构 v3（执行草案参数卡+参数核验+参数分歧表） 没过：react-20261026-1601

## 上一轮为什么没修掉

Bull/Bear 回合结构 v3（执行草案参数卡+参数核验+参数分歧表） 没过：react-20261026-160125-issue-1-26

## 出处

- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261026-160125-issue-1-26`

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/decision-log.md › Decision Log — 决策日志 > 2026-10-23 · 维护交付判断：react-supervisor-v0（持续转+超时回滚）→ **条件通过**（机械验收 9/9，审核 must_fix 7 条里 1 条误判 + 6 条格式项）（第 692–692 行）
   - 检查点 / 翻转条件：① 若 Leo 判「引文必须带 path:line」是硬要求 ⇒ 结论翻为需修改，补一轮只改文档引文；② 若「supervisor 能真的托住 react.react」必须实测 ⇒ 补一次真跑（会烧模型额度，须 Leo 点头）；③ 返工通路在本机**结构性失效**——`rework.py` 走 `dispatch.dispatch`（loop + 本地模型），loop 侧不可用就 0.2s 内 rc=1；这也是「缺口必须走机械路径进下一轮」的实证，不是脚本 bug；④ 若 STOP 文件被常态化 touch ⇒ CMD1 从误判升为真缺陷。
2. /Users/wangjunjie/Desktop/claude/HANDOVER-三系统自评与react距离-20261020.md › 交接：三系统自评 · 离 react 全自动还有多远（2026-10-20） > 4. 最快转起来：v0 机会机器（7 件东西） > 4.1 审核系统必须先调到「一次过」（第 231–246 行）
   用户 2026-10-20 明确：审核任务**最好不要被打回，或只打回一次**； 否则不如直接找 leo-profile 一把审掉。当前的四次打回说明审核系统只靠模型抽断言， 缺三样**机械核验**： 1. **命令/路径真实性**：从交付物抽 `~/…`、`./…`、`python3 … run …`、`*.py/.sh/.json`， 对真实文件做 `exists()`；不存在直接进 must_fix。 2. **引文真实性**：`evidence_src=source` 的证据必须能在来源里按 `path:line` 定位到； 定位不到 ⇒ 降级 partial。 3. **验收项全覆盖