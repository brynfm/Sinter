// The board's Pi events beside index.ts's own handlers: event plumbing only, every rule lives in pi_session_hook.py.
// `link` = index.ts's ask (one hook call, which also keeps its binding cache), forget and message type.
import { spawn } from "node:child_process";
import { join } from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import type { Config } from "./config.ts";

// sessions_pi_session TREE_GIT_SECONDS (600 s) + 30 s: the join's tree make is the longest step (a test pins it)
export const JOIN_TIMEOUT_MS = 630_000;
// the lease verb runs git reads and, on a switch, may stop a server under its server.lock (health and stop grace):
// seconds, not a join's time; this is the backstop, so a stuck run never holds the one slot
export const LEASE_TIMEOUT_MS = 60_000;
const LEASE_SHOWN_ENV = "SINTER_PI_LEASE_SHOWN"; // comma-joined keys of the lease lines shown: survives a reload, as MARK_ENV
const OUTPUT_CAP = 262_144; // bytes kept of each stream: a briefing is a few KB
const KILL_GRACE_MS = 2_000;
const NOT_SET_UP = "Sinter: /sinter-join is not set up here: run `python sinter.py install --apply`, then restart Pi.";
const NO_SESSION = "Sinter: this Pi session has no id yet: try /sinter-join again after Pi's first message.";

// What a command handler's ctx holds (Pi's ExtensionCommandContext), read defensively
type CommandContext = {
  hasUI?: unknown;
  cwd?: unknown;
  model?: unknown;
  ui?: { notify?: unknown };
  sessionManager?: { getSessionId?: unknown; getSessionFile?: unknown };
};
// timedOutMs: set when the run was killed at its timeout
export type SpawnResult = { status: number | null; stdout: string; stderr: string; error?: string; timedOutMs?: number };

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

// Windows: Node's kill ends python.exe only, a running `git worktree add` under it would go on: the whole tree.
function killTree(pid: number | undefined, fallback: () => void): void {
  if (process.platform !== "win32" || pid === undefined) {
    fallback();
    return;
  }
  try {
    // by path, never a bare name: Windows looks in the current folder (the project's) first
    const system = process.env.SystemRoot ?? process.env.windir ?? "C:\\Windows";
    const killer = spawn(join(system, "System32", "taskkill.exe"), ["/T", "/F", "/PID", String(pid)], { shell: false, windowsHide: true, stdio: "ignore" });
    killer.on("error", fallback);
  } catch {
    fallback();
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
    const out: Buffer[] = [];
    const err: Buffer[] = [];
    let finished = false;
    let timedOut = false;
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
        windowsHide: true,
        stdio: ["ignore", "pipe", "pipe"],
      });
      // one byte counter per stream; decoded once at the end (a multi-byte character may span chunks)
      const collect = (into: Buffer[]) => {
        let kept = 0;
        return (chunk: Buffer): void => {
          if (kept < OUTPUT_CAP) into.push(chunk.subarray(0, OUTPUT_CAP - kept));
          kept += chunk.length;
        };
      };
      child.stdout.on("data", collect(out));
      child.stderr.on("data", collect(err));
      const result = (error?: string): SpawnResult => ({
        status: child.exitCode,
        stdout: Buffer.concat(out).toString("utf8"),
        stderr: Buffer.concat(err).toString("utf8"),
        error,
        timedOutMs: timedOut ? timeoutMs : undefined,
      });
      child.on("error", (error) =>
        finish({ status: null, stdout: "", stderr: "", error: error.message, timedOutMs: timedOut ? timeoutMs : undefined }),
      );
      child.on("close", (status, signal) => {
        const done = result(signal ? `ended by ${signal}` : undefined);
        finish({ ...done, status });
      });
      const timer = setTimeout(() => {
        timedOut = true;
        killTree(child.pid, () => child.kill());
        // a grandchild holding the pipes open would delay "close": answer anyway after a grace period
        setTimeout(() => finish(result("timed out")), KILL_GRACE_MS).unref();
      }, timeoutMs);
      child.on("close", () => clearTimeout(timer));
      child.on("error", () => clearTimeout(timer));
    } catch (error) {
      finish({ status: null, stdout: "", stderr: "", error: error instanceof Error ? error.message : String(error) });
    }
  });
}

