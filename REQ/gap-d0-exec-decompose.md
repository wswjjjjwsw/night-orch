# D0 执行器实现任务拆分（巨型 ReAct 第二轮：分解）

## 需求

这是巨型 ReAct 的第二轮：**只做分解，不实现、不验证**（一步出结果是反设计的）。

读 D0 设计稿 `/Users/wangjunjie/Desktop/找工作/求职系统/专题/D0-求职投递执行器分解设计.md`，
把"实现 D0 投递执行器并跑通中广核 dry run"拆成一棵子任务树。拆分方向（供参考，可调整）：

1. **codex-runtime-spike**（前置 go/no-go，限时）：修好 mini 上 codex 运行时——binary 定位、auth 恢复、
   驱动模型决议（D0 写"本地小模型"，但 mini ollama 为空，DeepSeek API 经 dsh-call-local 可用；spike 内拍板）。
   若 auth 恢复需要 Leo 出面，输出精确的 blocker（要他做什么），不要闷头反复试。
2. **d0-playbook-skill**：D0 的 8 步 + 状态机转成 codex skill（playbook）+ 状态文件 schema（JSON）+
   校验小脚本（手机/邮箱正则、必填检查）+ 档案数据包（源自全景总表.md，带版本号）。
3. **cgn-dryrun**：用 skill 在中广核真表上跑 D0 全流程。铁律：永不点提交/申请按钮，终态只到 ready_for_leo。

每个子任务必须带：id、title、repo（白名单内）、outputs、acceptance（独立可测）、depends_on。
子任务文件写入本目录（gap-d0-*.md），id 与任务树 JSON 一致。

## 出处

Leo 2026-10-30：巨型 ReAct 本质还是 ReAct——第一轮想远想全（设计，D0 已产出），
第二轮拆分上一步该怎么做，第三轮起每轮看任务看状态、做修改验证、再定下一步。

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/skills-repo/issue-system/agent-loop-ops/SKILL.md › Agent Loop 执行层操作（Issue 5.7 建成 2026-08-03） > 对话指定入口 SOP（C1/C2，5.38 CE 段落地）（第 260–266 行）
   **check 脚本模板**：按 req.acceptance 逐条写 grep/test 断言（设计 §6.5：至少一条非 echo 的真实断言， 纯 `exit 0`/`echo PASS` 会被引擎加载期拒绝）；引擎另独立核对 expect_files。 **锁死规格任务转写（C1 变体，8/18 实测）**：Leo 给已锁死的交接规格三件套（需求定稿+需求设计+交接规格）时——规格已含全部拍板项，**编排者兼任 owner 拆任务，不改写规格内容**： - worker-input = 角色定位 + 三份文档路径指针（先完整读完再动手，规格以交接规格为准）+ 本阶段范围（**直接引用设
2. /Users/wangjunjie/Desktop/claude/skills-repo/issue-system/agent-loop-ops/SKILL.md › Agent Loop 执行层操作（Issue 5.7 建成 2026-08-03） > Pitfalls（实测踩过的）（第 568–568 行）
   72. **v3 任务启动前完备性三查（8/30 hermes-M2/L4 入口检查实证）**：新任务（尤其 hermes-* 结构化稿）投引擎前必查三处，缺一就跑一半卡/白跑：①**files 白名单 vs worker 新建文件**——owner_prompt 里提到会产出的新文件（如 `shadow_intents.jsonl`、`ledger/*.json`、scenarios 落盘）必须已进白名单或 .gitignore/guard_exempt；路径未定（owner 拆解才定）的要在 owner 拆完、worker 拉前补，不能等 worker 写完被 quarantine 才发现