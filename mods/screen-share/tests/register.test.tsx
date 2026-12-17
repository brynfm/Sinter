import type { On, RenderComponent, RenderSurface } from 'claude-code'
import { type Engine, expect, mock, test } from 'claude-code/testing'
import { redactQuestions } from '../hooks/rows.ts'
import { stateDir } from '../hooks/screenshareflag.ts'

// Invented: home folder samq, git user Robin Vale. The flag file sits under the home folder's .claude: USERPROFILE on
// Windows (OS names it), HOME elsewhere.
const PROFILE = 'C:\\Users\\samq'
const HOME = `${PROFILE}\\proj`
const LINUX_HOME = '/home/samq'
const SURFACES = ['terminal', 'desktop', 'vscode'] as const
const slashes = (path: string) => path.replace(/\\/g, '/')
const flagOf = (home: string) => `${slashes(home)}/.claude/sinter/screen-share.json`
const FLAG = flagOf(PROFILE)
const LINUX_FLAG = flagOf(LINUX_HOME)

// The machine the mod runs on: Windows unless its home folder is a POSIX path.
const isPosix = (home: string) => home.startsWith('/')
const machineEnv = (home: string): Record<string, string> =>
  isPosix(home) ? { HOME: home } : { OS: 'Windows_NT', USERPROFILE: home }

// $.fs resolves a path by the host's rules before an fs hook sees it: on Windows `/home/samq/f` arrives as
// `C:\home\samq\f`; on a POSIX host `C:/Users/samq/f` is relative and arrives under the working directory. Undone
// here, so either machine's world runs on either host.
const onDisk = (path: string, posix: boolean) => {
  const slashed = slashes(path)
  return posix ? slashed.replace(/^[A-Za-z]:(?=\/)/, '') : (slashed.match(/[A-Za-z]:\/.*$/)?.[0] ?? slashed)
}

// Holds the next disk call open: `reached` once it is under way, `release` lets it finish.
type Hold = { entered: () => void; until: Promise<unknown> }
const newHold = () => {
  let entered = () => {}
  let release = () => {}
  const reached = new Promise(resolve => { entered = () => resolve(undefined) })
  const until = new Promise(resolve => { release = () => resolve(undefined) })
  return { hold: { entered: () => entered(), until } as Hold, gate: { reached, release: () => release() } }
}

// git config answers by the arguments after `config`; unlisted: empty. Default: one identity, effective and global.
const GIT: Record<string, string> = { 'user.name': 'Robin Vale', 'user.email': 'rv@mail.example',
  '--global user.name': 'Robin Vale', '--global user.email': 'rv@mail.example' }

// The engine beneath the mod: disk (`files`, shared as another process's writes would be), git, clock, status.
// `env` replaces the machine's variables (none set: `{}`).
const world = (on: On, flag?: string, home = PROFILE, env = machineEnv(home), git = GIT) => {
  const posix = isPosix(home)
  const files = new Map<string, string>(flag === undefined ? [] : [[flagOf(home), flag]])
  const statuses: (string | undefined)[] = []
  const specs: Record<string, unknown>[] = []
  const seen: { component: string; props: Record<string, unknown> }[] = []
  const suggested: string[] = []
  let suggestFails = false
  let invalidations = 0
  const clock = mock.clock(on, { now: 1_000 })
  mock.env(on, env)
  let heldRead: Hold | null = null
  let heldWrite: Hold | null = null
  on('fs.read', async ($, e) => {
    const text = files.get(onDisk(e.path, posix)) // the disk answered: a hold delays only the reader's seeing it
    const hold = heldRead
    heldRead = null
    if (hold) {
      hold.entered()
      await hold.until
    }
    return text === undefined ? { deny: 'ENOENT' } : { value: text }
  })
  on('fs.exists', ($, e) => ({ value: files.has(onDisk(e.path, posix)) }))
  on('fs.write', async ($, e) => {
    const hold = heldWrite
    heldWrite = null
    if (hold) {
      hold.entered()
      await hold.until
    }
    files.set(onDisk(e.path, posix), e.text)
    return { value: undefined }
  })
  on('process.run', ($, e) => {
    const out = git[e.argv.slice(2).join(' ')]
    return { value: { exitCode: out === undefined ? 1 : 0, stdout: out === undefined ? '' : `${out}\n`, stderr: '',
      isStdoutTruncated: false, isStderrTruncated: false } }
  })
  on('command.register', ($, e) => {
    specs.push({ ...e })
    return { value: { command: e.name } }
  })
  on('command.run', () => ({ text: 'engine' }))
  on('ui.status', ($, e) => {
    statuses.push(e.text)
    return { value: undefined }
  })
  on('ui.invalidate', () => {
    invalidations += 1
    return { value: undefined }
  })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('turn.start', (_, e) => ({ turnId: e.turnId }))
  on('prompt.suggest', (_, e) => {
    if (suggestFails) throw new Error('refused')
    suggested.push(e.text)
    return { isShown: true }
  })
  // The engine's own drawing: the props it was handed, as text.
  on('ui.render', ($, e) => {
    seen.push({ component: e.component, props: e.props as Record<string, unknown> })
    const { Text } = $.ui.resolve(e)
    return <Text>{`engine ${JSON.stringify(e.props)}`}</Text>
  })
  const holdRead = () => {
    const { hold, gate } = newHold()
    heldRead = hold
    return gate
  }
  const holdWrite = () => {
    const { hold, gate } = newHold()
    heldWrite = hold
    return gate
  }
  return { files, statuses, specs, seen, clock, invalidations: () => invalidations, holdRead, holdWrite, suggested,
    failSuggest: () => { suggestFails = true } }
}

