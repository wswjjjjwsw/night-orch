# Bull/Bear 回合结构 v3（执行草案参数卡+参数核验+参数分歧表）

规格第十一节。验收：bull/bear新模板/R2质询+修订+风险注入/参数分歧表/thesis-config来源标注/验收记录

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/本地LLM体系设计/80-逻辑树实施/103-回合单包与一次唤醒.md › 103 · 回合单包与 leo-profile 一次唤醒（第 3–4 行）
   > 2026-10-23。实测结论：审核尾部 `verdict.json` 已是完整 JSON；LLAT 只留 `audit_triage` + > `gap_merge`；事件/计数/维护草稿由代码算；leo-profile 每轮只被唤醒一次。
2. /Users/wangjunjie/Desktop/claude/本地LLM体系设计/80-逻辑树实施/103-回合单包与一次唤醒.md › 103 · 回合单包与 leo-profile 一次唤醒 > 流程（第 8–18 行）
   ``` react.run_one → audit_bridge.run_audit → audit.py 写 verdict.json → react.round_packet（代码薄适配器） ├─ 读 verdict/dispatch/timings/ledger ├─ audit_triage（LLAAT，可选；代码兜底） ├─ gap_merge（LLAAT，可选；代码兜底） └─ events/计数 + maintenance_draft（代码） → leo-profile 一次调用：一个 round-packet.json 返回 {verdict, should_do, pendi
3. /Users/wangjunjie/Desktop/claude/本地LLM体系设计/80-逻辑树实施/build/build-report-tree-04-audit-shape.md › 批 tree-04（attempt-2）· worker 报告 —— 打回四条（G1/G2/G3/G4）的逐条复验 > 14.16 ★ 可当场复核的收工锚（本 attempt-2 的**最后一次写入**） > 14.16.1 attempt-2 交卷回执（第 2041–2052 行）
   | # | 交付物 | 复核位置 | 结果 | |---|---|---|---| | 1 | `lib/final_audit.py` — G1 修：`对审计发现[]` 形状自检**有了执行者** | §14.4.2（4 格 + 端到端） | 4/4 拦下、端到端 PASS | | 2 | `lib/driver.py` — 插入点 ④a 调形状自检（仍是 §2.4 的 5 处，未新增） | §14.3.1 diff | 只多出 ④a 一段 | | 3 | `lib/audit.py` — G2 修：`on_spawn` 内序 = **抽检 → 形状审查** | §14.5 trace | 