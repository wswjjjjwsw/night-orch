# 编排层代码化(orchestrator.py接管流程、编排者转监督者)

前置：流程稳定后启动(Leo 8/20拍板)。背景：8/20已完成校验/触发/队列代码化(陈辩卡门禁card_gate/挑战者盘中拉/待分析队列)，但主链编排仍是LLM编排者读workflow执行。目标：flow改成纯代码——orchestrator.py状态机驱动(manifest front-matter定义阶段/data→chanlun→direction→辩论→PM→decision-log→陈辩卡→publish)，编排者降级为监督者(只处理异常/终审/经验提炼)。验收：全流程单命令CLI跑通；确定性阶段产物md5一致；影子期≥5交易日无回归；产物格式兼容下游零改动。参考TradingAgents checkpoint-resume并入。

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/.workbuddy/memory/2026-08-20.md › 2026-08-20 工作日志 > 编排与校验代码化设计方案（承接 08-19 调研 P0 改进点）（第 4–9 行）
   - Leo 拍板：把「编排与校验从纪律变成代码」，要求出设计方案。 - 产出：`hermes-stock/设计文档/20260820_编排与校验代码化设计方案.md`（git 留痕，符合仓库日期前缀命名习惯）。 - 方案要点： 1. 核心 = 一个状态机（orchestrator.py）+ 两类阶段（代码阶段/LLM 阶段），workflow manifest 用 markdown front-matter 单文件维护防分裂。 2. 代码化对象：direction-block（缠论方向判定，机械层+LLM 冲突钩子）、thesis-merge、拦截规则（intercept_check.py，-
2. /Users/wangjunjie/Desktop/claude/.workbuddy/memory/2026-08-26.md › 2026-08-26 工作日志 > PM 整体改进方案（单格式版）落地完成（第 9–11 行）
   - B：`watch/quick_judge.py` 的 `parse_order_block` 支持 `qty=all`(clear_all) / `qty=to_target:N`(to_target)；`card_gate --guide` 校验分支合法条件 = orders or explicit_noop or explicit_clear。修复了原文件错误禁止 `all` 清仓。 - C：`进化/feedback_runner.py`（新建周复盘进化执行器，含 --dry-run/--week）、`tracking/weight-feedback.md`（写入 08-19 优必选 
3. /Users/wangjunjie/Desktop/claude/外部发现/调研/2026-08-20-TradingAgents-借鉴调研.md › TradingAgents 借鉴调研 > 四、落地顺序（与代码化方案合流）（第 115–128 行）
   ``` 设计文档/20260820_编排与校验代码化设计方案.md（已拍板） ├─ 直接并入：④ 结构化输出 schema（verify_outputs 升级） │ ⑤ 检查点恢复（cycle-state --resume，白捡） ├─ workflow 新增阶段：① 反思注入（PM 前） │ ② 辩论裁决（thesis-merge 后） │ ③ 风控审议（PM 后） └─ 工程层：⑥ provider 注册表（共享 llm_provider.py，P2） ⑦ 情绪分析师（缓做，先美股试点） ``` **推荐执行序**：①③（纯 workflow 增量，见效最快、风险最低）→ ④⑤（随编排方案