// The first Text the surface drew for one instance of the component.
const drawnText = async ($: Engine, surface: RenderSurface, component: RenderComponent, props: unknown) => {
  const ui = await $.ui.mount({ plugin: 'screen-share', surface, component, props: props as never, requestId: 'r1' })
  const text = (await ui.find({ type: 'Text' }))?.text ?? ''
  await ui.unmount()
  return text
}

const QUESTIONS = [{ question: 'Send it to Robin Vale at rv@mail.example?', header: 'Robin Vale',
  options: [{ label: 'Yes', description: `From ${HOME}` }, { label: 'No', description: 'Keep it' }],
  multiSelect: false }]
const MESSAGES = [
  { component: 'UserMessage', props: { text: `look in ${HOME}`, origin: { kind: 'composer' }, isExpanded: false } },
  { component: 'AssistantMessage', props: { text: 'Robin Vale owns it', isFirstOfReply: true } },
  { component: 'CommandOutput', props: { command: 'status', args: '', text: 'Login: rv@mail.example',
    isErrored: false } },
  { component: 'InfoNotice', props: { text: 'Org of rv@mail.example', command: null } },
] as const
const bash = (stdout: string) => ({ tool_use_id: 'r1', tool: 'Bash', isErrored: false,
  output: { stdout, stderr: '', interrupted: false } })

test('off: every row reaches the engine untouched', async ($, on) => {
  const w = world(on)
  for (const { component, props } of MESSAGES) await drawnText($, 'desktop', component, props)
  expect(w.seen.map(s => s.props)).toEqual(MESSAGES.map(m => m.props))
})

test('on (flag read at load, before any session event): message rows rewritten string for string', async ($, on) => {
  const w = world(on, '{ "on": true }')
  for (const { component, props } of MESSAGES) await drawnText($, 'desktop', component, props)
  const texts = w.seen.map(s => JSON.stringify(s.props))
  expect(texts.join(' ')).not.toMatch(/samq|Robin|rv@mail/)
  expect(w.seen[0].props).toEqual({ ...MESSAGES[0].props, text: 'look in C:\\Users\\[user]\\proj' })
  expect(w.seen[2].props.text).toBe('Login: [email]')
  expect(w.statuses).toContain('screen share on')
})

