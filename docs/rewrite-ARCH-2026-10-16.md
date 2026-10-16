# 十二环节外层编排 + 逻辑树内核 —— Python 重写·架构设计 + 任务分解

> 落点：`macmini:~/night/orch/docs/rewrite-ARCH-2026-10-16.md`
> 作者：架构师（高见远）· 2026-10-16 · **修订 v3** · 性质：**设计稿（只读产出，未写一行代码）**
>
> ## ★ 任务定性（Leo 亲口，最高口径）
> > 「**我要你做的是 shell 脚本重构，没要你质疑我所有的设计**」
> > 「**我的逻辑树已经是通的了，不需要再重新质疑我的逻辑树**」
>
> ⇒ 本任务 = **用 Python 替换 shell 承载的执行逻辑**（条件/循环/函数/状态机/字符串处理/参数解析/带结果判断的调用/错误处理/退出码，一律 Python；shell 只留零逻辑启动器）。
> - **系统层设计**（环节划分、LLAAT 集成、救火/介入/仲裁、role 制、四契约、节点字段与状态机、预算）**一律以 Leo 既有决策为准，本设计一个字不改**。
> - **代码层设计**（YAML + 编排器 + 统一执行器接口 + 模块划分 + 任务分解）是架构师的活。
> - v1 稿三处与 Leo 设计冲突，v2/v3 已全部撤销：①「不依赖 LLAAT」②「救火移出主链」③「中段各环节各一棵树」。
>
> **真源与口径**：系统层以 **Leo 决策原话**为准 > 设计文档（`76` 内核 / `60-探索系统改造/_rewrite/` 外层）> 现状代码（只作"实现到什么程度"参照）。现状代码只作"重写后要验证的基线"，**不作为改设计的理由**。

---

## ★ 修订记录

### v1 → v2（2026-10-16，按 Leo 第一轮裁定）

| # | v1（错/缺） | v2 修订 | 依据（Leo 原话） |
|---|---|---|---|
| R1 | **D-A：不依赖 LLAAT，直连 pi** | **撤销**。LLAAT 保留为资源层并继续对接：排队 / 并发闸 / 机械判据 / 依赖 / 窗口 | 「LLAAT 有用啊，不用 LLAAT 你怎么转成线性执行？……你不要动我的 LLAAT」 |
| R2 | **N5：救火移出主链，退避重试兜底** | **撤销**。救火**常开、留在主链、无开关**；在"确定失败会致整树倒下"的节点**立即停住**并拉 agent（**直接拉 claude**）；claude **强制 timer**；拉它时**注入 prompt「不要质疑模型能力，从工程学上解决」** | 「自动拉人肯定是常开啊，都不应该设置开关」「禁止 claude 从模型层面来讲问题」 |
| R3 | 中段形态含糊 | **锁定**：−1/0/1/2 单节点；**3–7 合并成一颗逻辑树**（直接产出完整迭代计划）；8/9/10 单节点 | 「方案发散 + 收敛选型应该是合并成一颗逻辑树，然后迭代计划应该是一颗逻辑树，其他节点都是单一节点」 |
| R5 | N8/N12「leo-profile 本轮不实现」 | **更正**：leo-profile **必须接入**（搬到 macmini、pi 走 deepseek）；**prompt 修改视同代码修改，leo-profile 必须介入** | 「这些都要做」 |
| R6 | — | **新增**：手工**断点重跑**（外层 + 内核，**不接受全部重跑**） | 「我能接受最后一个出问题的节点或者几个节点重跑，不接受全部重跑」 |
| R7 | — | **新增**：**pi 侧写 log**（每拍耗时 / 产出 / 工具调用次数 / 失败次数）；40min~1h 单拍 = "该切分"信号 | 「pi 侧要写 log」 |

### v2 → v3（2026-10-16 23:22，按 Leo 第二轮裁定）

| # | v2（错/缺） | v3 修订 | 依据（Leo 原话） |
|---|---|---|---|
| S1 | v2 仍保留"内核跑不起来"的推断性重写理由 | **删除**。现状实测（tree-17 `doc/` 空、900s 超时、verdict 却写"全树皆终态"）**只作事实**与"重写后要验证的基线"，**不构成任何内核设计改动建议** | 「我的逻辑树已经是通的了，不需要再重新质疑我的逻辑树」 |
| S2 | N6「先修链路、bonsai 优先」仍像"模型备选" | **整条删除**（N6 这个问题不存在）。文档中**不得出现**换模型 / qwen / 更强模型 / 模型能力类建议 | 「bonsai 就是我的最终选型……你就只能用 bonsai，别给我想别的，问题不在 bonsai」 |
| S3 | N4 待拍"新根 vs 原地" | **锁定新根**：旧件挪 `_legacy/`，前提 **只挪不删、必须可恢复** | 「目录只要能恢复我就不管，建议你新建」 |
| S4 | T01–T05 中若干项标"预留接口 / 可先用桩 / 本轮不实现" | **全部改本轮实现**：救火 / 介入（拉 claude）/ 仲裁（arb）/ leo-profile 终审 | 「救火、介入、仲裁、leo-profile 终审，这些都要做」 |

### v1 → v3 结构性变化

- 决策表拆成 **「系统层（Leo 锁定，只遵循）」** + **「代码层（我的设计）」** 两栏（§2.1）。
- 新增 **共享叶子包 `common/`**（LLAAT 客户端 / pi 日志 / 时钟）—— 包数 2 → 3（**分层铁律不变**：外层不 import 内核、内核不 import 外层）。
- 新增章节：**§2.10 救火与介入**、**§2.11 仲裁**、**§2.12 断点重跑**、**§2.13 pi 侧日志**、**§2.14 leo-profile 终审**。
- §五 由"12 条待澄清"改为 **两栏：已由 Leo 锁定 / 仍待拍**。

---

## 〇 一页结论

1. **重写对象 = 「十二环节外层编排」+「逻辑树内核」合成的同一套系统** —— 不是单独 `explore3`，也不是单独 `night/tree`。二者是同一系统的外层与内层。
2. **范围**：外层**代码级设计**（YAML 真源 + 编排器 + 统一执行器接口）+ 把外层与内核的 **shell 承载逻辑翻成 Python**。**内核设计不动**（role 制 / 节点字段与状态机 / 四契约 / act 多轮 / 审计 / 预算，一律照 76 + Leo 决策）。
3. **现状（实测，作重写后验证基线，不构成改设计理由）**：
   - 内层 `runs/tree-17-validator`：`doc/` 空目录、两叶子 900s 超时判失败、`verdict.json` 却写"全树皆终态/树活着"。
   - 外层 `~/.pi/agent/turn-log.jsonl` 末条（2026-10-16 21:53）：`stop:error "This operation was aborted"`（第 9 拍熔断）⇒ 91 号"已跑通"结论不成立。
   - ⇒ 这些是**要修的工程现状**，不是**要改的系统设计**。
4. **格式已定**：环节定义 = **YAML**（不是 JSON），理由与代价见 §2.2.1。
5. **架构一句话**：外层是一张 **YAML 流程表**（唯一真源）+ 一个**薄编排器**（算当前环节 → 按形态分派 → 收口 → 推进 → 冻结/交付）；两种形态（`node`/`tree`）通过**同一个「跑一个环节」接口**接入；`tree` 调内层内核；**所有模型调用经 LLAAT 排队转线性**。
6. 代码划分 **3 包（外层/内核/共享叶子）/ 约 32 模块 / 5 个任务**（T01–T05，一条依赖链）。
7. **救火/介入/仲裁/leo-profile 终审/断点重跑/pi 日志 —— 均本轮实现**（非预留、非桩）。

