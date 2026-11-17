# AGENTS.md —— 本仓库给「在此干活的 agent」的硬规矩与地图

> 本仓 = `~/night/orch/`：**十二环节外层编排 + 逻辑树内核**的 Python 重写。
> 唯一设计源：`docs/rewrite-ARCH-2026-10-16.md`（外层 60 章形态 + 内核 76 号文档），
> **内层设计不改，只实现**。

## 0. 一句话结构

```
src/design_system/      六层纵向架构（详见 docs/ARCHITECTURE-V2.md）
  contracts/            L0 合同/端口/纯常量
  infrastructure/       L1 Journal/存储/LLAAT/Claude/进程/配置加载
  kernel/               L2 逻辑树内核（只依赖 L0；策略/存储由 L5 注入）
  cognition/            L3 认知策略（计划/派发/收束/上下文/审查）
  orchestration/        L4 设计流程/阶段执行/交付/局部返工
  entrypoints/          L5 CLI/公开合同接入/依赖组装
config/                 流程/角色/扩展配置
prompts/orchestration/  外层环节 prompt（L4 使用）
prompts/cognition/      树 role 方法文件（L3/L2 策略使用）
data/req/               运行输入数据（与源码隔离）
bin/orch bin/tree       零逻辑启动器
tools/                  检查器与演练脚本
tests/                  离线电池 + 分层负例
```

分层规则唯一真源：各层目录下的 `layer.json`；机械检查：
`PYTHONPATH=src python3 tools/check_layers.py`（0 违规才可提交）。

## 1. 分层铁律（违反即返工）

- **六层依赖只能向下**：L5 → L4 → L3 → L2 → L0；L1 只被 L5 组装。
  L2–L4 不得 import L1 具体实现（I/O 经 L0 端口，由 L5 注入）；L0 不依赖任何层。
- **L4 不 import 内核内部模块** —— 只经 `bin/tree` **子进程**；内核不 import L4/L5。
- **shell 只允许零逻辑启动器**（`bin/orch`、`bin/tree`、`nightly-stages.sh`）：
  仅「补 PATH + `exec`」，**不写条件 / 循环 / 函数 / 字符串处理 / 业务逻辑 / 加锁**
  （加锁在 Python：`entrypoints/cli/orch.py` 用 stdlib `fcntl.flock`）。
- **一切模型调用经 LLAAT**（排队 / 并发闸 / 机械判据 / 依赖 / 窗口）转线性；**绝不直连 pi**。
  `infrastructure/execution/llaat.py` 与 `model_gateway.py` 里**不许出现**
  `subprocess`/`Popen`/`node/bin/pi`/`import pi`。
  **★ 唯一例外（Leo 2026-10-17 批准，登记在此）**：`infrastructure/execution/leo.py` 的
  `DirectPiLeoRunner`（直连 `ccswitch/deepseek-flash`，仅在 LLAAT 明确拒收该身份时降级）。
- **模型**：流水线各环节 = 按 8091 **逐次探测**的实服役模型（现在 `bonsai2-27b-mlx-2bit`），
  禁止写死某个模型名；**leo-profile 例外** = `ccswitch/deepseek-flash`。
  thinking 一律 `off` 或 `low`。
- **时间一律 ISO 8601**（只用 `contracts/timeutil.py`）。
- **绝不落 `~/.pi/agent`**（pi 生产目录）；pi 配置面一律在 `<run>/pi-agent/`。
- **提交前必须** `PYTHONPATH=src python3 tools/check_layers.py` 为 0 违规。

## 2. 唯一真源与「只增事件流」

- 外层真源 `config/stages.yaml`；内层真源 `config/roles.yaml`。**二者互不写**。
- `ledger.jsonl`（外层）/ `state.json` + `*.jsonl`（内核）**只增**；派生视图可重算；
  编排器**只读 ledger** ⇒ 天然支持断点重跑。