// One call of each tool shape: input and output each name the home folder.
const TOOLS: Record<string, { input: object; output: object }> = {
  Bash: { input: { command: `ls ${HOME}`, description: 'List' },
    output: { stdout: `${HOME}\\a`, stderr: '', interrupted: false } },
  Read: { input: { file_path: `${HOME}\\a.ts` }, output: { type: 'text', file: { filePath: `${HOME}\\a.ts`,
    content: `// ${HOME}`, numLines: 1, startLine: 1, totalLines: 1 } } },
  Edit: { input: { file_path: `${HOME}\\a.ts`, old_string: 'x', new_string: HOME }, output: { filePath: `${HOME}\\a.ts`,
    oldString: 'x', newString: HOME, originalFile: 'x', structuredPatch: [{ oldStart: 1, oldLines: 1, newStart: 1,
      newLines: 1, lines: ['-x', `+${HOME}`] }], userModified: false, replaceAll: false } },
  Write: { input: { file_path: `${HOME}\\b.ts`, content: HOME }, output: { type: 'create', filePath: `${HOME}\\b.ts`,
    content: HOME, structuredPatch: [], originalFile: null } },
  Grep: { input: { pattern: 'TODO', path: HOME }, output: { mode: 'files_with_matches', numFiles: 1,
    filenames: [`${HOME}\\a.ts`] } },
  Glob: { input: { pattern: '**/*.ts', path: HOME }, output: { durationMs: 1, numFiles: 1, filenames: [`${HOME}\\a.ts`],
    truncated: false } },
  Agent: { input: { description: `Read ${HOME}`, prompt: HOME }, output: { agentId: 'a1', content: [{ type: 'text',
    text: `Done in ${HOME}` }], totalToolUseCount: 1, totalDurationMs: 1, totalTokens: 1 } },
  WebFetch: { input: { url: 'https://x.example/home/samq', prompt: 'x' }, output: { bytes: 1, code: 200,
    codeText: 'OK', result: `see ${HOME}`, durationMs: 1, url: 'https://x.example/home/samq' } },
}

test('on: ToolUse, ToolResult and ToolGroup are own trees holding no home-folder user, on every surface',
  async ($, on) => {
    const w = world(on, '{"on":true}')
    for (const surface of SURFACES) {
      for (const [tool, { input, output }] of Object.entries(TOOLS)) {
        const row = await drawnText($, surface, 'ToolUse', { tool_use_id: 'r1', tool, input, isRunning: false,
          isErrored: false, isInterrupted: false, output })
        const result = await drawnText($, surface, 'ToolResult', { tool_use_id: 'r1', tool, output, isErrored: false })
        expect(`${row}|${result}`, `${surface} ${tool}`).not.toMatch(/samq/)
        expect(row, `${surface} ${tool}`).toStartWith(`${tool}: `)
        expect(result, `${surface} ${tool}`).toContain('[user]')
      }
      const calls = Object.entries(TOOLS).slice(1, 3).concat(Object.entries(TOOLS).slice(1, 2)).map(([tool, c]) => ({
        tool, input: c.input, isRunning: false, isErrored: false, isInterrupted: false, output: c.output }))
      const group = await drawnText($, surface, 'ToolGroup', { calls, isActive: false, isExpanded: false })
      expect(group).toBe('Read 2 · Edit 1')
    }
    expect(w.seen.filter(s => s.component.startsWith('Tool'))).toEqual([])
  })

test('on: a ToolUse line hides keys, emails, names and bearer tokens too, not only the home folder (M13)',
  async ($, on) => {
    world(on, '{"on":true}')
    const command = 'curl -H "Authorization: Bearer abcdefghijklmnopqrstuvwxyz123456" ' +
      '-d "to=rv@mail.example&by=Robin Vale" --password hunter2hunter2 https://x.example'
    const row = await drawnText($, 'terminal', 'ToolUse', { tool_use_id: 'r1', tool: 'Bash', input: { command },
      isRunning: false, isErrored: false, isInterrupted: false })
    expect(row).toBe('Bash: curl -H "Authorization: Bearer [secret]" -d "to=[email]&by=[name]" --password [secret] ' +
      'https://x.example')
  })

