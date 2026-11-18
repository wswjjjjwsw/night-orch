# orch —— 十二环节外层编排 + 逻辑树内核（Python 重写）

> 新根 `~/night/orch/`。旧件（`~/night/explore3/`、`~/night/tree/`）保持原位，**一个字不动**。
> 施工规格：`docs/rewrite-ARCH-2026-10-16.md`（架构设计 v3）。

## 这是什么

一个**薄编排器**：读一张 YAML 流程表（唯一真源），算当前环节 → 按形态分派执行器 →
收口 → 推进 → 冻结/交付。两种形态（`node` / `tree`）通过**同一个「跑一个环节」接口**接入。

```
[人 / launchd / 手工]
   ▼
orch.cli（Python，单进程）          ← 编排层
   ├─ 读 stages.yaml
   ├─ while 未走完: dispatch(form):
   │     node → 经 LLAAT 排队 → 取执行权 → 起一次 pi（串行）   ← 一拍
   │     tree → 起 kernel/bin/tree（子进程，内核自己是一个完整进程）
   └─ 尾段：串行起 08/09/10 三壳（接 leo-profile）→ 落 FINAL.md
```

## 目录

```
~/night/orch/
├── src/design_system/   六层纵向架构（详见 docs/ARCHITECTURE-V2.md）
│   ├── contracts/       L0 合同/端口/纯常量
│   ├── infrastructure/  L1 Journal/存储/LLAAT/Claude/进程/配置加载
│   ├── kernel/          L2 逻辑树内核（只依赖 L0）
│   ├── cognition/       L3 认知策略（计划/派发/收束/上下文/审查）
│   ├── orchestration/   L4 设计流程/阶段执行/交付/局部返工
│   └── entrypoints/     L5 CLI/公开合同接入/依赖组装
├── config/              流程/角色/扩展配置
├── prompts/             orchestration（外层） / cognition（树 role）
├── data/req/            运行输入数据
├── tests/               离线电池 + 分层负例
├── tools/               检查器与演练脚本
├── bin/orch  bin/tree   零逻辑启动器
├── docs/                架构与迁移证据
└── requirements.txt     运行时依赖（只 PyYAML + 测试用 pytest）
```

## 逐单覆盖（per-req）

`stages.yaml` 是**全局流程**的唯一真源；`REQ/<req_id>.md` 是**单条需求**的真源。
两者**互不写**：REQ 只覆盖本条需求，绝不回写 `stages.yaml`（`orch/req.py`）。

`REQ/<req_id>.md` 约定：

- **首行** = 模糊需求本体（逐字，无模板）；
- 其后任意处可写**白名单覆盖指令** `KEY=VALUE`（白名单外的 `KEY=VALUE` 一律忽略）：

| 指令 | 取值 | 作用 |
|---|---|---|
| `EXPLORE_ENTRY_SOP` | `on` / `off` | `off` ⇒ 跳过 `-1` 入口 SOP 环节（**不许静默**：ledger 记 `override`，FINAL.md 写明「SOP 未走」） |
| `SKIP_STAGES` | `1,2` | 逐单跳过指定环节号（逗号 / 空格分隔） |

```bash
# 例：REQ/react-loop.md 首行是那句模糊需求，正文写 EXPLORE_ENTRY_SOP=off
bin/orch run --req-id react-loop    # ⇒ 跳过 -1；README/ledger/FINAL 均可见「SOP 未走」
```

环节 `3`（设计树）的 `input_globs` 含 `src-*.md`：交底材料（如 `src-81-*.md` /
`src-89-*.md`）是设计树要细化的对象本体，随上游产物一并喂给树；无 `src-*.md` 的需求
glob 自然为空、无副作用。

## 环境

- Python：`~/night/orch/.venv`（macmini 上为 Python 3.9.6；无 3.11）
- 依赖：只有 `PyYAML`
- LLAAT 端点：`http://127.0.0.1:8903`（可用环境变量 `LLAAT_URL` 覆盖）

```bash
cd ~/night/orch
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

## 用法

```bash
# 打印环节域与每环节 form/covers（唯一真源自检）
PYTHONPATH=src .venv/bin/python3 -m design_system.infrastructure.storage.stages_loader config/stages.yaml

# 经零逻辑启动器
bin/orch decl stages.yaml

# 账本 append/读回 自检
PYTHONPATH=src .venv/bin/python3 -m design_system.infrastructure.journal.stage_ledger selftest

# LLAAT 只读连通性自检（不直连 pi）
PYTHONPATH=src .venv/bin/python3 -m design_system.infrastructure.execution.llaat --stats