---

## 一 重写范围界定

### 1.1 四层职责（先分清"这是谁的活"）

```
┌──────────────────────────────────────────────────────────────┐
│ 外层 · 编排层（十二环节）                                       │
│   唯一真源 = stages.yaml（环节清单 + 每环节 prompt 引用 + 形态）│
│   职责：算当前环节 → 按 form 分派 → 跑 → 收口 → 推进 → 冻结/交付 │
│   它【不做】：不拼 prompt 正文、不判内容、不管排队               │
├──────────────────────────────────────────────────────────────┤
│ 资源层 · LLAAT（★ 保留并继续对接，Leo 锁定，不重写）             │
│   职责：排队 / 并发闸（同一时刻至多一个 pi）/ 机械判据 / 依赖 / 窗口│
│   它提供"把任务转成线性执行"的能力 —— 执行一律经它               │
├──────────────────────────────────────────────────────────────┤
│ 执行器层 · 「跑一个环节」的两种实现（统一接口）                  │
│   node 执行器：起一个节点跑完（= 一拍：装配→模型→筛→判）        │
│   tree 执行器：起一棵逻辑树（调内核），跑完只回一个结论          │
├──────────────────────────────────────────────────────────────┤
│ 内层 · 逻辑树内核（= 76 那套；★ 设计不动，只翻 Python）          │
│   唯一真源 = role.yaml（role 表）+ prompts/（role_prompt）      │
│   职责：父多轮（plan/spawn/merge）+ 叶子 + 审计 + 判据 + 落盘    │
└──────────────────────────────────────────────────────────────┘
```

★ **唯一真源之间不互相写**：外层不写树内节点；树只回一个"结论/产物"，由外层收。

### 1.2 重写 / 复用 逐项界定

| 层 | 对象 | 判定 | 理由 |
|---|---|---|---|
| **外层·声明** | `explore3/stages.decl.json`（JSON，2438B） | **重写为 YAML** | 格式已定（§2.2.1）；且只声明了 `-1,0,1,2,3` + `delivery[8,9,10]`，**4–7 缺** |
| **外层·编排** | `explore3/stages.sh`（20KB shell） | **重写为 Python** | ★ 违硬规则「shell 只允许零逻辑启动器」：内含 form 分派、retry 计数、墙钟、结清、升级等业务判断 |
| **外层·账本** | `explore3/lib.py`（185KB / 4504 行，25 子命令） | **重写**（保留判据语义，不照搬实现） | 一个 4504 行巨物承担了 prompt 装配 / 判据 / 矩阵 / 成本 / 账本双读；职责必须拆开 |
| **外层·队列** | 设计（63 §1）要求的 `stage-queue` / `stage-node` / `nodes[]` | **新实现（经 LLAAT）** | 现状 `lib.py` 无 `stage-queue`；6 份 `ledger.jsonl` **全无 `nodes` 键** |
| **外层·仲裁** | `arb.sh` + `arb-apply`（60 章 12） | **重写为 Python（本轮实现）** | 冲突裁决链 + 定向回环；Leo：仲裁要做 |
| **外层·点火** | `nightly-explore.sh` + plist | **重写**（改指新编排器；点火壳零逻辑，加锁在 Python `orch/cli.py` 的 `fcntl.flock`） | 现状轮循环（`graph.py`）与环节循环无调度器 |
| **外层·交付壳** | `08-review.sh` / `09-deliver.sh` / `10-fidelity.sh` | **复用薄壳 + 接 leo-profile 终审** | 现状存在但**生产链零调用**；Leo：leo-profile 终审要真接上 |
| **外层·形态分派** | `stages.sh` 的 `stage_form` + `run-stage-tree.sh` | **保留语义，重写实现** | ★ 现状里**唯一照设计落地**的部分（声明驱动 form=node\|tree） |
| **内层·配置** | `tree/role.yaml`（8.4KB） | **复用**（数据不是逻辑） | 照 76 的角色表；**设计不动** |
| **内层·引擎** | `tree/lib/*.py`（16 模块，~6000 行） | **重写**（翻 Python + 按 76 校验；**不改设计**） | 职责混乱 + shell 承载；不是要改设计，是要把正确的设计用 Python 落地 |
| **内层·壳** | `tree/driver.sh` / `rescue.sh` | **重写为 Python** | 同上（shell 含逻辑）；救火**移入主链常开**（撤销 v1 的移出） |
| **内层·相关但不动** | `explore3/graph.py`（LangGraph 轮循环）、`round.sh`、`pi-extensions/` | **本轮不动**（§1.4） | 见下 |
| **共享外部件** | `~/mini/llaat/queue.py`、8091 模型服务、`~/node/bin/pi`、`leo-profile` | **对接，不改其内部** | 外部依赖（§2.7）；LLAAT 是资源层，不重写 |

### 1.3 新根目录（Leo 锁定：新建 + 可恢复）

**新根 `~/night/orch/`**；旧件挪 `_legacy/`（**只挪不删、必须可恢复**）：

```
~/night/orch/                    # ★ 新的系统根
├── stages.yaml                  # 外层唯一真源
├── orch/                        # 外层编排 Python 包
├── kernel/                      # 内层逻辑树内核 Python 包（设计不动，重写实现）
├── common/                      # 共享叶子包：LLAAT 客户端 / pi 日志 / 时钟
├── prompts/                     # 外层各环节 prompt（.md 正文，YAML 只引用）
├── prompts/knowledge/           # l3 知识层
├── bin/orch                     # 零逻辑启动器
├── docs/ · tests/ · runs/ · staging/
└── _legacy/                     # explore3/ 与 tree/ 的旧件（只挪不删，可恢复）
```

> 迁移用 `git mv` / `mv`（保留可恢复）；**不做任何 `rm`**。恢复方式随迁移脚本一并交付。

### 1.4 本轮明确不动（OUT OF SCOPE）

| 对象 | 理由 |
|---|---|
| `explore3/graph.py`（LangGraph 轮循环）/ `round.sh` / `pi-extensions/*.ts` | **轮循环退役**（63 §2.2：环节循环替换轮循环）。`round.sh` 的"起一个 agent"能力被新 node 执行器吸收 |
| 旧 `runs/` / `staging/`（历史数据） | 不迁移，`_legacy/` 只读留档 |
| **LLAAT 内部实现**（`queue.py`） | ★ 保留并对接，**不重写、不改其内部**（Leo：不要动我的 LLAAT） |
| 8091 模型服务 / `pi` CLI | 外部依赖，只作接口。**模型只有 bonsai，无备选** |
| **内核的设计**（role 制 / 节点字段 / 状态机 / 四契约 / act 多轮 / 审计 / 预算） | ★ 照 76 + Leo 决策，**一个字不改设计**（内核对代码只是"翻 Python"） |

---

## 二 架构设计

### 2.1 决策表（系统层 Leo 锁定 / 代码层我的设计）

**A. 系统层 —— Leo 已锁定，本设计只遵循、不改**

