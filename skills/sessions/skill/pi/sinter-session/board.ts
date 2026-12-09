// The board's Pi events beside index.ts's own handlers: event plumbing only, every rule lives in pi_session_hook.py.
// `link` = index.ts's ask (one hook call, which also keeps its binding cache), forget and message type.
import { spawn } from "node:child_process";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import type { Config } from "./config.ts";

// sessions_pi_session TREE_GIT_SECONDS (600 s) + 30 s: the join's tree make is the longest step (a test pins it)
export const JOIN_TIMEOUT_MS = 630_000;
const OUTPUT_CAP = 262_144; // bytes kept of each stream: a briefing is a few KB
const NOT_SET_UP = "Sinter: /sinter-join is not set up here: run `python sinter.py install --apply`, then restart Pi.";
const NO_SESSION = "Sinter: this Pi session has no id yet: try /sinter-join again after Pi's first message.";

// What a command handler's ctx holds (Pi's ExtensionCommandContext), read defensively
type CommandContext = {
  cwd?: unknown;
  ui?: { notify?: unknown };
  sessionManager?: { getSessionId?: unknown; getSessionFile?: unknown };
};
export type SpawnResult = { status: number | null; stdout: string; stderr: string; error?: string };

function sessionIdOf(ctx: CommandContext): string | undefined {
  try {
    const id = typeof ctx.sessionManager?.getSessionId === "function" ? ctx.sessionManager.getSessionId() : undefined;
    return typeof id === "string" && id !== "" ? id : undefined;
  } catch {
    return undefined;
  }
}

function sessionFileOf(ctx: CommandContext): string {
  try {
    const file = typeof ctx.sessionManager?.getSessionFile === "function" ? ctx.sessionManager.getSessionFile() : undefined;
    return typeof file === "string" ? file : "";
  } catch {
    return "";
  }
}

function notify(ctx: CommandContext, message: string, level?: "error"): void {
  try {
    if (typeof ctx.ui?.notify === "function") ctx.ui.notify(message, level);
  } catch {
    // nothing to tell it to
  }
}

// One `sessions.py <args>` run as this Pi session (any verb: T9's join, T11's others). python -B (never -I: it implies -P
// and drops sessions.py's own folder from sys.path), no shell, the session's cwd and ids in the env. Never rejects.
export function spawnSessions(
  config: Config,
  ctx: CommandContext,
  args: string[],
  timeoutMs: number = JOIN_TIMEOUT_MS,
): Promise<SpawnResult> {
  return new Promise((resolve) => {
    const sessions = config.sessions;
    const id = sessionIdOf(ctx);
    if (sessions === null || id === undefined || typeof ctx.cwd !== "string") {
      resolve({ status: null, stdout: "", stderr: "", error: "no session" });
      return;
    }
    const out: string[] = [];
    const err: string[] = [];
    let kept = 0;
    let finished = false;
    const finish = (result: SpawnResult): void => {
      if (finished) return;
      finished = true;
      resolve(result);
    };
    try {
      const child = spawn(config.python, ["-B", sessions, ...args], {
        shell: false,
        cwd: ctx.cwd,
        env: { ...process.env, PI_CODING_AGENT: "1", PI_SESSION_ID: id, PI_SESSION_FILE: sessionFileOf(ctx) },
        timeout: timeoutMs,
        windowsHide: true,
        stdio: ["ignore", "pipe", "pipe"],
      });
      const collect = (into: string[]) => (chunk: Buffer): void => {
        if (kept < OUTPUT_CAP) into.push(chunk.toString("utf8"));
        kept += chunk.length;
      };
      child.stdout.on("data", collect(out));
      child.stderr.on("data", collect(err));
      child.on("error", (error) => finish({ status: null, stdout: "", stderr: "", error: error.message }));
      child.on("close", (status, signal) =>
        finish({ status, stdout: out.join(""), stderr: err.join(""), error: signal ? `ended by ${signal}` : undefined }),
      );
    } catch (error) {
      finish({ status: null, stdout: "", stderr: "", error: error instanceof Error ? error.message : String(error) });
    }
  });
}

function firstLine(text: string): string | undefined {
  return text.split(/\r?\n/).map((line) => line.trim()).find((line) => line !== "");
}

export type BoardLink = {
  ask(event: string, ctx: unknown, value?: string): { lines: string[] } | undefined;
  forget(): void;
  customType: string;
};

// D2: `/sinter-join <role>`, typed by the person (Pi runs extension commands from typed input and RPC prompt only: no
// tool, no model route). The Python verb decides everything; this carries its briefing back.
function registerJoin(pi: ExtensionAPI, config: Config | undefined, link: BoardLink): void {
  pi.registerCommand("sinter-join", {
    description: "Join the Sinter board as a role the coordinator added: /sinter-join <role>",
    handler: async (args: string, rawContext: unknown) => {
      const ctx = rawContext as CommandContext;
      if (config === undefined || config.sessions === null) {
        notify(ctx, NOT_SET_UP, "error");
        return;
      }
      if (sessionIdOf(ctx) === undefined || typeof ctx.cwd !== "string") {
        notify(ctx, NO_SESSION, "error");
        return;
      }
      const role = String(args ?? "").trim();
      const result = await spawnSessions(config, ctx, ["pi", "session", "join", "--role", role], JOIN_TIMEOUT_MS);
      try {
        if (result.status === 0 && result.error === undefined) {
          if (result.stdout.trim() !== "") {
            pi.sendMessage({ customType: link.customType, content: result.stdout, display: true }, { deliverAs: "nextTurn" });
          }
          notify(ctx, `Joined pi:${role}`);
        } else {
          const reason = firstLine(result.stderr) ?? firstLine(result.stdout) ?? result.error ?? `join ended with status ${result.status}`;
          notify(ctx, reason, "error");
        }
      } catch {
        // a failing message send: the notice above is all there is
      } finally {
        link.forget(); // the join may have bound this session: ask the hook again at the next reply
      }
    },
  });
}

// config undefined: the hook cannot run, index.ts says so at session start; only the join command (which says so) is registered
export function registerBoard(pi: ExtensionAPI, config: Config | undefined, link: BoardLink): void {
  registerJoin(pi, config, link);
  if (config === undefined) return;
  let running = false; // a run is in progress: a message steers it, else it waits for the next turn

  pi.on("before_agent_start", () => {
    running = true;
    return undefined;
  });

  pi.on("agent_settled", () => {
    running = false;
  });

  // G6: a compaction drops what the model knew of its board binding: the hook's re-briefing, once per compaction.
  // session_compact_failed and a hook failure send nothing.
  pi.on("session_compact", (_event, ctx) => {
    try {
      const reply = link.ask("compact", ctx);
      if (reply === undefined || reply.lines.length === 0) return;
      const content = reply.lines.join("\n");
      pi.sendMessage({ customType: link.customType, content, display: true }, { deliverAs: running ? "steer" : "nextTurn" });
    } catch {
      // nothing injected
    }
  });
}
