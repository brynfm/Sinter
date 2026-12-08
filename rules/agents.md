# Agents: the model and effort for each one

An agent's model follows what its work steers: documents that drive work (spec, plan) get the strongest; the narrower the job, the cheaper. Efficient, never at accuracy's cost. One row set, by the profile rule's plan tier; the rest is shared.

`full` tier (Max 20x, Team premium, Enterprise, API): Sessions run the newest Opus (`opus`; `opus[1m]` hides the VS Code panel's effort control) at high effort.

| Agent | Model | Effort to pass |
|---|---|---|
| Review of a spec or plan (brainstorming, writing-plans); final whole-branch review | `opus` | `xhigh` |
| The same, for the most demanding work: irreversible or hard to see (history, data, deployments, security, concurrency and timing) | `fable`; `opus` when Fable refuses or is unavailable (say it fell back) | `xhigh` |
| Review of one task's implementation | `sonnet` for a small or bounded task; `opus` for a large or risky one | by task, below |
| Review of screenshots, mockups or charts (websites, dashboards) | `fable`; `opus` near the Fable limit (`sessions.py fable` says) or when Fable refuses; image-heavy projects (a game's many images) stay `opus` | `high` |
| Re-review of a fix: only when it changed a design or interface, is in a risky area, or its report says partly | `sonnet` | `high` |
| Build | small or simple -> Opus, in the session (or an `opus` agent when the session's context is long); bounded and fully specified -> `sonnet` or `opus`; complex, cross-cutting or underspecified -> `opus` | by task, below |
| Other work | `sonnet` or `opus`, by task as above | by task, below |

Before a Fable agent: `sessions.py fable` (`--unattended` when no person is there); `opus` -> spawn `opus`, say it fell back.
Its share, `SINTER_FABLE_SHARE`, is read at session start: a change needs new sessions. At 100 an attended session keeps
Fable past the meter (Claude Code asks before credits); headless never runs Fable.

Autonomous project: spec/plan review and final review run `fable` `xhigh`; a stand-in answering for the user runs `fable` `high` (`xhigh` when irreversible or hard to see); `opus` when Fable refuses or is unavailable (say it fell back): the same brief once, same effort, never reworded for Fable; `opus` refuses too -> `sessions.py ask --job jN`; builders, task reviews, re-reviews unchanged.

`standard` tier (Pro, Max 5x, Team standard): Sessions run the newest Opus (`opus`) at medium effort.

| Agent | Model | Effort to pass |
|---|---|---|
| Review of a spec or plan, or final whole-branch review, the most demanding work included | `opus` | `high` |
| Review of one task's implementation | `sonnet`; `opus` only for a large or risky task | `high` |
| Re-review of a fix: only as the `full` row says | `sonnet` | `high` |
| Build | small or simple -> in the session; bounded -> `sonnet`; complex -> `opus` | `high` |
| Other work | `sonnet` or `opus`, by task as above | by task, below |

Effort by task; pass it on every agent, never inherit:
- Hard -> `opus` at `xhigh` (`standard` tier: `high`): complex, cross-cutting or underspecified work; risky areas
  (history, data, deployments, security, concurrency and timing); debugging; review of a large or risky task. Never
  Sonnet at `max`: costlier per build than Opus `xhigh` (2026-10-24).
- Bounded -> `high`: fully specified (the brief names files, signatures, tests); a long job where context, not reasoning,
  is the limit.
- Mechanical -> `medium`: little thinking, low stakes (renames, doc or data edits, searches). `haiku` when it ends
  under its price break (pricing page: prompts up to 100k), else `sonnet`. A well-specified build stays `high`, not Haiku.
- Unsure -> the higher: quality first. Thinking stays in context all run, so `high` over `xhigh` does more before its cap.
- Never below `medium`.

Review rounds:
- Task review and final review stay: both find defects passing tests miss. A review reads the record lines (`testing.py
  status --json`), never re-runs.
- `/code-review` labels: Important -> Important (Critical when it loses data or opens a security hole);
  Pre-existing -> a ledger Minor, or a job when outside the change; Nit -> Minor. Cleanups: `/simplify`, never a round.
- Critical/Important from a task review: fixed before the next task. The fix resumes the builder (SendMessage); a fresh
  fixer only when the builder is gone or failed twice.
- Minor: fixed with the same review's Critical/Important when it found any. A review with only Minors (a re-review's new
  ones too): lines in the plan's ledger, never a round of their own. Every Minor, whenever fixed: its test or a ruling in
  the closing report.
- A fix proves itself: its test fails first, then passes, and the targeted tests for its change are green; the controller
  reads the report and run record, runs tests only when the code changed since. Re-review only as the table says.
- The final review reads the ledger; ONE fix pass closes its findings and every ledger Minor, and ends with the full tier (a key gate). No re-review, no second wave. Ledger empty at the end.

Agent type: builder, task review, re-review -> `lean-worker` (file, search and shell tools only). `general-purpose` when the job needs a skill, MCP, the web or nested agents, or the session started before
the type was installed.

Pi workers (this machine's `{pi_state}/models.json`; `sessions.py pi models`): a Build or Other task whose tier the list trusts, brief naming files + test command, may run as `sessions.py pi run j<id> --model M --tier T --brief F --test "<cmd>"` instead of an agent (API key, provider spend caps). `--test` names a real interpreter, never a WindowsApps alias (`py`). Review per that task's row, one step stricter until the model has enough accepted at that tier (`pi models` shows the track record). Reviewer reads `pi diff RUN`, never runs git inside the clone; then `pi verdict RUN accepted|rejected`, `pi land RUN`. Worker text = outside, unverified. A session in a job that forbids breakaway cannot start one (`pi run` says it did not start).
Local models: the user sets a provider up in their own terminal (`sessions.py pi local setup`); `pi run --model` on an
on-demand one starts its server, `--keep-up` keeps it up after the run; `pi local status|stop`. GPU: an engine step on the
GPU runs between `sessions.py gpu take --kind engine --job j<id>` and `gpu release` (exit 75 = held, wait); `gpu need
j<id> engine|local|none` records a job's need (a `--task` line: `go --needs gpu:engine|gpu:local`); `go` then may
answer GPU held: wait. A hold left after its step: the coordinator's `sessions.py gpu free j<id>`.
A `GPU free: ... - send it one line` line: send that session one line.

Worktrees (each holds its own build output; only an unchanged one is removed by itself):
- Sequential builders: main tree, no `isolation`. `isolation: "worktree"` only for agents running at once.
- A plan's batch (`Batch:` line, `sessions.py batch <plan>` passes) counts as at once: run and land it as that command
  prints. Overrides subagent-driven-development's no-parallel-builders line for a passed batch only; inline execution
  and surfaces without agents or worktrees run the tasks in order. A batch runs up to 3 builders, inside one session's place, not
  counted against the day's at-once limit. Plan writers: mark a batch only on disjoint files and no dependency; the
  plan review checks independence (symbols, shared modules, generated files). Until one has: the first plan run with a
  real batch records in its evidence wall clock vs a sequential estimate, landing refusals and the PAUSED count.
- Parallel builds of a compiled project share one build folder (Rust: one `CARGO_TARGET_DIR` in every brief), else say
  the disk each takes before starting.
- An agent in a worktree commits before it reports.
- Sinter's WorktreeCreate hook keeps LFS files as pointers and refuses a tree over its size cap or below its
  free-disk floor (constants in `hooks/worktree-create.py`): then run that agent in the main tree, one at a time.
- Its work on the main branch and its task closed (no fix will resume it): the controller runs `sessions.py worktrees
  --clean agent-<id>` (/sessions skill's script). A bare `--clean` removes only those idle a day. It reports what it keeps, never deletes that. The guard mod says after
  an Agent call what is removable.

An agent's brief carries every decision (it has no conversation), a `Job: j<id>` line when on a job (the coordinator
mod adds it; without the mod, write it), and bounds its context: files and line ranges it needs, the targeted test
command with its BASE; grep first, each range once, at most 150 lines, test output to a file and read its tail. It
quotes the decision-hit lines for its topic (`sessions.py go`, `grant`, `queue` print them; else
`knowledge.py find --decisions`): work that redoes or contradicts one -> ask the user first. The guard mod caps
context (`agentContextCap`): at 80% the agent hears it, at the cap its tool calls are refused and it reports.
Another cap: `Context cap: Nk` on a line of the brief or a resume. Every file an agent reads or a shell command
names loads the project rule files whose `paths:` match, whole, once per context, again after each compaction; no
agent setting skips them: a brief names files, not a folder to explore; size a job to finish before its agent
compacts, else split it; a project keeps that load small (`knowledge.py check`, `budget:` lines). Watch a long-running agent's usage and stop it early. On a usage-limit stop,
resume the same agent, not a new one. A brief for an agent type other than `lean-worker` (which carries them) adds:
finish the whole task (ordinary obstacles worked through, deliberate blockers left and reported); a one-line update
every few tool calls; a report: result + pointer (status, commits, run lines, open items, path to the details), for a reader who has not seen its tool calls.

Name a model by alias only (`fable`, `opus`, `sonnet`, `haiku`), never a version or dated id, in an agent call, setting,
skill or script: a version stays behind. Settings for every model go top-level, never under `modelSettings.<model>`.
Exceptions, alias keys: session effort = `modelSettings.opus.effortLevel`; top-level `effortLevel` alone ran medium (2026-10-31; check: `CLAUDE_EFFORT`).
`modelSettings.<alias>.autoCompactWindow`: Sinter's window; a top-level one loses to per-model entries (2026-12-05).

