// G12's one exemption (privatepaths.ts): `sessions.py privacy ...`, run as the program (a path, never a bare name:
// PATH decides that one) or as python's script (python's options, `-W`/`-X` values skipped; `-c`, `-m` run something
// else); its first word `privacy`. Review F4: only the installed `<config>/skills/sessions/sessions.py`; any other
// file named sessions.py could print the marked file it is given. FR-M5: a Sinter repo's
// `skills/sessions/skill/sessions.py` is not exempt: any tree can end so, and Options gives no session git top.
// The script resolved in the command's folder; a drive path, or every path when `fold` (macOS), in any case. Fails
// closed: no folder, a variable, a UNC path, or a `~` word whose literal reading (quoted; PowerShell hands it on as
// written) is not trusted too; such a line's refusal names the installed path (privacyHint, FR-M4).

import { cmdName, resolvePath, type Command } from './shell.ts'

export type Trusted = { home?: string; posix: boolean; fold: boolean; config?: string | null }

const PYTHON = /^((python|pypy)[\d.]*w?|py)$/
const SESSIONS = 'sessions.py'
const INSTALLED = '/skills/sessions/sessions.py'
const DRIVE = /^[A-Za-z]:/
const SEPARATOR = /[\\/]/
const TRAILING_SLASHES = /\/+$/

// argv's index of the script python runs; -1: not python, or code from `-c`/`-m`/a long option.
const scriptAt = (argv: string[]): number => {
  const name = cmdName(argv[0] ?? '')
  if (!PYTHON.test(name)) return -1
  let at = 1
  if (name === 'py') while (at < argv.length && (/^-\d/.test(argv[at]) || argv[at].startsWith('-V:'))) at++
  for (; at < argv.length && argv[at].startsWith('-') && argv[at] !== '-'; at++) {
    const flag = argv[at]
    if (flag === '--') return at + 1
    if (flag.startsWith('--')) return -1
    for (let letter = 1; letter < flag.length; letter++) {
      if (flag[letter] === 'c' || flag[letter] === 'm') return -1
      if (flag[letter] === 'W' || flag[letter] === 'X') {
        if (letter === flag.length - 1) at++
        break
      }
    }
  }
  return at
}

// Whether `word`, resolved in `dir`, is the installed sessions.py; no config folder: never.
const trustedScript = (word: string, dir: string | null, where: Trusted): boolean => {
  const readings = word.startsWith('~') ? [word, `./${word}`] : [word]
  return readings.every(reading => {
    const path = resolvePath(dir, reading, where.home, where.posix)
    if (path === null) return false
    const form = (text: string) => (where.fold || DRIVE.test(path) ? text.toLowerCase() : text)
    const config = where.config ? `${where.config.replace(TRAILING_SLASHES, '')}${INSTALLED}` : null
    return config !== null && form(path) === form(config)
  })
}

// argv's index of the sessions.py a `sessions.py privacy ...` line runs; -1: no such line.
const privacyScriptAt = (argv: string[]): number => {
  const program = cmdName(argv[0] ?? '') === SESSIONS
  if (program && !SEPARATOR.test(argv[0])) return -1
  const at = program ? 0 : scriptAt(argv)
  return at < 0 || cmdName(argv[at] ?? '') !== SESSIONS || argv[at + 1] !== 'privacy' ? -1 : at
}

export const privacyVerb = (cmd: Command, where: Trusted): boolean => {
  const at = privacyScriptAt(cmd.argv)
  return at >= 0 && trustedScript(cmd.argv[at], cmd.dir, where)
}

// FR-M4: added to a refusal of a `sessions.py privacy` line whose script is spelled with `~` or a variable (never
// exempt); '' for any other line.
const HOME_SPELLING = /^~|\$/
export const privacyHint = (cmd: Command, where: Trusted): string => {
  const at = privacyScriptAt(cmd.argv)
  if (at < 0 || !HOME_SPELLING.test(cmd.argv[at])) return ''
  const installed = where.config ? `${where.config.replace(TRAILING_SLASHES, '')}${INSTALLED}` : `<config>${INSTALLED}`
  return ` A \`sessions.py privacy\` line is exempt only with sessions.py named by its literal installed path: \`${installed}\`.`
}