| # | 决策 |
|---|---|
| **S1** | **对接 LLAAT**：执行一律经 LLAAT（排队 / 并发闸 / 机械判据 / 依赖 / 窗口）转线性，**不直连 pi**。撤销 v1 的 D-A。 |
| **S2** | **救火 / 介入常开**：主链、无开关；在"确定失败会致整树倒下"的节点**立即停住**并**直接拉 claude**；claude **强制 timer**；拉它时**注入 prompt「不要质疑模型能力，从工程学上解决」**。 |
| **S3** | **形态分工**：−1/0/1/2 单节点；**3–7 合并成一颗逻辑树**（直接产出完整迭代计划）；8/9/10 单节点。语义：0 只给树"初始轮启动方向"；"固化/验证"不在这颗树职责内。 |
| **S4** | **内核设计不动**：role 制 12 旋钮 / 节点字段与状态机 / 四契约（merge/spawn/plan/leaf）/ act=plan\|spawn\|merge 多轮 / 审计 / 预算 —— 照 76。 |
| **S5** | **模型只有 bonsai**（无备选，不存在"换模型"议题）。max_token = bonsai 档位：**32k 安全 / 64k 够呛**；"启动时限制放到最大、后续按 role 分配"；**服务端参数弄到最大**。 |
| **S6** | **leo-profile 终审接入**：搬运到 macmini、**pi 走 deepseek 跑**；**凡涉及 prompt 的修改视同代码修改，leo-profile 必须介入**。 |
| **S7** | **仲裁（arb）实现**（环节间冲突裁决链 + 定向回环，60 章 12）。 |
| **S8** | **断点重跑**：外层与内核**两侧**都要；**不接受全部重跑**。 |
| **S9** | **pi 侧写 log**：每拍耗时 / 产出 / 工具调用次数 / 失败次数。 |

**B. 代码层 —— 架构师设计（可被 Leo 调整）**

| # | 决策 | 理由 |
|---|---|---|
| **D-B** | **模型回吐正文，驱动器落盘**（撤销"模型写文件"） | 依 76 §3.4；doc 90 已自证"模型写文件"通道的四病态（回执写进文件 / 自由起名 / 输入产出混目录 / 模型翻引擎内脏） |
| **D-C** | **一次 act = 一次无状态调用**（+ `--session-id` 续历史），不用 react 自驱 | 依 76 §4.6；自驱循环正是现状熔断 / 0 产物的现场 |
| **D-1** | **统一执行器接口** `StageExecutor.run(spec, ctx) -> StageResult` | 落实 Leo「只看 YAML+prompt 就该知道用哪种形态」 |
| **D-2** | **两层各一份唯一真源 YAML**（外层 stages.yaml / 内核 role.yaml），互不写 | 两层职责不同，各管一件事 |
| **D-3** | **事件溯源账本** `ledger.jsonl`（只增、单源真相，派生视图可重算） | 支撑断点重跑（§2.12）与"编排器只读账本" |

### 2.2 ★ 外层 YAML —— schema + 完整示例

#### 2.2.1 格式决策：YAML（已定）

| 维度 | YAML（选用） | JSON（不用） |
|---|---|---|
| 注释 | 原生 `#` | 不支持 ⇒ 现状被迫用 `"note": [...]` 字符串数组假冒（`stages.decl.json` 已如此） |
| 与内核一致 | 内核 `role.yaml` 已是 YAML ⇒ **全套一种格式，只养一个解析器** | 要维护两套读写 |
| 多行文本 | 块标量 `\|` 原样保留 | 得压成一行带 `\n` 转义 |
| 手写友好 | 少括号引号 | 改字段要数逗号 |

**代价（如实登记）**：YAML 需 `PyYAML`（非 stdlib）；`json` 是零依赖。venv `pip install pyyaml` 即可。**没有别的代价。**

**约定**：YAML 只放**结构与引用**；**prompt 正文留在独立 `.md`**（`prompt: prompts/00-scope.md` 这种引用，**不内嵌正文**）。

#### 2.2.2 schema 字段定义

```yaml
# stages.yaml —— 十二环节编排的唯一真源
version: 1                      # int，schema 版本
meta:                           # 可选：文件级说明（注释的补充；人读）
  note: |
    ...多行说明...
delivery: [8, 9, 10]            # [int]，交付层环节号（不进主推进循环，由编排器尾段串行起）

stages:                         # [StageSpec]，排序即推进顺序
  - n: <int>                    # 环节号（-1 起；排序即推进顺序）
    name: <str>                 # 环节名（如「设计推敲（3–7 合并）」）
    form: node | tree           # ★ 形态（唯一分派依据）
    covers: [<int>, ...]        # ★ v3 新增：本条 stage 吸收的原始环节号（表达"坍缩/合并"）
    prompt: <str>               # L1 骨架文件名（prompts/ 下，相对路径引用）
    artifact: <str>             # 该环节产物文件名（如 07-迭代计划.md）
    gate: <str|null>            # 收口闸子命令名（如 stage-close）；缺省 = 无收口闸
    l3: [<str>, ...]            # 知识层文件（prompts/knowledge/ 下），可空
    tree:                       # ★ 仅 form=tree 时必填
      executor: <str>           # 执行体路径（如 kernel/bin/tree）
      argv: [<str>, ...]        # 参数模板，支持 {input} {run_id} {frame}
      argv_if_frame: [<str>]    # 可选：有 frame 时追加的参数
      input_globs: [<str>, ...] # 喂给树的上游产物 glob
      frame_globs: [<str>, ...] # 可选：大框架 glob
      run_dir: <str>            # 树的 run 目录模板（如 staging/{req_id}/tree-s3）
      produces: <str>           # 树收拢文档的相对路径（如 out/迭代计划.md）
      pending: <str>            # 树的未决清单相对路径（如 out/未决清单.md）
```

**字段与既有件的迁移关系**：

| 本 schema | 既有 `stages.decl.json` | 说明 |
|---|---|---|
| `n` / `name` / `form` / `prompt` / `artifact` / `l3` | 同名 | 逐字沿用，升 YAML |
| `covers` | **新增（v3）** | 表达"其他节点从树坍缩、3–7 合并成一颗树" |
| `gate` | **新增** | 现状收口闸写死在 `stages.sh`；提升为**声明**（数据） |
| `tree.*` | 同名子对象 | 逐字沿用（现状已有 `executor/argv/run_id/run_dir/produces/pending`） |
| `delivery` | 同名数组 | 逐字沿用 |
| — | `note`（假冒注释） | **删除**（YAML 用真注释） |

#### 2.2.3 完整示例 YAML（按 Leo 锁定形态：−1/0/1/2 节点 + 3–7 一颗树 + 8/9/10 节点）