test('on: a ToolResult is cut to 20 lines, then says how many more; ctrl+o (expanded) shows no more (M13)',
  async ($, on) => {
    world(on, '{"on":true}')
    const stdout = Array.from({ length: 25 }, (_, i) => `line ${i}`).join('\n')
    for (const isExpanded of [false, true]) {
      const text = await drawnText($, 'terminal', 'ToolResult', { ...bash(stdout), isExpanded })
      expect(text).toContain('line 19')
      expect(text).not.toContain('line 20')
      expect(text).toContain('… 5 more lines')
    }
    const calls = [{ tool: 'Read', input: { file_path: HOME }, isRunning: false, isErrored: false,
      isInterrupted: false }]
    expect(await drawnText($, 'desktop', 'ToolGroup', { calls, isActive: false, isExpanded: true })).toBe('Read 1')
  })

// A refused tree draws the engine's own row, unredacted: a mount that throws counts as that.
const drawnOrRefused = (...args: Parameters<typeof drawnText>) =>
  drawnText(...args).catch((error: unknown) => `refused: ${String(error)}`)

test('on: control characters in a row are dropped, so it draws redacted, never refused (C1)', async ($, on) => {
  const w = world(on, '{"on":true}')
  for (const surface of ['terminal', 'desktop'] as const) {
    const result = await drawnOrRefused($, surface, 'ToolResult',
      bash(`\u001b[31m${HOME}\u001b[0m nul\u0000 bel\u0007`))
    expect(result, surface).toBe('C:\\Users\\[user]\\proj nul bel')
    const row = await drawnOrRefused($, surface, 'ToolUse', { tool_use_id: 'r1', tool: 'Bash',
      input: { command: `echo \u001b[1m${HOME}` }, isRunning: false, isErrored: false, isInterrupted: false })
    expect(row, surface).toBe('Bash: echo C:\\Users\\[user]\\proj')
  }
  await drawnText($, 'desktop', 'UserMessage', { ...MESSAGES[0].props, text: `\u001b[31mlook in ${HOME}\u0007` })
  expect(w.seen.map(s => s.props.text)).toEqual(['look in C:\\Users\\[user]\\proj'])
})

test('on: the home folder user hides as a word too: an ls -l line, a spaced profile (I5)', async ($, on) => {
  world(on, '{"on":true}')
  const listing = await drawnText($, 'terminal', 'ToolResult', bash('-rw-r--r-- 1 samq staff 1234 Oct 30 a.txt'))
  expect(listing).toBe('-rw-r--r-- 1 [user] staff 1234 Oct 30 a.txt')
})

test('on: a spaced profile hides whole in a PowerShell listing header (I5)', async ($, on) => {
  world(on, '{"on":true}', 'C:\\Users\\Sam Ode')
  const header = await drawnText($, 'desktop', 'ToolResult', bash('    Directory: C:\\Users\\Sam Ode\nsam ode'))
  expect(header).toBe('    Directory: C:\\Users\\[user]\n[user]')
})

// The dim suggestion under an empty prompt is the engine's guess from the talk, so it can hold an address from it.
test('on: a suggested prompt with something to hide is not shown; any other is, unchanged', async ($, on) => {
  const w = world(on, '{ "on": true }')
  expect(await $.prompt.suggest({ text: 'write to rv@mail.example' })).toEqual({ isShown: false })
  expect(await $.prompt.suggest({ text: 'run the tests' })).toEqual({ isShown: true })
  expect(w.suggested).toEqual(['run the tests'])
})

test('on: an address split by an invisible character, which the box draws whole, is not shown', async ($, on) => {
  const w = world(on, '{ "on": true }')
  expect(await $.prompt.suggest({ text: 'write to rv@\u200bmail.example' })).toEqual({ isShown: false })
  expect(w.suggested).toEqual([])
})

test('a suggested prompt is not shown when its hook fails or the switch cannot be read', async ($, on) => {
  const w = world(on, '{"on')
  expect(await $.prompt.suggest({ text: 'write to rv@mail.example' })).toEqual({ isShown: false })
  w.files.set(FLAG, '{"on":true}')
  w.failSuggest()
  expect(await $.prompt.suggest({ text: 'run the tests' })).toEqual({ isShown: false })
})

test("another session's switch on: a suggestion already in the box with something to hide is replaced", async ($, on) => {
  const w = world(on)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true } as never)
  await $.prompt.suggest({ text: 'write to rv@mail.example' })
  w.files.set(FLAG, '{"on":true}') // another process
  await w.clock.advance(2_000)
  await w.clock.settle()
  expect(w.suggested).toEqual(['write to rv@mail.example', '/screen-share off'])
})

