# 修掉：证据引用缺失具体文件路径和行号，无法定位原文

## 需求

修掉：证据引用缺失具体文件路径和行号，无法定位原文

## 上一轮为什么没修掉

C6 核查结果指出‘引文校验未过：无 path:line；全文命中=False’，导致证据指不到原文，属于阻断性缺陷

## 出处

- `/Users/wangjunjie/Desktop/claude/.claude/worktrees/react-opportunity-v0/react/runs/react-20261023-043414-react-pending-table-v0`

## 相关历史证据（RAG 自动检索，仅供探索参考；注意文件日期与冲突提示）
1. /Users/wangjunjie/Desktop/claude/本地LLM体系设计/60-探索系统改造/build/证据-原始/verify-b1-ext.txt › 清掉就等于把证据销毁了再判"你没证据"。（第 33–39 行）
   EXT_ARGS="" for _name in $(print_manifest_names); do _ext="$REPO_DIR/pi-extensions/$_name.ts" [ -f "$_ext" ] || die "清单里点名了扩展，但文件不存在：${_ext}（不静默少挂 —— 少挂一个闸就是夜间整轮失守）" EXT_ARGS="$EXT_ARGS -e $_ext" done [ -n "$EXT_ARGS" ] && echo ">>> 本轮加载 pi 扩展：$(echo "$EXT_ARGS" | tr ' ' '\n' | grep '\.ts$' | xargs 