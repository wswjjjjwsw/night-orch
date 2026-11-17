# Design System v2 —— 六层纵向架构（验收证据）

- 日期：2026-11-18
- 范围：`~/night/orch` 源码、配置、prompt、测试、工具
- 依据：`design-system-v1-final.md` + 用户《架构分层与物理目录结构要求（修订）》

## 1. 实际文件目录树

```
~/night/orch/
├── src/design_system/
│   ├── __init__.py / __main__.py
│   ├── contracts/                 # L0
│   │   ├── layer.json
│   │   ├── design.py  ports.py  status.py  judge.py
│   │   ├── stages.py  roles.py  tree.py  timeutil.py
│   ├── infrastructure/            # L1
│   │   ├── layer.json
│   │   ├── config/roles_loader.py
│   │   ├── journal/{run_journal,stage_ledger,budget_account}.py
│   │   ├── storage/{tree_store,facts,artifacts,registry,req,paths,
│   │   │            session,files,stages_loader,arbitration}.py
│   │   ├── execution/{llaat,claude,claude_cli,model_gateway,rag,leo,
│   │   │              node_exec,tree_exec,promptasm,gate}.py
│   │   └── process/{pi_log,runner,tree_rescue,stage_rescue}.py
│   ├── kernel/                    # L2
│   │   ├── layer.json
│   │   ├── lifecycle/{nodes,land,report,recover}.py
│   │   ├── scheduler/engine.py
│   │   ├── actions/{acts,gates}.py
│   │   └── budget/leaf_budget.py
│   ├── cognition/                 # L3
│   │   ├── layer.json
│   │   ├── policies/design_policy.py
│   │   ├── context/prompt_assembly.py
│   │   └── review/audit.py
│   ├── orchestration/             # L4
│   │   ├── layer.json
│   │   ├── stages/{orchestrator,executor,events}.py
│   │   └── repair/local_patch.py
│   └── entrypoints/               # L5
│       ├── layer.json
│       ├── cli/{orch,tree}.py
│       ├── integration/{service,rerun}.py
│       └── assembly/wiring.py
├── config/
│   ├── stages.yaml  stages-light.yaml  stages-light-react.yaml  stages-standard.yaml
│   ├── roles.yaml
│   └── pi-extensions/
├── prompts/
│   ├── orchestration/             # 外层环节 prompt（使用者：L4）
│   └── cognition/                 # 树 role 方法文件（使用者：L3/L2 策略）
├── data/req/                      # 运行输入数据（与源码隔离）
├── tests/                         # 离线测试 + 分层检查负例
├── tools/check_layers.py          # 分层检查器
├── tools/{demo_*,smoke_*,toolkit.py}
├── bin/orch  bin/tree             # 零逻辑启动器
├── docs/
└── requirements.txt
```

## 2. 各层 layer.json 摘要

| 层 | owns | 允许依赖 | io |
|---|---|---|---|
| L0 contracts | 跨层合同/端口/纯状态常量 | 无 | false |
| L1 infrastructure | Journal/存储/LLAAT/Claude/进程/配置与 REQ 加载 | L0 | true |
| L2 kernel | 节点生命周期/调度/动作/叶预算 | L0 | false |
| L3 cognition | 计划/派发/收束/上下文/审查策略 | L0 + L2 公开能力 | false |
| L4 orchestration | 阶段推进/执行器分派/交付/局部返工 | L0 + L3 公开能力 | false |
| L5 entrypoints | CLI/公开合同接入/依赖组装 | L0–L4 公开能力 | true |

声明文件：`src/design_system/{contracts,infrastructure,kernel,cognition,orchestration,entrypoints}/layer.json`。

## 3. 真实 import 依赖图（层间）

`PYTHONPATH=src python3 tools/check_layers.py --graph` 生成：

