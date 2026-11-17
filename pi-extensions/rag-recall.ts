/**
 * rag-recall —— 给 agent 一个**比 grep 更好用**的取证工具，让它自愿不去整篇读
 *
 * 【为什么不是再多加一道门禁】
 * 2026-10-18 凌晨到中午，我们在「拦」这件事上加了三层：禁读清单、读取预算、重复熔断。
 * 实测结果（会话 #23→#68）：agent 用 `grep -n "" f | sed -n 'a,bp'` 一段一段把 249 行的
 * src-81 **整篇读完**，然后同一条命令连发 12 次，最后被 abort ⇒ 整拍作废，41 次提交
 * 全部停在 n=0。
 * owner 的判断是对的：「不停限制的方法都是烂办法，相当于大量时间 agent 和你设置的
 * 门禁打架。去找怎么样让 agent 相信 RAG 的能力并多用。」
 *
 * 【根因不是它不听话，是它没别的工具】
 * 检索内核（分块 + 打分）一直只活在 orch 进程里，只用来装配 L2 摘录。
 * agent 手上取原文的手段只有 `grep` —— 要自己猜关键词、拿到的是散行而不是语义段。
 * 它不信任摘录（无法核验），又没别的辙，只能逐段啃原文。
 * ⇒ 把同一个检索内核搬到它手边，做成工具。它有了更好用的，自然就不啃了。
 *
 * 【让它"信"的三件事】
 *   ① 索引由 orch 侧落盘（`.rag-index.jsonl`），与 L2 摘录**同源同块** ——
 *      取回来的和摘录里逐字一致，它一比对就信，不用我们嘴上说"这就是原文"。
 *   ② 返回**完整块**（不是截断窗口），带精确出处 `文件:起止行`，可核验。
 *   ③ 查不到就直说"材料里没有"，并把可用章节标题列出来帮它换问法 ——
 *      比让它对着 grep 瞎猜强。
 *
 * 【索引文件】
 *   ORCH_RAG_INDEX（默认工作区下 .rag-index.jsonl），每行一块：
 *   {"path","title","start","end","text"}
 */
import { appendFileSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join, resolve } from "node:path";
import { Type } from "typebox";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const LOG = join(homedir(), ".llaat", "rag-recall.jsonl");
const INDEX = process.env.ORCH_RAG_INDEX ?? resolve(process.cwd(), ".rag-index.jsonl");
const TOP_K = Number(process.env.ORCH_RECALL_TOP_K || 3);
const CONTEXT_BLOCKS = Number(process.env.ORCH_RECALL_CONTEXT || 1);
// ★ 2026-10-18 13:58 单次返回的总字数上限 —— 必须设。
//   第一版不设限，agent 一口气 recall 了 32 次、每次吐 10~13 段原文（expand 取了前后文），
//   上下文直接堆到 **44,643 tokens**（上限 26K）⇒ 服务端 prefill 就要 200 秒，必死。
//   「给能力」不等于「无限给」：一次最多给这么多，够它写一段，不够就再来一次更具体的。
const MAX_RETURN_CHARS = Number(process.env.ORCH_RECALL_MAX_CHARS || 2800);
// 取过这么多次之后，在回执里提醒它收手去写产物（只是提醒，不拦）。
const NUDGE_AFTER = Number(process.env.ORCH_RECALL_NUDGE_AFTER || 6);
// ★ 累计配额：取满这么多字之后，每次只给最相关的 1 段。
//   不是门禁（还能用），只是让它有界 —— 上下文 26K 是硬顶，超了整拍作废。
const TOTAL_BUDGET_CHARS = Number(process.env.ORCH_RECALL_BUDGET || 20000);
let callCount = 0;
let totalReturned = 0;

