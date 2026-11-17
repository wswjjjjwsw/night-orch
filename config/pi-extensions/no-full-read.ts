/**
 * 拒读大文件（no-full-read）—— 2026-10-17 · orch 版
 *
 * 为什么需要它（本机实测，不是推测）：
 *   orch 环节 0 装配出来的 prompt 是 17,794 字，其中 2,394 字是任务材料，
 *   但 src-81 号稿有 5,187 字 / 249 行 —— agent 只要 `read` 一次不带区间的，
 *   上下文就从 ~18K 顶到 ~23K（实测 usage.input 17,363 → 17,780 → 18,197）。
 *   而本机 8091 在「关量化 KV、开 prefix cache」配置下的**安全上下文只有 26K**
 *   （实测 26,126 tok 通过，29K / 35K 均 Metal OOM）⇒ 一拍多读两篇材料就会撞顶。
 *
 * 规则（只拦「无区间参数的全量读」，不拦正当年）：
 *   1. `read` 未给 offset / limit，且目标文件 > ORCH_READ_MAX_LINES 行或 > ORCH_READ_MAX_BYTES 字节
 *      ⇒ 阻断，并把「怎么接着读」原样告诉模型。
 *   2. `bash` 里出现 `cat 文件` 且该文件超限 ⇒ 同样阻断（read 绕得开，cat 也堵上）。
 *      这条是**粗判**：只按路径 + 大小，不解析管道与重定向，误判时宁可放行不可误伤。
 *
 * 安全：本 handler **绝不抛**。pi 的 fail-safe 是「handler 失败 ⇒ 阻断该工具」，
 *       抛异常会把正常调用一起弄死，所以整段 try/catch，出错返回 undefined（放行）。
 *
 * 记账：每次阻断追加一行 JSONL 到 $ORCH_READ_GUARD_LOG（缺省不写）。
 */