```mermaid
flowchart TD
    L0 -->|3| L0
    L1 -->|26| L0
    L1 -->|17| L1
    L2 -->|10| L0
    L2 -->|24| L2
    L3 -->|1| L0
    L3 -->|7| L2
    L3 -->|2| L3
    L4 -->|7| L0
    L4 -->|2| L4
    L5 -->|9| L0
    L5 -->|45| L1
    L5 -->|4| L2
    L5 -->|2| L3
    L5 -->|4| L4
    L5 -->|7| L5
```

无反向边；L2–L4 不依赖 L1 具体实现；L0 不依赖其他层。

## 4. 分层检查器结果

```
PYTHONPATH=src python3 tools/check_layers.py
modules=81 violations=0 cycles=0
```

检查项（含函数内延迟 import、AST 解析）：
- 未归属架构层的源码文件
- 未声明依赖 / 私有模块访问
- 反向依赖 / L0 向外依赖 / L2–L4 依赖 L1 实现
- 非法 I/O（io=false 层 import os/pathlib/subprocess/urllib/fcntl 等）
- 模块级循环依赖

负例测试：`tests/test_layering.py`（临时构造六层最小树，注入非法 import，逐条命中规则）。

## 5. 内核独立测试

```
PYTHONPATH=src python3 -m unittest tests.test_kernel_independence.TestKernelIndependence -v
→ OK
```

测试在独立子进程中只 import `design_system.kernel.scheduler.engine`，断言
`sys.modules` 中不出现 `design_system.{infrastructure,cognition,orchestration,entrypoints}`。

## 6. 替换认知策略、无需修改内核

```
PYTHONPATH=src python3 -m unittest tests.test_kernel_independence.TestPolicySwap -v
→ OK
```

同一份 L2 `Engine` 代码，注入两种 L3 策略：
- `DesignPolicy`：按 plan 分治（root 有子节点）；
- `_AlwaysDirectPolicy`：强制零叶直接交付（root 无子节点）。
两者均 rc=0，证明策略替换只改 L3 注入，不改 L2 实现。

## 7. 旧模块 → 新架构层迁移映射

