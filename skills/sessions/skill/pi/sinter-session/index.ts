// Sinter's Pi session extension (Pi sessions spec D5, D6): event plumbing only; every rule lives in
// pi_session_hook.py beside this file. Config: session-command.json beside this file = {python, prefix}; python
// absolute (sinter.py install writes it). Hook call: `python -I -B pi_session_hook.py <event> <session id> <cwd>
// <session file> [-- <value>]` (-B: no __pycache__ in the installed folder), spawnSync, 5 s timeout: calls never
// interleave, `end` is done before shutdown returns.
// Binding cache [R2-m1]: unknown until a reply; `path` skipped only after a reply (or `path`'s own empty answer)
// said unbound; a call with no reply keeps the cache. Any tool not known as file-only (bash, powershell, other
// extensions' tools) and a user `!` command make it unknown again: a join may have run there (R5). `path` failure ->
// block (fail closed, D6); a hook that cannot run at all -> the reason names the install command and session start
// shows one notice (A-I2); any other failure -> nothing injected, no block. Wake: fs.watch on the wake folder only (no
// stat polling, no timer: pinned by test); the wake file's contents are never read. fs.watch on network or \\wsl$
// paths does not fire (spec D5).
import { spawnSync } from "node:child_process";
import { readFileSync, unlinkSync, watch, type FSWatcher } from "node:fs";
import { basename, dirname, isAbsolute, join } from "node:path";
import { fileURLToPath } from "node:url";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const HERE = dirname(fileURLToPath(import.meta.url));
const HOOK = join(HERE, "pi_session_hook.py");
const CONFIG = join(HERE, "session-command.json");
const TIMEOUT_MS = 5_000;
const HEARTBEAT_MS = 60_000; // turn_end calls `heartbeat` only past this since the last call (I9)
const BARE_PREFIX = "sessions.py"; // sessions_outside.BARE_PREFIX: no prefix in the config
const UNAVAILABLE = "Sinter session hook unavailable";
const INSTALL_HINT = "run sinter.py install --apply"; // what mends a hook that cannot run (A-I2)
const NO_CONFIG = `no usable session-command.json beside it: ${INSTALL_HINT}`;
// exit 2 + empty stdout = Python found no hook file (`can't open file`): extension removed under this Pi (N-M2)
const HOOK_GONE = "Sinter session hook missing: restart Pi; if it stays, run `python sinter.py install --apply`.";
const NOTICE = "Sinter: write and edit are blocked in this Pi session until its session hook runs: {why}";
const WAKE_TEXT = "Sinter: new work or a message for you: run `{prefix} pi session inbox`";
const TAKE_TRIES = 3; // A-M1: an unlink refused for a moment (a writer's handle, an antivirus scan) is tried again
const TAKE_PAUSE_MS = 25; // between tries: a synchronous wait (Atomics.wait), never a timer
const PAUSE_CELL = new Int32Array(new SharedArrayBuffer(4));
const REFUSED_UNLINK = new Set(["EBUSY", "EPERM", "EACCES"]);
const FENCED_TOOLS = new Set(["write", "edit"]);
const FILE_ONLY_TOOLS = new Set(["read", "grep", "find", "ls", "write", "edit"]); // cannot run a join

type Config = { python: string; prefix: string };
type Session = { id: string; cwd: string; file: string };
type Reply = { bound: boolean; rowId: string; wakePath: string; pending: boolean; lines: string[] };
type Block = { block: true; reason: string };
type Manager = { getSessionId?: unknown; getSessionFile?: unknown };
type Context = { hasUI?: unknown; cwd?: unknown; sessionManager?: Manager };

function readConfig(): Config | undefined {
  try {
    const text = readFileSync(CONFIG, "utf8");
    const parsed: unknown = JSON.parse(text.charCodeAt(0) === 0xfeff ? text.slice(1) : text);
    if (typeof parsed !== "object" || parsed === null) return undefined;
    const { python, prefix } = parsed as Record<string, unknown>;
    // absolute only: a relative python would resolve against PATH or the session's cwd, which the model writes
    if (typeof python !== "string" || !isAbsolute(python)) return undefined;
    return { python, prefix: typeof prefix === "string" && prefix.trim() !== "" ? prefix.trim() : BARE_PREFIX };
  } catch {
    return undefined;
  }
}

function sessionOf(ctx: unknown): Session | undefined {
  try {
    const context = (ctx ?? {}) as Context;
    const manager = context.sessionManager;
    const id = typeof manager?.getSessionId === "function" ? manager.getSessionId() : undefined;
    const file = typeof manager?.getSessionFile === "function" ? manager.getSessionFile() : undefined;
    if (typeof id !== "string" || id === "" || typeof context.cwd !== "string") return undefined;
    return { id, cwd: context.cwd, file: typeof file === "string" ? file : "" }; // no file yet: the hook uses cwd
  } catch {
    return undefined;
  }
}

