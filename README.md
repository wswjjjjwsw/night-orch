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
├── stages.yaml        ★ 外层唯一真源（环节清单 + prompt 引用 + 形态）
├── orch/              外层编排 Python 包
│   ├── decl.py          读 YAML + 校验 + StageSpec + covers（含 without() 逐单去环节）
│   ├── req.py           逐单需求读取（REQ/<req_id>.md：首行本体 + 白名单覆盖指令）
│   ├── ledger.py        事件溯源账本（append + 派生视图 + 三态读）
│   ├── orchestrator.py  薄编排器（算 N + 分派 + 推进 + 冻结/交付尾段）
│   ├── executor.py      统一接口 StageExecutor + StageResult + dispatch
│   ├── node_exec.py     form=node 执行器（经 LLAAT 一拍）
│   ├── tree_exec.py     form=tree 执行器（★ 起 kernel/bin/tree 子进程）
│   ├── gate.py          收口闸（0 过 / 1 判据不过 / 2 材料错）
│   ├── promptasm.py     五层装配（L0..L4，默认预算 ≤4000 字）
│   ├── rerun.py         断点重跑（rerun --from <n>；重跑域覆盖主域 + 交付层）
│   ├── rescue.py        环节级救火（常开；默认注入真 ClaudeLauncher）
│   ├── arb.py           冲突裁决链 + 定向回环（arbitration.jsonl）
│   ├── leo.py           leo-profile 终审（默认注入 LlaatLeoRunner；prompt 改动审核）
│   └── cli.py           入口 run/rerun（★ 互斥锁 fcntl.flock 在此，不在 shell）
├── common/            共享叶子包（LLAAT 客户端 / pi 日志 / 时钟 / claude 拉起）
│   ├── llaat.py         资源层客户端（排队/并发闸/机械判据/依赖/窗口）
│   ├── pi_log.py        pi 侧日志（每拍耗时/产出/工具调用/失败数）
│   ├── claude.py        救火「拉 claude + timer」共用封装（默认可注入真/假 launcher）
│   └── clock.py         时钟（唯一口径：ISO 8601）
├── kernel/            内层逻辑树内核（role.yaml 唯一真源；被外层以 bin/tree 子进程调起）
├── prompts/           外层各环节 prompt 正文（YAML 只引用，不内嵌）
│   └── knowledge/       l3 知识层
├── bin/orch           零逻辑启动器（仅 exec）
├── nightly-stages.sh  夜间点火壳（零逻辑：仅补 PATH + exec；加锁在 orch/cli.py）
├── scripts/           工具脚本（含 _legacy 迁移：只写不跑、默认 dry-run）
├── docs/              架构文档 + 类图 + 时序图
├── tests/             离线电池（stdlib unittest）
├── requirements.txt   运行时依赖（只 PyYAML）
├── runs/ · staging/   运行目录
└── _legacy/           旧件留档位（只挪不删、可恢复）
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
.venv/bin/python3 -m orch.decl stages.yaml

# 经零逻辑启动器
bin/orch decl stages.yaml

# 账本 append/读回 自检
.venv/bin/python3 -m orch.ledger selftest

# LLAAT 只读连通性自检（不直连 pi）
.venv/bin/python3 -m common.llaat --stats

# 离线电池
.venv/bin/python3 -m unittest discover -s tests -v
```

## 硬约束（违反即返工）

1. **禁止用 shell 实现代码功能**：条件/循环/函数/状态机/字符串处理/参数解析/调命令并判结果/
   错误处理与退出码/加锁，一律 Python。shell 只允许零逻辑启动器（`bin/orch`、`kernel/bin/tree`、
   `nightly-stages.sh` 形如 `exec …`）。★ 进程互斥锁用 stdlib `fcntl.flock`，落在 `orch/cli.py`
   （macOS 不自带 util-linux 的 `flock` 命令）。
2. **必须对接 LLAAT**（排队/并发闸/机械判据/依赖/窗口），**不直连 pi**。
3. **模型只有 bonsai**（`bonsai2-27b-mlx-2bit`）；max_token 32k 安全 / 64k 够呛。
4. **只新建，不搬迁**：`~/night/orch/` 是新根；旧件原位不动；`_legacy/` 迁移**只写不跑**。
5. 分层铁律：外层不 import 内核内部模块（只经 `bin/tree` 子进程）；内核不 import 外层；二者共用 `common/`。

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