# 离线电池
PYTHONPATH=src .venv/bin/python3 -m unittest discover -s tests -v
```

## 硬约束（违反即返工）

1. **禁止用 shell 实现代码功能**：条件/循环/函数/状态机/字符串处理/参数解析/调命令并判结果/
   错误处理与退出码/加锁，一律 Python。shell 只允许零逻辑启动器（`bin/orch`、`kernel/bin/tree`、
   `nightly-stages.sh` 形如 `exec …`）。★ 进程互斥锁用 stdlib `fcntl.flock`，落在 `orch/cli.py`
   （macOS 不自带 util-linux 的 `flock` 命令）。
2. **必须对接 LLAAT**（排队/并发闸/机械判据/依赖/窗口），**不直连 pi**。
3. **模型只有 bonsai**（`bonsai2-27b-mlx-2bit`）；max_token 32k 安全 / 64k 够呛。
4. **只新建，不搬迁**：`~/night/orch/` 是新根；旧件原位不动；`_legacy/` 迁移**只写不跑**。
5. 分层铁律：L0–L5 只能向下依赖；L2–L4 不 import L1 实现（经 L0 端口由 L5 注入）；L4 只经 `bin/tree` 子进程使用内核。检查器 `tools/check_layers.py` 必须 0 违规。

## 进度

- **T01**（已完成）：项目基础设施 + 外层 YAML 真源 + 声明/账本层 + 共享叶子包。
- **T02**（已完成）：编排器 + 统一执行器接口 + 单节点执行器 + 收口闸 + 断点重跑。
  `orch/orchestrator.py` / `orch/executor.py` / `orch/node_exec.py` / `orch/gate.py` /
  `orch/promptasm.py` / `orch/rerun.py`；`bin/orch run|rerun` 已接线。
  - `form=tree` 的内核（`kernel/bin/tree`）已在 **T04** 接线：`dispatch('tree')` → `TreeExecutor`
    起内核子进程、读回 `produces` 收口；内核**未就绪（启动器缺失）时仍明确报错、绝不当成功**。
  - 离线验收演示（桩 LLAAT，不碰真 LLAAT）：`.venv/bin/python3 scripts/demo_t02.py`
- **T03 / T04 / T05**（已完成）：逻辑树内核、内核引擎 + 模型网关(经 LLAAT) + 树级救火、
  端到端接线 + 点火壳（`nightly-stages.sh`）+ 环节级救火/仲裁/leo-profile 终审 + 离线电池 +
  真机 smoke + 文档。离线验收：`.venv/bin/python3 scripts/demo_t05.py`。

## 主要子命令

```bash
bin/orch run   --req-id <id> [--max-stages N] [--dry-run] [-v]   # 跑编排主循环
bin/orch rerun --req-id <id> [--from N] [--dry-run] [-v]         # 断点重跑（只重跑未 verified）
```

退出码：`0` 成功 / `1` 需人 / `2` 用法材料 / `3` 环境 / `4` 未走完。

## ReAct 迭代基线（2026-11-18）

**现成系统 = `~/mini/react-run/`**（mini 本机；LLAAT `workload=react`）

| 组成 | 文件 |
|---|---|
| 四段循环 决策→执行→验收→学习 | `react_v3.py` |
| 轻量版（纯文本验收） | `light_react_v2.py` |
| 角色调用（judge/health/opportunity/arbitrate） | `leo_profile_cli.py` → `~/night/leo-profile-runtime/leo_runtime.py` |
| LLAAT 执行包装（role=`document_execute`） | `role_wrapper.py` |
| 状态 / 知识 | `loop_state.json` / `leo_knowledge.txt` |
| 能力边界 | `TOOLS.md` |

最后一次 LLAAT `workload=react`：2026-11-08 18:39 UTC，当前未在跑。
机会层（找活/排队）另有更新的一条链在 MacBook worktree
`react-opportunity-v0/react/`（入口 `python3 -m react.supervisor`）。

### 已拍板（2026-11-18）

1. **决定账本落执行侧**：`~/mini/react-run/decisions.jsonl`，append-only，一条一轮；
   orch 只读汇总，**不复制第二份真相**（不落 `data/` 或 `runs/`）。
2. **影子对照默认采样率 = 1/10**：`REACT_SHADOW_RATE=0.1`；
   怀疑某类活判轻时临时调到 `1.0`；设 `0` 关闭（阴性测试要求此时必须 0 次对照）。
3. **自供料（健康 + meta 任务）走 leo-profile**：
   `leo_profile_cli.ask(mode="health")` 扫健康、`mode="opportunity"` 产 meta 任务；
   产出物只进待审队列，不自派。

迭代草案：`docs/react-iterative-draft-v1.md`。

**进度（2026-11-18）**：B0–B4 代码已落地在 `~/mini/react-run`（`decisions.py` / `priority.py` / `brakes.py` /
`sizing.py` / `selfsupply.py` / `tasks/*.json`），**45 项离线单测全绿**（macmini 3.9 与 MacBook 3.13 各跑一次）。

**真实链路已跑通**（11:10–11:20；白天直连 LLAAT `workload=react` 正常，不需要夜间窗口）：
本地 smoke 表单 3 轮 `PASS / PASS / NOOP`，账本 `total=3 / duplicates=0 / round_gaps=0 / outcomes={PASS:2, NOOP:1}`。
真跑暴露并修掉 10 类静默失败：ego 版本路径漂移、空快照被当成无错、section 切换异常被吞、参数引号未转义、
模型生成伪选择器 `css:select[ref=N]`、下拉框被当输入框 fill、缺 `start_url`、任务与状态路径未外置、
`page label not found` 未判为快照失败（缺页时误报"section 完成"）。

**唯一遗留**：`cgn-campus-fill` 配置仍指向 `p7`，该 space 现在只有 `p1`，已被冒烟页占用，
需要真实表单页 URL 或浏览器现场状态才能跑真任务；框架侧不阻塞。
**架构边界变更（含层归属）仍需架构评审，执行者不得自行调整。**
