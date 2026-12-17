// The woken-turn folder check (command-guard spec D4), split from index.ts (size, RR-M2): on a turn the board started,
// each command's folder and git folders lie in the session's tree or scratch folder, and a cd it relies on surely
// takes effect. index.ts passes in what it holds: the bound place, its board-verb reader and a folder test.
import { homedir } from "node:os";

type Shell = "bash" | "powershell";
type CommandCheck = typeof import("./guard/command.ts");
type Joins = typeof import("./joins.ts").joins;
type Joined = import("./joins.ts").Joined;
type Command = import("./guard/command.ts").Command;
type Parsed = import("./guard/command.ts").Parsed;
type Place = { tree: string; scratch: string };
type Reader = { check: CommandCheck; joins: Joins }; // index.ts's loaded guard
export type Woken = {
  place: () => Place | undefined; // the bound tree and scratch folder; undefined: untold
  boardVerb: (check: CommandCheck, argv: string[], shell: Shell) => string | undefined; // the board's own verbs
  isFolder: (path: string) => Promise<boolean>;
};

// guard folders.ts CD (a test pins parity): a cd only moves the folder the next commands run in, which the woken check
// reads; exempt only as a bare word (a program named cd with a path runs where the turn stands)
const CD_COMMANDS: Record<Shell, Set<string>> = {
  bash: new Set(["cd", "pushd", "popd"]),
  powershell: new Set(["cd", "chdir", "sl", "set-location", "pushd", "push-location", "popd", "pop-location"]),
};
const BACKSLASH = String.fromCharCode(92); // built, never typed
const UNTOLD_FOLDER = String.fromCharCode(0); // gitDirs' fallback: a -C/--git-dir/--work-tree the parse cannot read
const FOLDER_OPTION = /^(-C|--git-dir|--work-tree)(=|$)/; // git's global options that name a folder
const DRIVE_WORD = /^[A-Za-z]:$/; // PowerShell: moves the location to that drive; the parse does not follow it
const PATH_OPTION = /^-(path|literalpath)$/i; // a PowerShell cd's options that name its one path
const LITERAL_OPTION = /^-literalpath$/i;
// one path as written: no expansion, list or option
const PLAIN_PATH = /^(?!-)('[^']*'|"[^"$`]*"|[^'"$`@(){},;&|<>]+)$/;
const WILDCARD = /[[*?]/; // PowerShell -Path (and a bare path) reads these as a pattern
const LIST_JOINERS = new Set(["&&", "||", "|"]); // what joins commands into one list (`;` and `&` end it)
// a word the shell may expand into other words: `$X`, `$(...)`, backticks, braces, a PowerShell splat `@X`
const EXPANSION_START = /^[$`{@]/;
const WOKEN_OUTSIDE =
  "A turn the board started runs commands only in this session's worktree {tree}: cd there first, or leave it for the person.";
const TREE_UNTOLD =
  "A turn the board started runs commands only in this session's worktree, and Sinter could not tell which folder that is: leave it for the person.";
const CD_UNSURE =
  "A turn the board started cannot be sure this cd takes effect, so what follows could run in the main tree: cd into an existing folder by its full path and join the next command with && (PowerShell: ; or &&), with no pipe, & or || around the cd. PowerShell: give the cd one path, or -Path or -LiteralPath and one path, nothing more ([ * ? only after -LiteralPath); no cd.. or other cd shortcut, no drive word (D:). Write the cd in a plain `cd <tree> && ...` line: no heredoc, $'...', ( ), { }, if or for in it; put long text in a file (git commit -F <file>).";
const GIT_UNTOLD =
  "A turn the board started runs git only in this session's worktree {tree}, and Sinter could not tell this git command's folder: an option it does not read comes before -C, --git-dir or --work-tree, or an expansion ($, a backtick, braces, a PowerShell @ splat) stands where git reads its options. Put git's -C first, or run git from the tree without that option or expansion.";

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

// A word as the woken check compares it: Windows folds case and slashes (guard shell.ts cmdName for command names).
export function fold(word: string): string {
  return process.platform === "win32" ? word.split(BACKSLASH).join("/").toLowerCase() : word;
}

// The shell's own cd: the bare word, whole (bash's builtins are case-sensitive, PowerShell's names are not). A word
// with a path or `.exe` is a program, which runs where the turn stands: never exempt from the woken folder check.
function isCd(word: string, shell: Shell): boolean {
  return CD_COMMANDS[shell].has(shell === "bash" ? word : word.toLowerCase());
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
// refused, as is any folder the parse cannot tell while woken. The check's refusal, or null.
export function wokenOutside(woken: Woken) {
  return async function outside(guard: Reader, command: string, shell: Shell, cwd: string | null): Promise<string | null> {
    // j591 net: Bash read both ways (guard/shell.ts parse bash52), the reading before first. RR-C1: a bash52 reading
    // that throws is dropped (the one before stands)
    for (const bash52 of shell === "bash" ? [false, true] : [false]) {
      const reading = outsideReading(guard, command, shell, cwd, bash52);
      const refused = bash52 ? await reading.catch(() => null) : await reading;
      if (refused !== null) return refused;
    }
    return null;
  };

  async function outsideReading(
    guard: Reader,
    command: string,
    shell: Shell,
    cwd: string | null,
    bash52: boolean,
  ): Promise<string | null> {
    const check = guard.check;
    const place = woken.place();
    if (place === undefined) return TREE_UNTOLD;
    const roots = [place.tree, place.scratch].map((root) => check.absolute(root)).filter((root) => root !== null);
    const within = (dir: string | null) =>
      dir !== null && roots.some((root) => fold(dir) === fold(root) || fold(dir).startsWith(`${fold(root)}/`));
    const home = check.absolute(homedir()) ?? undefined;
    const parsed = check.parse(command, shell, { cwd: cwd === null ? null : check.absolute(cwd), home }, bash52);
    const refused = WOKEN_OUTSIDE.replace("{tree}", () => place.tree);
    if (parsed.uncertain) return refused;
    for (const each of parsed.commands) {
      if (isCd(each.argv[0] ?? "", shell) || woken.boardVerb(check, each.argv, shell) !== undefined) continue;
      if (!within(each.dir)) return refused;
      const git = gitFolders(check, parsed, each);
      if (git === null) return GIT_UNTOLD.replace("{tree}", () => place.tree);
      if (!git.every(within)) return refused;
    }
    return (await cdUnsure(guard, parsed, command, shell)) ? CD_UNSURE : null;
  }

  // Pi's shell starts in the main tree on every call: a cd that fails, is skipped or does not last leaves what follows
  // running there, judged for the tree. Unsure: a location shortcut in any listed command, a nested shell's too
  // (movesUnread); a cd in a line whose joiners cannot be read or whose cds do not pair with the parse's; a cd followed
  // by more in the line (a command that is only a redirection counts: the parse lists none) that does not hold
  // (holds()), whose PowerShell words may not bind (bindsPlainly), or whose folder is not known to exist.
  async function cdUnsure(guard: Reader, parsed: Parsed, command: string, shell: Shell): Promise<boolean> {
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
      if (into === undefined || into === null || !(await woken.isFolder(into))) return true;
    }
    return false;
  }
}
