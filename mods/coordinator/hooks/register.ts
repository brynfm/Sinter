// The coordinator mod's loop (design §5): every two minutes, in the session holding a /sessions project's
// coordinator role, read the board, raise desktop notifications for the user, wake the coordinator when something
// needs it, and write the dashboard's data; sooner when a session file changes or a message arrives (user: the
// board lagged up to two minutes). Each step of a tick runs in its own short timer callback (one long callback was
// seen to die silently). One tick at a time, one timer for the next. What to do is decide.ts's; this file only
// talks to the engine.

import type { EngineInterface, Register } from 'claude-code'
import { digestText } from './advance.ts'
import {
  agentEnded, agentFailedText, agentHeard, agentStarted, agentStepped, agentStopped, deskEnded, deskSpawned,
  deskStarted, deskStepped,
} from './agents.ts'
import { readBoard, type RequestResult } from './board.ts'
import { changedFor, listStamps, pidsOf } from './changes.ts'
import { runCycle } from './cycle.ts'
import { clock, TICK_MS } from './decide.ts'
import { agentsLook, deskSeen, deskTick, jobLevelSeen, paneDesk, reportAgents, withCurrentJob } from './desk.ts'
import {
  FABLE_MAIN, fableAgentEnded, fableQueue, fableSpawn, fableSteps, fableTake, heldSpawn, withFableLines,
} from './fableguard.ts'
import {
  beatsForCoordinator, endLoop, LOOP_DROPPED, LOOP_END, LOOP_ENDED, LOOP_TELL_MS, LOOP_TICK,
} from './heartbeat.ts'
import { submitOwn } from './idle.ts'
import {
  answered, commandEvent, committedJob, compileGates, factCommand, factEvent, type JobEvent, toolEvent, withResult,
} from './jobs.ts'
import { iso, live, MIN, note, slashes } from './live.ts'
import { PANE, PANE_COMMAND, PANE_TITLE, paneLines, paneSessionId, parseHere } from './pane.ts'
import { drawPane } from './panedraw.tsx'
import {
  dialogRefusal, noteTyped, phoneAtTakeOver, questionAnswered, questionAsked, runSpoke, switchRemoteOn,
} from './person.ts'
import { fromThePerson, isRemoteSurface, questionOf, toolQuestion } from './question.ts'
import { AGENT_ANSWER_DENY, SPOKE_DENY, answersByAgent, runsSpoke } from './remote.ts'
import { advancePlan, clearCarried, DONE_CUT_SHORT, holdRoutineDone, planOpen, readHeld } from './routinedone.ts'
import { writeOwn } from './ownfolder.ts'
import { configFolder, EVENT_TIMEOUT_MS, projectRoot, python, readPid, runSessions, sessionsScript } from './run.ts'
import { screenShareOn } from './screenshareflag.ts'
import { coldRefusal, filedNumber, jobLine, MERGED, parseReach, standbyRefusal } from './send.ts'
import { isShellTool, SESSIONS_TOOL, sessionsCall, sessionsText } from './sessionstool.ts'
import { backupLook, enterPrompt, SEAT_LOOK_SECONDS, seatCheck, seatLook, seatNoticeRead, seatRefusal, seatVerb, turnStarted } from './seatmove.ts'
import { askTerminal, pollScreenShare, refreshStatusLine, SCREEN_SHARE_HIDDEN } from './sessionview.ts'
import { refreshesStatusLine } from './statusline.ts'
import {
  agreement, budget, copyPage, enginePid, finishedCheck, heavy, notify, nudge, publish, publishEnded, readFable, registerSessionsTool,
  remember, type Step, think, type Tick, tidy, tokens, wake, writeLiveList,
} from './steps.ts'
import { parsePrograms } from './toast.ts'
import { writeUsage } from './usage.ts'
import { wakeLook, wakeTurnEnded, wakeTurnStarted } from './wakelook.ts'
export { STATUS_LINE_TIMEOUT_MS } from './run.ts' // tests/register-phone.test.ts reads it

