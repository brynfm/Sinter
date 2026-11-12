// Screen-share mode (design D4): while on, hides personal and secret text in what Claude Code draws; the model reads
// everything as before. One switch per machine (WSL and Windows: one each): a flag file every session polls. Privacy
// rule: a row the user believes hidden never draws unhidden, so an unknown or unreadable flag counts as on and nothing
// turns it off unasked.

import type { EngineInterface, Register } from 'claude-code'
import { redact } from './redact.ts'
import { groupLine, hiddenQuestions, redactQuestions, resultText, toolLine } from './rows.ts'

const POLL_MS = 2_000
const GIT_TIMEOUT_MS = 5_000
const STATUS = 'screen share on'

// This load's state: a reload starts it over, and the first hook after it reads the flag again before drawing.
const live = {
  flag: undefined as boolean | undefined,
  loading: null as Promise<boolean> | null,
  lastText: undefined as string | null | undefined, // the file as last applied; null: missing
  started: false,
  timer: null as { cancel: () => void } | null,
  beat: null as number | null, // clock time of the last tick, or of the first main turn after an arm
  commandsStarted: 0, // switch commands: unequal counts = one is running
  commandsFinished: 0, // changed since a read began = that read may predate the command's write

  words: [] as string[],
  gitWords: null as Promise<string[]> | null,
  user: null as Promise<string | undefined> | null,
}

const slashes = (path: string) => path.replace(/\\/g, '/')

// Where Claude Code keeps `.claude`: USERPROFILE on Windows (OS names it), HOME elsewhere. A USERPROFILE passed into
// Linux or WSL is not this host's home: as a Windows path it is relative here, and the flag would land per project.
const homeFolder = async ($: EngineInterface): Promise<string | undefined> => {
  const windows = (await $.env.get('OS')) === 'Windows_NT'
  const home = windows ? (await $.env.get('USERPROFILE')) || (await $.env.get('HOME')) : await $.env.get('HOME')
  return home || undefined
}

// A folder named from the root (`/x`, `C:/x`, `\\server`); anything else resolves per working folder.
const absolute = (path: string) => /^(\/|[A-Za-z]:\/)/.test(slashes(path))

// `<config dir>/cide/screen-share.json`: CLAUDE_CONFIG_DIR, else the home folder's `.claude`. A relative folder gives
// no location (fails closed): its flag would land per project, unseen by the other sessions.
const flagPath = async ($: EngineInterface): Promise<string | null> => {
  const config = await $.env.get('CLAUDE_CONFIG_DIR')
  const home = await homeFolder($)
  const dir = config || (home ? `${home}/.claude` : '')
  return dir && absolute(dir) ? `${slashes(dir).replace(/\/$/, '')}/cide/screen-share.json` : null
}

// The file's text; null when missing; undefined when it cannot be read, or no folder says where it is (fails closed).
const readText = async ($: EngineInterface): Promise<string | null | undefined> => {
  const path = await flagPath($)
  if (!path) return undefined
  try {
    return await $.fs.read(path) as string
  } catch {
    return (await $.fs.exists(path).catch(() => true)) ? undefined : null
  }
}

const parse = (text: string): boolean | undefined => {
  try {
    const on = (JSON.parse(text) as { on?: unknown })?.on
    return typeof on === 'boolean' ? on : undefined
  } catch {
    return undefined
  }
}

const apply = ($: EngineInterface, on: boolean) => {
  live.flag = on
  $.ui.status(on ? STATUS : undefined)
  $.ui.invalidate('ui.render')
}

// At load: missing = off (the default); unreadable, unlocated or broken = on (fails closed).
const isOn = ($: EngineInterface): Promise<boolean> => {
  if (live.flag !== undefined) return Promise.resolve(live.flag)
  live.loading ??= (async () => {
    const text = await readText($).catch(() => undefined)
    const on = text === null ? false : (text === undefined ? undefined : parse(text)) ?? true
    live.lastText = text
    if (live.flag === undefined) {
      live.flag = on
      if (on) $.ui.status(STATUS)
    }
    return live.flag
  })()
  return live.loading
}

// What a bare command flips: the machine's switch as the file says now, not this load's copy, which a stopped poll can
// leave old (bare on answered "on" twice, 2026-10-30). No valid file: what this load knows.
const switchNow = async ($: EngineInterface): Promise<boolean> => {
  const text = await readText($).catch(() => undefined)
  return (typeof text === 'string' ? parse(text) : undefined) ?? isOn($)
}