function linesOf(text: string): string[] {
  return text.split(/\r?\n/).map((line) => line.trim()).filter((line) => line !== "");
}

// The one line a failed run tells the person: stderr's first (a traceback or usage text has its cause last: then its
// last line), else stdout's first (the verb's refusals print there), else why the run itself failed
export function failureNotice(result: SpawnResult, verb: string): string {
  if (result.timedOutMs !== undefined) return `Sinter: ${verb} timed out after ${result.timedOutMs / 1000} s`;
  const errors = linesOf(result.stderr);
  const first = errors[0];
  if (first !== undefined) return /^(Traceback|usage:)/.test(first) ? errors[errors.length - 1] : first;
  return linesOf(result.stdout)[0] ?? result.error ?? `${verb} ended with status ${result.status}`;
}

export type BoardLink = {
  ask(event: string, ctx: unknown, value?: string): { lines: string[] } | undefined;
  forget(): void;
  customType: string;
};

// D2: `/sinter-join <role>`, typed by the person (Pi runs extension commands from typed input, RPC prompt and print
// mode's message only; no tool registered). The Python verb decides everything; this carries its briefing back.
function registerJoin(pi: ExtensionAPI, config: Config | undefined, link: BoardLink): void {
  pi.registerCommand("sinter-join", {
    description: "Join the Sinter board as a role the coordinator added: /sinter-join <role>",
    handler: async (args: string, rawContext: unknown) => {
      const ctx = rawContext as CommandContext;
      // print mode (`pi -p`) has no UI: refused. RPC mode has one and a model's bash can start it too: no boundary
      if (ctx.hasUI !== true) return;
      if (config === undefined || config.sessions === null) {
        notify(ctx, NOT_SET_UP, "error");
        return;
      }
      if (sessionIdOf(ctx) === undefined || typeof ctx.cwd !== "string") {
        notify(ctx, NO_SESSION, "error");
        return;
      }
      const role = String(args ?? "").trim();
      notify(ctx, `Joining pi:${role}...`); // the tree make can take minutes
      const result = await spawnSessions(config, ctx, ["pi", "session", "join", "--role", role], JOIN_TIMEOUT_MS);
      try {
        if (result.status === 0 && result.error === undefined) {
          if (result.stdout.trim() !== "") {
            pi.sendMessage({ customType: link.customType, content: result.stdout, display: true }, { deliverAs: "nextTurn" });
          }
          notify(ctx, `Joined pi:${role}`);
        } else {
          notify(ctx, failureNotice(result, "join"), "error");
        }
      } catch {
        // a failing message send: the notice above is all there is
      } finally {
        link.forget(); // the join may have bound this session: ask the hook again at the next reply
      }
    },
  });
}

// D6: what the lease verb last said about one provider; line/key = the text to show once
type LeaseAnswer = { local: boolean; pending: boolean; line: string | null; key: string | null };

function providerOf(model: unknown): string | undefined {
  const provider = typeof model === "object" && model !== null ? (model as { provider?: unknown }).provider : undefined;
  return typeof provider === "string" && provider !== "" ? provider : undefined;
}

// ctx.model or event.model, read defensively: no holder, a bare one or a throwing getter = no model
function providerIn(holder: unknown): string | undefined {
  try {
    const model = typeof holder === "object" && holder !== null ? (holder as { model?: unknown }).model : undefined;
    return providerOf(model);
  } catch {
    return undefined;
  }
}

