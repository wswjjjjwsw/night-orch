# ReAct 迭代草案 v1（基于现有 `~/mini/react-run`）

> 日期：2026-11-18
> 对象：**现成的 ReAct 系统** `~/mini/react-run/`（mini 本机，LLAAT `workload=react`），不是新建。
> 依据：`src-81-巨型react自驱循环-设计与边界.md`（魂）、`src-89-…任务化评估.md`（存量核对）、
> `~/night/交接-探索系统-记忆树-20261113.md`（系统定位）、`~/mini/react-run/TOOLS.md`（能力边界）。
> 状态：可施工草案。81 §十一 的"待定"仍不拍。

---

## 0. 一页纸结论

1. **不新建系统**。现有 `react_v3.py` 已经是 81 §二 的反应式循环（决策→执行→验收→学习），
   缺的是 81 §三/§四/§七/§八 这四块**上层能力**。
2. **第一批只做决定账本（I0）**：81 §八 自己写的"先把格式定死"，也是 89 核对后唯一无硬前置的。
3. 其余按 **I1 优先级 → I2 五问（只记录）→ I3 自供料（走 leo-profile）** 排，前置不满足不开工。
4. 三条已拍板的决策见 §9，已同步进 orch `README.md`。

---

## 1. 基线：现有系统到底是什么

```
~/mini/react-run/
├── react_v3.py            226 行 · 四段循环：leo_profile_decide → loop_execute → check_result → learn_from_round
├── light_react_v2.py      153 行 · 轻量版：LLAAT 出 JS → SSH 到 MacBook 跑 ego-browser → 文本验收
├── leo_profile_cli.py      65 行 · ask(prompt, mode=judge|health|opportunity|arbitrate)
├── role_wrapper.py         33 行 · llama() 经 LLAAT，role 固定 document_execute
├── loop_state.json                · round / filled / errors / current_section / visited_sections
├── leo_knowledge.txt              · 每轮学习沉淀，一条规则一行
├── TOOLS.md                       · 硬约束：prompt ≤2000 字、单轮产出 ≤8000 字、失败 2 次放弃
├── audit_demo.py / _state.json    · 自我审计样例
└── deprecated-meta-loop/          · 早期 meta 循环（已弃）
```

- 执行通道：`role_wrapper.py` → `~/mini/llaat/document_client.py` → LLAAT 队列（端口 8903）。
- 判断通道：`leo_profile_cli.py` → `~/night/leo-profile-runtime/leo_runtime.py` → DeepSeek。
- 运行状态：LLAAT 账本 `workload=react` 共 840 条，最后一条 **2026-11-08 18:39 UTC**，之后没跑过。
- 任务形态：`react_v3.py` 当前**绑死一个具体任务**（cgn-campus-fill 表单 8 个 section 的填写），
  不是通用机会机器。

**与 81 的差距（只列缺口，不重复已有）**

| 81 | 现有 | 差距 |
|---|---|---|
| §二 reason→act→observe | ✅ react_v3 四段循环 + loop_state 续接 | 无 |
| §七 刹车 ①②（额度、同错两次） | ⚠️ 只有 `max_rounds` 与"连续 3 轮无红字强推 section" | 无额度上限、无同错计数、无刹车原因记录 |
| §八 决定账本 | ❌ 只有 `loop_state.json`（结果态），没有"砍了什么 + 为什么" | **I0** |
| §三 找活/优先级 | ❌ 任务写死在代码里 | **I1** |
| §四 份量五问 | ❌ 无 | **I2**（只记录） |
| §三-④ meta / §五 健康 | ❌ `deprecated-meta-loop` 已弃 | **I3**（走 leo-profile） |
| §六 开活入口 | ❌ 无 | I3 前置 |
| §九 学习 | ⚠️ `learn_from_round` 只写一句话规则，无结晶/考核 | 排后 |

---

## 2. 迭代主线

### I0 决定账本（唯一现在开工）

- **落点**：`~/mini/react-run/decisions.jsonl`（append-only，一条一轮，不进 git）。
- **一行字段**：
  ```json
  {"schema_version":1,"ts":"...","task_id":"cgn-campus-fill","round":3,
   "proposed":[{"item":"填 姓名","reason":"红字提示必填"}],
   "dropped":[{"item":"先切 section","reason":"当前仍有红字"}],
   "cost":{"worker_secs":12.3,"owner_secs":4.1,"pi_calls":3,"brake":null},
   "outcome":"PASS"}
  ```
- **改动点**（只加不改）：
  - `react_v3.py::run_round` 的 4 个节点各追加一次 `append_decision(...)`；
  - 新增 `decisions.py`（<60 行，纯 stdlib），负责 schema 校验 + 幂等 + 指纹；
  - `TOOLS.md` 增加"每轮必须落账"的硬约束一节。
