// The person at this session: a question put to them (sessions.py asked), their prompt (spoke), a question dialog
// held unless the user typed here lately, and remote switched on when a phone attaches.

import type { EngineInterface } from 'claude-code'
import type { Toast } from './decide.ts'
import { iso, live, note } from './live.ts'
import { isRemoteSurface, typedByPerson, type SubmittedPrompt } from './question.ts'
import { projectRoot, readPid, runSessions, STATUS_LINE_TIMEOUT_MS } from './run.ts'
import { refreshStatusLine } from './sessionview.ts'
import { headless, showToast } from './showtoast.ts'

// j54, j444: a question put to the person is a turn's ask (`sessions.py asked`), in Needs you whatever turns follow:
// a later question never answers it, nor does another session's message; the person's next prompt does (`spoke`), and
// a question dialog's own answer closes its question. Off the hook's path, one run at a time.
function runAsked($: EngineInterface, args: string[]) {
  live.askQueue.push(args)
  if (live.asking) return
  live.asking = true
  $.clock.after(0, async () => {
    try {
      if (!(await $.fs.exists(`${await projectRoot($)}/.claude/rules/sessions.md`))) {
        live.askQueue = []
        return
      }
      await readPid($)
      for (let args = live.askQueue.shift(); args !== undefined; args = live.askQueue.shift()) {
        const ran = await runSessions($, ['asked', ...args], STATUS_LINE_TIMEOUT_MS)
        if (ran.exitCode !== 0) await note($, `asked failed (${ran.exitCode}): ${(ran.stderr || ran.stdout).trim().slice(0, 160)}`)
      }
    } catch (error) {
      await note($, `asked failed: ${String(error).slice(0, 160)}`).catch(() => {})
    } finally {
      live.asking = false
      live.askQueue = []
      refreshStatusLine($)
    }
  })
}

// j152: a question dialog's (AskUserQuestion) is marked `--dialog`: it holds the session until answered at the PC.
export function questionAsked($: EngineInterface, question: string, dialog = false) {
  if (live.asked === question) return
  live.asked = question
  runAsked($, dialog ? ['--dialog', question] : [question])
}

export function questionAnswered($: EngineInterface, question: string | null = live.asked) {
  if (question === null || live.asked !== question) return
  live.asked = null
  runAsked($, ['--answered', question])
}

// j631 D2, j377 R1: a question dialog holds the session until answered at the PC: it opens only when the user typed
// here lately. `sessions.py remote --check --hold` judges the stamp's age (no TS copy of the window): exit 0 = held,
// its words the refusal, the question filed as an ask. Any other answer (1 = open, a failure, a timeout): null, the
// dialog opens. A subagent's dialog uses the session's stamp. Stamp = ISO 8601 with offset: Python reads none as held.
export async function dialogRefusal($: EngineInterface, isAgent: boolean): Promise<string | null> {
  try {
    if (!(await $.fs.exists(`${await projectRoot($)}/.claude/rules/sessions.md`))) return null
    await readPid($)
    const typedAt = live.typedAt !== null ? ['--typed-at', iso(live.typedAt)] : []
    const args = ['remote', '--check', '--hold', ...typedAt, ...(isAgent ? ['--agent'] : [])]
    const ran = await runSessions($, args, STATUS_LINE_TIMEOUT_MS)
    if (ran.exitCode === 0) return ran.stdout.trim() || null
    const said = (ran.stderr || ran.stdout).trim().slice(0, 160)
    if (ran.exitCode !== 1) await note($, `remote --check failed (${ran.exitCode}): ${said}`)
    return null
  } catch (error) {
    await note($, `remote --check failed: ${String(error).slice(0, 160)}`).catch(() => {})
    return null
  }
}

// j377 R1: the user's typed prompt here (typedByPerson: composer, or sdk with no phone attached) stamps live.typedAt
// for dialogRefusal. On the hook's path (runSpoke stays off it): the stamp must exist before a dialog asks for it.
// Never from the session file's spokenAt: that is written for every prompt kind fromThePerson takes. Never throws.
// An unreadable roster = no stamp, quietly: runSpoke may note the failure, only when it reads the roster too (not
// while a spoke runs, nor in a project not set up).
export async function noteTyped($: EngineInterface, prompt: SubmittedPrompt): Promise<void> {
  let surfaces: readonly unknown[]
  try {
    surfaces = await $.session.surfaces()
  } catch {
    return
  }
  try {
    if (typedByPerson(prompt, surfaces)) live.typedAt = await $.clock.now()
  } catch (error) {
    await note($, `typed stamp failed: ${String(error).slice(0, 160)}`).catch(() => {})
  }
}