// Applies another session's change: a new, valid text only. Missing or broken never turns it off. A read that began
// before a command finished writing is dropped, unrecorded: it may hold the old text, and rows would draw unhidden
// until the next tick. The next tick reads again, so an outside edit still applies.
const tick = async ($: EngineInterface) => {
  try {
    live.beat = await $.clock.now()
    const finishedBefore = live.commandsFinished
    const text = await readText($)
    if (text === null || text === undefined || text === live.lastText) return
    const on = parse(text)
    if (on === undefined) return
    const flag = await isOn($)
    if (live.commandsStarted !== live.commandsFinished || live.commandsFinished !== finishedBefore) return
    live.lastText = text
    if (on !== flag) apply($, on)
  } catch {
    arm($)
  }
}

// M11: armed at each load's first hook and again after a failure.
const arm = ($: EngineInterface) => {
  live.beat = null
  try {
    live.timer?.cancel()
    live.timer = $.clock.every(POLL_MS, () => void tick($))
  } catch {
    live.timer = null
  }
}

// A refused period ends `every` silently (M11): a main turn re-arms it when no tick ran for STALE_MS. Never on a
// turn alone (final M12: turns under 2 s apart re-arming each time would starve it).
const STALE_MS = 3 * POLL_MS
const checkPoll = async ($: EngineInterface) => {
  const now = await $.clock.now()
  if (live.timer === null || (live.beat !== null && now - live.beat > STALE_MS)) arm($)
  else live.beat ??= now
}

// git user.name and user.email (M10), effective and global (D-F12: a repo-local identity hides the person's): CLI
// only, 5 s each, all at once; any failure = none. The loader refuses `$.process` read as a value
// (`typeof $.process?.run`), so a host without it is caught as a failed call.
const gitWords = async ($: EngineInterface): Promise<string[]> => {
  const queries = ['user.name', 'user.email'].flatMap(key => [[key], ['--global', key]])
  const values = await Promise.all(queries.map(async query => {
    try {
      const ran = await $.process.run(['git', 'config', ...query], { timeoutMs: GIT_TIMEOUT_MS })
      return ran.exitCode === 0 ? ran.stdout.trim() : ''
    } catch {
      return ''
    }
  }))
  return [...new Set(values.filter(Boolean))]
}

// The home folder's last segment (I5): redact() hides it as a word anywhere (`ls -l`, a spaced profile). Only under
// `Users` or `home` (final M8: `HOME=/root` would hide `root cause`).
const homeUser = async ($: EngineInterface): Promise<string | undefined> => {
  const home = await homeFolder($)
  const segments = home ? slashes(home).split('/').filter(Boolean) : []
  return segments.length >= 2 && /^(?:users|home)$/i.test(segments[segments.length - 2]) ? segments.at(-1) : undefined
}

const start = ($: EngineInterface) => {
  if (live.started) return
  live.started = true
  arm($)
  live.gitWords = gitWords($).catch(() => [])
  live.user = homeUser($).catch(() => undefined)
  // Registered once this hook's dispatch resolves (`after`): the hook the render or turn waits on never waits on it.
  $.clock.after(0, () => {
    $.command.register({ name: 'screen-share', argumentHint: '[on|off]', immediate: true,
      description: 'Screen-share mode: hide personal and secret text in what every session on this computer draws' })
      .catch(() => {})
  })
}

type Hide = (text: string) => string

// The first render while on waits on git (5 s at most, M10); a render budget shorter than that draws `[hidden]` until
// git answers: fails closed, first render of a load only (final M13).
const redactor = async (): Promise<Hide> => {
  const words = [...live.words, ...(await (live.gitWords ?? Promise.resolve([])))]
  const user = await (live.user ?? Promise.resolve(undefined))
  return (text: string) => redact(text, words, user)
}

// Every render hook's first step (M12: one place for start, isOn and the redactor): the redactor while on, null
// when off. The loader takes only function literals as hooks, so this is a call, not a wrapper.
const hider = async ($: EngineInterface): Promise<Hide | null> => {
  start($)
  return (await isOn($)) ? redactor() : null
}