// ── 与 orch/rag.py 对齐的切词：英文按词、中文按 2-gram ──────────────────
const STOP = new Set(
  "的了和是在有与或为对于把被就不也很都还及及其之上下中我们要你他她它们这那些个".split(""),
);
function tokens(text: string): string[] {
  const low = text.toLowerCase();
  const out: string[] = [];
  for (const m of low.matchAll(/[a-z][a-z0-9_-]{1,}/g)) out.push(m[0]);
  // 局部正则：带 /g 的共享正则会留 lastIndex，跨调用串味。
  const cjk = text.match(/[一-鿿]/g) ?? [];
  for (let i = 0; i < cjk.length - 1; i++) out.push(cjk[i] + cjk[i + 1]);
  return out.filter((t) => !STOP.has(t));
}

interface Block {
  path: string;
  title: string;
  start: number;
  end: number;
  text: string;
}

const blocks: Block[] = (() => {
  try {
    const raw = readFileSync(INDEX, "utf8");
    const out: Block[] = [];
    for (const line of raw.split("\n")) {
      const s = line.trim();
      if (!s) continue;
      try {
        const o = JSON.parse(s);
        if (o && typeof o.text === "string" && o.text.length) out.push(o as Block);
      } catch { /* 坏行跳过 */ }
    }
    return out;
  } catch {
    return [];
  }
})();

// 预算一个块的 token 表（只算一次）
const blockTokens = new Map<Block, string[]>();
function toksOf(b: Block): string[] {
  let t = blockTokens.get(b);
  if (!t) { t = tokens(b.text + " " + (b.title || "")); blockTokens.set(b, t); }
  return t;
}

function noteLine(rec: Record<string, unknown>): void {
  try {
    appendFileSync(LOG, JSON.stringify({ ts: Date.now(), ...rec }) + "\n");
  } catch { /* 记账失败不影响干活 */ }
}

/**
 * ★ 整短语命中加权 —— 光靠 bigram 不够（实测跑偏过）：
 *   问「机械刹车有哪几条」，bigram 打分把 §三「活从哪来」排到了 §七「机械刹车」前面，
 *   因为「机械」「刹车」各自还散落在别的章节里，逐字 bigram 互相稀释。
 *   而 agent 提问用的是**整词**（"机械刹车"），块里整词出现 ⇒ 强信号。
 *   ⇒ 把 query 切成短语，整词出现在正文/标题里就大幅加分。
 */
/** 两段文字的**最长公共子串**长度（query 短、块 ~700 字，从长往短试，命中即返回）。 */
function lcsLen(a: string, b: string): number {
  const maxL = Math.min(a.length, b.length);
  for (let L = maxL; L >= 2; L--) {
    for (let i = 0; i + L <= a.length; i++) {
      if (b.includes(a.slice(i, i + L))) return L;
    }
  }
  return 0;
}

function phraseBonus(b: Block, q: string): number {
  // 中文没空格，切不出"词" ⇒ 用**连续匹配长度**当信号：
  //   问「机械刹车有哪几条」，§七 能连续对上「机械刹车」(4)，§三 只能对上「机械」(2)。
  //   平方放大差距 ⇒ §七 稳稳压过 §三。
  const cjk = (q.match(/[一-鿿]+/g) || []).filter((s) => s.length >= 2);
  let bonus = 0;
  for (const seg of cjk) {
    const l = lcsLen(seg, b.text);
    if (l >= 2) bonus += l * l * 1.0;
    const lt = lcsLen(seg, b.title || "");
    if (lt >= 2) bonus += lt * lt * 3.0;      // 标题里对上 ⇒ 这块讲的就是它
  }
  // 英文/数字整词命中也算（"react"、"loop" 之类）
  for (const m of q.toLowerCase().matchAll(/[a-z][a-z0-9_-]{1,}/g)) {
    if (b.text.toLowerCase().includes(m[0])) bonus += m[0].length;
  }
  return bonus;
}