test("another session's switch on: a harmless suggestion in the box stays", async ($, on) => {
  const w = world(on)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true } as never)
  await $.prompt.suggest({ text: 'run the tests' })
  w.files.set(FLAG, '{"on":true}')
  await w.clock.advance(2_000)
  await w.clock.settle()
  expect(w.suggested).toEqual(['run the tests'])
})

test('off: a suggested prompt is shown as it is', async ($, on) => {
  const w = world(on)
  expect(await $.prompt.suggest({ text: 'write to rv@mail.example' })).toEqual({ isShown: true })
  expect(w.suggested).toEqual(['write to rv@mail.example'])
})

test('on: the spinner word and message are rewritten like the message rows (M2)', async ($, on) => {
  const w = world(on, '{"on":true}')
  const props = { word: 'Creating Robin Vale notes.md', message: null, suffix: '…', mode: 'tool-use' }
  await drawnText($, 'desktop', 'Spinner', props)
  await drawnText($, 'terminal', 'Spinner', { ...props, word: 'Sauteing', message: `Reading ${HOME}` })
  expect(w.seen.map(s => s.props)).toEqual([{ ...props, word: 'Creating [name] notes.md' },
    { ...props, word: 'Sauteing', message: 'Reading C:\\Users\\[user]\\proj' }])
})

test('on: a hook that fails draws [hidden], never the row', async ($, on) => {
  const w = world(on, '{"on":true}')
  const text = await drawnText($, 'desktop', 'ToolGroup', { calls: null, isActive: false, isExpanded: false })
  expect(text).toBe('[hidden]')
  expect(w.seen).toEqual([])
})

test('on: a message row whose hook fails draws [hidden] in its place too (M13)', async ($, on) => {
  const w = world(on, '{"on":true}')
  for (const surface of SURFACES) {
    expect(await drawnText($, surface, 'UserMessage', { ...MESSAGES[0].props, text: null }), surface).toBe('[hidden]')
  }
  expect(w.seen).toEqual([])
})

test('the command: registered immediate; on, off and a flip write the flag and the status line', async ($, on) => {
  const w = world(on)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true } as never)
  await w.clock.settle()
  expect(w.specs).toContainEqual(expect.objectContaining({ name: 'screen-share', argumentHint: '[on|off]',
    immediate: true }))
  const answer = await $.command.run({ command: 'screen-share', args: 'on' } as never)
  expect(String((answer as { text: string }).text)).toContain('`!` commands and their output') // unit 9 F7
  expect(JSON.parse(w.files.get(FLAG)!)).toEqual({ on: true })
  expect(w.statuses.at(-1)).toBe('screen share on')
  await $.command.run({ command: 'screen-share', args: '' } as never)
  expect(JSON.parse(w.files.get(FLAG)!)).toEqual({ on: false })
  expect(w.statuses.at(-1)).toBeUndefined()
  await $.command.run({ command: 'screen-share', args: '' } as never)
  expect(JSON.parse(w.files.get(FLAG)!)).toEqual({ on: true })
  await $.command.run({ command: 'screen-share', args: 'off' } as never)
  expect(JSON.parse(w.files.get(FLAG)!)).toEqual({ on: false })
  expect(w.invalidations()).toBeGreaterThanOrEqual(4)
})

test('a bare /screen-share flips what the file says now, even when this load has not seen the change', async ($, on) => {
  const w = world(on)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true } as never)
  await w.clock.settle()
  w.files.set(FLAG, '{"on":true}\n') // written by another load; this one's poll has not run since
  const answer = await $.command.run({ command: 'screen-share', args: '' } as never)
  expect(JSON.parse(w.files.get(FLAG)!)).toEqual({ on: false })
  expect(String((answer as { text: string }).text)).toContain('Screen share off')
})

test('a bare /screen-share with a broken file keeps to what this load knows', async ($, on) => {
  const w = world(on)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true } as never)
  await w.clock.settle()
  w.files.set(FLAG, 'not json')
  await $.command.run({ command: 'screen-share', args: '' } as never)
  expect(JSON.parse(w.files.get(FLAG)!)).toEqual({ on: true })
})