```yaml
# stages.yaml —— 唯一真源（形态分工按 Leo 2026-10-16 裁决）
version: 1
meta:
  note: |
    形态分工（Leo 原话）：
      前段准备（-1/0/1/2）坍缩成单节点；
      中段 3–7（方案发散 + 收敛选型 + 固化 + 覆盖验证 + 迭代计划）
        合并成一颗逻辑树，直接产出完整迭代计划；
      后段检查与交付（8/9/10）为单节点。
    0 问题界定只给树"初始轮启动方向"；"固化/验证"不在这颗树职责内。
    改形态只改 form 一个词；增删环节只增删一条 stages[]。
delivery: [8, 9, 10]

stages:
  # ── 前段 · 准备（坍缩成单节点）────────────────────────────────────
  - n: -1
    name: 入口SOP
    form: node
    covers: [-1]
    prompt: prompts/-1-entry.md
    artifact: ENTRY.md
    gate: entry-check
    l3: []
  - n: 0
    name: 问题界定（仅给树初始轮方向）
    form: node
    covers: [0]
    prompt: prompts/00-scope.md
    artifact: 00-问题界定.md
    gate: stage-close
    l3: []
  - n: 1
    name: 需求结构化
    form: node
    covers: [1]
    prompt: prompts/01-requirements.md
    artifact: 01-需求结构化.md
    gate: stage-close
    l3: []
  - n: 2
    name: 选驱动
    form: node
    covers: [2]
    prompt: prompts/02-drivers.md
    artifact: 02-驱动清单.md
    gate: stage-close
    l3: [打分.md]

  # ── 中段 · 3–7 合并成一颗逻辑树（★ 直接产出完整迭代计划）──────────
  - n: 3
    name: 设计推敲（3–7 合并成一颗树）
    form: tree
    covers: [3, 4, 5, 6, 7]
    prompt: prompts/03-design-tree.md      # 交给树的 role=根 的方法文件
    artifact: 07-迭代计划.md
    gate: stage-close
    l3: [设计.md, 配对.md]
    tree:
      executor: kernel/bin/tree            # 内层逻辑树内核的启动器
      argv: [run, --input, "{input}", --run-id, "{run_id}"]
      argv_if_frame: [--frame, "{frame}"]
      input_globs: ["00-*.md", "01-*.md", "02-*.md"]
      frame_globs: []
      run_dir: staging/{req_id}/tree-s3
      produces: out/迭代计划.md
      pending: out/未决清单.md

  # ── 后段 · 检查（单节点）────────────────────────────────────────
  - n: 8
    name: 通篇审核
    form: node
    covers: [8]
    prompt: prompts/08-review.md
    artifact: review-08.json
    gate: review-gate
    l3: []
  - n: 9
    name: 压缩交付
    form: node
    covers: [9]
    prompt: prompts/09-deliver.md
    artifact: FINAL.md
    gate: deliver-gate
    l3: []
  - n: 10
    name: 忠实性审核
    form: node
    covers: [10]
    prompt: prompts/10-fidelity.md
    artifact: fidelity-10.json
    gate: fidelity-gate
    l3: []
```

> ⚠️ 形态分工已锁定（S3）；**编号表达**（3–7 合并用一个 `n: 3` + `covers:[3,4,5,6,7]`）是代码层选择，见 §五 待拍栏。

### 2.3 Python 编排器（读 YAML → 算当前环节 → 按形态分派 → 收口 → 推进）

```
orch.cli.main
  └─ Decl.load(stages.yaml)  → [StageSpec]（加载即校验，非法 raise）
        ├─ Ledger.load(staging/<req_id>/ledger.jsonl)   ← 唯一真相（只增事件流）
        └─ Orchestrator.run(req_id):
             N = min{ n ∈ 环节域 | ledger[stages][n].status != verified }
             while N <= 末号:
               spec = decl[N]
               ex   = Executor.dispatch(spec.form)        # ★ 唯一分派点
               res  = ex.run(spec, ctx)                    # ★ 同一个接口
               case res.status:
                 ok      → Ledger.record(N, verified, res.artifact) ; N++
                 rework  → 收口闸 rc=1 ⇒ 打回本环节（不推进 N）
                 env     → 退避重试；判定"整树倒下"⇒ 触发救火（常开，§2.10）
                 abort   → 判"整树倒下"⇒ 立即停住 + 拉 claude（§2.10）；否则 exit 4
             → 冻结：全环节 verified ⇒ freeze ⇒ 尾段串行起 delivery 三壳（08→09→10，接 leo-profile）
```

**编排器职责边界（写死，多一条都不要）**：

| 它做 | 它不做 |
|---|---|
| 读 YAML，算当前环节 N | ✗ 不拼 prompt 正文（→ 执行器 / `promptasm`） |
| 按 `spec.form` 分派执行器 | ✗ 不判内容好不好（→ 闸 / LLAAT 机械判据 / leo-profile） |
| 读 `ledger.jsonl` 算 N | ✗ 不管排队（→ LLAAT） |
| 写 `stage_submit` 事件、推进 N | ✗ 不自己裁决回边（裁决落 `ledger`，由 N 重算自然回退） |
| 撞墙时按退出码分类、触发救火 | ✗ 不含任何阈值字面值（阈值从 YAML / env 读） |

### 2.4 ★ 统一接口：「跑一个环节」

两种形态通过**同一个抽象**接入 —— 编排器只认接口，不认形态：

```python
# orch/executor.py
class StageResult:              # 统一返回
    status: str                 # "ok" | "rework" | "env" | "abort"
    artifact: str | None        # 产物路径（ok 时非空）
    exit_class: str             # 完成 | 判据不过 | 形状不合 | 超时 | 环境
    notes: str                  # 人读一句
    receipts: list              # 账（可空）

class StageExecutor(Protocol):  # ★ 统一接口
    def run(self, spec: StageSpec, ctx: StageContext) -> StageResult: ...

class NodeExecutor:             # form=node：起一个节点跑完（= 一拍）
    def run(...): 装配prompt(≤4000字) → 经 LLAAT 调模型 → 筛(typebox) → 判(闸) → StageResult

class TreeExecutor:             # form=tree：起一棵逻辑树，跑完只回一个结论
    def run(...): 取 input_globs → 组 argv → 起内核(bin/tree) → 读 produces/pending → StageResult
```

★ **为什么统一接口是设计核心**：Leo 的判据「只看 YAML + prompt 就该知道用哪种形态、是什么任务」—— 落成代码就是**一个 `dispatch(form)` + 一个 `StageExecutor` 协议**。加一种形态 = 加一个实现类，**编排器一行不改**。

### 2.5 内核模块划分（★ 内核「设计」不动，只翻 Python；模块划分是我职责）

```
kernel/                                # ★ 内层包（= 76 那套设计，只翻 Python）
├── config.py    # role 表加载/校验；effective(role,act)；apply_overrides
├── nodes.py     # 节点 20 字段表 + 状态机 + 批次口径（纯数据，零 IO）
├── store.py     # 树真源：state.json 读/写 + jsonl 追加
├── contract.py  # 四种输出契约（merge/spawn/plan/leaf）形状 + 越权判定
├── gates.py     # 五道硬闸 + violations 记账
├── judge.py     # 机械判据（chars_min/chars_max/json_keys）+ exit_class 五值
├── prompts.py   # 组装：role_prompt + context + 契约段（ctx_budget 只在这里用）
├── llm.py       # ★ 唯一会起 pi 进程的地方：经 LLAAT 取执行权 → 起 pi → 取回 text+usage
├── session.py   # pi 会话：session_id 规则、models.json/settings.json 铺设、历史读数
├── acts.py      # 四种 act 的「产出 → 落树」处理器
├── engine.py    # 调度主循环（挑节点 → 跑 act → 落树 → 心跳）
├── audit.py     # 审计枝（代码挂）+ 全量终审 + D10 结构快照审查
├── rescue.py    # ★ v3 新增：树级救火（常开）—— 判"整树倒下"→ 停住 → 拉 claude + timer
├── land.py      # 正文落盘 doc/<id>.md + 交付物 out/
├── report.py    # 交付物：未决清单 / run 日志 / verdict / 单价表
├── recover.py   # 启动 reconcile（只做一次）
├── cli.py       # 树入口：被 TreeExecutor 以 bin/tree 调起
└── __init__.py
```

职责与接口详见 `docs/class-diagram.mermaid`。**每个模块一个职责，接口逐字固定**（跨模块调用只走本节列出的方法名）。

### 2.6 进程模型

