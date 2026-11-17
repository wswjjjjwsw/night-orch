"""orch.rag —— 本拍材料的**检索层**：切块 → 按 query 选块 → 拼成 L2 的摘录。

★ 为什么有它（2026-10-18 实测，不是推测）：
  环节 0 实跑三轮，`write` 调用 **0 次**，输入从 6,751 一路涨到 24,907 tokens（占 26K 上限
  96%）。摊开会话看它读了什么：`src-81`（248 行）整篇读 1 次 + 分段读 4 次覆盖整篇，
  `src-89`（98 行）整篇 1 次 + 分段 2 次覆盖整篇 —— **read 覆盖 690 行，材料只有 396 行**。
  即：它把材料通读了 1.7 遍，预算全花在「读」上，轮不到「写」。
  而环节 0 的活是「界定问题」，不需要记住 248 行里的每个细节。

★ 为什么先不上向量（owner 一度想直接上 RAG，这里说清取舍）：
  本场景材料是 2~5 份、12K 字、章节结构清晰、且满是专有名词（「决定账本」「机会机器」）。
  这种规模下**章节切块 + 关键词打分**已经够用，而且是：零外部依赖、毫秒级、结果确定可复现。
  向量检索留了接口（``score_chunk``），等材料规模真的上去再换 —— 那时改一个函数即可。

切块规则：按 Markdown 标题切，标题太深或块太长就再切，保证每块 ≤ ``MAX_CHUNK_CHARS``。
每块保留 ``文件:起止行``，摘录里带出去，模型要回原文核对时能精确 read 那一段。
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

MAX_CHUNK_CHARS = 700          # 单块上限：够一段话，又不至于把上下文塞满
MIN_CHUNK_CHARS = 80           # 太碎的块（标题行之类）不参与检索
TOP_K = 8                      # 摘录里带几块
PER_FILE = 3                   # 同一个文件最多贡献几块（防 REQ 词频霸榜）
MAX_TOTAL_CHARS = 1800        # 摘录总字数上限（超了会被 prompt 预算截断，尾巴就没了）
SNIPPET_CHARS = 420            # 每块在摘录里最多占多少字

_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_CJK = re.compile(r"[一-鿿]")
_STOP = set(
    "的了和是在有与或为对于把被就不也很都还及及其之上下中我们要你他她它们这那些个".split()
)


@dataclass
class Chunk:
    """材料的一段。``path`` 绝对路径，``start``/``end`` 是 1 起的行号。"""
    path: str
    title: str
    start: int
    end: int
    text: str

    @property
    def where(self) -> str:
        return "%s:%d-%d" % (self.path, self.start, self.end)


@dataclass
class Scored:
    chunk: Chunk
    score: float
    hits: List[str] = field(default_factory=list)


def split_chunks(path: str, text: str) -> List[Chunk]:
    """按 Markdown 标题切块；超长块再按行号硬切。"""
    lines = text.splitlines()
    out: List[Chunk] = []
    title = ""
    buf: List[str] = []
    start = 1

    def flush(end_line: int) -> None:
        body = "\n".join(buf).strip()
        if len(body) >= MIN_CHUNK_CHARS:
            out.append(Chunk(path=path, title=title or "(开头)", start=start, end=end_line,
                             text=body))

    for i, raw in enumerate(lines, 1):
        m = _HEADING.match(raw.strip())
        if m:
            flush(i - 1)
            title = m.group(2).strip()
            buf = [raw]
            start = i
        else:
            buf.append(raw)
        # 单个块已经超长 ⇒ 先落盘，再从当前行另起一块
        if sum(len(x) for x in buf) > MAX_CHUNK_CHARS:
            flush(i)
            buf = []
            start = i + 1
            title = title + "（续）"
    flush(len(lines))
    return out


def _tokens(text: str) -> List[str]:
    """粗切词：英文/数字按词，中文按 2-gram（够用且不引依赖）。"""
    low = text.lower()
    toks = re.findall(r"[a-z][a-z0-9_\-]{1,}", low)
    cjk = _CJK.findall(text)
    for i in range(len(cjk) - 1):
        toks.append(cjk[i] + cjk[i + 1])
    return [t for t in toks if t not in _STOP]


def score_chunk(chunk: Chunk, query_toks: List[str]) -> Scored:
    """关键词打分（BM25 简化版）：tf × idf 的近似，命中词一并带出去给模型看。"""
    toks = _tokens(chunk.text + " " + chunk.title)
    if not toks or not query_toks:
        return Scored(chunk, 0.0, [])
    tf: Dict[str, int] = {}
    for t in toks:
        tf[t] = tf.get(t, 0) + 1
    hits = [t for t in query_toks if t in tf]
    if not hits:
        return Scored(chunk, 0.0, [])
    n = len(toks)
    s = 0.0
    for t in hits:
        # 标题命中加权：标题里的词更能代表这块讲什么
        s += (1.0 + math.log(1 + tf[t])) * (2.0 if t in chunk.title.lower() else 1.0)
    s /= math.sqrt(max(n, 1))          # 长块轻微降权，避免「整篇大块」通吃
    return Scored(chunk, s, hits[:6])


def retrieve(chunks: Iterable[Chunk], query: str, top_k: int = TOP_K,
             per_file: int = PER_FILE) -> List[Scored]:
    """返回 top_k 块；按分数降序，分数相同时按位置升序（结果确定）。

    ★ ``per_file`` 配额是必需的：REQ 里有用户原话，词频天然最高（react/loop 反复出现），
      不限配额的话**需求文件会把设计稿全挤掉** —— 2026-10-18 实测前两名都是 REQ 的块。
    """
    qt = _tokens(query)
    scored = [score_chunk(c, qt) for c in chunks]
    hit = [s for s in scored if s.score > 0]
    if not hit:
        return []
    hit.sort(key=lambda s: (-s.score, s.chunk.start))
    used: Dict[str, int] = {}
    out: List[Scored] = []
    for s in hit:
        key = s.chunk.path
        if used.get(key, 0) >= per_file:
            continue
        used[key] = used.get(key, 0) + 1
        out.append(s)
        if len(out) >= top_k:
            break
    return out


def snippet(sc: Scored, limit: int = SNIPPET_CHARS) -> str:
    """块内取与 query 最相关的窗口：命中词第一次出现附近展开 ``limit`` 字。"""
    text = sc.chunk.text
    if len(text) <= limit:
        return text
    best_at = 0
    for t in sc.hits:
        at = text.find(t)
        if at >= 0:
            best_at = max(0, at - limit // 4)
            break
    out = text[best_at:best_at + limit]
    if best_at > 0:
        out = "… " + out
    if best_at + limit < len(text):
        out = out + " …"
    return out


def render(chunks: List[Chunk], query: str, top_k: int = TOP_K) -> str:
    """渲染成 L2 的「材料摘录」段。空结果返回 ""（调用方据此改回原口径）。"""
    picked = retrieve(chunks, query, top_k)
    if not picked:
        return ""
    # 总量兜底：块多了就收窄每块的窗口，保证摘录不失控
    budget = max(200, MAX_TOTAL_CHARS // len(picked))
    lines = ["## 材料摘录（按本拍要什么，从上游材料里选出来的）", ""]
    # ★ 2026-10-18 13:30 改写：原版是「不许读 / 会被挡回」的**威胁式门禁**，
    #   agent 无法核验 ⇒ 它只能不信摘录 ⇒ 转而用 grep 把整篇啃完（门禁越严，它越要绕）。
    #   现在改成「给能力」：摘录是原文逐字 + 随时可用 recall 取更多，且明说比 grep 好在哪。
    lines.append("★★ 下面是**材料原文逐字摘录**（照抄，没改写），可以直接引用。")
    lines.append("")
    lines.append("★★ 想看更多原文，用 **`recall` 工具**：`recall(\"你想找什么，说人话就行\")`。")
    lines.append("  它返回**逐字原文 + 出处（文件:起止行）**，还能用 `expand` 前后多取几块。")
    lines.append("  比 grep 好在这三点：① 不用猜关键词，说人话就行；② 给你完整段落而不是散行；")
    lines.append("  ③ 不占你的读取预算，想查几次查几次。")
    lines.append("  ★ 它检索的就是下面这些摘录背后的同一份索引 —— 取回来的和这里逐字对得上。")
    lines.append("")
    for i, sc in enumerate(picked, 1):
        c = sc.chunk
        lines.append("### 摘录 %d｜%s（%s）" % (i, c.title or "(无标题)", c.where))
        if sc.hits:
            lines.append("命中：%s" % " ".join(sc.hits))
        lines.append("")
        lines.append(snippet(sc, budget))
        lines.append("")
    return "\n".join(lines)


def chunks_from_files(items: List[Tuple[str, str]]) -> List[Chunk]:
    """``items`` = [(绝对路径, 正文)] → 全部切块。"""
    out: List[Chunk] = []
    for path, text in items:
        out.extend(split_chunks(path, text))
    return out


# ★ 2026-10-18 13:30「让 agent 相信 RAG」：把索引落进工作区，交给 pi 扩展做在线检索。
#   背景（owner 原话）：「不停限制的方法都是烂办法，相当于大量时间 agent 和你设置的门禁打架。
#   去找怎么样让 agent 相信 RAG 的能力并多用。」
#   此前 agent 想取证只有 `grep` 一条路 —— 要自己猜关键词、拿到的是行而不是语义段，
#   于是它只能用 `grep -n "" f | sed -n 'a,bp'` 逐段把整篇啃完（实测 249 行全读完）。
#   不是它不听话，是**它手上没有更好用的工具**。
#   ⇒ 把同一个检索内核搬到它手边（recall 工具），它自然就不去整篇读了。
#   索引在这里落盘 ⇒ 与 L2 摘录**同源同块**，recall 取到的和摘录里逐字一致，
#   它一比对就信，不用靠我们嘴上说「这就是原文」。
INDEX_FILE = ".rag-index.jsonl"


def dump_index(chunks: List[Chunk], out_path: str) -> int:
    """把切好的块写成 jsonl（每行一块），供 pi 的 recall 扩展加载。返回块数。"""
    import json
    import os as _os
    try:
        _os.makedirs(_os.path.dirname(out_path) or ".", exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as fh:
            for c in chunks:
                fh.write(json.dumps(
                    {"path": c.path, "title": c.title, "start": c.start,
                     "end": c.end, "text": c.text},
                    ensure_ascii=False) + "\n")
        return len(chunks)
    except OSError:
        return 0


def build_query(req_head: str, l1_text: str, extra: Optional[str] = None) -> str:
    """检索 query = REQ 首行（用户原话）+ 本拍的 L1 骨架 + 附加提示。

    不用给每个环节手写 query：**「这一拍要什么」本身就是 query**。
    """
    return "\n".join(x for x in (req_head, l1_text, extra or "") if x)