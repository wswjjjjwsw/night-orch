# 重构工程记录（design-system-v1-final.md 执行）

> 本文件按设计稿 §15.4 持续更新：每批记录范围、提交、测试命令、退出码、通过/失败数、
> 结构检查结果、证据与遗留问题。**没有可核验记录不得标记通过。**

## 2026-11-18 · P0 基线

### 0. 双机备份硬门禁（§15.1）

| 项 | 值 |
|---|---|
| Mac mini 备份 | `/Users/wswjjjjwsw/Desktop/orch-backup-20261118-042310`（538M） |
| MacBook 备份 | `/Users/wangjunjie/Desktop/orch-backup-20261118-042310`（536M） |
| 文件数 | 16761（数据文件），清单 16762 条 SHA-256 |
| 校验 | 两端 `shasum -a 256 -c SHA256SUMS` 均 rc=0、16762/16762 OK |
| 恢复验证 | Mac mini 独立 `/tmp` 目录：HEAD=`abdfd05…`、dirty=110、未跟踪/`.bak`/`_patch`/REQ 可读、关键文件哈希一致、C2 `rounds.jsonl` 66 行可解析 |
| 原始 dirty 清单 | 备份内 `_meta/git-status-porcelain.txt`（50 M / 59 ?? / 1 D） |
| ReAct 副本 | `macbook-react-agent`（2026 文件）逐文件 SHA-256 两端一致 |

### 1. 基线整理

- 历史备份归档：`/Users/wswjjjjwsw/night/orch-archive-20261118`（120 文件，1.4M）。
  含原 `_patch-20261018/`、`_legacy/`、`.bak-before-*` 目录及 44 个 `*.bak-*` 文件；
  原始内容另在双机备份中，可恢复。
- `staging/.gitkeep` 误删除已恢复。
- 110 项 dirty 按主题提交（原 HEAD `abdfd05`）：

| 提交 | 内容 |
|---|---|
| `be79931` | 内核与流程/prompt 现状归档（kernel/、stages*.yaml、prompts/、内核测试） |
| `52512ff` | 外层编排与共享层现状归档（orch/、common/、bin/、pi-extensions/、相关测试） |
| `314caf0` | REQ 与工程记录归档 |
| tag `release-baseline-20261118` | 重构前可复现基线（工作树干净） |

### 2. 基线测试（离线）

命令：`cd ~/night/orch && .venv/bin/python3 -m unittest discover -s tests`
（Python 3.9.6；2026-11-18）

- rc=1；Ran 318 tests in 13.9s；**failures=1，errors=9**。

已知基线缺陷（不修改测试掩盖）：

| 测试 | 现象 | 归因 |
|---|---|---|
| `tests.test_claude_cli`（9 ERROR） | `KeyError: 'argv'` | `common.claude_cli._local_backend()` 实时访问 LLAAT 健康接口；当前 `served_model=/Users/wswjjjswj/mini/models/sage-a1.5-4bit-mlx` 与配置不一致，`run_claude` 在起进程前提前返回。属 live 耦合，不是纯离线测试。 |
| `tests.test_llaat_client.TestLlaatReadOnly.test_health_键齐全`（1 FAIL） | 健康响应缺 `model_ok` | LLAAT 服务版本漂移（live 接口）。 |

按 §15.2.3「依赖 live 服务的测试单列」：以上 10 条列为 live 组，后续离线回归统计
以「318 − live 组」为分母；修复或隔离须单独记录，不得静默改断言。

### 3. 实际运行配置（基线）

| 项 | 值 |
|---|---|
| `stages.yaml` sha256 | `22e4e91197d74374fb487682976a96278f72c1faa9944438d8f0ed2db2798e2d` |
| `kernel/role.yaml` sha256 | `7f6c294160d8d178a3f0730fb2867fa355253eecd2db064d47321a1fb187558a` |
| `stages-light.yaml` sha256 | `162e6f1be59b1c90ecff4e4f1a1720e6586ba9a7dae4dbf7a8cb90ca7cf4bf6f` |
| `stages-standard.yaml` sha256 | `a0ada95d58f7431a8017407a93232454d389baf8c5826a2fd487dea11bc28f9e` |
| venv | Python 3.9.6，PyYAML 6.0.3（另有 pytest 8.4.2 可用） |
| 生产入口 env（`bin/orch`） | `ORCH_STAGING_ROOT=~/night/orch-workspace`、`ORCH_NODES_MAX=32`、`ORCH_MAX_BEATS=80`、`ORCH_NODE_KIND=claude`、`ORCH_TREE_LEAF_KIND=claude`、`ORCH_TREE_PARENT_KIND=claude`、`ORCH_STRICT_DELIVER=1`、`ORCH_MAX_PROMPT_CHARS=90000` |
| LLAAT | `http://127.0.0.1:8903`（Mac mini 本机） |