```
[人 / launchd / 手工]
   │  bin/orch run --req-id <id> [--max-stages N] [--dry-run]
   ▼
orch.cli（Python，单进程）           ← 编排层
   ├─ 读 stages.yaml
   ├─ while 未走完:
   │    dispatch(form):
   │      node → 提交 LLAAT → 取执行权 → 起一次 pi（串行）      ← 一拍
   │      tree → 起 kernel/bin/tree（子进程）                    ← 内核自己是一个完整进程
   │                        └─ 内核内部：每次 act 也经 LLAAT → 起 pi（串行）
   └─ 尾段：串行起 08/09/10 三壳（接 leo-profile）→ 落 FINAL.md
```

- **编排器 = 一个前台进程**（不后台常驻、不 daemon）。退出即结束。
- **同一时刻至多一个 `pi`** —— 由 **LLAAT 并发闸**保证（外层与内核共用同一个资源层）。
- **内核是一个子进程**（`bin/tree`），编排器不 import 内核内部模块 ⇒ **内外分层在进程级也成立**。
- **救火在主链内**（不是 fork 出去的外挂）：判"整树倒下"⇒ 在原地停住并拉 claude（§2.10）。

### 2.7 与 LLAAT / pi / 8091 接口

| 接口 | 约定 |
|---|---|
| **LLAAT**（★ 保留并继续对接，S1） | 资源层，提供**排队 / 并发闸 / 机械判据 / 依赖 / 窗口**，把任务**转成线性执行**。外层每次 node、内核每次 act 都以 **task 形式提交 LLAAT**，由 LLAAT 授予执行权（并发闸保证同一时刻至多一个 pi）；执行体起 pi 调 8091，取回 `(text, usage)` 后回报 LLAAT。**不直连 pi**（撤销 v1 D-A）。**端点/协议沿用 LLAAT 现状**（对接时核对 `~/mini/llaat/queue.py` 实际接口），**不重写 LLAAT** |
| **pi** | `~/node/bin/pi`（v1.0.4，node v24.21.0）。非交互 ssh 的 PATH **不含** `$HOME/node/bin` ⇒ 启动器必须先补 PATH。调用模板：`pi -p [--tools <白名单>\|--no-tools] --mode text --thinking <off\|low> --session-id <sid> --model <provider>/<id> "<prompt>"` |
| **8091** | `http://127.0.0.1:8091/v1`，实跑 `bonsai2-27b-mlx-2bit`（**服务端参数弄到最大**：`--max-tokens 32768` 为 bonsai 安全档、64k 够呛；`--chat-template-args {enable_thinking:true, reasoning_effort:low, preserve_thinking:false}`；`--no-prefix-cache`）。**单卡互斥、并发=1** |
| **pi 配置面** | 每 run 建 `<run>/pi-agent/`（隔离）：写 `models.json`（provider `bonsai`，baseUrl 8091，model=bonsai2-27b-mlx-2bit，`compat.thinkingFormat: "qwen-chat-template"`）+ `settings.json`（`{"compaction":{"enabled":false}}`）。**绝不落 `~/.pi/agent`**（那是生产目录） |
| **thinking 分档** | `none → --thinking off`；`low/medium → --thinking low`（本地模板无 medium 分支） |
| **max_token** | **只有 bonsai 档位**：32k 安全 / 64k 够呛。"启动时限制放到最大、后续任务给多少按 role 分配"（S5）。**无模型备选** |
| **leo-profile** | 交付层 ⑧⑩ 的判者 + prompt 改动的审核者（外部 agent，pi 走 deepseek）；**本轮必须真接上**（§2.14） |

### 2.8 数据落盘格式

**外层**（`staging/<req_id>/`）：

```
staging/<req_id>/
├── ledger.jsonl         ★ 唯一真相：只增事件流（stage_submit / node / queue_degraded / redo / rescue / …）
├── ledger.json          ← 派生视图，由代码重算（人读）
├── ENTRY.md             ← 派生视图（-1 产物）
├── 00-问题界定.md · 01-需求结构化.md · 02-驱动清单.md   前段各环节产物
├── tree-s3/             ← form=tree 环节的内核 run 目录（内核自己的格式，见下）
├── 07-迭代计划.md        ← 3–7 合并树的产物（由 tree-s3/out/迭代计划.md 收口而来）
├── review-08.json / FINAL.md / claims.jsonl / fidelity-10.json   交付层产物
├── 扣分项.md            ← 派生视图（"机器替我拍板"清单）
├── rescue.jsonl         ← 救火/介入账（何时停住、拉了谁、timer 心跳）
├── pi-log.jsonl         ← ★ v3 新增：pi 侧日志（每拍耗时/产出/工具调用/失败数）
├── redo.jsonl / arbitration.jsonl / decisions.jsonl / conflicts.jsonl / options.jsonl
└── history/<stage>-rev<N>.md          重干前归档
```

**内核**（`staging/<req_id>/tree-s3/`，即内核的 `<run_dir>`）：

```
tree-s3/
├── input/              输入副本（input_globs 的产物 + frame）
├── state.json          树真源快照（nodes: {id: {20 字段}}），每轮刷新
├── heartbeat/round-<n>.json   每轮一笔，可回放
├── rounds.jsonl        调用流水（role/act/round/seconds/chars/exit_class/未决数）
├── violations.jsonl    越权/截断/记账
├── audit.jsonl         审计点账
├── pi-log.jsonl        ★ v3 新增：pi 侧日志（每拍耗时/产出/工具调用/失败数）
├── rescue.jsonl        ★ v3 新增：树级救火账
├── doc/<node_id>.md    每个节点正文（驱动器落盘）
├── out/迭代计划.md       ★ produces：收拢后的交付物（回给外层的唯一结论）
├── out/未决清单.md       ★ pending：比输入更短的未决清单
└── verdict.json        内核收工签证
```

★ **只增事件流**：`ledger.jsonl` 只追加、从不改写（读时"后出现覆盖先出现"）。派生视图可重算，**编排器只读 `ledger.jsonl`** ⇒ 天然支持断点重跑（§2.12）。

### 2.9 错误处理与退出码

**两层各自的 exit_class 五值（不变）**：`完成 / 判据不过 / 形状不合 / 超时 / 环境`。

| 类 | 处置 |
|---|---|
| **环境类**（超时/进程崩/8091 不通） | 退避重试 N 次 ⇒ 仍失败 ⇒ 判"是否整树倒下"：是 ⇒ **触发救火（常开，§2.10）**；否 ⇒ **降级**（欠账上冒），**不整树陪葬** |
| **内容类**（判据不过/形状不合） | 该轮不算数（round 回退）⇒ 超上限 ⇒ 父决策 / 降级 |

**进程退出码（外层编排器）**：

```
0  全环节 verified + 冻结 + FINAL.md 落盘（成功）
1  关键环节内容失败 ⇒ 判定"需人"（保留现场，不静默）
2  用法 / 材料错（YAML 读不了、req 目录缺、prompt 缺）
3  环境不可用（LLAAT 不通 / 8091 不通 / pi 起不来）
4  撞墙（墙钟 / 步数上限）⇒ 如实报"未走完"（不强收、不装成功）
```

**内核（`bin/tree`）退出码**：`0` 树终态且 root=完成且有产物；`1` 树终态但 root=失败；`2` 用法/材料；`3` 未收敛；`4` 环境不可用。外层把内核 rc 映射进 `StageResult`（`produces` 存在且非空 ⇒ ok）。

### 2.10 ★ 救火与介入（常开，主链内，无开关）—— S2

**不设计开关**（Leo：自动拉人肯定常开）。位置在**主链内**（不是 fork 出去的外挂）。