test("the poll: another session's flip shows within 2 s; a missing or broken file never turns it off",
  async ($, on) => {
    const w = world(on)
    await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true } as never)
    await w.clock.settle()
    w.files.set(FLAG, '{"on":true}') // another process
    await w.clock.advance(2_000)
    expect(w.statuses.at(-1)).toBe('screen share on')
    const before = w.invalidations()
    w.files.set(FLAG, '{"on')
    await w.clock.advance(2_000)
    w.files.delete(FLAG)
    await w.clock.advance(2_000)
    expect(w.statuses.at(-1)).toBe('screen share on')
    expect(await drawnText($, 'terminal', 'UserMessage', MESSAGES[0].props)).not.toMatch(/samq/)
    w.files.set(FLAG, '{"on":false}')
    await w.clock.advance(2_000)
    expect(w.statuses.at(-1)).toBeUndefined()
    expect(w.invalidations()).toBeGreaterThan(before)
  })

const OFF_TEXT = '{"on":false}\n'
const startedOff = async ($: Engine, on: On) => {
  const w = world(on, OFF_TEXT)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true } as never)
  await w.clock.settle()
  return w
}
const commandOn = ($: Engine) => $.command.run({ command: 'screen-share', args: 'on' } as never)
const expectStaysOn = async ($: Engine, w: ReturnType<typeof world>, ticking: Promise<unknown>) => {
  await ticking
  await w.clock.settle()
  expect(JSON.parse(w.files.get(FLAG)!)).toEqual({ on: true })
  expect(w.statuses.at(-1)).toBe('screen share on')
  expect(await drawnText($, 'terminal', 'UserMessage', MESSAGES[0].props)).not.toMatch(/samq/)
}

test("a poll read begun before a command's write never changes the state", async ($, on) => {
  const w = await startedOff($, on)
  const read = w.holdRead()
  const ticking = w.clock.advance(2_000)
  await read.reached // holds the old text
  await commandOn($)
  read.release()
  await expectStaysOn($, w, ticking)
})

test('a poll read begun and landed while a command writes never changes the state', async ($, on) => {
  const w = await startedOff($, on)
  w.files.set(FLAG, '{"on":false}') // new text this load has not polled, so only the guard stops the read
  const write = w.holdWrite()
  const running = commandOn($)
  await write.reached
  await w.clock.advance(2_000)
  await w.clock.settle()
  expect(w.statuses.at(-1)).toBe('screen share on')
  write.release()
  await running
  await expectStaysOn($, w, Promise.resolve())
})

test('a poll read begun while a command writes and landed after it never changes the state', async ($, on) => {
  const w = await startedOff($, on)
  const write = w.holdWrite()
  const running = commandOn($)
  await write.reached
  const read = w.holdRead()
  const ticking = w.clock.advance(2_000)
  await read.reached // the old text: the write has not landed
  write.release()
  await running
  read.release()
  await expectStaysOn($, w, ticking)
})

test('an outside edit still applies on the next tick after a read was discarded, even to the discarded text',
  async ($, on) => {
    const w = await startedOff($, on)
    const read = w.holdRead()
    const ticking = w.clock.advance(2_000)
    await read.reached
    await commandOn($)
    read.release()
    await ticking
    await w.clock.settle()
    w.files.set(FLAG, OFF_TEXT) // another process: the same text the discarded read held
    await w.clock.advance(2_000)
    expect(w.statuses.at(-1)).toBeUndefined()
    w.files.set(FLAG, '{"on":true}')
    await w.clock.advance(2_000)
    expect(w.statuses.at(-1)).toBe('screen share on')
  })

test('a broken flag file at load fails closed: on', async ($, on) => {
  world(on, 'not json')
  expect(await drawnText($, 'desktop', 'UserMessage', MESSAGES[0].props)).not.toMatch(/samq/)
})