### 4. 结构基线

- 42 个 Python 模块，10,356 行（orch/kernel/common，不含 tests）。
- 跨包依赖（模块级）：
  - `kernel.*` 仅依赖 `kernel.*` + `common.clock/claude_cli/pi_log/llaat`；
  - `orch.*` 仅依赖 `orch.*` + `common.*`；
  - **无 orch↔kernel 私有 import**（外层仅经 `kernel/bin/tree` 子进程）。
- 直接 I/O import（基线观察）：`common.claude`/`common.claude_cli`/`common.llaat`/
  `orch.leo`/`orch.tree_exec` 含 `subprocess`/`urllib`；其余模块无。
- 粗粒度环检测报告 33 条，含大量把包级 `from kernel import x` 误当全包依赖的假阳性；
  P1 将用 AST 检查器（含负例）给出可复核的实际环与分层违规。

### 5. 遗留与下一步

- P1：公开合同 `submit/status`、journal（seq/原子提交/恢复）、动作采纳幂等、
  产物封存与 manifest、预算计量。
- live 测试隔离（9+1 条）在 P1 一并处理，目标是默认离线全绿、live 组显式开启。

## 2026-11-18 · 架构分层重构（六层纵向）

### 范围与提交

- 提交 `b415fb1`：迁移到 `src/design_system` 六层（L0 contracts / L1 infrastructure /
  L2 kernel / L3 cognition / L4 orchestration / L5 entrypoints），配置迁 `config/`，
  prompt 迁 `prompts/orchestration|cognition/`，工具迁 `tools/`，REQ 迁 `data/req/`。
- 提交 `42bbdf8`、`cb39ef2`：测试路径与 kill -9 子进程环境修正。
- 机器可读证据：`docs/ARCHITECTURE-V2.md`。

### 结构验收

- `PYTHONPATH=src python3 tools/check_layers.py` → `modules=81 violations=0 cycles=0`。
- 负例：`tests/test_layering.py`（未归属文件、未声明依赖、私有 import、反向依赖、
  L2–L4→L1 泄漏、非法 I/O、循环依赖逐条命中）。
- 内核独立：`tests.test_kernel_independence.TestKernelIndependence` OK
  （只 import L2 时不出现 L1/L3/L4/L5 模块）。
- 策略替换：`TestPolicySwap` OK（同一内核，DesignPolicy 分治 vs AlwaysDirectPolicy 零叶）。

### 全量回归（Mac mini，权威）

- 命令：`cd ~/night/orch && .venv/bin/python3 -m unittest discover -s tests`
- **默认（离线）：Ran 369 tests，OK（skipped=4）** —— 2026-11-18 完成 live 组隔离（提交 `a4a1437`）。
- 隔离前的红（10 条）与原因：
  - `test_claude_cli`（9）：文件自称全程离线，实际会探 LLAAT `/health` 取 `tree_backend`；
    现改为一律把 `_local_backend` 固定成假值，测试不再依赖本机服务。
  - `test_llaat_client.TestLlaatReadOnly`（4）：真连本机 LLAAT，按约定改为 `ORCH_LIVE=1` 才跑。
- 新增测试：合同/journal/产物/预算/注册/服务/认知/局部补丁/分层/内核独立/策略替换。

### 未解决：LLAAT v1/v2 契约漂移（生产阻塞）

`ORCH_LIVE=1` 跑 live 组，暴露出客户端与在跑服务不是同一代：

- 8903 上在跑的是 `~/mini/llaat/v2/l4_core.py`（`service=l4-core-v2-bypass`），
  `/health` 只有 `ok / window_open / night_window / queued_by_tier / queued / pending / running /
  prefill_lanes / served_model / priority_policy`；
- orch 的 `infrastructure/execution/llaat.py` 与 `claude_cli._local_backend()` 仍按 v1 取
  `model_ok / judge_kinds / total_max / tree_backend`。

直接后果：`_local_backend()` 在 v2 上一律 `ValueError: local backend unavailable or unsafe`，
即 `run_claude()` 现在**起不了任何 node/tree 环节**（返回 `state=failed`，`cmd=[]`）。
v2 的 health 里也没有 `base_url`，无法从这里推出 Anthropic 兼容代理地址。

这需要拍板：orch 的 claude 后端是继续接 v1 的 `tree_backend`，还是改成读 v2 的
`served_model` + 另行配置代理地址。**不猜，等决策。**

### 入口冒烟

- `bin/orch decl config/stages.yaml` rc=0（新路径解析正确）。
- `bin/tree --help` rc=0。
- `PYTHONPATH=src tools/check_layers.py` 在 mini 同样 0 违规。