```
触发判据（"确定失败会致整树倒下"）：
  - 树：root 的关键 spawn/merge 无法继续、叶子连续失败触顶、环境类重试耗尽
  - 环节：关键环节 env/abort 且重试耗尽
行为：
  1) 立即停住（不再空转重试）
  2) 拉 agent 介入 —— ★ 直接拉 claude
  3) claude 强制 timer：约每 10 分钟检查一次进度，不能无限跑（超时即回收）
  4) 拉它时注入 prompt：「不要质疑模型能力，从工程学上解决」
       （禁止 claude 从模型层面谈问题）
  5) 介入产出回主链继续
落盘：staging/<req>/rescue.jsonl（何时停住 / 拉了谁 / timer 心跳）
模块：kernel/rescue.py（树级）+ orch/rescue.py（环节级）；共用"整树倒下"判定 + claude 拉起+timer 封装（common/）
```

### 2.11 ★ 仲裁（arb）—— S7

- 环节间**冲突裁决链 + 定向回环**（60 章 12）：现状 `arb.sh` + `arb-apply` 已有，**重写为 Python**。
- **本轮必须实现**（Leo：这四件都要做）。
- 模块：`orch/arb.py`；账落 `arbitration.jsonl`。

### 2.12 ★ 断点重跑（外层 + 内核，不接受全部重跑）—— S8

| 侧 | 命令 | 语义 |
|---|---|---|
| 外层 | `bin/orch rerun --req-id R --from <n>` | 从**最后失败 / 指定环节**起重跑；已 `verified` 环节产物**保留** |
| 内核 | `bin/tree resume --run-dir <dir>` | 从 `state.json` 恢复，只重跑**未终态 / 失败节点**，**不整树重跑** |

- 基础：事件溯源账本（§2.8）+ `state.json` + 每轮心跳 ⇒ 天然可断点恢复。
- **铁律**：**不接受全部重跑**（Leo：「我能接受最后一个出问题的节点或者几个节点重跑」）。

### 2.13 ★ pi 侧日志 —— S9

- 每拍记录：**耗时 / 产出字符数 / 工具调用次数 / 失败次数** → `<run>/pi-log.jsonl`（内核与外层 node 同规则）。
- 用途：事后定位。**40min~1h 的单拍 = "该切分"的信号**（记入日志与审计观察项；**不改内核设计**）。
- 模块：`common/pi_log.py`。

### 2.14 ★ leo-profile 终审 —— S6

- leo-profile **搬运到 macmini**，**用 pi 走 deepseek 跑**（外部 agent）。
- 角色：① 交付层 ⑧⑩ 的**判者**；② **凡涉及 prompt 的修改视同代码修改，leo-profile 必须介入**。
- **本轮必须真接上**（不是桩、不是"本轮不实现"）。
- 模块：`orch/leo.py`（调用/收口/记账）。

### 2.15 类图 / 2.16 时序图

- 类图：`docs/class-diagram.mermaid`（含 LLAAT 服务、Rescue、Arb、Leo、pi-log）。
- 时序图：`docs/sequence-diagram.mermaid`；覆盖 ① 编排器主循环（经 LLAAT）② tree 环节内（外层 → 内核 → 父多轮 + 叶子 + 审计 → 回结论）③ 一次 node 环节 + 救火分支。

---

## 三 偏离清单（设计 vs 现状，逐条分类）

> 分类口径：**没实现 / 实现了但错 / 超设计 / 与设计冲突 / ✓实现到位**。本表是"重写要修的工程现状"，**不是改系统设计的理由**。

### 3.1 外层（十二环节）

| # | 设计要求（60/61/62/63） | 现状实现 | 分类 |
|---|---|---|---|
| O1 | 环节定义 = **YAML** 唯一真源 | `stages.decl.json`（JSON）+ `note` 数组假冒注释 | **实现了但错**（格式已定改 YAML） |
| O2 | 环节域 `-1,0-7,8,9,10`（12 个）全声明 | 只声明 `-1,0,1,2,3` + `delivery[8,9,10]`，**4–7 缺** | **没实现** |
| O3 | 编排器 = **薄壳/薄逻辑**（算 N + 分派 + 写账） | `stages.sh`（20KB shell）**内含业务判断**（retry、墙钟、结清、升级、form 分派） | **实现了但错**（违"shell 只允许零逻辑启动器"） |
| O4 | 队列模型 `nodes[]` + `stage-queue`(rc 0/1/2/3) + `stage-node` 写入者（63 §1） | `lib.py` **无 `stage-queue`**；6 份 `ledger.jsonl` **全无 `nodes` 键** | **没实现** |
| O5 | 点火者：`nightly-stages.sh` + plist 改指 + 加锁（63 §2；加锁实现落 Python `orch/cli.py` 的 `fcntl.flock`，因 macOS 无 flock 命令） | 调度指 `nightly-explore.sh` → `graph.py`（**轮**循环，`grep -c stage graph.py` = 0） | **没实现** |
| O6 | 交付层 ⑧⑨⑩ 由编排器尾段串行起 + **leo-profile 终审** | 生产壳**零调用**（只被 `gate-test.sh` 调） | **没实现**（本轮真接） |
| O7 | 单拍钟 = 实测 p90（~300–600s），**不是**超时上限 | `ROUND_TIMEOUT_S=1800`（`round.sh`）/ `2400`（`night-round.sh`）= **超时上限当预期** | **实现了但错**（类别错误） |
| O8 | 冲突裁决链 + 定向回环（60 章 12）：**arb 实现** | `arb.sh` + `arb-apply` 有；**又叠了 `rescue-stage.sh` 救火**（非设计机制） | **部分实现**（v3 归位：arb 保留、救火移入主链常开） |
| O9 | 声明驱动 `form=node\|tree` 分派 | `stages.sh:stage_form` + `run-stage-tree.sh` **已实现** | **✓ 实现了，符设计**（现状唯一照设计落地的部分） |
| O10 | `stage-archive` 的调用者（63 §5.B 全仓无调用者） | 无调用者 | **没实现** |

### 3.2 内层（逻辑树内核 76）

| # | 设计要求 | 现状实现 | 分类 |
|---|---|---|---|
| K1 | §七 经 **LLAAT** 提交（judge 交 LLAAT 机械判据） | 绕过 LLAAT 直连 pi；`submit.py` 挂在弃用接口上（死代码） | **与设计冲突**（v3 归位：按设计重新对接 LLAAT，S1） |
| K2 | §3.4 模型出内容、驱动器落盘 | 模型 `write` 工具落盘 + `blocks/` 引用 + `takeover` | **实现了但错**（投递通道反转） |
| K3 | §〇 内存不是约束（64k 可放心给） | `ctx_budget` 当硬闸，`history+本轮 > budget ⇒ raise` | **与设计冲突**（同一文档自打架） |
| K4 | §4.5/§4.6 一次 act = 一次无状态调用 | 叠加"react 自驱 + loop-breaker 熔断" | **与设计冲突** |
| K5 | §2.2 旋钮⑩ `kind`(text/agent) | 2026-10-15 废止 `kind` | **偏离**（小；随新架构确认） |
| K6 | 设计无 `caps`/tools 项 | 新加 `caps` 顶层段 + `--tools` 白名单 | **超设计** |
| K7 | §3.1 节点 16+4 字段 | 新增 `batch`（第 20 项） | **增补**（多轮批次口径需要，合理但要登记） |
| K8 | §5.5 根结束后 leo-profile 全量终审（N6 回根复活） | 未见 | **没实现**（v3：本轮真接，S6） |
| K9 | §九 交付物 ①–⑤ | `doc/` `out/` `rounds.jsonl` `heartbeat/` `verdict` 结构都在，**但实测 `doc/` 为空** | **实现了但没产物**（作重写后验证基线） |
| K10 | §6.3 启动 reconcile（只查一次在跑节点） | `recover.py` 查 LLAAT `/task/<id>`（挂在**已弃**的 LLAAT 接口上） | **实现了但错**（v3：按 LLAAT 现状重建） |
| K11 | §7.1 并发=1 | `session.py` 用自造文件锁强制串行 | **✓ 实现到位**（v3 归位：并发闸应交给 LLAAT，S1） |
| K12 | §七 thinking 分档 | `THINKING_MAP{none→off, low/medium→low}` + `models.json thinkingFormat` | **✓ 实现到位** |
| K13 | §5.6 D10 形状审查 | `shape_review.py` 有 | **✓ 实现** |

