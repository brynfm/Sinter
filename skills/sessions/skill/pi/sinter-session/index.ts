// Sinter's Pi session extension (Pi sessions spec D5, D6): event plumbing only; every rule lives in
// pi_session_hook.py beside this file. Config (config.ts): session-command.json beside this file = {python, prefix,
// sessions}; python absolute (sinter.py install writes it). Compact re-briefing: board.ts. Hook call: `python -I -B
// pi_session_hook.py <event> <session id> <cwd> <session file> [-- <value>]` (-B: no __pycache__ in the installed
// folder), spawnSync, 5 s timeout: calls never interleave, `end` is done before shutdown returns.
// Binding cache [R2-m1]: unknown until a reply; `path` skipped only after a reply (or `path`'s own empty answer)
// said unbound; a call with no reply keeps the cache. Any tool not known as file-only (bash, powershell, other
// extensions' tools) and a user `!` command make it unknown again: a join may have run there (R5). `path` failure ->
// block (fail closed, D6); a hook that cannot run at all -> the reason names the install command and session start
// shows one notice (A-I2); any other failure -> nothing injected, no block. Wake: fs.watch on the wake folder only (no
// stat polling, no timer: pinned by test); the wake file's contents are never read. fs.watch on network or \\wsl$
// paths does not fire (spec D5).
// Command check (command-guard spec D2, D4): bash and powershell calls, a user `!` (as bash) and Pi's find and grep
// meet the guard mod's rules, from byte-equal copies in guard/ (and joins.ts) loaded by import() at load (a failed
// load blocks shell commands, never the write fence, and is tried again at each use). Checked only while the command
// binding is bound: its own cache, set by every hook reply, the fence's `path` answer and `tree` (at before_agent_start
// when `turn` says bound, else at the run's first woken command); a failed call keeps it; never known -> unchecked. On
// a turn the board started (woken), each command's folder and git folders must lie in the session's tree or scratch
// folder, and a cd it relies on must surely take effect. The judging handlers are async but await in-process disk
// reads only; their one hook call (`tree`) runs before any await: hook calls never interleave (Pi preflights sibling
// tool calls one at a time).
// Limits (not a sandbox): the folder check reads Pi's start folder and the command's own cd only (not Pi's
// shellCommandPrefix, not a script's cd); hook and state files stay writable from bash; a nested `pi -p` is its own,
// unjoined session; an extension before this one that blocks a call or answers a `!` ends the dispatch first.
// Parser limits it shares: `builtin cd`, aliases, CDPATH, GIT_DIR/GIT_WORK_TREE env, git `-c core.worktree=...` and
// `-c alias.x='!...'`, `pwsh -wd`, junctions and links.
import { spawnSync } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import {
  closeSync, fstatSync, ftruncateSync, lstatSync, openSync, readFileSync, unlinkSync, watch, writeSync, type FSWatcher,
} from "node:fs";
import { access, readFile, stat } from "node:fs/promises";
import { homedir } from "node:os";
import { basename, dirname, isAbsolute, join } from "node:path";
import { fileURLToPath } from "node:url";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { registerBoard } from "./board.ts";
import { BARE_PREFIX, readConfig, setPiEnv, type Config } from "./config.ts";

