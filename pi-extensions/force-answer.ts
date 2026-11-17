/**
 * force-answer —— 把 agent 从「取证循环」里拽出来，强制它交产物。
 *
 * 现场（2026-10-18，不是推测）：
 *   `~/.pi/agent/sessions/--Users-...react-loop-v3--/` 下所有会话累计
 *   bash 738 次 / read 68 次 / recall 46 次 / **write 只有 1 次**。
 *   环节 0 连败 42 次，44KB 的产物一份没写出来。模型不是不会写（那唯一一次 write 是
 *   `smoke.txt = "OK"`，证明工具可用），是工具面给了它无限探索的路。
 *
 * 做法（只收窄工具面，不改模型）：
 *   1. **禁 bash**：node 环节的活是「拿材料写产物」，bash 的唯一作用就是 ls/grep/find 满仓库翻。
 *      `ORCH_TOOL_ALLOW` 默认 `read,write,edit,recall`。
 *   2. **限次数**：总调用超过 `ORCH_ANSWER_AFTER`（默认 8），或同一调用重复
 *      `ORCH_ANSWER_REPEAT`（默认 3）次 ⇒ 进入强制交付模式。
 *   3. **强制交付**：进入后**所有工具一律拒绝**，回执里逐字给出 `ORCH_ANSWER_INSTRUCTION`
 *      （node 环节 = 直接输出完整 Markdown / JSON；树叶子 = 直接输出契约 JSON）。
 *      模型只剩「用最后一条回复交产物」这一条路。
 *   4. 连续被拒 6 次仍不收手 ⇒ `ctx.abort()`（宁可整拍失败重来，也不挂到 30 分钟超时）。
 *
 * 安全：handler 绝不抛；出错一律放行（pi 的 fail-safe 是「handler 失败 ⇒ 阻断工具」，
 *       抛异常会误伤正常调用）。
 *
 * 记账：`~/.llaat/force-answer.jsonl`（加载即写一行，事后能看出扩展到底生效没有）。
 */
import { appendFileSync, mkdirSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const LOG = join(homedir(), ".llaat", "force-answer.jsonl");

function envInt(name: string, def: number, min: number): number {
  const n = Number(process.env[name]);
  return Number.isFinite(n) && n >= min ? Math.floor(n) : def;
}

const ANSWER_AFTER = envInt("ORCH_ANSWER_AFTER", 8, 1);
const REPEAT_AFTER = envInt("ORCH_ANSWER_REPEAT", 3, 1);
const ALLOW = new Set(
  String(process.env.ORCH_TOOL_ALLOW || "read,write,edit,recall")
    .split(",").map((s) => s.trim()).filter(Boolean),
);
const INSTRUCTION =
  String(process.env.ORCH_ANSWER_INSTRUCTION || "").trim() ||
  "直接输出完整的 Markdown 正文（从一级标题开始），不要解释、不要前缀。";
const ABORT_AFTER = envInt("ORCH_ANSWER_ABORT_AFTER", 6, 2);

function note(rec: Record<string, unknown>): void {
  try {
    mkdirSync(join(homedir(), ".llaat"), { recursive: true });
    appendFileSync(LOG, JSON.stringify({ ts: Date.now(), ...rec }) + "\n");
  } catch {
    /* 记账失败不拖累主链 */
  }
}

function fp(tool: string, input: unknown): string {
  try {
    return tool + " " + JSON.stringify(input ?? {});
  } catch {
    return tool + " " + String(input);
  }
}

export default function (pi: ExtensionAPI) {
  note({ kind: "扩展已加载", ANSWER_AFTER, REPEAT_AFTER, allow: [...ALLOW], ABORT_AFTER });
  let calls = 0;
  let forced = false;
  let blocked = 0;
  const seen = new Map<string, number>();

  pi.on("tool_call", async (event: any, ctx: any) => {
    try {
      const tool = String(event?.toolName ?? "");
      if (!tool) return undefined;

      const input = event?.input ?? event?.args ?? {};
      const key = fp(tool, input);
      const same = (seen.get(key) || 0) + 1;
      seen.set(key, same);
      calls += 1;

      if (!forced && (calls > ANSWER_AFTER || same >= REPEAT_AFTER)) {
        forced = true;
        note({ kind: "进入强制交付", tool, calls, same });
      }

      if (forced) {
        blocked += 1;
        note({ kind: "强制交付_拒绝", tool, calls, same, blocked });
        if (blocked >= ABORT_AFTER) {
          note({ kind: "强制交付_终止", tool, blocked });
          try { ctx?.abort?.(); } catch { /* 不拖累 */ }
        }
        return {
          block: true,
          reason:
            `【取证到此为止】这一拍已经调用了 ${calls} 次工具` +
            (same >= REPEAT_AFTER ? `（同一条调用重复了 ${same} 次）` : "") +
            `。所有工具已停用。\n` +
            `★ ${INSTRUCTION}\n` +
            `★ 不要再请求任何工具。现在就交 —— 交得少也比空手强。\n` +
            `★ 缺口照实写进「未决」，不要为了补证据继续跑命令。`,
        };
      }

      if (!ALLOW.has(tool)) {
        note({ kind: "工具不在白名单", tool, calls });
        return {
          block: true,
          reason:
            `【本环节不提供 ${tool}】\n` +
            `★ 你的材料已经在 L2 的「材料摘录」里；要补原文用 recall，或按行号区间 read。\n` +
            `★ 不要 ls / find / grep 满仓库翻 —— 这不是你的活。\n` +
            `★ 现在写产物；缺的写进「未决」。`,
        };
      }

      return undefined;
    } catch {
      return undefined;
    }
  });
}