### 3.3 v3 新增（Leo 第二轮要求的项，现状均无）

| # | 要求 | 现状 | 分类 |
|---|---|---|---|
| N-1 | 救火/介入**常开、主链内、无开关**（S2） | 有 `rescue.sh`（在错误位置、带开关语义） | **与设计冲突**（需归位为常开主链） |
| N-2 | **claude 强制 timer** + **注入 prompt「不要质疑模型能力，从工程学上解决」**（S2） | 无 | **没实现** |
| N-3 | **仲裁 arb 实现**（S7） | `arb.sh` 部分有 | **部分实现** |
| N-4 | **断点重跑**（外层 + 内核，不接受全部重跑）（S8） | 无 | **没实现** |
| N-5 | **pi 侧日志**（每拍耗时/产出/工具调用/失败数）（S9） | 无 | **没实现** |
| N-6 | **leo-profile 终审真接**（S6） | 无 | **没实现** |

### 3.4 工程事实（非设计项，但影响重写）

| # | 事实 | 影响 |
|---|---|---|
| E1 | `~/night/tree/` 6000 行改动**全挂在脏工作区**（基线 `df03d4e` 后**零提交**） | 无干净基线，回退困难 ⇒ 新建 `_legacy/` 留档 |
| E2 | `tests/cases-*.py` 是"**冻结面**"（改一个键就翻红） | 测试把现状锁死 ⇒ 重写时**重做**电池，不继承 |
| E3 | 91 号文档三次改口（"归因于外部不可控因素"→"flip_cmd 只吐裸数字"→"已跑通"） | 文档结论不可信；本设计只采信**本地实测** |

---

## 四 任务分解（T01–T05，仅一条依赖链）

> 规则：≤5 个任务；每任务 ≥3 个相关文件；T01 是"项目基础设施"。**救火 / 介入 / 仲裁 / leo-profile 终审 —— 全部本轮实现，无"预留/桩/本轮不实现"。**

### T01 · 项目基础设施 + 外层 YAML 真源 + 声明/账本层 + 共享叶子包
- **建**：`bin/orch`（零逻辑启动器）、`orch/__init__.py`、`orch/cli.py`（骨架）、`stages.yaml`（唯一真源）、`prompts/*.md`（各环节骨架）、`common/{llaat.py, pi_log.py, clock.py}`、`requirements.txt`（`PyYAML`）、`docs/`、`tests/`、`README.md`、`_legacy/` 迁移脚本（**只挪不删、可恢复**）
- **模块**：`orch/decl.py`（读 YAML + 校验 + `StageSpec` + `covers`）、`orch/ledger.py`（append + 派生视图 + 三态读）
- **验收**：`python -m orch.decl stages.yaml` 打印环节域与每环节 form/covers；`ledger` append/读回 round-trip；非法 YAML（缺 form / 缺 tree 子对象）加载即 raise；**LLAAT 客户端可连通性自检**（不直连 pi）
- **依赖**：无 · **优先级**：P0

### T02 · 编排器 + 统一执行器接口 + 单节点执行器 + 收口闸 + 断点重跑
- **建**：`orch/orchestrator.py`、`orch/executor.py`（`StageResult` + `StageExecutor` 协议 + `dispatch`）、`orch/node_exec.py`（**经 LLAAT** 起模型）、`orch/gate.py`、`orch/promptasm.py`（五层装配，≤4000 字）、`orch/rerun.py`（`rerun --from <n>`）
- **验收**：桩 LLAAT 下把 `-1..2` 推到 `verified`；`node` 形态一趟跑通（装配→经 LLAAT→筛→判→落账）；收口闸 rc（0/1/2）；`rerun --from <n>` 保留已 verified 产物、只重跑失败环节（**验证"不全量重跑"**）；`dispatch("tree")` 已接线 `TreeExecutor`（起 `kernel/bin/tree` 子进程、读回 `produces` 收口）；内核未就绪（启动器缺失）时返回明确错误（不静默）
- **依赖**：T01 · **优先级**：P0

### T03 · 逻辑树内核（纯逻辑层，★ 设计不动，只翻 Python）
- **建**：`kernel/{__init__,config,nodes,store,contract,gates,judge,prompts}.py`、`kernel/role.yaml`、`kernel/prompts/*.md`
- **验收**：`role.yaml` 加载即校验 6 role × 11 旋钮 + acts 覆盖；状态机非法迁移被拒；四契约正/负样例；五道硬闸；judge 三键 + 五值 exit_class；`prompts.assemble` 产出含 role_prompt+context+契约段（快照对比，**逐字照 76**）
- **依赖**：T01 · **优先级**：P0

### T04 · 内核引擎 + 模型网关(经 LLAAT) + 审计 + 落盘 + tree 执行器 + 树级救火 + pi 日志
- **建**：`kernel/{llm,session,acts,engine,audit,land,report,recover,rescue,cli}.py`、`kernel/bin/tree`、`orch/tree_exec.py`
- **验收**：离线电池（桩 runner）跑一棵三层树（root plan→spawn→(子 plan/spawn→叶)→merge→收束），审计枝每 3 个挂一次，`doc/` 有产物，`out/`+未决清单+verdict 生成；`llm` 明确**经 LLAAT**取执行权；**树级救火常开**（判"整树倒下"→停住→拉 claude+timer+注入 prompt，可打桩 claude 验证时序）；**`bin/tree resume` 只重跑失败节点**；**`pi-log.jsonl` 每拍四字段落盘**；`tree_exec` 起内核并读回 `produces` → `StageResult`
- **依赖**：T02、T03 · **优先级**：P0

### T05 · 端到端接线 + 点火壳 + 环节级救火/仲裁/leo-profile 终审 + 离线电池 + 真机 smoke + 文档
- **建**：`bin/orch` 最终接线、`nightly-stages.sh`（~15 行；**零逻辑：仅补 PATH + exec**，加锁在 Python `orch/cli.py` 的 `fcntl.flock`）、`orch/{rescue,arb,leo}.py`、`tests/`（离线电池 + smoke 脚本）、`docs/{rewrite-ARCH,class-diagram,sequence-diagram}`、`AGENTS.md`
- **验收**：一条命令真机跑 `-1..3`（**3 是 form=tree**）⇒ `staging/<req>/` 有各环节产物、`07-迭代计划.md` 由内核 `produces` 落成、`ledger.jsonl` 有 `stage_submit`；`rc` 与 `verdict.json` 键齐全；**交付层三壳被尾段串行起且 leo-profile 终审真接**；**环节级救火常开**（判"整树倒下"→拉 claude+timer）；**arb 仲裁链生效**（冲突样例）；`pi-log.jsonl` 齐全
- **依赖**：T04 · **优先级**：P0