const HERE = dirname(fileURLToPath(import.meta.url));
const HOOK = join(HERE, "pi_session_hook.py");
const TIMEOUT_MS = 5_000;
const HEARTBEAT_MS = 60_000; // turn_end calls `heartbeat` only past this since the last call (I9)
const SELECTION_REUSE_MS = 15_000; // < outside_hook_cost BILLING_HEARTBEAT_S / 2 (test-pinned): go's age budget left
const SELECTION_REFUSED = "Pi cannot confirm the current model."; // go's SELECTION_CHANGED opening (test-pinned)
const UNAVAILABLE = "Sinter session hook unavailable";
// sessions_pi_caller PI_MARK_ENV (a test pins it): set at load, so Pi's shells and the hook inherit it; `start`
// records its sha256, and sessions.py refuses a bound Pi caller without the matching mark (a Pi run with -ne)
const MARK_ENV = "SINTER_PI_MARK";
const SELECTION_ENV = "SINTER_PI_SELECTION"; // opaque revision only, never a model or billing decision
const MARK_BYTES = 32;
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
const CUSTOM_TYPE = "sinter"; // every message this extension sends, and the wake it recognises (tests read it here)
const SHELL_TOOLS = new Map<string, Shell>([["bash", "bash"], ["powershell", "powershell"]]);
const WALK_TOOLS = new Set(["find", "grep"]); // G5: a search over a whole drive or home folder
// guard folders.ts CD (a test pins parity): a cd only moves the folder the next commands run in, which the woken check
// reads; exempt only as a bare word (a program named cd with a path runs where the turn stands)
const CD_COMMANDS: Record<Shell, Set<string>> = {
  bash: new Set(["cd", "pushd", "popd"]),
  powershell: new Set(["cd", "chdir", "sl", "set-location", "pushd", "push-location", "popd", "pop-location"]),
};
const BACKSLASH = String.fromCharCode(92); // built, never typed
const LINE_BREAK = String.fromCharCode(10);
const UNTOLD_FOLDER = String.fromCharCode(0); // gitDirs' fallback: a -C/--git-dir/--work-tree the parse cannot read
const FOLDER_OPTION = /^(-C|--git-dir|--work-tree)(=|$)/; // git's global options that name a folder
const DRIVE_WORD = /^[A-Za-z]:$/; // PowerShell: moves the location to that drive; the parse does not follow it
const PATH_OPTION = /^-(path|literalpath)$/i; // a PowerShell cd's options that name its one path
const LITERAL_OPTION = /^-literalpath$/i;
// one path as written: no expansion, list or option
const PLAIN_PATH = /^(?!-)('[^']*'|"[^"$`]*"|[^'"$`@(){},;&|<>]+)$/;
const WILDCARD = /[[*?]/; // PowerShell -Path (and a bare path) reads these as a pattern
const LIST_JOINERS = new Set(["&&", "||", "|"]); // what joins commands into one list (`;` and `&` end it)
const MOVING_VERBS = new Set(["join", "leave"]); // board verbs that can change the tree this session is bound to
// a word the shell may expand into other words: `$X`, `$(...)`, backticks, braces, a PowerShell splat `@X`
const EXPANSION_START = /^[$`{@]/;
const CHECK_UNLOADED =
  "Sinter command check could not load: {error}. Shell commands are refused until it loads; it is tried again at each command. If this persists, restart Pi; if it still persists, run `python sinter.py install --apply`.";
const NO_COMMAND = "Sinter command check: the tool input holds no command text";
const COMMAND_HELD = "Sinter command check: another extension holds this command's text, so it cannot be judged";
// crash.ts CRASHED in Pi's words, built from the copy (never a hand copy): Pi keeps no guard log and runs no time
// budget. A clause crash.ts no longer holds stays as written; the error is then appended (test pins both swaps).
const CRASH_SWAPS: readonly (readonly [string, string])[] = [
  [" (a crash or a runaway check)", " (a crash)"],
  [" (the error is in ~/.claude/mods/guard-errors.log)", " (the error: {error})"],
];
const CHECK_OPENED =
  "guard: its check failed on {count} different {tool} commands in a row, so Pi now runs them unchecked until one is judged again. The guard is broken: tell the user.";
// The rule texts are the guard's, shared with Claude sessions (a parity test pins the copies), so a model reading one in
// Pi needs to know whose rules they are: this line says so, and a refusal that sends the model to `sessions.py ask
// --run` (a Pi caller cannot run `ask`) gets the Pi form after it.
const RULES_LINE = "Sinter (same command rules as Claude sessions):";
const ASK_RUN_ADVICE = "sessions.py ask --run";
const PI_ASK_LINE = 'In a Pi session, ask the person with: {prefix} pi session status --stuck "<what>" --on user';
const WOKEN_OUTSIDE =
  "A turn the board started runs commands only in this session's worktree {tree}: cd there first, or leave it for the person.";
const TREE_UNTOLD =
  "A turn the board started runs commands only in this session's worktree, and Sinter could not tell which folder that is: leave it for the person.";
const CD_UNSURE =
  "A turn the board started cannot be sure this cd takes effect, so what follows could run in the main tree: cd into an existing folder by its full path and join the next command with && (PowerShell: ; or &&), with no pipe, & or || around the cd. PowerShell: give the cd one path, or -Path or -LiteralPath and one path, nothing more ([ * ? only after -LiteralPath); no cd.. or other cd shortcut, no drive word (D:). Write the cd in a plain `cd <tree> && ...` line: no heredoc, $'...', ( ), { }, if or for in it; put long text in a file (git commit -F <file>).";
const GIT_UNTOLD =
  "A turn the board started runs git only in this session's worktree {tree}, and Sinter could not tell this git command's folder: an option it does not read comes before -C, --git-dir or --work-tree, or an expansion ($, a backtick, braces, a PowerShell @ splat) stands where git reads its options. Put git's -C first, or run git from the tree without that option or expansion.";

type Shell = "bash" | "powershell";
type CommandCheck = typeof import("./guard/command.ts");
type Streaks = ReturnType<typeof import("./guard/crash.ts").crashStreaks>;
type Joins = typeof import("./joins.ts").joins;
type Joined = import("./joins.ts").Joined;
type Guard = { check: CommandCheck; streaks: Streaks; count: number; crashed: string; joins: Joins };
type Command = import("./guard/command.ts").Command;
type Parsed = import("./guard/command.ts").Parsed;
type Place = { tree: string; scratch: string };
type Session = { id: string; cwd: string; file: string };
type Reply = { bound: boolean; rowId: string; wakePath: string; pending: boolean; lines: string[] };
type Block = { block: true; reason: string };
type Manager = { getSessionId?: unknown; getSessionFile?: unknown };
type Context = { hasUI?: unknown; cwd?: unknown; sessionManager?: Manager };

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

function cwdOf(ctx: unknown): string | null {
  const cwd = (ctx as Context | undefined)?.cwd;
  return typeof cwd === "string" ? cwd : null;
}

// The texts a write or edit puts in its file, for guard G9's file form: write's content, each edits[].newText.
function writtenTexts(fields: Record<string, unknown>): string[] {
  const edits: unknown[] = Array.isArray(fields.edits) ? fields.edits : [];
  const newTexts = edits.map((edit) => (typeof edit === "object" && edit !== null ? (edit as Record<string, unknown>).newText : undefined));
  return [fields.content, ...newTexts].filter((text): text is string => typeof text === "string");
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

// The disk as the command check reads it (guard command.ts GuardFs); a lookup that fails otherwise throws: the check
// fails that piece open itself.
const MISSING = new Set(["ENOENT", "ENOTDIR"]);
const nodeFs = {
  exists: async (path: string): Promise<boolean> => {
    try {
      await access(path);
      return true;
    } catch (error) {
      if (MISSING.has(String((error as { code?: unknown } | null)?.code))) return false;
      throw error;
    }
  },
  stat: async (path: string): Promise<"file" | "dir" | "other"> => {
    const found = await stat(path);
    return found.isDirectory() ? "dir" : found.isFile() ? "file" : "other";
  },
  read: (path: string): Promise<string> => readFile(path, "utf8"),
};

async function isFolder(path: string): Promise<boolean> {
  try {
    return (await nodeFs.stat(path)) === "dir";
  } catch {
    return false;
  }
}

// PowerShell's and cmd's location shortcuts, which the parse does not follow: cd, chdir or pushd joined to . / ~ a
// backslash or (cmd) a comma -- `cd..`, `chdir..` -- and a drive word (`D:`), which moves with or without arguments
// (checked with 5.1 and cmd). Never a bash command, so read in every shell (the parse reads `cmd /c` as bash).
function movesUnread(word: string): boolean {
  const joined = word.match(/^(cd|chdir|pushd)(.)/i);
  return DRIVE_WORD.test(word) || (joined !== null && [".", "/", "~", BACKSLASH, ","].includes(joined[2]));
}

// PowerShell binds a cd's words before it moves: a switch, a second path, a redirection or a quoted option name can
// fail the binding, and `;` then runs what follows where the line started (checked with 5.1). Binds: one path, or -Path
// or -LiteralPath and one path, as written (joins' words: quotes kept); a pattern character only after -LiteralPath.
function bindsPlainly(words: string[]): boolean {
  const args = words.slice(1);
  if (!(args.length === 1 || (args.length === 2 && PATH_OPTION.test(args[0])))) return false;
  const path = args[args.length - 1];
  return PLAIN_PATH.test(path) && ((args.length === 2 && LITERAL_OPTION.test(args[0])) || !WILDCARD.test(path));
}

// A cd at `at` followed by more stays in effect for it: joined by && (PowerShell also `;`, as 5.1 has no &&), not in a
// pipe (bash runs each side in a subshell), no || earlier in its list (that can skip it), its list not backgrounded.
function holds(joined: Joined[], at: number, shell: Shell): boolean {
  const after = joined[at].after;
  if (!(after === "&&" || (shell === "powershell" && after === ";"))) return false;
  if (at > 0 && joined[at - 1].after === "|") return false;
  for (let index = at - 1; index >= 0 && LIST_JOINERS.has(joined[index].after); index -= 1) {
    if (joined[index].after === "||") return false;
  }
  let end = at;
  while (LIST_JOINERS.has(joined[end].after)) end += 1;
  return joined[end].after !== "&";
}

function firstLine(error: unknown): string {
  const text = error instanceof Error ? error.message : String(error);
  return text.split(LINE_BREAK)[0].trim().slice(0, 200);
}

// A word as the woken check compares it: Windows folds case and slashes (guard shell.ts cmdName for command names).
function fold(word: string): string {
  return process.platform === "win32" ? word.split(BACKSLASH).join("/").toLowerCase() : word;
}

// The shell's own cd: the bare word, whole (bash's builtins are case-sensitive, PowerShell's names are not). A word
// with a path or `.exe` is a program, which runs where the turn stands: never exempt from the woken folder check.
function isCd(word: string, shell: Shell): boolean {
  return CD_COMMANDS[shell].has(shell === "bash" ? word : word.toLowerCase());
}

function crashedText(crashed: string): string {
  let text = crashed;
  let errorSaid = false;
  for (const [from, to] of CRASH_SWAPS) {
    if (!text.includes(from)) continue;
    text = text.replace(from, () => to);
    errorSaid ||= to.includes("{error}");
  }
  return errorSaid ? text : `${text} The error: {error}.`;
}

// `tree`'s answer: empty = unbound; one JSON line {tree, scratch} (absolute) = bound; anything else = no answer.
function parsePlace(stdout: string): Place | "unbound" | undefined {
  if (stdout === "") return "unbound";
  try {
    const parsed: unknown = JSON.parse(stdout);
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) return undefined;
    const { tree, scratch } = parsed as Record<string, unknown>;
    if (typeof tree !== "string" || !isAbsolute(tree) || typeof scratch !== "string" || !isAbsolute(scratch)) {
      return undefined;
    }
    return { tree, scratch };
  } catch {
    return undefined;
  }
}

export default async function (pi: ExtensionAPI): Promise<void> {
  delete process.env[SELECTION_ENV];
  process.env[MARK_ENV] = randomBytes(MARK_BYTES).toString("hex"); // each load: a reload's session_start records it
  await setPiEnv(); // SINTER_PI_PID and SINTER_PI_VERSION: Pi awaits the factory; before any hook call
  const config = readConfig(); // read once at load, as sinter-guard.ts
  let binding: "unknown" | "bound" | "unbound" = "unknown";
  let ended = false; // after `end`: no more event calls (a late idle would void the successor mark)
  let lastCallAt = Number.NEGATIVE_INFINITY;
  let hasUI = false;
  let watcher: FSWatcher | undefined;
  let watched: string | undefined;
  let recovering = false; // a missed briefing leaves existing wakes for a normal start, join or settle
  let fault: string | undefined; // the last ask's hook could not run at all: why, with the fix (A-I2)
  let lastRow: { sessionId: string; rowId: string; wakePath: string } | undefined; // last parsed reply's row (j403 I6)
  // Command check state (D2, D4): its own binding, never made unknown by forget(); undefined = never known (unchecked)
  let commandBinding: "bound" | "unbound" | undefined;
  let place: Place | undefined; // the bound tree and scratch folder, from `tree`; cleared by any unbound answer
  let located = false; // `tree` asked in this run, and since the last wake or board join/leave
  let rejoined = false; // a board join or leave was judged: once it ran, the place is asked again
  let woken = false; // this run was started or joined by a Sinter wake
  let wakeQueued = false; // a wake sent as nextTurn waits for the next run: a settle before it keeps `woken`
  let steered = false; // a heartbeat's lines steered into this run (once a run: final review I1)
  let running = false; // a run is in progress (before_agent_start to agent_settled): a join's line steers it
  let guard: Promise<Guard | string> | undefined; // the copies, kept once loaded; a string = why this try failed
  const opened = new Set<string>(); // tools whose crash breaker is open and was told
  void loadGuard(); // at load, so the copies come from the install index.ts came from; a failure is tried at each use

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
    if (reply !== undefined) {
      binding = reply.bound ? "bound" : "unbound";
      commandBound(reply.bound);
      lastRow = { sessionId: session.id, rowId: reply.rowId, wakePath: reply.wakePath };
    }
    return reply;
  }

  function forget(): void {
    if (binding === "unbound") binding = "unknown";
  }

  // j469 F2: `heartbeat` keeps the board's busy flag as it is (the join may come mid-run); its one line (wind-down,
  // once a run) steers a running run, as turn_end does, else waits for the next turn
  function joined(ctx: unknown, takeWaitingWake: boolean): void {
    if (!takeWaitingWake) {
      close(); // retire queued callbacks even if the heartbeat fails or returns the same path
      recovering = true;
    }
    try {
      remember(ctx);
      located = false; // the join may have moved the place
      const reply = ask("heartbeat", ctx);
      arm(reply);
      if (reply !== undefined && reply.lines.length > 0) {
        if (running) steered = true;
        const content = reply.lines.join("\n");
        pi.sendMessage({ customType: CUSTOM_TYPE, content, display: true }, { deliverAs: running ? "steer" : "nextTurn" });
      }
      // After a missed briefing, leave any waiting wake alone. Recovery must not start a turn.
      if (takeWaitingWake) takeWaiting(reply);
    } catch {
      // the next reply arms it
    }
  }

  // Only a fresh shell call observes the next job's model (the transcript is past work). A handle to our own receipt:
  // a failed unlink leaves no old shell authorised; never truncate by name (another instance may have replaced it).
  let observed: { id: string; model: string; fd: number; at: number; revision: string } | undefined;
  let generation = 0;

  function receipt(path: string, row: string, selected: string, token: string): number | undefined {
    const file = lstatSync(path, { bigint: true });
    if (!file.isFile() || file.nlink !== 1n || file.size > 16_384n) return undefined;
    const fd = openSync(path, "r+");
    let keep = false;
    try {
      const opened = fstatSync(fd, { bigint: true });
      if (!opened.isFile() || opened.nlink !== 1n || opened.size !== file.size ||
          opened.dev !== file.dev || opened.ino !== file.ino) return undefined;
      const entry = JSON.parse(readFileSync(fd, "utf8"));
      if (entry.row !== row || entry.model !== selected || typeof entry.generation !== "string" ||
          !/^[0-9a-f]{32}$/.test(entry.generation)) return undefined;
      const digest = createHash("sha256").update(token + ":" + selected + ":" + entry.generation).digest("hex");
      if (entry.revision !== digest) return undefined;
      keep = true;
      return fd;
    } finally {
      if (!keep) closeSync(fd);
    }
  }

  function discard(): void {
    delete process.env[SELECTION_ENV];
    const previous = observed;
    observed = undefined;
    if (!previous) return;
    try {
      ftruncateSync(previous.fd, 0);
    } catch {
      // A file system can refuse shrinking but still accept an in-place write. Invalidate the JSON header.
      try { writeSync(previous.fd, "!", 0, "utf8"); } catch { /* unavailable disk, receipt expires independently */ }
    } finally {
      try { closeSync(previous.fd); } catch { /* no further use */ }
    }
  }

  function invalidate(): void {
    generation++; // a lifecycle or model change, never a cache refresh within one generation
    discard();
  }

  function observe(ctx: unknown, before: number): void {
    if (before !== generation) return; // a late shell check must not clear a newer selection
    try {
      const session = sessionOf(ctx);
      const model = (ctx as { model?: { provider?: unknown; id?: unknown } } | undefined)?.model;
      const provider = model?.provider, id = model?.id;
      if (ended || !config || !session || commandBinding !== "bound" ||
          !lastRow || session.id !== lastRow.sessionId || typeof provider !== "string" || typeof id !== "string" ||
          !/^[a-z0-9][a-z0-9._-]*$/.test(provider) || id.length === 0 || provider.length + id.length >= 80) {
        return discard();
      }
      const selected = provider + "/" + id;
      const now = Date.now();
      if (observed && observed.id === session.id && observed.model === selected && now >= observed.at &&
          now - observed.at < SELECTION_REUSE_MS && process.env[SELECTION_ENV] === observed.revision) return;
      discard();
      const result = callHook(config, "selection", session, selected);
      const revision = result.stdout?.trim();
      if (result.error || result.status !== 0 || !revision || !/^[0-9a-f]{32}$/.test(revision)) return;
      const path = join(dirname(lastRow.wakePath), lastRow.rowId + ".selection");
      const fd = receipt(path, lastRow.rowId, selected, revision);
      if (fd === undefined) return;
      observed = { id: session.id, model: selected, fd, at: now, revision };
      process.env[SELECTION_ENV] = revision;
    } catch {
      discard(); // missing evidence holds only new jobs, never inbox, accounting, status or completion
    }
  }

  pi.on("model_select", invalidate);
  registerBoard(pi, config, { ask, forget, joined, customType: CUSTOM_TYPE, lastRow: () => lastRow });

  function commandBound(bound: boolean): void {
    commandBinding = bound ? "bound" : "unbound";
    if (!bound) place = undefined;
  }

  // `tree` (D4): the bound tree and scratch folder for this run; a failure keeps the last state (D2)
  function locate(ctx: unknown): void {
    located = true; // asked once: a failing hook is not spawned again for each command
    const session = sessionOf(ctx);
    if (ended || config === undefined || session === undefined) return;
    const run = callHook(config, "tree", session, "");
    if (run.error || run.status !== 0 || typeof run.stdout !== "string") return;
    const answer = parsePlace(run.stdout);
    if (answer === "unbound") commandBound(false);
    else if (answer !== undefined) {
      commandBound(true);
      place = answer;
    }
  }

  function say(content: string): void {
    try {
      pi.sendMessage({ customType: CUSTOM_TYPE, content, display: true }, { deliverAs: "steer" });
    } catch {
      // a notice only
    }
  }

  // Only a load that worked is kept; a failed one (an install replacing guard/ under this Pi) is tried again at the
  // next use. Node keeps a module that failed to link for the process: then only a restart mends it.
  async function loadGuard(): Promise<Guard | string> {
    const loading = (guard ??= (async () => {
      try {
        const check = await import("./guard/command.ts");
        const crash = await import("./guard/crash.ts");
        const { joins } = await import("./joins.ts");
        const crashed = crashedText(crash.CRASHED);
        return { check, streaks: crash.crashStreaks(), count: crash.CRASHES_BEFORE_OPEN, crashed, joins };
      } catch (error) {
        return firstLine(error);
      }
    })());
    const loaded = await loading;
    if (typeof loaded === "string" && guard === loading) guard = undefined;
    return loaded;
  }

  // The board's own verbs (`<prefix> pi session <verb>`, the wake text's command): sessions.py checks them itself.
  // The verb word, or undefined for any other command.
  function boardVerb(check: CommandCheck, argv: string[], shell: Shell): string | undefined {
    const prefix = check.parse(config?.prefix ?? BARE_PREFIX, shell, { cwd: null }).commands[0]?.argv ?? [];
    const words = [...prefix, "pi", "session"].map(fold);
    const ours = argv.length > words.length && words.every((word, index) => fold(argv[index]) === word);
    return ours ? argv[words.length] : undefined;
  }

  // A board join or leave can bind this session to another tree: the place is dropped and asked again (at once for a
  // person's `!`, after the tool ran for a model's call; a failed answer then never keeps the old tree). Any command
  // holding the words `pi session join` or `leave` counts, whatever runs them (another interpreter or path).
  function rejoins(check: CommandCheck, command: string, shell: Shell): boolean {
    const moving = (argv: string[], at: number) =>
      fold(argv[at]) === "pi" && fold(argv[at + 1] ?? "") === "session" && MOVING_VERBS.has(fold(argv[at + 2] ?? ""));
    const parsed = check.parse(command, shell, { cwd: null });
    return parsed.commands.some(({ argv }) => argv.some((_, at) => moving(argv, at)));
  }

  // The folders a git command uses, as git reads its global options: each -C in turn (git changes folder at once),
  // then every --git-dir and --work-tree against the last -C folder (git keeps them and resolves them after every -C:
  // checked with real git); each one given is checked, though the last wins. gitDirs alone reads the words (no copy of
  // its option list): options read whole when gitDirs still finds `status` appended as the subcommand; the walk stops
  // at the subcommand, whose own -C is no folder. null = git's folder cannot be told: an option gitDirs does not read
  // comes before a -C/--git-dir/--work-tree word, or the subcommand's slot holds an expansion.
  function gitFolders(check: CommandCheck, parsed: Parsed, command: Command): string[] | null {
    const argv = command.argv;
    const folders = (options: string[]) => {
      const words = [argv[0] ?? "", ...options, "status"];
      return check.gitDirs({ ...parsed, commands: [{ ...command, argv: words }], fallbackDir: UNTOLD_FOLDER });
    };
    if (folders([]).length === 0) return []; // gitDirs reads it as no git command
    const moves: string[] = []; // the -C options, in order
    const kept: string[][] = []; // each --git-dir and --work-tree option
    let index = 1;
    while (index < argv.length && argv[index].startsWith("-")) {
      const reads = (size: number) => index + size <= argv.length && folders(argv.slice(1, index + size)).length > 0;
      const width = [1, 2].find(reads);
      if (width === undefined) {
        if (argv.slice(index).some((word) => FOLDER_OPTION.test(word))) return null;
        break;
      }
      const option = argv.slice(index, index + width);
      if (option[0] === "-C") moves.push(...option);
      else if (FOLDER_OPTION.test(option[0])) kept.push(option);
      index += width;
    }
    if (EXPANSION_START.test(argv[index] ?? "")) return null; // the subcommand's slot may expand to options
    const found: string[] = [];
    for (let end = 2; end <= moves.length; end += 2) found.push(...folders(moves.slice(0, end)));
    for (const option of kept) found.push(...folders([...moves, ...option]));
    return found;
  }

  // D4: on a woken turn every command's folder and git folder lies in the tree or scratch folder (cd itself exempt:
  // `cd <tree> && make` is the way in; what follows is judged where the cd leads, so that cd must surely take effect).
  // A parse that could not list every command (nesting past its depth, an unclosed quote) cannot tell the folders:
  // refused, as is any folder the parse cannot tell while woken.
  async function outside(guard: Guard, command: string, shell: Shell, cwd: string | null): Promise<string | null> {
    const check = guard.check;
    if (place === undefined) return TREE_UNTOLD;
    const roots = [place.tree, place.scratch].map((root) => check.absolute(root)).filter((root) => root !== null);
    const within = (dir: string | null) =>
      dir !== null && roots.some((root) => fold(dir) === fold(root) || fold(dir).startsWith(`${fold(root)}/`));
    const home = check.absolute(homedir()) ?? undefined;
    const parsed = check.parse(command, shell, { cwd: cwd === null ? null : check.absolute(cwd), home });
    const refused = WOKEN_OUTSIDE.replace("{tree}", () => place?.tree ?? "");
    if (parsed.uncertain) return refused;
    for (const each of parsed.commands) {
      if (isCd(each.argv[0] ?? "", shell) || boardVerb(check, each.argv, shell) !== undefined) continue;
      if (!within(each.dir)) return refused;
      const git = gitFolders(check, parsed, each);
      if (git === null) return GIT_UNTOLD.replace("{tree}", () => place?.tree ?? "");
      if (!git.every(within)) return refused;
    }
    return (await cdUnsure(guard, parsed, command, shell)) ? CD_UNSURE : null;
  }

  // Pi's shell starts in the main tree on every call: a cd that fails, is skipped or does not last leaves what follows
  // running there, judged for the tree. Unsure: a location shortcut in any listed command, a nested shell's too
  // (movesUnread); a cd in a line whose joiners cannot be read or whose cds do not pair with the parse's; a cd followed
  // by more in the line (a command that is only a redirection counts: the parse lists none) that does not hold
  // (holds()), whose PowerShell words may not bind (bindsPlainly), or whose folder is not known to exist.
  async function cdUnsure(guard: Guard, parsed: Parsed, command: string, shell: Shell): Promise<boolean> {
    const commands = parsed.commands;
    if (commands.some(({ argv }) => movesUnread(argv[0] ?? ""))) return true;
    const cds = commands.flatMap(({ argv }, index) => (isCd(argv[0] ?? "", shell) ? [index] : []));
    if (cds.length === 0) return false;
    const joined = guard.joins(command, shell);
    const read = joined?.flatMap((each, index) => (isCd(each.words[0], shell) ? [index] : [])) ?? [];
    if (joined === null || read.length !== cds.length) return true; // the line's cds and the parse's do not pair
    for (const [order, at] of read.entries()) {
      const index = cds[order];
      const word = commands[index].argv[0];
      const first = joined[at].words[0];
      if (shell === "bash" ? first !== word : first.toLowerCase() !== word.toLowerCase()) return true;
      if (at === joined.length - 1) continue; // nothing follows it in the line
      if (!holds(joined, at, shell) || (shell === "powershell" && !bindsPlainly(joined[at].words))) return true;
      const into = commands[index + 1]?.dir; // where the parse says the cd leads; no command listed after it: untold
      if (into === undefined || into === null || !(await isFolder(into))) return true;
    }
    return false;
  }

  // A rule's refusal (the guard's text) with the fixed line before it, and the Pi ask line after it where it names `ask`.
  function ruled(text: string): string {
    const ask = text.includes(ASK_RUN_ADVICE) ? LINE_BREAK + PI_ASK_LINE.replace("{prefix}", () => config?.prefix ?? BARE_PREFIX) : "";
    return RULES_LINE + LINE_BREAK + text + ask;
  }

  // One shell command's refusal, or null to run it. A throw in the check refuses it, by crash.ts's counts; on a woken
  // turn always (counted still): the breaker keeps a person able to mend the guard, and nobody watches that turn.
  async function judged(tool: string, shell: Shell, command: string, cwd: string | null, woke: boolean) {
    const loaded = await loadGuard();
    if (typeof loaded === "string") return CHECK_UNLOADED.replace("{error}", () => loaded);
    const streak = loaded.streaks(tool);
    try {
      const deny = await loaded.check.judgeCommand(nodeFs, cwd, homedir(), command, shell, () => undefined);
      const refusal = deny !== null ? ruled(deny) : woke ? await outside(loaded, command, shell, cwd) : null;
      if (refusal === null && rejoins(loaded.check, command, shell)) {
        rejoined = true;
        located = false;
        place = undefined;
      }
      streak.judged();
      opened.delete(tool);
      return refusal;
    } catch (error) {
      if (streak.failed(command) !== null || woke) return loaded.crashed.replace("{error}", () => firstLine(error));
      if (!opened.has(tool)) {
        opened.add(tool);
        say(CHECK_OPENED.replace("{count}", String(loaded.count)).replace("{tool}", tool));
      }
      return null;
    }
  }

  // Holds the judged text: a later extension's rewrite cannot change what runs (handlers share the input object).
  function hold(input: Record<string, unknown>, command: string): boolean {
    try {
      Object.defineProperty(input, "command", { value: command, writable: false, configurable: false, enumerable: true });
      return input.command === command;
    } catch {
      return false;
    }
  }

  async function checkShell(tool: string, shell: Shell, input: unknown, ctx: unknown): Promise<Block | undefined> {
    if (commandBinding !== "bound") return undefined;
    if (woken && !located) locate(ctx); // a wake that joined a running run, or a join since: `tree` once more
    if (commandBinding !== "bound") return undefined; // `tree` said unbound
    const fields = typeof input === "object" && input !== null ? (input as Record<string, unknown>) : undefined;
    const command = fields?.command;
    if (fields === undefined || typeof command !== "string") return { block: true, reason: NO_COMMAND };
    if (!hold(fields, command)) return { block: true, reason: COMMAND_HELD };
    const refusal = await judged(tool, shell, command, cwdOf(ctx), woken);
    return refusal === null ? undefined : { block: true, reason: refusal };
  }

  async function checkWalk(tool: string, input: unknown, ctx: unknown): Promise<Block | undefined> {
    if (commandBinding !== "bound") return undefined;
    const loaded = await loadGuard();
    if (typeof loaded === "string") return undefined; // a search the check cannot judge runs (command.ts judgeWalk)
    const fields = (typeof input === "object" && input !== null ? input : {}) as Record<string, unknown>;
    const path = typeof fields.path === "string" ? fields.path : undefined;
    const pattern = tool === "find" && typeof fields.pattern === "string" ? fields.pattern : undefined; // Grep: none
    try {
      const deny = loaded.check.judgeWalk(cwdOf(ctx), homedir(), tool, path, pattern);
      return deny === null ? undefined : { block: true, reason: ruled(deny) };
    } catch {
      return undefined; // as judgeWalk: never refused for the check's own failure
    }
  }

  // G11 for write and edit (command.ts judgeWrite): no write into a board's request folder or to Pi's budget file
  // (its folder from Pi's env); then G9's file form (command.ts judgeFileText): no text writing the sessions database
  // outside Sinter source. In any session, bound or not, in the mod's order. Each fails open, as in the mod: the fence
  // after them still runs.
  async function checkWrite(input: unknown, ctx: unknown): Promise<Block | undefined> {
    const loaded = await loadGuard();
    if (typeof loaded === "string") return undefined;
    const fields = typeof input === "object" && input !== null ? (input as Record<string, unknown>) : {};
    const path = fields.path;
    if (typeof path !== "string") return undefined; // the fence refuses a call without a path
    try {
      const deny = loaded.check.judgeWrite(cwdOf(ctx), homedir(), path, process.env[loaded.check.PI_STATE_ENV]);
      if (deny !== null) return { block: true, reason: ruled(deny) };
    } catch {
      // G11 failed open: G9 still runs
    }
    try {
      const deny = await loaded.check.judgeFileText(nodeFs.exists, cwdOf(ctx), homedir(), path, writtenTexts(fields));
      return deny === null ? undefined : { block: true, reason: ruled(deny) };
    } catch {
      return undefined;
    }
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

  function knownEmpty(reply: Reply): boolean {
    if (reply.pending) return false;
    try {
      lstatSync(reply.wakePath);
      return false;
    } catch (error) {
      return (error as { code?: unknown } | null)?.code === "ENOENT";
    }
  }

  function takeWaiting(reply: Reply | undefined): void {
    if (!reply?.bound) return;
    const taken = take(reply.wakePath);
    if (recovering && (taken || knownEmpty(reply))) recovering = false;
    if (taken && reply.pending) wake();
  }

  function wake(): void {
    const prefix = config?.prefix ?? BARE_PREFIX;
    const content = WAKE_TEXT.replace("{prefix}", () => prefix); // a function: `$` in the prefix stays literal
    woken = true; // D4: both modes; a wake that joins a running run counts
    located = false; // the run may have started unbound, or another role's: its first woken command asks `tree`
    if (!hasUI) wakeQueued = true; // nextTurn: it waits for the next run
    pi.sendMessage(
      { customType: CUSTOM_TYPE, content, display: true },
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
      let emptyAtArm = false;
      const made = watch(dirname(wakePath), (_type, changed) => {
        try {
          if (watcher !== made || ended) return;
          if (changed !== null && changed !== undefined && !sameName(String(changed), name)) return;
          // In recovery only a named event after a verified empty baseline can be fresh.
          if (recovering && (!emptyAtArm || changed === null || changed === undefined)) return;
          if (take(wakePath)) {
            recovering = false;
            wake();
          }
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
      if (recovering) emptyAtArm = knownEmpty(reply); // once after registration, never poll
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
      commandBound(false);
      return undefined;
    }
    if (/[\r\n]/.test(resolved) || !isAbsolute(resolved)) return unavailable("unparsable answer");
    commandBound(true);
    tool.path = resolved; // input is mutable and not re-validated (Pi docs, tool_call)
    return undefined;
  }

  pi.on("session_start", (_event, ctx) => {
    invalidate();
    woken = false; // D4: a new session starts unwoken
    wakeQueued = false;
    try {
      remember(ctx);
      const reply = ask("start", ctx);
      const why = fault;
      if (reply === undefined && why !== undefined) {
        const content = NOTICE.replace("{why}", () => why); // told before the first blocked write (A-I2)
        pi.sendMessage({ customType: CUSTOM_TYPE, content, display: true }, { deliverAs: "nextTurn" });
      }
      if (reply !== undefined && reply.lines.length > 0) {
        const content = reply.lines.join("\n");
        pi.sendMessage({ customType: CUSTOM_TYPE, content, display: true }, { deliverAs: "nextTurn" });
      }
      arm(reply);
      // a wake left while no session watched [I1]: consumed; a turn only when work still waits (A-M3, Q3)
      takeWaiting(reply);
    } catch {
      // nothing injected
    }
  });

  pi.on("before_agent_start", (event, ctx) => {
    invalidate();
    try {
      // D4: a run a Sinter wake started is woken, set before any hook call so a failing hook cannot skip it
      const started = event as { messageType?: unknown; message?: { customType?: unknown } } | undefined;
      if (started?.messageType === "custom" && started.message?.customType === CUSTOM_TYPE) woken = true;
      running = true;
      wakeQueued = false; // a queued wake rides this run
      located = false;
      steered = false;
      remember(ctx);
      const reply = ask("turn", ctx);
      arm(reply);
      if (reply?.bound) locate(ctx); // D2: the binding and place once per run, only when `turn` says bound
      if (reply === undefined || reply.lines.length === 0) return undefined;
      return { message: { customType: CUSTOM_TYPE, content: reply.lines.join("\n"), display: true } };
    } catch {
      return undefined;
    }
  });

  pi.on("turn_end", (_event, ctx) => {
    try {
      remember(ctx);
      if (Date.now() - lastCallAt <= HEARTBEAT_MS) return;
      const reply = ask("heartbeat", ctx);
      arm(reply);
      if (steered || reply === undefined || reply.lines.length === 0) return; // the wind-down line, once a run
      steered = true;
      const content = reply.lines.join("\n");
      pi.sendMessage({ customType: CUSTOM_TYPE, content, display: true }, { deliverAs: "steer" });
    } catch {
      // nothing
    }
  });

  pi.on("agent_settled", (event, ctx) => {
    invalidate();
    running = false;
    if (!wakeQueued) woken = false; // D4: the run is over; a wake queued for the next run keeps it
    try {
      remember(ctx);
      const reply = ask("idle", ctx);
      arm(reply);
      // the user aborted: no turn started behind their back; the wake waits for the next settle (T8-M1)
      if ((event as { aborted?: unknown } | undefined)?.aborted === true) return;
      // a wake whose watch event was missed: consumed here, a turn only when the reply says work waits [R2-m6]
      takeWaiting(reply);
    } catch {
      // nothing
    }
  });

  pi.on("session_shutdown", (event, ctx) => {
    invalidate();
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

  // Nested calls (a codemode script's, `parentToolCallId`) come through here alike.
  pi.on("tool_call", async (event, ctx) => {
    remember(ctx);
    const call = event as { toolName?: unknown; input?: unknown } | undefined;
    const name = call?.toolName;
    if (typeof name !== "string") return undefined;
    if (FENCED_TOOLS.has(name)) {
      const capped = await checkWrite(call?.input, ctx); // G11, bound or not
      if (capped !== undefined) return capped;
      if (binding === "unbound") return undefined;
      try {
        return fence(call?.input, ctx);
      } catch (error) {
        return unavailable(error instanceof Error ? error.message : "error");
      }
    }
    if (!FILE_ONLY_TOOLS.has(name)) forget();
    const shell = SHELL_TOOLS.get(name);
    if (shell !== undefined) {
      const before = generation;
      const blocked = await checkShell(name, shell, call?.input, ctx);
      if (!blocked) observe(ctx, before);
      return blocked;
    }
    if (WALK_TOOLS.has(name)) return checkWalk(name, call?.input, ctx);
    return undefined;
  });

  pi.on("tool_result", (event) => {
    const { toolName: name, content } = (event ?? {}) as { toolName?: unknown; content?: unknown };
    if (typeof name === "string" && FILE_ONLY_TOOLS.has(name)) return undefined;
    forget();
    if (SHELL_TOOLS.has(name as string) && JSON.stringify(content ?? "").includes(SELECTION_REFUSED)) discard(); // R-M2
    if (rejoined) {
      rejoined = false; // the join or leave ran: whatever a sibling's check asked before it is stale
      located = false;
      place = undefined;
    }
    return undefined;
  });

  // A person's `!` (D2): the same rules as bash, refused by a `result`; a person typed it, so never the woken folder
  // check, and the model's flag left as it is (a `!` starts no run).
  pi.on("user_bash", async (event) => {
    forget(); // the user may run join from `!`
    if (commandBinding !== "bound") return undefined;
    const typed = event as { command?: unknown; cwd?: unknown } | undefined;
    const command = typed?.command;
    const refusal =
      typeof command !== "string"
        ? NO_COMMAND
        : await judged("user_bash", "bash", command, typeof typed?.cwd === "string" ? typed.cwd : null, false);
    return refusal === null ? undefined : { result: { output: refusal, exitCode: 1, cancelled: false, truncated: false } };
  });

  // D4: a person typed (the terminal, or Zed through pi-acp as rpc): the run is theirs, no longer woken.
  pi.on("input", (event) => {
    const source = (event as { source?: unknown } | undefined)?.source;
    if (source === "interactive" || source === "rpc") woken = false;
    return undefined;
  });
}