| 旧路径 | 新路径 | 层 |
|---|---|---|
| `orch/contracts.py` | `contracts/design.py` | L0 |
| `orch/ports.py` | `contracts/ports.py` | L0 |
| `kernel/contract.py` | `contracts/tree.py` | L0 |
| `orch/decl.py` | `contracts/stages.py`（模型）+ `infrastructure/storage/stages_loader.py`（YAML） | L0/L1 |
| `kernel/config.py` | `contracts/roles.py`（模型）+ `infrastructure/config/roles_loader.py`（YAML） | L0/L1 |
| `kernel/judge.py` | `contracts/judge.py` | L0 |
| `common/clock.py` | `contracts/timeutil.py` | L0 |
| `orch/journal.py` | `infrastructure/journal/run_journal.py` | L1 |
| `orch/ledger.py` | `infrastructure/journal/stage_ledger.py` | L1 |
| `orch/budget.py` | `infrastructure/journal/budget_account.py` | L1 |
| `orch/artifacts.py` | `infrastructure/storage/artifacts.py` | L1 |
| `orch/registry.py` | `infrastructure/storage/registry.py` | L1 |
| `orch/req.py` | `infrastructure/storage/req.py` | L1 |
| `orch/paths.py` | `infrastructure/storage/paths.py` | L1 |
| `kernel/store.py` | `infrastructure/storage/tree_store.py` | L1 |
| `kernel/facts.py` | `infrastructure/storage/facts.py` | L1 |
| `kernel/session.py` | `infrastructure/storage/session.py` | L1 |
| `common/llaat.py` | `infrastructure/execution/llaat.py` | L1 |
| `common/claude.py` / `claude_cli.py` | `infrastructure/execution/claude.py` / `claude_cli.py` | L1 |
| `kernel/llm.py` | `infrastructure/execution/model_gateway.py` | L1 |
| `orch/rag.py` | `infrastructure/execution/rag.py` | L1 |
| `orch/leo.py` | `infrastructure/execution/leo.py` | L1 |
| `orch/arb.py` | `infrastructure/storage/arbitration.py` | L1 |
| `orch/rescue.py` | `infrastructure/process/stage_rescue.py` | L1 |
| `kernel/rescue.py` | `infrastructure/process/tree_rescue.py` | L1 |
| `common/pi_log.py` | `infrastructure/process/pi_log.py` | L1 |
| `orch/node_exec.py` | `infrastructure/execution/node_exec.py` | L1 |
| `orch/tree_exec.py` | `infrastructure/execution/tree_exec.py` | L1 |
| `orch/promptasm.py` | `infrastructure/execution/promptasm.py` | L1 |
| `orch/gate.py` | `infrastructure/execution/gate.py` | L1 |
| `kernel/engine.py` | `kernel/scheduler/engine.py` | L2 |
| `kernel/acts.py` | `kernel/actions/acts.py` | L2 |
| `kernel/gates.py` | `kernel/actions/gates.py` | L2 |
| `kernel/nodes.py` | `kernel/lifecycle/nodes.py` | L2 |
| `kernel/land.py` | `kernel/lifecycle/land.py` | L2 |
| `kernel/report.py` | `kernel/lifecycle/report.py` | L2 |
| `kernel/recover.py` | `kernel/lifecycle/recover.py` | L2 |
| `kernel/audit.py` | `cognition/review/audit.py` | L3 |
| `kernel/prompts.py` | `cognition/context/prompt_assembly.py` | L3 |
| （新增）设计策略 | `cognition/policies/design_policy.py` | L3 |
| `orch/orchestrator.py` | `orchestration/stages/orchestrator.py` | L4 |
| `orch/executor.py` | `orchestration/stages/executor.py` | L4 |
| `orch/local_patch.py` | `orchestration/repair/local_patch.py` | L4 |
| `orch/service.py` | `entrypoints/integration/service.py` | L5 |
| `orch/rerun.py` | `entrypoints/integration/rerun.py` | L5 |
| `orch/cli.py` | `entrypoints/cli/orch.py` | L5 |
| `kernel/cli.py` | `entrypoints/cli/tree.py` | L5 |
| `stages*.yaml` | `config/stages*.yaml` | 配置 |
| `kernel/role.yaml` | `config/roles.yaml` | 配置 |
| `prompts/*.md` | `prompts/orchestration/*.md` | 资产 |
| `kernel/prompts/*.md` | `prompts/cognition/*.md` | 资产 |
| `REQ/` | `data/req/` | 运行数据 |
| `scripts/*.py` | `tools/*.py` | 工具 |

## 8. 边界与治理落地

- L2 `Engine` 只 import L0：store/facts/session/audit/rescue/policy 全部由 L5 注入；
  `tests/test_kernel_independence.py` 机械验证。
- L3 通过 `TreePolicy` 端口向 L2 提供计划/派发/收束/上下文/判据；
  替换策略只改 `cognition/`。
- L4 不直接 import L1：文件、进程、账本、REQ、staging、leo/arb/rescue 均由 L5
  `orchestration_kwargs` 注入；gate/promptasm/node_exec/tree_exec 归 L1 执行适配器。
- 不存在 `common/ utils/ helpers/ misc/` 杂项目录；运行数据 `data/req`、测试产物
  `staging/`、源码 `src/` 分离；`config/` 与 `prompts/` 有明确使用者。
- 一级架构边界变更需架构决策，执行者不得自行调整。

## 9. 复验命令

```bash
cd ~/night/orch
PYTHONPATH=src python3 tools/check_layers.py
PYTHONPATH=src python3 -m unittest tests.test_layering tests.test_kernel_independence -v
.venv/bin/python3 -m unittest discover -s tests
bin/orch decl config/stages.yaml
bin/tree --help
```