- 四契约键名**逐字**：`merge{去向/reply/未决/下一批要点/切分目标/uncovered/对审计发现}`、
  `spawn{children[]}`、`plan{要点}`、`leaf{reply/未决/doc}`。**不许自创字段**。
- `exit_class` 五值：`完成 / 判据不过 / 形状不合 / 超时 / 环境`。

## 3. 铁律级功能（常开、不可关）

- **救火 / 介入**（§2.10）**常开、主链内、无开关**：判「整树倒下」⇒ **立即停住** ⇒ **直接拉 claude**
  （强制 timer ~10min + 注入 prompt **「不要质疑模型能力，从工程学上解决」**）。
  树级 `kernel/rescue.py`；环节级 `orch/rescue.py`；**共用** `common.claude`
  （判定 + claude 拉起 + timer）。**生产默认注入真 `ClaudeLauncher`（读 `ORCH_CLAUDE_CMD`，
  缺省 `claude`）—— 判「整树倒下」时真拉 claude**；离线电池 / 单测须注入 `DryLauncher` / 假 claude 桩。
- **仲裁 arb**（§2.11）：`orch/arb.py`，冲突裁决链 + 定向回环，账落 `arbitration.jsonl`。
- **leo-profile 终审**（§2.14）：`orch/leo.py`，交付层 ⑧⑩ 的判者；
  **凡涉及 prompt 的修改视同代码修改，leo-profile 必须介入**：`Leo.guard_prompt_changes` 比对
  `prompts/**` 与装配输入相对基线的改动，有改动即**真调 `review_prompt_change` 并落 `leo.jsonl`**。
  **生产默认注入 `LlaatLeoRunner`（经 LLAAT）**；离线 / 单测用 `DryLeoRunner` / 桩 runner。
- **断点重跑**（§2.12）：外层 `bin/orch rerun --from <n>`；内核 `bin/tree resume --run-dir <d>`；
  **只重跑失败节点，绝不全部重跑**。
- **pi 侧日志**（§2.13）：每拍落 `pi-log.jsonl` 四字段（`seconds/out_chars/tool_calls/fails`）；
  40min~1h 单拍 = 「该切分」信号。

## 4. 退出码

- 外层：`0` 成功 / `1` 关键环节内容失败（需人）/ `2` 用法材料 / `3` 环境不可用 / `4` 撞墙未走完。
- 内核（`bin/tree`）：`0` 树终态且 root=完成且有产物 / `1` root=失败 / `2` 用法材料 / `3` 未收敛 / `4` 环境不可用。

## 5. 干活时的红线（本机）

- **只在 `~/night/orch/` 里动手**；**不碰** `~/night/explore3/`、`~/night/tree/`、`~/mini/llaat/`。
- **一切模型调用经 LLAAT**；真 LLAAT 常有大排队，**别去添堵**（离线电池一律用桩）。
- **救火 / leo-profile 相关测试一律用桩**；**绝不真拉 claude / 绝不真起 leo-profile**。
- python 解释器用 venv：`.venv/bin/python3`（Python 3.9.6；只依赖 PyYAML）。

## 6. 常用命令

```sh
PYTHONPATH=src .venv/bin/python3 -m design_system.infrastructure.storage.stages_loader config/stages.yaml
bin/orch run --req-id demo                         # 跑编排主循环（真机经 LLAAT）
bin/orch rerun --req-id demo --from 3              # 断点重跑（只重跑未 verified）
PYTHONPATH=src .venv/bin/python3 -m unittest discover -s tests    # 全套离线测试
PYTHONPATH=src .venv/bin/python3 tools/demo_t05.py              # T05 A 组（离线）验收复跑
PYTHONPATH=src .venv/bin/python3 tools/smoke_t05.py             # T05 B 组真机 smoke（触闭窗/排队即停）
```


## 7 · 2026-10-18 修复记录（改动前先读这一节；下列路径为重构前旧路径，现行结构见 §0 与 docs/ARCHITECTURE-V2.md）