// A hook that failed while on draws `[hidden]` (C2); known off, the engine's row.
const hidden = ($: EngineInterface, e: { surface: string }, next: (e: never) => unknown) => {
  if (live.flag === false) return next(e as never)
  const { Text } = $.ui.resolve(e as never) as { Text: (props: object, ...children: string[]) => never }
  return <Text>[hidden]</Text>
}

export const register: Register = (on, options) => {
  live.words = String(options.screenShareWords ?? '').split(',')

  on('session.start', ($, e, next) => {
    start($)
    void isOn($)
    return next(e)
  })

  on('turn.start', ($, e, next) => {
    start($)
    if (e.agentId === undefined) void checkPoll($).catch(() => arm($))
    return next(e)
  }).catch(($, e, next) => next(e))

  on('command.run', { command: 'screen-share' }, async ($, e) => {
    start($)
    const arg = e.args.trim().toLowerCase()
    if (!['', 'on', 'off'].includes(arg)) return { text: 'Usage: /screen-share [on|off]' }
    live.commandsStarted += 1
    try {
      const value = arg === '' ? !(await switchNow($)) : arg === 'on'
      apply($, value)
      const text = `${JSON.stringify({ on: value })}\n`
      const path = await flagPath($)
      try {
        if (!path) throw new Error('no home folder')
        await $.fs.write(path, text)
        live.lastText = text
      } catch (error) {
        return { text: `Screen share ${value ? 'on' : 'off'} in this session only; other sessions not told (${
          String(error).slice(0, 120)}).` }
      }
      return { text: value ? 'Screen share on: personal and secret text is hidden in what every session here draws. '
        + '`!` commands and their output, and slash-command arguments, still show. '
        + '/screen-share off ends it.' : 'Screen share off.' }
    } finally {
      live.commandsFinished += 1
    }
  })

  for (const component of ['UserMessage', 'AssistantMessage', 'CommandOutput', 'InfoNotice'] as const) {
    on('ui.render', { component }, async ($, e, next) => {
      const hide = await hider($)
      return hide ? next({ ...e, props: { ...e.props, text: hide(e.props.text) } } as never) : next(e)
    }).catch(($, e, next) => hidden($, e, next as never) as never)
  }

  // M2: the desktop's word names the step's file (`Creating notes.md`). Final M9: only strings rewritten; any other
  // `message` passes as null (next() refuses one missing), so a spinner with none still draws.
  on('ui.render', { component: 'Spinner' }, async ($, e, next) => {
    const hide = await hider($)
    if (!hide) return next(e)
    const { word, message } = e.props as { word?: unknown; message?: unknown }
    return next({ ...e, props: { ...e.props, ...(typeof word === 'string' ? { word: hide(word) } : {}),
      message: typeof message === 'string' ? hide(message) : null } })
  }).catch(($, e, next) => hidden($, e, next as never) as never)

  on('ui.render', { component: 'AskUserQuestion' }, async ($, e, next) => {
    const hide = await hider($)
    return hide ? next({ ...e, props: { ...e.props, questions: redactQuestions(e.props.questions, hide) } }) : next(e)
  }).catch(($, e, next) => (live.flag === false ? next(e)
    : next({ ...e, props: { ...e.props, questions: hiddenQuestions(e.props.questions) as unknown[] } })))

  // Own trees (C1-C2): the engine never re-draws these from its own props, so nothing unredacted can fall through.
  on('ui.render', { component: 'ToolUse' }, async ($, e, next) => {
    const hide = await hider($)
    if (!hide) return next(e)
    const { Text } = $.ui.resolve(e)
    return <Text>{toolLine(e.props.tool, e.props.input, hide)}</Text>
  }).catch(($, e, next) => hidden($, e, next as never) as never)

  on('ui.render', { component: 'ToolResult' }, async ($, e, next) => {
    const hide = await hider($)
    if (!hide) return next(e)
    const { Text } = $.ui.resolve(e)
    return <Text>{resultText(e.props.tool, e.props.output, hide)}</Text>
  }).catch(($, e, next) => hidden($, e, next as never) as never)

  on('ui.render', { component: 'ToolGroup' }, async ($, e, next) => {
    const hide = await hider($)
    if (!hide) return next(e)
    const { Text } = $.ui.resolve(e)
    return <Text>{groupLine(e.props.calls, hide)}</Text>
  }).catch(($, e, next) => hidden($, e, next as never) as never)
}