function callHook(config: Config, event: string, session: Session, value?: string) {
  const args = ["-I", "-B", HOOK, event, session.id, session.cwd, session.file];
  if (value !== undefined) args.push("--", value);
  return spawnSync(config.python, args, {
    encoding: "utf8",
    timeout: TIMEOUT_MS,
    windowsHide: true,
    stdio: ["ignore", "pipe", "pipe"],
  });
}

function parseReply(stdout: string): Reply | undefined {
  try {
    const parsed: unknown = JSON.parse(stdout);
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) return undefined;
    const { bound, rowId, wakePath, pending, lines } = parsed as Record<string, unknown>;
    if (typeof bound !== "boolean" || typeof pending !== "boolean" || typeof rowId !== "string" || rowId === "") {
      return undefined;
    }
    // the wake path is unlinked: only an absolute `<rowId>.wake`, never another file a reply names
    if (typeof wakePath !== "string" || !isAbsolute(wakePath) || basename(wakePath) !== `${rowId}.wake`) {
      return undefined;
    }
    if (!Array.isArray(lines) || !lines.every((line) => typeof line === "string")) return undefined;
    return { bound, rowId, wakePath, pending, lines: lines as string[] };
  } catch {
    return undefined;
  }
}

function unavailable(why: string): Block {
  return { block: true, reason: `${UNAVAILABLE}: ${why}` };
}

function runFault(python: string, error: Error): string {
  // spawnSync's own failure: the hook never ran (the pinned Python gone, a venv deleted) or ran past the timeout
  if ((error as { code?: unknown }).code === "ETIMEDOUT") {
    return `the hook ran past ${TIMEOUT_MS / 1000} s; if it keeps doing so, ${INSTALL_HINT}`;
  }
  return `cannot run ${python} (${error.message}): ${INSTALL_HINT} (Python moved?)`;
}

function sameName(left: string, right: string): boolean {
  return process.platform === "win32" ? left.toLowerCase() === right.toLowerCase() : left === right;
}