> 背景：探索系统在环节 0 连败 42 次后仍无产物；根因是 **OOM + 工具面 + 取值域**，
> 不是模型选型。以下改动已落盘并有离线电池覆盖（290 tests OK）。

### 7.1 模型服务（OOM，唯一允许动 LLM 配置的一类）
- `~/mini/llm-runtime/start_bonsai_daemon.sh`：恢复 **`--quantize-kv-cache --no-prefix-cache`**
  + `--dflash-max-ctx 114688`。实测 27K token 请求通过（此前 20K~22K 必 Metal OOM）。
- 回退：`cp start_bonsai_daemon.sh.bak-before-kvquant-20261018-1730 start_bonsai_daemon.sh && launchctl kickstart -k gui/501/com.mini.bonsai`
- 现场证据：`~/mini/logs/bonsai2-8091.log` 中 12:18 / 13:41 / 14:23 / 14:28 的
  `[METAL] ... Insufficient Memory`。

### 7.2 node 环节默认走 `kind=text`（不再起 pi agent）
- `orch/node_exec.py`：默认 `ORCH_NODE_KIND=text`；`=agent` 可回退。
- 原因（实测）：agent 模式同一拍 42 次提交产物 0 份；会话累计 bash 738 / read 68 /
  recall 46 / **write 1**。关掉 bash、限 8 次调用后，模型仍在「强制交付」后继续发
  recall，并输出 2177 token 的工具调用而不是正文。text 模式同模型 32 秒写出 1070 字。
- 工具面兜底（agent 回退时）：`pi-extensions/force-answer.ts` —— 禁 bash、总调用上限、
  到点关掉所有工具、要求直接交正文；`no-loop.ts` 不再是默认扩展。

### 7.3 逻辑树叶子默认走 `kind=text`
- `kernel/llm.py`：叶子 `ORCH_TREE_LEAF_KIND=text`（可回退 agent）。
  契约本来就是「回吐 doc 正文，驱动器落盘」，不需要 read/write 工具。

### 7.4 产物骨架与自检（去「空输出=结论为空」的陷阱）
- `orch/node_exec._seed_artifact`：提交前给 Markdown 产物写 `ORCH-SEED` 骨架（n=9 除外）。
  模型自检一开始就看到文件存在；`stage-filled` 闸拒绝未填的骨架。
- `orch/promptasm._flip_cmd`：自检命令自解释（还没落盘 / 仍是骨架 / 已落盘 N 行）。
- `stages.yaml`：0/1/2/9 的 gate 从 `stage-close` 改为 `stage-filled`。

### 7.5 取值域必须进 prompt（79 号文档根因 C）
- `kernel/prompts.py` 的 spawn 契约补上：role 只能是五个子 role；`overrides` 只能写
  `ctx_budget/think_budget/out_budget`；`judge` 只能写 `json_keys/chars_min/chars_max`。
- `kernel/acts.py`：域外键（act/target/max_tokens…）**丢弃并记 violations**，不整轮作废；
  想授予能力（thinking/may_spawn…）仍硬拒。child judge 也做同样过滤。

### 7.6 LLAAT（只做三处小修，不改架构）
- `MAX_PROMPT_CHARS` 24000 → **48000**（量化 KV + 114K 上下文的配套；树根要读源稿）。
- `_effective_lane`：bonsai 档 `parallel_max=0` 时，parallel 任务**改走串行**，
  不再永远 queued（现场：树根 spawn 一直 queued）。
- `tier_tick` 异常不再杀 worker 线程（模型忙时探测超时曾让 worker 静默死亡）。

### 7.7 救火（claude）
- `bin/orch` / `nightly-stages.sh` 显式 export
  `ORCH_CLAUDE_CMD="~/.local/bin/claude -p --dangerously-skip-permissions"`；
  `common/claude.py` 代码缺省**仍不自动真拉**（离线电池安全）。
