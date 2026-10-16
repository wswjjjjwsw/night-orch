# AGENTS.md —— 本仓库给「在此干活的 agent」的硬规矩与地图

> 本仓 = `~/night/orch/`：**十二环节外层编排 + 逻辑树内核**的 Python 重写。
> 唯一设计源：`docs/rewrite-ARCH-2026-10-16.md`（外层 60 章形态 + 内核 76 号文档），
> **内层设计不改，只实现**。

## 0. 一句话结构

```
bin/orch            零逻辑启动器（补 PYTHONPATH → exec orch.cli）
nightly-stages.sh   夜间点火壳（零逻辑：仅补 PATH + exec；加锁在 orch/cli.py 的 fcntl.flock）
stages.yaml         外层唯一真源（十二环节；form 是唯一分派依据）
prompts/            外层 prompt 正文（L0..L4 五层装配取材）
orch/               外层包（薄编排器 + 统一执行器 + 闸 + 救火/仲裁/leo 终审）
kernel/             内层逻辑树内核（role.yaml 唯一真源；被外层以 bin/tree 子进程调起）
common/             共享叶子包（clock / llaat / pi_log / claude）
docs/               架构 / 类图 / 时序图
tests/              离线电池 + 单测（★ 全离线：桩 LLAAT + 桩 tree）
runs/ staging/      运行目录（staging/<req>/ 是外层账与产物）
_legacy/            旧件留档（只挪不删、可恢复）
```

## 1. 分层铁律（违反即返工）

- **外层不 import 内核内部模块** —— 只经 `kernel/bin/tree` **子进程**；内核不 import 外层；
  二者**共用** `common/`（叶子包）。
- **shell 只允许零逻辑启动器**（`bin/orch`、`kernel/bin/tree`、`nightly-stages.sh`）：
  仅「补 PATH + `exec`」，**不写条件 / 循环 / 函数 / 字符串处理 / 业务逻辑 / 加锁**
  （加锁在 Python：`orch/cli.py` 用 stdlib `fcntl.flock`——macOS 无 util-linux 的 flock 命令）。
- **一切模型调用经 LLAAT**（排队 / 并发闸 / 机械判据 / 依赖 / 窗口）转线性；**绝不直连 pi**。
  `common/llaat.py` 与 `kernel/llm.py` 里**不许出现** `subprocess`/`Popen`/`node/bin/pi`/`import pi`。
- **模型只有 bonsai**（`bonsai2-27b-mlx-2bit`）；thinking 一律 `off` 或 `low`（本地模板无 medium）。
- **时间一律 ISO 8601**（只用 `common.clock`）。
- **绝不落 `~/.pi/agent`**（pi 生产目录）；pi 配置面一律在 `<run>/pi-agent/`。

## 2. 唯一真源与「只增事件流」

- 外层真源 `stages.yaml`；内层真源 `kernel/role.yaml`。**二者互不写**。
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
.venv/bin/python3 -m orch.decl stages.yaml          # 打印环节域 / form / covers
bin/orch run --req-id demo                         # 跑编排主循环（真机经 LLAAT）
bin/orch rerun --req-id demo --from 3              # 断点重跑（只重跑未 verified）
.venv/bin/python3 -m unittest discover -s tests    # 全套离线测试
.venv/bin/python3 scripts/demo_t05.py              # T05 A 组（离线）验收复跑
.venv/bin/python3 scripts/smoke_t05.py             # T05 B 组真机 smoke（触闭窗/排队即停）
```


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