import { appendFileSync, mkdirSync, readdirSync, readFileSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

const MAX_LINES = (() => {
  const n = Number(process.env.ORCH_READ_MAX_LINES || 120);
  return Number.isFinite(n) && n >= 20 ? Math.floor(n) : 120;
})();

const MAX_BYTES = (() => {
  const n = Number(process.env.ORCH_READ_MAX_BYTES || 8192);
  return Number.isFinite(n) && n >= 1024 ? Math.floor(n) : 8192;
})();

const GUARD_CAT = String(process.env.ORCH_READ_GUARD_CAT ?? "1") === "1";

// ---- 累计读取预算（2026-10-18 03:30 合并进来）----
// 规则 1/2 都是「单次」判定，被绕过了两次：先分段 read 把整篇拼回来（read 覆盖 690 行、
// 材料只有 396 行），再改用 `grep -n "" f | head -120` 整篇打印。
// 所以按**同一文件累计读到的行数**算 —— 换工具无效、换次数更无效。
// 合并进来的原因：单独做成 read-budget.ts 时**扩展整体没加载**（bash 分支与日志都不见），
// 而本文件（no-full-read）的 bash 拦截是实测可用的，故并到一处，不再依赖第二个扩展。
const BUDGET_LINES = (() => {
  const n = Number(process.env.ORCH_READ_BUDGET_LINES || 150);
  return Number.isFinite(n) && n >= 20 ? Math.floor(n) : 150;
})();

const spent = new Map<string, number>();

// ---- 禁读清单（★ owner 2026-10-18 02:25 的硬要求：「必须用 RAG」）----
//   工作区下的 `.read-deny.txt`，一行一个**绝对路径**，由 orch/node_exec 在提交任务前写好：
//   凡是本环节 inputs 声明的材料文件，都在这里 —— **RAG 摘录已经是它们的原文了，
//   agent 再去 read / cat / grep 整篇就是白烧上下文**（实测：src-81 被整篇读 1.7 遍、
//   输入顶到 24,907 tokens、write 调用 0 次）。
//   这里拦的是「这个文件一律不许再读」，与读多少行无关；不在清单里的文件照常。
const LOG = join(homedir(), ".llaat", "no-full-read.jsonl");
const DENY_FILE = ".read-deny.txt";
const denied = new Set<string>(process.env.ORCH_READ_DENY ? process.env.ORCH_READ_DENY.split(":") : []);
try {
  const raw = readFileSync(DENY_FILE, "utf8");
  for (const line of raw.split("\n")) {
    const s = line.trim();
    if (s && !s.startsWith("#")) denied.add(s);
  }
} catch {
  /* 没有清单就只按行数预算走 */
}
noteLine({ ts: Date.now(), kind: "禁读清单载入", n: denied.size });

// ★ owner 2026-10-18 03:41 定的口径：**放开检索，只挡通读**。
//   · `grep -n "任意关键词" 文件` 查几次都行、关键词随它选 ⇒ **不计入读取预算**
//     （它每次只吐命中那几行，本来就没占多少上下文；按次累计等于变相限制检索次数）。
//   · `read` 按区间取若干行、`cat`、`grep -n ""`（空模式）⇒ 算**通读**，计入预算。
//   阈值 = SPOT_READ_MAX（80 行）。召回率的问题 owner 说单独调，不在本轮范围内。
// 精确读多少行以内算「补读」（放行且不计预算）；超过就算「通读」（拦且计入预算）。
const SPOT_READ_MAX = (() => {
  const n = Number(process.env.ORCH_SPOT_READ_MAX || 80);
  return Number.isFinite(n) && n >= 10 ? Math.floor(n) : 80;
})();

/**
 * ★ owner 2026-10-18 02:26 定的分寸：「不需要这么夸张到彻底禁止」。
 *   所以 deny 清单**不是「一律禁读」**，而是「这一次要读的量太大就拦」：
 *   · `grep -n "关键词" 文件`（命中几行）      ⇒ 放行，那是合理的补读
 *   · `read 文件`（无区间，整篇）              ⇒ 拦
 *   · `cat 文件` / `grep -n "" 文件 | head -120` ⇒ 拦
 *   清单里之所以会有这些文件：它们的原文已经在 L2 的「材料摘录」里，
 *   再整篇读一遍就是白烧上下文（实测 src-81 被读 1.7 遍、write 调用 0 次）。
 */
/**
 * 「是不是本环节材料」的**硬**判定 —— 命中就无条件拒绝，不看行数、不看字节。
 *
 * ★ 2026-10-18 13:20 加这一层的原因（实测，不是推测）：
 *   原有 denyReason 是「命中清单 且 行数 > 80 ⇒ 拒」，而 orch 自己写在工作区里的
 *   调试副产物 `.prompt-manifest.json` 只有几十行、却有 18,388 字节 ——
 *   行数这一关它畅通无阻，agent 一 read 就把整份 prompt 的副本吞进上下文
 *   （+9,439 字，上下文当场从 5,024 字顶到 22,839 tokens，随后服务端断流）。
 *   更糟的是 read / bash 两个分支都把 denyReason 排在「补读放行」之后，
 *   于是**任何补读都根本走不到 deny 检查** —— 清单形同虚设。
 *   ⇒ 目录项（orch 仓库）+ 点号开头的副产物：硬禁。
 *   ⇒ inputs 声明的材料：不在此列，仍按行数放行补读（那是有意为之）。
 */
function hardDeny(path: string): { block: true; reason: string } | undefined {
  let hit = denied.has(path);
  let which = path;
  if (!hit) {
    for (const d of denied) {
      if (d.endsWith("/") && path.startsWith(d)) { hit = true; which = d; break; }
    }
  }
  if (!hit) return undefined;
  path = which;
  const isDir = path.endsWith("/");
  const base = path.replace(/\/+$/, "").split("/").pop() || "";
  if (!isDir && !base.startsWith(".")) return undefined;   // 是材料 ⇒ 交给 denyReason 按行数管
  noteLine({ ts: Date.now(), kind: "硬禁_非本环节材料", path });
  return {
    block: true,
    reason:
      `【这不是本环节的材料，禁止读】\n` +
      `  ${path}\n` +
      (base.startsWith(".")
        ? `★ 它是流水线自己写在工作区里的调试副产物（点号开头），对这一拍毫无价值 ——\n` +
          `  实测读一份就 +9,439 字，上下文当场顶爆，这一拍直接废。\n`
        : `★ 这是流水线自己的仓库，探它的结构不是你的活。\n`) +
      `★ 你的材料只有两处：L2「材料摘录」里的原文，以及 ` +
      `\`grep -n "关键词" <材料文件>\` 精确补读那几行。\n` +
      `★ 现在就用手上已有的材料写产物。`,
  };
}

function denyReason(path: string, lines: number): { block: true; reason: string } | undefined {
  // 清单里既有**文件**也有**目录**（目录项以 "/" 结尾，按前缀匹配）
  let hit = denied.has(path);
  let which = path;
  if (!hit) {
    for (const d of denied) {
      if (d.endsWith("/") && path.startsWith(d)) { hit = true; which = d; break; }
    }
  }
  if (!hit) return undefined;
  path = which;
  if (lines <= SPOT_READ_MAX) return undefined;      // 补读几行：放行
  noteLine({ ts: Date.now(), kind: "拦读_摘录里已有原文", path, lines });
  return {
    block: true,
    reason:
      `【别整篇读：这份材料的原文已经放在 L2 的「材料摘录」里了】\n` +
      `  ${path}（这一次想读约 ${lines} 行）\n` +
      `★ 要补读一两节原文是允许的 —— 用 \`grep -n "关键词" ${path}\` 找行号，` +
      `再 \`read --offset N --limit M\` 取那一段，这样才放行。\n` +
      `★ 你的活不是「把材料读完」，是**用摘录里的原文写产物**。\n` +
      `★ 摘录确实没覆盖到的那一节 ⇒ 用 \`grep -n "关键词" ${path}\` **只取命中那几行**，\n` +
      `  或者直接在产物的未决项里写明「哪一节没拿到、为什么」。`,
  };
}

function charge(path: string, lines: number): number {
  const cur = (spent.get(path) || 0) + lines;
  spent.set(path, cur);
  return cur;
}

function budgetReason(path: string, used: number, tool: string): { block: true; reason: string } {
  noteLine({ ts: Date.now(), kind: "读取预算超限", tool, path, used, budget: BUDGET_LINES });
  return {
    block: true,
    reason:
      `【读取预算用尽】你已经用 \`${tool}\` 从这个文件累计读了 **${used} 行**，超过本环节预算 ${BUDGET_LINES} 行。\n` +
      `  ${path}\n` +
      `★ 换工具、换次数都没用 —— 这个闸按累计行数算。\n` +
      `★ 现在做这件事：**用手上已有的材料开始写产物**（L2 的「材料摘录」里已经给了足够的原文）。\n` +
      `  真缺关键证据 ⇒ grep -n "关键词" 精确取那几行；确实取不到 ⇒ 在产物的未决项里写明缺什么。`,
  };
}

/** bash 命令会从文件里读走多少行（估；估不准时取大值）。 */
function willReadLines(cmd: string, total: number): number {
  const head = cmd.match(/\bhead\s+(?:-[A-Za-z]*\s+)*(-n\s*)?(\d+)/);
  if (head) return Math.min(total, Number(head[2]));
  const sed = cmd.match(/sed\s+-n\s+['"]?(\d+)\s*,\s*(\d+)/);
  if (sed) return Math.min(total, Number(sed[2]) - Number(sed[1]) + 1);
  // ★ grep 的输出量 = **命中行数**，不是文件行数。
  //   `grep -n "决定账本" f` 只吐命中的那几行（合理补读 ⇒ 放行）；
  //   `grep -n "" f`（空模式）逐行全吐（就是变相整篇读 ⇒ 按整篇算）。
  //   2026-10-18 实测：没区分这一条时，精确 grep 被误判成整篇读而挡回。
  const g = cmd.match(/\b(?:grep|egrep|rg)\b((?:\s+-[A-Za-z]+\s*)*)\s*(?:"([^"]*)"|'([^']*)'|(\S+))/);
  if (g) {
    const pat = String(g[2] ?? g[3] ?? g[4] ?? "").trim();
    if (pat === "" || pat === "^" || pat === ".*") return total;   // 空模式 = 全吐
    return Math.min(total, 20);                                    // 带关键词 = 少量命中
  }
  return total;
}

/** glob 展开：`src-81*.md` 这种写法会绕过 statSync 检查（实测两处漏洞之一）。 */
function expandGlobs(cmd: string): string[] {
  const out: string[] = [];
  for (const tok of cmd.split(/\s+/)) {
    const p = tok.trim().replace(/^['"]|['"]$/g, "");
    if (!p) continue;
    if (p.includes("*") || p.includes("?")) {
      const cut = p.lastIndexOf("/");
      const dir = cut >= 0 ? p.slice(0, cut) || "/" : ".";
      const pat = cut >= 0 ? p.slice(cut + 1) : p;
      try {
        const rx = new RegExp("^" + pat.replace(/[.+^${}()|[\]\\]/g, "\\$&")
          .replace(/\*/g, ".*").replace(/\?/g, ".") + "$");
        for (const name of readdirSync(dir)) {
          if (rx.test(name)) out.push(join(dir, name));
        }
      } catch {
        /* 目录不存在就算了 */
      }
    } else {
      out.push(p);
    }
  }
  return out;
}

/**
 * 抽出一条 bash 命令里涉及的路径（glob 已展开）。
 * 命令名单包含 ls / find / stat —— 不只是「读内容」的命令：
 * 实测 `ls -la ~/night/orch/kernel/` 能把仓库结构探出来，同样是要挡的。
 */
function targets(cmd: string): string[] {
  const out: string[] = [];
  const re = /(?:^|[\s|;&(<])(?:cat|head|tail|sed|awk|grep|egrep|rg|less|more|ls|find|fd|stat|wc|file|du)\b([^|;&<]*)/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(cmd)) !== null) {
    for (const p of expandGlobs(m[1])) {
      if (p.startsWith("-") || p === "-" || p.startsWith("/dev/")) continue;
      try {
        const st = statSync(p);
        if (st.isFile()) out.push(p);
        else if (st.isDirectory()) out.push(p.replace(/\/$/, "") + "/");
      } catch {
        /* 不可达就不管 */
      }
    }
  }
  return Array.from(new Set(out));
}


function noteLine(row: Record<string, unknown>): void {
  try {
    mkdirSync(join(homedir(), ".llaat"), { recursive: true });
    appendFileSync(LOG, JSON.stringify(row) + "\n");
  } catch {
    /* 记账失败不拖累阻断 */
  }
}

function lineCount(path: string): number {
  try {
    return readFileSync(path, "utf8").split("\n").length;
  } catch {
    return 0;
  }
}

/** 这个文件是不是「大到不该整篇读」：>MAX_LINES 行 或 >MAX_BYTES 字节。 */
function whyTooBig(path: string, lines: number, bytes: number): string | null {
  let size = bytes || 0;
  let count = lines || 0;
  try {
    if (!size) size = statSync(path).size;
  } catch {
    return null; // 读不到就不拦
  }
  if (!count && size > MAX_BYTES) count = lineCount(path);
  if (size <= MAX_BYTES && count <= MAX_LINES) return null;
  return (
    `【别整篇读这个文件】\`${path}\` 有 ${count || "?"} 行 / ${size} 字节，超过本环节上限（${MAX_LINES} 行 / ${MAX_BYTES} 字节）。\n` +
    `★ 要哪几节就取哪几节：\n` +
    `  1. grep -n "关键词" ${path}          ← 找行号（可以反复查，关键词随你选）\n` +
    `  2. read --offset N --limit M ${path} ← 只取那一段\n` +
    `★ 整篇拉进来会把这一拍的上下文顶爆，撞上限就得整拍重来。`
  );
}

export default function (pi: any) {
  pi.on("tool_call", async (event: any) => {
    try {
      const tool = String(event?.toolName ?? "");
      if (!tool) return undefined;
      // ★ pi 事件的参数在 `event.input`（照 explore3/07-loop-breaker.ts 的读法），
      //   `event.args` 只是兜底 —— 用错字段会让 path 恒为空 ⇒ 扩展静默放行（实测踩过）。
      const args = (event as any)?.input ?? (event as any)?.args ?? {};

      // ---- 规则 1：read 的无区间全量读 ----
      if (tool === "read") {
        const path0 = String(args.path ?? "");
        if (path0) {
          const abs0 = path0.startsWith("/") ? path0 : join(process.cwd(), path0);
          // ★ 硬禁必须在「补读放行」**之前**：否则取 1 行也能绕过整份清单。
          const hd = hardDeny(abs0);
          if (hd) return hd;
          const tot0 = lineCount(abs0);
          const lim0 = args.limit != null ? Number(args.limit) : null;
          const off0 = args.offset != null ? Number(args.offset) : 1;
          const want0 = lim0 != null ? Math.min(lim0, Math.max(tot0 - off0 + 1, 1)) : tot0;
          if (want0 <= SPOT_READ_MAX) return undefined;      // 区间取几行：放行，不计预算
          const d = denyReason(abs0, want0);
          if (d) return d;
          // ★ 只在**放行**时记账。原实现先 charge 再判 ⇒ 第一次整读（249 行）
          //   就把 150 行预算烧光，它之后连一行都补读不了（实测会话 #11）。
          if ((spent.get(abs0) || 0) + want0 > BUDGET_LINES) {
            return budgetReason(abs0, (spent.get(abs0) || 0) + want0, "read");
          }
          charge(abs0, want0);
        }
        if (args.offset != null || args.limit != null) return undefined;
        const path = String(args.path ?? "");
        if (!path) return undefined;
        let lines = 0;
        let bytes = 0;
        try {
          bytes = statSync(path).size;
          if (bytes <= MAX_BYTES) lines = readFileSync(path, "utf8").split("\n").length;
        } catch {
          return undefined;
        }
        const why = whyTooBig(path, lines, bytes);
        if (why) {
          noteLine({ ts: Date.now(), kind: "拒读大文件_read", path, lines, bytes });
          return { block: true, reason: why };
        }
        // 规则 3：累计预算（分段 read 拼整篇也躲不掉）
        const lim = args.limit != null ? Number(args.limit) : null;
        const off = args.offset != null ? Number(args.offset) : 1;
        const got = lim != null ? Math.min(lim, Math.max(lines - off + 1, 1)) : lines;
        const used = charge(path, got);
        if (used > BUDGET_LINES) return budgetReason(path, used, "read");
        return undefined;
      }

      // ---- 规则 2+3：bash 里的读取（cat / grep / sed / head / tail / awk）+ 累计预算 ----
      if (tool === "bash" && GUARD_CAT) {
        const cmd = String(args.command ?? "");
        // ① 先看这条命令有没有碰 deny 清单里的目录（ls / find / cat 都算）——
        //    探知仓库结构本身就是不该有的动作，不必等到「读了多少行」。
        for (const p of targets(cmd)) {
          const bare = p.endsWith("/") ? p : p;
          for (const d of denied) {
            if (d.endsWith("/") && bare.startsWith(d)) {
              return denyReason(d, 999999);
            }
          }
        }
        for (const path of targets(cmd)) {
          // ★ 同上：硬禁先于一切（含「补读放行」），否则清单可被任意补读绕过。
          const hd = hardDeny(path);
          if (hd) return hd;
          const notInDeny = !denied.has(path);
          if (notInDeny) {
            const why0 = whyTooBig(path, 0, statSync(path).size);
            if (why0 && willReadLines(cmd, lineCount(path)) > SPOT_READ_MAX) {
              noteLine({ ts: Date.now(), kind: "拒读大文件_bash", path, cmd: cmd.slice(0, 160) });
              return { block: true, reason: why0 + "\n★ （这条是从 bash 里挡下来的。改用 grep -n 定位 + read 区间。）" };
            }
          }
          const total0 = lineCount(path);
          if (!total0) continue;
          const want = willReadLines(cmd, total0);
          // ★ 2026-10-18 13:20：原来「补读一律不记账」，于是 249 行的 src-81
          //   被 `grep -n "" f | sed -n 'a,bp'` 一段一段**整篇读完**（会话 #23→#45，
          //   累计 350+ 行），150 行预算形同虚设，上下文一路涨到 27K。
          //   现在：**取区段的命令（sed 区段 / head -N / tail -N）一律记账**；
          //   纯关键词 grep（命中几行）仍免费 —— 那才是该鼓励的精确检索。
          const slices = /\bsed\s+-n\b/.test(cmd) || /\b(?:head|tail)\s+-/.test(cmd);
          if (!slices) continue;                    // 纯 grep 关键词检索：放行，不计预算
          const d = denyReason(path, want);
          if (d) return d;
          if ((spent.get(path) || 0) + want > BUDGET_LINES) {
            return budgetReason(path, (spent.get(path) || 0) + want, "bash");
          }
          charge(path, want);
        }
      }
      return undefined;
    } catch {
      return undefined; // 绝不抛
    }
  });
}