- `ClaudeLauncher`：stdout 用读线程持续排空（输出 >64KB 不再卡死）；
  `StageRescue` 注入故障现场（环节/判定/错误/工作区/先读哪三个账本），
  `INJECT_PROMPT` 逐字保留在首行。
- 超时 `ORCH_CLAUDE_TIMEOUT_S`（夜间设 1800）。

### 7.8 leo-profile
- `DirectPiLeoRunner` 改为**直连 ccswitch `deepseek-flash` 的 /chat/completions**
  （不再起 pi；pi 会把仓库当代码库翻 10 分钟）。
- 调用点不变：`_guard_prompt_changes` 审 prompt 改动；交付 8/10 终审 + `arb` 仲裁。

### 7.10 2026-10-18 首跑成功（react-loop-v3）

- 全链 verified：`0 / 1 / 2 / 3(tree 3–7) / 8 / 9 / 10`；`-1` 由 REQ 的
  `EXPLORE_ENTRY_SOP=off` 跳过（FINAL.md 有 `ORCH:ENTRY_SOP_SKIPPED` 标记）。
- 产物（`~/night/orch-workspace/react-loop-v3/`）：
  `07-迭代计划.md` 36.8KB（树 14 nodes / 43 rounds + F4/F6 定向补全）、
  `FINAL.md` 10,189B（五段）、`claims.jsonl` 12 条、`fidelity-10.json` verdict=通过。
- leo-profile：8 通过；10 先因 `L-shape`（回吐非 JSON）判需修改 ⇒
  `arbitration.jsonl` 定向回环 10 ⇒ 重跑 ⇒ 10 通过。仲裁链与回环已实证。
- 交付层本轮补的坑：`_sieve` 只在**整段单一围栏**时剥壳（旧实现会吞掉多围栏长稿）；
  JSON 产物走 `_sieve_json` 抠纯 JSON；`claims.jsonl` 由驱动器从 FINAL 的 jsonl/锚点派生；
  `deliver-gate` 生产严格版（五段 + ≥1200 字）；leo HTTP 加 `response_format=json_object`；
  `arb` 能解析 `"交付层 n=10"` 这类人话 stage。
- 树侧本轮补的坑：父型链守卫（非根父只能拉叶子）、失败节点不再算 audit blocker、
  契约别名收敛（`plan_blocks`→`要点` 等）、本地 judge 失败真正生效、重试带拒因。
- 耗时约 70 分钟（bonsai 单线程）；这是「先跑通一单」的基准，不是性能目标。

### 7.9 运行时上限
- `bin/orch`：`ORCH_NODES_MAX=16`、`ORCH_MAX_BEATS=30`（bonsai 单线程，先跑通一单）。
- 备份：全部改动前的原件在 `_patch-20261018/`（含 queue.py / prompts / Python 模块）。

## 3 · 禁止用 /tmp 作为工作区（2026-10-17 新增，硬规则）

**任何中间产物、实验副本、演示脚本、patch 稿、临时导出，一律放本仓库或 WorkBuddy 工作区；
禁止写 `/tmp`（= `/private/tmp`）。**

- 为什么：`/tmp` 属系统临时区，WorkBuddy 的沙箱在**访问/预览**它时会拦截
  （实测：`/private/tmp/t05/demo_t02.py` 被拦，用户点不开；GitHub/编辑器同理）。
- 唯一例外：测试框架自管的 `tempfile` 目录（进程退出即清）。
- 2026-10-17 已清理的残留：
  `/tmp/{t03,t04,t05,t05t,t05b,qa_verify,tree-design}` + `76.md`/`arch.md`/`seqdiag.mermaid`/`classdiag.mermaid`/`explore3-AGENTS.md`。

## 4 · 产物落盘位置

- **代码与文档** → 本仓库 `~/night/orch/`，并提交进 git。
- **需要用户查看的交付物** → WorkBuddy 工作区（`.../WorkBuddy/<session>/deliverables/`）。
- **任何交付物路径都不得指向 `/tmp`**。