// j289: the person's prompt, off the hook's path, so this session holds a place at once while they talk to it
// (`sessions.py spoke`); its own turns never do. j631 D1: one typed at the PC (`--typed`) also ends remote; j197:
// typed is judged with the surfaces attached now (typedByPerson), an unreadable roster = not typed (a wrong end costs
// the away user more). spoke prints only when it switched remote off: that is noted with the prompt's origin and
// surfaces, never its text, as evidence should a phone's prompt end remote again.
export function runSpoke($: EngineInterface, prompt: SubmittedPrompt) {
  if (live.speaking) return
  live.speaking = true
  $.clock.after(0, async () => {
    try {
      if (!(await $.fs.exists(`${await projectRoot($)}/.claude/rules/sessions.md`))) return
      const surfaces = await surfacesNow($)
      const typed = surfaces !== null && typedByPerson(prompt, surfaces)
      await readPid($)
      const ran = await runSessions($, typed ? ['spoke', '--typed'] : ['spoke'], STATUS_LINE_TIMEOUT_MS)
      if (ran.exitCode !== 0) await note($, `spoke failed (${ran.exitCode}): ${(ran.stderr || ran.stdout).trim().slice(0, 160)}`)
      else if (typed && ran.stdout.trim()) {
        const said = ran.stdout.trim().split('\n')[0].slice(0, 160)
        await note($, `remote ended by a typed prompt (origin ${prompt.origin?.kind}; surfaces ${surfaces.join(', ') || 'none'}): ${said}`)
      }
    } catch (error) {
      await note($, `spoke failed: ${String(error).slice(0, 160)}`).catch(() => {})
    } finally {
      live.speaking = false
    }
  })
}

// j152: a phone attaching to the coordinator's session switches remote on (`remote on`). d118: never off on
// the phone leaving: off while the user is away holds a session in a dialog for hours; it goes off when the user is
// back (a prompt typed in another session, `remote off`). Only a changed state toasts: its line starts with
// sessions_remote.py's ON_PREFIX (tests/test_remote_prefix.py holds the two equal). A phone = isRemoteSurface.
const REMOTE_ON_PREFIX = 'Remote on:'
const REMOTE_ON_TOAST: Toast = { title: 'Remote on', text: 'Phone attached' }

// Off the hook's path, one run at a time. M2: a run that throws ends only itself, noted; the queue goes on. M3: a
// timer the engine refuses leaves no run marked in flight.
export async function switchRemoteOn($: EngineInterface) {
  live.remoteQueue += 1
  const now = await $.clock.now()
  // A refused timer returns no signal: the flag older than twice the run's timeout is taken as lost.
  if (live.remoteSwitching && now - live.remoteSwitchingAt < 2 * STATUS_LINE_TIMEOUT_MS) return
  const run = ++live.remoteSwitchRun
  live.remoteQueue = 1 // the lost run's waiting ons died with it: one switch serves them all
  live.remoteSwitching = true
  live.remoteSwitchingAt = now
  try {
    $.clock.after(0, async () => {
      try {
        if (!(await $.fs.exists(`${await projectRoot($)}/.claude/rules/sessions.md`))) return
        await readPid($)
        for (; live.remoteQueue > 0; live.remoteQueue -= 1) {
          try {
            const ran = await runSessions($, ['remote', 'on'], STATUS_LINE_TIMEOUT_MS)
            if (ran.exitCode !== 0) {
              await note($, `remote on failed (${ran.exitCode}): ${(ran.stderr || ran.stdout).trim().slice(0, 160)}`)
              continue
            }
            if (ran.stdout.trimStart().startsWith(REMOTE_ON_PREFIX)) await remoteToast($, REMOTE_ON_TOAST)
          } catch (error) {
            await note($, `remote on failed: ${String(error).slice(0, 160)}`).catch(() => {})
          }
        }
      } catch (error) {
        await note($, `remote switch failed: ${String(error).slice(0, 160)}`).catch(() => {})
      } finally {
        if (live.remoteSwitchRun === run) {
          live.remoteSwitching = false
          live.remoteQueue = 0
        }
      }
    })
  } catch (error) {
    if (live.remoteSwitchRun === run) {
      live.remoteSwitching = false
      live.remoteQueue = 0
    }
    throw error
  }
}

async function remoteToast($: EngineInterface, toast: Toast) {
  if (!(await headless($))) await showToast($, toast)
}

// The surfaces attached now; null when the engine will not say (noted).
async function surfacesNow($: EngineInterface): Promise<readonly unknown[] | null> {
  try {
    return await $.session.surfaces()
  } catch (error) {
    await note($, `surfaces read failed: ${String(error).slice(0, 160)}`).catch(() => {})
    return null
  }
}

// A phone attached before this session knew it was the coordinator (its first board read) counts from that read.
export async function phoneAtTakeOver($: EngineInterface) {
  try {
    if ((await $.session.surfaces()).some(isRemoteSurface)) await switchRemoteOn($)
  } catch (error) {
    await note($, `surfaces read failed: ${String(error).slice(0, 160)}`).catch(() => {})
  }
}
