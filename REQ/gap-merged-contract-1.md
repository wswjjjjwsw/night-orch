# 补 1 段的 5 个 issue 执行契约

## 需求

本批 5 个 issue 在 issues.csv 里都没有执行契约，react 选不到它们。
为每个 issue 写一份 `react/contracts/<编号>.json`，内容必须**来自 issue 原文**，不要凭空编：

- `react/contracts/1.13.json`：补 issue 1.13 的执行契约：测试 daily_stock_analysis 并借鉴（LLM自动分析编排）
- `react/contracts/1.16.json`：补 issue 1.16 的执行契约：challenger 盘中调用机制（极端偏离剧本→通知→自动拉起→调整→全量分析
- `react/contracts/1.21.json`：补 issue 1.21 的执行契约：编排层代码化(orchestrator.py接管流程、编排者转监督者)
- `react/contracts/1.26.json`：补 issue 1.26 的执行契约：Bull/Bear 回合结构 v3（执行草案参数卡+参数核验+参数分歧表）
- `react/contracts/1.28.json`：补 issue 1.28 的执行契约：审计体系整改·P4 校准反馈注入（第三批·待做·检查点2026-09-30）

每个契约至少要有：repo（真实存在、且是这条 issue 该改的仓库）、outputs（具体产物路径）、
acceptance（≥3 条、每条能机械验证，写清「改成什么样算过」）。

## 为什么合成一批

原来是 5 条独立单子排 61 轮。同一批 issue 属于同一段工作，一轮写完更省，也不会互相抢同一批文件。

## 出处

- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/issues/issues.csv`

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/本地LLM体系设计/60-重写稿-一致性检查.md › 60 · 重写稿 · 结论级一致性检查 > 1. 会让施工做错方向的（逐条展开） > ★4 冻结契约（`FROZEN.json`）与执行顺序不能同时为真（第 101–104 行）
   - ⑧8.2.2：`"artifacts": { "type":"array", "minItems": 12, "maxItems": 12, … }`、「**12 个环节的** `ledger.stages[N].gate.submitted` **全为 true 才准冻结**」、「漏一个环节即拒冻 —— 少一个环节的产物，"通篇"两个字就不成立」；⑦7-1 的验收同款（`FROZEN.json.artifacts | length == 12`） - ⑨9.1.2 流程图：`S7["⑦ 施工清单<br/>八环节全部收工"] --> FZ["lib.py freeze → FROZEN.j
2. /Users/wangjunjie/Desktop/claude/skills-repo/issue-system/agent-loop-ops/SKILL.md › Agent Loop 执行层操作（Issue 5.7 建成 2026-08-03） > Pitfalls（实测踩过的）（第 482–484 行）
   Hermes）。排查顺序纪律：worker exit 143 + 空输出 → 先查 errors.log 该时段的 FK/锁错误 + state.db 该 session 是否存在，再怀疑额度燃尽。 35. **引擎校验门合入会立即拒绝旧格式任务（8/5 impD 实证）**：impCE 落地 E 需求门（issue- 前缀 req 五字段必填）后，所有既有 issue-* 旧转写（impD/F/G/K/p1 等，无 req 段）加载期 SystemExit 被拒——**这是设计预期不是 bug**（impCE 报告遗留 #1 已预告：「下次转写/运行前必须补 req，否则加载期拒绝」）。修法


## 来源材料（queue 声明的本机文件，已截断）

### 来源：/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/issues/issues.csv
﻿编号,领域,标题,优先级,类型,状态,责任人,创建日期,完成期限,最后更新,来源,设计文档路径,摘要
2.1.1,调教,路由表从 soul.md 删除,P0,一次,closed,Claude,2026-07-28,,2026-07-28,系统调教,,description matching已覆盖技能加载。删了省~80行
2.1.2,调教,First Principles + Core Values 合并,P0,一次,closed,Claude,2026-07-28,,2026-07-28,系统调教,,两套价值观体系重叠不对齐。合并为优先级表P0-P2共8条
2.1.3,调教,Insight Over Accuracy 冗余删除,P0,一次,closed,Claude,2026-07-28,,2026-07-28,系统调教,,跟Insight Protocol重复。删除冗余段
2.1.4,调教,Mid-Execution Pause 冗余删除,P0,一次,closed,Claude,2026-07-28,,2026-07-28,系统调教,,跟Phase4的pause指令重复。删除
2.1.5,调教,Phase 0.5残骸清除+Efficiency Valve矛盾修复,P0,一次,closed,Claude,2026-07-28,,2026-07-28,系统调教,,3处Phase0.5引用+Efficiency Valve隐含包含它。一次清完
2.1.6,调教,FRAMING路径修复,P0,一次,closed,Claude,2026-07-28,,2026-07-28,系统调教,,FRAMING路径让Phase0跑在Meta Checklist之前。改成先Meta再Phase0
2.1.7,调教,soul职责分离+agent注入方式变更,P0,一次,closed,Claude,2026-07-28,,2026-07-28,系统调教,,identity:→soul:+prompt:。soul只做约束identity只做角色
2.1.8,调教,stock.soul.md+stock-analyst.soul.md落地,P0,一次,closed,Claude,2026-07-28,,2026-08-03,系统调教,,souls/目录为旧中间态。统一整改后：约束层合并为~/.hermes/profiles/stock-worker/SOUL.md（66行纯约束，hermes -p stock-worker自动注入），souls/已删；子Agent角色走identities/xxx.md（prompt显式读）。注入机制见分析機関/ENTRY.md第4条。2026-08-03 Leo指出摘要过期，已更新
2.1.9,调教,stock-worker/SOUL.md精简,P0,一次,closed,Claude,2026-07-28,,2026-07-28,系统调教,,从32行精简为加载器。修复过时路径引用
2.1.10,调教,soul.md 膨胀监控,P2,一次,closed,Claude,2026-07-30,,2026-07-30,持续关注,,当前280行。红线300行。安全
2.2.1,调教,Meta Checklist第5问,P0,一次,closed,Claude,2026-07-28,,2026-07-28,系统调教,,What would disprove my current assumption?对抗确认偏误
2.2.2,调教,Meta Checklist第6问+Failure Condition,P0,一次,closed,Claude,2026-07-28,,2026-07-28,系统调教,,"全局反问""即将改的东西影响什么已有系统""。A/B验证有效"
2.3.1,调教,ROADMAP-SKILLS.md定稿,P0,一次,closed,Claude,2026-07-28,,2026-07-28,系统调教,,8个缺失能力清单(S1-S8)。P0：来源自检/能力边界/不确定性校准
2.3.2,调教,parallel-execute skill,P0,一次,closed,Claude,2026-07-29,,2026-07-29,系统调教,,解决全量辩论编排者sleep60-90秒空转。delegate_task阻塞不需要sleep
2.3.3,调教,ECC引导,P0,一次,closed,Claude,2026-07-29,,2026-07-29,系统调教,,Anti-Lazy Directives加ECC skill检查。A/B验证有效
2.3.4,调教,network-probe skill,P0,一次,closed,Claude,2026-07-29,,2026-07-29,系统调教,,按数据类型选国内源。国际源探测7897端口
2.3.5,调教,S1 来源自检skill落地,P1,一次,closed,Claude,2026-07-29,2026-08-07,2026-07-30,Desktop对比+ROADMAP,,"输出数据性论断后append来源标记，找不到标""基于推理""。触发：含数字/趋势/指标判断。加来源可能涨输出长度需A/B验证 ✅2026-08-04落地：skill source-self-verification（~/.hermes/skills/hermes/），触发=数据性论断，来源三级标记（工具/上文/推理）"
2.3.6,调教,S2 能力边界声明skill落地,P0,一次,closed,Claude,2026-07-28,2026-08-07,2026-07-30,边界反思,,接手任务时主动声明局限（不熟悉技术栈/没读过的系统/超能力），需要时拉其他agent。触发：Entry Gate分类后 ✅2026-08-04落地：skill competence-boundary（能力边界声明，声明必带补救动作）
2.3.7,调教,S3 不确定性校准skill,P0,一次,closed,Claude,2026-08-01,2026-08-07,2026-08-01,ROADMAP,,判断输出三层校准：有数据支撑→确定级；推测级标注不确定度；说明为什么确定。触发：输出判断性结论 ✅2026-08-04落地：skill uncertainty-calibration（三层校准：确定级/推测级标注，语气必须不同）
2.3.8,调教,S4 变更影响扫描skill,P1,一次,closed,Claude,2026-08-01,2026-08-07,2026-08-01,ROADMAP,,改文件前搜索被谁引用、列出上下游、影响面超预期暂停报告。触发：任何write/edit前。验证是否拖慢写文件 ✅2026-08-04落地：skill change-impact-scan（改文件前grep引用方，影响面>3文件暂停报告，含性能guard防拖慢）
2.3.9,调教,S5 决策日志skill,P1,一次,closed,Claude,2026-08-01,2026-08-07,2026-08-01,ROADMAP,,重大判断后写结构化记录（背景/依据/判断/检查点）。触发：真金白银/架构/重要决策。需定存储位置和格式 ✅2026-08-04落地：skill decision-log（存~/Desktop/claude/decision-log.md，结构化四段，检查点到期提醒重审）
2.3.10,调教,S6 会话延续skill,P1,一次,closed,Claude,2026-08-01,2026-08-07,2026-08-01,ROADMAP,,新会话启动检查~/.hermes/session-trail/待处理记录，加载摘要续上。需建目录结构和读写协议 ✅2026-08-04落地：skill session-continuity（~/.hermes/session-trail/目录已建，未完成工作续接协议）
2.3.11,调教,S7 反向思维检查skill,P1,一次,closed,Claude,2026-08-01,2026-08-07,2026-08-01,ROADMAP,,"给最终建议前追加反方段落——""什么情况下我的判断是错的""。触发：投资/架构/重大建议。区别于Meta Checklist第4问（那是""想""，这是""写""） ✅2026-08-04落地：skill contrarian-check（~/.hermes/skills/hermes/），触发=最终建议前，写具体反方条件（禁""市场有风险""式空话）"
2.3.12,调教,S8 技能自检skill,P1,一次,closed,Claude,2026-08-01,2026-08-07,2026-08-01,ROADMAP,,复杂任务完成后复盘：加载了哪些skill、哪个有用、有没有该加载没加载的。触发：耗时>30s任务 ✅2026-08-04落地：skill skill-self-audit（复杂任务后三问自检，skill有问题立即patch）
2.3.13,调教,parallel-execute全量辩论验证,P1,一次,queued,Claude,2026-07-29,2026-08-07,2026-07-30,A/B测试分析,待出,skill已写未验证。上次MiniMax全量辩论16分钟有~3分钟空转。delegate_task阻塞不需要sleep。用全量辩论验证
2.3.14,调教,network-probe skill 实测,P1,一次,queued,Claude,2026-07-29,2026-08-07,2026-07-30,网络封禁问题,待出,skill已建引用已更新。需要国际数据场景自然验证
2.3.15,调教,ECC skill 主动加载,P0,一次,closed,Claude,2026-07-29,2026-08-07,2026-07-30,用户指出,,ecc-claude有185个skill基本不碰。ECC引导行已验证两个场景，需扩大到主动加载机制。8/2 Hermes活体样本确诊：honor system+memory提醒全失效，弱描述列表是噪音海洋。设计方向：hook式强制注入（ponytail的UserPromptSubmit钩子模式即活案例，同日已装进Hermes）——少而强的触发注入>304条弱描述。当晚直接实施顶层4个hook强制注入（无悔部分，抄ponytail钩子模式）+同晚出重复/死技能清单；中层待早审。2.7.3的行为有效性系于此 ✅2026-08-04核实关账：hook强制注入已落地——~/.hermes/hooks/domain-router.py(pre_llm_call，Leo 8/2定稿，代码/网络/issue/配置四域路由)，config.yaml L192已挂载
2.4.1,调教,Hermes 用 TaskCreate 做任务追踪,P0,一次,closed,Claude,2026-07-30,,2026-07-30,Desktop对比,,"已修：soul.md Phase 2 添加""Use TaskCreate tool for task tracking"""
2.4.2,调教,Hermes 安全/伦理底线层,P2,一次,搁置,Claude,2026-07-29,,2026-08-23,Desktop对比,,当前场景用不到。将来扩展tutor时再补 [搁置:没什么价值] [搁置待处理]
2.5.1,调教,AI自我认知：USER.md统一身份文档,P0,一次,closed,Hermes,2026-07-30,2026-07-31,2026-07-30,用户,,创建~/Desktop/claude/USER.md让所有AI系统了解用户身份（Leo王俊杰，ENTP，领域分工），后续需在Hermes soul中添加自我认知逻辑 ✅2026-08-04落地：~/Desktop/claude/USER.md 已建（身份/交易者/领域分工/偏好/红线），各AI系统读此文件即获统一认知
2.6.1,调教,issue到AB测试管道+测试白皮书,P1,一次,closed,Claude,2026-07-30,2026-08-07,2026-08-14,用户,待出（worker自出）,从issue直接搭建AB测试流程。写issue测试白皮书覆盖各种Hermes调教测试场景 ✅2026-08-14 DSH loop 执行完成，产出 notes/2.6.1-AB测试管道设计.md
2.6.2,调教,搭建面向issue的AB测试平台,P1,一次,closed,Claude,2026-07-30,2026-08-14,2026-08-14,用户,依赖 2.6.1 输出,基于issues.csv的自动化AB测试框架。跑验证时自动读取issue列表并执行测试方案 ✅2026-08-14 deepseek-loop 执行完成，产出 deepseek-loop/run-262/ab_platform.py + acceptance-report.md 2026-08-15 返工修订（补exec自动化/对齐A.3）后 owner 二次验收 PASS（eval-4）
2.7.1,调教,Issue管理制度落地,P0,一次,closed,Claude,2026-07-29,,2026-07-29,系统调教,,issues.csv + README。统一编号分类标签
2.7.2,调教,AI Agent操作日志,P2,一次,closed,Claude,2026-07-30,2026-08-07,2026-07-30,用户,,"记录Hermes自行解决的问题（不经过issue的快速修补）。承接""你自己解决了什么""的追溯需求 ✅2026-08-04落地：ops-log.md+SOUL.md操作日志常驻规则（仿想法捕获模式，自解决事项一行追溯）"
2.7.3,调教,Hermes issue技能整合+范式移植,P1,一次,closed,Claude,2026-08-02,2026-08-02,Hermes白天执行：新建issue-system技能、归档旧三个到skills-archive/2026-08-02/、soul追加捕获常驻规则(279行)、建decisions.md骨架、gateway重启。冒烟待新会话验证,Claude审计+Leo问,,Hermes现存三个重叠issue技能（issue-system-ops/issue-management/personal-issue-system），其中issue-management还是OPEN.md废弃旧制式（4.1已迁CSV）；三者均缺8/2锁定范式（捕获常驻规则/当场问/当场简测/夜间衔接/decisions机制）。方案：三合一新SKILL.md+soul加捕获常驻规则+归档旧技能+冒烟验证，见nightly/proposals/2026-08-02_2.7.3.md。当晚worker安装
2.6.3,调教,Hermes skill加载与利用率实测,P1,一次,closed,Claude,2026-08-02,2026-08-08,2026-08-02,Leo问,,"Hermes有大量skill（含三个issue技能）但行为上像从没加载过——issue系统运转崩掉根因可能在此。测试协议：①行为探针：给命中特定skill触发条件的任务（issue操作/记一下""捕获/网络受限场景），查输出有无skill指纹②查Hermes有无skill加载日志/事件③负对照：给不命中任何skill的任务。产出实测报告（issues/notes/2.6.3-skill实测.md）；若证实没用上→对策走主动加载机制（关联2.3.15），2.7.3迁移效果据此重估。2.7.3完成后执行。8/2 Hermes活体样本已先确诊根因：该session只加载1个skill，该加载未加载4个（network-probe裸连超时60s/soul-maintenance/hermes-agent/归档前未读旧skill）；根因=304条×57字符截断描述的路由噪音+honor system加载（memory提醒也失效）。实测重点转为：新会话里skill_view('issue-system')是否自发触发（Leo明早新会话验）；不触发→2.7.3行为层面重估，解法=2.3.15"" ✅2026-08-04实测关账：三层探针(request_dump注入/session DB调用指纹/活体样本)。强匹配skill主动加载且深度用；弱触发honor system失效(本次issue操作0次加载issue技能)；对策=2.3.15 domain-router hook已落地。报告issues/notes/2.6.3-skill实测.md"
2.8.1,调教,如何把重任务放在半夜自动执行,P1,一次,closed,Claude,2026-08-01,2026-08-08,2026-08-01,用户,,研究把重任务（全量辩论/深度分析等耗时耗token）安排在半夜自动执行。复用4.3的cron基建。第一步：调研现有定时机制（cc-connect cron/系统cron）设计夜间执行方案 ✅2026-08-04关账：答案已实证运转——loop v2(cron 22:10→loops/nightly-issues/LOOP.md契约→loop.py状态机execute/check/merge)，今晚批量执行1.12/1.13/5.x/1.14验证。见loop/DESIGN.md
2.8.2,调教,prompt优化（去掉巨大重复头部）,P1,一次,queued,Claude,2026-08-01,2026-08-08,2026-08-01,用户,待出,用户问qwen得到的反馈：prompt每次调用都带一个巨大的重复头部导致token消耗很大。真实需求：砍掉固定重复开销省token。第一步：定位重复头在哪（Hermes/各agent注入prompt）、量化占用、设计去重方案 ✅2026-08-04夜间量化完成：头部~10-12K token/次，根因是qwen链路无prefix cache而非Hermes重复，方案A(开缓存验证)→B(裁skill索引)优先，详见notes/2.8.2-重复头部量化报告.md，待Leo定方案
2.8.5,调教,夜间执行8/1返工复验,P1,一次,closed,Hermes,2026-08-02,2026-08-03,2026-08-02,Leo指示,,Leo直觉昨晚执行有没落地的——有据：8/1日志4条全✅但queue.md状态标记至今空白（收尾步没执行）。任务=复验非重跑：4条逐一对照当前文件实况（标记/编排者prompt是否部署/1.3的workflow+cron改动是否生效/2.8.3规范状态是否落档），列半成品清单→重做修复→回写queue标记。当晚执行 ✅