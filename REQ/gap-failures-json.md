# 修掉：命令/路径不存在：failures.json

## 需求

修掉：命令/路径不存在：failures.json

## 上一轮为什么没修掉

在 ['/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0', '/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react', '/Users/wangjunjie'] 下都找不到 failures.json

## 出处

- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-025952-react-lifecycle-v0`

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/skills-repo/autonomous-ai-agents/dsh-usage/SKILL.md › DSH CLI Usage（DeepSeek Harness 命令行用法） > Pitfalls（第 83–84 行）
   - **插件路径缺 package.json 会炸（0.1.5 起）**：新版有「插件包清单」功能，请求时向上找最近的 package.json 并要求 name+version 齐全。`~/.dsh/profiles/web/ponytail-dsh/` 只有 `index.js`，会走到 `~/.dsh/profiles/web/package.json`（有 name 无 version）→ 报 `REQUEST_EXTENSION: DeepSeek request extension preparation failed`，所有会话起不来。修法：给插件目录补一个带 name+vers