export default function (pi: ExtensionAPI): void {
  const config = readConfig(); // read once at load, as sinter-guard.ts
  let binding: "unknown" | "bound" | "unbound" = "unknown";
  let ended = false; // after `end`: no more event calls (a late idle would void the successor mark)
  let lastCallAt = Number.NEGATIVE_INFINITY;
  let hasUI = false;
  let watcher: FSWatcher | undefined;
  let watched: string | undefined;
  let fault: string | undefined; // the last ask's hook could not run at all: why, with the fix (A-I2)

  function remember(ctx: unknown): void {
    const flag = (ctx as Context | undefined)?.hasUI;
    if (typeof flag === "boolean") hasUI = flag;
  }

  function ask(event: string, ctx: unknown, value?: string): Reply | undefined {
    fault = undefined;
    const session = sessionOf(ctx);
    if (ended || session === undefined) return undefined;
    if (config === undefined) {
      fault = NO_CONFIG;
      return undefined;
    }
    lastCallAt = Date.now();
    const run = callHook(config, event, session, value);
    if (run.error) fault = runFault(config.python, run.error);
    if (run.error || run.status !== 0 || typeof run.stdout !== "string") return undefined;
    const reply = parseReply(run.stdout);
    if (reply !== undefined) binding = reply.bound ? "bound" : "unbound";
    return reply;
  }

  function forget(): void {
    if (binding === "unbound") binding = "unknown";
  }

  function take(wakePath: string): boolean {
    for (let tried = 1; ; tried += 1) {
      try {
        unlinkSync(wakePath); // the own unlink decides
        return true;
      } catch (error) {
        // ENOENT: another consumer took it; another error, or still refused after the tries: left for the next event
        const code = (error as { code?: unknown } | null)?.code;
        if (typeof code !== "string" || !REFUSED_UNLINK.has(code) || tried >= TAKE_TRIES) return false;
        Atomics.wait(PAUSE_CELL, 0, 0, TAKE_PAUSE_MS);
      }
    }
  }

  function wake(): void {
    const prefix = config?.prefix ?? BARE_PREFIX;
    const content = WAKE_TEXT.replace("{prefix}", () => prefix); // a function: `$` in the prefix stays literal
    pi.sendMessage(
      { customType: "sinter", content, display: true },
      hasUI ? { deliverAs: "followUp", triggerTurn: true } : { deliverAs: "nextTurn" },
    );
  }

  function close(): void {
    const open = watcher;
    watcher = undefined;
    watched = undefined;
    try {
      open?.close();
    } catch {
      // already closed
    }
  }

  function arm(reply: Reply | undefined): void {
    if (reply === undefined) return; // no reply: the watch stays as it is
    if (!reply.bound || ended) return close();
    if (watcher !== undefined && watched === reply.wakePath) return;
    close();
    const wakePath = reply.wakePath;
    const name = basename(wakePath);
    try {
      const made = watch(dirname(wakePath), (_type, changed) => {
        try {
          if (watcher !== made || ended) return;
          if (changed !== null && changed !== undefined && !sameName(String(changed), name)) return;
          if (take(wakePath)) wake();
        } catch {
          // never thrown into Pi's process (T8-M2)
        }
      });
      made.on("error", () => {
        if (watcher === made) close(); // re-armed on the next reply
      });
      made.unref(); // never keeps Pi's process alive
      watcher = made;
      watched = wakePath;
    } catch {
      close(); // no wake folder yet: armed on a later reply
    }
  }

  function fence(input: unknown, ctx: unknown): Block | undefined {
    const tool = (typeof input === "object" && input !== null ? input : {}) as Record<string, unknown>;
    const raw = tool.path;
    if (typeof raw !== "string") return unavailable("no path in the tool input");
    if (config === undefined) return unavailable(NO_CONFIG);
    const session = sessionOf(ctx);
    if (session === undefined) return unavailable("no session id");
    const run = callHook(config, "path", session, raw);
    if (run.error) return unavailable(runFault(config.python, run.error));
    const stdout = typeof run.stdout === "string" ? run.stdout : "";
    if (run.status === 2) return { block: true, reason: stdout.trim() || HOOK_GONE };
    if (run.status !== 0) return unavailable(`exit ${run.status ?? run.signal}`);
    const resolved = stdout.replace(/\r?\n$/, "");
    if (resolved === "") {
      binding = "unbound"; // the path left as Pi has it; the same fact an event reply gives (A-M5)
      return undefined;
    }
    if (/[\r\n]/.test(resolved) || !isAbsolute(resolved)) return unavailable("unparsable answer");
    tool.path = resolved; // input is mutable and not re-validated (Pi docs, tool_call)
    return undefined;
  }

  pi.on("session_start", (_event, ctx) => {
    try {
      remember(ctx);
      const reply = ask("start", ctx);
      const why = fault;
      if (reply === undefined && why !== undefined) {
        const content = NOTICE.replace("{why}", () => why); // told before the first blocked write (A-I2)
        pi.sendMessage({ customType: "sinter", content, display: true }, { deliverAs: "nextTurn" });
      }
      if (reply !== undefined && reply.lines.length > 0) {
        const content = reply.lines.join("\n");
        pi.sendMessage({ customType: "sinter", content, display: true }, { deliverAs: "nextTurn" });
      }
      arm(reply);
      // a wake left while no session watched [I1]: consumed; a turn only when work still waits (A-M3, Q3)
      if (reply?.bound && take(reply.wakePath) && reply.pending) wake();
    } catch {
      // nothing injected
    }
  });

  pi.on("before_agent_start", (_event, ctx) => {
    try {
      remember(ctx);
      const reply = ask("turn", ctx);
      arm(reply);
      if (reply === undefined || reply.lines.length === 0) return undefined;
      return { message: { customType: "sinter", content: reply.lines.join("\n"), display: true } };
    } catch {
      return undefined;
    }
  });

  pi.on("turn_end", (_event, ctx) => {
    try {
      remember(ctx);
      if (Date.now() - lastCallAt > HEARTBEAT_MS) arm(ask("heartbeat", ctx));
    } catch {
      // nothing
    }
  });

  pi.on("agent_settled", (event, ctx) => {
    try {
      remember(ctx);
      const reply = ask("idle", ctx);
      arm(reply);
      // the user aborted: no turn started behind their back; the wake waits for the next settle (T8-M1)
      if ((event as { aborted?: unknown } | undefined)?.aborted === true) return;
      // a wake whose watch event was missed: consumed here, a turn only when the reply says work waits [R2-m6]
      if (reply?.bound && take(reply.wakePath) && reply.pending) wake();
    } catch {
      // nothing
    }
  });

  pi.on("session_shutdown", (event, ctx) => {
    try {
      close();
      const target = (event as { targetSessionFile?: unknown } | undefined)?.targetSessionFile;
      ask("end", ctx, typeof target === "string" && target !== "" ? target : undefined);
    } catch {
      // nothing
    } finally {
      ended = true;
      close();
    }
  });

  pi.on("tool_call", (event, ctx) => {
    remember(ctx);
    const name = (event as { toolName?: unknown } | undefined)?.toolName;
    if (typeof name !== "string") return undefined;
    if (!FENCED_TOOLS.has(name)) {
      if (!FILE_ONLY_TOOLS.has(name)) forget();
      return undefined;
    }
    if (binding === "unbound") return undefined;
    try {
      return fence((event as { input?: unknown }).input, ctx);
    } catch (error) {
      return unavailable(error instanceof Error ? error.message : "error");
    }
  });

  pi.on("tool_result", (event) => {
    const name = (event as { toolName?: unknown } | undefined)?.toolName;
    if (typeof name === "string" && FILE_ONLY_TOOLS.has(name)) return undefined;
    forget();
    return undefined;
  });

  pi.on("user_bash", () => {
    forget(); // the user may run join from `!`
    return undefined;
  });
}
