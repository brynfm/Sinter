// The board's Pi events beside index.ts's own handlers: event plumbing only, every rule lives in pi_session_hook.py.
// `link` = index.ts's ask (one hook call, which also keeps its binding cache), forget and message type.
import { spawn } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import { mkdirSync, renameSync, unlinkSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import type { Config } from "./config.ts";

// sessions_pi_session TREE_GIT_SECONDS (600 s) + 30 s: the join's tree make is the longest step (a test pins it)
export const JOIN_TIMEOUT_MS = 630_000;
// the lease verb runs git reads and, on a switch, may stop a server under its server.lock (health and stop grace):
// seconds, not a join's time; this is the backstop, so a stuck run never holds the one slot
export const LEASE_TIMEOUT_MS = 60_000;
const LEASE_SHOWN_ENV = "SINTER_PI_LEASE_SHOWN"; // comma-joined keys of the lease lines shown: survives a reload, as MARK_ENV
// the same for the billing verb's lines. "Once" = once per Pi process tree: a child Pi (nested session, worker run from
// the agent's shell) inherits the env and never shows a line shown here; `/new` in this process shows none again
const BILLING_SHOWN_ENV = "SINTER_PI_BILLING_SHOWN";
// sessions_pi_state.PLAN_PROVIDERS: providers whose login can bill to a plan (a test pins the copy)
export const PLAN_PROVIDERS = ["openai", "openai-codex"];
// index.ts HEARTBEAT_MS (a test pins it; board.ts cannot import index.ts): a plan provider's turn_end probe spacing (R1)
export const BILLING_HEARTBEAT_MS = 60_000;
const OUTPUT_CAP = 262_144; // bytes kept of each stream: a briefing is a few KB
const KILL_GRACE_MS = 2_000;
const NOT_SET_UP = "Sinter: /sinter-join is not set up here: run `python sinter.py install --apply`, then restart Pi.";
const NO_SESSION = "Sinter: this Pi session has no id yet: try /sinter-join again after Pi's first message.";
// j403 add path; copies of Python's contract (a test pins each): not-listed exit and project line
// (sessions_pi_session), intents folder (sessions_pi_join_intent), external add's role rule (sessions_external)
const JOIN_NOT_LISTED_EXIT = 4;
const PROJECT_LINE = "project: ";
const INTENTS_FOLDER = "join-intents";
const ROLE_SHAPE = /^[a-z0-9-]{1,32}$/;
const RUN_SHAPED = /^j[0-9]+-[0-9]+$/;
const NONCE_BYTES = 32;
const NOT_JOINED = "Not joined.";
const ADD_NEEDS_TERMINAL = "Adding a role needs the Pi terminal; in Zed/RPC the coordinator adds it.";
// j614 S2b T8: `/sinter-join` with no role. `pi session roles` (sessions_pi_pick) reads only: this is the backstop
export const ROLES_TIMEOUT_MS = 60_000;
const RETAKE_REASONS = ["new", "resume", "fork"]; // Pi's session_start reasons that carry previousSessionFile
export const NO_ROLE = "None: join no role"; // the pick list's first option: a stray Enter joins nothing
const PICK_TITLE = "Join the board as which role?";
const ROLES_UNREAD = "Sinter: the project's roles could not be read: try /sinter-join <role>.";

// What a command handler's ctx holds (Pi's ExtensionCommandContext), read defensively
type CommandContext = {
  hasUI?: unknown;
  mode?: unknown;
  cwd?: unknown;
  model?: unknown;
  ui?: { notify?: unknown; select?: unknown };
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
// stdinText: written to the child's stdin, then closed (the add's nonce: never argv or env); none = stdin ignored.
export function spawnSessions(
  config: Config,
  ctx: CommandContext,
  args: string[],
  timeoutMs: number = JOIN_TIMEOUT_MS,
  stdinText?: string,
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
        stdio: [stdinText === undefined ? "ignore" : "pipe", "pipe", "pipe"],
      });
      if (stdinText !== undefined && child.stdin !== null) {
        // review I7: Python may exit before reading, or the spawn fail (ENOENT): a write error, never an uncaught one
        child.stdin.on("error", () => {});
        child.stdin.end(stdinText);
      }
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

export type LastRow = { sessionId: string; rowId: string; wakePath: string };

export type BoardLink = {
  ask(event: string, ctx: unknown, value?: string): { lines: string[] } | undefined;
  forget(): void;
  joined(ctx: unknown, takeWaitingWake: boolean): void; // always ask the hook and arm the verified watch
  customType: string;
  lastRow(): LastRow | undefined; // the last hook reply's row and wake file (j403 review I6)
};

// The project Python names after the not-listed refusal (review I5): its last `project: ` line; none = no add
function projectOf(result: SpawnResult): string | undefined {
  const line = linesOf(result.stdout).filter((one) => one.startsWith(PROJECT_LINE)).pop();
  const name = line?.slice(PROJECT_LINE.length).trim();
  return name ? name : undefined;
}

// Where an add may run (spec D1): Pi's terminal UI with both its own streams terminals, and this session's row from
// the last hook reply; its Pi state folder = the wake file's grandparent (outside_hook_core.wake_file). Else none.
function addPlace(ctx: CommandContext, link: BoardLink): { rowId: string; state: string } | undefined {
  if (ctx.mode !== "tui" || process.stdin.isTTY !== true || process.stdout.isTTY !== true) return undefined;
  try {
    const row = link.lastRow();
    if (row === undefined || row.sessionId !== sessionIdOf(ctx)) return undefined;
    return { rowId: row.rowId, state: dirname(dirname(row.wakePath)) };
  } catch {
    return undefined;
  }
}

// A select, never Pi's confirm: confirm preselects Yes, so a stray Enter in a window that took focus would add. "No"
// first (preselected); only the exact yes option proceeds; absent, throwing, cancelled or anything else = no (review M7)
async function confirmed(ctx: CommandContext, question: string, yes: string): Promise<boolean> {
  try {
    if (typeof ctx.ui?.select !== "function") return false;
    return (await ctx.ui.select(question, ["No", yes], { blockedKind: "permission" })) === yes;
  } catch {
    return false;
  }
}

// The one-shot intent (spec D2, review I4): <state>/join-intents/<row>.json, written whole under a temp name, renamed in
function writeIntent(state: string, rowId: string, role: string, nonce: string): void {
  const folder = join(state, INTENTS_FOLDER);
  mkdirSync(folder, { recursive: true });
  const nonceSha256 = createHash("sha256").update(nonce, "ascii").digest("hex");
  const temp = join(folder, `${rowId}.${process.pid}.${randomBytes(4).toString("hex")}.tmp`);
  writeFileSync(temp, JSON.stringify({ role, nonceSha256, createdAt: new Date().toISOString() }), { encoding: "utf8", flag: "wx" });
  try {
    renameSync(temp, join(folder, `${rowId}.json`));
  } catch (error) {
    try {
      unlinkSync(temp);
    } catch {
      // left: Python reads only <row>.json
    }
    throw error;
  }
}

// Exit 4 (role not listed): the add offered only where spec D1 allows, after the user's confirm; the --add run's result is
// final (review M3). undefined = told here already, nothing more to show.
async function offerAdd(config: Config, ctx: CommandContext, link: BoardLink, role: string, refused: SpawnResult): Promise<SpawnResult | undefined> {
  const project = projectOf(refused);
  const place = project === undefined ? undefined : addPlace(ctx, link);
  if (!ROLE_SHAPE.test(role) || RUN_SHAPED.test(role)) {
    notify(ctx, failureNotice(refused, "join"), "error"); // external add would refuse it too: no futile confirm
    return undefined;
  }
  if (place === undefined) {
    notify(ctx, failureNotice(refused, "join"), "error");
    notify(ctx, ADD_NEEDS_TERMINAL);
    return undefined;
  }
  if (!(await confirmed(ctx, `Add pi:${role} to ${project}'s board and join it?`, `Yes, add pi:${role}`))) {
    notify(ctx, NOT_JOINED);
    return undefined;
  }
  const nonce = randomBytes(NONCE_BYTES).toString("hex");
  try {
    writeIntent(place.state, place.rowId, role, nonce);
  } catch (error) {
    notify(ctx, `Sinter: the join could not be confirmed: ${error instanceof Error ? error.message : String(error)}`, "error");
    return undefined;
  }
  return spawnSessions(config, ctx, ["pi", "session", "join", "--role", role, "--add"], JOIN_TIMEOUT_MS, nonce);
}

type RolesAnswer = { retake: string | null; free: string[]; held: string[] };

// Exit 0 and one JSON line (the last non-empty) {retake, free, held}, every role of ROLE_SHAPE; else no answer
export function parseRoles(result: SpawnResult): RolesAnswer | undefined {
  if (result.status !== 0 || result.error !== undefined) return undefined;
  const text = linesOf(result.stdout).pop();
  if (text === undefined) return undefined;
  const roles = (list: unknown): string[] | undefined =>
    Array.isArray(list) && list.every((one) => typeof one === "string" && ROLE_SHAPE.test(one)) ? (list as string[]) : undefined;
  try {
    const value: unknown = JSON.parse(text);
    if (typeof value !== "object" || value === null) return undefined;
    const answer = value as Record<string, unknown>;
    const free = roles(answer.free);
    const held = roles(answer.held);
    const retake = answer.retake;
    if (free === undefined || held === undefined) return undefined;
    if (retake !== null && (typeof retake !== "string" || !ROLE_SHAPE.test(retake))) return undefined;
    return { retake, free, held };
  } catch {
    return undefined;
  }
}

// The one line when no list is shown: the free roles (print mode), else the held ones (none free)
function rolesLine(answer: RolesAnswer): string {
  if (answer.free.length > 0) return `Sinter: free roles: ${answer.free.join(", ")}. To join one, type /sinter-join <role> in the Pi terminal.`;
  const held = answer.held.length > 0 ? `held: ${answer.held.join(", ")}` : "no role yet";
  return `Sinter: no free role (${held}). To join by name, type /sinter-join <role>.`;
}

// Pi's session_start after /new, fork or resume (Pi 1.7 docs): the session file this window left. The runtime reloads
// then, so this load's own start event names it; any other start: none.
function previousOf(event: unknown): string | undefined {
  try {
    const start = event as { reason?: unknown; previousSessionFile?: unknown } | undefined;
    const file = start?.previousSessionFile;
    const reason = start?.reason;
    return typeof reason === "string" && RETAKE_REASONS.includes(reason) && typeof file === "string" && file !== "" ? file : undefined;
  } catch {
    return undefined;
  }
}

// `/sinter-join` with no role: the role this window held before (/new, fork, resume: the old row's successor mark,
// checked by Python), else a pick list of the free roles. A select, "None" first: never a silent join. No UI (print
// mode): never a join, one line on stderr. undefined = told here, nothing to join.
async function pickRole(config: Config, ctx: CommandContext, previous: string | undefined): Promise<string | undefined> {
  const args = ["pi", "session", "roles", ...(previous === undefined ? [] : [`--previous=${previous}`])];
  const result = await spawnSessions(config, ctx, args, ROLES_TIMEOUT_MS);
  const answer = parseRoles(result);
  const ui = ctx.hasUI === true;
  const say = (line: string, level?: "error"): void => {
    if (ui) notify(ctx, line, level);
    else process.stderr.write(`${line}\n`);
  };
  if (answer === undefined) {
    say(result.status === 0 && result.error === undefined ? ROLES_UNREAD : failureNotice(result, "roles"), "error");
    return undefined;
  }
  if (!ui || (answer.retake === null && answer.free.length === 0)) {
    say(rolesLine(answer));
    return undefined;
  }
  if (answer.retake !== null) {
    notify(ctx, `Sinter: this window held pi:${answer.retake}: joining it again.`);
    return answer.retake;
  }
  const options = [NO_ROLE, ...answer.free.map((role) => `pi:${role}`)];
  let picked: unknown;
  try {
    if (typeof ctx.ui?.select === "function") picked = await ctx.ui.select(PICK_TITLE, options, { blockedKind: "permission" });
  } catch {
    picked = undefined;
  }
  const index = typeof picked === "string" ? options.indexOf(picked) : -1;
  if (index < 1) {
    notify(ctx, NOT_JOINED);
    return undefined;
  }
  return answer.free[index - 1];
}

// D2: `/sinter-join <role>`, typed by the person (Pi runs extension commands from typed input, RPC prompt and print
// mode's message only; no tool registered). The Python verb decides everything; this carries its briefing back.
// j403: a plain join first; an unlisted role (exit 4) may then be added through offerAdd. A seat held or reserved
// (j614 S2b T7): exit 2, its one line naming the owner's `role claim --takeover`; never a confirm here (decision
// 2026-12-13: no new handover authority). No role (T8): pickRole.
function registerJoin(pi: ExtensionAPI, config: Config | undefined, link: BoardLink): void {
  let previous: string | undefined; // this load's session_start: the session file /new, fork or resume left
  pi.on("session_start", (event) => {
    previous = previousOf(event);
  });
  pi.registerCommand("sinter-join", {
    description: "Join the Sinter board as a role: /sinter-join <role> (in the Pi terminal it can add an unlisted role after a confirm); no role: the one this window held, else a pick list",
    handler: async (args: string, rawContext: unknown) => {
      const ctx = rawContext as CommandContext;
      let role = String(args ?? "").trim();
      // print mode (`pi -p`) has no UI: refused; a bare /sinter-join there prints the free roles only (pickRole). RPC
      // mode has one and a model's bash can start it too: no boundary
      if (ctx.hasUI !== true && role !== "") return;
      if (config === undefined || config.sessions === null) {
        notify(ctx, NOT_SET_UP, "error");
        return;
      }
      if (sessionIdOf(ctx) === undefined || typeof ctx.cwd !== "string") {
        notify(ctx, NO_SESSION, "error");
        return;
      }
      if (role === "") {
        try {
          const picked = await pickRole(config, ctx, previous);
          if (picked === undefined) return;
          role = picked;
        } catch {
          return;
        }
      }
      notify(ctx, `Joining pi:${role}...`); // the tree make can take minutes
      try {
        let result: SpawnResult | undefined = await spawnSessions(config, ctx, ["pi", "session", "join", "--role", role], JOIN_TIMEOUT_MS);
        if (result.status === JOIN_NOT_LISTED_EXIT && result.error === undefined) {
          result = await offerAdd(config, ctx, link, role, result);
          if (result === undefined) return;
        }
        if (result.status === 0 && result.error === undefined) {
          let briefingMissed = false;
          if (result.stdout.trim() !== "") {
            try {
              pi.sendMessage({ customType: link.customType, content: result.stdout, display: true }, { deliverAs: "nextTurn" });
            } catch {
              briefingMissed = true;
            }
          }
          if (briefingMissed) notify(ctx, "Joined. Pi could not deliver the briefing.", "error");
          else notify(ctx, `Joined pi:${role}`);
          link.joined(ctx, !briefingMissed); // no run settles after a command to arm the watch
        } else {
          notify(ctx, failureNotice(result, "join"), "error");
        }
      } catch {
        // No retry: the command may already have joined.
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

// A verb's line, once per key: `envName` holds the keys shown (comma-joined; survives a reload, as MARK_ENV). A failed
// send marks nothing: the next answer with that key tries again.
function showOnce(pi: ExtensionAPI, link: BoardLink, envName: string, line: string | null, key: string | null): void {
  if (line === null || key === null) return;
  const shown = (process.env[envName] ?? "").split(",").filter((one) => one !== "");
  if (shown.includes(key)) return;
  try {
    pi.sendMessage({ customType: link.customType, content: line, display: true }, { deliverAs: "nextTurn" });
    process.env[envName] = [...shown, key].join(",");
  } catch {
    // not sent, not marked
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
  const show = (answer: LeaseAnswer): void => showOnce(pi, link, LEASE_SHOWN_ENV, answer.line, answer.key);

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

// D4: what the billing verb said that the extension uses; the verb itself records the kind in the state file
type BillingAnswer = { line: string | null; key: string | null };

// Exit 0 and one JSON line (the last non-empty) with a string `kind`; anything else = no answer (silent)
function parseBilling(result: SpawnResult): BillingAnswer | undefined {
  if (result.status !== 0 || result.error !== undefined) return undefined;
  const text = linesOf(result.stdout).pop();
  if (text === undefined) return undefined;
  try {
    const value: unknown = JSON.parse(text);
    if (typeof value !== "object" || value === null) return undefined;
    const answer = value as Record<string, unknown>;
    if (typeof answer.kind !== "string") return undefined;
    return {
      line: typeof answer.line === "string" && answer.line !== "" ? answer.line : null,
      key: typeof answer.key === "string" && answer.key !== "" ? answer.key : null,
    };
  } catch {
    return undefined;
  }
}

// model_select's previousModel, read defensively as providerIn
function previousProviderIn(event: unknown): string | undefined {
  try {
    const model = typeof event === "object" && event !== null ? (event as { previousModel?: unknown }).previousModel : undefined;
    return providerOf(model);
  } catch {
    return undefined;
  }
}

function isPlanProvider(provider: string | undefined): provider is string {
  return provider !== undefined && PLAN_PROVIDERS.includes(provider);
}

// D4 plumbing (R1, I1): `pi session billing --provider P` records how P bills now in the session's state file. Every
// provider: session start and each model switch. A plan provider also: each run start and settle; turn_end once
// `heartbeatMs` passed since its last probe (a long run); while a run is active, `heartbeatMs` after its last probe
// with no event (a long tool: the hook's hold is 2 heartbeats, outside_hook_cost.HOLD_MIN_S; F-I2); once more when the
// session switches away from it (closing bracket). Async (never holds a turn); per provider one running and one queued
// (latest wins within that provider: one provider's probe never waits behind another's); every failure silent: only
// the verb's `line` shows, once per key. The run timer is cleared at settle and session end.
// Timeout = the lease's (spec D4). `timeoutMs`, `heartbeatMs`: a test passes short ones.
export function registerBilling(
  pi: ExtensionAPI,
  config: Config,
  link: BoardLink,
  timeoutMs = LEASE_TIMEOUT_MS,
  heartbeatMs = BILLING_HEARTBEAT_MS,
): void {
  if (config.sessions === null) return;
  const running = new Set<string>();
  const queued = new Map<string, CommandContext>(); // provider -> the ctx of its one queued probe
  const lastProbe = new Map<string, number>(); // provider -> Date.now() at its last probe's launch, a failed one too
  let current: string | undefined; // the provider the session named last
  let active: CommandContext | undefined; // the running agent's ctx: set from run start to settle or session end
  let timer: ReturnType<typeof setTimeout> | undefined; // the run timer: next probe of `current` while `active`

  const disarm = (): void => {
    if (timer !== undefined) clearTimeout(timer);
    timer = undefined;
  };

  // Re-armed at each launch of a probe of `current`: the next one comes `heartbeatMs` after the last, whatever its cause
  const arm = (): void => {
    disarm();
    if (active === undefined || !isPlanProvider(current) || !(heartbeatMs > 0)) return;
    const handle = setTimeout(() => {
      timer = undefined;
      if (active !== undefined && isPlanProvider(current)) probe(active, current);
    }, heartbeatMs);
    handle.unref?.();
    timer = handle;
  };

  const run = async (ctx: CommandContext, provider: string): Promise<void> => {
    running.add(provider);
    lastProbe.set(provider, Date.now());
    if (provider === current) arm();
    try {
      const result = await spawnSessions(config, ctx, ["pi", "session", "billing", "--provider", provider], timeoutMs);
      const answer = parseBilling(result);
      if (answer !== undefined) showOnce(pi, link, BILLING_SHOWN_ENV, answer.line, answer.key);
    } catch {
      // silent: the next probe tries again
    } finally {
      running.delete(provider);
      const next = queued.get(provider);
      queued.delete(provider);
      if (next !== undefined) void run(next, provider);
    }
  };

  const probe = (ctx: unknown, provider: string | undefined): void => {
    if (provider === undefined || typeof ctx !== "object" || ctx === null) return; // no context: no session to probe for
    const context = ctx as CommandContext;
    if (running.has(provider)) queued.set(provider, context);
    else void run(context, provider);
  };

  const name = (provider: string | undefined): void => {
    if (provider !== undefined) current = provider;
  };

  pi.on("session_start", (_event, ctx) => {
    const provider = providerIn(ctx);
    name(provider);
    probe(ctx, provider);
  });

  pi.on("model_select", (event, ctx) => {
    const provider = providerIn(event) ?? providerIn(ctx);
    const previous = previousProviderIn(event) ?? current;
    name(provider);
    if (isPlanProvider(previous) && previous !== provider) probe(ctx, previous); // closes the old provider's plan span
    probe(ctx, provider);
  });

  pi.on("before_agent_start", (_event, ctx) => {
    const provider = providerIn(ctx);
    name(provider);
    if (typeof ctx === "object" && ctx !== null) active = ctx as CommandContext;
    if (isPlanProvider(provider)) probe(ctx, provider);
    return undefined;
  });

  pi.on("agent_settled", (_event, ctx) => {
    active = undefined;
    disarm();
    const provider = providerIn(ctx) ?? current;
    if (isPlanProvider(provider)) probe(ctx, provider);
  });

  pi.on("session_shutdown", () => {
    active = undefined;
    disarm();
  });

  pi.on("turn_end", (_event, ctx) => {
    const provider = providerIn(ctx) ?? current;
    if (!isPlanProvider(provider)) return;
    const last = lastProbe.get(provider);
    if (last === undefined || Date.now() - last >= heartbeatMs) probe(ctx, provider);
  });
}

// config undefined: the hook cannot run, index.ts says so at session start; only the join command (which says so) is registered
export function registerBoard(pi: ExtensionAPI, config: Config | undefined, link: BoardLink): void {
  registerJoin(pi, config, link);
  if (config === undefined) return;
  registerLease(pi, config, link);
  registerBilling(pi, config, link);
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