- **验收**：
  1. 跑 `python3 react_v3.py 2`，`decisions.jsonl` ≥1 行且五要素非空；
  2. `dropped` 不许恒空——人为构造"全采纳"轮，检测器必须报 `dropped_empty_suspect`；
  3. 能按 `item` 定位某条被砍的活；
  4. 零回归：`loop_state.json`、`leo_knowledge.txt` 行为不变。
- **回退**：删掉 `append_decision` 调用即回到现状。

### I1 优先级算出来（吃账本的列）

- **落点**：新增 `priority.py`，读 `decisions.jsonl` + `~/Desktop/claude/issues/issues.csv`，
  产出 `priority.jsonl`（每项得分拆解 + 命中的覆盖规则）。
- **先做两条硬覆盖**：① 同一问题出现次数超阈值压过模型判断；② 健康类无条件最高。
- **附带刹车**：把 `max_rounds` 扩成三条机械条件，`brake` 字段记"被哪条刹的"。
- **验收**：同一批账本重算三次结果一致；把某条频率调到阈值上排名必须跳变（阳性），阈值下一格不跳（阴性）。

### I2 份量五问（只记录，不决策）

- **落点**：`sizing.py`，每轮对候选活记录五问：改多少行 / 会设计成什么架构 / 不做会怎样 / 收益 / 影响面。
- **只写入账本，不改变流程**——81 §十一-1 明确划线要等轻/重各跑一遍。
- **影子对照**：被判"轻"的活按 `REACT_SHADOW_RATE`（默认 0.1）丢进重流程，记录两边差异。
- **验收**：五问字段落账；采样率设 0 时对照必须 0 次（阴性）；设 1.0 时每轮都对照（阳性）。

### I3 自供料（健康 + meta，统一走 leo-profile）

- **落点**：`selfsupply.py`：
  - 健康：`leo_profile_cli.ask("系统现在健康吗？", mode="health")`，读 LLAAT 账本 + `decisions.jsonl` 异常；
  - meta：`mode="opportunity"` 产出带 `because` 的任务，**只产出不执行**。
- **前置**：I0 账本可用（否则健康判断没有原料）。
- **验收**：无 `because` 的 meta 任务直接拒收；产出只进待审队列，不自动开工。

---

## 3. 分批与顺序

| 批次 | 内容 | 为什么这个顺序 | 做错代价 |
|---|---|---|---|
| **B0 基线复核** | 重跑 `react_v3.py 1`（dry 模式不写文件）；核对 LLAAT 8903 健康；确认 `leo_profile_cli` 可用 | 最后活动是 11-08，先确认还能跑 | 极低，只读 |
| **B1 账本 I0** | `decisions.py` + 4 个写入点 + 检测器 + 阴性对照 | 后面三件都吃账本 | 低：只加账，不改行为 |
| **B2 优先级 I1 + 刹车③** | `priority.py` + 三条机械刹车 | 有账本才有算分原料 | 中：顺序会变，可回退到 `max_rounds` |
| **B3 五问记录态 I2** | `sizing.py` + 影子对照采样 | 不决策，纯采集 | 低 |
| **B4 自供料 I3** | `selfsupply.py` 走 leo-profile | 有账本 + 优先级才好判断 | 中：会自己产任务，但只进待审 |

每批固定动作：先写判据 → 再写阴性对照 → 再实现 → 跑一次真实轮 → 更新本文"已验"列。

---

## 4. 测试设计（怎么测这个 react）

### L1 单点
| 测什么 | 命令 | 阳性 | 阴性 |
|---|---|---|---|
| 账本写入 | `cd ~/mini/react-run && python3 react_v3.py 2` | ≥1 行、五要素非空 | "全采纳"轮 → `dropped_empty_suspect` |
| 幂等 | 同一 `(task_id, round)` 写两次 | 只 1 行 | 不同 round 写两次 → 2 行 |
| 指纹去重 | 同一活换说法提 3 次 | 第 3 次标 `stale` | 换目标文件 → 不算 stale |
| 刹车 | 连续注入同一错误 | 第 2 次后停 | 两种不同错误 → 不停 |

### L2 闭环
- 一轮完整循环：`decisions.jsonl` 与 `loop_state.json` 的 `round` 必须一致。
- 进程被杀后重跑：账本不重复落行（与 orch journal 的 kill -9 用例同源）。
- 连续 3 轮零新增产出：触发刹车，`brake=no_new_work`。