// The dialog's tree must hold the engine's node, which the kit's bottom cannot give: the rewrite is tested pure.
test('AskUserQuestion: questions rewritten leaf for leaf, header kept to 12, lengths and types kept', () => {
  const asked = redactQuestions(QUESTIONS, text => text.replace(/Robin Vale/g, '[name]').replace(/samq/g, '[user]')
    .replace(/rv@mail.example/g, '[email]')) as typeof QUESTIONS
  expect(JSON.stringify(asked)).not.toMatch(/samq|Robin|rv@mail/)
  expect(asked[0].options).toHaveLength(2)
  expect(asked[0].header).toBe('[name]')
  expect(asked[0].multiSelect).toBe(false)
  const long = redactQuestions([{ ...QUESTIONS[0], header: 'Bo of Robin' }], text => text.replace('Bo', '[name]')) as
    typeof QUESTIONS
  expect(long[0].header).toBe('[name] of Ro')
})

test('on: a full git name beside a first-name profile hides whole, the surname too (final I-1)', async ($, on) => {
  const w = world(on, '{"on":true}', 'C:\\Users\\Robin')
  await drawnText($, 'desktop', 'UserMessage', { ...MESSAGES[0].props, text: 'ask Robin Vale in C:\\Users\\Robin\\x' })
  expect(w.seen.map(s => s.props.text)).toEqual(['ask [name] in C:\\Users\\[user]\\x'])
})

test('on: a repo-local git identity and the global one both hide (D-F12)', async ($, on) => {
  const w = world(on, '{"on":true}', PROFILE, machineEnv(PROFILE), { 'user.name': 'Proj Bot',
    'user.email': 'bot@proj.example', '--global user.name': 'Jane Roe', '--global user.email': 'jr@home.example' })
  await drawnText($, 'desktop', 'UserMessage', { ...MESSAGES[0].props, text: 'Proj Bot, then Jane Roe' })
  expect(w.seen.map(s => s.props.text)).toEqual(['[name], then [name]'])
})

test('on: the home folder name hides as a word only under Users or home, not /root (final M8)', async ($, on) => {
  const w = world(on, '{"on":true}', 'C:\\root')
  await drawnText($, 'desktop', 'UserMessage', { ...MESSAGES[0].props, text: 'root cause in C:\\root\\x, rv@mail.example' })
  expect(w.seen.map(s => s.props.text)).toEqual(['root cause in C:\\root\\x, [email]'])
})

test('on: a spinner with no message draws, never [hidden] (final M9)', async ($, on) => {
  const w = world(on, '{"on":true}')
  const props = { word: 'Creating Robin Vale notes.md', suffix: '…', mode: 'tool-use' }
  expect(await drawnText($, 'desktop', 'Spinner', props)).not.toBe('[hidden]')
  expect(w.seen.map(s => s.props)).toEqual([{ ...props, word: 'Creating [name] notes.md', message: null }])
})

test('the poll: turns under 2 s apart never starve it (final M12)', async ($, on) => {
  const w = world(on)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true } as never)
  await w.clock.settle()
  w.files.set(FLAG, '{"on":true}') // another process
  for (let i = 0; i < 6; i += 1) {
    await $.turn.start({ text: 'hi', turnId: `t${i}` })
    await w.clock.advance(1_000)
  }
  expect(w.statuses.at(-1)).toBe('screen share on')
})

// Linux (j63): the home folder from HOME, the flag under its .claude; the rows hide `/home/<user>` as `C:\Users`.
const linuxRow = { ...MESSAGES[0].props, text: `look in ${LINUX_HOME}/proj` }

test('on Linux: the flag is read under HOME; a /home row and an ls -l line hide the user', async ($, on) => {
  const w = world(on, '{"on":true}', LINUX_HOME)
  await drawnText($, 'desktop', 'UserMessage', linuxRow)
  expect(w.seen.map(s => s.props.text)).toEqual(['look in /home/[user]/proj'])
  expect(await drawnText($, 'terminal', 'ToolResult', bash('-rw-r--r-- 1 samq staff 1234 Oct 30 a.txt')))
    .toBe('-rw-r--r-- 1 [user] staff 1234 Oct 30 a.txt')
  expect(w.statuses).toContain('screen share on')
})

test('on Linux: the command writes the flag under HOME', async ($, on) => {
  const w = world(on, undefined, LINUX_HOME)
  await commandOn($)
  expect(JSON.parse(w.files.get(LINUX_FLAG)!)).toEqual({ on: true })
})

