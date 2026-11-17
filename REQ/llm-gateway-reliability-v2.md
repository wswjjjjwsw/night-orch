把本地 LLM 体系做成一套可长期无人值守的网关：bonsai 主路径、ccswitch 多级 fallback、LAAAT 串行队列、可观测与回归测试；要求便宜、稳定、可自动恢复、不耦合 Hermes。

EXPLORE_ENTRY_SOP=off

---


---

## 零、本单要做什么

对现有的「本地 bonsai + ccswitch + LAAAT + Claude Code」做一次**可靠性设计细化**，
输出一份**可以照着施工的迭代计划**（不是泛泛的原则）。重点回答：

1. 主路径（bonsai / LLAAT / Claude agent）在什么条件下会坏？坏了以后谁接？
2. ccswitch 的多级 fallback 队列怎么排、怎么判健康、怎么回到本地、怎么防止来回抖？
3. Claude Code 作为 agent 时，怎么保证**不拉子代理、不偷偷走远端小模型**？
4. 可观测性要记哪些字段、放在哪、怎么从账本里看出一次坏掉的全过程？
5. 成本/配额怎么设上限？哪些免费档不能用（GLM 免费档已明确排除）？
6. 怎么用**可执行的命令**验证每一层（含阴性对照）？

## 一、边界（别越）

- **不耦合 Hermes**：HKBU 只作为一个独立 provider（key 已单独放到 mini 的 600 文件），
  不要在运行时读 `~/.hermes/config.yaml`。
- **本地优先**：远端只做 fallback；不允许为了省事把主路径默认改到远端。
- **不质疑本地模型选型**：bonsai2-27b 是既定前提；只在 OOM / 超时这类工程边界上调整。
- **不选 GLM 免费档**（不稳定）；阿里云 token plan 目前 403 不可用。
- 不要求改业务代码；这是基础设施/编排层的设计。

## 二、读哪里

- `src-01-current-system.md` —— 当前组件、端口、文件、配置。
- `src-02-observed-failures.md` —— 今晚实测到的失效与修复（证据优先）。
- `src-03-requirements.md` —— 需求、非目标、验收口径。
- `src-04-baseline-tests.md` —— 可以原样跑的命令与判据。