### L3 端到端
- 用现有表单任务跑一轮不再绑死：把 task 配置外置成 `task.json`（`react_v3.py` 里 section 列表与 taskSpace 名现在写死）。
- 对接 orch 新栈：ReAct 作为调用方走 `DesignService.submit → status → advance(max_stages=N)`，禁止 `run + stdout`。
- **阴性对照**：把交付目录设只读 → 必须明确失败并落 `outcome=FAILED`，不许 rc=0。

### 架构侧
```bash
ssh macmini 'cd ~/night/orch && PYTHONPATH=src .venv/bin/python3 tools/check_layers.py'
```

---

## 5. Leo 没考虑到的细节

1. **`dropped` 恒空的假账**：最容易退化成"只记干了什么"；必须把空 `dropped` 当可疑信号而不是正常态。
2. **刹车判据与执行形态错配**：按"多久没新输出"判死会误杀静默执行的 worker（tree-13 已实证）；
   `cost.brake` 必须记录"被哪条闸刹的"。
3. **判轻的失败是静默的**：影子对照要常开、采样率可临时拉满。
4. **账本 schema 会变**：第一版带 `schema_version`，配只读迁移脚本。
5. **重复提议**：活指纹（归一化标题 + 目标文件 + 目标状态），同指纹第 N 次标 stale。
6. **汇报异常优先**：一天一次，先报"要你裁的"和"自己刹停的"，流水放附录。
7. **幂等与重放**：`(task_id, round)` 唯一；进程被杀重跑不重复落行。
8. **成本口径统一**：`worker_secs / owner_secs / pi_calls` 同一时钟同一计数点。
9. **任务外置**：`react_v3.py` 现在写死 `cgn-campus-fill`/`p7`/8 个 section，
   不先外置成配置，I1/I2/I3 全都只能对着这一单调参。
10. **两条链别混**：`~/mini/react-run`（v3，本草案对象）与 MacBook `react-opportunity-v0/react`
    （supervisor 版）是两条链；`react_v3` 改动不要假设 supervisor 那边同步。

---

## 6. 可合并的点

| 合并 | 原来两条 | 省掉什么 |
|---|---|---|
| 一次评估，两列输出 | §三 优先级、§四 份量 | 同一批候选活评估两次、两份缓存、两个不一致点 |
| 自供料通道 | §五 健康、§三-④ meta | 两条"发现→产任务"管道，共用"有出处、只产出不执行"的闸 |
| 账本即决策表原料 | §八 账本、§五 决策表自扫 | 一套重复存储 |
| 一个查询接口两种视图 | §九 学习、每日汇报 | 两个各写各的读侧 |

---

## 7. 待定（不拍）

- 81 §十一-1 五问怎么划线
- 81 §十一-2 每天汇报什么、什么格式
- 81 §十一-3 "健康"怎么定义
- 81 §十一-4 大/小模型接力的桥
- 本稿新增：影子对照默认采样率（已定 0.1，但样本量多少才算够仍待定）；账本保留期与归档

---

## 8. 与 orch 六层新栈的接入

- ReAct 是**调用方**，不再直接调 `bin/orch` 子进程读 stdout；改走公开合同：
  `design_system.entrypoints.integration.service.DesignService` 的 `submit / status / advance`。
- 账本由 ReAct 自己落（§9 决策 1），orch 侧只读汇总，不重复记账。
- 验收命令：
  ```bash
  ssh macmini 'cd ~/night/orch && PYTHONPATH=src .venv/bin/python3 tools/check_layers.py'
  ssh macmini 'cd ~/night/orch && .venv/bin/python3 -m unittest discover -s tests'
  ```

---

## 9. 已拍板（2026-11-18，已写入 orch `README.md`）

1. **账本落执行侧**：`~/mini/react-run/decisions.jsonl`，append-only；orch 只读汇总。
2. **影子对照默认采样率 1/10**：`REACT_SHADOW_RATE=0.1`，可临时调到 1.0，设 0 关闭。
3. **自供料走 leo-profile**：`mode="health"` 做健康、`mode="opportunity"` 产 meta 任务；只进待审队列。

**下一步**：B0 基线复核 → B1 账本。B1 完成后本稿更新"已验"列。

---

## 10. 进度（2026-11-18 已验）

