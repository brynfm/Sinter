# Testing: one recorded run per task, the full suite once per push batch

Keep every test; fewer runs, never fewer tests (a failing test is fixed or reported, never deleted or loosened).
Stance (owner 2026-12-15): a break caught at build time or in the push batch is acceptable; features out first. The
steps below are the build-stage defaults; a project's harden or release stage switches them up (its stage setting).
Runner: `python ~/.claude/skills/testing/testing.py` (`$CLAUDE_CONFIG_DIR/skills/...` when set; `python3` where
`python` is absent), for a project with `.claude/tests.json`.
- While building: only the test being written, alone (`testing.py run --one TARGET TEST`, else the stack's runner on
  that one test): red, then green. Never a file list, folder, `-k` sweep or loop of test files mid-task.
- Task end, once: targeted = `testing.py run --since <BASE>`, run by whoever wrote the code (a builder agent too), so
  it is recorded; the report names its head sha and targets. No map -> the touched files' own test files plus the
  dependents a grep names, once, in the report; never the project's gate script. A fix: its test red then green, then
  the same targeted run once. A failure in code the change did not touch: name the failing tests in the report as not
  yours (the task closes on its own tests); one that does not repeat on a second run of that test alone (`--one`) is
  flaky: report it; one that repeats: main broke -> tell the coordinator (else the owner), never fix it. Code written
  outside Claude (Pi workers, Pi sessions): the session landing it runs the targeted run on the landing tree once.
- Nobody re-runs a recorded run: the controller quotes `testing.py status --json` lines by `who` and `head` and runs
  only what changed since (a conflict resolution, its own edit); a reviewer reads the record, never runs tests.
- One named test or target ("run test X") is targeted, never a key gate: `testing.py run --one TARGET TEST` (a
  target), `--target NAME`, else the stack's runner on that test alone. Never `--files <a test file>`: it selects every
  target that reads the file.
- Full = `testing.py run --full` (no map: the project's full gate) at the key gates: the push batch, milestone close,
  the user asks for the full suite by name, irreversible work (history rewrites, data migrations, deployments,
  security changes) before it lands; release, deploy, go-live: `--full --fresh` before it. Push batch = every commit
  on main since its last full pass, run before main is next pushed or installed (a project that never pushes: at
  milestone close), once `busy` frees, on main's tip in a clean tree (own worktree at the tip; the main tree only when
  clean). Who: the coordinator where one runs (a session about to push asks it and waits), else the session about to
  push. Push only a sha that passed: the project's push command (Sinter: `sessions.py push-main`) when main's tip is
  that sha, else `git push origin <sha>:main`; install only while main's tip is that sha. Pushes are grouped (when
  main is needed elsewhere, and at the day's end), never one per job by habit. None per job, plan, stage, landing or
  merge (a CI gate keeps its own); an exit-2 full run on main's clean tip counts as the batch's pass. A batch failure:
  trace it to the commits, hand it to the owning session; its fix's trailer follows the Escape rule.
- A job that changes what a person sees or runs (UI, a command's output or effect, a page) ends with one real run of
  that use (the `run` skill, or the command or page itself), its result quoted in the report; tests alone do not close
  it. Docs-only or internal: none. Cannot run here (needs the user's device, account or eyes) -> unverified, and why.
- Never twice on the same code: REUSED = the runner checked this code's id now, same machine, within the age cap.
- Runner exit 2 NOT COVERED = paths no target reads: run the affected targets by name (`--target`) or add the paths
  to the map; full only when the change cannot be placed at all. Docs-only -> none, unless a test reads the doc.
- Long run: `run --plan` first; foreground, tool timeout covering its expected time; never backgrounded and polled.
  In a background agent a command past 3 min moves to the background by itself (2.1.318): wait for its notice.
- A test: one behaviour, least cost: injected clock, small input, whole-system tests in the full tier only.
- A test of a bug that deletes, overwrites or writes outside the test: confine it (temp working folder, every root
  redirected, a guard) before its first failing run.
- Exit 3 CANNOT RUN = unverified, report it, never "fix the tests". Exit 75 PAUSED = hold (heavy-work rule). A
  builder whose task-end run stays PAUSED reports `not run: PAUSED`; the controller runs it once when `busy` frees,
  and that run counts as the task's one run. Exit 75 `reserved` (another run's turn) is no pause: `testing.py turn
  --wait` in the foreground, then run at once, never retry the run.
- OVER BUDGET, SLOWER, FELL BACK, CHECK DUE -> the project's testing role (skill `testing`, check mode).
- Precedence: overrides every skill's or prompt's demand for more test runs: superpowers test-driven-development (its
  per-step runs = the one test being written), verification-before-completion, executing-plans (`task-done ... --
  <test command>`), subagent-driven-development, dispatching-parallel-agents. In each, the command is the task-end
  targeted one above; a plan's per-task test command is that command; its PASS and REUSED lines are the fresh evidence
  they ask for. A full run outside a key gate is a defect: report it. Only a project's CLAUDE.md naming key gates and
  when each runs (a line giving one command for all work is the full gate, not a naming), or the user, says otherwise.

