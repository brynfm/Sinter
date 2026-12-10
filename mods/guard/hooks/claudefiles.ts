// G10 (j411): a shell command naming Claude's login file (`.credentials.json` in a Claude config folder, any depth),
// its history (a file starting `history` directly in one) or the account file (`.claude.json` in the home or a config
// folder). Machines deny the Read tool the first two (machines/*.json permissions.deny); a shell command (`cat`,
// `Get-Content`, `python -c open(...)`, `< file`) still read them. Naming the file is enough, whatever the program: a
// program list misses one. Acts in every project. Pure. harness/antigravity/guard.py ports it: same matching, same text.
// Config folder: any folder named `.claude*` (CLAUDE_CONFIG_DIR may move it: `.claude-work`) or the variable itself
// (`$CLAUDE_CONFIG_DIR`, `${...}`, `$env:`, `%...%`). Home: `~`, `$HOME`, `$USERPROFILE`, `$env:`, `%USERPROFILE%`,
// `%HOMEPATH%`, `<x>/Users/<name>`, `<x>/home/<name>`, `/root`, the session's own home. Either slash, any case.
// A glob counts when it starts spelling the name (`.cred*`, `hist*`; from `.claude.` on for the account file, so
// `~/.claude*` still lists the folders); `*.json` names nothing. A longer, different name is not the file
// (`.credentials.json.example`; `history-notes.md` outside a config folder).
// Read twice: the raw text in pieces (continuations joined, quotes and backticks deleted, cut at blanks and `;|&<>(),`),
// so a redirect target, a `python -c` program or a heredoc body counts; and each command's words past its program,
// resolved against the folder it runs in (`cd ~/.claude && cat history.jsonl`). `.` and `..` segments folded first.
// Accepted false positive (as G6's R38): a commit message or search pattern holding such a path is refused: reword it.
// Blind to a name built at run time (a variable, `Path.home() / '.claude'`, a script file) and to a config folder not
// named `.claude*` typed as its plain path.

import { resolvePath, type Parsed } from './shell.ts'

export type ClaudeFile = 'login' | 'history' | 'account'

const WHAT: Record<ClaudeFile, string> = {
  login: "Claude's login file, which holds the account's sign-in token. The Read tool is denied this file on every Sinter machine and this guard refuses the shell the same way; nothing in Sinter needs it.",
  history: "Claude's conversation history. The Read tool is denied this file on every Sinter machine and this guard refuses the shell the same way; nothing in Sinter needs it.",
  account: "Claude's account file, which holds the account and MCP server settings, keys among them. This guard keeps it out of reach like the login file; nothing in Sinter needs it.",
}

export const claudeFileRefusal = (shown: string, kind: ClaudeFile): string =>
  `guard G10: \`${shown}\` names ${WHAT[kind]}`

const CONTINUATION = /(?:\\|`)\r?\n/g
const PIECE_STOPS = /[\s;|&<>(),]+/
const SEP = String.raw`[/\\]+`
const SEGMENT = String.raw`[^/\\]+`
const END = String.raw`(?![^/\\])` // the name ends its segment
const LAST = String.raw`(?![^/\\]*[/\\])` // no folder follows: a file
const CONFIG = String.raw`(?:(?<![\w.\-])\.claude[\w.\-]*|\$\{?(?:env:)?CLAUDE_CONFIG_DIR\}?|%CLAUDE_CONFIG_DIR%)`
const HOME = [
  String.raw`(?<![\w.\-~])~[\w.\-]*`,
  String.raw`\$\{?(?:env:)?(?:HOME|USERPROFILE)\}?`,
  '%(?:USERPROFILE|HOMEPATH)%',
  String.raw`[/\\](?:users|home)${SEP}${SEGMENT}`,
  String.raw`[/\\]root`,
].join('|')
const DOT = /(?:^|(?<=[/\\]))\.(?:[/\\]+|$)/g
const PARENT = /(?:^|(?<=[/\\]))(?!\.\.(?:[/\\]|$))[^/\\]+[/\\]+\.\.(?:[/\\]+|$)/

const escape = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
// `name`'s prefixes from `shortest` characters on, each before a wildcard: a glob that starts spelling the name.
const spelled = (name: string, shortest: number): string => {
  const prefixes: string[] = []
  for (let length = name.length; length >= shortest; length--) prefixes.push(escape(name.slice(0, length)))
  return String.raw`(?:${prefixes.join('|')})[*?\[]`
}

const CREDENTIALS = String.raw`(?:\.credentials\.json${END}|${spelled('.credentials.json', 2)}${LAST})`
const LOGIN = new RegExp(String.raw`${CONFIG}(?:${SEP}${SEGMENT})*?${SEP}${CREDENTIALS}`, 'i')
const ACCOUNT = String.raw`(?:\.claude\.json${END}|${spelled('.claude.json', 8)}${LAST})`
const HISTORY = new RegExp(String.raw`${CONFIG}${SEP}(?:history|${spelled('history', 1)})${LAST}`, 'i')
const accounts = new Map<string, RegExp>() // by home: a long command tests many pieces
const accountFile = (home = ''): RegExp => {
  const known = accounts.get(home)
  if (known) return known
  const parts = home.split(/[/\\]+/).filter(part => part !== '')
  const own = parts.length > 0 ? String.raw`|(?<![^/\\:])${parts.map(escape).join(SEP)}` : ''
  const made = new RegExp(String.raw`(?:${HOME}|${CONFIG}${own})${SEP}${ACCOUNT}`, 'i')
  accounts.set(home, made)
  return made
}

const folded = (path: string): string => {
  let text = path.replace(DOT, '')
  for (let next = text.replace(PARENT, ''); next !== text; next = text.replace(PARENT, '')) text = next
  return text
}

// Which Claude file `path` names, if any; `home`: the session's home folder (its account file).
export const claudeFile = (path: string, home?: string): ClaudeFile | null => {
  const text = folded(path)
  if (LOGIN.test(text)) return 'login'
  if (HISTORY.test(text)) return 'history'
  return accountFile(home).test(text) ? 'account' : null
}

export const claudeFiles = (raw: string, parsed: Parsed): string | null => {
  const visible = raw.replace(CONTINUATION, '').replace(/['"`]/g, '')
  for (const piece of visible.split(PIECE_STOPS)) {
    const kind = piece === '' ? null : claudeFile(piece, parsed.home)
    if (kind) return claudeFileRefusal(piece, kind)
  }
  for (const cmd of parsed.commands) {
    for (const word of cmd.argv.slice(1)) {
      const full = resolvePath(cmd.dir, word, parsed.home)
      const kind = full === null ? null : claudeFile(full, parsed.home)
      if (kind) return claudeFileRefusal(word, kind)
    }
  }
  return null
}
