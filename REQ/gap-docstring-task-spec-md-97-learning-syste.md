# 修掉：docstring 引文文件名错误：task-spec.md 应为 97-learning-system-final.m

## 需求

修掉：docstring 引文文件名错误：task-spec.md 应为 97-learning-system-final.m

## 上一轮为什么没修掉

来源摘录 97-learning-system-final.md:339 逐字为「交互原始料（Claude Desktop audit.jsonl / Claude CLI / hermes / workbuddy）没有统一打捞目录，也没有打捞脚本——这一条最挡路，因为漏斗的输入是它。」，该文本位于 97-learning-system-final.md 而非 task-spec.md；交付物将其归于 task-spec.md:339，文件名矛盾。

## 出处

- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-050128-learning-harvest-v0`

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/decision-log.md › Decision Log — 决策日志 > 2026-09-21 · 复验 loop 文档重写返工（打回后）：有条件通过（让步接收，主控 6/6 全过）（第 166–166 行）
   - 依据：独立核验——① 三组缺口全关：state.json 已归「v4 前遗留、不写不读」（loop.py 5 处命中全是「不读」否定句）、--resume 已正名「空转参数、无任何行为」（5 处命中全在签名/透传/argparse，_run_task 体内 0 次使用）、assert 已改「代码里没有 assert」（grep=0，真机制 validate_task raise SystemExit）。② 全篇扫描未见新缺口：状态取值 8 个逐个对 derive_task_state() 函数体全中、目录结构 11 项 + runs/ 8 个文件名逐个对真实产出全真、对照表 10 行查证命