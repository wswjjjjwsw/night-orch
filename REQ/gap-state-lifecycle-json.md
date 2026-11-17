# 修掉：命令/路径不存在：state/lifecycle.json

## 需求

修掉：命令/路径不存在：state/lifecycle.json

## 上一轮为什么没修掉

在 ['/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0', '/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react', '/Users/wangjunjie'] 下都找不到 state/lifecycle.json

## 出处

- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-025952-react-lifecycle-v0`

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/loop/README.md › Loop 系统 — 使用说明 > 已废止概念（不要再引入）（第 197–204 行）
   | 概念 | 状态 | 处理 | |---|---|---| | `check` 字段（task.json） | **v2 废除** | 写了不执行。已从全部 task.json 移除 | | `checks[]` 声明式断言 | **随 v2 断言体系一并废除** | 原语库 `checker.py` 已删除 | | `*-check.sh` 手写检查脚本 | **v3 废除** | 已全部删除（曾因 3 次误杀被 Leo 定性「后检查毫无价值」） | | `execute.sh` | **v3 废除** | 新任务不写脚本；`execute` 字段仅历史兼容 | | `state.json
2. /Users/wangjunjie/Desktop/claude/skills-repo/autonomous-ai-agents/dsh-usage/SKILL.md › DSH CLI Usage（DeepSeek Harness 命令行用法） > Pitfalls（第 83–84 行）
   - **插件路径缺 package.json 会炸（0.1.5 起）**：新版有「插件包清单」功能，请求时向上找最近的 package.json 并要求 name+version 齐全。`~/.dsh/profiles/web/ponytail-dsh/` 只有 `index.js`，会走到 `~/.dsh/profiles/web/package.json`（有 name 无 version）→ 报 `REQUEST_EXTENSION: DeepSeek request extension preparation failed`，所有会话起不来。修法：给插件目录补一个带 name+vers