// Exit 0 and one JSON line (the last non-empty) with a boolean `local`; anything else = no answer (a refusal included)
function parseLease(result: SpawnResult): LeaseAnswer | undefined {
  if (result.status !== 0 || result.error !== undefined) return undefined;
  const text = linesOf(result.stdout).pop();
  if (text === undefined) return undefined;
  try {
    const value: unknown = JSON.parse(text);
    if (typeof value !== "object" || value === null) return undefined;
    const answer = value as Record<string, unknown>;
    if (typeof answer.local !== "boolean") return undefined;
    return {
      local: answer.local,
      pending: answer.pending === true,
      line: typeof answer.line === "string" && answer.line !== "" ? answer.line : null,
      key: typeof answer.key === "string" && answer.key !== "" ? answer.key : null,
    };
  } catch {
    return undefined;
  }
}

// D6 plumbing: `pi session lease --provider P` keeps a local model server up while this session uses it. Async (never
// holds a turn), one run at a time with one queued (latest wins), every failure silent: only the verb's `line` is shown,
// once per key, only for the provider in use. Works without a UI (print and RPC sessions use local servers too). Every
// rule lives in the verb. `timeoutMs`: a test passes a short one.
export function registerLease(pi: ExtensionAPI, config: Config, link: BoardLink, timeoutMs = LEASE_TIMEOUT_MS): void {
  if (config.sessions === null) return;
  const answers = new Map<string, LeaseAnswer>(); // provider -> its last answer (absent: none yet, or the last call failed)
  let running = false;
  let queued: { ctx: CommandContext; provider: string } | undefined;
  let current: string | undefined; // the provider the session named last: an answer for another one shows nothing

  const show = (answer: LeaseAnswer): void => {
    if (answer.line === null || answer.key === null) return;
    const shown = (process.env[LEASE_SHOWN_ENV] ?? "").split(",").filter((key) => key !== "");
    if (shown.includes(answer.key)) return;
    try {
      pi.sendMessage({ customType: link.customType, content: answer.line, display: true }, { deliverAs: "nextTurn" });
      process.env[LEASE_SHOWN_ENV] = [...shown, answer.key].join(",");
    } catch {
      // not sent, not marked: the next answer tries again
    }
  };

  const run = async (ctx: CommandContext, provider: string): Promise<void> => {
    running = true;
    try {
      const result = await spawnSessions(config, ctx, ["pi", "session", "lease", "--provider", provider], timeoutMs);
      const answer = parseLease(result);
      if (answer === undefined) answers.delete(provider);
      else {
        answers.set(provider, answer);
        if (provider === current) show(answer); // a late answer after a switch: not shown, key unmarked
      }
    } catch {
      answers.delete(provider);
    } finally {
      running = false;
      const next = queued;
      queued = undefined;
      if (next !== undefined) void run(next.ctx, next.provider);
    }
  };

  const call = (ctx: unknown, provider: string | undefined): void => {
    if (provider === undefined) return;
    current = provider;
    if (typeof ctx !== "object" || ctx === null) return; // no context: no session to lease for
    const context = ctx as CommandContext;
    if (running) queued = { ctx: context, provider };
    else void run(context, provider);
  };

  pi.on("session_start", (_event, ctx) => {
    call(ctx, providerIn(ctx));
  });

  // always: a switch drops the old provider's lease, the verb does that in the same pass
  pi.on("model_select", (event, ctx) => {
    call(ctx, providerIn(event) ?? providerIn(ctx));
  });

  // re-assert while nothing is known, the server is local (a stop, crash or restart clears leases) or still starting
  pi.on("before_agent_start", (_event, ctx) => {
    const provider = providerIn(ctx);
    if (provider === undefined) return undefined;
    current = provider;
    const last = answers.get(provider);
    if (last === undefined || last.local || last.pending) call(ctx, provider);
    return undefined;
  });
}

// config undefined: the hook cannot run, index.ts says so at session start; only the join command (which says so) is registered
export function registerBoard(pi: ExtensionAPI, config: Config | undefined, link: BoardLink): void {
  registerJoin(pi, config, link);
  if (config === undefined) return;
  registerLease(pi, config, link);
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
