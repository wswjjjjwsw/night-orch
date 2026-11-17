"""kernel.prompts —— 组装 role_prompt + context + 契约段（``ctx_budget`` 只在此处使用）。

照 76 §2.5 / §3.3 / §七实现：

* 一次 act 的 prompt = **role_prompt（方法文件正文）+ context（上游/树状态）+ 契约段**；
* **契约段逐字照 76 §3.3**（四种 act：merge / spawn / plan / leaf），供模型照着吐 JSON；
* ``ctx_budget``（prefill 上限，token）**只在这里用** —— 它就是"给这个节点注入多少上下文"
  这道闸（76 §七：``ctx_budget`` 在驱动器拼 prompt 时卡，**不是** ``max_tokens``）。

token 估计：本层无分词器，按 :data:`CHARS_PER_TOKEN` 粗估（取自 76「8366 字符 ≈ 4000 tok」
的实测量级），报告里注明是估计值。**截断只动 context**，role_prompt 与契约段完整保留。
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

__all__ = [
    "CONTRACT_TEXT",
    "CHARS_PER_TOKEN",
    "SECTION_ROLE",
    "SECTION_CTX",
    "SECTION_CONTRACT",
    "contract_block",
    "est_tokens",
    "truncate_to_tokens",
    "assemble",
    "assemble_report",
]

# ── 章节标记（稳定，供快照对比）─────────────────────────────────────────
SECTION_ROLE = "# 角色方法（role_prompt）"
SECTION_CTX = "# 上下文（context）"
SECTION_CONTRACT = "# 输出契约（act=%s）"

# 字符 → token 的粗估比（无分词器）。取 76 的物证：执行型 8366 字符 ≈ 4000 tok。
CHARS_PER_TOKEN = 2.0

# 截断提示（统一标记，便于快照识别）
TRUNC_MARK = "\n…（context 因 ctx_budget 被截断）"

# ── 四种契约段：逐字照 76 §3.3（含 JSON 注释与"必填"口径，一字不改）─────
CONTRACT_TEXT: Dict[str, str] = {
    "merge": """```json
{
  "去向": "再派" | "切分" | "收束",
  "reply": "20~200 字（本轮收拢结论）",
  "未决": [{"type": "缺信息|冲突|超范围|判不了", "what": "一句话", "why": "一句话"}],
  "下一批要点": ["每块一句话 —— 只给要点，不给细节"],   // 去向=再派/切分 时必填
  "切分目标": ["node_id"],                              // 去向=切分 时必填
  "uncovered": [{"what": "…", "why": "…"}],             // 去向=收束 时必填（D3）
  "对审计发现": [{"item": "…", "处置": "解掉|上冒|记未决", "说明": "…",
                  "建议": "继续派|切分|收束"}]   // 本轮有审计发现时必填；`建议` 仅形状审查（§5.6）填
}
```""",
    "spawn": """```json
{
  "children": [
    {"目标": "这个子要完成什么（一句话，具体）",
     "gap": "关联的 Gap / 要回答的问题（没有就省略）",
     "期望": "期望结果与验收含义（父据此判断是否可用）",
     "role": "执行"}                      // role 可选；不写由 Harness 按策略定
  ]
}
```
// ★ 最小合同：只给模型独有的信息。节点 id / parent / 深度 / 计数 / 权限 /
//   预算 / 契约版本 / 路径等机械字段**全部由 Harness 生成**，不要写。
// ★ role 可选：规划 / 决策 / 执行 / 调研 / 审计；Harness 按父权限与策略校验并落实，
//   模型不得自行授权。wp 可选；不写时 Harness 按未覆盖的工作包兜底。
// ★ 同一逻辑派发重复出现时，Harness 会直接返回已有结果引用（不空转）；
//   真正要返工请使用新目标/新 Gap 或显式 rework 标识。""",
    "plan": """```json
{
  "要点": ["这一层要回答哪几块 + 每块一句话"],
  "直接交付": true,                       // 可选：任务不需要分治时写 true（零叶完整交付）
  "work_packages": [{
    "id": "WP1",
    "title": "这一包做什么",
    "covers": ["3","4"],                  // 可选：关联阶段，不是覆盖义务
    "required_sections": ["必答小节1","必答小节2"],
    "acceptance": "拿什么判这一包做完",
    "source_refs": ["src-xx.md:12-18"],
    "contracts": ["共享字段/接口/不变量（别的包按这个写）"],
    "depends_on": ["WP2"],
    "failure_modes": ["这一包最可能怎么失败"],
    "decisions": ["已拍定的设计取舍（可选）"],
    "section_questions": {"必答小节1": "执行叶子写这一节前必须先回答的问题"}
  }],
  "merge_points": ["跨包合并点"],
  "test_plan": ["怎么验证"],
  "open_questions": ["还要谁拍板"]
}
```
// ★ 包的数量由问题决定，不要求固定 8~10 个，也不要求覆盖阶段编号。
// ★ 不写 work_packages 时请写 "直接交付": true，由驱动器让根直接产出正文。
// ★ 非根父：work_packages 是这一包的 2~3 个子节（id 用 WPx.y），不要重复整棵树的包。""",
    "leaf": """```json
{
  "reply": "20~200 字",
  "未决": [{"type": "…", "what": "…", "why": "…"}],
  "doc": "正文（role.may_write 时）",
  "edits": [{"path":"…","section":"…","before_hash":"…","after_text":"…"}]
}
```""",
}

_ACT_TO_CONTRACT = {
    "plan": "plan",
    "spawn": "spawn",
    "merge": "merge",
    "leaf": "leaf",
    None: "leaf",  # 叶子 role 无 act ⇒ 用 leaf 契约
}


