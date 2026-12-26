// What a Pi file tool opens, judged by the guard's never-read rules (guard/toolfiles.ts toolPath: Claude's files and the
// other tools' logins and chat records) and, for a search, by G5 (command.ts judgeWalk), split from index.ts (size).
import { readlinkSync, realpathSync } from "node:fs";
import { basename, dirname, isAbsolute, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

type ToolPath = typeof import("./guard/toolfiles.ts").toolPath;
type JudgeWalk = typeof import("./guard/command.ts").judgeWalk;

const WINDOWS = process.platform === "win32";
const UNICODE_SPACES = /[\u00A0\u2000-\u200A\u202F\u205F\u3000]/g;
const FILE_URL = /^file:\/\//;
const SHELL_DRIVE = /^\/(?:mnt\/|cygdrive\/)?([a-z])(?:\/(.*))?$/i;
const DRIVE_SHARE = /^\\\\[^\\]+\\([a-z])\$(?:\\|$)/i; // `\\localhost\C$\x`: realpath keeps it, G5 knows drives only

// Pi's normalizePath and resolvePath (dist/utils/paths.js), step for step: a path read another way is judged as a file
// Pi does not open. guard_pi.py refuses these raw forms instead.
function normal(path: string, home: string): string {
  const drive = WINDOWS && !path.includes("\\") ? SHELL_DRIVE.exec(path) : null;
  if (drive) return `${drive[1]}:\\${drive[2] ?? ""}`;
  if (path === "~") return home;
  if (path.startsWith("~/") || (WINDOWS && path.startsWith("~\\"))) return join(home, path.slice(2));
  return FILE_URL.test(path) ? fileURLToPath(path) : path;
}

// The names a typed path may open, as written first. Pi before 1.11 dropped a leading `@` and made Unicode spaces
// plain, a file URL's before decoding it; from 1.11 a path that names nothing as written is tried in these spellings
// (dist/core/tools/path-utils.js). All are judged for either Pi and every tool, whether or not they name a file. Not
// covered: Pi 1.10's read also varies the session folder's own name.
function spellings(raw: string): string[] {
  const all: string[] = [];
  const plain = raw.replace(UNICODE_SPACES, " ");
  for (const typed of [raw, raw.replace(/^@/, ""), plain, plain.replace(/^@/, "")]) {
    let path = typed;
    try {
      if (FILE_URL.test(typed)) path = fileURLToPath(typed);
    } catch {
      // as typed: Pi opens nothing then either
    }
    for (const spaced of [path, path.replace(UNICODE_SPACES, " ")]) {
      const decomposed = spaced.normalize("NFD");
      all.push(spaced, spaced.replace(/ (AM|PM)\./gi, "\u202F$1."), decomposed);
      all.push(spaced.replace(/'/g, "\u2019"), decomposed.replace(/'/g, "\u2019"));
    }
  }
  return [...new Set(all)];
}

function placed(path: string, cwd: string, home: string): string {
  try {
    const named = normal(path, home);
    return isAbsolute(named) ? resolve(named) : resolve(normal(cwd, home), named); // resolve(cwd, `/x`): cwd's drive, not Pi's
  } catch {
    return path; // Pi opens nothing then either
  }
}

const SEARCHES = new Map([["grep", "glob"], ["find", "pattern"]]); // by tool: its argument that names files
const MAKERS = new Set(["write", "edit"]);

// The arguments a call is judged by: held against a later rewrite (index.ts).
export const judgedFields = (tool: string): string[] => ["path", ...(SEARCHES.has(tool) ? [SEARCHES.get(tool)!] : [])];

export const fieldsOf = (input: unknown): Record<string, unknown> =>
  (typeof input === "object" && input !== null ? input : {}) as Record<string, unknown>;

const given = (path: unknown): path is string => typeof path === "string" && path !== "";

const LINKS_MOST = 40; // a ring of links with no target ends

// Where a link leads whose target does not exist, or null: no link.
function dangling(path: string): string | null {
  try {
    return resolve(realpathSync.native(dirname(path)), readlinkSync(path));
  } catch {
    return null;
  }
}

// Where links, short names and drive shares lead, or null: no such file. made: a file still to be made lies in its
// nearest folder that exists; written through a link with no target yet, it is made there.
function landed(path: string, made = false): string | null {
  const below: string[] = [];
  for (let at = path, links = 0; ; ) {
    try {
      return join(realpathSync.native(at).replace(DRIVE_SHARE, "$1:\\"), ...below);
    } catch {
      if (!made) return null;
      const target = links++ < LINKS_MOST ? dangling(at) : null;
      if (target !== null) {
        at = target;
        continue;
      }
      if (dirname(at) === at) return null;
      below.unshift(basename(at));
      at = dirname(at);
    }
  }
}

// The paths a call may open beside the home, each then with both by where they land when that differs.
function openings(tool: string, path: unknown, cwd: string | null, home: string): { path: string; home: string }[] {
  const realHome = landed(home) ?? home;
  const all: { path: string; home: string }[] = [];
  for (const spelled of spellings(given(path) ? path : ".")) {
    const typed = placed(spelled, cwd ?? ".", home);
    all.push({ path: typed, home });
    const real = landed(typed, MAKERS.has(tool));
    if (real !== null && (real !== typed || realHome !== home)) all.push({ path: real, home: realHome });
  }
  return all;
}

// The refusal of one file tool's call, or null.
export function fileToolRefusal(toolPath: ToolPath, tool: string, input: unknown, cwd: string | null, home: string): string | null {
  const fields = fieldsOf(input);
  const named = SEARCHES.get(tool);
  const names = named === undefined ? undefined : fields[named];
  const glob = typeof names === "string" ? names : named === undefined ? undefined : "";
  for (const opened of openings(tool, fields.path, cwd, home)) {
    const said = toolPath(opened.path, opened.home, glob);
    if (said !== null) return said;
  }
  return null;
}

// G5 for find and grep, or null. toolPath leaves a search of the whole home to this rule, and Pi's grep reads hidden
// files: a home this rule does not recognise (`@~`, a file URL, a link) opens every login below it. So it gets the path
// Pi opens, never the typed one, and no pattern: an absolute one of find's filters, the walk starts at the path.
export function walkRefusal(judgeWalk: JudgeWalk, tool: string, input: unknown, cwd: string | null, home: string): string | null {
  for (const opened of openings(tool, fieldsOf(input).path, cwd, home)) {
    const said = judgeWalk(cwd, opened.home, tool, opened.path);
    if (said !== null) return said;
  }
  return null;
}
