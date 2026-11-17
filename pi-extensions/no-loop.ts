/**
 * 环路熔断（no-loop）—— 2026-10-18 · orch 版（改编自 explore3/pi-extensions/07-loop-breaker.ts）
 *
 * 为什么需要它（今天的实测，不是推测）：
 *   2026-10-18 00:17 跑 react-loop-v3 环节 0，23 次工具调用里，
 *   同一条 `ls -la ~/night/orch/ | grep -i -E "issues|runs"` **重复了 8 次**，
 *   回执逐字一样、零信息增量，产物一个字没写 —— 就是 explore3 时代踩过的同一个坑。
 *   写进 prompt 没用（试过），能打破它的只有**从外部注入一个模型自己产生不出来的信号：
 *   这次调用被拒了**。
 *
 * 与 explore3 版的差别（务必注意）：
 *   explore3 的 reason 让模型「用 submit_stage 交产物」，因为那边产物是 submit_stage 提交的。
 *   orch 走的是「模型回吐正文 / 自己 write 产物文件」，**没有 submit_stage 工具**，
 *   所以这里的 reason 一律改成「把产物写进 L4 指定的那个文件」。
 *
 * 规则：
 *   同一个 (工具名, 参数) 第 N 次出现（N ≥ LIMIT，默认 4）⇒ 阻断该次调用，
 *   并把「为什么是重复、回执里已经有什么、现在该干什么」交回模型；
 *   同一条被阻断后还发（SAME_MAX，默认 8）或全局阻断累计到上限（TOTAL_MAX，默认 30）
 *   ⇒ 先给一次「最后通牒」，仍不收手才终止本次会话。
 *
 * ★★ 2026-10-18 11:10 重大修正（by WorkBuddy）——**熔断器自己成了失败源**：
 *   同一天的早些时候把第 68 行的 NUL 字节修掉后，本文件才第一次真正被 pi 加载。
 *   但加载之后，orch 环节 0 连败 —— 现场证据一条不少：
 *     · ~/.llaat/agent-runs/agent-llaat-{6f408caa1e,c2f0b1cf88,9b3196e0b5,
 *       5b86f7bea4,35be137fc4}.log **五个文件的全部内容都只有一行**
 *       `This operation was aborted`；
 *     · ~/.llaat/no-loop.jsonl 记了 49 条 `环路_阻断`，blockedSame 到 3 ⇒ 触发 abort；
 *     · 每一次 no-loop.jsonl 里的 tool 字段**清一色是 bash** —— 模型还停在取证阶段，
 *       一次 write 都没来得及发，就被判死。
 *   根因是三条默认值定得太狠，且没有给「写产物」留活路：
 *     ① `times ≥ LIMIT(3)`：同一条命令第 3 次就掐 —— 探索型环节必然超标；
 *     ② `blockedTotal ≥ TOTAL_MAX(6)`：**跨命令累计** 6 次就终止整个会话；
 *     ③ 没有任何工具白名单 —— 写文件也照掐不误，等于把唯一出路封死。
 *   ⇒ 三处一起改：写类工具**永不计入也不阻断**；LIMIT/SAME_MAX/TOTAL_MAX 放宽；
 *     并加「最后通牒」（最后一次劝告 + 明确产物文件名），而不是到点直接杀。
 *   备份：同目录 no-loop.ts.bak-before-whitelist-20261018-105233。
 *
 * 安全：本 handler **绝不抛**。pi 的 fail-safe 是「handler 失败 ⇒ 阻断该工具」，
 *       抛异常会把首次正常调用也误伤，所以整段 try/catch，出错返回 undefined（放行）。
 */