def contract_block(act: Optional[str]) -> str:
    """返回某 act 的契约段（逐字照 76 §3.3）。

    Raises:
        ValueError: 未知 act。
    """
    key = _ACT_TO_CONTRACT.get(act)
    if key is None:
        raise ValueError("未知 act：%r（应为 plan/spawn/merge/leaf）" % (act,))
    return CONTRACT_TEXT[key]


def est_tokens(text: str) -> int:
    """粗估 token 数（无分词器；按 :data:`CHARS_PER_TOKEN`）。"""
    if not text:
        return 0
    return int(len(text) / CHARS_PER_TOKEN)


def truncate_to_tokens(text: str, max_tokens: int) -> Tuple[str, bool]:
    """把 ``text`` 截到约 ``max_tokens``（返回 (文本, 是否截断)）。"""
    if max_tokens <= 0:
        return "", bool(text)
    limit_chars = int(max_tokens * CHARS_PER_TOKEN)
    if len(text) <= limit_chars:
        return text, False
    return text[:limit_chars] + TRUNC_MARK, True


def assemble_report(
    role_prompt: str,
    context: str,
    act: Optional[str] = None,
    *,
    ctx_budget: Optional[int] = None,
    max_chars: int = 90000,
) -> Dict[str, Any]:
    """组装 prompt 并返回报告（含各段字符/token 估计、是否截断）。"""
    role_prompt = role_prompt or ""
    orig_context = context or ""
    block = contract_block(act)
    act_label = act if act is not None else "leaf"

    context = orig_context
    truncated = False
    if ctx_budget is not None:
        context, truncated = _fit_context(
            role_prompt, orig_context, block, act_label, int(ctx_budget)
        )
    # ★ 2026-10-18 18:10：LLAT 的硬上限是**字符数**，不是 token。ctx_budget=32768 tok
    #   会放行 ~65K 字符的 prompt，而 LLAAT 在 24K 字符就整单拒收 —— 根节点第一拍
    #   因此直接「环境失败」三次、整棵树 3 秒收工。这里按 LLAAT 的上限再卡一次字符数，
    #   宁可截 context，也不要把整单交给 LLAAT 去拒。
    max_chars = max(1000, int(max_chars or 90000))
    if len(_render(role_prompt, context, block, act_label)) > max_chars:
        context, tr2 = _fit_chars(role_prompt, context, block, act_label, max_chars)
        truncated = truncated or tr2

    text = _render(role_prompt, context, block, act)
    return {
        "text": text,
        "act": act,
        "ctx_budget": ctx_budget,
        "role_tokens": est_tokens(role_prompt),
        "contract_tokens": est_tokens(block),
        "context_tokens": est_tokens(context),
        "total_tokens": est_tokens(text),
        "truncated": truncated,
        "chars_per_token": CHARS_PER_TOKEN,
    }


def assemble(
    role_prompt: str,
    context: str,
    act: Optional[str] = None,
    *,
    ctx_budget: Optional[int] = None,
    max_chars: int = 90000,
) -> str:
    """组装一次 act 的 prompt 正文（role_prompt + context + 契约段）。"""
    return assemble_report(role_prompt, context, act, ctx_budget=ctx_budget,
                           max_chars=max_chars)["text"]


# ── 内部 ─────────────────────────────────────────────────────────────────
def _render(role_prompt: str, context: str, block: str, act: Optional[str]) -> str:
    """三段渲染（段落标记稳定）。"""
    act_label = act if act is not None else "leaf"
    parts = [
        SECTION_ROLE + "\n" + (role_prompt or "").strip(),
        SECTION_CTX + "\n" + (context or "").strip(),
        (SECTION_CONTRACT % act_label) + "\n" + (block or "").strip(),
    ]
    return "\n\n".join(parts) + "\n"


def _fit_chars(
    role_prompt: str, orig: str, block: str, act_label: str, max_chars: int
) -> Tuple[str, bool]:
    """按**字符数**再收一次 context（LLAT 的上限是字符，不是 token）。"""
    def total(ctx: str) -> int:
        return len(_render(role_prompt, ctx, block, act_label))

    if total(orig) <= max_chars:
        return orig, False
    lo, hi, best = 0, len(orig), -1
    while lo <= hi:
        mid = (lo + hi) // 2
        cand = orig[:mid] + TRUNC_MARK
        if total(cand) <= max_chars:
            best = mid
            lo = mid + 1
        else:
            hi = mid - 1
    if best < 0:
        return "", True
    return orig[:best] + TRUNC_MARK, True


def _fit_context(
    role_prompt: str, orig: str, block: str, act_label: str, budget: int
) -> Tuple[str, bool]:
    """把 context 收窄到「渲染后总 token ≤ budget」；**只动 context**。

    用二分求能放下的最长前缀；若连空/标记都放不下（role_prompt + 契约已占满预算），
    则把 context 置空。
    """
    def total(ctx: str) -> int:
        return est_tokens(_render(role_prompt, ctx, block, act_label))

    if total(orig) <= budget:
        return orig, False

    lo, hi, best = 0, len(orig), -1
    while lo <= hi:
        mid = (lo + hi) // 2
        cand = orig[:mid] + TRUNC_MARK
        if total(cand) <= budget:
            best = mid
            lo = mid + 1
        else:
            hi = mid - 1

    if best < 0:
        # 预算被 role_prompt + 契约占满 ⇒ context 置空
        return "", True
    return orig[:best] + TRUNC_MARK, True