/** 与 rag.py::score_chunk 同一套打分（tf × 标题加权 ÷ √长度），外加整短语加权。 */
function score(b: Block, qt: string[], q: string): { s: number; hits: string[] } {
  const toks = toksOf(b);
  if (!toks.length || !qt.length) return { s: 0, hits: [] };
  const tf = new Map<string, number>();
  for (const t of toks) tf.set(t, (tf.get(t) || 0) + 1);
  const hits = qt.filter((t) => tf.has(t));
  const pb = phraseBonus(b, q);
  if (!hits.length && !pb) return { s: 0, hits: [] };
  const titleLow = (b.title || "").toLowerCase();
  let s = pb;
  for (const t of hits) {
    s += (1.0 + Math.log(1 + (tf.get(t) || 1))) * (titleLow.includes(t) ? 2.0 : 1.0);
  }
  return { s: s / Math.sqrt(Math.max(toks.length, 1)), hits: hits.slice(0, 6) };
}

function search(query: string, topK: number, perFile: number) {
  const qt = tokens(query);
  const scored = blocks
    .map((b) => ({ b, ...score(b, qt, query) }))
    .filter((x) => x.s > 0)
    .sort((a, z) => (z.s - a.s) || (a.b.start - z.b.start));
  const used = new Map<string, number>();
  const out: typeof scored = [];
  for (const x of scored) {
    const k = x.b.path;
    if ((used.get(k) || 0) >= perFile) continue;
    used.set(k, (used.get(k) || 0) + 1);
    out.push(x);
    if (out.length >= topK) break;
  }
  return out;
}

function short(p: string): string {
  return p.split("/").pop() || p;
}