test('on Linux with CLAUDE_CONFIG_DIR set: the flag is read and written there, not under HOME', async ($, on) => {
  const w = world(on, undefined, LINUX_HOME, { HOME: LINUX_HOME, CLAUDE_CONFIG_DIR: '/srv/cc/' })
  w.files.set('/srv/cc/sinter/screen-share.json', '{"on":true}')
  await drawnText($, 'desktop', 'UserMessage', linuxRow)
  expect(w.seen.map(s => s.props.text)).toEqual(['look in /home/[user]/proj'])
  await $.command.run({ command: 'screen-share', args: 'off' } as never)
  expect(JSON.parse(w.files.get('/srv/cc/sinter/screen-share.json')!)).toEqual({ on: false })
  expect(w.files.has(LINUX_FLAG)).toBe(false)
})

// Neutral names stand in for the product's: the reader logic must not depend on them. The engine is a disk of paths.
const disk = (...paths: string[]) => ({ fs: { exists: async (path: string) => paths.includes(path) } }) as never

test("state folder: an old install's until the state move marks the new one", async () => {
  expect(await stateDir(disk(), '/cfg', 'newname', 'oldname')).toBe('/cfg/newname') // a fresh machine
  expect(await stateDir(disk('/cfg/oldname'), '/cfg', 'newname', 'oldname')).toBe('/cfg/oldname')
  expect(await stateDir(disk('/cfg/oldname', '/cfg/newname/.migrated'), '/cfg', 'newname', 'oldname')).toBe('/cfg/newname')
})

test('state folder: an install record in the new folder counts as the mark', async () => {
  expect(await stateDir(disk('/cfg/oldname', '/cfg/newname/installed.json'), '/cfg', 'newname', 'oldname')).toBe('/cfg/newname')
})

// Fails closed (j63): a home folder that is not this machine's would put the flag where no other session looks.
test('on Linux: a USERPROFILE passed in from Windows is not the home folder; HOME is', async ($, on) => {
  const w = world(on, '{"on":true}', LINUX_HOME, { HOME: LINUX_HOME, USERPROFILE: PROFILE })
  await drawnText($, 'desktop', 'UserMessage', linuxRow)
  expect(w.seen.map(s => s.props.text)).toEqual(['look in /home/[user]/proj'])
})

test('on Windows: USERPROFILE is the home folder, a HOME beside it aside', async ($, on) => {
  const w = world(on, '{"on":true}', PROFILE, { OS: 'Windows_NT', USERPROFILE: PROFILE, HOME: '/c/Users/other' })
  await drawnText($, 'desktop', 'UserMessage', MESSAGES[0].props)
  expect(w.seen.map(s => s.props.text)).toEqual(['look in C:\\Users\\[user]\\proj'])
})

for (const env of [{ HOME: LINUX_HOME, CLAUDE_CONFIG_DIR: 'cfg' }, { HOME: 'samq' }]) {
  test(`a relative folder (${JSON.stringify(env)}) gives no flag location, so it counts as on (review M2)`, async ($, on) => {
    const w = world(on, undefined, LINUX_HOME, env)
    await drawnText($, 'desktop', 'AssistantMessage', MESSAGES[1].props)
    expect(w.seen.map(s => s.props.text)).toEqual(['[name] owns it'])
    expect(w.statuses).toContain('screen share on')
  })
}

test('no home folder and no CLAUDE_CONFIG_DIR: the flag cannot be found, so it counts as on; off holds here only',
  async ($, on) => {
    const w = world(on, undefined, LINUX_HOME, {})
    await drawnText($, 'desktop', 'AssistantMessage', MESSAGES[1].props)
    expect(w.seen.map(s => s.props.text)).toEqual(['[name] owns it'])
    expect(w.statuses).toContain('screen share on')
    const answer = await $.command.run({ command: 'screen-share', args: 'off' } as never)
    expect(String((answer as { text: string }).text)).toContain('in this session only')
    await drawnText($, 'desktop', 'AssistantMessage', MESSAGES[1].props)
    expect(w.seen.at(-1)?.props.text).toBe('Robin Vale owns it')
    expect(w.files.size).toBe(0)
  })