**任务依赖图**：

```mermaid
graph LR
  T01[T01 基础设施+YAML+声明/账本+共享叶子] --> T02[T02 编排器+统一接口+node执行器+断点重跑]
  T01 --> T03[T03 内核 纯逻辑层]
  T02 --> T04[T04 内核引擎+LLAAT+审计+落盘+tree执行器+救火+pi日志]
  T03 --> T04
  T04 --> T05[T05 端到端+点火+救火/仲裁/leo终审+smoke+文档]
```

---

## 五 待澄清

### 5.1 已由 Leo 决策锁定（本设计据此执行，无需再拍）

| # | 事项 | 锁定结论 | 依据 |
|---|---|---|---|
| L1 | LLAAT | **保留并继续对接**（排队/并发闸/机械判据/依赖/窗口）；**不直连 pi** | 撤销 v1 D-A |
| L2 | 救火/介入 | **常开、主链、无开关**；**直接拉 claude**；claude **强制 timer**；注入 prompt「不要质疑模型能力，从工程学上解决」 | S2 |
| L3 | 形态分工 | −1/0/1/2 **单节点**；**3–7 合并成一颗树**（产出完整迭代计划）；8/9/10 单节点 | S3 |
| L4 | 内核设计 | **不动**（role 制/节点字段/状态机/四契约/act 多轮/审计/预算，照 76） | S4 |
| L5 | 模型 | **只有 bonsai**；max_token 32k 安全/64k 够呛；启动最大、后续按 role 分配；服务端参数最大 | S5（N6 已删） |
| L6 | leo-profile | **必须真接**：搬 macmini、pi 走 deepseek；**prompt 改动视同代码改动、必须其介入** | S6 |
| L7 | 仲裁 | **arb 实现** | S7 |
| L8 | 断点重跑 | 外层+内核两侧；**不接受全部重跑** | S8 |
| L9 | pi 日志 | 每拍耗时/产出/工具调用/失败数；40min~1h 单拍="该切分"信号 | S9 |
| L10 | 目录 | **新建 `~/night/orch/`**；旧件 `_legacy/`，**只挪不删、可恢复** | S3（目录） |
| L11 | 运行时 | venv；**除 PyYAML 外不引框架** | 前轮 |
| L12 | 叶子工具 | **只读工具**（read/grep/find/ls/bash），写一律回吐（D-B） | 前轮（与 L1 无冲突） |
| L13 | 投递通道 | 模型**回吐正文**、驱动器落盘（撤销模型写文件） | 76 §3.4 |

### 5.2 仍待 Leo 拍（均**不阻塞 T01 开工**，已给默认值，可默认执行）

| # | 事项 | 我的默认（可默认执行） |
|---|---|---|
| P1 | **LLAAT 对接协议/端点**：沿用 `queue.py` 现状 vs 需要小改 | 默认**沿用现状**（对接时核对；不改 LLAAT 内部） |
| P2 | **3–7 合并树的编号表达**：用一个 `n:3` + `covers:[3,4,5,6,7]`，还是保留 n 连续（3..7） | 默认**一个 `n:3` + `covers`**（最省、语义清楚） |
| P3 | **外层 `promptasm` 预算**：沿用"五层 L0..L4 ≤4000 字" | 默认**沿用**，**实测后调**（4000 是预估，未实测） |
| P4 | **leo-profile 具体落位**：macmini 路径 / pi 的 deepseek provider 配置 | 默认按现状 `~/node/bin/pi` + deepseek provider，落位随搬运确定 |
| P5 | **单拍钟取值**：外层单拍预期用时（作"该切分"阈值） | 默认**实测 p90 后写入**（初值 ~300–600s；>40min 判"该切分"） |

> 若上述默认均可接受，则**本轮无阻塞项**，T01 可立即开工。

---

## 六 共享知识（给工程师）

```
- 唯一真源两份：外层 stages.yaml；内层 role.yaml。二者不互相写。
- 只增事件流：ledger.jsonl（外层）/ state.json + *.jsonl（内核）。派生视图可重算，编排器只读 ledger.jsonl。
- 四契约键名逐字：merge{去向/reply/未决/下一批要点/切分目标/uncovered/对审计发现}；
  spawn{children[]}；plan{要点}；leaf{reply/未决/doc}。不许自创字段。
- exit_class 五值：完成 / 判据不过 / 形状不合 / 超时 / 环境。
- 一切模型调用经 LLAAT 转线性（排队 + 并发闸）；同一时刻至多一个 pi。不直连 pi。
- 模型只有 bonsai（bonsai2-27b-mlx-2bit）；max_token 32k 安全 / 64k 够呛。
- thinking 一律 low 或 off（本地模板无 medium 分支）。
- 时间一律 ISO 8601；节点 id 正则 n-<stage>-...；内核节点 id root.c<round>.<n>。
- 分层铁律：外层不 import 内核内部模块（只经 bin/tree 子进程）；内核不 import 外层；二者共用 common/（叶子包）。
- shell 只允许零逻辑启动器（bin/orch、kernel/bin/tree、nightly-stages.sh 仅补 PATH + exec）；加锁/逻辑一律 Python（如进程互斥用 stdlib fcntl.flock，落在 orch/cli.py）。
- 绝不落 ~/.pi/agent（pi 自身生产目录）；pi 配置面一律在 <run>/pi-agent/。
- 关思考是真开关（chat_template_kwargs.enable_thinking 经 thinkingFormat: qwen-chat-template）。
- 救火/介入常开（主链内、无开关）：判"整树倒下"→ 停住 → 拉 claude（强制 timer ~10min + 注入
  prompt「不要质疑模型能力，从工程学上解决」）。
- 断点重跑：外层 rerun --from <n>；内核 resume；只重跑失败节点，绝不全部重跑。
- 每拍落 pi-log.jsonl（耗时/产出/工具调用/失败数）；40min~1h 单拍 = "该切分"信号。
- 凡涉及 prompt 的修改 = 代码修改，leo-profile 必须介入。
```

---

## 七 诚实边界

- 本稿**只读**：mini 上未改一个字节；结论分三类标注（**【实测】**本地跑出的 / **【设计】**引 60/76 原文 / **【我判的】**推断）。
- **实测的**：`runs/tree-17-validator` 空 `doc/` + 900s 超时；`turn-log.jsonl` 末条 error/aborted；`stages.decl.json` 内容；`grep -c stage graph.py` = 0；`lib.py` 无 `stage-queue`；`stages.sh` 的 form 分派存在；8091/pi/venv 现场。
- **现状实测仅作"重写后要验证的基线"**，**不构成任何内核设计改动建议**（内核设计以 76 + Leo 决策为准）。
- **【我判的】（未实测）**：新架构的接口形状、统一执行器抽象、`covers` 字段、单拍钟取值、模块划分 —— 均为**代码层**设计推断，未端到端实测（新系统尚未建成）。
- **未查证**：LLAAT 与本源系统的**具体对接协议/端点**（P1，需核对 `queue.py` 现状）；`promptasm` 4000 字预算是否够（P3）；leo-profile 落位细节（P4）。
- 冲突时口径：**以 Leo 决策原话为准**；其次 76（内核）+ 60（外层）；现状代码只作参照。
- **本稿无"换模型"类建议**（S2 硬约束）。