export default function (pi: ExtensionAPI) {
  noteLine({ kind: "扩展已加载", blocks: blocks.length, index: INDEX,
             cap: MAX_RETURN_CHARS, budget: TOTAL_BUDGET_CHARS, top_k: TOP_K });
  if (!blocks.length) {
    // 没索引就别注册工具 —— 注册了也只会空手而归，反而败坏它对 RAG 的信任。
    noteLine({ kind: "无索引_不注册工具", index: INDEX });
    return;
  }

  pi.registerTool({
    name: "recall",
    label: "取回材料原文",
    description:
      "从本拍材料里取回**逐字原文**（不是摘要、不是改写），按你说的意思检索。\n" +
      "用法：query 写你想找什么，**说人话就行**（例如「决定账本为什么是命门」）。\n" +
      "返回：最相关的几段原文 + 每段出处（文件:起止行），可直接引用。\n" +
      "★ 比 grep 好在这三点：① 不用猜关键词；② 给你完整段落而不是散行；" +
      "③ 不占读取预算，想查几次查几次。\n" +
      "★ 想多看上下文 ⇒ 把 expand 设为 1 或 2（前后多带几块）。\n" +
      "★ 查不到就说明这份材料里没有 —— 换种说法再问，别去整篇读文件。",
    promptSnippet: "recall: 取回材料逐字原文（说人话检索，带出处，不占预算）",
    parameters: Type.Object({
      query: Type.String({ description: "你想找什么，说人话（自然语言，不用凑关键词）" }),
      top_k: Type.Optional(Type.Number({ description: `要几段（默认 ${TOP_K}）` })),
      expand: Type.Optional(
        Type.Number({ description: "前后各多带几块上下文（默认 0；1 表示前后各 1 块）" })),
    }),
    execute: async (_id, args) => {
      const q = String((args as any)?.query ?? "").trim();
      const k = Math.max(1, Math.min(10, Number((args as any)?.top_k ?? TOP_K)));
      const ex = Math.max(0, Math.min(3, Number((args as any)?.expand ?? 0)));
      if (!q) {
        return { content: [{ type: "text" as const, text: "（recall 需要 query：你想找什么？）" }] };
      }

      let hits = search(q, k, Math.max(1, Math.ceil(k / 2)));
      // ★ 一次都没命中 ⇒ 别让它空手去翻文件。降级成「按单字回退」再试一轮，
      //   真没有也把可用章节列出来，帮它换问法。
      let relaxed = false;
      if (!hits.length) {
        const loose = tokens(q).filter((t) => t.length >= 2);
        for (const t of loose) {
          hits = search(t, k, Math.max(1, Math.ceil(k / 2)));
          if (hits.length) { relaxed = true; break; }
        }
      }
      noteLine({ kind: "recall", q, n: hits.length, relaxed });

      if (!hits.length) {
        const titles = blocks
          .map((b) => `  · ${b.title}（${short(b.path)}:${b.start}-${b.end}）`)
          .slice(0, 24);
        return {
          content: [{
            type: "text" as const,
            text:
              `【recall 没找到】材料里检索不到「${q}」。\n` +
              `★ 这份材料就这些章节，换个说法再问一次（比如用章节里的词）：\n` +
              titles.join("\n") +
              `\n★ 确实没有 ⇒ 在产物的未决项里写明「缺什么」，不要去整篇读文件。`,
          }],
        };
      }

      // 需要上下文时，按块在文件里的邻接关系前后扩展
      const byPath = new Map<string, Block[]>();
      for (const b of blocks) {
        const a = byPath.get(b.path) || [];
        a.push(b); byPath.set(b.path, a);
      }
      for (const a of byPath.values()) a.sort((x, y) => x.start - y.start);

      const want = new Set<Block>();
      for (const h of hits) {
        want.add(h.b);
        if (!ex) continue;
        const sib = byPath.get(h.b.path) || [];
        const at = sib.indexOf(h.b);
        for (let i = Math.max(0, at - ex); i <= Math.min(sib.length - 1, at + ex); i++) {
          want.add(sib[i]);
        }
      }
      const ordered = [...want].sort((a, b) =>
        a.path === b.path ? a.start - b.start : a.path.localeCompare(b.path));

      // ★ 按总字数截断：宁可少给几段，也不能把上下文撑爆（见 MAX_RETURN_CHARS 的注释）。
      callCount += 1;
      // 累计配额用尽 ⇒ 收紧到 1 段（还能查，只是变窄 —— 逼它把问法问准）。
      const cap = totalReturned >= TOTAL_BUDGET_CHARS
        ? Math.min(MAX_RETURN_CHARS, 900) : MAX_RETURN_CHARS;
      const squeezed = totalReturned >= TOTAL_BUDGET_CHARS;
      const parts: string[] = [];
      parts.push(
        `【recall · ${q}】命中 ${hits.length} 段` +
        (relaxed ? "（精确检索没结果，已放宽到关键词重试）" : "") + "：",
      );
      parts.push("");
      let used = 0;
      let shown = 0;
      for (const b of ordered) {
        if (used + b.text.length > cap && shown > 0) break;
        parts.push(`── ${short(b.path)}:${b.start}-${b.end}｜${b.title || "(无标题)"} ──`);
        parts.push(b.text);
        parts.push("");
        used += b.text.length;
        shown += 1;
      }
      totalReturned += used;
      const cut = shown < ordered.length;
      if (cut) {
        parts.push(
          `（还有 ${ordered.length - shown} 段没显示 —— 单次上限 ${cap} 字，` +
          `为的是别把你的上下文撑爆。想要剩下的 ⇒ 换个更具体的说法再问一次。）`,
        );
      }
      if (squeezed) {
        parts.push(
          `★ 你累计已取回约 ${totalReturned} 字原文（配额 ${TOTAL_BUDGET_CHARS}）。\n` +
          `  上下文是有硬顶的，再取下去这一拍就装不下了 ⇒ **现在就用这些原文写产物**。`,
        );
      }
      parts.push(
        "★ 上面是**材料原文逐字**，可直接在产物里引用，引用时带上「文件:行」。\n" +
        (callCount >= NUDGE_AFTER
          ? `★ 你已经取过 ${callCount} 次原文了。够写就**现在写产物**（用 write），\n` +
            "  别再接着取 —— 取得越多，你这一拍能用来写的余地越少。\n"
          : "") +
        "★ 还想看更多 ⇒ 再 recall 一次（换个说法），或把 expand 调大取前后文。",
      );
      return { content: [{ type: "text" as const, text: parts.join("\n") }] };
    },
  });
}
