// j105: the `sessions` tool (user 2026-10-15): a session runs sessions.py with no shell, so no quoting breaks a
// line, a handover's text goes in the same call, and a subagent's write is refused here, not only by the skill's
// rule. Pure; steps.ts registers it (registerSessionsTool), register.ts runs
// the script.

export const SESSIONS_TOOL = 'mcp__coordinator__sessions'

// Tools whose `command` runs in a shell (the guard's SHELL_TOOLS): a check about commands that run counts all three (M8).
export const isShellTool = (tool: string) => tool === 'Bash' || tool === 'PowerShell' || tool === 'Monitor'

export const SESSIONS_TOOL_SPEC = {
  name: 'sessions',
  description:
    'Runs the /sessions script (sessions.py) with no shell: the same commands and output as `sessions.py ARGS`. ' +
    'Use it instead of Bash for sessions.py. Forms:' +
    // sessions_forms.py CARD, line for line (test_forms.py)
    '\nstatus --doing "<line>" --next j<id>' +
    '\ngo --entry j<id>' +
    '\njob j<id> done' +
    '\njob new "<title>"' +
    '\njobs --all' +
    '\nbacklog' +
    '\nbacklog show j<id>' +
    '\nbacklog add --from <session> --job "<line>" --work --text "<message>"' +
    '\nbacklog done j<id>' +
    '\nqueue <session> --job "<line>" --work --text "<message>"' +
    '\ngrant <session> --count 1 --tasks "j<id>"' +
    '\nplan add <session> --count 1 --tasks "j<id>"' +
    '\nask --why "<question>" --detail "<options>"' +
    '\nask --run "<command>"' +
    '\nask --done a<id>' +
    '\ndecided "<what>" --where <file> --job j<id>' +
    '\nnote n<id>' +
    '\nland --branch <branch> --commit <sha>',
  inputSchema: {
    type: 'object',
    properties: {
      args: { type: 'array', items: { type: 'string' }, description: 'The words after sessions.py, one per item.' },
      text: { type: 'string', description: "`backlog add` or `queue`: the message, in place of --text or --text-file." },
    },
    required: ['args'],
  },
  isDeferred: false,
} as const

const MAX_ARGS = 40
const MAX_ARG = 4_000
// What a subagent may run: reads only (SKILL.md: a subagent carries the session's identity and writes its file).
const SUBAGENT_READS = ['all', 'board', 'jobs', 'here', 'state', 'check', 'grants']
// Read bare, a write with words after (`park` alone lists; `park --off`, `park S --reason`: writes, j55).
const BARE_READS = ['backlog', 'job', 'park']
// Run by hooks and mods alone, never by a session.
const NOT_FOR_SESSIONS = ['asked', 'usage']
const TAKES_TEXT = (args: string[]) => (args[0] === 'backlog' && args[1] === 'add') || args[0] === 'queue'

export type SessionsCall = { args: string[]; stdin?: string } | { refuse: string }

export const sessionsCall = (e: { args?: unknown; text?: unknown; agentId?: string }): SessionsCall => {
  const { args, text } = e
  if (!Array.isArray(args) || args.length > MAX_ARGS || !args.every(a => typeof a === 'string' && a.length <= MAX_ARG && !a.includes('\0')))
    return { refuse: `args must be a list of at most ${MAX_ARGS} strings, the words after sessions.py.` }
  const words = args as string[]
  const command = words[0]
  if (command !== undefined && NOT_FOR_SESSIONS.includes(command))
    return { refuse: `sessions.py ${command} is run by the coordinator mod and the hooks, never by a session.` }
  // j68: the mod rolls an autonomous day each tick; `day`'s other steps stay the coordinator's.
  if (command === 'day' && words[1] === 'roll')
    return { refuse: 'sessions.py day roll is run by the coordinator mod and the hooks, never by a session.' }
  if (e.agentId !== undefined) {
    const read = command === undefined || SUBAGENT_READS.includes(command) || (BARE_READS.includes(command) && words.length === 1)
    if (!read) return { refuse: `sessions.py ${command} from a subagent is refused: it carries the session's identity. Run it in the main conversation.` }
  }
  if (text === undefined) return { args: words }
  if (typeof text !== 'string') return { refuse: 'text must be a string.' }
  if (!TAKES_TEXT(words)) return { refuse: 'text goes with `backlog add` or `queue` only.' }
  // Any spelling of the flags (`--text=x`, an argparse prefix): the script would read two messages.
  // Known edge (j55 T4-M3): any word is checked, so a `--job` value starting `--text` is refused too.
  const flag = words.find(w => w.startsWith('--text'))
  if (flag !== undefined)
    return { refuse: `Give the message as text or as ${flag.startsWith('--text-') ? '--text-file' : '--text'}, not both.` }
  return { args: [...words, '--text-file', '-'], stdin: text }
}

// What the model reads: the script's output, its errors, and the exit code when not 0 (3 from go: stop).
export const sessionsText = (ran: { exitCode: number | null; stdout: string; stderr: string }) =>
  [ran.stdout.trimEnd(), ran.stderr.trimEnd(), ran.exitCode === 0 ? '' : `(exit ${ran.exitCode})`].filter(Boolean).join('\n') || '(no output)'