| 批次 | 状态 | 落点 | 验证证据 |
|---|---|---|---|
| B0 基线复核 | ✅ | — | LLAAT `/health` ok（`window_open=false`，夜间窗口外）；`role_wrapper` / `react_v3` 均可导入 |
| B1 决定账本 | ✅ | `decisions.py` | 4 个出口（NOOP/PASS/REWORK/FAILED）均落账；`(task_id, round)` 幂等；`dropped` 记录"其余红字排队"；`check` 能报缺轮/重复/恒空 |
| 任务外置 | ✅ | `tasks/cgn-campus-fill.json` | `REACT_TASK` 切换；未知任务回退默认且 `page=p7` 不变 |
| B2 优先级 + 刹车 | ✅ | `priority.py` / `brakes.py` | 算分确定性、频率阈值跳变、健康类硬覆盖、被砍次数加分；四条刹车线接入 `run_loop`，`cost.brake` 落账（含 `no_new_work` / `same_error_twice` 两条端到端桩测） |
| B3 五问 + 影子 | ✅ | `sizing.py` | 五问字段校验；`should_shadow` 对 `(task_id, round)` 稳定可复现；rate=0 恒 0、rate=1 恒 1 |
| B4 自供料 | ✅ | `selfsupply.py` | health / meta 走 `leo_profile_cli.ask`；无 `because` 直接拒收；只写 `pending.jsonl`，不执行 |

离线测试：**45 项全绿**（macmini Python 3.9 与 MacBook 3.13 各跑一次），其中 13 项覆盖循环本体（四类出口、刹车、落账幂等、任务配置、选择器清洗、页面丢失）。

### 真实跑通（2026-11-18 11:10–11:20）

用本地冒烟表单（`http://127.0.0.1:8765/form.html`，两个必填项）跑真实链路，模型走 LLAAT（白天可用，**不需要夜间窗口**）：

```
Round 1  姓名=张三   fill   验收通过
Round 2  性别=男     select 验收通过
Round 3  无红字 → 已是最后 section → NOOP → 任务完成
共跑 3 轮，已填：['姓名', '性别']
```

账本 `check`：`total=3 / duplicates=0 / round_gaps=0 / outcomes={PASS:2, NOOP:1}`。

真实任务 `cgn-campus-fill` 也跑了：它的 space 里 **p7 已不存在**（只剩 p1）。旧代码会把它吞成"无红字，本 section 完成"，
第一次真跑时确实误报过；补上 `page label not found` / `managed pages in task space` 两个失败标记后复验：

```
Round 1  快照不可用，本轮判失败 → FAILED / snapshot_failed
Round 2  同上（同一错误指纹）   → 刹车 same_error_twice
共跑 2 轮，已填：[]
```

账本两行 `outcome=FAILED`、`proposed` 为"取快照/无法读取页面状态"，第二轮 `cost.brake=same_error_twice`——
配置漂移现在会被明确刹停，不再伪装成完成。

### 真跑暴露并修掉的问题

| 问题 | 修法 |
|---|---|
| ego-browser 路径写死 `0.6.2.5`，实际已升到 `0.6.3.14` | 改用 `Versions/Current/Helpers/ego-browser` |
| 快照失败被当成"无红字" | `snapshot_ok()` + `snapshot_failed` 判失败 |
| 切 section 异常被 `except: pass` 吞掉 | 记 `FAILED / switch_section_failed`，且失败轮不许判完成 |
| 选择器里的双引号拼坏 JS | 选择器/值统一 `json.dumps` 转义 |
| 模型输出 `css:select[ref='36']` 这类非法选择器 | `normalize_selector()` 清洗 + select 按"含目标 option"回退 |
| 下拉框用 click/fill 操作 | 新增 `select` 工具，且只认真正的 `<select>` |
| 任务页需要先打开 | 任务配置新增 `start_url`，仅首轮 goto |
| 冒烟跑污染正式账本/状态 | `REACT_DECISIONS` / `REACT_STATE` 环境变量隔离 |
| `page label not found` 不在失败标记里，缺页仍报"完成" | 补标记 + 单测 `test_missing_page_label_is_snapshot_failed` |

改动已提交到 `~/mini` 仓库：`26aba2b`（主体）、`d33e47f`（缺页修复 + 单测）、`4487a77`（react-run 源码全部入库，运行时状态已 gitignore）。

改动前备份：`react_v3.py.bak-20261118-decisions`、`TOOLS.md.bak-20261118-decisions`。

**还没做的（都要真实环境，不是代码问题）**：

1. **真实任务页**：`cgn-campus-fill` 的配置指向 `p7`，但该 space 现在只有 `p1`，且已被冒烟页占住。
   真实表单页已不在浏览器里，磁盘和浏览器历史上也找不到 URL（Chrome/Safari 历史受系统权限限制读不到）。
   要跑真任务需要：给 `tasks/cgn-campus-fill.json` 填 `start_url`，或先把表单页开出来再改 `page` 指向；
2. 五问答案的真实采集（要模型作答，当前只有记录口）；
3. `selfsupply` 的真实 DeepSeek 调用（当前只验了打桩路径）。