const ROLE_RECHECK_MS = 10 * MIN
// j159: a shell call that may set the project up for /sessions or make this session its coordinator: the tick runs
// now, so the board and the sessions tool follow in seconds, not at AGREEMENT_RECHECK_MS or the next TICK_MS.
const SETS_UP = /sessions\.py["']?[ \t]+(?:setup|register)\b/
const STEP_MS = 50
const SUSPECT_WINDOW_MS = 10 * MIN // an API error this soon after a wake: a usage limit, likely
const BEAT_MS = 10_000 // how often the coordinator session looks for changed session files
const POKE_MS = 3_000 // a message's sender may write its status just after sending
const TICK_STALE_MS = 5 * MIN // a tick this old never finished: a callback died
// A change the beat sees starts a tick no sooner than this after the last one began: two a minute at most from
// changes, the cycle's own write's one follow-up included (owner: "30 s is fine for the board"). Requests, messages
// and set-up calls keep their own, sooner times.
const CHANGE_GAP_MS = 30_000
const REQUESTS_KEPT = 5
const REQUESTS_RETRY_MS = MIN // after a failed `requests` run: not every beat
const EVENT_RETRY_MS = 2_000

// j478: the first prompt can beat the first tick, and a peer's board may be ten minutes old.
// Capture both before the typed check or held digest can yield to a different caller.
const noteCaller = ($: EngineInterface) => Promise.all([projectRoot($), $.session.id()])

// A switch before the read leaves it due (undefined). Never run notes (it marks them read).
const noteReminder = async ($: EngineInterface, caller: Awaited<ReturnType<typeof noteCaller>>) => {
  const [root, id] = caller
  const [currentRoot, currentId] = await noteCaller($)
  if (currentRoot !== root || currentId !== id) return undefined
  if (!root || !id || !(await $.fs.exists(`${root}/.claude/rules/sessions.md`))) return null
  await readPid($)
  if (!live.pid) return null
  const ran = await $.process.run([python(), await sessionsScript($), 'here', '--json'], {
    cwd: root, env: { CLAUDE_CODE_SESSION_ID: id, CLAUDE_PID: live.pid, SINTER_CALLER: 'mod' }, timeoutMs: 3_000,
  })
  if (ran.exitCode !== 0 || ran.isStdoutTruncated) return null
  const here = parseHere(ran.stdout)
  if (!here || typeof here.isCoordinator !== 'boolean') return null
  const row = here.isCoordinator ? here.coordinator : here.session
  const count = row?.notesUnread ?? 0
  if (row?.id !== id || !Number.isSafeInteger(count) || count <= 0) return null
  if (await projectRoot($) !== root || await $.session.id() !== id) return null
  return `${count} unread notes (sessions.py notes)`
}

// The board: the tick's part (cycle.ts), else a `board --json` run.
const readTheBoard: Step = async ($, tick) => {
  const ran = tick.cycle?.board ?? (await runSessions($, ['board', '--json']))
  const got = readBoard(ran.exitCode, ran.stdout)
  if ('error' in got) {
    tick.error = got.error
    await note($, `board failed: ${got.error.slice(0, 160)}`)
    return live.dashboard ? undefined : ROLE_RECHECK_MS
  }
  tick.board = got.board
  if (!tick.cycle) tick.placeChanges = live.placeChanges // a tick's: taken in the advance chain (cycle.ts)
  live.boardReadAt = await $.clock.now()
  live.jobs = got.board.caller.isCoordinator ? (got.board.jobs ?? []).map(({ id, owner }) => ({ id, owner })) : []
  live.pids = pidsOf(got.board.pids)
  live.dayOpen = !!got.board.day?.open
  live.mode = got.board.projectMode?.mode ?? null
  const { gates, bad } = compileGates(got.board.gates)
  live.gates = gates
  if (bad.join('\n') !== live.badGates) {
    live.badGates = bad.join('\n')
    if (bad.length > 0) await note($, `gate patterns JavaScript cannot read, left out: ${bad.join(', ').slice(0, 160)}`)
  }
  const held = Date.parse(got.board.budget?.at ?? '') // the ledger's newest reading: after a reload, not given again
  if (Number.isFinite(held)) live.budgetAt = Math.max(live.budgetAt ?? held, held)
  const wasCoordinator = live.dashboard !== null
  live.roles = got.board.caller.isCoordinator ? `${slashes(got.board.project)}/.claude/session-roles` : null
  live.dashboard = live.roles && `${live.roles}/dashboard`
  if (!live.dashboard) live.page = null // a whole board, of use to the coordinator's page alone
  if (live.roles && live.claudeSessions === null) live.claudeSessions = `${await configFolder($)}/sessions`
  if (live.dashboard && !wasCoordinator) await phoneAtTakeOver($) // j152: a phone attached before this read
  await seatCheck($, got.board.project, wasCoordinator)
  if (live.dashboard && !live.beating) {
    live.beating = true
    $.clock.every(BEAT_MS, () => {
      beat($).catch(error => note($, `beat failed: ${String(error).slice(0, 160)}`).catch(() => {}))
    })
  }
  // Each board read runs the day plan's routine step (j549 D3): what it grants goes out with no model call. A tick ran
  // it already, as sessions.py decided, and sent its grants (cycle.ts).
  if (!tick.cycle && live.dashboard && planOpen(got.board.day, live.boardReadAt)) tick.advance = await advancePlan($)
  await finishedCheck($, got.board).catch(error => note($, `finished check failed: ${String(error).slice(0, 160)}`))
  return live.dashboard ? undefined : ROLE_RECHECK_MS
}

// The engine traces `$` only through direct calls to named functions, so the steps are called by name.
const STEP_NAMES = ['agreement', 'enginePid', 'tidy', 'tokens', 'rollTheDay', 'readTheBoard', 'writeLiveList', 'budget', 'readFable', 'copyPage', 'heavy', 'think', 'notify', 'nudge', 'wake', 'remember', 'publish']

// A failed one ends no tick: no later step reads what it gives, or each does without. Every other failure ends the tick:
// it gives the board or the decision, or must succeed before the memory is kept.
const DISPENSABLE = new Set(['tidy', 'tokens', 'writeLiveList', 'budget', 'readFable', 'copyPage', 'heavy'])

const runStep = ($: EngineInterface, index: number, tick: Tick): Promise<number | undefined> => {
  switch (index) {
    case 0:
      return agreement($, tick)
    case 1:
      return enginePid($, tick)
    case 2:
      return tidy($, tick)
    case 3:
      return tokens($, tick)
    case 4:
      return runCycle($, tick)
    case 5:
      return readTheBoard($, tick)
    case 6:
      return writeLiveList($, tick)
    case 7:
      return budget($, tick)
    case 8:
      return readFable($, tick)
    case 9:
      return copyPage($, tick)
    case 10:
      return heavy($, tick)
    case 11:
      return think($, tick)
    case 12:
      return notify($, tick)
    case 13:
      return nudge($, tick)
    case 14:
      return wake($, tick)
    case 15:
      return remember($, tick)
    default:
      return publish($, tick)
  }
}

// The next tick in `ms`; an earlier one already set stands. Not while a tick runs: its end sets the next. One timer
// only: an extra self-scheduling chain doubled every toast and wake (Fable review 2026-10-13).
const schedule = async ($: EngineInterface, ms: number) => {
  if (live.tickRunning) return
  const at = (await $.clock.now()) + ms
  if (live.timer && live.dueAt !== null && live.dueAt <= at) return
  live.timer?.cancel()
  live.dueAt = at
  live.timer = $.clock.after(ms, () => {
    live.timer = null
    live.dueAt = null
    runTick($)
  })
}

const runTick = ($: EngineInterface) => {
  if (live.tickRunning) return
  const number = ++live.tick
  live.tickRunning = true
  live.pokedDuringTick = false
  const tick: Tick = {}
  const finish = (ms: number) => {
    if (live.tick !== number) return
    live.tickRunning = false
    // The coordinator's line is its day: new with each board, drawn from the tick's reading when it has one.
    if (live.dashboard !== null) refreshStatusLine($, tick.cycle?.line)
    schedule($, live.pokedDuringTick ? Math.min(ms, POKE_MS) : ms).catch(() => {})
  }
  const step = (index: number) => {
    $.clock.after(index === 0 ? 0 : STEP_MS, async () => {
      if (live.tick !== number) return
      let stop: number | undefined
      try {
        if (index === 0) live.tickStartedAt = await $.clock.now()
        if (index === 0 && live.firstTickAt === null) live.firstTickAt = live.tickStartedAt
        stop = await runStep($, index, tick)
      } catch (error) {
        const why = `${STEP_NAMES[index]} failed: ${String(error).slice(0, 160)}`
        await note($, why).catch(() => {})
        if (!DISPENSABLE.has(STEP_NAMES[index])) {
          stop = TICK_MS
          // The page still goes out: it alone shows why the rounds end.
          tick.error ??= `the round ended early: ${why}`
          if (live.tick === number && live.dashboard && index < STEP_NAMES.length - 1)
            await publishEnded($, tick).catch(lost => note($, `publish failed: ${String(lost).slice(0, 160)}`).catch(() => {}))
        }
      }
      if (stop !== undefined) finish(stop)
      else if (index + 1 < STEP_NAMES.length) step(index + 1)
      else finish(TICK_MS)
    })
  }
  step(0)
}

// The side bar's requests (spec B1): `.json` files in the dashboard's `requests` folder go to `sessions.py requests`,
// which applies and deletes them; then the board at once, so the side bar shows the change. A `.json.tmp` is still
// being written. A failed run waits a minute.
const applyRequests = async ($: EngineInterface) => {
  if (!live.dashboard || live.requesting) return
  const now = await $.clock.now()
  if (now < live.requestsRetryAt) return
  let waiting = false
  try {
    waiting = (await $.fs.list(`${live.dashboard}/requests`)).some(entry => entry.kind === 'file' && REQUEST_NAME.test(entry.name))
  } catch {
    return // no folder: no requests yet
  }
  if (!waiting) return
  live.requesting = true
  try {
    const ran = await runSessions($, ['requests'])
    if (ran.exitCode !== 0) {
      live.requestsRetryAt = now + REQUESTS_RETRY_MS
      await note($, `requests failed (exit ${ran.exitCode}): ${(ran.stdout + ran.stderr).trim().slice(0, 160)}`)
      return
    }
    const results: RequestResult[] = []
    for (const line of ran.stdout.split('\n')) {
      try {
        const r = JSON.parse(line)
        if (typeof r?.id === 'string' && typeof r.ok === 'boolean' && typeof r.said === 'string')
          results.push({ id: r.id, ok: r.ok, said: r.said, at: iso(now) })
      } catch {
        // A blank line, or a stray one.
      }
    }
    live.requests = [...live.requests, ...results].slice(-REQUESTS_KEPT)
    for (const r of results) await note($, `request ${r.id}: ${r.said}`)
    if (live.tickRunning) live.pokedDuringTick = true
    else await schedule($, 0)
  } finally {
    live.requesting = false
  }
}

// Every ten seconds, in the coordinator session only: waiting side-bar requests are applied; a changed sessions
// database or this project's Claude Code session file (busy/idle; changes.ts) starts the next tick, at once or
// CHANGE_GAP_MS after the last began; a tick running five minutes is given up (its callback died) and another started.
// A listing showing a change is taken in only once a tick not yet begun is due (it reads the board after the change);
// none while a tick runs, so the next beat compares with the older listing and sees the change again. That tick's board
// read failing: the change is not seen again; the next regular tick (TICK_MS) reads it.
const beat = async ($: EngineInterface) => {
  await applyRequests($).catch(error => note($, `requests failed: ${String(error).slice(0, 160)}`))
  const now = await $.clock.now()
  if (live.tickRunning) {
    if (now - live.tickStartedAt < TICK_STALE_MS) return
    await note($, 'a tick ran five minutes without finishing; starting another')
    live.tick++
    live.tickRunning = false
    await schedule($, 0)
    return
  }
  if (!live.roles) return
  const stamps = await listStamps($, live.roles, live.claudeSessions)
  if (stamps === null || live.tickRunning) return // one begun meanwhile may have read the board before the change
  if (live.stamps !== null && changedFor(live.stamps, stamps, live.pids))
    await schedule($, Math.max(0, live.tickStartedAt + CHANGE_GAP_MS - now))
  live.stamps = stamps
}

// The tick now; one running goes on, another soon after it.
const tickNow = async ($: EngineInterface) => {
  if (live.tickRunning) live.pokedDuringTick = true
  else await schedule($, 0)
}

// A message for the coordinator: the board again in a few seconds, its sender's status written by then.
const poke = async ($: EngineInterface) => {
  if (!live.dashboard) return
  if (live.tickRunning) live.pokedDuringTick = true
  else await schedule($, POKE_MS)
}

// The side bar's own file names; `requests` leaves any other file alone, so one would be asked about without end.
const REQUEST_NAME = /^\d{1,16}-[0-9a-f]{4}\.json$/

// A call that may move a job's stage, to `sessions.py job --event-file` (spec J27): written to the project's events
// folder, then run and awaited (mapped calls only, ~0.3 s). A failed run is tried once more after 2 s unless the
// call was abandoned, then noted, as is an event that cannot be written. The call's result never changes; a throw
// here is the hook's .catch's.
const sendEvent = async ($: EngineInterface, event: JobEvent, signal?: AbortSignal) => {
  const root = await projectRoot($)
  if (!(await $.fs.exists(`${root}/.claude/rules/sessions.md`))) return
  await readPid($)
  const name = `${await $.clock.now()}-${Math.floor(Math.random() * 0x10000).toString(16).padStart(4, '0')}.json`
  const path = `${root}/.claude/session-roles/events/${name}`
  try {
    await writeOwn($, path, JSON.stringify(event))
  } catch (error) {
    await note($, `job event not written (${String(error).slice(0, 160)})`)
    return
  }
  let failure = ''
  for (let attempt = 0; attempt < 2; attempt++) {
    if (attempt > 0) {
      if (signal?.aborted) break
      await $.clock.sleep(EVENT_RETRY_MS, signal ? { signal } : undefined).catch(() => {})
      if (signal?.aborted) break
    }
    try {
      const ran = await runSessions($, ['job', '--event-file', path], EVENT_TIMEOUT_MS)
      if (ran.exitCode === 0) return
      failure = `exit ${ran.exitCode}: ${(ran.stdout + ran.stderr).trim().slice(0, 160)}`
    } catch (error) {
      failure = String(error).slice(0, 160)
    }
  }
  await note($, `job event failed (${failure})`)
}

// Warm and cold (spec 2026-10-17 D5): a model's message to a session gone cold re-writes its whole prompt cache, so it
// is filed in that session's queue instead (`sessions.py queue`, as this session, the message on standard input) and the
// send is refused with where it went. `sessions.py reach` judges; anything unclear lets the message go (a wrong refusal
// strands work, a wrong delivery costs one cold write): no answer in SEND_TIMEOUT_MS, an error, output that is no
// verdict, a filing that did not take. One line of the mod's log says so.
const SEND_TIMEOUT_MS = 5_000

const sendRun = async ($: EngineInterface, args: string[], stdin?: string) => {
  try {
    return await runSessions($, args, SEND_TIMEOUT_MS, stdin, 'tool')
  } catch (error) {
    return { exitCode: -1, stdout: '', stderr: String(error) }
  }
}

const judgeSend = async ($: EngineInterface, e: { to: string; text: string }): Promise<string | null> => {
  if (!(await $.fs.exists(`${await projectRoot($)}/.claude/rules/sessions.md`))) return null
  await readPid($)
  if (live.pid === null) {
    await note($, 'send not checked: no process id') // the coordinator could not be told from a peer, and its sends would be filed
    return null
  }
  // Values as --opt=<value>: an address or a first line like `---` or `-v2` would else be read as an option.
  const asked = await sendRun($, ['reach', `--to=${e.to}`, '--json'])
  const reach = parseReach(asked.exitCode, asked.stdout)
  if (reach === null) {
    await note($, `send not checked (exit ${asked.exitCode}): ${(asked.stdout + asked.stderr).trim().slice(0, 120)}`)
    return null
  }
  const job = jobLine(e.text, reach.handBack)
  if (reach.allow || reach.id === null || job === null) return null
  const filed = await sendRun($, ['queue', reach.id, `--job=${job}`, '--text-file', '-'], e.text)
  const filing = filedNumber(filed.exitCode, filed.stdout) ??
    (filed.exitCode === 2 ? filedNumber(2, filed.stderr) : null)
  const standby = filing === null ? standbyRefusal(reach, job) : null
  if (standby !== null) {
    await note($, `not filed for ${reach.name ?? reach.id.slice(0, 8)}: its role moved on`).catch(() => {})
    return standby
  }
  if (filing === null) {
    await note($, `send not filed (exit ${filed.exitCode}): ${(filed.stdout + filed.stderr).trim().slice(0, 120)}`)
    return null
  }
  const result = coldRefusal(reach, filing, e.text.length, filed.stdout)
  const name = reach.name ?? reach.id.slice(0, 8)
  const action = filing.kind === 'refused' ? `not filed for ${name}: no label`
    : `filed a message for ${name} as ${filing.kind === 'note' ? 'n' : 'j'}${filing.id}: ${reach.why.startsWith(MERGED) ? reach.why : 'it is cold'}`
  // A clock/log failure after filing must never turn into a second, live delivery.
  await note($, action).catch(() => {})
  return result
}

const ensureStarted = ($: EngineInterface) => {
  if (live.started) return
  live.started = true
  $.clock.every(SEAT_LOOK_SECONDS * 1_000, () => lookAround($)) // every chat: the beat runs in the coordinator's alone
  runTick($)
}

const lookAround = ($: EngineInterface) => {
  agentsLook($)
  seatLook($).catch(error => note($, `seat look failed: ${String(error).slice(0, 160)}`).catch(() => {}))
  backupLook($).catch(error => note($, `look for the backup failed: ${String(error).slice(0, 160)}`).catch(() => {}))
  wakeLook($).catch(error => note($, `wake look failed: ${String(error).slice(0, 160)}`).catch(() => {}))
}

// j129: one prompt to this session, in a set-up project only; a failed disk check or submit sends nothing and never throws.
const tellAgentFailed = async ($: EngineInterface, text: string) => {
  try {
    if (await $.fs.exists(`${await projectRoot($)}/.claude/rules/sessions.md`)) {
      submitOwn($, text, await $.clock.now()).catch(() => {})
    }
  } catch {}
}

export const register: Register = (on, options) => {
  live.heavyPrograms = parsePrograms(typeof options.heavyPrograms === 'string' ? options.heavyPrograms : '')
  const days = (value: unknown, fallback: number) => {
    const number = Number(value)
    return Number.isInteger(number) && number >= 1 ? number : fallback
  }
  live.keep = { subagentDays: days(options.subagentDays, 30), conversationDays: days(options.conversationDays, 365) }
  live.nudge = options.nudge !== false
  live.paneOption = options.pane !== false
  live.holdDone = options.holdDone !== false
  // A new start or accepted compact supersedes any read in flight. No count survives a prompt.
  let notesDue: { state: 'due' | 'reading' | 'done' } | null = null
  let notesStart = 0
  on('session.start', async ($, e, next) => {
    const start = ++notesStart
    notesDue = null
    // j74: `usage --fable`'s headless claude is no session of the user's: no tick, status line or tool there.
    if ((await $.env.get('SINTER_USAGE_PROBE')) === '1') return next(e)
    if (start === notesStart) notesDue = { state: 'due' } // a slower probe cannot rearm a newer start
    ensureStarted($)
    lookAround($)
    refreshStatusLine($)
    registerSessionsTool($)
    return next(e)
  })

  // The sessions tool's calls, answered here: a registered tool no hook answers fails.
  on('tool.call', { tool: SESSIONS_TOOL }, async ($, e) => {
    // The stage-move hook below never sees this tool's calls: a subagent recording an answer (j631 D4) and a model
    // running spoke (j377 I1) are refused here, as this tool's own refusals are.
    if (answersByAgent(e as never)) return { isError: true as const, result: AGENT_ANSWER_DENY, text: AGENT_ANSWER_DENY }
    if (runsSpoke(e as never)) return { isError: true as const, result: SPOKE_DENY, text: SPOKE_DENY }
    const seat = await seatRefusal($, e as never)
    if (seat !== null) return { isError: true as const, result: seat, text: seat }
    const call = sessionsCall(e as never)
    // The engine holds the answer to a registered tool's output schema: `result` is the text, never an object.
    if ('refuse' in call) return { isError: true as const, result: call.refuse, text: call.refuse }
    await readPid($)
    const ran = await runSessions($, call.args, 60_000, call.stdin, 'tool')
    if (e.agentId === undefined) refreshStatusLine($)
    if (live.dashboard === null && ran.exitCode === 0 && seatVerb(e as never) === 'claim') await tickNow($).catch(() => {})
    const said = sessionsText(ran)
    return ran.exitCode === 0 ? { result: said } : { isError: true as const, result: said, text: said }
  })

  // j116: the session pane. Drawn from `here --json`'s last answer; a job row's press opens or closes it.
  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    // D-F5: jobs, requests and agents' work are session text.
    live.paneShown = true
    await pollScreenShare($)
    if (await screenShareOn($)) return drawPane($.ui.resolve(e), [{ text: SCREEN_SHARE_HIDDEN, tone: 'dim' }], () => {})
    const desk = await paneDesk($)
    const id = paneSessionId(live.here)
    const terminal = e.surface === 'vscode' && id !== null ? {
      note: live.terminalNote,
      ask: () => void askTerminal($, id).catch(error => note($, `terminal ask failed: ${String(error).slice(0, 160)}`)),
    } : null
    return drawPane($.ui.resolve(e), paneLines(live.here, live.paneRows, live.paneError, desk), job => {
      if (!live.paneRows.delete(job)) live.paneRows.add(job)
      $.ui.invalidate('ui.render')
    }, terminal)
  })

  on('command.run', { command: PANE_COMMAND }, async $ => {
    const opened = await $.ui.open({ id: PANE, title: PANE_TITLE })
    refreshStatusLine($)
    return { text: opened.isPlaced ? 'Session pane opened.' : `Session pane opened; it shows once a surface places it (${opened.reason}).` }
  })

  // A surface attached after the start (VS Code's panel opening late): the pane may open now. j152: a phone attaching
  // to the coordinator's session switches remote on.
  on('session.attach', async ($, e, next) => {
    const result = await next(e)
    try { // M3: a throw here must not reach .catch, which would run the attach a second time
      if (e.surface === 'vscode') refreshStatusLine($)
      if (live.dashboard !== null && isRemoteSurface(e.surface)) await switchRemoteOn($)
    } catch (error) {
      await note($, `attach follow-up failed: ${String(error).slice(0, 160)}`).catch(() => {})
    }
    return result
  }).catch(($, e, next) => next(e))

  on('turn.start', async ($, e, next) => {
    // A background agent's turn is not the coordinator's: it neither makes it busy nor counts as its last turn.
    if (e.agentId !== undefined) {
      const now = await $.clock.now()
      agentStarted(live.agents, e.agentId, now)
      deskStarted(live.desk, e.agentId, now)
      deskSeen($, e.agentId, 0, now, true)
      deskTick($)
      reportAgents($)
      ensureStarted($)
      return next(e)
    }
    const now = await $.clock.now()
    live.busySince = now
    live.lastActiveMs = now
    live.fableHold = null // j108 D3: each main turn decides its own hold
    live.fableHoldDecided = false
    turnStarted(e.text, now)
    wakeTurnStarted()
    ensureStarted($)
    return next(e)
  })

  // j775 D1: the helper desk's description; a resume keeps the first. j71: the brief gets its Job line first. j116 D4:
  // a Fable spawn past the share starts on opus; its line waits for its Agent call's result (a workflow agent's, which
  // names no agent, for the main loop). The guard's own failure leaves the spawn as it was.
  on('agent.spawn', async ($, e, next) => {
    const pinned = heldSpawn(e)
    const fable = await fableSpawn($, pinned).catch(async error => {
      await note($, `Fable guard failed on a spawn: ${String(error).slice(0, 120)}`).catch(() => {})
      return { spawn: pinned, line: null }
    })
    const spawned = await next(await withCurrentJob($, fable.spawn))
    const id = e.resume?.agentId ?? spawned.agentId
    if (id !== undefined) {
      deskSpawned(live.desk, id, e.description)
      if (!fable.spawn.background && !e.isTeammate && !e.workflow) live.fableForeground.add(id)
    }
    if (fable.line !== null) fableQueue(id !== undefined && !e.workflow ? id : FABLE_MAIN, fable.line)
    return spawned
  }).catch(($, e, next) => next(e))

  // j775 D1: an agent's step: its context, its cost. Main-loop steps ignored; an error never fails the step. An agent
  // in flight across a mod reload is known again from its first step here, and the 30 s redraw runs for it. j116 D3:
  // first, any loop's Fable step past the share goes out on opus; the guard's own failure sends it as it was (M13).
  on('turn.step', async function* ($, e, next) {
    const step = await fableSteps($, e).catch(async error => {
      await note($, `Fable guard failed on a step: ${String(error).slice(0, 120)}`).catch(() => {})
      return e
    })
    const response = yield* next(step)
    if (e.agentId === undefined) return response
    void jobLevelSeen($, e.agentId).catch(error => note($, `agent level not recorded: ${String(error).slice(0, 120)}`).catch(() => {}))
    try {
      const usage = response?.usage
      if (!usage) return response
      const now = await $.clock.now()
      agentStepped(live.agents, e.agentId, now)
      deskSeen($, e.agentId, deskStepped(live.desk, e.agentId, usage, now), now, false)
      deskTick($)
    } catch (error) {
      await note($, `desk step not read: ${String(error).slice(0, 120)}`).catch(() => {})
    }
    return response
  })

  // Observe only, like session.receive below.
  on('session.measure', async ($, e, next) => {
    try {
      await writeUsage($, e)
    } catch {
      // Observe only: a reading not saved never holds the measure.
    }
    return next(e)
  })

  // Stage moves (spec stage 2): a workflow skill, plan script or gate command the main loop ran, once it answered.
  // A subagent's call, a refused or failed one: nothing. Else a fact command's (factEvent): its facts only, for any
  // loop's call that ran. A hook that throws never fails the call (J28).
  // j631: refusals first, before a question is recorded and before the call runs: a subagent recording the user's
  // answer (D4); a model running spoke (j377 I1); a question dialog unless the user typed here lately (D2, j377 R1).
  on('tool.call', async ($, e, next) => {
    if (e.agentId !== undefined) agentHeard(live.agents, e.agentId, await $.clock.now())
    live.lastToolMs = await $.clock.now() // every loop's (N1): a subagent's work is no idle time
    if (answersByAgent(e as never)) return { deny: AGENT_ANSWER_DENY }
    if (runsSpoke(e as never)) return { deny: SPOKE_DENY }
    const seat = await seatRefusal($, e as never)
    if (seat !== null) return { deny: seat }
    if (e.tool === 'AskUserQuestion') {
      const refusal = await dialogRefusal($, e.agentId !== undefined)
      if (refusal !== null) return { deny: refusal }
    }
    const question = toolQuestion(e as never)
    if (question !== null) questionAsked($, question, true)
    const command = (e as { command?: unknown }).command
    const started = typeof command === 'string' && factCommand(command) ? await $.clock.now() : undefined
    live.toolsInFlight += 1
    let result: Awaited<ReturnType<typeof next>>
    try {
      result = await next(e)
    } finally {
      live.toolsInFlight -= 1
    }
    if (question !== null) questionAnswered($, question)
    live.lastToolMs = await $.clock.now()
    const commit = answered(result) && isShellTool(e.tool) && typeof command === 'string' ? committedJob(command, result.text) : null
    if (commit !== null) live.committed = { ...commit, at: await $.clock.now() }
    if (live.dashboard === null && isShellTool(e.tool) && typeof command === 'string'
      && (SETS_UP.test(command) || (answered(result) && seatVerb(e as never) === 'claim'))) await tickNow($).catch(() => {})
    const event = (answered(result) ? toolEvent(e, live.gates) : null) ?? factEvent(e, result)
    if (event !== null) await sendEvent($, withResult(event, result.text, started), next.signal)
    if (refreshesStatusLine(e)) refreshStatusLine($)
    return withFableLines(e, result)
  }).catch(($, e, next) => next(e))

  on('prompt.submit', async ($, e, next) => {
    const due = notesDue
    if (e.origin?.kind === 'scheduled-trigger' && e.text.trim() === LOOP_TICK && (await beatsForCoordinator($))) {
      const now = await $.clock.now()
      if (live.loopToldAt !== null && now - live.loopToldAt < LOOP_TELL_MS) return { drop: LOOP_DROPPED }
      const ended = await endLoop($)
      if (ended === 'ended') return enterPrompt($, { ...e, text: LOOP_ENDED }, next)
      if (ended === 'none') return { drop: LOOP_DROPPED } // its loop gone already: no turn, no hold
      // an overlapping tick may have told the model while this one waited behind it
      const after = await $.clock.now()
      if (live.loopToldAt !== null && after - live.loopToldAt < LOOP_TELL_MS) return { drop: LOOP_DROPPED }
      live.loopToldAt = after
      return enterPrompt($, { ...e, text: LOOP_END }, next)
    }
    const caller = due?.state === 'due' && !e.command ? await noteCaller($).catch(() => null) : null
    if (fromThePerson(e)) {
      live.asked = null // `spoke` answers every turn's question
      await noteTyped($, e) // before any dialog of this turn asks for the stamp
      runSpoke($, e) // typed or not: judged off the hook's path, with the surfaces attached then (j197)
    }
    // Held Dones (j549 D3) ride on the next prompt, whatever starts it, as one context entry (never the system prompt:
    // that re-writes the cache). Cleared only once that entry entered; one held meanwhile stays (by heldKey). The
    // coordinator's session only: the list is the project's, in the store every session of it reads.
    // j116 I7: a main-loop Fable line no tool result carried rides along too; one the prompt did not take waits.
    if (e.command) {
      const result = await enterPrompt($, e, next)
      if (due && due === notesDue && result.drop === undefined && /^\/compact(?:\s|$)/.test(e.text.trim())) {
        notesDue = { state: 'due' }
      }
      return result
    }
    const held = live.dashboard === null ? [] : await readHeld($)
    const digest = held.length > 0 ? digestText(held) : null
    let reminder: string | null = null
    if (caller && due && due === notesDue && due.state === 'due') {
      due.state = 'reading'
      const line = await noteReminder($, caller).catch(() => null)
      if (due === notesDue) {
        if (line === undefined) due.state = 'due'
        else if (line === null) due.state = 'done'
        else reminder = line
      }
    }
    const fable = fableTake(FABLE_MAIN)
    const seat = live.seatNotice // j765 D5: once, till a prompt takes it in
    if (digest === null && fable.length === 0 && reminder === null && seat === null) return enterPrompt($, e, next)
    const keepFable = () => live.fableLines.set(FABLE_MAIN, [...fable, ...(live.fableLines.get(FABLE_MAIN) ?? [])])
    let result: Awaited<ReturnType<typeof next>>
    try {
      const context = [...(e.context ?? []), ...fable, ...(digest === null ? [] : [digest])]
      if (reminder !== null) context.push(reminder)
      if (seat !== null) context.push(seat)
      result = await enterPrompt($, { ...e, context }, next)
    } catch (error) {
      if (due && reminder !== null) due.state = 'due'
      keepFable()
      throw error
    }
    const entered = result.drop === undefined ? result.context ?? [] : []
    if (due && due === notesDue && reminder !== null) {
      due.state = entered.includes(reminder) ? 'done' : 'due' // dropped or stripped: read afresh next time
    }
    if (!fable.every(line => entered.includes(line))) keepFable()
    if (seat !== null && entered.includes(seat) && live.seatNotice === seat) {
      live.seatNotice = null
      live.seatNoticeIn = seat
    }
    if (digest !== null && entered.includes(digest)) await clearCarried($, held)
    return result
  }).catch(($, e, next) => enterPrompt($, e, next))

  on('command.run', async ($, e, next) => {
    const result = await next(e)
    const event = commandEvent(e)
    if (event !== null) await sendEvent($, event, next.signal)
    return result
  }).catch(($, e, next) => next(e))

  // Every message goes on, but a routine Done the mod held (j549 D3): answered without `next`, it never reaches the
  // model. A hold that fails delivers.
  on('session.receive', async ($, e, next) => {
    if (e.agentId === undefined) {
      await poke($).catch(() => {})
      refreshStatusLine($) // a grant or a handover may change its line
    }
    const held = await holdRoutineDone($, e, next.signal).catch(async error => {
      await note($, `Done not held: ${String(error).slice(0, 120)}`).catch(() => {})
      return null
    })
    if (held !== null) return { consumed: held }
    // Abandoned: the dispatch went on without this hook (its .catch delivered, or a hook above answered); a `next` now
    // would deliver the message beneath again. The answer is read by nobody.
    if (next.signal.aborted) return { consumed: DONE_CUT_SHORT }
    return next(e)
  }).catch(($, e, next) => next(e))

  // Warm and cold: only the model's own SendMessage is judged; a plugin's send (the mod's Carry on and wake) goes.
  // Refusing is answering without `next`; a hook that fails goes on as if it were absent (fail open).
  on('session.send', async ($, e, next) => {
    if (e.origin.kind !== 'model') return next(e)
    const refusal = await judgeSend($, e).catch(async error => {
      await note($, `send not checked: ${String(error).slice(0, 120)}`).catch(() => {})
      return null
    })
    return refusal === null ? next(e) : { isDelivered: false as const, reason: refusal }
  }).catch(($, e, next) => next(e))

  on('turn.complete', async ($, e, next) => {
    if (e.agentId === undefined) {
      const now = await $.clock.now()
      live.busySince = null
      live.lastActiveMs = now
      wakeTurnEnded(e.isAborted === true)
      live.newestPrompt = null
      // j762 T1 M1: the newest main turn wins between ticks: an answer after an error clears the suspicion, an error
      // after an answer clears turnOk.
      if (e.reason === 'answer' && e.isAborted !== true) {
        live.turnOk = true
        live.usageSuspect = false
      }
      if (e.reason === 'error') live.turnOk = false
      seatNoticeRead(e.reason === 'error')
      if (live.lastWakeAt !== null && now - live.lastWakeAt < SUSPECT_WINDOW_MS) {
        if (e.reason === 'error') live.usageSuspect = true
        live.wakeOk = e.reason !== 'error'
      }
      const question = e.reason === 'answer' ? questionOf(e.answer) : null
      if (question !== null) questionAsked($, question)
      refreshStatusLine($)
    } else {
      // j129: an agent ended on an API error: nothing else tells its session it is gone.
      const failed = e.reason === 'error' ? { description: live.desk.get(e.agentId)?.description ?? '', at: clock(await $.clock.now()) } : null
      fableAgentEnded(e.agentId)
      agentEnded(live.agents, e.agentId)
      deskEnded(live.desk, live.agents, e.agentId)
      deskSeen($, e.agentId, 0, await $.clock.now(), true) // the total stays; the row leaves with this redraw
      reportAgents($)
      const stops = agentStopped(live.agentStops, e.agentId, failed !== null)
      if (failed !== null) await tellAgentFailed($, agentFailedText(e.agentId, failed.description, failed.at, stops))
    }
    ensureStarted($)
    return next(e)
  })
}