import { appendFileSync, mkdirSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

const LIMIT = (() => {
  const n = Number(process.env.ORCH_LOOP_LIMIT || 4);
  return Number.isFinite(n) && n >= 2 ? Math.floor(n) : 4;
})();

const SAME_MAX = (() => {
  const n = Number(process.env.ORCH_LOOP_SAME_MAX || 8);
  return Number.isFinite(n) && n >= 1 ? Math.floor(n) : 8;
})();

const TOTAL_MAX = (() => {
  const n = Number(process.env.ORCH_LOOP_TOTAL_MAX || 30);
  return Number.isFinite(n) && n >= 1 ? Math.floor(n) : 30;
})();

// ★ 写类工具名单：**落产物用的**，永远放行、永不计入熔断。
//   2026-10-18 的血泪：把写文件也熔断掉，等于「保证这一拍一个字都交不出来」。
const WRITE_TOOLS = new Set([
  "write", "edit", "write_file", "edit_file", "create_file",
  "apply_patch", "patch", "notebook_edit", "str_replace", "str_replace_editor",
]);

function isWriteTool(name: string): boolean {
  const n = (name || "").toLowerCase();
  return WRITE_TOOLS.has(n) || n.includes("write") || n.includes("edit") || n.includes("patch");
}

// ★ 2026-10-18 13:30：recall 是**取原文的正道**（RAG 检索，返回逐字原文 + 出处），
//   它不该被熔断记账 —— 查多少次都行。要鼓励用它，就得让它比 grep 顺畅。
function isFreeTool(name: string): boolean {
  const n = (name || "").toLowerCase();
  return n === "recall" || n.includes("recall");
}

// ★ 日志落**固定路径**，不靠 env：pi 的环境来自 LLAAT 服务进程（launchd 起的），
//   启动 orch 的那个 shell 里 export 的变量它根本看不到 —— 2026-10-18 实测踩过：
//   熔断触发了却一条没记，事后完全看不到它当时在重复什么。
const LOG = process.env.ORCH_LOOP_LOG || join(homedir(), ".llaat", "no-loop.jsonl");

function noteLine(row: Record<string, unknown>): void {
  try {
    mkdirSync(join(homedir(), ".llaat"), { recursive: true });
    appendFileSync(LOG, JSON.stringify(row) + "\n");
  } catch {
    /* 记账失败不拖累阻断 */
  }
}

function fingerprint(tool: string, input: unknown): string {
  const s = (() => {
    try {
      return JSON.stringify(input ?? {});
    } catch {
      return String(input);
    }
  })();
  // ★ 用空格分隔而非 \0：NUL 字节会让 pi 把本文件判成二进制而拒绝加载
  //   （2026-10-18 踩过，熔断形同虚设）。
  return tool + " " + s;
}

export default function (pi: any) {
  // 加载即记账：留这条日志，才能一眼看出扩展到底生效没有、阈值是多少。
  noteLine({ ts: Date.now(), kind: "扩展已加载", LIMIT, SAME_MAX, TOTAL_MAX });
  const seen = new Map<string, number>();
  const blockedSame = new Map<string, number>();
  let blockedTotal = 0;
  let finalWarned = false;   // 最后通牒是否已发出（发过再犯 ⇒ 真终止）
  // ★ 2026-10-18 13:20「强制落盘模式」：
  //   旧实现只**劝**它换动作（回执里列三个选项），实测它连发 12 次同一条命令、
  //   把熔断回执当空气，最后被 abort ⇒ 退出码 1 ⇒ 整拍作废（会话 #52→#68）。
  //   劝不动就**收回动作空间**：一旦进这个模式，除 write 外的工具一律硬拒。
  //   它唯一还能做的动作就是写产物 —— 这一拍必然落盘，不会空手 abort。
  //   阈值取 3（不是 SAME_MAX=8）：早收口，别等上下文烧到 27K。
  const FORCE_WRITE_AFTER = (() => {
    const n = Number(process.env.ORCH_FORCE_WRITE_AFTER || 3);
    return Number.isFinite(n) && n > 0 ? n : 3;
  })();
  let forceWrite = false;

  pi.on("tool_call", async (event: any, ctx: any) => {
    try {
      const toolName = String(event?.toolName ?? "");
      if (!toolName) return undefined;

      // ★ 写产物 = 唯一的出路，永不阻断、也不计入账。
      if (isWriteTool(toolName)) {
        noteLine({ ts: Date.now(), kind: "写工具放行", tool: toolName });
        return undefined;
      }

      // ★ recall = 取原文的正道，永不阻断、不计入账（鼓励多用）。
      if (isFreeTool(toolName)) {
        noteLine({ ts: Date.now(), kind: "RAG检索放行", tool: toolName });
        return undefined;
      }

      // ★ 强制落盘模式：取证到此为止，只剩 write / recall 两条路。
      if (forceWrite) {
        noteLine({ ts: Date.now(), kind: "强制落盘_硬拒", tool: toolName });
        return {
          block: true,
          reason:
            `【取证阶段已强制结束】${toolName} 已被停用。\n` +
            `★ 现在**只能**用 write 工具把产物写进 L4 指定的文件，别的工具一律拒绝。\n` +
            `★ 证据不够就照实把「缺什么 + 卡住的命令原文 + 真实报错」写进未决项 ——\n` +
            `  一个交代清楚缺口的产物 >> 一个空手被 abort 的会话。`,
        };
      }

      const input = (event as any)?.input ?? (event as any)?.args ?? {};
      const fp = fingerprint(toolName, input);
      const times = (seen.get(fp) || 0) + 1;
      seen.set(fp, times);

      if (times < LIMIT) return undefined; // 还没到阈值，放行

      // 到阈值 ⇒ 阻断
      blockedTotal += 1;
      const same = (blockedSame.get(fp) || 0) + 1;
      blockedSame.set(fp, same);
      const total = blockedTotal;
      const brief = JSON.stringify(input ?? {}).slice(0, 300);
      noteLine({ ts: Date.now(), kind: "环路_阻断", tool: toolName, times, same, total,
                 limitTotal: TOTAL_MAX, sameMax: SAME_MAX, cmd: brief });
      if (same === 1) noteLine({ ts: Date.now(), kind: "重复命令原文", tool: toolName, cmd: brief });

      // 同参数重复到这个数 ⇒ 不再劝，直接进强制落盘模式。
      if (same >= FORCE_WRITE_AFTER || total >= FORCE_WRITE_AFTER * 2) {
        forceWrite = true;
        noteLine({ ts: Date.now(), kind: "进入强制落盘模式", tool: toolName, same, total });
        return {
          block: true,
          reason:
            `【取证阶段到此为止】${toolName} 同参数已调用 ${times} 次，回执没变过 ——\n` +
            `继续跑不会产出任何新信息，只会烧掉这一拍。\n\n` +
            `★ 从现在起只有 write 工具可用，其余全部拒绝。\n` +
            `★ 立刻把已拿到的证据写成产物文件（文件名见 L4「产物 xxx」那一项）。\n` +
            `★ 缺口照实写进未决项：缺什么 + 卡住的命令原文 + 真实报错。`,
        };
      }

      const exhausted = same >= SAME_MAX || total >= TOTAL_MAX;

      if (exhausted) {
        if (!finalWarned) {
          // ★ 最后通牒：不立刻杀。给一次明确的、指名道姓的收口指令。
          finalWarned = true;
          noteLine({ ts: Date.now(), kind: "最后通牒", tool: toolName, same, total });
          return {
            block: true,
            reason:
              `【最后通牒 · 你已被判定卡在取证循环里】${toolName} 同参数第 ${times} 次了。\n` +
              `\n` +
              `★ 现在**只剩一件事**：把你手上已经有的证据写成产物文件。\n` +
              `  产物文件名见 L4「这一拍」里写的「产物 xxx」那一项（用 write 工具落盘）。\n` +
              `  证据不够就照实写「缺什么、跑不动的命令原文 + 真实报错」当未决项 ——\n` +
              `  ★ 一个「缺两项」的产物，远胜一个被 abort 的空会话。\n` +
              `\n` +
              `★ 写完跑这条确认落盘： test -s <产物文件名> && wc -l <产物文件名>\n` +
              `★ 再发一次重复命令，本次会话就会立刻终止，这一拍整拍作废。\n`,
          };
        }
        try {
          ctx?.abort?.();
        } catch {
          /* 中止失败不拖累 */
        }
        try {
          ctx?.shutdown?.();
        } catch {
          /* 关闭失败不拖累 */
        }
        noteLine({ ts: Date.now(), kind: "环路终止", tool: toolName, same, total });
      }

      const leftTotal = Math.max(0, TOTAL_MAX - total);
      const leftSame = Math.max(0, SAME_MAX - same);
      return {
        block: true,
        reason:
          `【重复熔断】${toolName} 用**完全相同的参数**已经调用了 ${times} 次，` +
          `回执一次都没变。\n` +
          `★ **先读你刚才那条命令的回执** —— 结论很可能已经在里面了，别再跑一遍。\n` +
          `现在换动作，三选一：\n` +
          `  1. 取证够了 ⇒ **立刻用 write 把产物写进 L4 指定的文件**，交完收工，不要再跑命令。\n` +
          `  2. 还缺关键证据 ⇒ 换一条**没试过**的命令（比如换个关键词、换个路径、换个工具）。\n` +
          `  3. 找不到 ⇒ 把「缺什么、为什么找不到」如实写进产物的未决项，然后交。\n` +
          `★ 原地重放同一条命令不会产生任何新信息，只会白烧这一拍的时间。\n` +
          `★ 额度：这条命令还能被拦 ${leftSame} 次，本会话累计还能拦 ${leftTotal} 次；` +
          `用尽即终止，产物来不及写的按整拍失败算。\n` +
          `★ 写文件（write/edit）**不受限**，任何时候都可以直接落盘。`,
      };
    } catch {
      return undefined; // 绝不抛
    }
  });
}
